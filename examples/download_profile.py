from __future__ import annotations

import argparse
import json
from pathlib import Path

from instagrapi import Client


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Save profile details and recent post media for an Instagram username."
    )
    parser.add_argument("username")
    parser.add_argument("--amount", type=int, default=5)
    parser.add_argument("--folder", type=Path, default=Path("downloads"))
    parser.add_argument(
        "--session-file",
        type=Path,
        help="Load an existing instagrapi settings file; this does not log in or save credentials.",
    )
    args = parser.parse_args()

    client = Client()
    if args.session_file:
        client.load_settings(args.session_file)

    args.folder.mkdir(parents=True, exist_ok=True)
    profile = client.user_info_by_username(args.username)
    profile_pic = None
    if profile.profile_pic_url:
        profile_pic = str(
            client.photo_download_by_url(
                str(profile.profile_pic_url),
                filename=f"{profile.username}_profile",
                folder=args.folder,
            )
        )

    posts = []
    for media in client.user_medias(profile.pk, amount=args.amount):
        if media.media_type == 1:
            paths = [client.photo_download(media.pk, folder=args.folder)]
        elif media.media_type == 2:
            paths = [client.video_download(media.pk, folder=args.folder)]
        elif media.media_type == 8:
            paths = client.album_download(media.pk, folder=args.folder)
        else:
            paths = []
        posts.append(
            {
                "pk": str(media.pk),
                "caption": media.caption_text,
                "media_type": media.media_type,
                "files": [str(path) for path in paths],
            }
        )

    result = {
        "profile": {
            "username": profile.username,
            "full_name": profile.full_name,
            "biography": profile.biography,
            "follower_count": profile.follower_count,
            "following_count": profile.following_count,
            "media_count": profile.media_count,
            "is_private": profile.is_private,
            "profile_pic": profile_pic,
        },
        "posts": posts,
    }
    metadata_path = args.folder / f"{profile.username}_profile.json"
    metadata_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(metadata_path)


if __name__ == "__main__":
    main()
