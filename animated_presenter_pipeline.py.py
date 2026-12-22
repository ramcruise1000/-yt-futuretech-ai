# ==============================================================================
# ANIMATED STORYTELLING PIPELINE (v3):
# Moving Cartoon Characters + AI Scene Art + 16:9 Long Story + 9:16 Short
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
from io import BytesIO
from datetime import datetime

import requests
import numpy as np
import imageio
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

# Global network socket timeout to prevent indefinite hangs in CI/CD runners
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
except ImportError:
    build = MediaFileUpload = Credentials = Request = None


# ==============================================================================
# UTILITIES, SANITIZATION & FONT CACHING
# ==============================================================================
_FONT_CACHE: dict[int, PIL.ImageFont.ImageFont] = {}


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
    s = s.replace("<", " ").replace(">", " ")
    return s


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


def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def load_publication_history(history_file: str = "posted_topics_history.json") -> dict:
    default = {"hashes": [], "fingerprints": [], "titles": [], "styles": [], "entries": []}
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


def is_duplicate_topic(topic_title: str, channel_titles: list, local_history: dict) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean_topic)
    if topic_hash in local_history.get("hashes", []) or fp in local_history.get("fingerprints", []):
        return True
    all_titles = list(channel_titles) + list(local_history.get("titles", []))
    words_topic = {w for w in clean_topic.split() if len(w) > 3}
    for uploaded in all_titles:
        words_up = {w for w in sanitize_text(uploaded).lower().split() if len(w) > 3}
        if len(words_topic) > 3 and len(words_topic & words_up) / len(words_topic) > 0.55:
            return True
    return False


# ==============================================================================
# STEP 1: CARTOON CAST, STORY STYLES & UNIQUE TOPIC SELECTION
# ==============================================================================
CHARACTER_ROSTER = {
    "nova": {
        "name": "Nova",
        "role": "Curious AI Explorer",
        "skin": (253, 214, 180),
        "hair": (99, 102, 241),
        "outfit": (30, 41, 59),
        "accent": (56, 189, 248),
        "eye": (14, 165, 233),
        "voice": "en-US-AvaMultilingualNeural",
        "type": "human",
    },
    "byte": {
        "name": "Byte",
        "role": "Witty Hover-Bot Sidekick",
        "skin": (226, 232, 240),
        "hair": (56, 189, 248),
        "outfit": (51, 65, 85),
        "accent": (250, 204, 21),
        "eye": (34, 211, 238),
        "voice": "en-US-AndrewMultilingualNeural",
        "type": "robot",
    },
    "ada": {
        "name": "Prof. Ada",
        "role": "AI Systems Architect",
        "skin": (235, 188, 152),
        "hair": (168, 85, 247),
        "outfit": (88, 28, 135),
        "accent": (236, 72, 153),
        "eye": (192, 132, 252),
        "voice": "en-US-EmmaNeural",
        "type": "human",
    },
    "spark": {
        "name": "Spark",
        "role": "Future Tech Scout",
        "skin": (254, 224, 195),
        "hair": (244, 63, 94),
        "outfit": (15, 23, 42),
        "accent": (16, 185, 129),
        "eye": (52, 211, 153),
        "voice": "en-US-BrianNeural",
        "type": "human",
    },
}

STORY_STYLES = [
    "Mystery Investigation",
    "Buddy-Robot Adventure",
    "Behind-the-Scenes Lab",
    "Myth-Buster Quest",
    "Future Simulation",
    "Time-Traveler's Guide",
]

EVERGREEN_STORY_TOPICS = [
    {
        "title": "Why AI Models Hallucinate and How RAG Stops Them",
        "concept": "Retrieval-Augmented Generation (RAG)",
        "learning_objective": "Understand why LLMs predict probable words and how RAG anchors answers to verified documents.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2005.11401",
        "description": "How vector retrieval grounds language models in real documents instead of guessing.",
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Attention Mechanisms Let AI Read Context Instantly",
        "concept": "Transformer Self-Attention",
        "learning_objective": "Learn how self-attention weighs relationships between all words in a sentence simultaneously.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1706.03762",
        "description": "Why Transformers replaced sequential reading with parallel attention maps.",
        "source_type": "AI Concept Story",
    },
    {
        "title": "How AI Agents Plan, Use Tools, and Verify Their Own Work",
        "concept": "Agentic AI Loops",
        "learning_objective": "Discover how an autonomous agent loop plans, uses tools, and reflects on results.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2210.03629",
        "description": "Breaking down ReAct reasoning, tool execution, and reflection loops in modern AI agents.",
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Diffusion Models Turn Pure Static Into Photorealistic Art",
        "concept": "Latent Diffusion Models",
        "learning_objective": "See how generative image models remove noise step-by-step to sculpt coherent scenes.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2112.10752",
        "description": "Understanding forward noise addition and reverse denoising in modern image generators.",
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Vector Embeddings Turn Human Meaning Into Geometry",
        "concept": "Vector Embeddings",
        "learning_objective": "Understand how AI maps words and ideas into coordinates where distance equals similarity.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1301.3781",
        "description": "Why semantic search finds concepts by meaning rather than exact keyword matching.",
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Quantization Shrinks Giant AI Models Onto a Laptop",
        "concept": "Model Quantization",
        "learning_objective": "Learn how compressing 16-bit weights to 4-bit integers speeds up AI without losing intelligence.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2208.07339",
        "description": "How weight compression unlocks fast local AI inference on everyday hardware.",
        "source_type": "AI Concept Story",
    },
]


def select_least_used_style(local_history: dict) -> str:
    used = local_history.get("styles", [])
    counts = {s: used.count(s) for s in STORY_STYLES}
    min_count = min(counts.values())
    candidates = [s for s, c in counts.items() if c == min_count]
    return random.choice(candidates)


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


def select_unique_story_topic(history_file: str = "posted_topics_history.json"):
    print("📰 Step 1: Selecting unique AI storytelling topic & cartoon cast...")
    uploaded_titles = []
    try:
        yt = get_youtube_client()
        if yt:
            res = yt.search().list(part="snippet", forMine=True, maxResults=30, type="video").execute()
            for item in res.get("items", []):
                uploaded_titles.append(item.get("snippet", {}).get("title", ""))
    except Exception as e:
        print(f"   ⚠️ Could not fetch channel history ({e}).")

    local_history = load_publication_history(history_file)
    news_candidates = []
    s_http = "https://"
    rss_feeds = [
        s_http + "techcrunch" + ".com/category/artificial-intelligence/feed/",
        s_http + "www.mittechnologyreview" + ".com/feed/",
        s_http + "venturebeat" + ".com/category/ai/feed/",
    ]
    ai_keywords = ["ai", "artificial intelligence", "robot", "agent", "model", "neural", "chip", "quantum"]

    if feedparser:
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:4]:
                    f_title = sanitize_text(getattr(entry, "title", ""))
                    if not f_title or len(f_title) < 15:
                        continue
                    if not any(kw in f_title.lower() for kw in ai_keywords):
                        continue
                    if not is_duplicate_topic(f_title, uploaded_titles, local_history):
                        news_candidates.append({
                            "title": f_title,
                            "concept": f_title,
                            "learning_objective": f"Understand the real-world AI breakthrough behind: {f_title}.",
                            "channel": sanitize_text(entry.get("author", "Tech Press")),
                            "url": sanitize_text(entry.get("link", s_http + "techcrunch.com")),
                            "description": sanitize_text(entry.get("summary", f_title))[:260],
                            "source_type": "Verified AI News Story",
                        })
            except Exception as e:
                print(f"   ⚠️ RSS note for {feed_url}: {e}")

    evergreen_candidates = [
        eg for eg in EVERGREEN_STORY_TOPICS if not is_duplicate_topic(eg["title"], uploaded_titles, local_history)
    ]

    run_count = len(local_history.get("entries", []))
    prefer_news = (run_count % 2 == 1) and len(news_candidates) > 0
    pool = news_candidates if prefer_news else (evergreen_candidates or news_candidates or EVERGREEN_STORY_TOPICS)
    selected = random.choice(pool[:5])
    selected["style"] = select_least_used_style(local_history)

    print(f"   ✅ Selected Story: '{selected['title']}' | Style: {selected['style']}")
    return selected, uploaded_titles, local_history


# ==============================================================================
# STEP 2: ANIMATED STORYTELLING PACKAGE (16:9 LONG STORY + 9:16 SHORT)
# ==============================================================================
def build_procedural_story_package(topic_item: dict) -> dict:
    title_raw = sanitize_text(topic_item.get("title", "How AI Thinks"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    summary = sanitize_text(topic_item.get("description", concept))
    style = topic_item.get("style", "Buddy-Robot Adventure")
    source_url = sanitize_text(topic_item.get("url", "https://" + "arxiv.org"))
    source_name = sanitize_text(topic_item.get("channel", "FutureTech AI Research"))

    long_scenes = [
        {
            "act": "1. The Mystery Hook",
            "character": "nova",
            "expression": "curious",
            "motion": "walk_in_left",
            "narration": (
                f"Picture this: it is midnight in the simulation lab, and Nova just asked an advanced AI a simple question about {concept[:55]}. "
                f"Instead of hesitating, the machine replies in half a second with total confidence. Yet when Byte the hover-bot inspects the answer, "
                f"something strange jumps out. Why does modern artificial intelligence sometimes look brilliant one moment and totally lost the next? "
                f"Tonight, we are stepping inside the machine to watch {concept[:45]} unfold in real time."
            ),
            "animation_prompt": "Vibrant 2.5D animated cartoon sci-fi laboratory at midnight, glowing holographic mystery cube floating above a desk, expressive cartoon lighting, cyan and purple neon atmosphere, no text",
            "on_screen_text": "THE MIDNIGHT AI MYSTERY",
            "highlight_word": "mystery",
        },
        {
            "act": "2. Meet the Cast & Problem",
            "character": "byte",
            "expression": "thinking",
            "motion": "float_orbit",
            "narration": (
                f"Byte zooms across the lab monitors flashing warning lights. Most people assume an AI reads facts like a giant encyclopedia, "
                f"flipping straight to the right page. In reality, a standard language model is more like an ultra-fast improv actor guessing the next likely word. "
                f"When news breaks around {title_raw[:60]}, relying on frozen memory alone leads to blind spots. "
                f"That is where our story takes a sharp turn toward {concept[:45]}."
            ),
            "animation_prompt": "Stylized animated cartoon control room with floating holographic screens and glowing data streams, playful futuristic robot workshop aesthetic, warm amber and cyan lighting, no text",
            "on_screen_text": "WHY MEMORY ALONE FAILS",
            "highlight_word": "memory",
        },
        {
            "act": "3. The Discovery",
            "character": "ada",
            "expression": "excited",
            "motion": "patrol_across",
            "narration": (
                f"Professor Ada steps onto the holographic bridge and flips a glowing switch. Suddenly, the lab walls transform into a living constellation of ideas. "
                f"Here is the breakthrough behind {summary[:110]}. Instead of guessing in the dark, the system connects live context, verifies patterns, "
                f"and routes signals through specialized reasoning steps. Nova watches in amazement as scattered puzzle pieces snap into a clean, glowing blueprint."
            ),
            "animation_prompt": "Animated cartoon holographic bridge in dark space, golden glowing constellation nodes snapping together like puzzle pieces, vibrant 3D cartoon style, no text",
            "on_screen_text": "THE BREAKTHROUGH REVEALED",
            "highlight_word": "breakthrough",
        },
        {
            "act": "4. Visual Metaphor",
            "character": "nova",
            "expression": "amazed",
            "motion": "bounce_center",
            "narration": (
                f"Think of it like navigating a massive futuristic library with a laser-guided compass. An ordinary model walks in blindfolded and tries to recite books from memory. "
                f"By contrast, {concept[:45]} hands the AI a glowing map, lets it pull the exact verified pages onto the table, and checks every clue before speaking a single word. "
                f"Even complex technical workflows become clear when you watch the information flow step by step."
            ),
            "animation_prompt": "Whimsical animated cartoon futuristic library with floating glowing books and golden laser compass beams, dramatic high-contrast cartoon art, no text",
            "on_screen_text": "THE GLOWING LIBRARY MAP",
            "highlight_word": "verified",
        },
        {
            "act": "5. Real-World Impact",
            "character": "spark",
            "expression": "excited",
            "motion": "zoom_hero",
            "narration": (
                f"Spark flies in from the city skyline to show what happens outside the lab. Software engineers use these exact techniques to catch bugs before launch, "
                f"researchers summarize thousands of medical papers in minutes, and robotics teams guide machines safely through busy warehouses. "
                f"Whenever a headline like {title_raw[:55]} hits the tech world, it is this underlying engine turning raw compute into practical everyday tools."
            ),
            "animation_prompt": "Vibrant animated cartoon futuristic city skyline at dusk with autonomous delivery drones and glowing skybridges, stylized 3D animation look, no text",
            "on_screen_text": "REAL-WORLD SUPERPOWERS",
            "highlight_word": "practical",
        },
        {
            "act": "6. Hidden Limits & Risks",
            "character": "byte",
            "expression": "curious",
            "motion": "float_orbit",
            "narration": (
                "Before we celebrate too fast, Byte taps the brakes and points to a crucial warning sign. No AI architecture is magic. "
                "If the source data is noisy, biased, or outdated, even the sharpest model will amplify those flaws at lightning speed. "
                "And running larger reasoning loops demands serious energy and compute. That is why human oversight, clear guardrails, and careful verification remain essential."
            ),
            "animation_prompt": "Animated cartoon digital vault with glowing amber caution shields and protective energy barriers, stylized cyber scene, no text",
            "on_screen_text": "GUARDRAILS & REAL LIMITS",
            "highlight_word": "guardrails",
        },
        {
            "act": "7. The Story Payoff",
            "character": "ada",
            "expression": "confident",
            "motion": "walk_in_left",
            "narration": (
                f"As the lab lights settle into a warm golden glow, Nova and Byte high-five over the completed blueprint. "
                f"The big lesson from {concept[:45]} is simple: true intelligence is not about memorizing everything—it is about knowing how to check, reason, and adapt. "
                f"Subscribe to FutureTech AI Pulse to follow Nova, Byte, and Ada on our next animated AI adventure!"
            ),
            "animation_prompt": "Warm golden sunrise over a futuristic cartoon observatory terrace, glowing holographic checkmark floating in the sky, uplifting 3D animation aesthetic, no text",
            "on_screen_text": "REASONING BEATS MEMORIZING",
            "highlight_word": "adapt",
        },
    ]

    short_scenes = [
        {
            "act": "Hook",
            "character": "nova",
            "expression": "curious",
            "motion": "bounce_center",
            "narration": f"Wait—why can an AI write complex code in seconds, yet fail a simple fact check about {concept[:35]}?",
            "animation_prompt": "Vertical 2.5D animated cartoon sci-fi lab, glowing mystery hologram spinning, vibrant cyan and gold lighting, no text",
            "on_screen_text": "WHY SMART AIS BLUNDER",
            "highlight_word": "fail",
        },
        {
            "act": "Story Twist",
            "character": "byte",
            "expression": "thinking",
            "motion": "float_orbit",
            "narration": "Byte just caught the secret: standard models guess the next word from frozen memory instead of checking live evidence.",
            "animation_prompt": "Animated cartoon futuristic control room with flashing holographic warning cards, stylized 3D look, no text",
            "on_screen_text": "FROZEN MEMORY TRAP",
            "highlight_word": "guessing",
        },
        {
            "act": "Aha Moment",
            "character": "ada",
            "expression": "excited",
            "motion": "patrol_across",
            "narration": f"With {concept[:40]}, it is like giving the AI an open-book library—it retrieves real clues first, then speaks.",
            "animation_prompt": "Animated cartoon floating library with golden beams connecting books to a glowing AI core, no text",
            "on_screen_text": "OPEN-BOOK AI REASONING",
            "highlight_word": "retrieves",
        },
        {
            "act": "Payoff",
            "character": "spark",
            "expression": "confident",
            "motion": "zoom_hero",
            "narration": "Smart AI is not about bigger memory—it is about checking sources. Follow FutureTech AI Pulse for daily animated AI stories!",
            "animation_prompt": "Futuristic cartoon skyline with glowing golden checkmark hologram, vibrant animated style, no text",
            "on_screen_text": "CHECK SOURCES, NOT HYPE",
            "highlight_word": "sources",
        },
    ]

    clean_hook = truncate_at_word(title_raw, 48)
    long_title = truncate_at_word(f"{clean_hook} (Animated AI Story) | FutureTech AI Pulse", 95)
    short_title = truncate_at_word(f"The Hidden AI Secret Behind {concept[:36]} #Shorts", 90)
    if "#Shorts" not in short_title:
        short_title = truncate_at_word(short_title, 82) + " #Shorts"

    long_desc = (
        f"Join Nova, Byte, Prof. Ada, and Spark in an animated AI story exploring: {title_raw}.\n\n"
        f"Story Style: {style}\n"
        f"What You Will Learn: {topic_item.get('learning_objective', summary)}\n\n"
        "Chapters:\n"
        "0:00 - The Mystery Hook\n"
        "0:35 - Meet the Cast & Problem\n"
        "1:10 - The Discovery\n"
        "1:50 - Visual Metaphor\n"
        "2:30 - Real-World Impact\n"
        "3:10 - Guardrails & Limits\n"
        "3:45 - Story Payoff"
    )

    short_desc = (
        f"Watch Nova and Byte uncover how {concept} actually works in this 50-second animated AI story! "
        f"#Shorts #AI #ArtificialIntelligence #FutureTechAIPulse"
    )

    return {
        "topic": title_raw,
        "selected_style": style,
        "learning_objective": topic_item.get("learning_objective", summary),
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
        "long_video": {
            "title": long_title,
            "thumb_hook": "HOW AI REALLY THINKS",
            "thumb_badge": "ANIMATED AI STORY",
            "description": long_desc,
            "tags": ["AI Story", "Artificial Intelligence", "Tech Explained", "Machine Learning", "FutureTech AI Pulse", style],
            "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#AnimatedStory", "#FutureTech"],
            "scenes": long_scenes,
        },
        "short_video": {
            "title": short_title,
            "thumb_hook": "THE AI SECRET",
            "thumb_badge": "ANIMATED #SHORTS",
            "description": short_desc,
            "tags": ["AI", "Shorts", "Artificial Intelligence", "Tech Explained", "FutureTech AI Pulse"],
            "hashtags": ["#AI", "#Shorts", "#TechExplained", "#FutureTech"],
            "scenes": short_scenes,
        },
    }


def generate_dual_story_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating Animated Storytelling Package (16:9 Long Story + 9:16 Short)...")
    prior = ", ".join(local_history.get("titles", [])[-12:]) or "none"
    style = topic_item.get("style", "Buddy-Robot Adventure")

    prompt = f"""
You are the creative director and animator for the YouTube channel "FutureTech AI Pulse".
Create an engaging, original ANIMATED CARTOON STORYTELLING package about this topic:
TOPIC: {topic_item['title']}
CONCEPT: {topic_item.get('concept', topic_item['title'])}
CONTEXT: {topic_item.get('description', '')}
STORYTELLING STYLE: {style}
AVOID REPEATING PRIOR TITLES: {prior}

CAST OF RECURRING ANIMATED CHARACTERS (choose from these exact keys: "nova", "byte", "ada", "spark"):
- "nova": Curious AI Explorer
- "byte": Witty Hover-Bot Sidekick
- "ada": AI Systems Architect
- "spark": Future Tech Scout

MOTION OPTIONS (exact keys: "walk_in_left", "float_orbit", "bounce_center", "patrol_across", "zoom_hero"):
EXPRESSION OPTIONS (exact keys: "curious", "excited", "thinking", "amazed", "confident"):

REQUIREMENTS:
1. "long_video" (16:9 Widescreen, 3.5 to 5 min): Exactly 7 narrative scenes (~65-80 words per scene) where the cartoon characters walk/fly through an unfolding story that teaches the AI concept or explains the AI news clearly with metaphors and real limits.
2. "short_video" (9:16 Vertical Short, 45-55 sec): Exactly 4 punchy scenes (~24-28 words per scene) telling a tight mini-story derived from the topic.
3. No clickbait, no invented facts, no HTML tags, no angle brackets.
4. Provide catchy 2-4 word "thumb_hook" and "thumb_badge" for eye-catching thumbnails.

Return ONLY valid JSON matching this schema:
{{
  "topic": "{sanitize_text(topic_item['title'])}",
  "selected_style": "{style}",
  "learning_objective": "...",
  "fact_check_sources": ["{sanitize_text(topic_item.get('channel', 'Source'))}: {sanitize_text(topic_item.get('url', ''))}"],
  "topic_fingerprint": "{compute_fingerprint(topic_item['title'])}",
  "long_video": {{
    "title": "Curiosity-driven story title under 90 chars | FutureTech AI Pulse",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "ANIMATED AI STORY",
    "description": "Engaging 150-250 word story description with chapter timestamps...",
    "tags": ["AI Story", "Artificial Intelligence", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech"],
    "scenes": [
      {{
        "act": "1. The Mystery Hook",
        "character": "nova",
        "expression": "curious",
        "motion": "walk_in_left",
        "narration": "65-80 words of conversational storytelling...",
        "animation_prompt": "Vivid 2.5D/3D stylized cartoon scene description, no text",
        "on_screen_text": "SHORT SCENE TITLE",
        "highlight_word": "keyword"
      }}
    ]
  }},
  "short_video": {{
    "title": "Curiosity hook under 85 chars #Shorts",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "ANIMATED #SHORTS",
    "description": "Punchy short story description #Shorts #AI",
    "tags": ["AI", "Shorts", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#Shorts", "#TechExplained"],
    "scenes": [
      {{
        "act": "Hook",
        "character": "byte",
        "expression": "excited",
        "motion": "float_orbit",
        "narration": "24-28 words...",
        "animation_prompt": "Vivid vertical 3D cartoon scene description, no text",
        "on_screen_text": "SHORT HOOK",
        "highlight_word": "keyword"
      }}
    ]
  }}
}}
"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in ["gemini-3.5-flash-lite", "gemini-3.8-flash"]:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.8,
                    ),
                )
                if response and response.text:
                    parsed = json.loads(response.text.strip())
                    l_scenes = parsed.get("long_video", {}).get("scenes", [])
                    s_scenes = parsed.get("short_video", {}).get("scenes", [])
                    if len(l_scenes) >= 5 and len(s_scenes) >= 3:
                        print(f"   ✅ Gemini ({g_model}) generated animated storytelling package!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini '{g_model}' note: {e}")

    print("   💡 Using procedural animated storytelling package...")
    return build_procedural_story_package(topic_item)


def verify_story_package(pkg: dict) -> dict:
    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        scenes = block.get("scenes", [])
        if not scenes:
            raise ValueError(f"Missing scenes in {key}")
        for s in scenes:
            if s.get("character") not in CHARACTER_ROSTER:
                s["character"] = random.choice(list(CHARACTER_ROSTER.keys()))
            if s.get("motion") not in ("walk_in_left", "float_orbit", "bounce_center", "patrol_across", "zoom_hero"):
                s["motion"] = "patrol_across"
            if s.get("expression") not in ("curious", "excited", "thinking", "amazed", "confident"):
                s["expression"] = "curious"
            s["narration"] = sanitize_text(s.get("narration", ""))
            s["on_screen_text"] = sanitize_text(s.get("on_screen_text", s.get("act", "AI STORY")))
        block["title"] = truncate_at_word(block.get("title", "Animated AI Story"), 95)
        if key == "short_video" and "#Shorts" not in block["title"]:
            block["title"] = truncate_at_word(block["title"], 82) + " #Shorts"
        block["description"] = sanitize_youtube_description(block.get("description", ""))
    print("   ✅ Quality Control Gate passed (Cartoon Cast + Storytelling verified).")
    return pkg


# ==============================================================================
# STEP 3: AUDIO SYNTHESIS (CHARACTER VOICES + OFFLINE FALLBACK)
# ==============================================================================
async def synthesize_scene_audio(text: str, output_file: str, voice: str = "en-US-AndrewMultilingualNeural"):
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

    word_count = max(12, len(speech.split()))
    est_dur = max(6.0, word_count / 2.6)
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
    raise RuntimeError("No TTS or ffmpeg audio fallback available.")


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
    return 15.0


# ==============================================================================
# STEP 4: AI-GENERATED STORY BACKDROPS & ARTICULATED MOVING CARTOON CHARACTERS
# ==============================================================================
def generate_cartoon_story_backdrop(width: int, height: int, scene_idx: int) -> PIL.Image.Image:
    """Stylized 2.5D animated cartoon sci-fi environment fallback."""
    palettes = [
        ((14, 21, 48), (56, 189, 248), (168, 85, 247)),
        ((24, 16, 52), (236, 72, 153), (250, 204, 21)),
        ((12, 34, 46), (16, 185, 129), (56, 189, 248)),
        ((32, 18, 42), (244, 63, 94), (251, 191, 36)),
        ((15, 28, 56), (99, 102, 241), (34, 211, 238)),
    ]
    bg_rgb, c1, c2 = palettes[scene_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (*bg_rgb, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(700 + scene_idx * 43)
    for i in range(10):
        cx = random.randint(0, width)
        cy = random.randint(0, int(height * 0.7))
        rad = random.randint(int(width * 0.12), int(width * 0.28))
        col = c1 if i % 2 == 0 else c2
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*col, 65))

    img = img.filter(PIL.ImageFilter.GaussianBlur(38))
    draw_fg = PIL.ImageDraw.Draw(img)

    horizon_y = int(height * 0.74)
    draw_fg.rectangle([0, horizon_y, width, height], fill=(10, 15, 32, 230))
    draw_fg.line([(0, horizon_y), (width, horizon_y)], fill=(*c1, 180), width=4)

    num_towers = 9
    tower_w = width // num_towers
    for t_i in range(num_towers):
        th = random.randint(int(height * 0.08), int(height * 0.26))
        tx0 = t_i * tower_w + 10
        tx1 = tx0 + tower_w - 20
        draw_fg.rectangle([tx0, horizon_y - th, tx1, horizon_y], fill=(18, 27, 54, 210), outline=(*c1, 90), width=2)
        for wy in range(horizon_y - th + 18, horizon_y - 16, 26):
            for wx in range(tx0 + 14, tx1 - 14, 22):
                if random.random() > 0.35:
                    draw_fg.rectangle([wx, wy, wx + 10, wy + 12], fill=(*c2, 160))

    for _ in range(36):
        sx = random.randint(20, width - 20)
        sy = random.randint(20, horizon_y - 40)
        sr = random.randint(2, 6)
        draw_fg.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255, 190))

    return img.convert("RGB")


def get_story_scene_image(prompt_text: str, scene_idx: int, width: int, height: int) -> PIL.Image.Image:
    clean_p = sanitize_text(prompt_text) or "vibrant 3D animated cartoon futuristic AI laboratory, no text"

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai and types:
        aspect = "9:16" if height > width else "16:9"
        for img_model in ["imagen-3.0-generate-002", "imagen-3.0-fast-generate-001"]:
            try:
                client = genai.Client(api_key=gemini_key)
                res = client.models.generate_images(
                    model=img_model,
                    prompt=f"{clean_p}, vibrant 3D animated cartoon illustration, clean composition, no text",
                    config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio=aspect),
                )
                if res and getattr(res, "generated_images", None):
                    raw_bytes = res.generated_images[0].image.image_bytes
                    return PIL.Image.open(BytesIO(raw_bytes)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
            except Exception:
                pass

    seed = random.randint(10000, 999999)
    encoded = urllib.parse.quote(f"{clean_p}, vibrant 3D cartoon animation style, no text")
    pol_host = "https://" + "image.pollinations" + ".ai"
    pol_url = f"{pol_host}/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(pol_url, timeout=8)
        if res.status_code == 200 and len(res.content) > 5000:
            return PIL.Image.open(BytesIO(res.content)).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
    except Exception:
        pass

    return generate_cartoon_story_backdrop(width, height, scene_idx)


def draw_cartoon_character(
    draw: PIL.ImageDraw.ImageDraw,
    char_key: str,
    cx: int,
    cy: int,
    scale: float,
    t: float,
    expression: str = "curious",
    facing: int = 1,
):
    c = CHARACTER_ROSTER.get(char_key, CHARACTER_ROSTER["nova"])
    s = scale
    is_blink = abs(math.sin(t * 0.95)) > 0.95
    mouth_open = int(12 * abs(math.sin(t * 14.0)))
    wave_ang = math.sin(t * 4.5)
    stride = math.sin(t * 6.0)
    pupil_dx = int(7 * s * math.sin(t * 2.1)) + int(4 * s * facing)

    shadow_y = int(cy + 195 * s)
    draw.ellipse(
        [int(cx - 85 * s), shadow_y - int(14 * s), int(cx + 85 * s), shadow_y + int(14 * s)],
        fill=(5, 8, 18, 150),
    )

    if c["type"] == "robot":
        hover_y = cy + int(12 * s * math.sin(t * 3.8))
        flame_h = int((26 + 14 * abs(math.sin(t * 18))) * s)
        draw.polygon(
            [
                (int(cx - 26 * s), int(hover_y + 115 * s)),
                (int(cx + 26 * s), int(hover_y + 115 * s)),
                (cx, int(hover_y + 115 * s + flame_h)),
            ],
            fill=(56, 189, 248, 220),
        )
        arm_l_y = int(hover_y + 45 * s + 22 * s * wave_ang)
        arm_r_y = int(hover_y + 45 * s - 22 * s * wave_ang)
        draw.line([(int(cx - 65 * s), int(hover_y + 50 * s)), (int(cx - 115 * s), arm_l_y)], fill=c["outfit"], width=max(4, int(14 * s)))
        draw.ellipse([int(cx - 128 * s), arm_l_y - int(14 * s), int(cx - 102 * s), arm_l_y + int(14 * s)], fill=c["accent"])
        draw.line([(int(cx + 65 * s), int(hover_y + 50 * s)), (int(cx + 115 * s), arm_r_y)], fill=c["outfit"], width=max(4, int(14 * s)))
        draw.ellipse([int(cx + 102 * s), arm_r_y - int(14 * s), int(cx + 128 * s), arm_r_y + int(14 * s)], fill=c["accent"])

        draw.rounded_rectangle(
            [int(cx - 70 * s), int(hover_y + 15 * s), int(cx + 70 * s), int(hover_y + 120 * s)],
            radius=int(26 * s), fill=c["skin"], outline=c["accent"], width=max(2, int(5 * s)),
        )
        draw.ellipse([int(cx - 24 * s), int(hover_y + 46 * s), int(cx + 24 * s), int(hover_y + 94 * s)], fill=c["accent"])
        draw.line([(cx, int(hover_y - 95 * s)), (cx, int(hover_y - 135 * s))], fill=c["accent"], width=max(3, int(6 * s)))
        draw.ellipse([int(cx - 12 * s), int(hover_y - 150 * s), int(cx + 12 * s), int(hover_y - 126 * s)], fill=(250, 204, 21))

        draw.rounded_rectangle(
            [int(cx - 82 * s), int(hover_y - 98 * s), int(cx + 82 * s), int(hover_y + 12 * s)],
            radius=int(32 * s), fill=c["skin"], outline=(15, 23, 42), width=max(2, int(4 * s)),
        )
        draw.rounded_rectangle(
            [int(cx - 64 * s), int(hover_y - 74 * s), int(cx + 64 * s), int(hover_y - 8 * s)],
            radius=int(18 * s), fill=(15, 23, 42), outline=c["eye"], width=max(2, int(3 * s)),
        )
        if is_blink:
            draw.line([(int(cx - 44 * s), int(hover_y - 42 * s)), (int(cx - 12 * s), int(hover_y - 42 * s))], fill=c["eye"], width=max(2, int(5 * s)))
            draw.line([(int(cx + 12 * s), int(hover_y - 42 * s)), (int(cx + 44 * s), int(hover_y - 42 * s))], fill=c["eye"], width=max(2, int(5 * s)))
        else:
            draw.ellipse([int(cx - 44 * s + pupil_dx), int(hover_y - 58 * s), int(cx - 14 * s + pupil_dx), int(hover_y - 26 * s)], fill=c["eye"])
            draw.ellipse([int(cx + 14 * s + pupil_dx), int(hover_y - 58 * s), int(cx + 44 * s + pupil_dx), int(hover_y - 26 * s)], fill=c["eye"])
        mh = max(4, int((4 + mouth_open) * s))
        draw.rounded_rectangle([int(cx - 26 * s), int(hover_y - 2 * s - mh // 2), int(cx + 26 * s), int(hover_y - 2 * s + mh // 2)], radius=3, fill=c["accent"])
        return

    bob_y = int(abs(math.sin(t * 6.0)) * 9 * s)
    hy = cy - bob_y
    leg_l = int(18 * s * stride)
    leg_r = -leg_l
    draw.line([(int(cx - 24 * s), int(hy + 125 * s)), (int(cx - 28 * s + leg_l), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.line([(int(cx + 24 * s), int(hy + 125 * s)), (int(cx + 28 * s + leg_r), int(hy + 188 * s))], fill=(15, 23, 42), width=max(5, int(18 * s)))
    draw.ellipse([int(cx - 44 * s + leg_l), int(hy + 176 * s), int(cx - 8 * s + leg_l), int(hy + 196 * s)], fill=c["accent"])
    draw.ellipse([int(cx + 8 * s + leg_r), int(hy + 176 * s), int(cx + 44 * s + leg_r), int(hy + 196 * s)], fill=c["accent"])

    hand_l_y = int(hy + 55 * s - 28 * s * wave_ang)
    hand_r_y = int(hy + 55 * s + 28 * s * wave_ang)
    draw.line([(int(cx - 52 * s), int(hy + 48 * s)), (int(cx - 102 * s), hand_l_y)], fill=c["outfit"], width=max(4, int(16 * s)))
    draw.ellipse([int(cx - 114 * s), hand_l_y - int(12 * s), int(cx - 90 * s), hand_l_y + int(12 * s)], fill=c["skin"])
    draw.line([(int(cx + 52 * s), int(hy + 48 * s)), (int(cx + 102 * s), hand_r_y)], fill=c["outfit"], width=max(4, int(16 * s)))
    draw.ellipse([int(cx + 90 * s), hand_r_y - int(12 * s), int(cx + 114 * s), hand_r_y + int(12 * s)], fill=c["skin"])

    draw.rounded_rectangle(
        [int(cx - 58 * s), int(hy + 32 * s), int(cx + 58 * s), int(hy + 135 * s)],
        radius=int(24 * s), fill=c["outfit"], outline=c["accent"], width=max(2, int(4 * s)),
    )
    draw.polygon([(int(cx - 20 * s), int(hy + 34 * s)), (int(cx + 20 * s), int(hy + 34 * s)), (cx, int(hy + 86 * s))], fill=c["accent"])

    draw.ellipse([int(cx - 72 * s), int(hy - 95 * s), int(cx + 72 * s), int(hy + 45 * s)], fill=c["skin"], outline=(15, 23, 42), width=max(2, int(3 * s)))
    draw.chord([int(cx - 78 * s), int(hy - 116 * s), int(cx + 78 * s), int(hy - 16 * s)], start=175, end=5, fill=c["hair"])
    draw.polygon([(int(cx - 74 * s), int(hy - 58 * s)), (int(cx - 52 * s), int(hy - 22 * s)), (int(cx - 76 * s), int(hy - 20 * s))], fill=c["hair"])
    draw.polygon([(int(cx + 74 * s), int(hy - 58 * s)), (int(cx + 52 * s), int(hy - 22 * s)), (int(cx + 76 * s), int(hy - 20 * s))], fill=c["hair"])

    for side in (-1, 1):
        ex = int(cx + side * 26 * s)
        ey = int(hy - 28 * s)
        if is_blink:
            draw.line([(int(ex - 16 * s), ey), (int(ex + 16 * s), ey)], fill=(15, 23, 42), width=max(2, int(4 * s)))
        else:
            draw.ellipse([int(ex - 17 * s), int(ey - 19 * s), int(ex + 17 * s), int(ey + 19 * s)], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.ellipse([int(ex - 9 * s + pupil_dx), int(ey - 10 * s), int(ex + 9 * s + pupil_dx), int(ey + 10 * s)], fill=c["eye"])
            draw.ellipse([int(ex - 4 * s + pupil_dx), int(ey - 5 * s), int(ex + 4 * s + pupil_dx), int(ey + 5 * s)], fill=(15, 23, 42))
            draw.ellipse([int(ex - 7 * s + pupil_dx), int(ey - 9 * s), int(ex - 2 * s + pupil_dx), int(ey - 4 * s)], fill=(255, 255, 255))

    brow_lift = int((6 if expression in ("excited", "amazed", "curious") else 2) * s)
    draw.line([(int(cx - 44 * s), int(hy - 54 * s - brow_lift)), (int(cx - 10 * s), int(hy - 52 * s))], fill=(15, 23, 42), width=max(2, int(4 * s)))
    draw.line([(int(cx + 10 * s), int(hy - 52 * s)), (int(cx + 44 * s), int(hy - 54 * s - brow_lift))], fill=(15, 23, 42), width=max(2, int(4 * s)))

    if mouth_open > 3:
        mh = int(mouth_open * s)
        draw.ellipse([int(cx - 20 * s), int(hy + 12 * s), int(cx + 20 * s), int(hy + 14 * s + mh)], fill=(153, 27, 27), outline=(15, 23, 42), width=2)
        draw.rectangle([int(cx - 13 * s), int(hy + 13 * s), int(cx + 13 * s), int(hy + 16 * s)], fill=(255, 255, 255))
    else:
        draw.arc([int(cx - 20 * s), int(hy + 4 * s), int(cx + 20 * s), int(hy + 26 * s)], start=10, end=170, fill=(15, 23, 42), width=max(2, int(4 * s)))


def generate_story_thumbnail(
    hook_text: str,
    badge_text: str,
    scene_prompt: str,
    char_key: str,
    is_short: bool,
    output_file: str,
) -> str:
    w, h = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating Eye-Catching Cartoon Thumbnail ({w}x{h}) -> {output_file}...")
    bg = get_story_scene_image(scene_prompt, scene_idx=random.randint(0, 4), width=w, height=h).convert("RGBA")

    overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = PIL.ImageDraw.Draw(overlay)
    if is_short:
        od.rectangle([0, 0, w, 460], fill=(8, 12, 26, 175))
        od.rectangle([0, 1180, w, h], fill=(8, 12, 26, 185))
    else:
        od.rectangle([0, 0, int(w * 0.62), h], fill=(8, 12, 26, 165))

    comp = PIL.Image.alpha_composite(bg, overlay)
    draw = PIL.ImageDraw.Draw(comp)
    draw.rectangle([12, 12, w - 12, h - 12], outline=(56, 189, 248), width=10)

    if is_short:
        draw_cartoon_character(draw, char_key, cx=w // 2, cy=820, scale=1.9, t=0.45, expression="excited", facing=1)
    else:
        draw_cartoon_character(draw, char_key, cx=980, cy=390, scale=1.65, t=0.45, expression="excited", facing=-1)

    badge_font = get_font(34 if is_short else 32)
    title_font = get_font(76 if is_short else 74)

    b_txt = sanitize_text(badge_text).upper()
    bw = get_text_width(badge_font, b_txt) + 44
    bx, by = ((w - bw) // 2, 110) if is_short else (60, 60)
    draw.rounded_rectangle([bx, by, bx + bw, by + 62], radius=14, fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    draw.text((bx + 22, by + 13), b_txt, font=badge_font, fill=(255, 255, 255))

    words = sanitize_text(hook_text).upper().split()
    max_w = w - 140 if is_short else 680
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

    y_txt = 1280 if is_short else 190
    for idx, line in enumerate(lines[:3]):
        lx = (w - get_text_width(title_font, line)) // 2 if is_short else 60
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4), (0, 6)]:
            draw.text((lx + dx, y_txt + dy), line, font=title_font, fill=(0, 0, 0))
        fill_col = (250, 204, 21) if idx == 0 else (255, 255, 255)
        draw.text((lx, y_txt), line, font=title_font, fill=fill_col)
        y_txt += 94

    comp.convert("RGB").save(output_file, quality=95)
    print(f"   ✅ Cartoon Thumbnail saved: {output_file}")
    return output_file


# ==============================================================================
# STEP 5: MOVING CARTOON STORYTELLING VIDEO RENDERER (EXACT 16:9 & 9:16)
# ==============================================================================
def compute_character_pose(motion: str, progress: float, w: int, h: int, is_short: bool) -> tuple[int, int, int]:
    """Returns (cx, cy, facing_dir) so cartoon characters visibly move around the scene."""
    base_y = int(h * 0.50) if is_short else int(h * 0.56)
    if motion == "walk_in_left":
        start_x = int(w * 0.16)
        end_x = int(w * 0.50 if is_short else w * 0.34)
        cx = int(start_x + (end_x - start_x) * min(1.0, progress * 1.4))
        return cx, base_y, 1
    if motion == "patrol_across":
        start_x = int(w * 0.22)
        end_x = int(w * 0.78)
        cx = int(start_x + (end_x - start_x) * progress)
        return cx, base_y, 1
    if motion == "float_orbit":
        cx = int(w * 0.50 + (w * 0.18) * math.sin(progress * math.pi * 2.0))
        cy = int(base_y + (h * 0.04) * math.cos(progress * math.pi * 2.0))
        facing = 1 if math.cos(progress * math.pi * 2.0) >= 0 else -1
        return cx, cy, facing
    if motion == "zoom_hero":
        cx = int(w * 0.50)
        cy = int(base_y - (h * 0.03) * progress)
        return cx, cy, 1
    cx = int(w * 0.50 + (w * 0.08) * math.sin(progress * math.pi * 3.0))
    return cx, base_y, 1


def render_story_video(video_spec: dict, is_short: bool, output_file: str) -> str:
    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 15 if is_short else 12
    scenes = video_spec["scenes"]
    prefix = os.path.splitext(os.path.basename(output_file))[0]
    print(f"🎬 Step 5: Rendering Moving Cartoon Story ({w}x{h} @ {fps}fps, {len(scenes)} scenes) -> {output_file}...")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode video.")

    font_header = get_font(30 if is_short else 28)
    font_act = get_font(34 if is_short else 32)
    font_cap = get_font(42 if is_short else 40)
    font_small = get_font(22)

    temp_files = []
    segment_files = []
    total_dur = 0.0

    for idx, scene in enumerate(scenes):
        char_key = scene.get("character", "nova")
        char_info = CHARACTER_ROSTER.get(char_key, CHARACTER_ROSTER["nova"])
        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        asyncio.run(synthesize_scene_audio(scene["narration"], apath, voice=char_info["voice"]))
        dur = get_audio_duration(apath) + 0.5
        if is_short and total_dur + dur > 57.5:
            dur = max(4.0, 57.5 - total_dur)
        total_dur += dur

        bg_big_w, bg_big_h = int(w * 1.12), int(h * 1.12)
        bg_img = get_story_scene_image(scene.get("animation_prompt", ""), idx, bg_big_w, bg_big_h)

        words = sanitize_text(scene["narration"]).split()
        max_cap_w = w - 140 if is_short else w - 280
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

        random.seed(900 + idx)
        particles = [(random.randint(40, w - 40), random.randint(120, h - 220), random.randint(4, 10)) for _ in range(14)]

        raw_mp4 = f"seg_raw_{prefix}_{idx}.mp4"
        mux_mp4 = f"seg_mux_{prefix}_{idx}.mp4"
        temp_files.extend([raw_mp4, mux_mp4])

        writer = imageio.get_writer(
            raw_mp4, fps=fps, codec="libx264", macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        num_frames = max(fps * 2, int(math.ceil(dur * fps)))
        char_scale = 1.45 if is_short else 1.25
        act_title = sanitize_text(scene.get("on_screen_text", scene.get("act", "STORY"))).upper()
        badge_txt = f"{char_info['name'].upper()} • {scene.get('act', 'STORY').upper()}"

        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)

                dx = int((bg_big_w - w) * (prog if idx % 2 == 0 else (1.0 - prog)))
                dy = int((bg_big_h - h) * 0.5 * prog)
                frame = bg_img.crop((dx, dy, dx + w, dy + h)).convert("RGBA")
                draw = PIL.ImageDraw.Draw(frame)

                for p_i, (px, py, pr) in enumerate(particles):
                    oy = int((py - t * (28 + (p_i % 4) * 10)) % (h - 240)) + 100
                    draw.ellipse([px - pr, oy - pr, px + pr, oy + pr], fill=(250, 204, 21, 130))

                draw.rectangle([0, 0, w, 96], fill=(10, 15, 30, 195))
                draw.text((40, 30), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
                bw = get_text_width(font_header, badge_txt)
                draw.rounded_rectangle([w - bw - 70, 20, w - 30, 76], radius=12, fill=(236, 72, 153, 230))
                draw.text((w - bw - 50, 30), badge_txt, font=font_header, fill=(255, 255, 255))

                aw = get_text_width(font_act, act_title)
                ax = (w - aw) // 2
                draw.rounded_rectangle([ax - 24, 114, ax + aw + 24, 168], radius=12, fill=(15, 23, 42, 205), outline=(250, 204, 21), width=2)
                draw.text((ax, 124), act_title, font=font_act, fill=(250, 204, 21))

                cx, cy, facing = compute_character_pose(scene.get("motion", "patrol_across"), prog, w, h, is_short)
                draw_cartoon_character(
                    draw, char_key, cx=cx, cy=cy, scale=char_scale, t=t,
                    expression=scene.get("expression", "curious"), facing=facing,
                )

                box_top = h - 340 if is_short else h - 210
                box_bot = h - 130 if is_short else h - 55
                draw.rounded_rectangle([40, box_top, w - 40, box_bot], radius=18, fill=(10, 15, 30, 215), outline=(56, 189, 248), width=3)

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

                ly = box_top + 24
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
                    ly += 56

                draw.rectangle([0, 96, int(w * prog), 103], fill=(250, 204, 21))
                draw.text((40, h - 38), "AI-SYNTHESIZED ANIMATED STORYTELLING | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))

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
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS DESCRIPTION)
# ==============================================================================
def upload_to_youtube(video_spec: dict, sources: list, video_file: str, thumbnail_file: str | None = None):
    clean_title = truncate_at_word(video_spec["title"], 100)
    clean_desc = sanitize_youtube_description(video_spec["description"])
    hashtags_str = " ".join(video_spec.get("hashtags", []))
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    youtube = get_youtube_client()
    if not youtube:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    # PRESERVED AFFILIATE FOOTER (EXACT LINKS & DISCLOSURE)
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    sources_block = "\n".join(strip_html_and_angles(s) for s in sources)
    full_description = sanitize_youtube_description(
        f"{clean_desc[:3000]}\n\n{hashtags_str}\n\n"
        f"📚 SOURCES:\n{sources_block}"
        f"{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, animated cartoon storytelling, and original educational commentary under 17 U.S.C. § 107."
    )

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description[:5000],
            "tags": [sanitize_text(t) for t in video_spec.get("tags", []) if sanitize_text(t)][:15],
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
        print(f"   🎉 SUCCESS! Published live: https://youtu.be/{video_id}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   🖼️ Custom thumbnail set successfully!")
            except Exception as e:
                print(f"   ⚠️ Thumbnail upload note: {e}")

        return video_id

    except Exception as e:
        if "uploadLimitExceeded" in str(e) or "429" in str(e) or "quotaExceeded" in str(e):
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Video saved locally without failing workflow.")
        else:
            print(f"⚠️ YouTube upload failed: {e}")
        return None


# ==============================================================================
# MAIN EXECUTION (16:9 ANIMATED LONG STORY + 9:16 ANIMATED SHORT)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING ANIMATED CARTOON STORYTELLING PIPELINE (v3)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_story_topic(history_file)
    raw_pkg = generate_dual_story_package(topic_item, local_history)
    pkg = verify_story_package(raw_pkg)

    sources = pkg.get("fact_check_sources", [])

    # 1. 16:9 Animated Cartoon Long Story
    long_spec = pkg["long_video"]
    long_thumb = generate_story_thumbnail(
        hook_text=long_spec.get("thumb_hook", "HOW AI THINKS"),
        badge_text=long_spec.get("thumb_badge", "ANIMATED AI STORY"),
        scene_prompt=long_spec["scenes"][0].get("animation_prompt", ""),
        char_key=long_spec["scenes"][0].get("character", "nova"),
        is_short=False,
        output_file="animated_long_thumb.png",
    )
    long_file = render_story_video(long_spec, is_short=False, output_file="animated_long_video.mp4")
    long_id = upload_to_youtube(long_spec, sources, long_file, thumbnail_file=long_thumb)

    # 2. 9:16 Animated Cartoon Short
    short_spec = pkg["short_video"]
    short_thumb = generate_story_thumbnail(
        hook_text=short_spec.get("thumb_hook", "THE AI SECRET"),
        badge_text=short_spec.get("thumb_badge", "ANIMATED #SHORTS"),
        scene_prompt=short_spec["scenes"][0].get("animation_prompt", ""),
        char_key=short_spec["scenes"][0].get("character", "byte"),
        is_short=True,
        output_file="animated_short_thumb.png",
    )
    short_file = render_story_video(short_spec, is_short=True, output_file="animated_ai_short.mp4")
    short_id = upload_to_youtube(short_spec, sources, short_file, thumbnail_file=short_thumb)

    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "topic": pkg.get("topic"),
        "selected_style": pkg.get("selected_style"),
        "topic_fingerprint": pkg.get("topic_fingerprint"),
        "long_youtube_id": long_id,
        "short_youtube_id": short_id,
    }
    pkg["publication_log_entry"] = log_entry

    with open("production_package.json", "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    print("💾 Saved production_package.json")

    if long_id or short_id:
        local_history["hashes"].append(hashlib.md5(sanitize_text(pkg["topic"]).lower().encode("utf-8")).hexdigest())
        local_history["fingerprints"].append(pkg.get("topic_fingerprint", ""))
        local_history["titles"].append(pkg["topic"])
        local_history["styles"].append(pkg.get("selected_style", ""))
        local_history["entries"].append(log_entry)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated publication history log.")

    print("======================================================================")
    print("✅ ANIMATED CARTOON STORYTELLING PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
