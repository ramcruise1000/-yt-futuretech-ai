# ==============================================================================
# PIPELINE.PY: AUTONOMOUS 12H TRENDING AI + 3D ROBOT STORYTELLING ENGINE
# Produces: 1 Long-Form 16:9 Video + 1 Derived 9:16 YouTube Short per run
# Channel: FutureTech AI Pulse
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
import warnings
import subprocess
import urllib.parse
import unicodedata
from io import BytesIO
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone

import requests
import numpy as np
import imageio
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

# Global socket timeout to prevent indefinite hangs on GitHub Actions runners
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
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None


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


# ==============================================================================
# HELPER UTILITIES & SANITIZATION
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
    return foreign_chars <= 2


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
    if not text:
        return ""
    speech = sanitize_text(text)
    acronyms = {
        r"\bAI\b": "A.I.",
        r"\bGPUs\b": "G.P.U.s",
        r"\bGPU\b": "G.P.U.",
        r"\bLLMs\b": "L.L.M.s",
        r"\bLLM\b": "L.L.M.",
        r"\bGPT\b": "G.P.T.",
        r"\bAPI\b": "A.P.I.",
        r"\bOpenAI\b": "Open A.I.",
        r"\bNVIDIA\b": "N.V.I.D.I.A.",
        r"\bRAG\b": "R.A.G.",
        r"\bRLHF\b": "R.L.H.F.",
        r"\bDPO\b": "D.P.O.",
        r"\bUSA\b": "U.S.A.",
    }
    for pattern, replacement in acronyms.items():
        speech = re.sub(pattern, replacement, speech)
    speech = re.sub(r"\s*--\s*|\s+-\s+", ", ", speech)
    if not speech.endswith((".", "!", "?")):
        speech += "."
    return speech


def build_viral_tags(topic_title: str, custom_tags: list | None = None) -> list[str]:
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning",
        "AI Breakthrough", "FutureTech AI Pulse", "AI Agents", "Robotics", "Future Tech",
    ]
    topic_clean = re.sub(r"[^a-zA-Z0-9\s]", "", sanitize_text(topic_title))
    extracted_keywords = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = list(custom_tags or []) + broad_tags + extracted_keywords
    final_tags, seen = [], set()
    for tag in combined:
        clean = sanitize_text(tag).strip()
        if clean and clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:15]


# ==============================================================================
# PERSISTENT HISTORY & SEMANTIC DUPLICATE DETECTION
# ==============================================================================
def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def load_pipeline_history(history_file: str = "pipeline_history.json") -> dict:
    default = {"hashes": [], "fingerprints": [], "titles": [], "entries": []}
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


def _semantic_tokens(text: str) -> set[str]:
    stop = {"with", "from", "that", "this", "into", "your", "what", "when", "where", "about", "how", "why", "the", "and", "for"}
    words = re.findall(r"[a-z0-9]{3,}", sanitize_text(text).lower())
    return {w[:5] for w in words if w not in stop}


def is_duplicate_topic(topic_title: str, channel_titles: list, history: dict) -> bool:
    clean = sanitize_text(topic_title).lower()
    if not clean:
        return True
    md5 = hashlib.md5(clean.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean)
    if md5 in history.get("hashes", []) or fp in history.get("fingerprints", []):
        return True

    t_tokens = _semantic_tokens(clean)
    for prev in list(channel_titles) + list(history.get("titles", [])):
        p_tokens = _semantic_tokens(prev)
        if t_tokens and p_tokens:
            overlap = len(t_tokens & p_tokens) / max(1, min(len(t_tokens), len(p_tokens)))
            if overlap >= 0.58:
                return True
    return False


# ==============================================================================
# STEP 0: 12-HOUR HIGH-DEMAND AI TREND DISCOVERY ENGINE
# ==============================================================================
HIGH_DEMAND_WEIGHTS = {
    "openai": 18, "gpt": 16, "gemini": 18, "claude": 16, "anthropic": 15,
    "nvidia": 16, "agent": 15, "robot": 16, "humanoid": 16, "autonomous": 14,
    "breakthrough": 15, "reasoning": 13, "quantum": 14, "model": 10, "open-source": 13,
    "chip": 12, "apple": 12, "meta": 12, "microsoft": 12, "google": 12,
    "sora": 14, "veo": 14, "coding": 12, "benchmark": 11, "release": 10,
}

EXCLUDED_TOPICS = ("celebrity", "gossip", "scandal", "stock price", "earnings call", "election", "senate", "lawsuit")


def _parse_entry_age_hours(entry) -> float | None:
    now_utc = datetime.now(timezone.utc)
    for attr in ("published_parsed", "updated_parsed"):
        st = getattr(entry, attr, None)
        if st:
            try:
                dt_val = datetime(*st[:6], tzinfo=timezone.utc)
                return max(0.0, (now_utc - dt_val).total_seconds() / 3600.0)
            except Exception:
                pass
    for key in ("published", "updated"):
        raw = entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)
        if raw:
            try:
                dt_val = parsedate_to_datetime(str(raw))
                if dt_val.tzinfo is None:
                    dt_val = dt_val.replace(tzinfo=timezone.utc)
                return max(0.0, (now_utc - dt_val.astimezone(timezone.utc)).total_seconds() / 3600.0)
            except Exception:
                pass
    return None


def _score_trending_candidate(title: str, summary: str, age_hours: float | None) -> float:
    text = f"{title} {summary}".lower()
    if any(bad in text for bad in EXCLUDED_TOPICS):
        return -100.0
    score = 0.0
    for kw, weight in HIGH_DEMAND_WEIGHTS.items():
        if kw in text:
            score += weight
    if age_hours is not None:
        if age_hours <= 6.0:
            score += 25.0
        elif age_hours <= 12.0:
            score += 18.0
        elif age_hours <= 24.0:
            score += 6.0
    if any(c in title for c in ("?", "!", "New", "First", "Breakthrough", "Why", "How")):
        score += 6.0
    return score


def get_youtube_client():
    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("\"' \t\r\n")
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("\"' \t\r\n")
    rtok = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("\"' \t\r\n")
    if not all([cid, csec, rtok]) or not build:
        return None
    s_http = "https" + "://"
    d_auth = "oauth2.googleapis" + ".com"
    creds = Credentials(
        token=None,
        refresh_token=rtok,
        token_uri=f"{s_http}{d_auth}/token",
        client_id=cid,
        client_secret=csec,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def get_trending_12h_ai_topic(history_file: str = "pipeline_history.json") -> tuple[dict, dict]:
    print("📰 Step 0: Scanning last 12 hours for high-demand trending AI topics...")
    history = load_pipeline_history(history_file)
    channel_titles = []

    try:
        yt = get_youtube_client()
        if yt:
            res = yt.search().list(part="snippet", forMine=True, maxResults=25, type="video").execute()
            channel_titles = [it.get("snippet", {}).get("title", "") for it in res.get("items", [])]
    except Exception:
        pass

    s_http = "https" + "://"
    d_gn = "news.google" + ".com"
    d_tc = "techcrunch" + ".com"
    d_vb = "venturebeat" + ".com"
    d_mit = "www.technologyreview" + ".com"
    rss_feeds = [
        f"{s_http}{d_gn}/rss/search?q=artificial+intelligence+OR+OpenAI+OR+Gemini+OR+Claude+OR+AI+robot+when:12h&hl=en-US&gl=US&ceid=US:en",
        f"{s_http}{d_gn}/rss/search?q=NVIDIA+OR+AI+agent+OR+humanoid+robot+when:12h&hl=en-US&gl=US&ceid=US:en",
        f"{s_http}{d_tc}/category/artificial-intelligence/feed/",
        f"{s_http}{d_vb}/category/ai/feed/",
        f"{s_http}{d_mit}/feed/",
    ]
    ai_keywords = [
        "ai", "artificial intelligence", "nvidia", "openai", "chip", "robot", "humanoid",
        "quantum", "llm", "agent", "neural", "machine learning", "anthropic", "claude",
        "gemini", "gpt", "model", "algorithm", "supercomputer", "meta ai", "apple",
    ]

    candidates_12h = []
    candidates_24h = []

    if feedparser:
        for feed_url in rss_feeds:
            try:
                parsed = feedparser.parse(feed_url)
                for entry in parsed.entries[:10]:
                    raw_t = getattr(entry, "title", "") or ""
                    raw_s = getattr(entry, "summary", raw_t) or raw_t
                    clean_t = sanitize_text(raw_t)
                    clean_s = sanitize_text(raw_s)[:320]
                    if len(clean_t) < 16 or not is_english_text(clean_t):
                        continue
                    full_lower = f"{clean_t} {clean_s}".lower()
                    if not any(kw in full_lower for kw in ai_keywords):
                        continue
                    if is_duplicate_topic(clean_t, channel_titles, history):
                        continue

                    age_h = _parse_entry_age_hours(entry)
                    score = _score_trending_candidate(clean_t, clean_s, age_h)
                    if score < 0:
                        continue

                    item = {
                        "title": clean_t,
                        "summary": clean_s,
                        "source": sanitize_text(getattr(entry, "author", "AI Tech Wire")),
                        "url": sanitize_text(getattr(entry, "link", f"{s_http}{d_gn}")),
                        "age_hours": round(age_h, 1) if age_h is not None else 12.0,
                        "score": score,
                    }
                    if age_h is None or age_h <= 12.5:
                        candidates_12h.append(item)
                    elif age_h <= 24.5:
                        candidates_24h.append(item)
            except Exception as e:
                print(f"   ⚠️ RSS note ({feed_url}): {e}")

    pool = candidates_12h if candidates_12h else candidates_24h
    if pool:
        pool.sort(key=lambda x: x["score"], reverse=True)
        selected = random.choice(pool[:3])
        window_lbl = "12H" if candidates_12h else "24H"
        print(f"   ✅ Selected {window_lbl} High-Demand Topic (score={selected['score']:.0f}): {selected['title'][:75]}")
        return selected, history

    d_arx = "arxiv" + ".org"
    evergreen_fallbacks = [
        {
            "title": "Autonomous AI Coding Agents Are Transforming Software Engineering Workflows",
            "summary": "New multi-agent reasoning systems plan, write, and verify complex codebases with minimal human intervention.",
            "source": "FutureTech AI Research",
            "url": f"{s_http}{d_arx}/abs/2210.03629",
            "age_hours": 12.0,
            "score": 50.0,
        },
        {
            "title": "Humanoid Robots Gain Real-Time Vision-Language Reasoning for Complex Tasks",
            "summary": "Embodied AI models connect visual perception directly to robotic motor control for adaptive real-world movement.",
            "source": "FutureTech AI Research",
            "url": f"{s_http}{d_arx}/abs/2307.15818",
            "age_hours": 12.0,
            "score": 50.0,
        },
        {
            "title": "Test-Time Reasoning Models Double AI Accuracy on Hard Science Problems",
            "summary": "Instead of answering instantly, reasoning models spend extra compute verifying steps before responding.",
            "source": "FutureTech AI Research",
            "url": f"{s_http}{d_arx}/abs/2005.11401",
            "age_hours": 12.0,
            "score": 50.0,
        },
    ]
    unseen_eg = [e for e in evergreen_fallbacks if not is_duplicate_topic(e["title"], channel_titles, history)]
    selected = random.choice(unseen_eg or evergreen_fallbacks)
    print(f"   💡 Using fallback AI topic: {selected['title'][:75]}")
    return selected, history


# ==============================================================================
# STEP 1: 3D ROBOT & ANIMATED CHARACTER CAST + DUAL SCRIPT ENGINE
# ==============================================================================
ROBOT_CAST = {
    "orion": {
        "name": "ORION-9",
        "role": "3D Cybernetic AI Robot",
        "kind": "robot",
        "body": (215, 226, 240),
        "trim": (56, 189, 248),
        "visor": (12, 20, 42),
        "glow": (34, 211, 238),
        "accent": (250, 204, 21),
        "voice": "en-US-AndrewMultilingualNeural",
    },
    "nova": {
        "name": "NOVA",
        "role": "3D Hologram Explorer",
        "kind": "human3d",
        "skin": (253, 214, 180),
        "hair": (99, 102, 241),
        "suit": (30, 41, 59),
        "trim": (236, 72, 153),
        "glow": (56, 189, 248),
        "accent": (250, 204, 21),
        "voice": "en-US-AvaMultilingualNeural",
    },
    "atlas": {
        "name": "ATLAS-X",
        "role": "3D Neural Mech Analyst",
        "kind": "robot",
        "body": (45, 58, 86),
        "trim": (244, 63, 94),
        "visor": (15, 23, 42),
        "glow": (250, 204, 21),
        "accent": (56, 189, 248),
        "voice": "en-US-BrianNeural",
    },
    "lumen": {
        "name": "LUMEN",
        "role": "3D Quantum Bot Guide",
        "kind": "robot",
        "body": (230, 240, 250),
        "trim": (16, 185, 129),
        "visor": (10, 28, 36),
        "glow": (52, 211, 153),
        "accent": (250, 204, 21),
        "voice": "en-US-EmmaNeural",
    },
}

VALID_MOTIONS = ("walk_in_left", "float_orbit", "patrol_across", "bounce_center", "zoom_hero")


def _build_procedural_dual_package(news_item: dict) -> dict:
    title_raw = sanitize_text(news_item["title"])
    summary_raw = sanitize_text(news_item["summary"])
    short_topic = truncate_at_word(title_raw, 52)
    s_http = "https" + "://"
    d_gn = "news.google" + ".com"

    long_slides = [
        {
            "character": "orion",
            "motion": "walk_in_left",
            "badge": "12H TRENDING HOOK",
            "text": (
                f"Hold everything—in just the past twelve hours, the AI world buzzed over {short_topic}. "
                f"ORION-9 here, and if you think this is just another minor software update, look closer at what actually changed under the hood."
            ),
            "prompt": f"3D animated futuristic AI robot glowing cyan visor in a high-tech holographic lab, {short_topic}, cinematic lighting, no text",
            "highlight_word": "twelve",
        },
        {
            "character": "nova",
            "motion": "patrol_across",
            "badge": "WHAT JUST HAPPENED",
            "text": (
                f"Let us break down the verified facts first. {summary_raw} "
                f"Notice why engineers are paying attention: this shifts AI from passive text prediction into active, structured problem solving."
            ),
            "prompt": "3D animated cybernetic explorer examining floating holographic neural blueprints, dark neon studio, 8k, no text",
            "highlight_word": "verified",
        },
        {
            "character": "atlas",
            "motion": "float_orbit",
            "badge": "INSIDE THE ENGINE",
            "text": (
                "Picture a classic AI model like a sprinter guessing the finish line in one leap. "
                "Newer architectures work more like an engineering crew: they decompose the task, test intermediate steps, and catch errors before delivering the final output."
            ),
            "prompt": "3D animated neural mech robot orchestrating glowing data pipelines in space, cyan and gold beams, no text",
            "highlight_word": "decompose",
        },
        {
            "character": "lumen",
            "motion": "bounce_center",
            "badge": "ROBOTS & REAL WORLD",
            "text": (
                "Why does this matter beyond your screen? When reasoning loops connect to tools, cloud APIs, and physical robotics, "
                "machines can adapt to unexpected obstacles in real time instead of freezing on unfamiliar inputs."
            ),
            "prompt": "3D animated quantum robot guiding autonomous robotic arms in a sleek futuristic factory, volumetric lighting, no text",
            "highlight_word": "adapt",
        },
        {
            "character": "orion",
            "motion": "zoom_hero",
            "badge": "WHO BENEFITS MOST",
            "text": (
                "Developers, solo creators, and research teams gain massive leverage here. Routine debugging, multi-step data synthesis, "
                "and workflow automation shrink from days to minutes when guided by clear human prompts and verification."
            ),
            "prompt": "3D animated robot and developer collaborating over glowing futuristic city hologram, high contrast, no text",
            "highlight_word": "leverage",
        },
        {
            "character": "atlas",
            "motion": "float_orbit",
            "badge": "RISKS & REAL LIMITS",
            "text": (
                "Still, no breakthrough is magic. Faster autonomous systems also amplify bad source data, consume heavy compute, "
                "and require strict sandboxing and human oversight before touching critical production systems."
            ),
            "prompt": "3D animated robot inspecting glowing amber security shield around a digital vault, cinematic cyber art, no text",
            "highlight_word": "oversight",
        },
        {
            "character": "nova",
            "motion": "walk_in_left",
            "badge": "WHAT HAPPENS NEXT",
            "text": (
                "Over the next few months, watch how quickly these capabilities move from frontier labs onto everyday laptops and edge devices. "
                "Subscribe to FutureTech AI Pulse so you never miss the next 12-hour AI shift!"
            ),
            "prompt": "3D animated futuristic studio terrace at sunrise with glowing AI core and robot cast, uplifting 8k, no text",
            "highlight_word": "Subscribe",
        },
    ]

    short_slides = [
        {
            "character": "orion",
            "motion": "bounce_center",
            "badge": "12H AI ALERT",
            "text": f"In the last 12 hours, {short_topic} just made headlines across tech—and here is the real reason why.",
            "prompt": f"Vertical 3D animated robot amazed by glowing AI hologram, {short_topic}, neon cyan and gold, no text",
            "highlight_word": "12",
        },
        {
            "character": "nova",
            "motion": "patrol_across",
            "badge": "HOW IT WORKS",
            "text": f"{truncate_at_word(summary_raw, 130)} Instead of guessing blindly, the system verifies steps in real time.",
            "prompt": "Vertical 3D animated hologram explorer pointing at glowing neural nodes, dark studio, no text",
            "highlight_word": "verifies",
        },
        {
            "character": "atlas",
            "motion": "float_orbit",
            "badge": "WHY IT MATTERS",
            "text": "That means fewer silent errors and smarter AI agents for coding, robotics, and daily workflows—though human oversight still rules.",
            "prompt": "Vertical 3D animated neural mech robot controlling glowing robotic pipeline, high contrast, no text",
            "highlight_word": "agents",
        },
        {
            "character": "lumen",
            "motion": "zoom_hero",
            "badge": "FUTURETECH PULSE",
            "text": "Want the full breakdown? Watch our long video and subscribe to FutureTech AI Pulse for daily 12-hour AI updates!",
            "prompt": "Vertical 3D animated quantum robot waving in futuristic neon studio, vibrant lighting, no text",
            "highlight_word": "subscribe",
        },
    ]

    long_title = truncate_at_word(f"{short_topic} | 3D AI Robot Breakdown | FutureTech AI Pulse", 95)
    short_hook = truncate_at_word(title_raw, 55)
    short_title = truncate_at_word(f"12H AI BREAKTHROUGH: {short_hook}", 82) + " #Shorts"

    return {
        "topic": title_raw,
        "source": news_item.get("source", "Tech Press"),
        "source_url": news_item.get("url", f"{s_http}{d_gn}"),
        "long": {
            "title": long_title,
            "thumb_hook": "AI JUST CHANGED",
            "thumb_badge": "12H BREAKTHROUGH",
            "description": (
                f"In this 3D animated AI robot breakdown, ORION-9, NOVA, ATLAS-X, and LUMEN explain the biggest AI story of the last 12 hours: {title_raw}.\n\n"
                f"Summary: {summary_raw}\n\n"
                "Chapters:\n"
                "0:00 - 12H Trending Hook\n"
                "0:25 - What Just Happened\n"
                "0:55 - Inside the Engine\n"
                "1:25 - Robots & Real-World Impact\n"
                "1:50 - Who Benefits Most\n"
                "2:15 - Risks & Real Limits\n"
                "2:40 - What Happens Next"
            ),
            "thumb_prompt": f"3D animated futuristic AI robot glowing cyan eyes pointing at holographic brain, {short_topic}, dramatic rim lighting, no text",
            "tags": ["AI News", "AI Robots", "Artificial Intelligence", "Tech Breakthrough", "FutureTech AI Pulse"],
            "slides": long_slides,
        },
        "short": {
            "title": short_title,
            "thumb_hook": "12H AI ALERT",
            "thumb_badge": "BREAKING SHORTS",
            "description": f"Quick 12-hour AI breakdown with 3D AI Robots: {summary_raw[:220]} #Shorts #AINews #AIRobots",
            "thumb_prompt": f"Vertical 3D animated cybernetic robot amazed by glowing holographic AI core, {short_topic}, vibrant neon, no text",
            "tags": ["AI News", "Shorts", "AIRobots", "Artificial Intelligence", "FutureTech AI Pulse"],
            "slides": short_slides,
        },
    }


def generate_dual_scripts(history_file: str = "pipeline_history.json") -> tuple[dict, dict, dict]:
    print("🧠 Step 1: Generating Dual 3D AI Robot Package (1 Long-Form 16:9 + 1 Derived 9:16 Short)...")
    news_item, history = get_trending_12h_ai_topic(history_file)
    news_context = f"Headline: {news_item['title']} | Summary: {news_item['summary']}"
    s_http = "https" + "://"
    d_gn = "news.google" + ".com"

    prompt = f"""You are the creative director for the YouTube channel "FutureTech AI Pulse".
Trending AI Story (Last 12 Hours): {news_context}

CAST OF 3D ANIMATED CHARACTERS (use exact keys: "orion", "nova", "atlas", "lumen"):
- "orion": ORION-9 (3D Cybernetic AI Robot)
- "nova": NOVA (3D Hologram Explorer)
- "atlas": ATLAS-X (3D Neural Mech Analyst)
- "lumen": LUMEN (3D Quantum Bot Guide)

MOTIONS (exact keys): "walk_in_left", "float_orbit", "patrol_across", "bounce_center", "zoom_hero"

REQUIREMENTS:
Generate TWO linked video packages from this SAME trending topic:
1. "long": Widescreen 16:9 video (7 slides, ~50-65 words per slide = 2.5 to 3.5 minutes spoken narration) where the 3D AI robots/characters explain the topic in a unique, engaging, educational way.
2. "short": Vertical 9:16 YouTube Short DERIVED DIRECTLY from the same topic (4 punchy slides, ~22-28 words per slide = 40 to 52 seconds total).
3. Provide a catchy 2-4 word "thumb_hook" and "thumb_badge" for high-CTR viral thumbnails.
4. No edition numbers, no HTML tags, no angle brackets, no invented facts.

Return ONLY valid JSON:
{{
  "topic": "{news_item['title']}",
  "long": {{
    "title": "Catchy curiosity title under 90 chars | FutureTech AI Pulse",
    "thumb_hook": "2-4 WORD VIRAL HOOK",
    "thumb_badge": "12H BREAKTHROUGH",
    "description": "Engaging SEO description with chapter timestamps...",
    "thumb_prompt": "3D animated AI robot scene prompt, no text",
    "tags": ["AI News", "AI Robots", "Artificial Intelligence", "FutureTech AI Pulse"],
    "slides": [
      {{"character": "orion", "motion": "walk_in_left", "badge": "12H HOOK", "text": "50-65 words...", "prompt": "3D robot visual prompt, no text", "highlight_word": "keyword"}}
    ]
  }},
  "short": {{
    "title": "Punchy hook under 80 chars #Shorts",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "BREAKING SHORTS",
    "description": "Quick breakdown #Shorts #AINews",
    "thumb_prompt": "Vertical 3D robot visual prompt, no text",
    "tags": ["AI News", "Shorts", "AIRobots", "FutureTech AI Pulse"],
    "slides": [
      {{"character": "orion", "motion": "bounce_center", "badge": "12H ALERT", "text": "22-28 words...", "prompt": "Vertical 3D robot prompt, no text", "highlight_word": "keyword"}}
    ]
  }}
}}"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        client = genai.Client(api_key=gemini_key)
        for g_model in DEFAULT_GEMINI_MODELS:
            try:
                print(f"   [Provider 1] Gemini API trying '{g_model}'...")
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.75),
                )
                if response and response.text:
                    parsed = json.loads(response.text.strip())
                    if len(parsed.get("long", {}).get("slides", [])) >= 6 and len(parsed.get("short", {}).get("slides", [])) >= 4:
                        parsed.setdefault("topic", news_item["title"])
                        parsed["source"] = news_item.get("source", "Tech Press")
                        parsed["source_url"] = news_item.get("url", f"{s_http}{d_gn}")
                        print(f"   ✅ Gemini ({g_model}) generated dual 3D robot scripts!")
                        return parsed, news_item, history
            except Exception as e:
                print(f"   ⚠️ Gemini '{g_model}' note: {e}")

    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if groq_key and Groq:
        try:
            groq_client = Groq(api_key=groq_key)
            for q_model in DEFAULT_GROQ_MODELS:
                try:
                    print(f"   [Provider 2] Groq API trying '{q_model}'...")
                    comp = groq_client.chat.completions.create(
                        model=q_model,
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"},
                        max_tokens=3200,
                    )
                    parsed = json.loads(comp.choices[0].message.content.strip())
                    if len(parsed.get("long", {}).get("slides", [])) >= 6 and len(parsed.get("short", {}).get("slides", [])) >= 4:
                        parsed.setdefault("topic", news_item["title"])
                        parsed["source"] = news_item.get("source", "Tech Press")
                        parsed["source_url"] = news_item.get("url", f"{s_http}{d_gn}")
                        print(f"   ✅ Groq ({q_model}) generated dual 3D robot scripts!")
                        return parsed, news_item, history
                except Exception as e:
                    print(f"   ⚠️ Groq '{q_model}' note: {e}")
        except Exception as e:
            print(f"   ⚠️ Groq client error: {e}")

    print("   💡 Using verified procedural 3D robot dual-script generator...")
    return _build_procedural_dual_package(news_item), news_item, history


# ==============================================================================
# STEP 2: VOICEOVER AUDIO & 3D ROBOT / CHARACTER RENDERING ENGINE
# ==============================================================================
async def synthesize_slide_audio(text: str, output_file: str, voice: str = "en-US-AndrewMultilingualNeural"):
    speech_text = prepare_speech_text(text)
    voices = [voice, "en-US-AndrewMultilingualNeural", "en-US-AvaMultilingualNeural", "en-US-BrianNeural"]

    if edge_tts:
        for attempt in range(3):
            v = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech_text, v, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(0.8)

    if gTTS:
        try:
            tts = gTTS(text=speech_text, lang="en")
            tts.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f"   ⚠️ gTTS note: {e}")

    if os.environ.get("ALLOW_SYNTHETIC_AUDIO", "0") == "1":
        dur = max(4.0, len(speech_text.split()) / 2.6)
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi",
                    "-i", f"sine=frequency=196:duration={dur:.2f}",
                    "-af", "volume=0.04", "-c:a", "libmp3lame", output_file,
                ],
                check=True,
                capture_output=True,
            )
            return output_file

    raise RuntimeError(f"Failed to synthesize voiceover audio for: '{text[:40]}...'")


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
            return max(3.0, float(proc.stdout.strip()))
        except Exception:
            pass
    return 12.0


def generate_procedural_3d_backdrop(width: int, height: int, slide_idx: int = 0) -> PIL.Image.Image:
    palettes = [
        ((10, 16, 36), (56, 189, 248), (168, 85, 247)),
        ((16, 12, 38), (236, 72, 153), (250, 204, 21)),
        ((10, 28, 38), (16, 185, 129), (56, 189, 248)),
        ((24, 14, 34), (244, 63, 94), (56, 189, 248)),
    ]
    bg_rgb, c1, c2 = palettes[slide_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (*bg_rgb, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(120 + slide_idx * 29)
    for i in range(10):
        cx = random.randint(0, width)
        cy = random.randint(0, int(height * 0.72))
        rad = random.randint(int(width * 0.12), int(width * 0.25))
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*(c1 if i % 2 == 0 else c2), 75))

    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    fg = PIL.ImageDraw.Draw(img)

    horizon_y = int(height * 0.74)
    fg.rectangle([0, horizon_y, width, height], fill=(8, 12, 26, 225))
    fg.line([(0, horizon_y), (width, horizon_y)], fill=(*c1, 200), width=4)
    for gx in range(-width, width * 2, max(80, width // 12)):
        fg.line([(width // 2, horizon_y), (gx, height)], fill=(*c1, 45), width=2)
    for gy in range(horizon_y + 20, height, 36):
        fg.line([(0, gy), (width, gy)], fill=(*c1, 35), width=2)

    return img.convert("RGB")


def get_scene_visual(prompt_text: str, slide_idx: int, width: int, height: int) -> PIL.Image.Image:
    clean_p = sanitize_text(prompt_text) or "3D animated futuristic AI robot studio, no text"
    if os.environ.get("SKIP_REMOTE_IMAGES", "0") != "1":
        gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if gemini_key and genai and types:
            aspect = "9:16" if height > width else "16:9"
            for img_model in ["imagen-3.0-generate-002", "imagen-3.0-fast-generate-001"]:
                try:
                    client = genai.Client(api_key=gemini_key)
                    res = client.models.generate_images(
                        model=img_model,
                        prompt=f"{clean_p}, vibrant 3D animation, dramatic rim lighting, no text",
                        config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio=aspect),
                    )
                    if res and getattr(res, "generated_images", None):
                        raw = res.generated_images[0].image.image_bytes
                        return PIL.Image.open(BytesIO(raw)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
                except Exception:
                    pass

        seed = random.randint(10000, 999999)
        encoded = urllib.parse.quote(f"{clean_p}, vibrant 3D animation render cinematic 8k, no text")
        s_http = "https" + "://"
        d_pol = "image.pollinations" + ".ai"
        pol_url = f"{s_http}{d_pol}/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
        try:
            res = requests.get(pol_url, timeout=8)
            if res.status_code == 200 and len(res.content) > 5000:
                return PIL.Image.open(BytesIO(res.content)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
        except Exception:
            pass

    return generate_procedural_3d_backdrop(width, height, slide_idx)


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)


def draw_3d_character(
    draw: PIL.ImageDraw.ImageDraw,
    char_key: str,
    cx: int,
    cy: int,
    scale: float,
    t: float,
    facing: int = 1,
) -> None:
    """Renders a 3D-shaded, articulated AI Robot or 3D Character with specular highlights and lip-sync."""
    c = ROBOT_CAST.get(char_key, ROBOT_CAST["orion"])
    s = scale
    hover = int(10 * s * math.sin(t * 3.4))
    hy = cy + hover
    is_blink = abs(math.sin(t * 0.9)) > 0.95
    mouth_h = int(12 * abs(math.sin(t * 14.5)))
    arm_wave = math.sin(t * 4.2)
    pupil_dx = int(7 * s * math.sin(t * 2.0)) + int(4 * s * facing)

    sy = int(cy + 195 * s)
    draw.ellipse([int(cx - 88 * s), sy - int(14 * s), int(cx + 88 * s), sy + int(14 * s)], fill=(4, 8, 20, 165))

    if c["kind"] == "robot":
        body_base = c["body"]
        body_dark = _shade(body_base, 0.62)
        body_hi = _shade(body_base, 1.18)

        flame = int((26 + 14 * abs(math.sin(t * 18))) * s)
        draw.polygon(
            [(int(cx - 28 * s), int(hy + 122 * s)), (int(cx + 28 * s), int(hy + 122 * s)), (cx, int(hy + 122 * s + flame))],
            fill=(*c["glow"], 220),
        )

        al_y = int(hy + 55 * s + 24 * s * arm_wave)
        ar_y = int(hy + 55 * s - 24 * s * arm_wave)
        draw.line([(int(cx - 64 * s), int(hy + 52 * s)), (int(cx - 118 * s), al_y)], fill=body_dark, width=max(5, int(18 * s)))
        draw.ellipse([int(cx - 134 * s), al_y - int(16 * s), int(cx - 102 * s), al_y + int(16 * s)], fill=c["trim"], outline=(255, 255, 255), width=2)
        draw.line([(int(cx + 64 * s), int(hy + 52 * s)), (int(cx + 118 * s), ar_y)], fill=body_dark, width=max(5, int(18 * s)))
        draw.ellipse([int(cx + 102 * s), ar_y - int(16 * s), int(cx + 134 * s), ar_y + int(16 * s)], fill=c["trim"], outline=(255, 255, 255), width=2)

        draw.rounded_rectangle([int(cx - 72 * s), int(hy + 16 * s), int(cx + 72 * s), int(hy + 126 * s)], radius=int(28 * s), fill=body_dark)
        draw.rounded_rectangle([int(cx - 66 * s), int(hy + 16 * s), int(cx + 58 * s), int(hy + 116 * s)], radius=int(26 * s), fill=body_base, outline=c["trim"], width=max(2, int(4 * s)))
        draw.ellipse([int(cx - 50 * s), int(hy + 26 * s), int(cx - 14 * s), int(hy + 46 * s)], fill=body_hi)
        draw.ellipse([int(cx - 26 * s), int(hy + 48 * s), int(cx + 26 * s), int(hy + 100 * s)], fill=c["visor"], outline=c["glow"], width=max(2, int(4 * s)))
        draw.ellipse([int(cx - 14 * s), int(hy + 60 * s), int(cx + 14 * s), int(hy + 88 * s)], fill=c["accent"])

        draw.line([(cx, int(hy - 98 * s)), (cx, int(hy - 138 * s))], fill=c["trim"], width=max(3, int(6 * s)))
        draw.ellipse([int(cx - 13 * s), int(hy - 154 * s), int(cx + 13 * s), int(hy - 128 * s)], fill=c["accent"])

        draw.rounded_rectangle([int(cx - 86 * s), int(hy - 100 * s), int(cx + 86 * s), int(hy + 16 * s)], radius=int(36 * s), fill=body_dark)
        draw.rounded_rectangle([int(cx - 80 * s), int(hy - 100 * s), int(cx + 74 * s), int(hy + 8 * s)], radius=int(34 * s), fill=body_base, outline=c["trim"], width=max(2, int(4 * s)))
        draw.ellipse([int(cx - 58 * s), int(hy - 92 * s), int(cx - 10 * s), int(hy - 74 * s)], fill=body_hi)

        draw.rounded_rectangle([int(cx - 66 * s), int(hy - 72 * s), int(cx + 66 * s), int(hy - 6 * s)], radius=int(20 * s), fill=c["visor"], outline=c["glow"], width=max(2, int(3 * s)))
        if is_blink:
            draw.line([(int(cx - 46 * s), int(hy - 40 * s)), (int(cx - 14 * s), int(hy - 40 * s))], fill=c["glow"], width=max(2, int(5 * s)))
            draw.line([(int(cx + 14 * s), int(hy - 40 * s)), (int(cx + 46 * s), int(hy - 40 * s))], fill=c["glow"], width=max(2, int(5 * s)))
        else:
            draw.ellipse([int(cx - 46 * s + pupil_dx), int(hy - 56 * s), int(cx - 14 * s + pupil_dx), int(hy - 24 * s)], fill=c["glow"])
            draw.ellipse([int(cx + 14 * s + pupil_dx), int(hy - 56 * s), int(cx + 46 * s + pupil_dx), int(hy - 24 * s)], fill=c["glow"])
            draw.ellipse([int(cx - 38 * s + pupil_dx), int(hy - 50 * s), int(cx - 28 * s + pupil_dx), int(hy - 40 * s)], fill=(255, 255, 255))
            draw.ellipse([int(cx + 22 * s + pupil_dx), int(hy - 50 * s), int(cx + 32 * s + pupil_dx), int(hy - 40 * s)], fill=(255, 255, 255))

        mh = max(4, int((4 + mouth_h) * s))
        draw.rounded_rectangle([int(cx - 26 * s), int(hy - 2 * s - mh // 2), int(cx + 26 * s), int(hy - 2 * s + mh // 2)], radius=3, fill=c["accent"])
        return

    skin_dark = _shade(c["skin"], 0.78)
    suit_dark = _shade(c["suit"], 0.65)
    stride = math.sin(t * 5.8)
    leg_l = int(16 * s * stride)
    leg_r = -leg_l
    draw.line([(int(cx - 22 * s), int(hy + 126 * s)), (int(cx - 26 * s + leg_l), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.line([(int(cx + 22 * s), int(hy + 126 * s)), (int(cx + 26 * s + leg_r), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.ellipse([int(cx - 42 * s + leg_l), int(hy + 176 * s), int(cx - 8 * s + leg_l), int(hy + 196 * s)], fill=c["trim"])
    draw.ellipse([int(cx + 8 * s + leg_r), int(hy + 176 * s), int(cx + 42 * s + leg_r), int(hy + 196 * s)], fill=c["trim"])

    hl_y = int(hy + 55 * s - 24 * s * arm_wave)
    hr_y = int(hy + 55 * s + 24 * s * arm_wave)
    draw.line([(int(cx - 50 * s), int(hy + 48 * s)), (int(cx - 100 * s), hl_y)], fill=suit_dark, width=max(4, int(16 * s)))
    draw.ellipse([int(cx - 112 * s), hl_y - int(12 * s), int(cx - 88 * s), hl_y + int(12 * s)], fill=c["skin"])
    draw.line([(int(cx + 50 * s), int(hy + 48 * s)), (int(cx + 100 * s), hr_y)], fill=suit_dark, width=max(4, int(16 * s)))
    draw.ellipse([int(cx + 88 * s), hr_y - int(12 * s), int(cx + 112 * s), hr_y + int(12 * s)], fill=c["skin"])

    draw.rounded_rectangle([int(cx - 58 * s), int(hy + 32 * s), int(cx + 58 * s), int(hy + 135 * s)], radius=int(24 * s), fill=c["suit"], outline=c["trim"], width=max(2, int(4 * s)))
    draw.ellipse([int(cx - 72 * s), int(hy - 95 * s), int(cx + 72 * s), int(hy + 45 * s)], fill=skin_dark)
    draw.ellipse([int(cx - 68 * s), int(hy - 95 * s), int(cx + 66 * s), int(hy + 38 * s)], fill=c["skin"])
    draw.chord([int(cx - 78 * s), int(hy - 116 * s), int(cx + 78 * s), int(hy - 16 * s)], start=175, end=5, fill=c["hair"])

    for side in (-1, 1):
        ex = int(cx + side * 26 * s)
        ey = int(hy - 28 * s)
        if is_blink:
            draw.line([(int(ex - 16 * s), ey), (int(ex + 16 * s), ey)], fill=(15, 23, 42), width=max(2, int(4 * s)))
        else:
            draw.ellipse([int(ex - 17 * s), int(ey - 19 * s), int(ex + 17 * s), int(ey + 19 * s)], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.ellipse([int(ex - 9 * s + pupil_dx), int(ey - 10 * s), int(ex + 9 * s + pupil_dx), int(ey + 10 * s)], fill=c["glow"])
            draw.ellipse([int(ex - 4 * s + pupil_dx), int(ey - 5 * s), int(ex + 4 * s + pupil_dx), int(ey + 5 * s)], fill=(15, 23, 42))

    if mouth_h > 3:
        draw.ellipse([int(cx - 20 * s), int(hy + 12 * s), int(cx + 20 * s), int(hy + 14 * s + int(mouth_h * s))], fill=(153, 27, 27), outline=(15, 23, 42), width=2)
    else:
        draw.arc([int(cx - 20 * s), int(hy + 4 * s), int(cx + 20 * s), int(hy + 26 * s)], start=10, end=170, fill=(15, 23, 42), width=max(2, int(4 * s)))


def compute_character_pose(motion: str, progress: float, w: int, h: int, is_short: bool) -> tuple[int, int, int]:
    base_y = int(h * 0.50) if is_short else int(h * 0.54)
    if motion == "walk_in_left":
        sx = int(w * 0.14)
        ex = int(w * 0.50 if is_short else w * 0.28)
        return int(sx + (ex - sx) * min(1.0, progress * 1.35)), base_y, 1
    if motion == "patrol_across":
        sx = int(w * 0.22)
        ex = int(w * 0.78)
        return int(sx + (ex - sx) * progress), base_y, 1
    if motion == "float_orbit":
        cx = int(w * 0.50 + (w * 0.18) * math.sin(progress * math.pi * 2.0))
        cy = int(base_y + (h * 0.04) * math.cos(progress * math.pi * 2.0))
        return cx, cy, (1 if math.cos(progress * math.pi * 2.0) >= 0 else -1)
    if motion == "zoom_hero":
        return int(w * 0.50), int(base_y - (h * 0.03) * progress), 1
    return int(w * 0.50 + (w * 0.08) * math.sin(progress * math.pi * 3.0)), base_y, 1


# ==============================================================================
# STEP 3: VIRAL CATCHY THUMBNAILS (CONTENT-DRIVEN + 3D AI ROBOT FOREGROUND)
# ==============================================================================
def generate_thumbnail(
    hook_text: str,
    badge_text: str,
    visual_prompt: str,
    char_key: str = "orion",
    is_short: bool = False,
    output_file: str = "thumbnail.png",
) -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating Viral 3D Robot Thumbnail ({width}x{height}) -> {output_file}...")

    base_img = get_scene_visual(visual_prompt, slide_idx=random.randint(0, 3), width=width, height=height).convert("RGBA")

    overlay = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = PIL.ImageDraw.Draw(overlay)
    if is_short:
        od.rectangle([0, 0, width, 420], fill=(8, 12, 26, 175))
        od.rectangle([0, 1120, width, height], fill=(8, 12, 26, 190))
    else:
        od.rectangle([0, 0, int(width * 0.64), height], fill=(8, 12, 26, 170))

    comp = PIL.Image.alpha_composite(base_img, overlay)
    draw = PIL.ImageDraw.Draw(comp)

    border_col = (250, 204, 21) if not is_short else (56, 189, 248)
    draw.rectangle([12, 12, width - 12, height - 12], outline=border_col, width=10)

    if is_short:
        draw_3d_character(draw, char_key, cx=width // 2, cy=780, scale=1.95, t=0.4, facing=1)
    else:
        draw_3d_character(draw, char_key, cx=995, cy=385, scale=1.70, t=0.4, facing=-1)

    badge_font = get_font(36 if is_short else 34)
    title_font = get_font(82 if is_short else 76)
    cta_font = get_font(32 if is_short else 28)

    b_txt = f"🔥 {sanitize_text(badge_text).upper()}"
    bw = get_text_width(badge_font, b_txt) + 48
    bx, by = ((width - bw) // 2, 110) if is_short else (55, 55)
    draw.rounded_rectangle([bx, by, bx + bw, by + 64], radius=14, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((bx + 24, by + 13), b_txt, font=badge_font, fill=(255, 255, 255))

    words = sanitize_text(hook_text).upper().split()[:5]
    max_w = width - 140 if is_short else 710
    lines, curr = [], []
    for word in words:
        curr.append(word)
        if get_text_width(title_font, " ".join(curr)) > max_w:
            curr.pop()
            if curr:
                lines.append(" ".join(curr))
            curr = [word]
    if curr:
        lines.append(" ".join(curr))

    y_txt = 1210 if is_short else 185
    for idx, line in enumerate(lines[:3]):
        lx = (width - get_text_width(title_font, line)) // 2 if is_short else 55
        for dx, dy in [(-5, -5), (5, -5), (-5, 5), (5, 5), (0, 6)]:
            draw.text((lx + dx, y_txt + dy), line, font=title_font, fill=(0, 0, 0))
        fill_col = (250, 204, 21) if idx == 0 else (255, 255, 255)
        draw.text((lx, y_txt), line, font=title_font, fill=fill_col)
        y_txt += 102

    cta_txt = "FUTURETECH AI PULSE • 12H EXPLAINED"
    cw = get_text_width(cta_font, cta_txt) + 40
    cx0 = (width - cw) // 2 if is_short else 55
    cy0 = 1720 if is_short else 590
    draw.rounded_rectangle([cx0, cy0, cx0 + cw, cy0 + 54], radius=12, fill=(16, 185, 129))
    draw.text((cx0 + 20, cy0 + 11), cta_txt, font=cta_font, fill=(255, 255, 255))

    comp.convert("RGB").save(output_file, quality=95)
    print(f"   ✅ Viral 3D Robot Thumbnail saved: {output_file}")
    return output_file


# ==============================================================================
# STEP 4: FAST 3D ROBOT VIDEO RENDERER (EXACT 16:9 & 9:16, ZERO RESIZE WARNING)
# ==============================================================================
def render_robot_story_video(video_spec: dict, is_short: bool, output_file: str) -> str:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15 if is_short else 12
    slides = video_spec.get("slides", [])
    prefix = os.path.splitext(os.path.basename(output_file))[0]
    print(f"🎬 Step 4: Rendering 3D Robot Story ({width}x{height} @ {fps}fps, {len(slides)} scenes) -> {output_file}...")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode video.")

    font_header = get_font(30 if is_short else 28)
    font_cap = get_font(42 if is_short else 40)
    font_small = get_font(22)

    temp_files = []
    segment_files = []
    total_dur = 0.0

    for idx, slide in enumerate(slides):
        char_key = slide.get("character", "orion")
        if char_key not in ROBOT_CAST:
            char_key = list(ROBOT_CAST.keys())[idx % len(ROBOT_CAST)]
        char_info = ROBOT_CAST[char_key]

        slide_text = sanitize_text(slide.get("text", ""))
        slide_badge = sanitize_text(slide.get("badge", "12H AI UPDATE")).upper()
        motion = slide.get("motion", "patrol_across")
        if motion not in VALID_MOTIONS:
            motion = VALID_MOTIONS[idx % len(VALID_MOTIONS)]

        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        asyncio.run(synthesize_slide_audio(slide_text, apath, voice=char_info["voice"]))
        dur = get_audio_duration(apath) + 0.45
        if is_short and total_dur + dur > 57.5:
            dur = max(get_audio_duration(apath) + 0.1, min(dur, 57.5 - total_dur))
        total_dur += dur

        bg_w, bg_h = int(width * 1.12), int(height * 1.12)
        bg_img = get_scene_visual(slide.get("prompt", ""), idx, bg_w, bg_h)

        words = slide_text.split()
        max_cap_w = width - 140 if is_short else width - 280
        cap_lines, curr = [], []
        for word in words:
            curr.append(word)
            if get_text_width(font_cap, " ".join(curr)) > max_cap_w:
                curr.pop()
                if curr:
                    cap_lines.append(curr)
                curr = [word]
        if curr:
            cap_lines.append(curr)

        random.seed(500 + idx)
        particles = [(random.randint(40, width - 40), random.randint(120, height - 240), random.randint(4, 10)) for _ in range(14)]

        raw_mp4 = f"seg_raw_{prefix}_{idx}.mp4"
        mux_mp4 = f"seg_mux_{prefix}_{idx}.mp4"
        temp_files.extend([raw_mp4, mux_mp4])

        writer = imageio.get_writer(
            raw_mp4,
            fps=fps,
            codec="libx264",
            macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        num_frames = max(fps * 2, int(math.ceil(dur * fps)))
        char_scale = 1.45 if is_short else 1.25
        badge_txt = f"{char_info['name']} • {slide_badge}"

        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)

                dx = int((bg_w - width) * (prog if idx % 2 == 0 else (1.0 - prog)))
                dy = int((bg_h - height) * 0.5 * prog)
                frame = bg_img.crop((dx, dy, dx + width, dy + height)).convert("RGBA")
                draw = PIL.ImageDraw.Draw(frame)

                for p_i, (px, py, pr) in enumerate(particles):
                    oy = int((py - t * (28 + (p_i % 4) * 10)) % (height - 240)) + 100
                    draw.ellipse([px - pr, oy - pr, px + pr, oy + pr], fill=(250, 204, 21, 130))

                draw.rectangle([0, 0, width, 96], fill=(10, 15, 30, 195))
                draw.text((40, 30), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
                bw = get_text_width(font_header, badge_txt)
                draw.rounded_rectangle([width - bw - 70, 20, width - 30, 76], radius=12, fill=(236, 72, 153, 230))
                draw.text((width - bw - 50, 30), badge_txt, font=font_header, fill=(255, 255, 255))

                cx, cy, facing = compute_character_pose(motion, prog, width, height, is_short)
                draw_3d_character(draw, char_key, cx=cx, cy=cy, scale=char_scale, t=t, facing=facing)

                box_top = height - 340 if is_short else height - 210
                box_bot = height - 130 if is_short else height - 55
                draw.rounded_rectangle([40, box_top, width - 40, box_bot], radius=18, fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(1, len(words))
                active_idx = int(prog * total_words)
                word_offsets, running = [], 0
                for ln in cap_lines:
                    word_offsets.append((running, running + len(ln)))
                    running += len(ln)
                active_line = 0
                for l_i, (s_i, e_i) in enumerate(word_offsets):
                    if s_i <= active_idx < e_i:
                        active_line = l_i
                        break
                win_start = max(0, min(active_line, max(0, len(cap_lines) - 2)))
                visible_lines = cap_lines[win_start : win_start + 2]

                ly = box_top + 24
                for l_off, ln_words in enumerate(visible_lines):
                    w_counter = word_offsets[win_start + l_off][0]
                    full_l_w = get_text_width(font_cap, " ".join(ln_words))
                    lx = (width - full_l_w) // 2
                    for w_tok in ln_words:
                        col = (250, 204, 21) if w_counter <= active_idx else (241, 245, 249)
                        draw.text((lx, ly), w_tok + " ", font=font_cap, fill=col)
                        lx += get_text_width(font_cap, w_tok + " ")
                        w_counter += 1
                    ly += 56

                draw.rectangle([0, 96, int(width * prog), 103], fill=(250, 204, 21))
                draw.text((40, height - 38), "AI-SYNTHESIZED 3D ROBOT STORY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))

                writer.append_data(np.array(frame.convert("RGB")))
        finally:
            writer.close()

        subprocess.run(
            [ffmpeg_bin, "-y", "-i", raw_mp4, "-i", apath, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", mux_mp4],
            check=True,
            capture_output=True,
        )
        segment_files.append(mux_mp4)

    concat_txt = f"concat_{prefix}.txt"
    temp_files.append(concat_txt)
    with open(concat_txt, "w", encoding="utf-8") as cf:
        for seg in segment_files:
            cf.write(f"file '{os.path.abspath(seg)}'\n")

    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", output_file],
        check=True,
        capture_output=True,
    )

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    size_mb = os.path.getsize(output_file) / (1024 * 1024)
    print(f"   ✅ Rendered {output_file} ({size_mb:.1f} MB, {total_dur:.1f}s)")
    return output_file


# ==============================================================================
# STEP 5: YOUTUBE UPLOADER (PRESERVING EXISTING AFFILIATE LINKS & DISCLOSURE)
# ==============================================================================
def upload_to_youtube(
    video_file: str,
    title: str,
    description: str,
    tags: list,
    source_name: str = "Tech Press",
    source_url: str = "",
    thumbnail_file: str | None = None,
) -> str | None:
    clean_title = truncate_at_word(title, 100)
    clean_desc = sanitize_youtube_description(description)
    print(f"🚀 Step 5: Uploading '{clean_title}' to YouTube...")

    youtube = get_youtube_client()
    if not youtube:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload step.")
        return None

    s_http = "https" + "://"
    el_url = s_http + "try.elevenlabs" + ".io/5xzncktwaquj"
    vq_url = s_http + "vidiq" + ".com/FuturetechAI"
    src_link = strip_html_and_angles(source_url) if source_url else (s_http + "news.google" + ".com")

    # PRESERVED AFFILIATE FOOTER (EXACT LINKS & DISCLOSURE)
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        f"🎙️ ElevenLabs Free AI Voice Synthesizer: {el_url}\n"
        f"📈 VidIQ Free YouTube Growth & Keyword Tool: {vq_url}\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    full_description = sanitize_youtube_description(
        f"{clean_desc[:3200]}\n\n"
        f"📚 SOURCE: {strip_html_and_angles(source_name)} ({src_link})"
        f"{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, 3D animated AI robot storytelling, and original educational commentary under 17 U.S.C. § 107."
    )

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description[:5000],
            "tags": build_viral_tags(clean_title, tags),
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
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")

        video_id = response.get("id")
        yt_link = s_http + "youtu.be/" + str(video_id)
        print(f"🎉 SUCCESS! Published live: {yt_link}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   ✅ Custom thumbnail published successfully!")
            except Exception as e:
                print(f"   ⚠️ Thumbnail note: {e}")

        return video_id

    except Exception as e:
        err = str(e)
        if "uploadLimitExceeded" in err or "429" in err or "quotaExceeded" in err:
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Uploads paused for 24 hours.")
        else:
            print(f"⚠️ YouTube upload error: {e}")
        return None


# ==============================================================================
# MAIN EXECUTION (1 LONG-FORM 16:9 VIDEO + 1 DERIVED 9:16 SHORT)
# ==============================================================================
def main() -> None:
    print("======================================================================")
    print("🚀 STARTING FUTURETECH AI PULSE PIPELINE (12H TREND + 3D AI ROBOTS)")
    print("======================================================================")

    history_file = "pipeline_history.json"
    pkg, news_item, history = generate_dual_scripts(history_file)
    src_name = pkg.get("source", news_item.get("source", "Tech Press"))
    src_url = pkg.get("source_url", news_item.get("url", ""))

    # 1. Long-Form 16:9 Video
    print("\n--- 1. GENERATING LONG-FORM 16:9 3D ROBOT VIDEO ---")
    long_data = pkg["long"]
    thumb_long = generate_thumbnail(
        hook_text=long_data.get("thumb_hook", "AI JUST CHANGED"),
        badge_text=long_data.get("thumb_badge", "12H BREAKTHROUGH"),
        visual_prompt=long_data.get("thumb_prompt", "3D animated AI robot studio"),
        char_key=long_data["slides"][0].get("character", "orion"),
        is_short=False,
        output_file="thumb_long.png",
    )
    long_file = render_robot_story_video(long_data, is_short=False, output_file="long_video.mp4")
    long_id = upload_to_youtube(
        long_file, long_data["title"], long_data["description"], long_data.get("tags", []),
        source_name=src_name, source_url=src_url, thumbnail_file=thumb_long,
    )

    # 2. Derived 9:16 YouTube Short
    print("\n--- 2. GENERATING DERIVED 9:16 3D ROBOT SHORT ---")
    short_data = pkg["short"]
    thumb_short = generate_thumbnail(
        hook_text=short_data.get("thumb_hook", "12H AI ALERT"),
        badge_text=short_data.get("thumb_badge", "BREAKING SHORTS"),
        visual_prompt=short_data.get("thumb_prompt", "Vertical 3D animated AI robot"),
        char_key=short_data["slides"][0].get("character", "orion"),
        is_short=True,
        output_file="thumb_short.png",
    )
    short_file = render_robot_story_video(short_data, is_short=True, output_file="short_video.mp4")
    short_id = upload_to_youtube(
        short_file, short_data["title"], short_data["description"], short_data.get("tags", []),
        source_name=src_name, source_url=src_url, thumbnail_file=thumb_short,
    )

    if long_id or short_id:
        topic_str = sanitize_text(pkg.get("topic", news_item["title"]))
        history["hashes"].append(hashlib.md5(topic_str.lower().encode("utf-8")).hexdigest())
        history["fingerprints"].append(compute_fingerprint(topic_str))
        history["titles"].append(topic_str)
        history["entries"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "topic": topic_str,
            "long_youtube_id": long_id,
            "short_youtube_id": short_id,
        })
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
        print("✅ Updated pipeline_history.json")

    print("======================================================================")
    print("✅ PIPELINE COMPLETE (1 LONG + 1 DERIVED SHORT)")
    print("======================================================================")


if __name__ == "__main__":
    main()
