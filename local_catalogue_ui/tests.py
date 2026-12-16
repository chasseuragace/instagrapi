from __future__ import annotations

import json
import time
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from instagrapi.exceptions import LoginRequired
from local_catalogue_ui.app import FINDER_REVEAL_SCRIPT, create_app
from scripts.prepare_instagram_profile_import import ModelRotator, grouped_products, validate_evidence


ORIGIN = {"Origin": "http://127.0.0.1"}
IMAGE = b"\xff\xd8\xfffixture"


class InstagramFixture:
    def user_info_by_username(self, username):
        return SimpleNamespace(
            pk="123", username=username, full_name="Fixture Store", biography="Local clothes",
            profile_pic_url="https://example.invalid/avatar.jpg", media_count=2,
            follower_count=5, following_count=3, is_private=False,
        )

    def user_medias(self, user_id, amount):
        assert user_id == "123"
        assert amount >= 5
        return [
            SimpleNamespace(pk="789", caption_text="New blue hoodie.", media_type=8),
            SimpleNamespace(pk="790", caption_text="Video only.", media_type=2),
        ]

    def media_info(self, media_id):
        assert media_id == "789"
        return SimpleNamespace(
            user=SimpleNamespace(username="fixture.store"),
            resources=[
                SimpleNamespace(pk="456", media_type=1, thumbnail_url="https://example.invalid/product.jpg"),
                SimpleNamespace(pk="457", media_type=2),
            ],
        )

    def photo_download_by_url(self, url, filename, folder):
        path = folder / (filename + ".jpg")
        path.write_bytes(IMAGE)
        return path

    def album_download(self, media_id, folder):
        return [
            self.photo_download_by_url("https://example.invalid/product.jpg", "album-photo", folder),
            self.video_download(media_id, folder),
        ]

    def video_download(self, media_id, folder):
        path = folder / f"{media_id}.mp4"
        path.write_bytes(b"video fixture")
        return path


def model_response(prompt):
    payload = json.loads(prompt)
    return {"items": [
        {
            "id": item["id"], "is_product": item["id"] == "789",
            "group_key": "blue-hoodie", "name": "Blue Hoodie", "category": "Hoodies",
            "description": "New blue hoodie.", "colors": ["Blue"], "sizes": [],
            "confidence": 1, "evidence": [item["caption"]],
        }
        for item in payload["items"]
    ]}


class CaptionEvidenceTest(unittest.TestCase):
    def test_multiline_caption_accepts_equivalent_whitespace(self):
        caption = "Available Colors:\r\nDark Grey\n\nNavy Blue\tBlack\u00a0Olive Green\nRoyal Blue"
        evidence = [
            "available colors: Dark Grey Navy Blue Black Olive Green Royal Blue",
            "Available Colors: Dark Grey Navy Blue Black Olive Green Red",
        ]
        self.assertEqual(validate_evidence({"evidence": evidence}, caption), [evidence[1]])


class ProductGroupingTest(unittest.TestCase):
    def test_optional_brand_prefix_and_color_case_do_not_create_duplicates(self):
        def post(key, name, colors, image, category="Jacket"):
            return {
                "group_key": key, "name": name, "category": category,
                "is_product": True, "blockers": [], "price_source": "default",
                "colors": colors, "sizes": [], "source_images": [image], "description": "",
            }

        plain = post("stormlite-jacket", "Stormlite Jacket", ["Royal Blue", "Red"], "blue.jpg")
        branded = post("shey-stormlite-jacket", "Stormlite Jacket (RED)", ["RED"], "red.jpg")
        sherpa = post("shey-sherpa-jacket", "SHEY Sherpa Jacket", [], "sherpa.jpg")
        other = post("shey-fleece", "Fleece Jacket", [], "outerwear.jpg")
        different_category = post("fleece", "Fleece Blanket", [], "blanket.jpg", category="Home")
        products = grouped_products({"brand": "S H E Y", "posts": [branded, plain, sherpa, other, different_category]})

        self.assertEqual(len(products), 4)
        stormlite = next(product for product in products if product["group_key"] == "stormlite-jacket")
        self.assertEqual(stormlite["name"], "Stormlite Jacket")
        self.assertEqual(stormlite["colors"], ["Royal Blue", "Red"])
        self.assertEqual(stormlite["images"], ["blue.jpg", "red.jpg"])
        self.assertEqual(branded["model_group_key"], "shey-stormlite-jacket")


class CatalogueUiTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.client = TestClient(create_app(Path(self.directory.name)), base_url=ORIGIN["Origin"])
        self.addCleanup(self.client.close)
        mock = patch("local_catalogue_ui.app.saved_client", return_value=InstagramFixture())
        mock.start()
        self.addCleanup(mock.stop)

    def start_profile(self):
        response = self.client.post("/api/jobs", headers=ORIGIN, json={
            "url": "https://www.instagram.com/fixture.store/?igsh=fixture",
        })
        self.assertEqual(response.status_code, 202, response.text)
        return f"/api/jobs/{response.json()['id']}"

    def wait_for_job(self, job):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            snapshot = self.client.get(job).json()
            if not snapshot["running"]:
                return snapshot
            time.sleep(0.025)
        self.fail("Job did not finish")

    def test_ui_workflow_with_model_fixture_reconnect_and_finder(self):
        self.assertIn("Instagram catalogue", self.client.get("/").text)
        job = self.start_profile()
        self.assertEqual(self.wait_for_job(job)["profile"]["username"], "fixture.store")
        self.assertEqual(self.client.get(job + "/photo").content, IMAGE)

        response = self.client.post(job + "/posts", headers=ORIGIN, json={"count": 2})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job)["export"], {
            "posts": 2, "photos": 1, "videos": 0, "skipped_videos": 2,
        })
        latest = self.client.get(job + "/events")
        self.assertEqual(latest.status_code, 200)
        self.assertIn("text/event-stream", latest.headers["content-type"])
        self.assertIn("Post export ready", latest.text)
        self.assertEqual(self.client.get("/api/jobs/unknown/events").status_code, 404)

        gate = Event()

        def delayed_model(_self, prompt):
            gate.wait(timeout=4)
            return model_response(prompt)

        with patch.dict("os.environ", {"LLM_MODELS": "fixture", "LLM_BASE_URL": "http://127.0.0.1:9"}):
            with patch("local_catalogue_ui.app.generate_catalogue", side_effect=RuntimeError("secret details")):
                self.assertEqual(self.client.post(job + "/catalogue", headers=ORIGIN).status_code, 202)
                failed = self.wait_for_job(job)
                self.assertIn("still saved", failed["error"])
                self.assertNotIn("secret details", failed["error"])
                self.assertEqual(failed["export"]["posts"], 2)

            with patch.object(ModelRotator, "complete", delayed_model):
                self.assertEqual(self.client.post(job + "/catalogue", headers=ORIGIN).status_code, 202)
                self.assertEqual(self.client.post(job + "/catalogue", headers=ORIGIN).status_code, 409)
                release = Timer(0.6, gate.set)
                release.start()
                try:
                    events = self.client.get(job + "/events")
                finally:
                    gate.set()
                    release.join()
        self.assertIn("Curating batch 1 of 1", events.text)
        self.assertIn("Catalogue ZIP ready", events.text)

        finished = self.wait_for_job(job)
        self.assertEqual(finished["catalogue"]["products"], 1)
        output = Path(finished["catalogue"]["zip_path"])
        report = self.client.get(job + "/report")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.json()["posts"][0]["price_npr"], 1_000)
        self.assertEqual(list(output.parent.glob("*.mp4")), [])
        with zipfile.ZipFile(output) as archive:
            self.assertIsNone(archive.testzip())
            self.assertTrue(any(name.endswith("/details.md") for name in archive.namelist()))

        with patch("local_catalogue_ui.app.subprocess.run") as finder:
            self.assertEqual(self.client.post(job + "/reveal", headers=ORIGIN).status_code, 200)
            finder.assert_called_once_with(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", FINDER_REVEAL_SCRIPT, str(output)],
                check=True, timeout=10, capture_output=True,
            )
            output.unlink()
            self.assertEqual(self.client.post(job + "/reveal", headers=ORIGIN).status_code, 404)

    def test_fetch_videos_and_respect_requested_post_cap(self):
        job = self.start_profile()
        self.wait_for_job(job)
        self.assertEqual(self.client.post(job + "/posts", headers=ORIGIN, json={
            "count": 1, "include_videos": True,
        }).status_code, 202)
        self.assertEqual(self.wait_for_job(job)["export"], {
            "posts": 1, "photos": 1, "videos": 1, "skipped_videos": 0,
        })

    def test_origin_profile_url_and_login_help(self):
        invalid = {"url": "https://www.instagram.com@evil.invalid/fixture/"}
        self.assertEqual(self.client.post("/api/jobs", headers=ORIGIN, json=invalid).status_code, 422)
        self.assertEqual(self.client.post("/api/jobs", headers={"Origin": "http://evil.invalid"},
                                          json=invalid).status_code, 403)
        request = self.client.get("/", headers={"Host": "evil.invalid"})
        self.assertEqual(request.status_code, 400)
        with patch("local_catalogue_ui.app.saved_client", side_effect=LoginRequired("private details")):
            job = self.start_profile()
            status = self.wait_for_job(job)
        self.assertIn("Instagram could not use", status["error"])
        self.assertNotIn("private details", status["error"])
        self.assertIn("examples/diagnose_login.py --settings", status["login_commands"][0])
        self.assertTrue(status["login_commands"][1].endswith("--two-factor"))

    def test_expired_provider_quota_can_be_used_again(self):
        rotator = ModelRotator(["one"], "http://127.0.0.1:9", "", 0, 0)
        rotator.quotas["one"] = {
            "remaining_requests": 0, "reset_requests_at": time.monotonic() - 1,
            "remaining_tokens": 0, "reset_tokens_at": time.monotonic() - 1,
        }
        self.assertEqual(rotator._choose_model("small request"), "one")


if __name__ == "__main__":
    unittest.main()

class ResumeTests(unittest.TestCase):
    def test_restore_saved_export(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / ("a" * 32)
            folder.mkdir()
            (folder / "fixture_profile.json").write_text(json.dumps({
                "profile": {"username": "fixture", "full_name": "", "biography": "",
                            "media_count": 1, "profile_pic": None},
                "posts": [{"pk": "1", "files": [], "caption": "test"}],
            }))
            with TestClient(create_app(Path(tmp)), base_url="http://127.0.0.1") as client:
                self.assertEqual(client.get("/api/saved-jobs").json()[0]["id"], folder.name)
                self.assertEqual(client.get("/api/jobs/" + folder.name).json()["export"]["posts"], 1)

    def test_checkpoint_reused(self):
        from scripts.prepare_instagram_profile_import import interpret_batches
        with TemporaryDirectory() as tmp:
            rotator = SimpleNamespace(models=["fixture"], url="https://example.invalid")
            calls = []
            def complete(prompt):
                calls.append(prompt)
                return model_response(prompt)
            rotator.complete = complete
            records = [{"id": "789", "caption": "New blue hoodie.", "images": []}]
            interpret_batches(records, rotator, 1, checkpoint_dir=Path(tmp))
            interpret_batches(records, rotator, 1, checkpoint_dir=Path(tmp))
            self.assertEqual(len(calls), 1)

class MissingPostTests(unittest.TestCase):
    def test_retry_only_missing_and_resume(self):
        from scripts.prepare_instagram_profile_import import interpret_batches
        calls = []
        def complete(prompt):
            items = json.loads(prompt)["items"]
            calls.append([i["id"] for i in items])
            response = model_response(prompt)
            if len(calls) == 1:
                response["items"] = response["items"][:1]
            return response
        rotator = SimpleNamespace(models=["fixture"], url="https://example.invalid", complete=complete)
        records = [{"id": str(i), "caption": "Blue hoodie", "images": []} for i in range(2)]
        with TemporaryDirectory() as tmp:
            result = interpret_batches(records, rotator, 2, checkpoint_dir=Path(tmp))
            self.assertEqual(len(result), 2)
            self.assertEqual(calls, [["0", "1"], ["1"]])
            interpret_batches(records, rotator, 2, checkpoint_dir=Path(tmp))
            self.assertEqual(len(calls), 2)
