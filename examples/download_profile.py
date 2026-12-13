from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from instagrapi import Client
from instagrapi.types import Media


Progress = Callable[[str, int | None, int | None], None]


@dataclass(frozen=True)
class CollectedProfile:
    pk: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class ProfileExport:
    manifest: Path
    posts: int
    photos: int
    videos: int
    skipped_videos: int


def instagram_client(session_file: Path | None = None) -> Client:
    client = Client()
    if session_file is not None:
        client.load_settings(session_file)
    return client


def collect_profile(client: Client, username: str, folder: Path) -> CollectedProfile:
    folder.mkdir(parents=True, exist_ok=True)
    profile = client.user_info_by_username(username)
    profile_pic = None
    if profile.profile_pic_url:
        profile_pic = str(client.photo_download_by_url(
            str(profile.profile_pic_url),
            filename=f"{profile.username}_profile",
            folder=folder,
        ))
    return CollectedProfile(str(profile.pk), {
        "username": profile.username,
        "full_name": profile.full_name,
        "biography": profile.biography,
        "follower_count": profile.follower_count,
        "following_count": profile.following_count,
        "media_count": profile.media_count,
        "is_private": profile.is_private,
        "profile_pic": profile_pic,
    })


def download_post(client: Client, media: Media, folder: Path, include_videos: bool) -> tuple[list[Path], int]:
    if media.media_type == 1:
        return [client.photo_download(media.pk, folder=folder)], 0
    if media.media_type == 2:
        if include_videos:
            return [client.video_download(media.pk, folder=folder)], 0
        return [], 1
    if media.media_type != 8:
        return [], 0
    if include_videos:
        return client.album_download(media.pk, folder=folder), 0
    # The standard album downloader downloads videos as well as photos.
    album = client.media_info(media.pk)
    photos = []
    skipped = 0
    for resource in album.resources:
        if resource.media_type == 2:
            skipped += 1
        elif resource.media_type == 1 and resource.thumbnail_url:
            photos.append(client.photo_download_by_url(
                str(resource.thumbnail_url),
                f"{album.user.username}_{resource.pk}",
                folder=folder,
            ))
    return photos, skipped


def fetch_profile_posts(
    client: Client,
    profile: CollectedProfile,
    folder: Path,
    amount: int,
    *,
    include_videos: bool = True,
    progress: Progress | None = None,
) -> ProfileExport:
    folder.mkdir(parents=True, exist_ok=True)
    if progress:
        progress("Listing recent posts…", None, None)
    # Instagram can return an empty page for very small page sizes.
    requested = max(5, amount) if amount > 0 else amount
    media_items = client.user_medias(profile.pk, amount=requested)
    if amount > 0:
        media_items = media_items[:amount]
    total = len(media_items)
    posts = []
    photos = videos = skipped = 0
    for media in media_items:
        paths, skipped_for_post = download_post(client, media, folder, include_videos)
        video_count = sum(path.suffix.lower() == ".mp4" for path in paths)
        photos += len(paths) - video_count
        videos += video_count
        skipped += skipped_for_post
        posts.append({
            "pk": str(media.pk),
            "caption": media.caption_text,
            "media_type": media.media_type,
            "files": [str(path) for path in paths],
        })
        if progress:
            progress(
                f"{len(posts)} of {total} posts processed · {photos} photos · {videos} videos · {skipped} videos skipped",
                len(posts), total,
            )
    metadata_path = folder / f"{profile.metadata['username']}_profile.json"
    result = {"profile": profile.metadata, "posts": posts}
    metadata_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return ProfileExport(metadata_path, total, photos, videos, skipped)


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

    client = instagram_client(args.session_file)
    profile = collect_profile(client, args.username, args.folder)
    export = fetch_profile_posts(client, profile, args.folder, args.amount)
    print(export.manifest)


if __name__ == "__main__":
    main()
