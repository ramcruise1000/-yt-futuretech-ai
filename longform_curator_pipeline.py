# ==============================================================================
# LONG-FORM VIRAL AI CURATOR PIPELINE (7-DAY VIRAL DISCOVERY + 3D AI ROBOTS)
# Produces: 1 Widescreen 16:9 Long Video (3-5 mins) + 1 Derived 9:16 Short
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
import unicodedata
import urllib.parse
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

AFFILIATE_FOOTER = (
    "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
    "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
    "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
    "--------------------------------------------------\n"
    "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
    "Some links above are affiliate links. If you register or subscribe through them, "
    "this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
)


_FONT_CACHE: dict[int, PIL.ImageFont.ImageFont] = {}


def is_english_text(text):
    if not text:
        return False
    foreign_chars = 0
    for char in str(text):
        cp = ord(char)
        if cp > 0x024F:
            if unicodedata.category(char).startswith(("L", "N", "M", "S")):
                foreign_chars += 1
    return foreign_chars <= 2


def get_font(size):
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


def get_text_width(font, text):
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def strip_html_and_angles(text):
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("<", " ").replace(">", " ")
    return s


def sanitize_text(text):
    if not text:
        return ""
    clean = strip_html_and_angles(text)
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F]+", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean


def sanitize_youtube_description(text):
    if not text:
        return ""
    lines = []
    for line in str(text).splitlines():
        cleaned = strip_html_and_angles(line)
        cleaned = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F]+", "", cleaned)
        lines.append(cleaned.strip())
    return "\n".join(lines).strip()


def truncate_at_word(text, max_len):
    text = sanitize_text(text)
    if len(text) <= max_len:
        return text
    cut = text[:max_len].rsplit(" ", 1)[0].strip(" -:,;|")
    return cut if cut else text[:max_len]


def prepare_speech_text(text):
    clean = sanitize_text(text)
    acronyms = {
        "AI": "A.I.",
        "LLM": "L.L.M.",
        "LLMs": "L.L.M.s",
        "GPU": "G.P.U.",
        "GPUs": "G.P.U.s",
        "GPT": "G.P.T.",
        "API": "A.P.I.",
        "OpenAI": "Open A.I.",
        "NVIDIA": "N.V.I.D.I.A.",
        "RAG": "R.A.G.",
        "RLHF": "R.L.H.F.",
        "DPO": "D.P.O.",
    }
    for word, repl in acronyms.items():
        clean = re.sub(rf"\b{word}\b", repl, clean)
    return clean


def compute_fingerprint(text):
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def _stem_tokens(text):
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "into", "about",
        "your", "what", "how", "why", "are", "was", "were", "will", "just",
        "new", "ai", "shorts", "futuretech", "pulse", "video", "story",
    }
    tokens = re.findall(r"[a-z0-9]+", sanitize_text(text).lower())
    out = set()
    for t in tokens:
        if len(t) <= 2 or t in stop:
            continue
        for suf in ("ing", "tion", "ment", "ed", "es", "s"):
            if len(t) > 5 and t.endswith(suf):
                t = t[: -len(suf)]
                break
        out.add(t)
    return out


def _char_ngrams(text, n=3):
    clean = re.sub(r"[^a-z0-9 ]", "", sanitize_text(text).lower())
    padded = f" {clean} "
    return [padded[i : i + n] for i in range(max(0, len(padded) - n + 1))]


def semantic_similarity(a, b):
    ta, tb = _stem_tokens(a), _stem_tokens(b)
    jaccard = (len(ta & tb) / len(ta | tb)) if (ta and tb) else 0.0
    ga, gb = _char_ngrams(a, 3), _char_ngrams(b, 3)
    if not ga or not gb:
        return jaccard
    ca, cb = {}, {}
    for g in ga:
        ca[g] = ca.get(g, 0) + 1
    for g in gb:
        cb[g] = cb.get(g, 0) + 1
    dot = sum(ca[k] * cb.get(k, 0) for k in ca)
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    cos = dot / (na * nb) if (na and nb) else 0.0
    return max(jaccard, cos * 0.92)


def load_curator_history(history_file="longform_curator_history.json"):
    default = {"hashes": [], "fingerprints": [], "titles": [], "video_ids": [], "entries": []}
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


def is_duplicate_topic(topic_title, channel_titles, local_history, video_id=""):
    clean_topic = sanitize_text(topic_title).lower()
    if video_id and video_id in local_history.get("video_ids", []):
        return True
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean_topic)
    if topic_hash in local_history.get("hashes", []) or fp in local_history.get("fingerprints", []):
        return True
    all_prior = list(channel_titles) + list(local_history.get("titles", []))
    for prev in all_prior:
        if semantic_similarity(clean_topic, prev) >= 0.56:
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
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def fetch_channel_existing_titles(youtube):
    titles = []
    if not youtube:
        return titles
    try:
        ch_resp = youtube.channels().list(part="contentDetails", mine=True).execute()
        items = ch_resp.get("items", [])
        if items:
            uploads_pid = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
            pl_resp = youtube.playlistItems().list(
                part="snippet", playlistId=uploads_pid, maxResults=50
            ).execute()
            for it in pl_resp.get("items", []):
                t = it.get("snippet", {}).get("title", "")
                if t:
                    titles.append(t)
            return titles
    except Exception:
        pass
    try:
        res = youtube.search().list(part="snippet", forMine=True, maxResults=35, type="video").execute()
        for item in res.get("items", []):
            t = item.get("snippet", {}).get("title", "")
            if t:
                titles.append(t)
    except Exception as e:
        print(f"   ℹ️ Channel history check skipped ({type(e).__name__}).")
    return titles


HIGH_DEMAND_KEYWORDS = {
    "openai": 18, "gpt": 16, "gemini": 18, "claude": 18, "anthropic": 14,
    "nvidia": 16, "ai agent": 20, "agents": 15, "robot": 16, "humanoid": 16,
    "reasoning": 16, "breakthrough": 15, "deepseek": 14, "llama": 12,
    "sora": 14, "veo": 14, "coding": 12, "open source": 12, "microsoft": 10,
    "meta ai": 12, "apple intelligence": 12, "quantum": 12, "agi": 15,
}
NOISE_EXCLUSIONS = ("celebrity", "gossip", "stock price", "crypto coin", "sports")


def score_viral_candidate(title, summary, view_count=0, like_count=0, age_hours=72.0):
    text = f"{title} {summary}".lower()
    if any(bad in text for bad in NOISE_EXCLUSIONS):
        return -1.0
    kw_score = sum(w for kw, w in HIGH_DEMAND_KEYWORDS.items() if kw in text)
    if "ai" in text or "artificial intelligence" in text:
        kw_score += 10
    if kw_score == 0:
        return 0.0
    view_bonus = math.log10(max(10, view_count)) * 12.0 if view_count > 0 else 10.0
    like_bonus = math.log10(max(10, like_count)) * 5.0 if like_count > 0 else 0.0
    recency_bonus = max(0.0, (168.0 - min(168.0, age_hours)) / 168.0) * 18.0
    return kw_score + view_bonus + like_bonus + recency_bonus


def _entry_age_hours(entry):
    for field in ("published", "updated"):
        raw = getattr(entry, field, None) or entry.get(field)
        if raw:
            try:
                dt_val = parsedate_to_datetime(raw)
                if dt_val.tzinfo is None:
                    dt_val = dt_val.replace(tzinfo=timezone.utc)
                return max(0.0, (datetime.now(timezone.utc) - dt_val).total_seconds() / 3600.0)
            except Exception:
                pass
    return 48.0


def fetch_longform_ai_trends(history_file="longform_curator_history.json"):
    print("📰 Step 1: Scanning last 7 days for viral, highly watched AI videos & topics...")
    local_history = load_curator_history(history_file)
    youtube = get_youtube_client()
    channel_titles = fetch_channel_existing_titles(youtube)

    time_7d_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    candidates = []
    s_http = "https://"

    if youtube:
        try:
            print("   💡 Querying YouTube API for most-watched AI videos (last 7 days)...")
            yt_resp = youtube.search().list(
                relevanceLanguage="en",
                regionCode="US",
                q="AI breakthrough OR OpenAI OR Gemini OR Claude OR AI agents OR humanoid robots",
                part="snippet",
                type="video",
                order="viewCount",
                publishedAfter=time_7d_ago,
                maxResults=15,
            ).execute()

            vid_ids = [
                it.get("id", {}).get("videoId")
                for it in yt_resp.get("items", [])
                if it.get("id", {}).get("videoId")
            ]
            stats_map = {}
            if vid_ids:
                v_resp = youtube.videos().list(
                    part="snippet,statistics", id=",".join(vid_ids)
                ).execute()
                for v in v_resp.get("items", []):
                    st = v.get("statistics", {})
                    stats_map[v["id"]] = {
                        "views": int(st.get("viewCount", 0) or 0),
                        "likes": int(st.get("likeCount", 0) or 0),
                        "full_desc": v.get("snippet", {}).get("description", ""),
                    }

            for item in yt_resp.get("items", []):
                snippet = item.get("snippet", {})
                vid_id = item.get("id", {}).get("videoId", "")
                title = sanitize_text(snippet.get("title", ""))
                if not vid_id or not title or not is_english_text(title):
                    continue
                if is_duplicate_topic(title, channel_titles, local_history, video_id=vid_id):
                    continue
                st = stats_map.get(vid_id, {"views": 0, "likes": 0, "full_desc": ""})
                desc = sanitize_text(st["full_desc"] or snippet.get("description", title))[:350]
                pub_str = snippet.get("publishedAt", "")
                age_h = 72.0
                if pub_str:
                    try:
                        pdt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                        age_h = max(0.0, (datetime.now(timezone.utc) - pdt).total_seconds() / 3600.0)
                    except Exception:
                        pass
                score = score_viral_candidate(title, desc, st["views"], st["likes"], age_h)
                if score > 0:
                    candidates.append({
                        "id": vid_id,
                        "title": title,
                        "channel": sanitize_text(snippet.get("channelTitle", "AI Creator")),
                        "url": s_http + "www.youtube.com/watch?v=" + vid_id,
                        "description": desc,
                        "views": st["views"],
                        "likes": st["likes"],
                        "score": score,
                        "source_type": "YouTube 7-Day Viral Video",
                    })
        except Exception as e:
            print(f"   ℹ️ YouTube 7-day search skipped ({type(e).__name__}); using 7-day tech RSS feeds.")


    rss_domains = [
        ("techcrunch", ".com/category/artificial-intelligence/feed/"),
        ("www.mittechnologyreview", ".com/feed/"),
        ("feeds.arstechnica", ".com/arstechnica/index"),
        ("venturebeat", ".com/category/ai/feed/"),
    ]
    if feedparser:
        for host, path in rss_domains:
            feed_url = s_http + host + path
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:6]:
                    title = sanitize_text(getattr(entry, "title", ""))
                    if not title or len(title) < 16 or not is_english_text(title):
                        continue
                    age_h = _entry_age_hours(entry)
                    if age_h > 168.0 or is_duplicate_topic(title, channel_titles, local_history):
                        continue
                    summary = sanitize_text(entry.get("summary", title))[:300]
                    score = score_viral_candidate(title, summary, view_count=5000, age_hours=age_h)
                    if score > 0:
                        candidates.append({
                            "id": f"rss_{compute_fingerprint(title)}",
                            "title": title,
                            "channel": sanitize_text(entry.get("author", "Tech Press Digest")),
                            "url": sanitize_text(entry.get("link", s_http + host + ".com")),
                            "description": summary,
                            "views": 0,
                            "likes": 0,
                            "score": score,
                            "source_type": "7-Day AI Press Story",
                        })
            except Exception as e:
                print(f"   ⚠️ RSS note for {feed_url}: {e}")


    evergreen_pool = [
        {
            "id": "eg_reasoning_agents",
            "title": "How Test-Time Reasoning Lets AI Robots Verify Every Step Before Acting",
            "channel": "AI Research Digest",
            "url": s_http + "arxiv.org/abs/2210.03629",
            "description": "Why modern reasoning models spend extra compute checking plans instead of guessing the first answer.",
            "views": 0, "likes": 0, "score": 25.0, "source_type": "Verified AI Research",
        },
        {
            "id": "eg_embodied_robotics",
            "title": "How Vision-Language-Action Models Teach Humanoid Robots Real-World Skills",
            "channel": "Robotics & AI Lab",
            "url": s_http + "arxiv.org/abs/2307.15818",
            "description": "How multimodal models connect camera vision and natural language directly to robotic motion control.",
            "views": 0, "likes": 0, "score": 24.0, "source_type": "Verified AI Research",
        },
        {
            "id": "eg_rag_grounding",
            "title": "Why AI Models Hallucinate and How Retrieval-Augmented Generation Fixes It",
            "channel": "AI Engineering Weekly",
            "url": s_http + "arxiv.org/abs/2005.11401",
            "description": "How semantic search pairs with language models to ground responses in verified documents.",
            "views": 0, "likes": 0, "score": 23.0, "source_type": "Verified AI Research",
        },
    ]

    if not candidates:
        for eg in evergreen_pool:
            if not is_duplicate_topic(eg["title"], channel_titles, local_history, video_id=eg["id"]):
                candidates.append(dict(eg))
    if not candidates:
        candidates = [dict(evergreen_pool[0])]

    candidates.sort(key=lambda x: x.get("score", 0.0), reverse=True)
    selected = dict(candidates[0])
    print(f"   ✅ Selected Top 7-Day Viral Topic: '{selected['title']}' ({selected['source_type']}, views={selected.get('views', 0)})")
    return selected, [dict(c) for c in candidates[:10]], channel_titles, local_history


# ==============================================================================
# STEP 2: 3D AI ROBOTS CAST & DUAL SCRIPT GENERATOR (16:9 LONG + 9:16 SHORT)
# ==============================================================================
ROBOT_CAST = {
    "orion": {
        "name": "ORION-9",
        "role": "Lead AI Robot Analyst",
        "kind": "robot",
        "body": (226, 232, 240),
        "trim": (30, 41, 59),
        "accent": (56, 189, 248),
        "visor": (15, 23, 42),
        "glow": (34, 211, 238),
        "voice": "en-US-AndrewMultilingualNeural",
    },
    "nova": {
        "name": "NOVA",
        "role": "3D Cyber-Explorer",
        "kind": "humanoid",
        "body": (253, 214, 180),
        "trim": (99, 102, 241),
        "accent": (236, 72, 153),
        "visor": (30, 41, 59),
        "glow": (56, 189, 248),
        "voice": "en-US-AvaMultilingualNeural",
    },
    "atlas": {
        "name": "ATLAS-X",
        "role": "Heavy Compute Bot",
        "kind": "robot",
        "body": (203, 213, 225),
        "trim": (51, 65, 85),
        "accent": (250, 204, 21),
        "visor": (15, 23, 42),
        "glow": (251, 191, 36),
        "voice": "en-US-BrianNeural",
    },
    "lumen": {
        "name": "LUMEN",
        "role": "AI Ethics & Future Guide",
        "kind": "humanoid",
        "body": (235, 188, 152),
        "trim": (168, 85, 247),
        "accent": (16, 185, 129),
        "visor": (15, 23, 42),
        "glow": (52, 211, 153),
        "voice": "en-US-EmmaNeural",
    },
}

VALID_MOTIONS = ("walk_in_left", "float_orbit", "patrol_across", "bounce_center", "zoom_hero")
VALID_EXPRESSIONS = ("curious", "excited", "thinking", "amazed", "confident")
VALID_DIAGRAM_TYPES = (
    "pipeline_flow",
    "neural_network",
    "agent_loop",
    "comparison_split",
    "vector_space",
    "timeline_evolution",
)


def build_procedural_dual_package(topic_item):
    title_raw = sanitize_text(topic_item.get("title", "Next-Gen AI Breakthrough"))
    summary = sanitize_text(topic_item.get("description", title_raw))
    source_chan = sanitize_text(topic_item.get("channel", "Tech Press Digest"))
    source_url = sanitize_text(topic_item.get("url", "https://" + "youtube.com"))

    long_scenes = [
        {
            "act": "1. Viral Hook",
            "character": "orion",
            "expression": "excited",
            "motion": "zoom_hero",
            "diagram_type": "comparison_split",
            "diagram_data": {
                "left_title": "OLD WORKFLOW",
                "left_metric": "Manual & Slow",
                "right_title": "NEW AI SHIFT",
                "right_metric": "Autonomous",
                "caption": title_raw[:44],
            },
            "narration": (
                f"Welcome back to FutureTech AI Pulse! Over the past seven days, one story has dominated AI discussions: {title_raw}. "
                f"I am ORION-9, and alongside Nova, Atlas-X, and Lumen, we are stepping inside the machine to explain why this development matters right now. "
                f"Instead of repeating surface-level headlines, let us break down the real technology, the visual mechanics, and what it changes for builders and everyday users."
            ),
            "animation_prompt": "3D futuristic cybernetic studio with glowing cyan holograms, animated AI robot host, vibrant volumetric lighting, no text",
            "on_screen_text": "WHY THIS AI STORY WENT VIRAL",
            "highlight_word": "autonomous",
        },
        {
            "act": "2. What Actually Happened",
            "character": "nova",
            "expression": "curious",
            "motion": "walk_in_left",
            "diagram_type": "timeline_evolution",
            "diagram_data": {
                "nodes": ["7 Days Ago", "Core Release", "Public Tests", "Viral Wave"],
                "caption": "7-DAY BREAKTHROUGH TIMELINE",
            },
            "narration": (
                f"Here is the core story reported by {source_chan}: {summary[:180]}. "
                f"What caught everyone off guard was not just the announcement itself, but how quickly developers and researchers tested it in live workflows. "
                f"Within days, benchmarks, demos, and real-world stress tests flooded technical communities, proving this was more than another routine software patch."
            ),
            "animation_prompt": "Stylized 3D AI observatory with floating holographic news timeline and glowing data nodes, cyan and magenta lighting, no text",
            "on_screen_text": "THE 7-DAY BREAKDOWN",
            "highlight_word": "workflows",
        },
        {
            "act": "3. Inside the Architecture",
            "character": "atlas",
            "expression": "thinking",
            "motion": "float_orbit",
            "diagram_type": "neural_network",
            "diagram_data": {
                "nodes": ["Input Context", "Reasoning", "Verification", "Output"],
                "caption": "NEURAL EXECUTION FLOW",
            },
            "narration": (
                "Atlas-X is pulling up the internal blueprint so we can see how the engine actually works. "
                "Traditional models try to predict an answer in a single forward pass, which leaves room for guesswork on hard multi-step tasks. "
                "Modern systems layer structured reasoning, tool calls, and verification checkpoints so the model tests its own logic before delivering a final result."
            ),
            "animation_prompt": "3D glowing neural network core inside a sleek dark data center, golden signal pulses traveling through nodes, no text",
            "on_screen_text": "HOW THE ENGINE ACTUALLY WORKS",
            "highlight_word": "verification",
        },
        {
            "act": "4. The Robot Analogy",
            "character": "orion",
            "expression": "amazed",
            "motion": "patrol_across",
            "diagram_type": "agent_loop",
            "diagram_data": {
                "nodes": ["Observe", "Plan", "Execute", "Check"],
                "caption": "AUTONOMOUS ROBOT LOOP",
            },
            "narration": (
                "Think of it like teaching a warehouse robot to navigate a busy floor. "
                "An older system memorized one rigid path and froze the moment a box moved. "
                "By contrast, an agentic loop observes the room, plans a route, takes a step, and checks its sensors continuously—adapting in real time whenever conditions shift."
            ),
            "animation_prompt": "Vibrant 3D animated robotics lab with holographic sensor grid and autonomous robot navigating glowing checkpoints, no text",
            "on_screen_text": "OBSERVE -> PLAN -> EXECUTE -> CHECK",
            "highlight_word": "adapting",
        },
        {
            "act": "5. Real-World Use Cases",
            "character": "nova",
            "expression": "excited",
            "motion": "bounce_center",
            "diagram_type": "pipeline_flow",
            "diagram_data": {
                "nodes": ["Code", "Research", "Media", "Robotics"],
                "caption": "REAL-WORLD DEPLOYMENT",
            },
            "narration": (
                "Outside the research lab, the practical impact is already visible across four major areas. "
                "Software teams use these pipelines to catch bugs and write test suites faster. "
                "Scientists synthesize dense papers in minutes, creators automate repetitive editing tasks, and robotics engineers connect vision models directly to physical hardware."
            ),
            "animation_prompt": "Futuristic 3D animated city skyline with clean energy drones, holographic developer dashboards, emerald and cyan glow, no text",
            "on_screen_text": "FOUR REAL-WORLD APPLICATIONS",
            "highlight_word": "pipelines",
        },
        {
            "act": "6. Limits & Risks",
            "character": "lumen",
            "expression": "thinking",
            "motion": "walk_in_left",
            "diagram_type": "vector_space",
            "diagram_data": {
                "nodes": ["Data Quality", "Latency", "Compute Cost", "Guardrails"],
                "caption": "SAFETY & ENGINEERING LIMITS",
            },
            "narration": (
                "Lumen steps in with a crucial reality check: no AI breakthrough is magic. "
                "If the underlying data is noisy or outdated, faster reasoning simply produces polished errors faster. "
                "Multi-step verification also increases compute cost and response latency, which is why human oversight, clear guardrails, and careful evaluation remain non-negotiable."
            ),
            "animation_prompt": "3D animated cyber safety vault with amber protective shields and glowing verification locks, dramatic lighting, no text",
            "on_screen_text": "LIMITS, LATENCY & GUARDRAILS",
            "highlight_word": "guardrails",
        },
        {
            "act": "7. Future Takeaway",
            "character": "orion",
            "expression": "confident",
            "motion": "zoom_hero",
            "diagram_type": "timeline_evolution",
            "diagram_data": {
                "nodes": ["Learn Basics", "Test Tools", "Verify Output", "Stay Ahead"],
                "caption": "YOUR NEXT STEPS",
            },
            "narration": (
                "The biggest takeaway from this week's viral AI wave is clear: the advantage goes to people who understand how these systems reason and verify, not just those who chase hype. "
                "Subscribe to FutureTech AI Pulse for weekly 3D animated deep dives into the breakthroughs shaping artificial intelligence!"
            ),
            "animation_prompt": "Warm golden sunrise over a futuristic 3D AI observatory, glowing checkmark hologram in the sky, uplifting sci-fi art, no text",
            "on_screen_text": "UNDERSTAND THE ENGINE, NOT JUST HYPE",
            "highlight_word": "verify",
        },
    ]

    short_scenes = [
        {
            "act": "Hook",
            "character": "orion",
            "expression": "excited",
            "motion": "bounce_center",
            "diagram_type": "comparison_split",
            "diagram_data": {
                "left_title": "OLD AI",
                "left_metric": "Guesses Fast",
                "right_title": "NEW AI",
                "right_metric": "Verifies Steps",
                "caption": "WHY THIS WENT VIRAL",
            },
            "narration": f"Everyone in AI is talking about this right now: {truncate_at_word(title_raw, 65)}. Here is what actually changed!",
            "animation_prompt": "Vertical 3D futuristic AI lab, glowing holographic alert core, vibrant cyan and gold lighting, no text",
            "on_screen_text": "THIS AI SHIFT EXPLAINED",
            "highlight_word": "changed",
        },
        {
            "act": "How It Works",
            "character": "atlas",
            "expression": "thinking",
            "motion": "float_orbit",
            "diagram_type": "agent_loop",
            "diagram_data": {
                "nodes": ["Observe", "Plan", "Act", "Verify"],
                "caption": "INSIDE THE LOOP",
            },
            "narration": "Instead of guessing the next word blindly, modern AI agents observe context, plan steps, and verify outputs before replying.",
            "animation_prompt": "Vertical 3D animated neural core with glowing golden verification beams, high contrast, no text",
            "on_screen_text": "PLAN -> ACT -> VERIFY",
            "highlight_word": "verify",
        },
        {
            "act": "Real Impact",
            "character": "nova",
            "expression": "amazed",
            "motion": "patrol_across",
            "diagram_type": "pipeline_flow",
            "diagram_data": {
                "nodes": ["Code", "Research", "Robots", "Scale"],
                "caption": "REAL IMPACT",
            },
            "narration": "That single shift lets developers ship cleaner code, researchers scan papers faster, and robots adapt in real time.",
            "animation_prompt": "Vertical 3D animated futuristic city with autonomous drones and glowing tech screens, no text",
            "on_screen_text": "FASTER CODE, SMARTER ROBOTS",
            "highlight_word": "adapt",
        },
        {
            "act": "Takeaway",
            "character": "lumen",
            "expression": "confident",
            "motion": "zoom_hero",
            "diagram_type": "timeline_evolution",
            "diagram_data": {
                "nodes": ["Test", "Verify", "Learn", "Subscribe"],
                "caption": "FUTURETECH AI PULSE",
            },
            "narration": "Always check sources and guardrails—then follow FutureTech AI Pulse for daily 3D animated AI breakdowns!",
            "animation_prompt": "Vertical 3D glowing checkmark hologram over futuristic observatory, vibrant neon, no text",
            "on_screen_text": "FOLLOW FOR DAILY AI STORIES",
            "highlight_word": "guardrails",
        },
    ]

    clean_short_title = truncate_at_word(f"{truncate_at_word(title_raw, 48)} Explained by AI Robots #Shorts", 88)
    if "#Shorts" not in clean_short_title:
        clean_short_title = truncate_at_word(clean_short_title, 80) + " #Shorts"

    long_title = truncate_at_word(f"{truncate_at_word(title_raw, 62)} | 3D AI Robot Breakdown", 95)
    long_desc = (
        f"In this 3D animated AI breakdown, ORION-9, Nova, Atlas-X, and Lumen explain one of the most-watched AI topics of the last 7 days: {title_raw}.\n\n"
        f"What You Will Learn:\n{summary}\n\n"
        "Chapters:\n"
        "0:00 - Viral Hook\n"
        "0:35 - What Happened This Week\n"
        "1:15 - Inside the Architecture\n"
        "1:55 - The Robot Analogy\n"
        "2:35 - Real-World Use Cases\n"
        "3:10 - Limits & Guardrails\n"
        "3:45 - Future Takeaway"
    )
    short_desc = (
        f"Watch ORION-9 and Nova break down '{title_raw}' in under 60 seconds! "
        f"#Shorts #AI #ArtificialIntelligence #FutureTechAIPulse"
    )

    return {
        "topic": title_raw,
        "fact_check_sources": [f"{source_chan}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
        "long_video": {
            "title": long_title,
            "thumb_hook": "7-DAY AI BREAKTHROUGH",
            "thumb_badge": "3D ROBOT EXPLAINER",
            "description": long_desc,
            "tags": ["AI", "Artificial Intelligence", "AI Robots", "Tech News", "FutureTech AI Pulse", "Machine Learning"],
            "hashtags": ["#AI", "#ArtificialIntelligence", "#AIRobots", "#TechExplained", "#FutureTech"],
            "scenes": long_scenes,
        },
        "short_video": {
            "title": clean_short_title,
            "thumb_hook": "THE AI SHIFT",
            "thumb_badge": "3D AI #SHORTS",
            "description": short_desc,
            "tags": ["AI", "Shorts", "AIRobots", "TechExplained", "FutureTech AI Pulse"],
            "hashtags": ["#AI", "#Shorts", "#TechExplained", "#FutureTech"],
            "scenes": short_scenes,
        },
    }


def generate_longform_script(topic_item):
    """
    Generates a dual 3D animated storytelling package (16:9 Long + 9:16 Short)
    from the selected 7-day viral AI topic using Gemini, Groq, or procedural fallback.
    """
    print("📝 Step 2: Generating 3D AI Robot Dual Script (16:9 Long + 9:16 Derived Short)...")
    title_raw = sanitize_text(topic_item.get("title", "AI Breakthrough"))
    summary = sanitize_text(topic_item.get("description", title_raw))
    source_chan = sanitize_text(topic_item.get("channel", "Tech Digest"))
    source_url = sanitize_text(topic_item.get("url", ""))

    prompt = f"""
You are the showrunner and 3D animation director for the YouTube channel "FutureTech AI Pulse".
Create an original, factually accurate, engaging 3D AI Robot storytelling package about this trending 7-day topic:
TOPIC: {title_raw}
SOURCE: {source_chan} ({source_url})
CONTEXT: {summary}

CAST OF 3D ANIMATED CHARACTERS (use exact keys: "orion", "nova", "atlas", "lumen"):
- "orion": Lead AI Robot Analyst
- "nova": 3D Cyber-Explorer
- "atlas": Heavy Compute Bot
- "lumen": AI Ethics & Future Guide

VALID DIAGRAM TYPES: "pipeline_flow", "neural_network", "agent_loop", "comparison_split", "vector_space", "timeline_evolution"
VALID MOTIONS: "walk_in_left", "float_orbit", "patrol_across", "bounce_center", "zoom_hero"
VALID EXPRESSIONS: "curious", "excited", "thinking", "amazed", "confident"

REQUIREMENTS:
1. "long_video" (16:9, 3-5 minutes): Exactly 7 scenes (~60-80 words each) where the 3D robots/characters explain the topic uniquely using visual metaphors, real-world impact, and honest limits.
2. "short_video" (9:16 Short, 42-55 seconds): Exactly 4 punchy scenes (~24-28 words each) derived from the same topic.
3. Provide a bold 2-4 word "thumb_hook" and "thumb_badge" for high-CTR thumbnails.
4. Strictly 100% English. No invented facts, no HTML tags, no angle brackets.

Return ONLY valid JSON matching:
{{
  "topic": "{title_raw}",
  "fact_check_sources": ["{source_chan}: {source_url}"],
  "topic_fingerprint": "{compute_fingerprint(title_raw)}",
  "long_video": {{
    "title": "Curiosity title under 90 chars | 3D AI Robot Breakdown",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "3D ROBOT EXPLAINER",
    "description": "Engaging 150+ word SEO description with chapter timestamps...",
    "tags": ["AI", "Artificial Intelligence", "AIRobots", "TechNews", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#ArtificialIntelligence", "#AIRobots", "#FutureTech"],
    "scenes": [
      {{
        "act": "1. Viral Hook",
        "character": "orion",
        "expression": "excited",
        "motion": "zoom_hero",
        "diagram_type": "comparison_split",
        "diagram_data": {{"left_title": "OLD", "left_metric": "Manual", "right_title": "NEW", "right_metric": "Auto", "caption": "..."}},
        "narration": "60-80 words...",
        "animation_prompt": "3D futuristic studio...",
        "on_screen_text": "SHORT HEADLINE",
        "highlight_word": "keyword"
      }}
    ]
  }},
  "short_video": {{
    "title": "Punchy hook under 85 chars #Shorts",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "3D AI #SHORTS",
    "description": "Punchy short description #Shorts #AI",
    "tags": ["AI", "Shorts", "AIRobots", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#Shorts", "#TechExplained"],
    "scenes": [
      {{
        "act": "Hook",
        "character": "orion",
        "expression": "excited",
        "motion": "bounce_center",
        "diagram_type": "agent_loop",
        "diagram_data": {{"nodes": ["Observe", "Plan", "Act", "Verify"], "caption": "..."}},
        "narration": "24-28 words...",
        "animation_prompt": "Vertical 3D futuristic lab...",
        "on_screen_text": "SHORT HOOK",
        "highlight_word": "keyword"
      }}
    ]
  }}
}}
"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in DEFAULT_GEMINI_MODELS:
            for attempt in range(2):
                try:
                    client = genai.Client(api_key=gemini_key)
                    response = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.75,
                        ),
                    )
                    if response and response.text:
                        parsed = json.loads(response.text.strip())
                        l_scenes = parsed.get("long_video", {}).get("scenes", [])
                        s_scenes = parsed.get("short_video", {}).get("scenes", [])
                        if len(l_scenes) >= 6 and len(s_scenes) >= 3:
                            print(f"   ✅ Gemini ({g_model}) generated 3D robot dual package!")
                            return parsed
                except Exception as e:
                    print(f"   ⚠️ Gemini '{g_model}' attempt {attempt + 1} note: {e}")
                    if "503" in str(e) or "429" in str(e):
                        time.sleep(2.0 * (attempt + 1))
                    else:
                        break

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
                parsed = json.loads(completion.choices[0].message.content)
                l_scenes = parsed.get("long_video", {}).get("scenes", [])
                s_scenes = parsed.get("short_video", {}).get("scenes", [])
                if len(l_scenes) >= 6 and len(s_scenes) >= 3:
                    print(f"   ✅ Groq ({q_model}) generated 3D robot dual package!")
                    return parsed
            except Exception as e:
                print(f"   ⚠️ Groq '{q_model}' note: {e}")

    print("   💡 Using verified procedural 3D AI Robot dual-script generator...")
    return build_procedural_dual_package(topic_item)


def verify_dual_package(pkg):
    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        scenes = block.get("scenes", [])
        if not scenes:
            raise ValueError(f"Missing scenes in {key}")
        for idx, s in enumerate(scenes):
            if s.get("character") not in ROBOT_CAST:
                s["character"] = list(ROBOT_CAST.keys())[idx % len(ROBOT_CAST)]
            if s.get("motion") not in VALID_MOTIONS:
                s["motion"] = VALID_MOTIONS[idx % len(VALID_MOTIONS)]
            if s.get("expression") not in VALID_EXPRESSIONS:
                s["expression"] = VALID_EXPRESSIONS[idx % len(VALID_EXPRESSIONS)]
            if s.get("diagram_type") not in VALID_DIAGRAM_TYPES:
                s["diagram_type"] = VALID_DIAGRAM_TYPES[idx % len(VALID_DIAGRAM_TYPES)]
            if not isinstance(s.get("diagram_data"), dict):
                s["diagram_data"] = {"nodes": ["Input", "Reason", "Verify", "Output"], "caption": s.get("act", "AI Flow")}
            s["narration"] = sanitize_text(s.get("narration", ""))
            s["on_screen_text"] = sanitize_text(s.get("on_screen_text", s.get("act", "AI STORY")))
        block["title"] = truncate_at_word(block.get("title", "3D AI Robot Breakdown"), 95)
        if key == "short_video" and "#Shorts" not in block["title"]:
            block["title"] = truncate_at_word(block["title"], 82) + " #Shorts"
        block["description"] = sanitize_youtube_description(block.get("description", ""))
    print("   ✅ Quality Control Gate passed (3D Robot Cast + Dual Package verified).")
    return pkg


# ==============================================================================
# STEP 3: MULTI-VOICE AUDIO SYNTHESIS (EDGE-TTS + GTTS + TEST-ONLY FALLBACK)
# ==============================================================================
async def synthesize_slide_audio(text, output_file, voice="en-US-AndrewMultilingualNeural"):
    speech = prepare_speech_text(text)
    voices = [voice, "en-US-AndrewMultilingualNeural", "en-US-AvaMultilingualNeural", "en-US-BrianNeural"]
    if edge_tts:
        for attempt in range(3):
            v = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech, v, rate="+2%")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(0.8)

    if gTTS:
        try:
            tts = gTTS(text=speech, lang="en", slow=False)
            tts.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f"   ⚠️ gTTS note: {e}")

    if os.environ.get("ALLOW_SYNTHETIC_AUDIO", "0") == "1":
        word_count = max(10, len(speech.split()))
        est_dur = max(4.0, word_count / 2.6)
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi",
                    "-i", f"sine=frequency=196:duration={est_dur:.2f}",
                    "-af", "volume=0.04", "-c:a", "libmp3lame", output_file,
                ],
                check=True,
                capture_output=True,
            )
            return output_file

    raise RuntimeError("TTS synthesis failed (edge-tts and gTTS unavailable). Aborting to avoid silent upload.")


def get_audio_duration(audio_path):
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
            return max(3.5, float(proc.stdout.strip()))
        except Exception:
            pass
    return 12.0


def get_background_music(output_file="bg_longform_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    if os.environ.get("SKIP_REMOTE_IMAGES", "0") == "1":
        return None
    host = "cdn.pixabay" + ".com"
    path = "/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get("https://" + host + path, timeout=10)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception:
        pass
    return None


# ==============================================================================
# STEP 4: 3D ROBOT ART, ANIMATED DIAGRAMS & VIRAL CATCHY THUMBNAILS
# ==============================================================================
def generate_procedural_background(width, height, scene_idx=0):
    palettes = [
        ((10, 16, 40), (56, 189, 248), (168, 85, 247)),
        ((20, 12, 46), (236, 72, 153), (250, 204, 21)),
        ((10, 30, 42), (16, 185, 129), (56, 189, 248)),
        ((28, 16, 38), (244, 63, 94), (251, 191, 36)),
    ]
    bg_rgb, c1, c2 = palettes[scene_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (*bg_rgb, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(500 + scene_idx * 37)
    for i in range(10):
        cx = random.randint(0, width)
        cy = random.randint(0, int(height * 0.72))
        rad = random.randint(int(width * 0.12), int(width * 0.28))
        col = c1 if i % 2 == 0 else c2
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*col, 70))

    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    draw_fg = PIL.ImageDraw.Draw(img)

    horizon_y = int(height * 0.74)
    draw_fg.rectangle([0, horizon_y, width, height], fill=(8, 12, 28, 230))
    draw_fg.line([(0, horizon_y), (width, horizon_y)], fill=(*c1, 190), width=4)

    for gx in range(-width, width * 2, 110):
        draw_fg.line([(width // 2, horizon_y), (gx, height)], fill=(*c1, 55), width=2)
    for gy in range(horizon_y + 24, height, 36):
        draw_fg.line([(0, gy), (width, gy)], fill=(*c1, 45), width=2)

    return img.convert("RGB")


def get_scene_image(prompt_text, scene_idx, width, height):
    if os.environ.get("SKIP_REMOTE_IMAGES", "0") == "1":
        return generate_procedural_background(width, height, scene_idx=scene_idx)

    clean_p = sanitize_text(prompt_text) or "3D futuristic AI robotics studio, glowing cyan holograms, no text"
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai and types:
        aspect = "9:16" if height > width else "16:9"
        for img_model in ["imagen-3.0-generate-002", "imagen-3.0-fast-generate-001"]:
            try:
                client = genai.Client(api_key=gemini_key)
                res = client.models.generate_images(
                    model=img_model,
                    prompt=f"{clean_p}, stylized 3D animated film lighting, clean composition, no text",
                    config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio=aspect),
                )
                if res and getattr(res, "generated_images", None):
                    raw_bytes = res.generated_images[0].image.image_bytes
                    return PIL.Image.open(BytesIO(raw_bytes)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
            except Exception:
                pass

    seed = random.randint(10000, 999999)
    encoded = urllib.parse.quote(f"{clean_p}, 3d animation render cinematic lighting, no text")
    pol_host = "https://" + "image.pollinations" + ".ai"
    pol_url = f"{pol_host}/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(pol_url, timeout=8)
        if res.status_code == 200 and len(res.content) > 5000:
            return PIL.Image.open(BytesIO(res.content)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
    except Exception:
        pass

    return generate_procedural_background(width, height, scene_idx=scene_idx)


def draw_3d_character(draw, char_key, cx, cy, scale, t, expression="curious", facing=1):
    """Draws a 3D-shaded animated AI robot or cyber-explorer with articulated motion."""
    c = ROBOT_CAST.get(char_key, ROBOT_CAST["orion"])
    s = scale
    is_blink = abs(math.sin(t * 0.95)) > 0.95
    mouth_open = int(12 * abs(math.sin(t * 14.0)))
    wave_ang = math.sin(t * 4.2)
    stride = math.sin(t * 5.8)
    pupil_dx = int(7 * s * math.sin(t * 2.0)) + int(4 * s * facing)

    shadow_y = int(cy + 195 * s)
    draw.ellipse(
        [int(cx - 88 * s), shadow_y - int(14 * s), int(cx + 88 * s), shadow_y + int(14 * s)],
        fill=(4, 7, 16, 160),
    )

    if c["kind"] == "robot":
        hover_y = cy + int(12 * s * math.sin(t * 3.6))
        flame_h = int((28 + 16 * abs(math.sin(t * 18))) * s)
        draw.polygon(
            [
                (int(cx - 28 * s), int(hover_y + 120 * s)),
                (int(cx + 28 * s), int(hover_y + 120 * s)),
                (cx, int(hover_y + 120 * s + flame_h)),
            ],
            fill=(*c["glow"], 220),
        )
        draw.polygon(
            [
                (int(cx - 14 * s), int(hover_y + 120 * s)),
                (int(cx + 14 * s), int(hover_y + 120 * s)),
                (cx, int(hover_y + 120 * s + int(flame_h * 0.65))),
            ],
            fill=(255, 255, 255, 230),
        )

        arm_l_y = int(hover_y + 45 * s + 24 * s * wave_ang)
        arm_r_y = int(hover_y + 45 * s - 24 * s * wave_ang)
        draw.line([(int(cx - 66 * s), int(hover_y + 48 * s)), (int(cx - 118 * s), arm_l_y)], fill=c["trim"], width=max(5, int(16 * s)))
        draw.ellipse([int(cx - 132 * s), arm_l_y - int(15 * s), int(cx - 104 * s), arm_l_y + int(15 * s)], fill=c["accent"])
        draw.line([(int(cx + 66 * s), int(hover_y + 48 * s)), (int(cx + 118 * s), arm_r_y)], fill=c["trim"], width=max(5, int(16 * s)))
        draw.ellipse([int(cx + 104 * s), arm_r_y - int(15 * s), int(cx + 132 * s), arm_r_y + int(15 * s)], fill=c["accent"])

        # 3D Torso with specular highlight
        draw.rounded_rectangle(
            [int(cx - 72 * s), int(hover_y + 14 * s), int(cx + 72 * s), int(hover_y + 122 * s)],
            radius=int(26 * s), fill=c["body"], outline=c["accent"], width=max(2, int(5 * s)),
        )
        draw.rounded_rectangle(
            [int(cx - 56 * s), int(hover_y + 22 * s), int(cx - 18 * s), int(hover_y + 108 * s)],
            radius=int(10 * s), fill=(255, 255, 255, 70),
        )
        draw.ellipse([int(cx - 24 * s), int(hover_y + 46 * s), int(cx + 24 * s), int(hover_y + 94 * s)], fill=c["visor"], outline=c["accent"], width=2)
        draw.ellipse([int(cx - 12 * s), int(hover_y + 58 * s), int(cx + 12 * s), int(hover_y + 82 * s)], fill=c["glow"])

        # Antenna
        draw.line([(cx, int(hover_y - 96 * s)), (cx, int(hover_y - 138 * s))], fill=c["accent"], width=max(3, int(6 * s)))
        draw.ellipse([int(cx - 12 * s), int(hover_y - 152 * s), int(cx + 12 * s), int(hover_y - 128 * s)], fill=(250, 204, 21))

        # 3D Helmet Head + Visor
        draw.rounded_rectangle(
            [int(cx - 84 * s), int(hover_y - 100 * s), int(cx + 84 * s), int(hover_y + 12 * s)],
            radius=int(34 * s), fill=c["body"], outline=c["trim"], width=max(2, int(4 * s)),
        )
        draw.rounded_rectangle(
            [int(cx - 66 * s), int(hover_y - 76 * s), int(cx + 66 * s), int(hover_y - 8 * s)],
            radius=int(18 * s), fill=c["visor"], outline=c["glow"], width=max(2, int(3 * s)),
        )
        if is_blink:
            draw.line([(int(cx - 44 * s), int(hover_y - 42 * s)), (int(cx - 12 * s), int(hover_y - 42 * s))], fill=c["glow"], width=max(2, int(5 * s)))
            draw.line([(int(cx + 12 * s), int(hover_y - 42 * s)), (int(cx + 44 * s), int(hover_y - 42 * s))], fill=c["glow"], width=max(2, int(5 * s)))
        else:
            draw.ellipse([int(cx - 44 * s + pupil_dx), int(hover_y - 58 * s), int(cx - 14 * s + pupil_dx), int(hover_y - 26 * s)], fill=c["glow"])
            draw.ellipse([int(cx + 14 * s + pupil_dx), int(hover_y - 58 * s), int(cx + 44 * s + pupil_dx), int(hover_y - 26 * s)], fill=c["glow"])
            draw.ellipse([int(cx - 34 * s + pupil_dx), int(hover_y - 52 * s), int(cx - 24 * s + pupil_dx), int(hover_y - 42 * s)], fill=(255, 255, 255))
            draw.ellipse([int(cx + 24 * s + pupil_dx), int(hover_y - 52 * s), int(cx + 34 * s + pupil_dx), int(hover_y - 42 * s)], fill=(255, 255, 255))

        mh = max(4, int((4 + mouth_open) * s))
        draw.rounded_rectangle([int(cx - 26 * s), int(hover_y - 2 * s - mh // 2), int(cx + 26 * s), int(hover_y - 2 * s + mh // 2)], radius=3, fill=c["accent"])
        return

    # Articulated 3D-shaded Humanoid Character
    bob_y = int(abs(math.sin(t * 5.8)) * 9 * s)
    hy = cy - bob_y
    leg_l = int(18 * s * stride)
    leg_r = -leg_l
    draw.line([(int(cx - 24 * s), int(hy + 125 * s)), (int(cx - 28 * s + leg_l), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.line([(int(cx + 24 * s), int(hy + 125 * s)), (int(cx + 28 * s + leg_r), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.ellipse([int(cx - 44 * s + leg_l), int(hy + 176 * s), int(cx - 8 * s + leg_l), int(hy + 196 * s)], fill=c["accent"])
    draw.ellipse([int(cx + 8 * s + leg_r), int(hy + 176 * s), int(cx + 44 * s + leg_r), int(hy + 196 * s)], fill=c["accent"])

    hand_l_y = int(hy + 55 * s - 28 * s * wave_ang)
    hand_r_y = int(hy + 55 * s + 28 * s * wave_ang)
    draw.line([(int(cx - 52 * s), int(hy + 48 * s)), (int(cx - 102 * s), hand_l_y)], fill=c["trim"], width=max(4, int(16 * s)))
    draw.ellipse([int(cx - 114 * s), hand_l_y - int(12 * s), int(cx - 90 * s), hand_l_y + int(12 * s)], fill=c["body"])
    draw.line([(int(cx + 52 * s), int(hy + 48 * s)), (int(cx + 102 * s), hand_r_y)], fill=c["trim"], width=max(4, int(16 * s)))
    draw.ellipse([int(cx + 90 * s), hand_r_y - int(12 * s), int(cx + 114 * s), hand_r_y + int(12 * s)], fill=c["body"])

    draw.rounded_rectangle([int(cx - 58 * s), int(hy + 32 * s), int(cx + 58 * s), int(hy + 135 * s)], radius=int(24 * s), fill=c["trim"], outline=c["accent"], width=max(2, int(4 * s)))
    draw.polygon([(int(cx - 20 * s), int(hy + 34 * s)), (int(cx + 20 * s), int(hy + 34 * s)), (cx, int(hy + 86 * s))], fill=c["accent"])

    draw.ellipse([int(cx - 72 * s), int(hy - 95 * s), int(cx + 72 * s), int(hy + 45 * s)], fill=c["body"], outline=(15, 23, 42), width=max(2, int(3 * s)))
    draw.chord([int(cx - 78 * s), int(hy - 116 * s), int(cx + 78 * s), int(hy - 16 * s)], start=175, end=5, fill=c["trim"])

    for side in (-1, 1):
        ex = int(cx + side * 26 * s)
        ey = int(hy - 28 * s)
        if is_blink:
            draw.line([(int(ex - 16 * s), ey), (int(ex + 16 * s), ey)], fill=(15, 23, 42), width=max(2, int(4 * s)))
        else:
            draw.ellipse([int(ex - 17 * s), int(ey - 19 * s), int(ex + 17 * s), int(ey + 19 * s)], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.ellipse([int(ex - 9 * s + pupil_dx), int(ey - 10 * s), int(ex + 9 * s + pupil_dx), int(ey + 10 * s)], fill=c["glow"])
            draw.ellipse([int(ex - 4 * s + pupil_dx), int(ey - 5 * s), int(ex + 4 * s + pupil_dx), int(ey + 5 * s)], fill=(15, 23, 42))

    if mouth_open > 3:
        mh = int(mouth_open * s)
        draw.ellipse([int(cx - 20 * s), int(hy + 12 * s), int(cx + 20 * s), int(hy + 14 * s + mh)], fill=(153, 27, 27), outline=(15, 23, 42), width=2)
    else:
        draw.arc([int(cx - 20 * s), int(hy + 4 * s), int(cx + 20 * s), int(hy + 26 * s)], start=10, end=170, fill=(15, 23, 42), width=max(2, int(4 * s)))


def draw_educational_diagram(draw, diagram_type, diagram_data, box, prog, t):
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    draw.rounded_rectangle([x0, y0, x1, y1], radius=22, fill=(10, 16, 36, 215), outline=(56, 189, 248, 220), width=3)

    f_title = get_font(26 if bw >= 700 else 24)
    f_node = get_font(22 if bw >= 700 else 20)
    caption = sanitize_text(diagram_data.get("caption", "AI CONCEPT FLOW")).upper()
    cw = get_text_width(f_title, caption)
    draw.text((x0 + (bw - cw) // 2, y0 + 16), caption, font=f_title, fill=(250, 204, 21))

    cy = y0 + bh // 2 + 12

    if diagram_type == "comparison_split":
        mid = x0 + bw // 2
        draw.line([(mid, y0 + 68), (mid, y1 - 24)], fill=(148, 163, 184, 150), width=3)
        lt = sanitize_text(diagram_data.get("left_title", "OLD AI"))[:18]
        lm = sanitize_text(diagram_data.get("left_metric", "Manual"))[:18]
        rt = sanitize_text(diagram_data.get("right_title", "NEW AI"))[:18]
        rm = sanitize_text(diagram_data.get("right_metric", "Autonomous"))[:18]
        draw.rounded_rectangle([x0 + 24, y0 + 82, mid - 24, y1 - 36], radius=16, fill=(51, 28, 42, 220), outline=(244, 63, 94), width=3)
        draw.text((x0 + 44, y0 + 104), lt, font=f_node, fill=(244, 63, 94))
        draw.text((x0 + 44, y0 + 146), lm, font=f_title, fill=(255, 255, 255))
        draw.rounded_rectangle([mid + 24, y0 + 82, x1 - 24, y1 - 36], radius=16, fill=(14, 48, 60, 220), outline=(56, 189, 248), width=3)
        draw.text((mid + 44, y0 + 104), rt, font=f_node, fill=(56, 189, 248))
        draw.text((mid + 44, y0 + 146), rm, font=f_title, fill=(250, 204, 21))
        return

    if diagram_type == "agent_loop":
        nodes = [sanitize_text(n)[:12] for n in diagram_data.get("nodes", ["Observe", "Plan", "Act", "Verify"])[:4]]
        rx, ry = int(bw * 0.28), int(bh * 0.25)
        cx_m = x0 + bw // 2
        draw.ellipse([cx_m - rx, cy - ry, cx_m + rx, cy + ry], outline=(56, 189, 248, 170), width=4)
        ang_cur = prog * math.pi * 4.0
        px = cx_m + int(rx * math.cos(ang_cur))
        py = cy + int(ry * math.sin(ang_cur))
        draw.ellipse([px - 12, py - 12, px + 12, py + 12], fill=(250, 204, 21))
        coords = [(cx_m, cy - ry), (cx_m + rx, cy), (cx_m, cy + ry), (cx_m - rx, cy)]
        for i, label in enumerate(nodes):
            nx, ny = coords[i % 4]
            active = int(prog * 8) % 4 == i
            fill_c = (236, 72, 153) if active else (30, 41, 59)
            draw.rounded_rectangle([nx - 76, ny - 26, nx + 76, ny + 26], radius=12, fill=fill_c, outline=(56, 189, 248), width=2)
            lw = get_text_width(f_node, label)
            draw.text((nx - lw // 2, ny - 12), label, font=f_node, fill=(255, 255, 255))
        return

    if diagram_type == "neural_network":
        nodes = [sanitize_text(n)[:12] for n in diagram_data.get("nodes", ["Input", "Reason", "Verify", "Output"])[:4]]
        cols_x = [x0 + int(bw * (0.14 + 0.24 * i)) for i in range(4)]
        rows_y = [cy - 55, cy, cy + 55]
        for c_i in range(3):
            for y_a in rows_y:
                for y_b in rows_y:
                    draw.line([(cols_x[c_i], y_a), (cols_x[c_i + 1], y_b)], fill=(56, 189, 248, 120), width=2)
        wave_col = int(prog * 8) % 4
        for c_i, lx in enumerate(cols_x):
            for ly in rows_y:
                col = (250, 204, 21) if c_i == wave_col else (56, 189, 248)
                draw.ellipse([lx - 14, ly - 14, lx + 14, ly + 14], fill=col, outline=(255, 255, 255), width=2)
            lbl = nodes[c_i] if c_i < len(nodes) else ""
            lw = get_text_width(f_node, lbl)
            draw.text((lx - lw // 2, y1 - 42), lbl, font=f_node, fill=(226, 232, 240))
        return

    # pipeline_flow / timeline_evolution / vector_space default flow
    nodes = [sanitize_text(n)[:14] for n in diagram_data.get("nodes", ["Step 1", "Step 2", "Step 3", "Step 4"])[:4]]
    n_cnt = max(2, len(nodes))
    step_w = (bw - 80) // n_cnt
    active_step = min(n_cnt - 1, int(prog * n_cnt * 1.4) % n_cnt)
    for i, label in enumerate(nodes):
        nx0 = x0 + 40 + i * step_w
        nx1 = nx0 + step_w - 28
        fill_c = (236, 72, 153) if i == active_step else (30, 41, 59)
        out_c = (250, 204, 21) if i == active_step else (56, 189, 248)
        draw.rounded_rectangle([nx0, cy - 42, nx1, cy + 42], radius=14, fill=fill_c, outline=out_c, width=3)
        lw = get_text_width(f_node, label)
        draw.text((nx0 + ((nx1 - nx0) - lw) // 2, cy - 12), label, font=f_node, fill=(255, 255, 255))
        if i < n_cnt - 1:
            draw.line([(nx1, cy), (nx1 + 28, cy)], fill=(250, 204, 21), width=4)


def generate_longform_thumbnail(hook_text, badge_text, scene_prompt, char_key, is_short=False, output_file="longform_thumbnail.png"):
    w, h = (1080, 1920) if is_short else (1280, 720)
    print(f"🖼️ Step 4: Generating viral 3D Robot thumbnail ({w}x{h}) -> {output_file}...")
    bg = get_scene_image(scene_prompt, scene_idx=random.randint(0, 3), width=w, height=h).convert("RGBA")

    overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = PIL.ImageDraw.Draw(overlay)
    if is_short:
        od.rectangle([0, 0, w, 430], fill=(8, 12, 26, 175))
        od.rectangle([0, 1180, w, h], fill=(8, 12, 26, 190))
    else:
        od.rectangle([0, 0, int(w * 0.64), h], fill=(8, 12, 26, 170))

    comp = PIL.Image.alpha_composite(bg, overlay)
    draw = PIL.ImageDraw.Draw(comp)
    border_c = (250, 204, 21) if not is_short else (56, 189, 248)
    draw.rectangle([12, 12, w - 12, h - 12], outline=border_c, width=10)

    if is_short:
        draw_3d_character(draw, char_key, cx=w // 2, cy=810, scale=1.9, t=0.45, expression="excited", facing=1)
    else:
        draw_3d_character(draw, char_key, cx=995, cy=385, scale=1.65, t=0.45, expression="excited", facing=-1)

    badge_font = get_font(34 if is_short else 32)
    title_font = get_font(76 if is_short else 74)
    b_txt = sanitize_text(badge_text).upper()
    bw = get_text_width(badge_font, b_txt) + 44
    bx, by = ((w - bw) // 2, 110) if is_short else (60, 56)
    draw.rounded_rectangle([bx, by, bx + bw, by + 62], radius=14, fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    draw.text((bx + 22, by + 13), b_txt, font=badge_font, fill=(255, 255, 255))

    words = sanitize_text(hook_text).upper().split()
    max_w = w - 140 if is_short else 700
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

    y_txt = 1280 if is_short else 185
    for idx, line in enumerate(lines[:3]):
        lx = (w - get_text_width(title_font, line)) // 2 if is_short else 60
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4), (0, 6)]:
            draw.text((lx + dx, y_txt + dy), line, font=title_font, fill=(0, 0, 0))
        fill_col = (250, 204, 21) if idx == 0 else (255, 255, 255)
        draw.text((lx, y_txt), line, font=title_font, fill=fill_col)
        y_txt += 94

    comp.convert("RGB").save(output_file, quality=95)
    print(f"   ✅ Viral 3D Robot Thumbnail saved: {output_file}")
    return output_file


# ==============================================================================
# STEP 5: 3D ROBOT + ANIMATED DIAGRAM VIDEO RENDERER (16:9 & 9:16)
# ==============================================================================
def compute_character_pose(motion, progress, w, h, is_short):
    if is_short:
        base_y = int(h * 0.62)
        if motion == "walk_in_left":
            return int(w * 0.18 + (w * 0.32) * min(1.0, progress * 1.4)), base_y, 1
        if motion == "patrol_across":
            return int(w * 0.22 + (w * 0.56) * progress), base_y, 1
        if motion == "float_orbit":
            cx = int(w * 0.50 + (w * 0.16) * math.sin(progress * math.pi * 2.0))
            cy = int(base_y + (h * 0.025) * math.cos(progress * math.pi * 2.0))
            return cx, cy, (1 if math.cos(progress * math.pi * 2.0) >= 0 else -1)
        return int(w * 0.50 + (w * 0.06) * math.sin(progress * math.pi * 3.0)), base_y, 1

    # 16:9 Widescreen: robot on left stage (15%-34%) while diagram occupies right stage
    base_y = int(h * 0.47)
    if motion == "walk_in_left":
        return int(w * 0.12 + (w * 0.15) * min(1.0, progress * 1.4)), base_y, 1
    if motion == "patrol_across":
        return int(w * 0.15 + (w * 0.16) * math.sin(progress * math.pi)), base_y, 1
    if motion == "float_orbit":
        cx = int(w * 0.23 + (w * 0.06) * math.sin(progress * math.pi * 2.0))
        cy = int(base_y + (h * 0.04) * math.cos(progress * math.pi * 2.0))
        return cx, cy, (1 if math.cos(progress * math.pi * 2.0) >= 0 else -1)
    return int(w * 0.23), int(base_y - (h * 0.02) * progress), 1


def render_3d_curator_video(video_spec, is_short=False, output_file="longform_ai_video.mp4"):
    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 15 if is_short else 12
    scenes = video_spec["scenes"]
    prefix = os.path.splitext(os.path.basename(output_file))[0]
    print(f"🎬 Step 5: Rendering 3D AI Robot Video ({w}x{h} @ {fps}fps, {len(scenes)} scenes) -> {output_file}...")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode video.")

    font_header = get_font(30 if is_short else 28)
    font_act = get_font(34 if is_short else 32)
    font_cap = get_font(40 if is_short else 38)
    font_small = get_font(22)

    temp_files = []
    segment_files = []
    total_dur = 0.0

    for idx, scene in enumerate(scenes):
        char_key = scene.get("character", "orion")
        char_info = ROBOT_CAST.get(char_key, ROBOT_CAST["orion"])
        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        asyncio.run(synthesize_slide_audio(scene["narration"], apath, voice=char_info["voice"]))
        dur = get_audio_duration(apath) + 0.5
        if is_short and total_dur + dur > 57.5:
            dur = max(4.0, 57.5 - total_dur)
        total_dur += dur

        bg_big_w, bg_big_h = int(w * 1.10), int(h * 1.10)
        bg_img = get_scene_image(scene.get("animation_prompt", ""), idx, bg_big_w, bg_big_h)

        words = sanitize_text(scene["narration"]).split()
        max_cap_w = w - 140 if is_short else w - 260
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
        char_scale = 1.25 if is_short else 1.22
        act_title = sanitize_text(scene.get("on_screen_text", scene.get("act", "AI STORY"))).upper()
        badge_txt = f"{char_info['name'].upper()} • {scene.get('act', 'STORY').upper()}"
        diag_box = (60, 210, w - 60, 620) if is_short else (int(w * 0.43), 185, w - 60, 725)

        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)

                dx = int((bg_big_w - w) * (prog if idx % 2 == 0 else (1.0 - prog)))
                dy = int((bg_big_h - h) * 0.5 * prog)
                frame = bg_img.crop((dx, dy, dx + w, dy + h)).convert("RGBA")
                draw = PIL.ImageDraw.Draw(frame)

                draw.rectangle([0, 0, w, 96], fill=(10, 15, 30, 200))
                draw.text((40, 30), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
                bw = get_text_width(font_header, badge_txt)
                draw.rounded_rectangle([w - bw - 70, 20, w - 30, 76], radius=12, fill=(236, 72, 153, 230))
                draw.text((w - bw - 50, 30), badge_txt, font=font_header, fill=(255, 255, 255))

                aw = get_text_width(font_act, act_title)
                ax = (w - aw) // 2
                draw.rounded_rectangle([ax - 24, 112, ax + aw + 24, 166], radius=12, fill=(15, 23, 42, 210), outline=(250, 204, 21), width=2)
                draw.text((ax, 122), act_title, font=font_act, fill=(250, 204, 21))

                draw_educational_diagram(
                    draw,
                    scene.get("diagram_type", "pipeline_flow"),
                    scene.get("diagram_data", {}),
                    diag_box,
                    prog,
                    t,
                )

                cx, cy, facing = compute_character_pose(scene.get("motion", "patrol_across"), prog, w, h, is_short)
                draw_3d_character(
                    draw,
                    char_key,
                    cx=cx,
                    cy=cy,
                    scale=char_scale,
                    t=t,
                    expression=scene.get("expression", "curious"),
                    facing=facing,
                )

                box_top = h - 350 if is_short else h - 205
                box_bot = h - 130 if is_short else h - 55
                draw.rounded_rectangle([40, box_top, w - 40, box_bot], radius=18, fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(1, len(words))
                active_idx = int(prog * total_words)
                word_offsets = []
                running = 0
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

                ly = box_top + 22
                for l_offset, ln_words in enumerate(visible_lines):
                    line_idx = win_start + l_offset
                    w_counter = word_offsets[line_idx][0]
                    full_l_w = get_text_width(font_cap, " ".join(ln_words))
                    lx = (w - full_l_w) // 2
                    for w_tok in ln_words:
                        col = (250, 204, 21) if w_counter <= active_idx else (241, 245, 249)
                        draw.text((lx, ly), w_tok + " ", font=font_cap, fill=col)
                        lx += get_text_width(font_cap, w_tok + " ")
                        w_counter += 1
                    ly += 54

                draw.rectangle([0, 96, int(w * prog), 103], fill=(250, 204, 21))
                draw.text((40, h - 38), "3D AI ROBOT EXPLAINER • FAIR USE COMMENTARY (17 U.S.C. § 107)", font=font_small, fill=(148, 163, 184))

                # Smooth fade transition on first/last 4 frames
                fade_alpha = 0
                if f_i < 4:
                    fade_alpha = int(180 * (1.0 - f_i / 4.0))
                elif f_i >= num_frames - 4:
                    fade_alpha = int(180 * (1.0 - (num_frames - 1 - f_i) / 4.0))
                if fade_alpha > 0:
                    fade_ov = PIL.Image.new("RGBA", (w, h), (6, 10, 22, fade_alpha))
                    frame = PIL.Image.alpha_composite(frame, fade_ov)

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
# STEP 6: YOUTUBE UPLOAD (PRESERVING ATTRIBUTION & AFFILIATE LINKS)
# ==============================================================================
def build_youtube_description(video_spec, topic_item, sources):
    clean_desc = sanitize_youtube_description(video_spec.get("description", ""))
    hashtags_str = " ".join(video_spec.get("hashtags", []))
    source_title = sanitize_text(topic_item.get("title", "Original AI News"))
    source_channel = sanitize_text(topic_item.get("channel", "Tech Digest"))
    source_url = sanitize_text(topic_item.get("url", "https://" + "youtube.com"))

    legal_attribution = (
        "📌 SOURCE CREDIT & ATTRIBUTION:\n"
        f"Original Video / News: {source_title}\n"
        f"Original Creator: {source_channel}\n"
        f"Original Link: {source_url}\n"
        "License: Creative Commons CC-BY / Transformative Fair Use (17 U.S.C. § 107)\n\n"
        "⚖️ LEGAL STATEMENT & COPYRIGHT COMPLIANCE:\n"
        "This video presents an original, transformative news synthesis, commentary, educational breakdown, "
        "and technical analysis of recent AI developments under 17 U.S.C. Section 107.\n\n"
        "🤖 AI PRODUCTION DISCLAIMER:\n"
        "Narrated using AI synthesis and produced with 3D animated AI robot characters for education and research."
    )
    sources_block = "\n".join(strip_html_and_angles(s) for s in sources)
    raw = (
        f"{clean_desc[:2600]}\n\n{hashtags_str}\n\n"
        f"{legal_attribution}\n\n"
        f"📚 VERIFIED SOURCES:\n{sources_block}"
        f"{AFFILIATE_FOOTER}"
    )
    return sanitize_youtube_description(raw)[:5000]


def upload_longform_to_youtube(video_file, video_spec, topic_item, sources, thumbnail_file=None):
    clean_title = truncate_at_word(video_spec.get("title", "3D AI Robot Breakdown"), 100)
    full_description = build_youtube_description(video_spec, topic_item, sources)
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    if not os.path.exists(video_file) or os.path.getsize(video_file) < 10000:
        print(f"   ⚠️ Video file missing or too small ({video_file}). Skipping upload.")
        return None

    youtube = get_youtube_client()
    if not youtube:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description,
            "tags": [sanitize_text(t) for t in video_spec.get("tags", []) if sanitize_text(t)][:15],
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    for attempt in range(2):
        try:
            media = MediaFileUpload(video_file, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
            request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
            response = None
            while response is None:
                status, response = request.next_chunk()
                if status:
                    print(f"   Upload Progress: {int(status.progress() * 100)}%")

            video_id = response.get("id")
            print(f"   🎉 SUCCESS! Published live: https://youtu.be/{video_id}")

            if thumbnail_file and os.path.exists(thumbnail_file):
                try:
                    youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                    print("   🖼️ Custom thumbnail updated successfully!")
                except Exception as e:
                    print(f"   ⚠️ Thumbnail upload note: {e}")

            return video_id
        except Exception as e:
            err_str = str(e)
            if "uploadLimitExceeded" in err_str or "429" in err_str or "quotaExceeded" in err_str:
                print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Video preserved locally without failing workflow.")
                return None
            if attempt == 0:
                print(f"   ⚠️ Upload attempt 1 note ({e}); retrying...")
                time.sleep(3)
            else:
                print(f"   ⚠️ YouTube upload failed: {e}")
                return None
    return None


# ==============================================================================
# MAIN EXECUTION PIPELINE (16:9 LONG VIDEO + 9:16 DERIVED SHORT)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING 7-DAY VIRAL 3D AI ROBOT CURATOR PIPELINE (LONG + SHORT)")
    print("======================================================================")

    history_file = "longform_curator_history.json"
    topic_item, _, _, local_history = fetch_longform_ai_trends(history_file)
    raw_pkg = generate_longform_script(topic_item)
    pkg = verify_dual_package(raw_pkg)
    sources = pkg.get("fact_check_sources", [])

    # 1. Long-Form 16:9 Video + Thumbnail
    long_spec = pkg["long_video"]
    long_thumb = generate_longform_thumbnail(
        hook_text=long_spec.get("thumb_hook", "7-DAY AI BREAKTHROUGH"),
        badge_text=long_spec.get("thumb_badge", "3D ROBOT EXPLAINER"),
        scene_prompt=long_spec["scenes"][0].get("animation_prompt", ""),
        char_key=long_spec["scenes"][0].get("character", "orion"),
        is_short=False,
        output_file="longform_thumbnail.png",
    )
    long_file = render_3d_curator_video(long_spec, is_short=False, output_file="longform_ai_video.mp4")
    long_id = upload_longform_to_youtube(long_file, long_spec, topic_item, sources, thumbnail_file=long_thumb)

    # 2. Derived 9:16 Short + Thumbnail
    short_spec = pkg["short_video"]
    short_thumb = generate_longform_thumbnail(
        hook_text=short_spec.get("thumb_hook", "THE AI SHIFT"),
        badge_text=short_spec.get("thumb_badge", "3D AI #SHORTS"),
        scene_prompt=short_spec["scenes"][0].get("animation_prompt", ""),
        char_key=short_spec["scenes"][0].get("character", "orion"),
        is_short=True,
        output_file="longform_short_thumbnail.png",
    )
    short_file = render_3d_curator_video(short_spec, is_short=True, output_file="longform_ai_short.mp4")
    short_id = upload_longform_to_youtube(short_file, short_spec, topic_item, sources, thumbnail_file=short_thumb)

    if long_id or short_id:
        local_history["hashes"].append(hashlib.md5(sanitize_text(topic_item["title"]).lower().encode("utf-8")).hexdigest())
        local_history["fingerprints"].append(compute_fingerprint(topic_item["title"]))
        local_history["titles"].append(topic_item["title"])
        if topic_item.get("id"):
            local_history["video_ids"].append(topic_item["id"])
        local_history["entries"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "topic": topic_item["title"],
            "long_youtube_id": long_id,
            "short_youtube_id": short_id,
        })
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated longform_curator_history.json")

    print("======================================================================")
    print("✅ 7-DAY VIRAL 3D AI ROBOT CURATOR PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
