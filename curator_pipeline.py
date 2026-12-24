# ==============================================================================
# CURATOR PIPELINE: 2-MINUTE ANIMATED AI CLASSROOM TUTORIAL (DAILY IST)
# Future Tech AI Pulse — 12-Scene Teacher & Student Futuristic Classroom Story
# ==============================================================================
import asyncio
import hashlib
import html
import json
import logging
import math
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import imageio
import numpy as np
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFilter
import PIL.ImageFont
import requests

# Global network timeout to prevent CI/CD runner hangs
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
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
except ImportError:
    build = HttpError = MediaFileUpload = Request = Credentials = None


# ==============================================================================
# CONSTANTS: IST TIMEZONE, RECURRING CHARACTERS & FUTURISTIC CLASSROOM
# ==============================================================================
IST_TZ = timezone(timedelta(hours=5, minutes=30))
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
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

TARGET_BRANDS = [
    "OpenAI", "Gemini", "Claude", "Microsoft", "Meta", "Apple",
    "AI", "Artificial Intelligence", "Anthropic", "LLM", "Agent", "Robotics",
]

TEACHER_SPEC = {
    "key": "teacher",
    "name": "Professor Alex",
    "age": 30,
    "appearance": (
        "Friendly 30-year-old male AI educator, neat dark brown hair, warm confident smile, "
        "crisp tailored navy blazer over a light blue collared shirt, standing beside a glowing smartboard"
    ),
    "voice": "en-US-AndrewMultilingualNeural",
    "fallback_voice": "en-US-GuyNeural",
    "skin": (245, 206, 174),
    "hair": (58, 38, 28),
    "outfit": (23, 37, 84),       # Navy blazer
    "shirt": (219, 234, 254),     # Light shirt collar
    "accent": (56, 189, 248),     # Cyan smartboard highlight
}

STUDENT_SPEC = {
    "key": "student",
    "name": "Leo",
    "age": 20,
    "appearance": (
        "Curious 20-year-old male college student, expressive eyes, tousled dark hair, "
        "casual bright blue hoodie, seated at a sleek holographic desk asking questions and reacting"
    ),
    "voice": "en-US-BrianNeural",
    "fallback_voice": "en-US-ChristopherNeural",
    "skin": (250, 215, 186),
    "hair": (30, 41, 59),
    "outfit": (37, 99, 235),      # Blue hoodie
    "hood_trim": (96, 165, 250),
    "accent": (250, 204, 21),     # Amber reaction highlight
}

CLASSROOM_DESIGN_SPEC = (
    "Identical 3D animated futuristic AI classroom in every scene: sleek dark-navy curved walls "
    "with subtle cyan circuit trim, a large glowing holographic smartboard on the left-center wall, "
    "a modern student desk with a floating translucent tablet on the right, warm key lighting, "
    "stylized 3D animation look, clean composition, no watermarks."
)

_FONT_CACHE: dict[tuple[int, bool], PIL.ImageFont.ImageFont] = {}
logger = logging.getLogger("curator_pipeline")


# ==============================================================================
# UTILITIES: IST TIME, LOGGING, SANITIZATION & FONT CACHING
# ==============================================================================
def now_ist() -> datetime:
    return datetime.now(IST_TZ)


def setup_run_environment(base_dir: Path | None = None) -> tuple[Path, Path]:
    """Creates IST date-based output directory and configures console + file logging."""
    root = base_dir or Path(__file__).resolve().parent
    ist_now = now_ist()
    date_folder = ist_now.strftime("%Y-%m-%d_IST")
    run_folder = ist_now.strftime("run_%H%M%S_IST")
    run_dir = root / "outputs" / date_folder / run_folder
    run_dir.mkdir(parents=True, exist_ok=True)
    history_path = root / "episode_history.json"

    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    class ISTFormatter(logging.Formatter):
        def formatTime(self, record, datefmt=None):
            dt = datetime.fromtimestamp(record.created, tz=IST_TZ)
            return dt.strftime(datefmt or "%Y-%m-%d %H:%M:%S IST")

    fmt = ISTFormatter("%(asctime)s | %(levelname)s | %(message)s")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    fh = logging.FileHandler(run_dir / "run.log", encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(sh)
    logger.addHandler(fh)
    return run_dir, history_path


def is_english_text(text: str) -> bool:
    if not text:
        return False
    foreign_chars = 0
    for char in str(text):
        cp = ord(char)
        if cp > 0x024F and unicodedata.category(char).startswith(("L", "N", "M", "S")):
            foreign_chars += 1
    return foreign_chars <= 2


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


def get_font(size: int, bold: bool = True) -> PIL.ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    font = None
    for p in candidates:
        if os.path.exists(p):
            try:
                font = PIL.ImageFont.truetype(p, size)
                break
            except Exception:
                pass
    if font is None:
        font = PIL.ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def get_text_width(font: PIL.ImageFont.ImageFont, text: str) -> int:
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def wrap_lines(font: PIL.ImageFont.ImageFont, text: str, max_width: int) -> list[str]:
    words = sanitize_text(text).split()
    lines, curr = [], []
    for word in words:
        curr.append(word)
        if get_text_width(font, " ".join(curr)) > max_width:
            curr.pop()
            if curr:
                lines.append(" ".join(curr))
            curr = [word]
    if curr:
        lines.append(" ".join(curr))
    return lines or [""]


def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def load_episode_history(history_path: Path) -> dict[str, Any]:
    default = {"hashes": [], "fingerprints": [], "titles": [], "urls": [], "episodes": []}
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in default.items():
                    data.setdefault(k, v)
                return data
        except Exception as exc:
            logger.warning("Could not load episode history (%s); starting fresh.", exc)
    return default


def is_duplicate_topic(
    title: str, url: str, history: dict[str, Any], channel_titles: list[str] | None = None
) -> bool:
    clean = sanitize_text(title).lower()
    t_hash = hashlib.md5(clean.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean)
    if t_hash in history.get("hashes", []) or fp in history.get("fingerprints", []):
        return True
    if url and url in history.get("urls", []):
        return True
    words_a = {w for w in re.findall(r"[a-z0-9]+", clean) if len(w) > 3}
    for prior in list(history.get("titles", [])) + list(channel_titles or []):
        words_b = {w for w in re.findall(r"[a-z0-9]+", sanitize_text(prior).lower()) if len(w) > 3}
        if words_a and words_b and len(words_a & words_b) / min(len(words_a), len(words_b)) >= 0.55:
            return True
    return False


def get_youtube_client():
    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("\"' \t\r\n")
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("\"' \t\r\n")
    rtok = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("\"' \t\r\n")
    if not all([cid, csec, rtok]) or not build:
        return None
    token_url = "https://" + "oauth2.googleapis.com/token"
    creds = Credentials(
        token=None,
        refresh_token=rtok,
        token_uri=token_url,
        client_id=cid,
        client_secret=csec,
        scopes=[YOUTUBE_UPLOAD_SCOPE],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)

# ==============================================================================
# STEP 1: 12-HOUR (EXTENDING TO 24-HOUR) VIRAL AI NEWS DISCOVERY
# ==============================================================================
def _parse_entry_utc(entry: Any) -> datetime | None:
    parsed_tm = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed_tm:
        try:
            return datetime(*parsed_tm[:6], tzinfo=timezone.utc)
        except Exception:
            return None
    return None


def _search_news_window(
    hours: int, history: dict[str, Any], channel_titles: list[str], youtube: Any
) -> list[dict[str, Any]]:
    cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=hours)
    published_after = cutoff_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    items: list[dict[str, Any]] = []

    if youtube is not None:
        try:
            req = youtube.search().list(
                relevanceLanguage="en",
                regionCode="US",
                q="OpenAI OR Gemini OR Claude OR Microsoft AI OR Meta AI OR Apple Intelligence",
                part="snippet",
                type="video",
                order="viewCount",
                publishedAfter=published_after,
                maxResults=8,
            )
            res = req.execute()
            for row in res.get("items", []):
                snip = row.get("snippet", {})
                vid_id = row.get("id", {}).get("videoId")
                title = sanitize_text(snip.get("title", ""))
                url = ("https://" + "www.youtube" + ".com/watch?v=" + str(vid_id)) if vid_id else ""
                if vid_id and is_english_text(title) and not is_duplicate_topic(title, url, history, channel_titles):
                    items.append({
                        "id": vid_id,
                        "title": title,
                        "channel": sanitize_text(snip.get("channelTitle", "AI Creator")),
                        "url": url,
                        "description": sanitize_text(snip.get("description", title))[:350],
                        "published_at": snip.get("publishedAt", f"Last {hours} Hours"),
                        "license_type": "Transformative Educational Commentary",
                        "legal_note": "Original educational breakdown under 17 U.S.C. Section 107.",
                        "window_hours": hours,
                    })
        except Exception as exc:
            logger.warning("YouTube Data API search (%dh) note: %s", hours, exc)

    s_http = "https://"
    rss_feeds = [
        f"{s_http}news.google" + ".com/rss/search?q=OpenAI+OR+Gemini+OR+Claude+OR+Microsoft+AI+OR+Meta+AI+OR+Apple+AI+when:1d&hl=en-US&gl=US&ceid=US:en",
        f"{s_http}techcrunch" + ".com/category/artificial-intelligence/feed/",
        f"{s_http}venturebeat" + ".com/category/ai/feed/",
        f"{s_http}www.theverge" + ".com/rss/ai-artificial-intelligence/index.xml",
    ]
    brand_kws = [b.lower() for b in TARGET_BRANDS]

    if feedparser:
        for feed_url in rss_feeds:
            try:
                parsed = feedparser.parse(feed_url)
                for entry in parsed.entries[:8]:
                    pub_dt = _parse_entry_utc(entry)
                    if pub_dt and pub_dt < cutoff_utc:
                        continue
                    title = sanitize_text(entry.get("title", ""))
                    if not title or len(title) < 18 or not is_english_text(title):
                        continue
                    link = sanitize_text(entry.get("link", ""))
                    summary = sanitize_text(entry.get("summary", title))[:350]
                    blob = f"{title} {summary}".lower()
                    if not any(kw in blob for kw in brand_kws):
                        continue
                    if is_duplicate_topic(title, link, history, channel_titles):
                        continue
                    items.append({
                        "id": f"rss_{compute_fingerprint(link or title)}",
                        "title": title,
                        "channel": sanitize_text(entry.get("author", "Tech Press Digest")),
                        "url": link,
                        "description": summary,
                        "published_at": pub_dt.astimezone(IST_TZ).strftime("%Y-%m-%d %H:%M IST")
                        if pub_dt else f"Last {hours} Hours",
                        "license_type": "Transformative Editorial Digest",
                        "legal_note": "Original educational synthesis under 17 U.S.C. Section 107.",
                        "window_hours": hours,
                    })
            except Exception as exc:
                logger.warning("RSS fetch note (%s): %s", feed_url, exc)

    return items


def fetch_viral_12h_ai_content(
    history: dict[str, Any] | None = None,
    channel_titles: list[str] | None = None,
) -> dict[str, Any]:
    """
    Searches verified viral AI news from the last 12 hours across OpenAI, Gemini,
    Claude, Microsoft, Meta, Apple, and emerging AI tools; extends to 24 hours if needed.
    """
    logger.info("Step 1: Scanning verified AI news from the last 12 hours...")
    history = history or {"hashes": [], "fingerprints": [], "titles": [], "urls": []}
    ch_titles = list(channel_titles or [])
    youtube = None
    try:
        youtube = get_youtube_client()
        if youtube and not ch_titles:
            mine = youtube.search().list(part="snippet", forMine=True, maxResults=25, type="video").execute()
            ch_titles = [it.get("snippet", {}).get("title", "") for it in mine.get("items", [])]
    except Exception as exc:
        logger.warning("Could not fetch channel history: %s", exc)

    candidates = _search_news_window(12, history, ch_titles, youtube)
    window_used = 12
    if not candidates:
        logger.info("No unseen 12-hour AI news found; extending search window to 24 hours...")
        candidates = _search_news_window(24, history, ch_titles, youtube)
        window_used = 24

    if not candidates:
        logger.warning("External news feeds returned no candidates; using verified evergreen AI topic.")
        candidates = [{
            "id": f"evergreen_{now_ist().strftime('%Y%m%d')}",
            "title": "How Reasoning Models and AI Agents Verify Answers Step-by-Step",
            "channel": "Future Tech AI Research",
            "url": "https://" + "arxiv.org/abs/2210.03629",
            "description": "How modern OpenAI, Gemini, and Claude architectures combine tool use with verification.",
            "published_at": now_ist().strftime("%Y-%m-%d %H:%M IST"),
            "license_type": "Transformative Educational Commentary",
            "legal_note": "Original educational tutorial under 17 U.S.C. Section 107.",
            "window_hours": window_used,
        }]

    selected = candidates[0]
    selected["_all_candidates"] = candidates[:10]
    selected["_search_window_hours"] = window_used
    logger.info("Selected %dH AI Story: '%s' (%s)", window_used, selected["title"], selected["channel"])
    return selected

# ==============================================================================
# STEP 2: 12-SCENE (230-270 WORDS) TEACHER & STUDENT TUTORIAL SCRIPT
# ==============================================================================
def build_procedural_classroom_script(viral_target: dict[str, Any]) -> dict[str, Any]:
    title_orig = sanitize_text(viral_target.get("title", "New AI Breakthrough"))
    desc_orig = sanitize_text(viral_target.get("description", title_orig))
    short_topic = truncate_at_word(title_orig, 55)
    t_app = TEACHER_SPEC["appearance"]
    s_app = STUDENT_SPEC["appearance"]

    scene_blueprints = [
        ("student", "WHAT JUST HAPPENED IN AI?", "WAIT... DID AI JUST DO THAT?!",
         f"Professor Alex! Everyone across tech feeds is talking about {short_topic} right now. What actually changed today?",
         "Medium shot of Leo leaning forward at his desk with a surprised expression."),
        ("teacher", "TODAY'S BREAKTHROUGH", "BREAKING DOWN THE NEWS",
         f"Great question, Leo! In the last few hours, {desc_orig[:90]} sparked huge excitement across the AI community.",
         "Slow push-in toward Professor Alex gesturing toward the glowing smartboard."),
        ("student", "IS THIS JUST HYPE?", "WHY DOES THIS MATTER?",
         "Hold on, Professor—we see major AI headlines every single week. Why does this specific release matter for everyday users?",
         "Cut to Leo tilting his head curiously as holographic question icons float."),
        ("teacher", "THE CORE PROBLEM", "WHY OLD TOOLS STRUGGLED",
         "Previously, standard AI models rushed to guess an answer in one quick pass without checking facts or testing logic.",
         "Pan across smartboard showing a single-pass arrow hitting a warning icon."),
        ("teacher", "STEP-BY-STEP WORKFLOW", "HOW THE NEW SYSTEM WORKS",
         "This new approach breaks complex tasks into clear steps, inspects each intermediate clue, and connects safely to live tools.",
         "Zoom onto smartboard displaying a four-node glowing pipeline diagram."),
        ("student", "REAL-WORLD ANALOGY", "LIKE AN OPEN-BOOK LAB!",
         "Oh, I get it! Instead of guessing blindly from memory, the AI checks a verified notebook before answering us?",
         "Over-the-shoulder shot from Leo toward the smartboard glowing in gold."),
        ("teacher", "CHECKING THE EVIDENCE", "ACCURACY OVER GUESSING",
         "Exactly right! By grounding every response in real evidence, engineering teams cut silly mistakes and solve multi-step problems reliably.",
         "Teacher taps the smartboard, lighting up green verification checkmarks."),
        ("student", "WHO CAN USE THIS?", "DEVELOPERS & CREATORS",
         "That sounds super helpful for students, solo coders, and digital creators. Who actually benefits most from this breakthrough today?",
         "Medium close-up of Leo taking notes on his translucent tablet."),
        ("teacher", "PRACTICAL IMPACT", "FASTER DAILY WORKFLOWS",
         "Everyday builders can automate deep research, debug tricky software faster, and turn messy technical reports into clear summaries in seconds.",
         "Wide classroom shot showing floating productivity icons between Alex and Leo."),
        ("student", "ANY CATCH OR RISKS?", "WHAT ARE THE LIMITS?",
         "Wait a second—does that mean AI is completely foolproof now, or do humans still need to double-check every result?",
         "Close-up of Leo raising a cautious finger with a thoughtful expression."),
        ("teacher", "STAYING IN CONTROL", "HUMAN REVIEW MATTERS",
         "Always double-check! Even advanced models can inherit noisy data, so human judgment, clear guardrails, and careful testing stay essential.",
         "Medium shot of Professor Alex nodding warmly with a shield icon on the board."),
        ("student", "KEY TAKEAWAY", "SUBSCRIBE FOR DAILY AI!",
         "That makes total sense, Professor! Subscribe to Future Tech AI Pulse so we never miss tomorrow's two-minute AI classroom lesson!",
         "Hero wide shot of Professor Alex and Leo smiling in the futuristic classroom."),
    ]

    scenes = []
    for idx, (speaker, board_txt, badge_txt, dialogue, cam) in enumerate(scene_blueprints, start=1):
        char_desc = t_app if speaker == "teacher" else s_app
        start_s = (idx - 1) * 10
        end_s = idx * 10
        scenes.append({
            "scene_number": idx,
            "timestamps": f"0:{start_s:02d} - 0:{end_s:02d}",
            "duration_seconds": 10.0,
            "speaker": speaker,
            "badge": badge_txt,
            "smartboard_text": board_txt,
            "dialogue": dialogue,
            "subtitles": dialogue,
            "image_prompt": (
                f"{CLASSROOM_DESIGN_SPEC} Focus on {char_desc}. "
                f"Smartboard displays '{board_txt}'. Scene {idx} of 12."
            ),
            "animation_prompt": (
                f"Smooth 3D character animation: {'Professor Alex points at the smartboard and speaks warmly' if speaker == 'teacher' else 'Leo reacts expressively from his desk and speaks'}. "
                "Subtle holographic particle drift and smartboard glow."
            ),
            "camera_direction": cam,
            "sound_instruction": (
                "Soft futuristic synth bed; subtle digital chime at scene start; clear conversational voice."
            ),
            "highlight_word": re.findall(r"[A-Za-z]{5,}", dialogue)[0] if re.findall(r"[A-Za-z]{5,}", dialogue) else "AI",
        })

    clean_t = truncate_at_word(title_orig, 58)
    return {
        "title": f"{clean_t} Explained Simply | Future Tech AI Pulse",
        "thumbnail_prompt": (
            f"{CLASSROOM_DESIGN_SPEC} Teacher ({t_app}) pointing at a glowing smartboard reading '{short_topic[:24]}', "
            f"Student ({s_app}) looking amazed, high-contrast stylized 3D thumbnail."
        ),
        "description": (
            f"In today's 2-minute animated classroom tutorial on Future Tech AI Pulse, Professor Alex and Leo "
            f"break down the latest AI news: {title_orig}.\n\n"
            f"What You Will Learn:\n"
            f"- What changed in the last {viral_target.get('window_hours', 12)} hours\n"
            f"- Why older AI workflows struggled and how this breakthrough works\n"
            f"- Practical benefits, real-world limits, and how to verify AI outputs\n\n"
            f"Source: {viral_target.get('channel', 'Tech Press')} ({viral_target.get('url', '')})"
        ),
        "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTechAIPulse", "#AINews"],
        "tags": [
            "Future Tech AI Pulse", "AI News", "Artificial Intelligence", "AI Tutorial",
            "OpenAI", "Gemini", "Claude", "Microsoft AI", "Meta AI", "Apple AI", "Machine Learning",
        ],
        "badge_text": "2-MIN AI CLASSROOM",
        "scenes": scenes,
    }


def validate_classroom_script(data: dict[str, Any], viral_target: dict[str, Any]) -> dict[str, Any]:
    scenes = data.get("scenes", [])
    if len(scenes) != 12:
        raise ValueError(f"Expected 12 scenes, got {len(scenes)}")
    total_words = 0
    for idx, sc in enumerate(scenes, start=1):
        dlg = sanitize_text(sc.get("dialogue", ""))
        if not dlg:
            raise ValueError(f"Scene {idx} has empty dialogue")
        sc["dialogue"] = dlg
        sc["subtitles"] = sanitize_text(sc.get("subtitles") or dlg)
        sc["speaker"] = "teacher" if str(sc.get("speaker", "")).lower() == "teacher" else "student"
        sc["scene_number"] = idx
        sc["duration_seconds"] = float(sc.get("duration_seconds", 10.0))
        sc["smartboard_text"] = sanitize_text(sc.get("smartboard_text") or sc.get("badge") or f"PART {idx}")
        sc["badge"] = sanitize_text(sc.get("badge") or f"SCENE {idx}/12")
        sc["image_prompt"] = sanitize_text(sc.get("image_prompt") or CLASSROOM_DESIGN_SPEC)
        sc["animation_prompt"] = sanitize_text(sc.get("animation_prompt") or "Smooth 3D classroom dialogue animation.")
        sc["camera_direction"] = sanitize_text(sc.get("camera_direction") or "Smooth medium classroom shot.")
        sc["sound_instruction"] = sanitize_text(sc.get("sound_instruction") or "Subtle futuristic synth bed.")
        total_words += len(dlg.split())

    if not (210 <= total_words <= 300):
        raise ValueError(f"Dialogue word count {total_words} outside acceptable 2-minute range (target 230-270)")

    data["title"] = truncate_at_word(data.get("title", viral_target["title"]), 95)
    data["description"] = sanitize_youtube_description(data.get("description", viral_target["description"]))
    data["hashtags"] = [h if str(h).startswith("#") else f"#{h}" for h in data.get("hashtags", [])][:5]
    if len(data["hashtags"]) < 3:
        data["hashtags"] = ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTechAIPulse"]
    data["tags"] = [sanitize_text(t) for t in data.get("tags", []) if sanitize_text(t)][:15]
    data["total_spoken_words"] = total_words
    return data


def generate_curation_script(viral_target: dict[str, Any]) -> dict[str, Any]:
    """Generates a 12-scene (~120s, 230-270 word) Teacher & Student classroom tutorial script."""
    logger.info("Step 2: Generating 12-scene (230-270 words) classroom tutorial script...")
    prompt = f"""
You are the showrunner and AI educator for the YouTube channel "Future Tech AI Pulse".
Turn this verified recent AI news story into a beginner-friendly 2-minute animated classroom tutorial.

NEWS STORY:
- Title: {viral_target['title']}
- Source: {viral_target['channel']} ({viral_target['url']})
- Summary: {viral_target['description']}

RECURRING CHARACTERS & SETTING (MUST REMAIN IDENTICAL IN EVERY SCENE):
- Classroom: {CLASSROOM_DESIGN_SPEC}
- "teacher": {TEACHER_SPEC['name']} — {TEACHER_SPEC['appearance']}
- "student": {STUDENT_SPEC['name']} — {STUDENT_SPEC['appearance']}

STRICT SCRIPT REQUIREMENTS:
1. Exactly 12 scenes (~10 seconds each = ~120 seconds total).
2. Total spoken words across all 12 scenes MUST be between 230 and 270 words (approx 19-23 words per scene).
3. Alternate naturally between "student" (asks beginner questions/reacts) and "teacher" (explains clearly on the smartboard).
4. 100% English, accurate, beginner-friendly, zero invented benchmarks, no HTML tags or angle brackets.
5. Include per scene: scene_number, timestamps, duration_seconds, speaker ("teacher" or "student"), badge, smartboard_text (max 5 words), dialogue, subtitles, image_prompt, animation_prompt, camera_direction, sound_instruction, highlight_word.
6. Include YouTube metadata: title (<= 85 chars), thumbnail_prompt, description (150-250 words), hashtags (5), tags (10-12), badge_text.

Return ONLY valid JSON matching this schema.
"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in DEFAULT_GEMINI_MODELS:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.7),
                )
                if response and response.text:
                    parsed = json.loads(response.text.strip())
                    validated = validate_classroom_script(parsed, viral_target)
                    logger.info("Gemini (%s) generated valid 12-scene script (%d words).", g_model, validated["total_spoken_words"])
                    return validated
            except Exception as exc:
                logger.warning("Gemini '%s' note: %s", g_model, exc)

    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if groq_key and Groq:
        for q_model in DEFAULT_GROQ_MODELS:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                )
                raw = completion.choices[0].message.content
                validated = validate_classroom_script(json.loads(raw), viral_target)
                logger.info("Groq (%s) generated valid 12-scene script (%d words).", q_model, validated["total_spoken_words"])
                return validated
            except Exception as exc:
                logger.warning("Groq '%s' note: %s", q_model, exc)

    logger.info("Using verified procedural 12-scene classroom script (230-270 words).")
    return validate_classroom_script(build_procedural_classroom_script(viral_target), viral_target)

# ==============================================================================
# STEP 3: CONSISTENT TEACHER & STUDENT VOICEOVER + AUDIO UTILITIES
# ==============================================================================
async def synthesize_slide_audio(text: str, output_file: str, speaker: str = "teacher") -> str:
    spec = TEACHER_SPEC if speaker == "teacher" else STUDENT_SPEC
    clean = sanitize_text(text)
    voices = [spec["voice"], spec["fallback_voice"]]

    if edge_tts:
        for attempt in range(3):
            v = voices[attempt % len(voices)]
            try:
                comm = edge_tts.Communicate(clean, v, rate="+2%")
                await comm.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(0.8)

    if gTTS:
        try:
            tts = gTTS(text=clean, lang="en", slow=False)
            tts.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as exc:
            logger.warning("gTTS fallback note: %s", exc)

    if os.environ.get("ALLOW_SYNTHETIC_AUDIO") == "1":
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            dur = max(4.0, len(clean.split()) / 2.3)
            freq = 180 if speaker == "teacher" else 240
            subprocess.run(
                [ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur:.2f}",
                 "-af", "volume=0.04", "-c:a", "libmp3lame", output_file],
                check=True, capture_output=True,
            )
            return output_file

    raise RuntimeError("TTS synthesis failed (set ALLOW_SYNTHETIC_AUDIO=1 only for offline testing).")


def get_audio_duration(audio_path: str) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            proc = subprocess.run(
                [ffprobe_bin, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
                capture_output=True, text=True, check=True,
            )
            return max(3.5, float(proc.stdout.strip()))
        except Exception:
            pass
    if AudioFileClip is not None:
        try:
            clip = AudioFileClip(audio_path)
            dur = float(clip.duration)
            clip.close()
            return max(3.5, dur)
        except Exception:
            pass
    return 10.0


def get_background_music(output_file: str = "bg_classroom_music.mp3") -> str | None:
    if os.path.exists(output_file) and os.path.getsize(output_file) > 5000:
        return output_file
    s_http = "https://"
    url = s_http + "cdn.pixabay" + ".com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception as exc:
        logger.warning("Background music download skipped: %s", exc)
    return None


# ==============================================================================
# STEP 4: FUTURISTIC CLASSROOM, RECURRING 3D CHARACTERS & THUMBNAIL RENDERING
# ==============================================================================
def generate_procedural_background(width: int = 1920, height: int = 1080) -> PIL.Image.Image:
    """Renders the identical futuristic AI classroom backdrop used across every episode."""
    img = PIL.Image.new("RGBA", (width, height), (11, 17, 36, 255))
    draw = PIL.ImageDraw.Draw(img)

    draw.ellipse([-120, -100, int(width * 0.45), int(height * 0.65)], fill=(30, 64, 175, 85))
    draw.ellipse([int(width * 0.55), 80, width + 120, int(height * 0.8)], fill=(14, 116, 144, 75))
    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    fg = PIL.ImageDraw.Draw(img)

    floor_y = int(height * 0.78)
    fg.rectangle([0, floor_y, width, height], fill=(15, 23, 42, 245))
    fg.line([(0, floor_y), (width, floor_y)], fill=(56, 189, 248, 210), width=4)

    for gx in range(0, width, 120):
        fg.line([(gx, 90), (gx, floor_y)], fill=(56, 189, 248, 18), width=1)
    for gy in range(120, floor_y, 90):
        fg.line([(0, gy), (width, gy)], fill=(56, 189, 248, 18), width=1)

    sb_x0, sb_y0, sb_x1, sb_y1 = int(width * 0.08), int(height * 0.16), int(width * 0.60), int(height * 0.64)
    fg.rounded_rectangle([sb_x0, sb_y0, sb_x1, sb_y1], radius=24, fill=(15, 23, 42, 235), outline=(56, 189, 248), width=5)
    fg.rounded_rectangle([sb_x0 + 18, sb_y0 + 18, sb_x1 - 18, sb_y0 + 68], radius=12, fill=(30, 58, 138, 210))

    desk_x0, desk_y0, desk_x1, desk_y1 = int(width * 0.66), int(height * 0.72), int(width * 0.94), int(height * 0.85)
    fg.rounded_rectangle([desk_x0, desk_y0, desk_x1, desk_y1], radius=18, fill=(30, 41, 59, 245), outline=(96, 165, 250), width=3)
    return img.convert("RGB")


def _draw_teacher(draw: PIL.ImageDraw.ImageDraw, cx: int, cy: int, scale: float, t: float, speaking: bool):
    sp = TEACHER_SPEC
    s = scale
    bob = int(4 * s * math.sin(t * 2.5))
    y = cy + bob
    blink = abs(math.sin(t * 0.85)) > 0.95
    mouth = int((12 if speaking else 2) * abs(math.sin(t * 14.0)))
    arm_wave = int(18 * s * math.sin(t * 3.5)) if speaking else 0

    draw.rounded_rectangle([int(cx - 72 * s), int(y + 42 * s), int(cx + 72 * s), int(y + 185 * s)],
                           radius=int(24 * s), fill=sp["outfit"], outline=sp["accent"], width=3)
    draw.polygon([(int(cx - 26 * s), int(y + 44 * s)), (int(cx + 26 * s), int(y + 44 * s)), (cx, int(y + 108 * s))],
                 fill=sp["shirt"])
    draw.line([(int(cx - 62 * s), int(y + 72 * s)), (int(cx - 125 * s), int(y + 48 * s - arm_wave))],
              fill=sp["outfit"], width=max(6, int(18 * s)))
    draw.ellipse([int(cx - 138 * s), int(y + 34 * s - arm_wave), int(cx - 110 * s), int(y + 62 * s - arm_wave)], fill=sp["skin"])

    draw.ellipse([int(cx - 62 * s), int(y - 78 * s), int(cx + 62 * s), int(y + 48 * s)],
                 fill=sp["skin"], outline=(15, 23, 42), width=3)
    draw.chord([int(cx - 66 * s), int(y - 96 * s), int(cx + 66 * s), int(y - 18 * s)], start=175, end=5, fill=sp["hair"])

    for side in (-1, 1):
        ex, ey = int(cx + side * 22 * s), int(y - 18 * s)
        if blink:
            draw.line([(ex - 12, ey), (ex + 12, ey)], fill=(15, 23, 42), width=3)
        else:
            draw.ellipse([ex - 12, ey - 14, ex + 12, ey + 14], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.ellipse([ex - 6, ey - 7, ex + 6, ey + 7], fill=(30, 58, 138))
    if mouth > 3:
        draw.ellipse([int(cx - 18 * s), int(y + 14 * s), int(cx + 18 * s), int(y + 16 * s + mouth * s)], fill=(153, 27, 27))
    else:
        draw.arc([int(cx - 18 * s), int(y + 6 * s), int(cx + 18 * s), int(y + 26 * s)], start=10, end=170, fill=(15, 23, 42), width=3)


def _draw_student(draw: PIL.ImageDraw.ImageDraw, cx: int, cy: int, scale: float, t: float, speaking: bool):
    sp = STUDENT_SPEC
    s = scale
    bob = int(5 * s * math.sin(t * 3.0))
    y = cy + bob
    blink = abs(math.sin(t * 0.92 + 0.5)) > 0.95
    mouth = int((12 if speaking else 2) * abs(math.sin(t * 14.5)))
    hand_lift = int(20 * s * abs(math.sin(t * 4.0))) if speaking else 0

    draw.rounded_rectangle([int(cx - 66 * s), int(y + 38 * s), int(cx + 66 * s), int(y + 168 * s)],
                           radius=int(24 * s), fill=sp["outfit"], outline=sp["hood_trim"], width=3)
    draw.arc([int(cx - 42 * s), int(y + 26 * s), int(cx + 42 * s), int(y + 68 * s)], start=0, end=180, fill=sp["hood_trim"], width=5)
    draw.line([(int(cx - 56 * s), int(y + 68 * s)), (int(cx - 95 * s), int(y + 22 * s - hand_lift))],
              fill=sp["outfit"], width=max(6, int(16 * s)))
    draw.ellipse([int(cx - 108 * s), int(y + 8 * s - hand_lift), int(cx - 82 * s), int(y + 34 * s - hand_lift)], fill=sp["skin"])

    draw.ellipse([int(cx - 58 * s), int(y - 74 * s), int(cx + 58 * s), int(y + 44 * s)],
                 fill=sp["skin"], outline=(15, 23, 42), width=3)
    draw.chord([int(cx - 64 * s), int(y - 96 * s), int(cx + 64 * s), int(y - 16 * s)], start=170, end=10, fill=sp["hair"])

    for side in (-1, 1):
        ex, ey = int(cx + side * 20 * s), int(y - 16 * s)
        if blink:
            draw.line([(ex - 11, ey), (ex + 11, ey)], fill=(15, 23, 42), width=3)
        else:
            draw.ellipse([ex - 12, ey - 14, ex + 12, ey + 14], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.ellipse([ex - 6, ey - 7, ex + 6, ey + 7], fill=(15, 23, 42))
    if mouth > 3:
        draw.ellipse([int(cx - 16 * s), int(y + 12 * s), int(cx + 16 * s), int(y + 14 * s + mouth * s)], fill=(153, 27, 27))
    else:
        draw.arc([int(cx - 16 * s), int(y + 4 * s), int(cx + 16 * s), int(y + 24 * s)], start=10, end=170, fill=(15, 23, 42), width=3)


def generate_curated_thumbnail(
    title_text: str,
    badge_text: str,
    source_channel: str,
    output_file: str = "thumbnail.png",
) -> str:
    logger.info("Step 4: Generating 16:9 classroom tutorial thumbnail -> %s", output_file)
    w, h = 1280, 720
    img = generate_procedural_background(w, h)
    draw = PIL.ImageDraw.Draw(img)

    _draw_teacher(draw, cx=420, cy=410, scale=1.25, t=0.4, speaking=True)
    _draw_student(draw, cx=1050, cy=450, scale=1.15, t=0.6, speaking=False)

    font_badge = get_font(28)
    font_title = get_font(54)
    font_credit = get_font(22)

    draw.rectangle([14, 14, w - 14, h - 14], outline=(56, 189, 248), width=6)
    b_txt = sanitize_text(badge_text).upper()
    bw = get_text_width(font_badge, b_txt) + 36
    draw.rounded_rectangle([120, 128, 120 + bw, 178], radius=10, fill=(236, 72, 153))
    draw.text((138, 138), b_txt, font=font_badge, fill=(255, 255, 255))

    lines = wrap_lines(font_title, sanitize_text(title_text).upper(), 610)
    y = 210
    for idx, line in enumerate(lines[:3]):
        col = (250, 204, 21) if idx == 0 else (255, 255, 255)
        draw.text((120, y), line, font=font_title, fill=col)
        y += 66

    c_txt = f"FUTURE TECH AI PULSE  |  SOURCE: {sanitize_text(source_channel).upper()}"
    cw = get_text_width(font_credit, c_txt) + 32
    draw.rounded_rectangle([(w - cw) // 2, h - 68, (w + cw) // 2, h - 26], radius=8, fill=(15, 23, 42))
    draw.text(((w - cw) // 2 + 16, h - 58), c_txt, font=font_credit, fill=(56, 189, 248))

    img.save(output_file, quality=95)
    logger.info("Thumbnail saved: %s", output_file)
    return output_file


def render_curated_short_video(
    curated_data: dict[str, Any],
    viral_target: dict[str, Any],
    output_file: str = "tutorial_video.mp4",
    run_dir: Path | None = None,
) -> str:
    """Renders the 12-scene (~2-minute) 16:9 futuristic classroom Teacher & Student video."""
    logger.info("Step 5: Rendering 12-scene 16:9 futuristic classroom tutorial -> %s", output_file)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode video.")

    w, h, fps = 1920, 1080, 12
    scenes = curated_data["scenes"]
    work_dir = run_dir or Path(".")
    base_room = generate_procedural_background(w, h)

    font_hdr = get_font(28)
    font_board = get_font(44)
    font_sub = get_font(38)
    font_small = get_font(22)

    temp_files: list[str] = []
    segment_files: list[str] = []
    total_dur = 0.0

    for idx, sc in enumerate(scenes, start=1):
        speaker = sc.get("speaker", "teacher")
        dialogue = sc["dialogue"]
        apath = str(work_dir / f"voice_scene_{idx:02d}.mp3")
        temp_files.append(apath)
        asyncio.run(synthesize_slide_audio(dialogue, apath, speaker=speaker))
        dur = max(6.0, get_audio_duration(apath) + 0.4)
        total_dur += dur

        board_lines = wrap_lines(font_board, sc["smartboard_text"].upper(), int(w * 0.46))
        sub_lines = wrap_lines(font_sub, sc["subtitles"], w - 260)
        hl_word = sanitize_text(sc.get("highlight_word", "")).lower()

        raw_mp4 = str(work_dir / f"seg_raw_{idx:02d}.mp4")
        mux_mp4 = str(work_dir / f"seg_mux_{idx:02d}.mp4")
        temp_files.extend([raw_mp4, mux_mp4])

        writer = imageio.get_writer(
            raw_mp4, fps=fps, codec="libx264", macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        num_frames = max(fps * 2, int(math.ceil(dur * fps)))
        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)
                frame = base_room.copy()
                draw = PIL.ImageDraw.Draw(frame)

                draw.rectangle([0, 0, w, 86], fill=(10, 15, 32))
                draw.text((40, 26), "FUTURE TECH AI PULSE  |  AI CLASSROOM", font=font_hdr, fill=(56, 189, 248))
                sc_label = f"SCENE {idx}/12  •  {sc['badge'].upper()}"
                sw = get_text_width(font_hdr, sc_label)
                draw.text((w - sw - 40, 26), sc_label, font=font_hdr, fill=(250, 204, 21))

                draw.text((int(w * 0.10), int(h * 0.185)), f"TOPIC: {sc['badge'][:34].upper()}", font=font_hdr, fill=(255, 255, 255))
                by = int(h * 0.28)
                for b_line in board_lines[:4]:
                    draw.text((int(w * 0.10), by), b_line, font=font_board, fill=(250, 204, 21))
                    by += 58

                _draw_teacher(draw, cx=int(w * 0.56), cy=int(h * 0.58), scale=1.18, t=t, speaking=(speaker == "teacher"))
                _draw_student(draw, cx=int(w * 0.80), cy=int(h * 0.61), scale=1.12, t=t, speaking=(speaker == "student"))

                spk_name = TEACHER_SPEC["name"] if speaker == "teacher" else STUDENT_SPEC["name"]
                draw.rounded_rectangle([90, h - 220, w - 90, h - 58], radius=16, fill=(10, 15, 30), outline=(56, 189, 248), width=3)
                draw.rounded_rectangle([120, h - 242, 410, h - 196], radius=10,
                                       fill=(236, 72, 153) if speaker == "teacher" else (37, 99, 235))
                draw.text((138, h - 234), spk_name.upper(), font=font_small, fill=(255, 255, 255))

                sy = h - 184
                for s_line in sub_lines[:2]:
                    lx = 120
                    for tok in s_line.split():
                        col = (250, 204, 21) if (hl_word and hl_word in tok.lower()) else (248, 250, 252)
                        draw.text((lx, sy), tok + " ", font=font_sub, fill=col)
                        lx += get_text_width(font_sub, tok + " ")
                    sy += 52

                draw.rectangle([0, 86, int(w * prog), 92], fill=(250, 204, 21))
                writer.append_data(np.array(frame))
        finally:
            writer.close()

        subprocess.run(
            [ffmpeg_bin, "-y", "-i", raw_mp4, "-i", apath, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", mux_mp4],
            check=True, capture_output=True,
        )
        segment_files.append(mux_mp4)

    concat_txt = str(work_dir / "concat_list.txt")
    temp_files.append(concat_txt)
    with open(concat_txt, "w", encoding="utf-8") as cf:
        for seg in segment_files:
            cf.write(f"file '{os.path.abspath(seg)}'\n")

    merged_mp4 = str(work_dir / "merged_no_bgm.mp4")
    temp_files.append(merged_mp4)
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", merged_mp4],
        check=True, capture_output=True,
    )

    bg_music = get_background_music(str(work_dir / "bg_classroom_music.mp3"))
    if bg_music and os.path.exists(bg_music):
        try:
            subprocess.run(
                [ffmpeg_bin, "-y", "-i", merged_mp4, "-stream_loop", "-1", "-i", bg_music,
                 "-filter_complex", "[1:a]volume=0.08[bg];[0:a][bg]amix=inputs=2:duration=first[aout]",
                 "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", output_file],
                check=True, capture_output=True,
            )
        except Exception as exc:
            logger.warning("Background music mix skipped (%s); using voiceover-only audio.", exc)
            shutil.copy(merged_mp4, output_file)
    else:
        shutil.copy(merged_mp4, output_file)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    logger.info("Rendered 16:9 classroom video: %s (%.1fs)", output_file, total_dur)
    return output_file


# ==============================================================================
# STEP 6: YOUTUBE DATA API V3 UPLOAD WITH LEGAL ATTRIBUTION
# ==============================================================================
def upload_curated_to_youtube(
    video_file: str,
    title: str,
    description: str,
    tags: list[str],
    source_target: dict[str, Any],
    thumbnail_file: str | None = None,
) -> str | None:
    clean_title = truncate_at_word(title, 100)
    clean_desc = sanitize_youtube_description(description)
    logger.info("Step 6: Uploading '%s' to YouTube...", clean_title)

    youtube = None
    try:
        youtube = get_youtube_client()
    except Exception as exc:
        logger.warning("YouTube OAuth initialization failed (%s).", exc)
    if not youtube:
        logger.warning("YouTube OAuth credentials missing. Skipping live upload.")
        return None

    s_title = strip_html_and_angles(source_target.get("title", "AI News"))
    s_chan = strip_html_and_angles(source_target.get("channel", "Tech Press"))
    s_url = strip_html_and_angles(source_target.get("url", ""))
    s_lic = strip_html_and_angles(source_target.get("license_type", "Transformative Educational Commentary"))

    legal_block = (
        f"\n\nSOURCE CREDIT & ATTRIBUTION:\n"
        f"Topic: {s_title}\nSource: {s_chan}\nLink: {s_url}\nLicense: {s_lic}\n\n"
        "LEGAL & AI DISCLOSURE:\n"
        "This 3D animated classroom tutorial presents transformative educational commentary under 17 U.S.C. Section 107 "
        "using AI-synthesized voices and animated characters."
    )
    full_description = sanitize_youtube_description(f"{clean_desc[:3600]}{legal_block}")[:5000]
    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description,
            "tags": [sanitize_text(t) for t in tags if sanitize_text(t)][:15],
            "categoryId": "28",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }

    try:
        media = MediaFileUpload(video_file, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info("Upload Progress: %d%%", int(status.progress() * 100))
        video_id = response.get("id")
        logger.info("Published live: https://youtu.be/%s", video_id)

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                logger.info("Custom thumbnail set successfully.")
            except Exception as exc:
                logger.warning("Could not set thumbnail: %s", exc)
        return video_id
    except Exception as exc:
        if "uploadLimitExceeded" in str(exc) or "429" in str(exc) or "quotaExceeded" in str(exc):
            logger.warning("YouTube daily upload quota reached; local video preserved.")
        else:
            logger.error("YouTube upload failed: %s", exc)
        return None


# ==============================================================================
# MAIN EXECUTION PIPELINE (DAILY IST FOLDER + HISTORY PERSISTENCE)
# ==============================================================================
def main():
    run_dir, history_path = setup_run_environment()
    logger.info("STARTING FUTURE TECH AI PULSE CLASSROOM CURATOR PIPELINE (IST)")
    history = load_episode_history(history_path)

    viral_target = fetch_viral_12h_ai_content(history=history)
    sources_path = run_dir / "news_sources.json"
    sources_path.write_text(
        json.dumps(
            {
                "fetched_at_ist": now_ist().isoformat(),
                "search_window_hours": viral_target.get("_search_window_hours", 12),
                "selected_story": {k: v for k, v in viral_target.items() if not k.startswith("_")},
                "all_candidates": viral_target.get("_all_candidates", []),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    curated_data = generate_curation_script(viral_target)
    script_path = run_dir / "episode_script.json"
    script_path.write_text(json.dumps(curated_data, indent=2), encoding="utf-8")

    thumb_file = str(run_dir / "thumbnail.png")
    generate_curated_thumbnail(
        title_text=curated_data["title"],
        badge_text=curated_data.get("badge_text", "2-MIN AI CLASSROOM"),
        source_channel=viral_target.get("channel", "Tech Press"),
        output_file=thumb_file,
    )

    video_file = str(run_dir / "tutorial_video.mp4")
    render_curated_short_video(curated_data, viral_target, output_file=video_file, run_dir=run_dir)

    video_id = upload_curated_to_youtube(
        video_file=video_file,
        title=curated_data["title"],
        description=f"{curated_data['description']}\n\n{' '.join(curated_data['hashtags'])}",
        tags=curated_data["tags"],
        source_target=viral_target,
        thumbnail_file=thumb_file,
    )

    clean_t = sanitize_text(viral_target["title"]).lower()
    history["hashes"].append(hashlib.md5(clean_t.encode("utf-8")).hexdigest())
    history["fingerprints"].append(compute_fingerprint(clean_t))
    history["titles"].append(viral_target["title"])
    if viral_target.get("url"):
        history["urls"].append(viral_target["url"])
    history["episodes"].append({
        "timestamp_ist": now_ist().isoformat(),
        "topic": viral_target["title"],
        "video_title": curated_data["title"],
        "youtube_id": video_id,
        "output_dir": str(run_dir),
    })
    history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    logger.info("PIPELINE COMPLETE | Output folder: %s", run_dir)


if __name__ == "__main__":
    main()
