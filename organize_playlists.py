# ==============================================================================
# STANDALONE YOUTUBE PLAYLIST ORGANIZER (EXISTING + FUTURE VIDEOS)
# Automatically classifies videos by category/pipeline, reuses any matching
# existing channel playlists (e.g. "AI Learning"), creates missing category
# playlists when needed, and safely handles YouTube API propagation delays.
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

# Core category playlist definitions ordered by classification priority.
# Any existing playlist on the channel with a matching title (case-insensitive)
# is reused automatically; missing category playlists are created on demand.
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
        "description": "Animated AI storytelling episodes featuring Nova, Byte, Prof. Ada, Spark, and 3D AI characters.",
        "privacy": "public",
        "keywords": [
            "animated ai story",
            "global ai story",
            "3d animated",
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
            "animated cartoon storytelling",
        ],
    },
    {
        "title": "AI Learning",
        "description": "Step-by-step AI masterclasses, classroom tutorials, neural networks, RAG, embeddings, quantization, and core AI concepts.",
        "privacy": "public",
        "keywords": [
            "ai explained",
            "masterclass",
            "tutorial",
            "classroom",
            "professor alex",
            "2-minute ai tutorial",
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
            "real-world failure",
            "ai learning",
            "how ai ",
            "how neural",
            "how llm",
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
            "animated #shorts",
            "3d ai #shorts",
        ],
        "is_short_rule": True,
    },
    {
        "title": "AI Agents & Robotics",
        "description": "Deep dives into autonomous AI agents, multi-agent workflows, humanoid robotics, and embodied AI.",
        "privacy": "public",
        "keywords": [
            "ai agent",
            "ai agents",
            "agentic",
            "autonomous agent",
            "humanoid",
            "robotics",
            "embodied ai",
            "multi-agent",
        ],
    },
    {
        "title": "AI News & Breakthroughs",
        "description": "Daily AI news, 12-hour & 7-day viral breakthroughs, 3D robot explainers, frontier models, and industry updates.",
        "privacy": "public",
        "keywords": [
            "breaking",
            "insane",
            "news",
            "digest",
            "12h breakthrough",
            "7-day ai breakthrough",
            "3d ai robot",
            "3d robot explainer",
            "orion-9",
            "atlas-x",
            "lumen",
            "openai",
            "gemini",
            "claude",
            "anthropic",
            "nvidia",
            "microsoft",
            "meta ai",
            "apple intelligence",
            "deepseek",
            "mistral",
            "gpt-",
            "breakthrough",
            "futuretech pulse",
            "futuretech ai pulse",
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


def _is_short_video(title: str, duration_sec: int) -> bool:
    title_lower = title.lower()
    return "#shorts" in title_lower or "#short" in title_lower or (0 < duration_sec <= 62)


def classify_video(
    title: str,
    description: str = "",
    tags: list[str] | None = None,
    duration_sec: int = 0,
    extra_playlists: dict[str, str] | None = None,
) -> str:
    """
    Classify a video into a target playlist title based on title, description,
    tags, duration, and any existing custom playlists on the channel.
    """
    tags_text = " ".join(tags or [])
    haystack = f"{title} {description} {tags_text}".lower()
    separate_shorts = os.environ.get("SEPARATE_SHORTS_PLAYLIST", "true").strip().lower() != "false"
    is_short = _is_short_video(title, duration_sec)

    # 1. Route Shorts to AI Shorts first when separation is enabled
    if separate_shorts and is_short:
        return "AI Shorts"

    # 2. Check specific series first (Gaming Parodies, Animated AI Stories)
    for pdef in PLAYLIST_DEFINITIONS[:2]:
        if any(kw in haystack for kw in pdef["keywords"]):
            return pdef["title"]

    # 3. Check AI Learning (classroom tutorials, masterclasses, core concepts)
    learning_def = PLAYLIST_DEFINITIONS[2]
    if any(kw in haystack for kw in learning_def["keywords"]):
        return "AI Learning"

    # 4. Check AI Agents & Robotics
    agents_def = PLAYLIST_DEFINITIONS[4]
    if any(kw in haystack for kw in agents_def["keywords"]):
        return agents_def["title"]

    # 5. Check AI News & Breakthroughs (12H/7D news, 3D robot explainers, frontier models)
    news_def = PLAYLIST_DEFINITIONS[5]
    if any(kw in haystack for kw in news_def["keywords"]):
        return news_def["title"]

    # 6. Dynamic match against any other existing custom playlists on the channel
    if extra_playlists:
        core_lower = {p["title"].lower() for p in PLAYLIST_DEFINITIONS}
        for pl_title in extra_playlists.values():
            if pl_title.lower() in core_lower:
                continue
            tokens = [t for t in re.split(r"[^a-z0-9]+", pl_title.lower()) if len(t) > 2]
            if tokens and all(tok in haystack for tok in tokens):
                return pl_title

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


def get_or_create_playlists(
    youtube, dry_run: bool = False
) -> tuple[dict[str, str], set[str], dict[str, str]]:
    """
    Fetch existing channel playlists (case-insensitive) and create any missing core ones.
    Returns (playlist_map, newly_created_ids, existing_titles_by_lower).
    """
    existing: dict[str, str] = {}
    existing_titles: dict[str, str] = {}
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
                existing_titles[title.lower()] = title
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    playlist_map: dict[str, str] = {}
    newly_created_ids: set[str] = set()

    # Include any existing custom channel playlists in playlist_map
    for key_lower, orig_title in existing_titles.items():
        playlist_map[orig_title] = existing[key_lower]

    for pdef in PLAYLIST_DEFINITIONS:
        target_title = pdef["title"]
        key = target_title.lower()
        if key in existing:
            playlist_map[target_title] = existing[key]
            print(f"   ✅ Found existing playlist: '{existing_titles[key]}' ({existing[key]})")
        elif dry_run:
            playlist_map[target_title] = f"DRY_RUN_{key}"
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
            newly_created_ids.add(pid)
            print(f"   🆕 Created playlist: '{target_title}' ({pid})")

    if newly_created_ids and not dry_run:
        print("   ⏳ Waiting 4s for YouTube playlist propagation...")
        time.sleep(4.0)

    return playlist_map, newly_created_ids, existing_titles


def get_playlist_video_ids(youtube, playlist_id: str) -> set[str]:
    """Return all video IDs currently inside a given playlist, with retry on propagation 404."""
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
            except HttpError as e:
                err_str = str(e)
                if ("playlistNotFound" in err_str or "404" in err_str) and attempt < 2:
                    time.sleep(2.5 * (attempt + 1))
                    continue
                if "playlistNotFound" in err_str or "404" in err_str:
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

    # Fetch full snippet + duration in batches of 50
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
    """Insert a video into a playlist with retry on transient propagation/server errors."""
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
        except HttpError as e:
            err_str = str(e)
            if ("playlistNotFound" in err_str or "500" in err_str or "503" in err_str) and attempt < 2:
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
    print("📂 YOUTUBE PLAYLIST ORGANIZER (EXISTING + FUTURE VIDEOS)")
    print(f"   Mode: {'FULL BACKFILL' if backfill else 'RECENT / UPCOMING (latest 50)'} | Dry-Run: {dry_run}")
    print("======================================================================")

    try:
        youtube = get_youtube_client()
        playlist_map, newly_created_ids, existing_titles = get_or_create_playlists(youtube, dry_run=dry_run)

        existing_in_playlist: dict[str, set[str]] = {}
        for pname, pid in playlist_map.items():
            if pid in newly_created_ids:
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
                extra_playlists=existing_titles,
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
                existing_in_playlist.setdefault(target_playlist, set()).add(vid_id)
                state["processed_videos"][vid_id] = {
                    "title": vid["title"],
                    "playlist": target_playlist,
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                }
                added_count += 1
                print(f"   ➕ Added '{vid['title'][:60]}' -> '{target_playlist}'")
            except HttpError as e:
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

    except HttpError as e:
        if "insufficientPermissions" in str(e) or "403" in str(e):
            print("\n❌ YOUTUBE OAUTH SCOPE ERROR (403 insufficientPermissions):")
            print("   Your current YOUTUBE_REFRESH_TOKEN only has upload-only scope (youtube.upload).")
            print("   To read/create playlists and organize existing videos, regenerate YOUTUBE_REFRESH_TOKEN")
            print(f"   with scope: {YOUTUBE_MANAGE_SCOPE}")
            sys.exit(1)
        raise


if __name__ == "__main__":
    main()
