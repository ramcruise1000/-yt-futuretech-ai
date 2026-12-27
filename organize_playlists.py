# ==============================================================================
# STANDALONE YOUTUBE PLAYLIST ORGANIZER (NO CHANGES TO EXISTING PIPELINES)
# Organizes both existing channel videos and newly uploaded upcoming videos
# into content-based playlists (including existing "AI Learning" playlist).
# ==============================================================================
import argparse
import json
import os
import re
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

socket.setdefaulttimeout(30)

try:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except ImportError:
    Request = Credentials = build = HttpError = None


YOUTUBE_MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube"

# Playlist definitions ordered by classification priority.
# If a playlist with the same title (case-insensitive) already exists on your
# channel (such as "AI Learning"), it will be reused automatically.
PLAYLIST_DEFINITIONS = [
    {
        "title": "Gaming AI Parodies",
        "description": "Gaming-themed AI explainers featuring Pixel Plumber, Block Builder, Monster Trainer, and Cyber Knight.",
        "privacy": "public",
        "keywords": [
            "pixel plumber",
            "block builder",
            "monster trainer",
            "cyber knight",
            "parody",
            "gaming ai",
        ],
    },
    {
        "title": "Animated AI Stories",
        "description": "Animated AI storytelling episodes with Nova, Byte, Prof. Ada, and Spark.",
        "privacy": "public",
        "keywords": [
            "animated ai story",
            "virtual studio",
            "nova",
            "byte",
            "prof. ada",
            "professor ada",
            "spark",
            "alex - ai",
            "ai presenter",
            "buddy-robot",
            "story payoff",
        ],
    },
    {
        "title": "AI Learning",
        "description": "Step-by-step AI masterclasses, neural network tutorials, RAG, embeddings, quantization, and core AI concepts.",
        "privacy": "public",
        "keywords": [
            "ai explained",
            "masterclass",
            "tutorial",
            "classroom",
            "professor alex",
            "rag",
            "embedding",
            "quantization",
            "transformer",
            "self-attention",
            "attention mechanism",
            "diffusion",
            "vector database",
            "backpropagation",
            "hallucinate",
            "context engineering",
            "workflow swap",
            "checks before",
            "steps before automating",
            "architecture-to-headline",
            "ai learning",
            "how ",
        ],
    },
    {
        "title": "AI Shorts",
        "description": "Quick vertical YouTube Shorts covering AI breakthroughs, concepts, and daily updates.",
        "privacy": "public",
        "keywords": [
            "#shorts",
            "#short",
            "breaking shorts",
            "12h viral",
        ],
        "is_short_rule": True,
    },
    {
        "title": "AI News & Breakthroughs",
        "description": "Daily AI news, frontier model releases, robotics updates, and industry breakthroughs.",
        "privacy": "public",
        "keywords": [
            "breaking",
            "insane",
            "news",
            "digest",
            "openai",
            "gemini",
            "claude",
            "anthropic",
            "nvidia",
            "microsoft",
            "meta ai",
            "apple intelligence",
            "gpt-",
            "breakthrough",
            "futuretech pulse",
            "signal vs. noise",
            "news-to-impact",
        ],
    },
]

DEFAULT_PLAYLIST_TITLE = "AI News & Breakthroughs"


def parse_iso8601_duration_seconds(duration_str: str) -> int:
    """Parse YouTube ISO 8601 duration (e.g. 'PT58S', 'PT4M12S') into seconds."""
    if not duration_str:
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration_str.strip())
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def classify_video(title: str, description: str = "", tags: list[str] | None = None, duration_sec: int = 0) -> str:
    """Classify a video into a target playlist title based on title, description, tags, and duration."""
    tags_text = " ".join(tags or [])
    haystack = f"{title} {description} {tags_text}".lower()
    title_lower = title.lower()

    # 1. Check specific series first (Gaming Parodies, Animated Stories)
    for pdef in PLAYLIST_DEFINITIONS[:2]:
        if any(kw in haystack for kw in pdef["keywords"]):
            return pdef["title"]

    # 2. Check AI Learning (educational masterclasses, tutorials, core concepts)
    learning_def = PLAYLIST_DEFINITIONS[2]
    if any(kw in haystack for kw in learning_def["keywords"]):
        separate_shorts = os.environ.get("SEPARATE_SHORTS_PLAYLIST", "true").strip().lower() != "false"
        is_short = "#shorts" in title_lower or "#short" in title_lower or (0 < duration_sec <= 62)
        if separate_shorts and is_short:
            return "AI Shorts"
        return "AI Learning"

    # 3. Check AI Shorts
    separate_shorts = os.environ.get("SEPARATE_SHORTS_PLAYLIST", "true").strip().lower() != "false"
    if separate_shorts:
        if "#shorts" in title_lower or "#short" in title_lower or (0 < duration_sec <= 62):
            return "AI Shorts"

    # 4. Check AI News & Breakthroughs
    news_def = PLAYLIST_DEFINITIONS[4]
    if any(kw in haystack for kw in news_def["keywords"]):
        return news_def["title"]

    return DEFAULT_PLAYLIST_TITLE


def get_youtube_client():
    """Authenticate with YouTube Data API v3 using existing GitHub Secrets."""
    if not all([Credentials, Request, build]):
        raise RuntimeError(
            "Missing Google API packages. Install: pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        )

    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("\"' \t\r\n")
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("\"' \t\r\n")
    rtok = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("\"' \t\r\n")

    if not all([cid, csec, rtok]):
        raise RuntimeError(
            "Missing YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, or YOUTUBE_REFRESH_TOKEN environment variables."
        )

    creds = Credentials(
        token=None,
        refresh_token=rtok,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("processed_videos", {})
                return data
        except Exception:
            pass
    return {"processed_videos": {}}


def save_state(state_path: Path, state: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_or_create_playlists(youtube, dry_run: bool = False) -> tuple[dict[str, str], set[str]]:
    """Fetch existing channel playlists (case-insensitive) and create any missing ones.

    Returns (playlist_map, newly_created_titles).
    """
    existing: dict[str, str] = {}
    page_token = None
    while True:
        resp = youtube.playlists().list(
            part="snippet",
            mine=True,
            maxResults=50,
            pageToken=page_token,
        ).execute()
        for item in resp.get("items", []):
            title = item.get("snippet", {}).get("title", "").strip()
            pid = item.get("id", "")
            if title and pid:
                existing[title.lower()] = pid
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    playlist_map: dict[str, str] = {}
    newly_created: set[str] = set()

    for pdef in PLAYLIST_DEFINITIONS:
        target_title = pdef["title"]
        key = target_title.lower()
        if key in existing:
            playlist_map[target_title] = existing[key]
            print(f"   ✅ Found existing playlist: '{target_title}' ({existing[key]})")
        elif dry_run:
            playlist_map[target_title] = f"DRY_RUN_{key}"
            newly_created.add(target_title)
            print(f"   🧪 [Dry-Run] Would create playlist: '{target_title}'")
        else:
            created = youtube.playlists().insert(
                part="snippet,status",
                body={
                    "snippet": {
                        "title": target_title,
                        "description": pdef["description"],
                    },
                    "status": {
                        "privacyStatus": pdef["privacy"],
                    },
                },
            ).execute()
            pid = created["id"]
            playlist_map[target_title] = pid
            newly_created.add(target_title)
            print(f"   🆕 Created playlist: '{target_title}' ({pid})")

    return playlist_map, newly_created


def get_playlist_video_ids(youtube, playlist_id: str) -> set[str]:
    """Return all video IDs currently inside a given playlist to prevent duplicates."""
    if playlist_id.startswith("DRY_RUN_"):
        return set()
    video_ids: set[str] = set()
    page_token = None
    while True:
        resp = None
        for attempt in range(3):
            try:
                resp = youtube.playlistItems().list(
                    part="contentDetails",
                    playlistId=playlist_id,
                    maxResults=50,
                    pageToken=page_token,
                ).execute()
                break
            except Exception as e:
                if ("playlistNotFound" in str(e) or "404" in str(e)) and attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                if "playlistNotFound" in str(e) or "404" in str(e):
                    print(f"   ⚠️ Playlist {playlist_id} still propagating; treating as empty for this run.")
                    return video_ids
                raise
        if not resp:
            break
        for item in resp.get("items", []):
            vid = item.get("contentDetails", {}).get("videoId")
            if vid:
                video_ids.add(vid)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return video_ids


def fetch_channel_uploads(youtube, max_videos: int = 0) -> list[dict]:
    """Fetch uploaded videos from the channel's Uploads playlist (1 quota unit per 50 videos)."""
    ch_resp = youtube.channels().list(part="contentDetails", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found for the authenticated account.")

    uploads_pid = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    raw_video_ids: list[str] = []
    page_token = None

    while True:
        pl_resp = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_pid,
            maxResults=50,
            pageToken=page_token,
        ).execute()
        for it in pl_resp.get("items", []):
            vid = it.get("contentDetails", {}).get("videoId")
            if vid:
                raw_video_ids.append(vid)
                if max_videos > 0 and len(raw_video_ids) >= max_videos:
                    break
        if max_videos > 0 and len(raw_video_ids) >= max_videos:
            break
        page_token = pl_resp.get("nextPageToken")
        if not page_token:
            break

    videos: list[dict] = []
    for i in range(0, len(raw_video_ids), 50):
        batch = raw_video_ids[i : i + 50]
        v_resp = youtube.videos().list(
            part="snippet,contentDetails",
            id=",".join(batch),
        ).execute()
        for v in v_resp.get("items", []):
            snippet = v.get("snippet", {})
            dur_iso = v.get("contentDetails", {}).get("duration", "")
            videos.append(
                {
                    "id": v["id"],
                    "title": snippet.get("title", ""),
                    "description": snippet.get("description", ""),
                    "tags": snippet.get("tags", []),
                    "published_at": snippet.get("publishedAt", ""),
                    "duration_sec": parse_iso8601_duration_seconds(dur_iso),
                }
            )

    return videos


def add_video_to_playlist(youtube, playlist_id: str, video_id: str) -> None:
    """Insert a video into a playlist with retry handling for newly created playlist propagation."""
    for attempt in range(3):
        try:
            youtube.playlistItems().insert(
                part="snippet",
                body={
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {
                            "kind": "youtube#video",
                            "videoId": video_id,
                        },
                    }
                },
            ).execute()
            return
        except Exception as e:
            err_str = str(e)
            if ("playlistNotFound" in err_str or "404" in err_str or "503" in err_str or "500" in err_str) and attempt < 2:
                time.sleep(2.5 * (attempt + 1))
                continue
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Organize existing and upcoming YouTube videos into playlists.")
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="Scan ALL existing videos on the channel (default checks latest 50 upcoming/recent videos).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview playlist assignments without modifying YouTube.",
    )
    args = parser.parse_args()

    backfill = args.backfill or (os.environ.get("BACKFILL_EXISTING", "false").strip().lower() == "true")
    dry_run = args.dry_run or (os.environ.get("DRY_RUN", "false").strip().lower() == "true")

    repo_root = Path(__file__).resolve().parent
    state_path = repo_root / ".github" / "state" / "playlist_sync_history.json"
    state = load_state(state_path)

    print("======================================================================")
    print("📂 YOUTUBE PLAYLIST ORGANIZER (EXISTING + UPCOMING VIDEOS)")
    print(f"   Mode: {'FULL BACKFILL' if backfill else 'RECENT / UPCOMING (latest 50)'} | Dry-Run: {dry_run}")
    print("======================================================================")

    try:
        youtube = get_youtube_client()
        playlist_map, newly_created = get_or_create_playlists(youtube, dry_run=dry_run)

        if newly_created and not dry_run:
            # Allow YouTube API read/write replicas a few seconds to propagate new playlists
            time.sleep(4.0)

        existing_in_playlist: dict[str, set[str]] = {}
        for pname, pid in playlist_map.items():
            if pname in newly_created:
                existing_in_playlist[pname] = set()
            else:
                existing_in_playlist[pname] = get_playlist_video_ids(youtube, pid)

        max_scan = 0 if backfill else 50
        videos = fetch_channel_uploads(youtube, max_videos=max_scan)
        print(f"🎬 Fetched {len(videos)} channel video(s) to check.")

        added_count = 0
        skipped_count = 0

        for vid in videos:
            vid_id = vid["id"]
            target_playlist = classify_video(
                title=vid["title"],
                description=vid["description"],
                tags=vid["tags"],
                duration_sec=vid["duration_sec"],
            )
            target_pid = playlist_map[target_playlist]

            if vid_id in existing_in_playlist.get(target_playlist, set()):
                skipped_count += 1
                state["processed_videos"][vid_id] = {
                    "title": vid["title"],
                    "playlist": target_playlist,
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                }
                continue

            if dry_run:
                print(f"   🧪 [Dry-Run] '{vid['title'][:65]}' -> '{target_playlist}'")
                added_count += 1
                continue

            try:
                add_video_to_playlist(youtube, target_pid, vid_id)
                existing_in_playlist[target_playlist].add(vid_id)
                state["processed_videos"][vid_id] = {
                    "title": vid["title"],
                    "playlist": target_playlist,
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                }
                added_count += 1
                print(f"   ➕ Added '{vid['title'][:60]}' -> '{target_playlist}'")
            except Exception as e:
                err_str = str(e)
                if "quotaExceeded" in err_str or "429" in err_str:
                    print("⚠️ YouTube API daily quota reached. Stopping cleanly; remaining videos will sync next run.")
                    break
                if "videoAlreadyInPlaylist" in err_str:
                    skipped_count += 1
                else:
                    print(f"   ⚠️ Could not add {vid_id} to '{target_playlist}': {e}")

        if not dry_run:
            save_state(state_path, state)

        print("----------------------------------------------------------------------")
        print(f"✅ Complete! Added: {added_count} | Already organized: {skipped_count}")
        print("======================================================================")

    except Exception as e:
        err_str = str(e)
        if "insufficientPermissions" in err_str or "403" in err_str:
            print("\n❌ YOUTUBE OAUTH SCOPE ERROR (403 insufficientPermissions):")
            print("   Your current YOUTUBE_REFRESH_TOKEN only has upload-only scope (youtube.upload).")
            print("   To read/create playlists and organize existing videos, regenerate YOUTUBE_REFRESH_TOKEN")
            print(f"   with scope: {YOUTUBE_MANAGE_SCOPE}")
            sys.exit(1)
        raise


if __name__ == "__main__":
    main()
