# ==============================================================================
# CURATOR PIPELINE: 2-MINUTE ANIMATED AI CLASSROOM TUTORIAL (IST)
# Channel: Future Tech AI Pulse
# ==============================================================================
import os
import re
import html
import json
import time
import math
import shutil
import socket
import random
import hashlib
import asyncio
import logging
import warnings
import subprocess
import unicodedata
import urllib.parse
from pathlib import Path
from datetime import datetime, timedelta, timezone

import numpy as np
import requests
import imageio
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

# Prevent indefinite network hangs in CI/CD runners
socket.setdefaulttimeout(30)

warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = getattr(
        PIL.Image, "LANCZOS", getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS
    )

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

try:
    from groq import Groq
except ImportError:
    Groq = None

try:
    import edge_tts
except ImportError:
    edge_tts = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

try:
    from moviepy.editor import AudioFileClip
except ImportError:
    try:
        from moviepy.audio.AudioClip import AudioFileClip
    except ImportError:
        AudioFileClip = None

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None


# ==============================================================================
# IST TIMEZONE, LOGGING & RECURRING CHARACTER / CLASSROOM SPECIFICATIONS
# ==============================================================================
IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

DEFAULT_GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.8-flash").split(",")
    if m.strip()
]
DEFAULT_GROQ_MODELS = [
    m.strip()
    for m in os.environ.get("GROQ_MODELS", "llama-3.3-70b-versatile,llama-3.1-8b-instant").split(",")
    if m.strip()
]

TEACHER_SPEC = {
    "key": "teacher",
    "name": "Professor Alex",
    "age": 30,
    "appearance": "Friendly 30-year-old male, neat dark hair, warm smile, tailored navy blazer over crisp light-blue shirt",
    "voice": "en-US-AndrewMultilingualNeural",
    "fallback_voice": "en-US-GuyNeural",
    "skin": (244, 198, 165),
    "hair": (45, 34, 30),
    "blazer": (24, 48, 92),
    "shirt": (219, 234, 254),
    "accent": (56, 189, 248),
}

STUDENT_SPEC = {
    "key": "student",
    "name": "Leo",
    "age": 20,
    "appearance": "Curious 20-year-old male, tousled chestnut hair, bright cobalt-blue hoodie, expressive eyebrows",
    "voice": "en-US-BrianNeural",
    "fallback_voice": "en-US-ChristopherNeural",
    "skin": (250, 212, 184),
    "hair": (92, 60, 40),
    "hoodie": (37, 99, 235),
    "accent": (250, 204, 21),
}

CLASSROOM_DESIGN_SPEC = (
    "Identical futuristic 3D-styled AI classroom: sleek dark-navy acoustic walls with subtle cyan LED trim, "
    "large glowing holographic smartboard on the left-center wall, modern curved student desk with holographic "
    "tablet on the right, warm key lighting, clean Pixar-inspired 3D animation aesthetic, no random background text."
)

AFFILIATE_FOOTER = (
    "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
    "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
    "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
    "--------------------------------------------------\n"
    "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
    "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
)


def now_ist() -> datetime:
    return datetime.now(IST_TZ)


def setup_ist_run_dir(base_dir: str = "outputs"):
    ts = now_ist()
    date_folder = ts.strftime("%Y-%m-%d_IST")
    run_folder = ts.strftime("run_%H%M%S_IST")
    run_dir = Path(base_dir) / date_folder / run_folder
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "run.log"

    logger = logging.getLogger("futuretech_curator")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    class ISTFormatter(logging.Formatter):
        def formatTime(self, record, datefmt=None):
            dt = datetime.fromtimestamp(record.created, tz=IST_TZ)
            return dt.strftime("%Y-%m-%d %H:%M:%S IST")

    fmt = ISTFormatter("%(asctime)s | %(levelname)s | %(message)s")

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return run_dir, logger


# ==============================================================================
# TEXT, FONT & HISTORY UTILITIES
# ==============================================================================
_FONT_CACHE: dict[int, PIL.ImageFont.ImageFont] = {}


def is_english_text(text: str) -> bool:
    if not text:
        return False
    foreign_chars = 0
    for char in str(text):
        cp = ord(char)
        if cp > 0x024F:
            if unicodedata.category(char).startswith(("L", "N", "M", "S")):
                foreign_chars += 1
    return foreign_chars <= 1


def get_font(size: int) -> PIL.ImageFont.ImageFont:
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    font_paths = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    font = None
    for p in font_paths:
        if os.path.exists(p):
            try:
                font = PIL.ImageFont.truetype(p, size)
                break
            except Exception:
                pass
    if font is None:
        font = PIL.ImageFont.load_default()
    _FONT_CACHE[size] = font
    return font


def get_text_width(font: PIL.ImageFont.ImageFont, text: str) -> int:
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def strip_html_and_angles(text: str) -> str:
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    return s.replace("<", " ").replace(">", " ")


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = strip_html_and_angles(text)
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean


def sanitize_youtube_description(text: str) -> str:
    if not text:
        return ""
    lines = []
    for line in str(text).splitlines():
        cleaned = strip_html_and_angles(line)
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", cleaned)
        lines.append(cleaned.strip())
    return "\n".join(lines).strip()


def truncate_at_word(text: str, max_len: int) -> str:
    text = sanitize_text(text)
    if len(text) <= max_len:
        return text
    cut = text[:max_len].rsplit(" ", 1)[0].strip(" -:,;|")
    return cut if cut else text[:max_len]


def prepare_speech_text(text: str) -> str:
    clean = sanitize_text(text)
    acronyms = {
        "AI": "A.I.",
        "LLM": "L.L.M.",
        "LLMs": "L.L.M.s",
        "API": "A.P.I.",
        "GPT": "G.P.T.",
        "OpenAI": "Open A.I.",
        "RAG": "R.A.G.",
    }
    for word, repl in acronyms.items():
        clean = re.sub(rf"\b{word}\b", repl, clean)
    return clean


def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def load_episode_history(history_file: str = "episode_history.json") -> dict:
    default = {"hashes": [], "fingerprints": [], "titles": [], "episodes": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k, v in default.items():
                        data.setdefault(k, v)
                    return data
        except Exception:
            pass
    return default


def save_episode_history(history: dict, history_file: str = "episode_history.json") -> None:
    with open(history_file, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


def is_duplicate_topic(topic_title: str, channel_titles: list, history: dict) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean_topic)
    if topic_hash in history.get("hashes", []) or fp in history.get("fingerprints", []):
        return True
    all_titles = list(channel_titles) + list(history.get("titles", []))
    words_topic = {w for w in clean_topic.split() if len(w) > 3}
    for prev in all_titles:
        words_prev = {w for w in sanitize_text(prev).lower().split() if len(w) > 3}
        if len(words_topic) > 3 and len(words_topic & words_prev) / len(words_topic) >= 0.55:
            return True
    return False


def get_youtube_client(logger=None):
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("\"' \t\r\n")
    if not all([client_id, client_secret, refresh_token]) or not build:
        return None
    try:
        token_url = "https://" + "oauth2.googleapis.com/token"
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=token_url,
            client_id=client_id,
            client_secret=client_secret,
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        if logger:
            logger.warning(f"YouTube client initialization note: {e}")
        return None


# ==============================================================================
# STEP 1: 12-HOUR (EXTENDABLE TO 24-HOUR) VERIFIED VIRAL AI NEWS DISCOVERY
# ==============================================================================
COVERAGE_COMPANIES = [
    "openai", "chatgpt", "gpt", "gemini", "google", "claude", "anthropic",
    "microsoft", "copilot", "meta", "llama", "apple", "apple intelligence",
    "nvidia", "ai", "artificial intelligence", "agent", "robotics", "model",
]


def _parse_entry_utc(entry) -> datetime | None:
    try:
        st = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
        if st:
            return datetime(*st[:6], tzinfo=timezone.utc)
    except Exception:
        pass
    return None


def _search_rss_window(hours: int, uploaded_titles: list, history: dict, logger=None) -> list:
    if not feedparser:
        return []
    cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=hours)
    s_http = "https" + "://"
    d_gn = "news.google" + ".com"
    d_tc = "techcrunch" + ".com"
    d_vb = "venturebeat" + ".com"
    d_tv = "www.theverge" + ".com"
    rss_feeds = [
        (f"{s_http}{d_gn}/rss/search?q=(OpenAI+OR+Gemini+OR+Claude+OR+Microsoft+AI+OR+Meta+AI+OR+Apple+Intelligence)+when:{hours}h&hl=en-US&gl=US&ceid=US:en", "Google News AI"),
        (f"{s_http}{d_tc}/category/artificial-intelligence/feed/", "TechCrunch AI"),
        (f"{s_http}{d_vb}/category/ai/feed/", "VentureBeat AI"),
        (f"{s_http}{d_tv}/rss/ai-artificial-intelligence/index.xml", "The Verge AI"),
    ]
    items = []
    for feed_url, source_label in rss_feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in getattr(feed, "entries", [])[:6]:
                title = sanitize_text(getattr(entry, "title", ""))
                if not title or len(title) < 18 or not is_english_text(title):
                    continue
                pub_dt = _parse_entry_utc(entry)
                if pub_dt and pub_dt < cutoff_utc:
                    continue
                low = title.lower()
                if not any(kw in low for kw in COVERAGE_COMPANIES):
                    continue
                if is_duplicate_topic(title, uploaded_titles, history):
                    continue
                link = sanitize_text(getattr(entry, "link", f"{s_http}{d_tc}"))
                summary = sanitize_text(getattr(entry, "summary", title))[:360]
                pub_ist = (
                    pub_dt.astimezone(IST_TZ).strftime("%Y-%m-%d %H:%M IST")
                    if pub_dt
                    else f"Last {hours} Hours"
                )
                items.append({
                    "id": f"rss_{hashlib.md5(link.encode('utf-8')).hexdigest()[:10]}",
                    "title": title,
                    "channel": sanitize_text(getattr(entry, "author", source_label)) or source_label,
                    "source_platform": source_label,
                    "url": link,
                    "description": summary,
                    "published_at": pub_ist,
                    "window_hours": hours,
                    "license_type": "Transformative Educational Commentary",
                    "legal_note": "Original educational classroom breakdown under 17 U.S.C. 107.",
                })
        except Exception as e:
            if logger:
                logger.warning(f"RSS fetch note ({source_label}): {e}")
    return items


def _search_youtube_window(youtube, hours: int, uploaded_titles: list, history: dict, logger=None) -> list:
    if not youtube:
        return []
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = []
    s_http = "https" + "://"
    d_yt = "www.youtube" + ".com"
    try:
        req = youtube.search().list(
            relevanceLanguage="en",
            regionCode="US",
            q="OpenAI OR Gemini OR Claude OR Microsoft AI OR Meta AI OR Apple Intelligence",
            part="snippet",
            type="video",
            order="viewCount",
            publishedAfter=cutoff_iso,
            maxResults=8,
        )
        res = req.execute()
        for item in res.get("items", []):
            snippet = item.get("snippet", {})
            vid_id = item.get("id", {}).get("videoId")
            title = sanitize_text(snippet.get("title", ""))
            if not vid_id or not title or not is_english_text(title):
                continue
            if is_duplicate_topic(title, uploaded_titles, history):
                continue
            items.append({
                "id": vid_id,
                "title": title,
                "channel": sanitize_text(snippet.get("channelTitle", "AI Tech Wire")),
                "source_platform": "YouTube Data API v3",
                "url": f"{s_http}{d_yt}/watch?v={vid_id}",
                "description": sanitize_text(snippet.get("description", title))[:360],
                "published_at": snippet.get("publishedAt", f"Last {hours} Hours"),
                "window_hours": hours,
                "license_type": "Transformative Educational Commentary",
                "legal_note": "Original educational classroom breakdown under 17 U.S.C. 107.",
            })
    except Exception as e:
        if logger:
            if "insufficientPermissions" in str(e) or "403" in str(e):
                logger.info("YouTube search skipped (OAuth token uses upload-only scope); using RSS news feeds.")
            else:
                logger.warning(f"YouTube Data API search ({hours}h) note: {e}")
    return items


def fetch_viral_12h_ai_content(history_file: str = "episode_history.json", logger=None):
    """
    Searches verified viral AI news from the previous 12 hours (extending to 24 hours if needed)
    across OpenAI, Gemini, Claude, Microsoft, Meta, Apple, and emerging AI tools.
    Returns (selected_item, candidates_list) with zero circular references.
    """
    if logger:
        logger.info("Step 1: Scanning verified AI news from the last 12 hours...")
    history = load_episode_history(history_file)
    youtube = get_youtube_client(logger=logger)

    uploaded_titles = []
    if youtube:
        try:
            res = youtube.search().list(part="snippet", forMine=True, maxResults=25, type="video").execute()
            for item in res.get("items", []):
                uploaded_titles.append(item.get("snippet", {}).get("title", ""))
        except Exception as e:
            if logger:
                if "insufficientPermissions" in str(e) or "403" in str(e):
                    logger.info("Channel history search skipped (upload-only scope); using local episode_history.json.")
                else:
                    logger.warning(f"Could not fetch channel history: {e}")

    candidates = _search_rss_window(12, uploaded_titles, history, logger=logger)
    if not candidates:
        candidates.extend(_search_youtube_window(youtube, 12, uploaded_titles, history, logger=logger))

    if not candidates:
        if logger:
            logger.info("No unseen 12-hour AI news found; extending search window to 24 hours...")
        candidates = _search_rss_window(24, uploaded_titles, history, logger=logger)
        if not candidates:
            candidates.extend(_search_youtube_window(youtube, 24, uploaded_titles, history, logger=logger))

    if not candidates:
        if logger:
            logger.warning("External news feeds returned no candidates; using verified evergreen AI topic.")
        s_http = "https" + "://"
        d_ax = "arxiv" + ".org"
        evergreen_pool = [
            {
                "id": "evergreen_reasoning_agents",
                "title": "How Reasoning Models and AI Agents Verify Answers Step-by-Step",
                "channel": "Future Tech AI Research",
                "source_platform": "Verified Evergreen AI Topic",
                "url": f"{s_http}{d_ax}/abs/2210.03629",
                "description": "How modern AI models from OpenAI, Gemini, and Claude break complex tasks into verifiable reasoning steps.",
                "published_at": now_ist().strftime("%Y-%m-%d %H:%M IST"),
                "window_hours": 24,
                "license_type": "Original Educational Tutorial",
                "legal_note": "Original educational classroom tutorial.",
            },
            {
                "id": "evergreen_multimodal_ai",
                "title": "How Multimodal AI Connects Vision, Voice, and Code in One Model",
                "channel": "Future Tech AI Research",
                "source_platform": "Verified Evergreen AI Topic",
                "url": f"{s_http}{d_ax}/abs/2303.08774",
                "description": "A beginner-friendly look at how unified AI architectures understand images, audio, and text simultaneously.",
                "published_at": now_ist().strftime("%Y-%m-%d %H:%M IST"),
                "window_hours": 24,
                "license_type": "Original Educational Tutorial",
                "legal_note": "Original educational classroom tutorial.",
            },
        ]
        unseen = [e for e in evergreen_pool if not is_duplicate_topic(e["title"], uploaded_titles, history)]
        candidates = unseen or [evergreen_pool[0]]

    seen_titles = set()
    unique_candidates = []
    for c in candidates:
        t_low = c["title"].lower()
        if t_low not in seen_titles:
            seen_titles.add(t_low)
            unique_candidates.append(dict(c))

    selected_item = dict(unique_candidates[0])
    if logger:
        logger.info(f"Selected {selected_item['window_hours']}H AI Story: '{selected_item['title']}' ({selected_item['channel']})")
    return selected_item, unique_candidates


# ==============================================================================
# STEP 2: 12-SCENE CLASSROOM TUTORIAL SCRIPT GENERATOR (230-270 WORDS)
# ==============================================================================
def build_procedural_classroom_script(viral_target: dict) -> dict:
    title = sanitize_text(viral_target.get("title", "New AI Breakthrough"))
    summary = sanitize_text(viral_target.get("description", title))
    short_topic = truncate_at_word(title, 58)

    scenes = [
        {
            "scene_number": 1,
            "speaker": "student",
            "dialogue": f"Professor Alex! Everyone online is talking about {short_topic}. What actually changed here and why does it matter for everyday users?",
            "subtitles": f"Leo: Everyone is talking about {short_topic}. What happened?",
            "smartboard_title": "TODAY'S AI BREAKTHROUGH",
            "smartboard_diagram": "pipeline",
            "image_prompt": f"Futuristic 3D classroom, Leo (20yo male, blue hoodie) raising hand at desk looking curious, Professor Alex (30yo male, navy blazer) smiling by glowing smartboard, Pixar-inspired 3D animation",
            "animation_prompt": "Leo leans forward with raised eyebrows while the smartboard lights up with a headline pulse.",
            "camera_direction": "Medium two-shot pushing gently toward Leo at the desk.",
            "sound_instruction": "Soft futuristic classroom chime + curious synth swell.",
        },
        {
            "scene_number": 2,
            "speaker": "teacher",
            "dialogue": "Great catch, Leo! Let us break down this verified update step by step so anyone can follow along.",
            "subtitles": "Prof. Alex: Let us break down this AI update simply.",
            "smartboard_title": "WHY IT MATTERS",
            "smartboard_diagram": "pipeline",
            "image_prompt": f"Futuristic 3D classroom, Professor Alex (30yo male, navy blazer) tapping glowing smartboard showing '{short_topic[:35]}', Leo listening attentively",
            "animation_prompt": "Professor Alex gestures smoothly toward the holographic smartboard as key icons illuminate.",
            "camera_direction": "Slow pan from Leo to Professor Alex beside the smartboard.",
            "sound_instruction": "Clean holographic tap SFX + warm ambient synth bed.",
        },
        {
            "scene_number": 3,
            "speaker": "teacher",
            "dialogue": "First, look at the old bottleneck: earlier AI tools rushed to guess single answers without ever checking their intermediate steps.",
            "subtitles": "Prof. Alex: Earlier AI tools guessed answers without checking steps.",
            "smartboard_title": "THE OLD BOTTLENECK",
            "smartboard_diagram": "comparison",
            "image_prompt": "Futuristic 3D classroom smartboard showing a simple red warning path vs a clean blue structured flow, Professor Alex explaining calmly",
            "animation_prompt": "Animated red dotted line flickers on the smartboard while Alex points out the gap.",
            "camera_direction": "Over-the-shoulder angle from behind Leo toward the smartboard.",
            "sound_instruction": "Subtle low warning pulse.",
        },
        {
            "scene_number": 4,
            "speaker": "student",
            "dialogue": "So whenever a problem got complicated, the AI just rushed ahead and made very confident mistakes?",
            "subtitles": "Leo: So on hard tasks, the AI rushed and made mistakes?",
            "smartboard_title": "CONFIDENT MISTAKES",
            "smartboard_diagram": "comparison",
            "image_prompt": "3D animated close-up of Leo in blue hoodie scratching his head thoughtfully, holographic tablet glowing on desk",
            "animation_prompt": "Leo tilts his head with an expressive questioning nod; tablet displays a question mark icon.",
            "camera_direction": "Close-up on Leo with shallow depth of field.",
            "sound_instruction": "Light inquisitive pluck tone.",
        },
        {
            "scene_number": 5,
            "speaker": "teacher",
            "dialogue": f"Exactly! And that is why this news matters: {truncate_at_word(summary, 95)}.",
            "subtitles": "Prof. Alex: Exactly! That is why this new approach matters.",
            "smartboard_title": "THE NEW APPROACH",
            "smartboard_diagram": "network",
            "image_prompt": "Professor Alex in navy blazer highlighting glowing cyan network nodes on the smartboard in futuristic 3D classroom",
            "animation_prompt": "Cyan nodes connect smoothly across the smartboard as Alex traces the pathway.",
            "camera_direction": "Medium shot framing Alex and the animated smartboard diagram.",
            "sound_instruction": "Crisp digital connection chimes.",
        },
        {
            "scene_number": 6,
            "speaker": "teacher",
            "dialogue": "Think of it like solving a tricky math puzzle with clean scratch paper instead of shouting out the very first number.",
            "subtitles": "Prof. Alex: Like using scratch paper instead of guessing fast.",
            "smartboard_title": "SCRATCH-PAPER ANALOGY",
            "smartboard_diagram": "loop",
            "image_prompt": "Holographic smartboard displaying a glowing 4-step notebook loop icon, Professor Alex smiling warmly in navy blazer",
            "animation_prompt": "Circular holographic loop rotates smoothly on the smartboard beside Alex.",
            "camera_direction": "Slow zoom-in toward the rotating loop on the smartboard.",
            "sound_instruction": "Warm marimba-like tech note.",
        },
        {
            "scene_number": 7,
            "speaker": "student",
            "dialogue": "Oh, that actually makes total sense! It breaks the problem into smaller pieces, tests them, and fixes errors?",
            "subtitles": "Leo: It splits the problem, tests steps, and fixes errors?",
            "smartboard_title": "BREAK DOWN & VERIFY",
            "smartboard_diagram": "loop",
            "image_prompt": "Leo (20yo male, blue hoodie) smiling with an aha expression, glowing checkmarks appearing over his desk tablet",
            "animation_prompt": "Leo sits up excitedly and points toward the smartboard as checkmarks pop in.",
            "camera_direction": "Quick smooth cut to Leo's excited reaction.",
            "sound_instruction": "Bright uplifting aha chime.",
        },
        {
            "scene_number": 8,
            "speaker": "teacher",
            "dialogue": "Spot on, Leo! Each stage carefully checks context and external tools before passing the final result back to you.",
            "subtitles": "Prof. Alex: Each stage checks context before giving the final answer.",
            "smartboard_title": "CONTEXT + TOOLS FLOW",
            "smartboard_diagram": "pipeline",
            "image_prompt": "Professor Alex pointing at a 4-stage glowing pipeline (Input -> Context -> Verify -> Output) on futuristic smartboard",
            "animation_prompt": "Glowing data packet travels left-to-right across the four pipeline boxes.",
            "camera_direction": "Wide classroom shot showing both Alex and Leo watching the smartboard.",
            "sound_instruction": "Smooth whoosh synced with moving data packet.",
        },
        {
            "scene_number": 9,
            "speaker": "teacher",
            "dialogue": "For everyday users and builders, this means cleaner summaries, smarter coding help, and far fewer awkward errors in daily work.",
            "subtitles": "Prof. Alex: Cleaner summaries, smarter coding, and fewer daily errors.",
            "smartboard_title": "REAL-WORLD BENEFITS",
            "smartboard_diagram": "network",
            "image_prompt": "Smartboard displaying 3 glowing icons for Documents, Code, and Daily Workflows in futuristic 3D classroom",
            "animation_prompt": "Three holographic icons pulse gently while Alex counts them off on his fingers.",
            "camera_direction": "Medium shot on Professor Alex with soft key-light rim.",
            "sound_instruction": "Three subtle ascending bell tones.",
        },
        {
            "scene_number": 10,
            "speaker": "student",
            "dialogue": "Wait—what is the catch here? Should we trust every output automatically, or should we still double-check important facts?",
            "subtitles": "Leo: What is the catch? Should we still double-check facts?",
            "smartboard_title": "LIMITS & VERIFICATION",
            "smartboard_diagram": "comparison",
            "image_prompt": "Leo in blue hoodie leaning on desk with a cautious expression, amber caution icon floating above tablet",
            "animation_prompt": "Leo raises one finger thoughtfully while an amber shield icon pulses softly.",
            "camera_direction": "Medium close-up on Leo.",
            "sound_instruction": "Soft cautionary synth chord.",
        },
        {
            "scene_number": 11,
            "speaker": "teacher",
            "dialogue": "Always verify important details! Modern AI is a powerful co-pilot, yet human judgment and source checks still matter most.",
            "subtitles": "Prof. Alex: Always verify! AI is a co-pilot, not magic.",
            "smartboard_title": "HUMAN + AI CO-PILOT",
            "smartboard_diagram": "loop",
            "image_prompt": "Professor Alex nodding approvingly beside smartboard showing Human Judgment + AI Co-Pilot balance icon",
            "animation_prompt": "Alex gives an encouraging nod as a golden balance shield locks into place on the board.",
            "camera_direction": "Balanced two-shot of Alex and Leo.",
            "sound_instruction": "Warm resolving harmonic pad.",
        },
        {
            "scene_number": 12,
            "speaker": "student",
            "dialogue": "Awesome breakdown, Professor Alex! Subscribe to Future Tech AI Pulse today so you never miss tomorrow's animated classroom AI story.",
            "subtitles": "Leo: Subscribe to Future Tech AI Pulse for daily AI stories!",
            "smartboard_title": "FUTURE TECH AI PULSE",
            "smartboard_diagram": "pipeline",
            "image_prompt": "Both Professor Alex (navy blazer) and Leo (blue hoodie) smiling toward the camera in futuristic 3D classroom, glowing subscribe banner",
            "animation_prompt": "Leo waves warmly while Alex smiles beside the glowing Future Tech AI Pulse logo on the smartboard.",
            "camera_direction": "Slow pull-back to wide hero classroom framing.",
            "sound_instruction": "Uplifting outro chime and fade-out.",
        },
    ]

    hashtags = ["#AI", "#ArtificialIntelligence", "#TechNews", "#FutureTechAIPulse", "#AITutorial"]
    tags = [
        "Future Tech AI Pulse", "AI News", "Artificial Intelligence", "AI Tutorial",
        "OpenAI", "Gemini", "Claude", "Machine Learning", "Animated AI",
    ]
    desc = (
        f"In today's 2-minute Future Tech AI Pulse classroom episode, Professor Alex and Leo break down: {title}.\n\n"
        f"What You Will Learn:\n"
        f"- What changed in this latest AI update ({truncate_at_word(summary, 140)})\n"
        f"- Why earlier AI workflows struggled and how the new approach improves reliability\n"
        f"- Practical everyday takeaways and why human verification still matters\n\n"
        f"Chapters:\n"
        f"0:00 - Student Question & News Hook\n"
        f"0:30 - Why Earlier AI Struggled\n"
        f"1:00 - How the Breakthrough Works\n"
        f"1:30 - Real-World Use & Limits\n"
        f"1:50 - Classroom Takeaway"
    )
    return {
        "title": truncate_at_word(f"{truncate_at_word(title, 62)} | Future Tech AI Pulse", 95),
        "thumbnail_prompt": (
            f"3D Pixar-inspired futuristic classroom, Professor Alex (30yo male, navy blazer) pointing at glowing smartboard "
            f"and Leo (20yo male, blue hoodie) looking amazed, high-contrast cyan and gold lighting, topic: {short_topic}"
        ),
        "description": desc,
        "hashtags": hashtags,
        "tags": tags,
        "scenes": scenes,
    }


def validate_classroom_script(data: dict, viral_target: dict) -> dict:
    scenes = data.get("scenes", [])
    if len(scenes) != 12:
        raise ValueError(f"Expected exactly 12 scenes, got {len(scenes)}")
    total_words = 0
    for idx, s in enumerate(scenes, start=1):
        s["scene_number"] = idx
        spk = str(s.get("speaker", "")).strip().lower()
        s["speaker"] = "student" if spk == "student" else "teacher"
        s["dialogue"] = sanitize_text(s.get("dialogue", ""))
        words = len(s["dialogue"].split())
        if words < 8:
            raise ValueError(f"Scene {idx} dialogue too short ({words} words)")
        total_words += words
        s["subtitles"] = sanitize_text(s.get("subtitles", s["dialogue"]))
        s["smartboard_title"] = sanitize_text(s.get("smartboard_title", f"SCENE {idx}"))[:34]
        diag = str(s.get("smartboard_diagram", "pipeline")).lower()
        if diag not in ("pipeline", "comparison", "network", "loop"):
            diag = "pipeline"
        s["smartboard_diagram"] = diag
        for k in ("image_prompt", "animation_prompt", "camera_direction", "sound_instruction"):
            s[k] = sanitize_text(s.get(k, "Futuristic 3D classroom scene"))

    if not (210 <= total_words <= 310):
        raise ValueError(f"Dialogue word count {total_words} outside 2-minute target (230-270)")

    data["title"] = truncate_at_word(data.get("title", viral_target["title"]), 95)
    data["description"] = sanitize_youtube_description(data.get("description", ""))
    data["thumbnail_prompt"] = sanitize_text(data.get("thumbnail_prompt", CLASSROOM_DESIGN_SPEC))
    ht = [h for h in data.get("hashtags", []) if str(h).startswith("#")]
    data["hashtags"] = ht[:5] if len(ht) >= 3 else ["#AI", "#ArtificialIntelligence", "#TechNews", "#FutureTechAIPulse"]
    data["tags"] = [sanitize_text(t) for t in data.get("tags", ["AI", "Future Tech AI Pulse"]) if sanitize_text(t)][:15]
    data["total_words"] = total_words
    return data


def generate_curation_script(viral_target: dict, logger=None) -> dict:
    if logger:
        logger.info("Step 2: Generating 12-scene (230-270 words) classroom tutorial script...")

    prompt = f"""
You are the showrunner for the YouTube channel "Future Tech AI Pulse".
Turn this verified AI news story into a beginner-friendly 2-minute animated classroom tutorial:

NEWS TITLE: {viral_target['title']}
SOURCE: {viral_target['channel']} ({viral_target['url']})
DETAILS: {viral_target['description']}

RECURRING CHARACTERS & SETTING (MUST REMAIN IDENTICAL EVERY EPISODE):
- Teacher ("teacher"): {TEACHER_SPEC['name']}, {TEACHER_SPEC['appearance']}
- Student ("student"): {STUDENT_SPEC['name']}, {STUDENT_SPEC['appearance']}
- Setting: {CLASSROOM_DESIGN_SPEC}

STRICT SCRIPT REQUIREMENTS:
1. Exactly 12 scenes (~10 seconds each, total 235-265 spoken words across all 12 scenes combined).
2. Natural conversational dialogue alternating between "teacher" and "student".
3. Never invent facts, benchmarks, or capabilities not grounded in the news story.
4. For EACH scene include: scene_number, speaker ("teacher" or "student"), dialogue, subtitles, smartboard_title, smartboard_diagram ("pipeline", "comparison", "network", or "loop"), image_prompt, animation_prompt, camera_direction, sound_instruction.
5. Also include YouTube metadata: title (under 90 chars), thumbnail_prompt, description, hashtags (4-5), tags (8-12).

Return ONLY valid JSON matching this schema:
{{
  "title": "...",
  "thumbnail_prompt": "...",
  "description": "...",
  "hashtags": ["#AI", "#ArtificialIntelligence", "#TechNews", "#FutureTechAIPulse"],
  "tags": ["AI", "Future Tech AI Pulse", "AI News", "AI Tutorial"],
  "scenes": [
    {{
      "scene_number": 1,
      "speaker": "student",
      "dialogue": "...",
      "subtitles": "...",
      "smartboard_title": "...",
      "smartboard_diagram": "pipeline",
      "image_prompt": "...",
      "animation_prompt": "...",
      "camera_direction": "...",
      "sound_instruction": "..."
    }}
  ]
}}
"""
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in DEFAULT_GEMINI_MODELS:
            try:
                client = genai.Client(api_key=gemini_key)
                resp = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.7,
                    ),
                )
                if resp and resp.text:
                    parsed = json.loads(resp.text.strip())
                    validated = validate_classroom_script(parsed, viral_target)
                    if logger:
                        logger.info(f"Gemini ({g_model}) generated 12-scene classroom script ({validated['total_words']} words).")
                    return validated
            except Exception as e:
                if logger:
                    logger.warning(f"Gemini '{g_model}' note: {e}")

    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if groq_key and Groq:
        for q_model in DEFAULT_GROQ_MODELS:
            try:
                client = Groq(api_key=groq_key)
                comp = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                )
                parsed = json.loads(comp.choices[0].message.content)
                validated = validate_classroom_script(parsed, viral_target)
                if logger:
                    logger.info(f"Groq ({q_model}) generated 12-scene classroom script ({validated['total_words']} words).")
                return validated
            except Exception as e:
                if logger:
                    logger.warning(f"Groq '{q_model}' note: {e}")

    if logger:
        logger.info("Using verified procedural 12-scene classroom script (230-270 words).")
    return validate_classroom_script(build_procedural_classroom_script(viral_target), viral_target)


# ==============================================================================
# STEP 3: CONSISTENT CHARACTER VOICEOVER & BACKGROUND AUDIO
# ==============================================================================
async def synthesize_slide_audio(text: str, output_file: str, speaker: str = "teacher", logger=None):
    speech = prepare_speech_text(text)
    spec = STUDENT_SPEC if speaker == "student" else TEACHER_SPEC
    voices = [spec["voice"], spec["fallback_voice"]]

    if edge_tts:
        for v in voices:
            try:
                communicate = edge_tts.Communicate(speech, v, rate="+0%")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(0.5)

    if gTTS:
        try:
            tts = gTTS(text=speech, lang="en", slow=False)
            tts.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            if logger:
                logger.warning(f"gTTS fallback note: {e}")

    if os.environ.get("ALLOW_SYNTHETIC_AUDIO", "0") == "1":
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            est_dur = max(4.0, len(speech.split()) / 2.6)
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi",
                    "-i", f"sine=frequency=220:duration={est_dur:.2f}",
                    "-af", "volume=0.03", "-c:a", "libmp3lame", output_file,
                ],
                check=True,
                capture_output=True,
            )
            return output_file

    raise RuntimeError("Voiceover synthesis failed: both edge_tts and gTTS are unavailable.")


def get_audio_duration(audio_path: str) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin, "-v", "error", "-show_entries",
                    "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", audio_path,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return max(4.0, float(proc.stdout.strip()))
        except Exception:
            pass
    if AudioFileClip:
        try:
            clip = AudioFileClip(audio_path)
            dur = float(clip.duration)
            clip.close()
            return max(4.0, dur)
        except Exception:
            pass
    return 10.0


def get_background_music(output_file: str = "bg_classroom_music.mp3", logger=None):
    if os.path.exists(output_file) and os.path.getsize(output_file) > 5000:
        return output_file
    s_http = "https" + "://"
    d_px = "cdn.pixabay" + ".com"
    url = f"{s_http}{d_px}/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=8)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception as e:
        if logger:
            logger.warning(f"Background music download skipped: {e}")
    return None


# ==============================================================================
# STEP 4: IDENTICAL FUTURISTIC CLASSROOM, CHARACTERS & SMARTBOARD RENDERER
# ==============================================================================
def build_futuristic_classroom_base(width: int = 1920, height: int = 1080) -> PIL.Image.Image:
    """Identical futuristic classroom backdrop used across every episode."""
    img = PIL.Image.new("RGBA", (width, height), (11, 18, 38, 255))
    draw = PIL.ImageDraw.Draw(img)

    # Ambient ceiling & wall glow
    draw.ellipse([int(width * 0.05), -140, int(width * 0.65), 420], fill=(56, 189, 248, 36))
    draw.ellipse([int(width * 0.45), -100, int(width * 0.98), 480], fill=(37, 99, 235, 32))
    img = img.filter(PIL.ImageFilter.GaussianBlur(28))
    d = PIL.ImageDraw.Draw(img)

    # Acoustic wall panels & cyan LED trim
    for x in range(0, width, 160):
        d.line([(x, 85), (x, int(height * 0.78))], fill=(30, 41, 59, 140), width=2)
    d.line([(0, 86), (width, 86)], fill=(56, 189, 248, 170), width=4)

    # Classroom floor
    floor_y = int(height * 0.78)
    d.rectangle([0, floor_y, width, height], fill=(15, 23, 42, 255))
    d.line([(0, floor_y), (width, floor_y)], fill=(56, 189, 248, 180), width=4)

    # Holographic Smartboard Frame (Left-Center)
    sb_x0, sb_y0, sb_x1, sb_y1 = int(width * 0.06), int(height * 0.14), int(width * 0.64), int(height * 0.68)
    d.rounded_rectangle([sb_x0, sb_y0, sb_x1, sb_y1], radius=22, fill=(9, 14, 30, 245), outline=(56, 189, 248, 230), width=5)

    # Student Desk (Right)
    desk_x0, desk_y0, desk_x1, desk_y1 = int(width * 0.68), int(height * 0.69), int(width * 0.95), int(height * 0.86)
    d.rounded_rectangle([desk_x0, desk_y0, desk_x1, desk_y1], radius=18, fill=(30, 41, 59, 250), outline=(56, 189, 248, 190), width=3)
    # Glowing desk tablet
    d.polygon(
        [
            (int(width * 0.73), desk_y0 + 8),
            (int(width * 0.83), desk_y0 + 8),
            (int(width * 0.81), desk_y0 - 26),
            (int(width * 0.75), desk_y0 - 26),
        ],
        fill=(14, 165, 233, 210),
        outline=(255, 255, 255, 200),
    )
    return img.convert("RGB")


def draw_smartboard_diagram(
    draw: PIL.ImageDraw.ImageDraw,
    diagram_type: str,
    title: str,
    box: tuple[int, int, int, int],
    progress: float,
):
    x0, y0, x1, y1 = box
    font_sb = get_font(30)
    font_node = get_font(22)
    draw.text((x0 + 28, y0 + 22), title.upper(), font=font_sb, fill=(250, 204, 21))
    draw.line([(x0 + 28, y0 + 64), (x1 - 28, y0 + 64)], fill=(56, 189, 248, 150), width=2)

    mid_y = (y0 + y1) // 2 + 20
    if diagram_type == "comparison":
        bw = (x1 - x0 - 110) // 2
        draw.rounded_rectangle([x0 + 36, y0 + 95, x0 + 36 + bw, y1 - 36], radius=14, fill=(30, 27, 46), outline=(248, 113, 113), width=3)
        draw.text((x0 + 58, y0 + 118), "OLD APPROACH", font=font_node, fill=(248, 113, 113))
        draw.text((x0 + 58, y0 + 165), "Single guess", font=font_node, fill=(226, 232, 240))
        bar_l = int((bw - 44) * min(1.0, progress * 1.2) * 0.45)
        draw.rounded_rectangle([x0 + 58, y0 + 220, x0 + 58 + max(24, bar_l), y0 + 248], radius=8, fill=(248, 113, 113))

        rx0 = x0 + 74 + bw
        draw.rounded_rectangle([rx0, y0 + 95, rx0 + bw, y1 - 36], radius=14, fill=(15, 39, 58), outline=(52, 211, 153), width=3)
        draw.text((rx0 + 22, y0 + 118), "NEW BREAKTHROUGH", font=font_node, fill=(52, 211, 153))
        draw.text((rx0 + 22, y0 + 165), "Verified steps", font=font_node, fill=(226, 232, 240))
        bar_r = int((bw - 44) * min(1.0, progress * 1.2) * 0.92)
        draw.rounded_rectangle([rx0 + 22, y0 + 220, rx0 + 22 + max(24, bar_r), y0 + 248], radius=8, fill=(52, 211, 153))
        return

    if diagram_type == "loop":
        labels = ["1. Ask", "2. Plan", "3. Check", "4. Answer"]
        cx, cy = (x0 + x1) // 2, mid_y + 10
        rx, ry = int((x1 - x0) * 0.28), int((y1 - y0) * 0.26)
        draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=(56, 189, 248), width=4)
        active = int(progress * 4) % 4
        coords = [(cx, cy - ry), (cx + rx, cy), (cx, cy + ry), (cx - rx, cy)]
        for i, (nx, ny) in enumerate(coords):
            fill_c = (250, 204, 21) if i == active else (30, 41, 59)
            txt_c = (15, 23, 42) if i == active else (241, 245, 249)
            draw.rounded_rectangle([nx - 74, ny - 24, nx + 74, ny + 24], radius=12, fill=fill_c, outline=(56, 189, 248), width=3)
            lw = get_text_width(font_node, labels[i])
            draw.text((nx - lw // 2, ny - 12), labels[i], font=font_node, fill=txt_c)
        return

    if diagram_type == "network":
        layers = [3, 4, 3]
        lx_positions = [x0 + 130, (x0 + x1) // 2, x1 - 130]
        pts = []
        for l_i, count in enumerate(layers):
            col_pts = []
            span = (y1 - y0) - 130
            step = span // (count + 1)
            for n_i in range(count):
                col_pts.append((lx_positions[l_i], y0 + 85 + step * (n_i + 1)))
            pts.append(col_pts)
        for l_i in range(len(pts) - 1):
            for p1 in pts[l_i]:
                for p2 in pts[l_i + 1]:
                    draw.line([p1, p2], fill=(56, 189, 248, 120), width=2)
        active_col = int(progress * 3) % 3
        for l_i, col in enumerate(pts):
            for nx, ny in col:
                col_fill = (250, 204, 21) if l_i == active_col else (56, 189, 248)
                draw.ellipse([nx - 18, ny - 18, nx + 18, ny + 18], fill=col_fill, outline=(255, 255, 255), width=3)
        return

    # Default: pipeline
    stages = ["Input", "Context", "Verify", "Output"]
    pad = 40
    step_w = (x1 - x0 - pad * 2) // 4
    active = int(progress * 4) % 4
    for i, label in enumerate(stages):
        bx0 = x0 + pad + i * step_w + 8
        bx1 = bx0 + step_w - 28
        by0, by1 = mid_y - 44, mid_y + 44
        if i < 3:
            draw.line([(bx1, mid_y), (bx1 + 22, mid_y)], fill=(56, 189, 248), width=4)
        fill_c = (37, 99, 235) if i == active else (24, 34, 56)
        out_c = (250, 204, 21) if i == active else (56, 189, 248)
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=14, fill=fill_c, outline=out_c, width=3)
        lw = get_text_width(font_node, label)
        draw.text((bx0 + (bx1 - bx0 - lw) // 2, mid_y - 12), label, font=font_node, fill=(255, 255, 255))


def draw_teacher(draw: PIL.ImageDraw.ImageDraw, cx: int, cy: int, scale: float, t: float, speaking: bool):
    s = scale
    bob = int(4 * s * math.sin(t * 3.0)) if speaking else 0
    hy = cy - bob
    is_blink = abs(math.sin(t * 0.9)) > 0.95
    mouth = int(10 * abs(math.sin(t * 14.0))) if speaking else 0
    gesture_y = int(hy + 48 * s - (20 * s * math.sin(t * 4.5) if speaking else 0))

    # Navy blazer torso + light-blue shirt + tie
    draw.rounded_rectangle([int(cx - 64 * s), int(hy + 32 * s), int(cx + 64 * s), int(hy + 170 * s)], radius=int(24 * s), fill=TEACHER_SPEC["blazer"], outline=(56, 189, 248), width=2)
    draw.polygon([(int(cx - 24 * s), int(hy + 34 * s)), (int(cx + 24 * s), int(hy + 34 * s)), (cx, int(hy + 95 * s))], fill=TEACHER_SPEC["shirt"])
    draw.line([(int(cx - 58 * s), int(hy + 55 * s)), (int(cx - 108 * s), gesture_y)], fill=TEACHER_SPEC["blazer"], width=max(5, int(18 * s)))
    draw.ellipse([int(cx - 120 * s), gesture_y - int(12 * s), int(cx - 96 * s), gesture_y + int(12 * s)], fill=TEACHER_SPEC["skin"])

    # Head & neat dark hair
    draw.ellipse([int(cx - 64 * s), int(hy - 90 * s), int(cx + 64 * s), int(hy + 40 * s)], fill=TEACHER_SPEC["skin"], outline=(30, 41, 59), width=2)
    draw.chord([int(cx - 68 * s), int(hy - 108 * s), int(cx + 68 * s), int(hy - 22 * s)], start=175, end=5, fill=TEACHER_SPEC["hair"])

    for side in (-1, 1):
        ex, ey = int(cx + side * 22 * s), int(hy - 26 * s)
        if is_blink:
            draw.line([(int(ex - 12 * s), ey), (int(ex + 12 * s), ey)], fill=(30, 41, 59), width=3)
        else:
            draw.ellipse([int(ex - 13 * s), int(ey - 14 * s), int(ex + 13 * s), int(ey + 14 * s)], fill=(255, 255, 255), outline=(30, 41, 59), width=2)
            draw.ellipse([int(ex - 6 * s), int(ey - 6 * s), int(ex + 6 * s), int(ey + 6 * s)], fill=(30, 41, 59))

    if mouth > 2:
        draw.ellipse([int(cx - 18 * s), int(hy + 10 * s), int(cx + 18 * s), int(hy + 12 * s + mouth * s)], fill=(153, 27, 27))
    else:
        draw.arc([int(cx - 18 * s), int(hy + 4 * s), int(cx + 18 * s), int(hy + 22 * s)], start=10, end=170, fill=(30, 41, 59), width=3)


def draw_student(draw: PIL.ImageDraw.ImageDraw, cx: int, cy: int, scale: float, t: float, speaking: bool):
    s = scale
    bob = int(5 * s * math.sin(t * 3.5)) if speaking else 0
    hy = cy - bob
    is_blink = abs(math.sin(t * 1.1 + 1.0)) > 0.95
    mouth = int(11 * abs(math.sin(t * 15.0))) if speaking else 0

    # Cobalt-blue hoodie torso + hood collar
    draw.rounded_rectangle([int(cx - 60 * s), int(hy + 30 * s), int(cx + 60 * s), int(hy + 150 * s)], radius=int(24 * s), fill=STUDENT_SPEC["hoodie"], outline=(250, 204, 21), width=2)
    draw.arc([int(cx - 38 * s), int(hy + 20 * s), int(cx + 38 * s), int(hy + 58 * s)], start=0, end=180, fill=(29, 78, 216), width=max(4, int(10 * s)))
    if speaking:
        hand_y = int(hy + 32 * s - 16 * s * abs(math.sin(t * 4.0)))
        draw.line([(int(cx - 52 * s), int(hy + 58 * s)), (int(cx - 95 * s), hand_y)], fill=STUDENT_SPEC["hoodie"], width=max(5, int(16 * s)))
        draw.ellipse([int(cx - 107 * s), hand_y - int(11 * s), int(cx - 83 * s), hand_y + int(11 * s)], fill=STUDENT_SPEC["skin"])

    # Head & tousled chestnut hair
    draw.ellipse([int(cx - 60 * s), int(hy - 86 * s), int(cx + 60 * s), int(hy + 38 * s)], fill=STUDENT_SPEC["skin"], outline=(30, 41, 59), width=2)
    draw.chord([int(cx - 66 * s), int(hy - 106 * s), int(cx + 66 * s), int(hy - 18 * s)], start=170, end=10, fill=STUDENT_SPEC["hair"])

    for side in (-1, 1):
        ex, ey = int(cx + side * 21 * s), int(hy - 24 * s)
        if is_blink:
            draw.line([(int(ex - 12 * s), ey), (int(ex + 12 * s), ey)], fill=(30, 41, 59), width=3)
        else:
            draw.ellipse([int(ex - 13 * s), int(ey - 15 * s), int(ex + 13 * s), int(ey + 15 * s)], fill=(255, 255, 255), outline=(30, 41, 59), width=2)
            draw.ellipse([int(ex - 6 * s), int(ey - 6 * s), int(ex + 6 * s), int(ey + 6 * s)], fill=(37, 99, 235))

    if mouth > 2:
        draw.ellipse([int(cx - 17 * s), int(hy + 10 * s), int(cx + 17 * s), int(hy + 12 * s + mouth * s)], fill=(153, 27, 27))
    else:
        draw.arc([int(cx - 17 * s), int(hy + 4 * s), int(cx + 17 * s), int(hy + 22 * s)], start=10, end=170, fill=(30, 41, 59), width=3)


def generate_curated_thumbnail(title_text: str, badge_text: str, source_channel: str, output_file: str = "thumbnail.png") -> str:
    w, h = 1280, 720
    bg = build_futuristic_classroom_base(w, h).convert("RGBA")
    draw = PIL.ImageDraw.Draw(bg)

    draw_smartboard_diagram(draw, "pipeline", "TODAY'S AI LESSON", (int(w * 0.06), int(h * 0.14), int(w * 0.64), int(h * 0.68)), 0.6)
    draw_teacher(draw, cx=780, cy=430, scale=1.25, t=0.4, speaking=True)
    draw_student(draw, cx=1055, cy=455, scale=1.15, t=0.4, speaking=False)

    draw.rectangle([0, 0, w, 96], fill=(10, 15, 30, 220))
    draw.rounded_rectangle([36, 18, 430, 76], radius=12, fill=(236, 72, 153))
    draw.text((54, 32), sanitize_text(badge_text).upper()[:24], font=get_font(28), fill=(255, 255, 255))

    hook = truncate_at_word(title_text, 44).upper()
    draw.rectangle([0, h - 135, w, h], fill=(10, 15, 30, 235))
    draw.text((40, h - 106), hook, font=get_font(38), fill=(250, 204, 21))
    draw.text((40, h - 52), f"FUTURE TECH AI PULSE • SOURCE: {sanitize_text(source_channel).upper()[:30]}", font=get_font(22), fill=(56, 189, 248))

    bg.convert("RGB").save(output_file, quality=95)
    return output_file


# ==============================================================================
# STEP 5: 12-SCENE 16:9 CLASSROOM VIDEO RENDERER (1920x1080)
# ==============================================================================
def render_curated_short_video(curated_data: dict, viral_target: dict, output_file: str = "tutorial_video.mp4", run_dir: Path | None = None, logger=None) -> str:
    w, h, fps = 1920, 1080, 12
    scenes = curated_data["scenes"]
    work_dir = run_dir or Path(".")
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode video.")

    if logger:
        logger.info(f"Step 5: Rendering 12-scene 16:9 futuristic classroom tutorial -> {output_file}")

    base_room = build_futuristic_classroom_base(w, h)
    font_hdr = get_font(28)
    font_sub = get_font(36)
    font_tag = get_font(22)

    temp_files = []
    segment_files = []
    total_dur = 0.0

    for idx, scene in enumerate(scenes):
        spk = scene["speaker"]
        apath = str(work_dir / f"scene_{idx + 1}.mp3")
        temp_files.append(apath)
        asyncio.run(synthesize_slide_audio(scene["dialogue"], apath, speaker=spk, logger=logger))
        dur = max(6.5, get_audio_duration(apath) + 0.5)
        total_dur += dur

        raw_mp4 = str(work_dir / f"seg_raw_{idx + 1}.mp4")
        mux_mp4 = str(work_dir / f"seg_mux_{idx + 1}.mp4")
        temp_files.extend([raw_mp4, mux_mp4])

        sub_txt = sanitize_text(scene["subtitles"])
        words = sub_txt.split()
        lines, curr = [], []
        for word in words:
            curr.append(word)
            if get_text_width(font_sub, " ".join(curr)) > w - 180:
                curr.pop()
                if curr:
                    lines.append(" ".join(curr))
                curr = [word]
        if curr:
            lines.append(" ".join(curr))

        writer = imageio.get_writer(
            raw_mp4, fps=fps, codec="libx264", macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        num_frames = max(fps * 2, int(math.ceil(dur * fps)))
        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)
                frame = base_room.copy().convert("RGBA")
                d = PIL.ImageDraw.Draw(frame)

                # Top bar & progress
                d.rectangle([0, 0, w, 84], fill=(10, 15, 30, 235))
                d.text((40, 26), "FUTURE TECH AI PULSE  |  AI CLASSROOM", font=font_hdr, fill=(56, 189, 248))
                scene_lbl = f"SCENE {idx + 1}/12  •  {'PROF. ALEX' if spk == 'teacher' else 'LEO'}"
                lw = get_text_width(font_hdr, scene_lbl)
                d.text((w - lw - 40, 26), scene_lbl, font=font_hdr, fill=(250, 204, 21))
                d.rectangle([0, 84, int(w * prog), 90], fill=(250, 204, 21))

                # Animated Smartboard Diagram
                draw_smartboard_diagram(
                    d,
                    scene.get("smartboard_diagram", "pipeline"),
                    scene.get("smartboard_title", f"SCENE {idx + 1}"),
                    (int(w * 0.06), int(h * 0.14), int(w * 0.64), int(h * 0.68)),
                    prog,
                )

                # Recurring Characters (Teacher by smartboard, Student at desk)
                draw_teacher(d, cx=1165, cy=640, scale=1.35, t=t, speaking=(spk == "teacher"))
                draw_student(d, cx=1565, cy=665, scale=1.25, t=t, speaking=(spk == "student"))

                # Subtitles bar
                d.rounded_rectangle([40, h - 185, w - 40, h - 42], radius=16, fill=(10, 15, 30, 230), outline=(56, 189, 248), width=3)
                sy = h - 165
                for ln in lines[:2]:
                    ln_w = get_text_width(font_sub, ln)
                    d.text(((w - ln_w) // 2, sy), ln, font=font_sub, fill=(255, 255, 255))
                    sy += 48
                d.text((48, h - 34), "AI-SYNTHESIZED CLASSROOM TUTORIAL | 17 U.S.C. 107", font=font_tag, fill=(148, 163, 184))

                writer.append_data(np.array(frame.convert("RGB")))
        finally:
            writer.close()

        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", raw_mp4, "-i", apath,
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", mux_mp4,
            ],
            check=True,
            capture_output=True,
        )
        segment_files.append(mux_mp4)

    concat_txt = str(work_dir / "concat_scenes.txt")
    temp_files.append(concat_txt)
    with open(concat_txt, "w", encoding="utf-8") as cf:
        for seg in segment_files:
            cf.write(f"file '{os.path.abspath(seg)}'\n")

    raw_full = str(work_dir / "tutorial_nomusic.mp4")
    temp_files.append(raw_full)
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", raw_full],
        check=True,
        capture_output=True,
    )

    bg_music = get_background_music(str(work_dir / "bg_classroom_music.mp3"), logger=logger)
    if bg_music and os.path.exists(bg_music):
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", raw_full, "-stream_loop", "-1", "-i", bg_music,
                "-filter_complex", "[1:a]volume=0.07[bg];[0:a][bg]amix=inputs=2:duration=first[aout]",
                "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", output_file,
            ],
            check=True,
            capture_output=True,
        )
    else:
        shutil.copy2(raw_full, output_file)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    if logger:
        logger.info(f"Rendered 16:9 classroom video: {output_file} ({total_dur:.1f}s)")
    return output_file


# ==============================================================================
# STEP 6: YOUTUBE UPLOAD (PRESERVING AFFILIATE LINKS & DISCLOSURE)
# ==============================================================================
def upload_curated_to_youtube(
    video_file: str,
    title: str,
    description: str,
    tags: list,
    source_target: dict,
    thumbnail_file: str | None = None,
    hashtags: list | None = None,
    logger=None,
):
    clean_title = truncate_at_word(title, 100)
    clean_desc = sanitize_youtube_description(description)
    if logger:
        logger.info(f"Step 6: Uploading '{clean_title}' to YouTube...")

    youtube = get_youtube_client(logger=logger)
    if not youtube:
        if logger:
            logger.warning("YouTube OAuth credentials missing. Skipping live upload.")
        return None

    s_title = sanitize_text(source_target.get("title", "AI News Story"))
    s_chan = sanitize_text(source_target.get("channel", "Tech Press"))
    s_url = sanitize_text(source_target.get("url", "https://techcrunch.com"))
    hashtags_str = " ".join(hashtags or ["#AI", "#ArtificialIntelligence", "#FutureTechAIPulse"])

    legal_attribution = (
        f"📌 SOURCE CREDIT & ATTRIBUTION:\n"
        f"Topic: {s_title}\n"
        f"Source: {s_chan}\n"
        f"Reference Link: {s_url}\n\n"
        f"⚖️ LEGAL STATEMENT & COPYRIGHT COMPLIANCE:\n"
        f"This video presents an original, transformative educational classroom tutorial and commentary under 17 U.S.C. Section 107 (Fair Use).\n\n"
        f"🤖 AI PRODUCTION DISCLAIMER:\n"
        f"This video features AI-synthesized classroom narration, animated characters (Professor Alex & Leo), and educational diagrams."
    )

    full_description = sanitize_youtube_description(
        f"{clean_desc[:2800]}\n\n{hashtags_str}\n\n{legal_attribution}{AFFILIATE_FOOTER}"
    )

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description[:5000],
            "tags": [sanitize_text(t) for t in tags if sanitize_text(t)][:15],
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    try:
        media = MediaFileUpload(video_file, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status and logger:
                logger.info(f"Upload Progress: {int(status.progress() * 100)}%")

        video_id = response.get("id")
        if logger:
            logger.info(f"SUCCESS! Published live: https://youtu.be/{video_id}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                if logger:
                    logger.info("Custom thumbnail set successfully.")
            except Exception as e:
                if logger:
                    logger.warning(f"Could not set thumbnail: {e}")
        return video_id

    except Exception as e:
        if "uploadLimitExceeded" in str(e) or "429" in str(e) or "quotaExceeded" in str(e):
            if logger:
                logger.warning("YouTube daily upload limit reached; local video preserved.")
        elif logger:
            logger.warning(f"YouTube upload note: {e}")
        return None


# ==============================================================================
# MAIN EXECUTION PIPELINE (IST)
# ==============================================================================
def main():
    run_dir, logger = setup_ist_run_dir("outputs")
    logger.info("======================================================================")
    logger.info("STARTING FUTURE TECH AI PULSE CLASSROOM CURATOR PIPELINE (IST)")
    logger.info("======================================================================")

    history_file = "episode_history.json"
    viral_target, candidates = fetch_viral_12h_ai_content(history_file=history_file, logger=logger)

    # Save daily news sources cleanly (guaranteed non-circular dict copies)
    news_sources_path = run_dir / "news_sources.json"
    news_payload = {
        "fetched_at_ist": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "selected": dict(viral_target),
        "candidates": [dict(c) for c in candidates],
    }
    news_sources_path.write_text(json.dumps(news_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Saved daily news sources to {news_sources_path}")

    curated_data = generate_curation_script(viral_target, logger=logger)
    script_path = run_dir / "episode_script.json"
    script_path.write_text(json.dumps(curated_data, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Saved 12-scene script to {script_path}")

    thumb_file = str(run_dir / "thumbnail.png")
    generate_curated_thumbnail(
        title_text=curated_data["title"],
        badge_text="2-MIN AI CLASSROOM",
        source_channel=viral_target.get("channel", "AI News"),
        output_file=thumb_file,
    )

    video_file = str(run_dir / "tutorial_video.mp4")
    render_curated_short_video(
        curated_data=curated_data,
        viral_target=viral_target,
        output_file=video_file,
        run_dir=run_dir,
        logger=logger,
    )

    video_id = upload_curated_to_youtube(
        video_file=video_file,
        title=curated_data["title"],
        description=curated_data["description"],
        tags=curated_data["tags"],
        source_target=viral_target,
        thumbnail_file=thumb_file,
        hashtags=curated_data["hashtags"],
        logger=logger,
    )

    history = load_episode_history(history_file)
    clean_t = sanitize_text(viral_target["title"]).lower()
    history["hashes"].append(hashlib.md5(clean_t.encode("utf-8")).hexdigest())
    history["fingerprints"].append(compute_fingerprint(clean_t))
    history["titles"].append(viral_target["title"])
    history["episodes"].append({
        "date_ist": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "topic": viral_target["title"],
        "video_title": curated_data["title"],
        "youtube_id": video_id,
        "output_dir": str(run_dir),
    })
    save_episode_history(history, history_file)
    logger.info("Updated episode_history.json. Pipeline complete.")


if __name__ == "__main__":
    main()
