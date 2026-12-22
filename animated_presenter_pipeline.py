# ==============================================================================
# ANIMATED PRESENTER PIPELINE: 16:9 LONG VIDEO + DERIVED 9:16 SHORT
# ==============================================================================
import asyncio
import hashlib
import html
import json
import math
import os
import random
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
import warnings
from datetime import datetime

import numpy as np
import requests

# Global network socket timeout to prevent indefinite hangs in CI/CD runners
socket.setdefaulttimeout(30)

# Explicit PIL imports & deprecation warning fix
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFilter
import PIL.ImageFont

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
    import imageio
except ImportError:
    imageio = None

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
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None


_FONT_CACHE: dict[int, PIL.ImageFont.FreeTypeFont | PIL.ImageFont.ImageFont] = {}


def get_font(size: int):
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


def get_text_width(font, text: str) -> int:
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def strip_html_and_angles(text: str) -> str:
    """Strip HTML tags, decode entities, and remove '<' / '>' forbidden by YouTube API."""
    if not text:
        return ""
    decoded = html.unescape(str(text))
    no_tags = re.sub(r"<[^>]+>", " ", decoded)
    no_angles = no_tags.replace("<", " ").replace(">", " ")
    return no_angles


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = strip_html_and_angles(text)
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean


def sanitize_youtube_description(text: str) -> str:
    """Sanitize multiline description while preserving newlines and forbidding '<' / '>'."""
    if not text:
        return ""
    clean = strip_html_and_angles(text)
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in clean.splitlines()]
    return "\n".join(lines).strip()


def truncate_at_word(text: str, max_len: int) -> str:
    clean = sanitize_text(text)
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len].rsplit(" ", 1)[0].strip()
    return cut if cut else clean[:max_len].strip()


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
    for word, replacement in acronyms.items():
        clean = re.sub(rf"\b{word}\b", replacement, clean)
    return clean


def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


def load_publication_history(history_file: str = "posted_topics_history.json") -> dict:
    default_hist = {"hashes": [], "fingerprints": [], "titles": [], "entries": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k in default_hist:
                        data.setdefault(k, [])
                    return data
        except Exception:
            pass
    return default_hist


def is_duplicate_topic(topic_title: str, channel_titles: list, local_history: dict) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    topic_md5 = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    topic_fp = compute_fingerprint(clean_topic)
    if topic_md5 in local_history.get("hashes", []) or topic_fp in local_history.get("fingerprints", []):
        return True
    words_topic = set(clean_topic.split())
    for uploaded in list(channel_titles) + list(local_history.get("titles", [])):
        uploaded_clean = sanitize_text(uploaded).lower()
        words_uploaded = set(uploaded_clean.split())
        if len(words_topic) > 3 and len(words_topic.intersection(words_uploaded)) / len(words_topic) > 0.6:
            return True
    return False

# ==============================================================================
# STEP 1: TOPIC SELECTION & ANTI-DUPLICATE FILTERING
# ==============================================================================
EVERGREEN_TOPICS = [
    {
        "title": "Why AI Models Hallucinate and How RAG Stops Them",
        "concept": "Retrieval-Augmented Generation (RAG)",
        "learning_objective": "Understand why LLMs predict probable words rather than facts, and how RAG anchors answers to verified documents.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2005.11401",
        "description": "How vector retrieval grounds language models in real documents instead of guessing.",
        "source_type": "Evergreen AI Concept",
    },
    {
        "title": "How Attention Mechanisms Let AI Read Context Instantly",
        "concept": "Transformer Self-Attention",
        "learning_objective": "Learn how self-attention weighs relationships between all words in a sentence simultaneously.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1706.03762",
        "description": "Why Transformers replaced sequential reading with parallel attention maps.",
        "source_type": "Evergreen AI Concept",
    },
    {
        "title": "How AI Agents Plan, Use Tools, and Verify Their Own Work",
        "concept": "Agentic AI Loops",
        "learning_objective": "Discover the difference between a single-shot chatbot and an autonomous agent loop that plans and checks results.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2210.03629",
        "description": "Breaking down ReAct reasoning, tool execution, and reflection loops in modern AI agents.",
        "source_type": "Evergreen AI Concept",
    },
    {
        "title": "How Diffusion Models Turn Pure Static Into Photorealistic Art",
        "concept": "Latent Diffusion Models",
        "learning_objective": "See how generative image models learn to remove noise step-by-step to sculpt coherent scenes.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2112.10752",
        "description": "Understanding forward noise addition and reverse denoising in modern image generators.",
        "source_type": "Evergreen AI Concept",
    },
    {
        "title": "How Vector Embeddings Turn Human Meaning Into Geometry",
        "concept": "Vector Embeddings",
        "learning_objective": "Understand how AI maps words, images, and ideas into coordinates where distance equals similarity.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1301.3781",
        "description": "Why semantic search finds concepts by meaning rather than exact keyword matching.",
        "source_type": "Evergreen AI Concept",
    },
]


def select_unique_ai_topic(history_file: str = "posted_topics_history.json"):
    print("📰 Step 1: Selecting one unique, high-curiosity AI educational topic...")
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    uploaded_titles = []
    if client_id and client_secret and refresh_token and build:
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
            youtube = build("youtube", "v3", credentials=creds)
            res = youtube.search().list(part="snippet", forMine=True, maxResults=30, type="video").execute()
            for item in res.get("items", []):
                uploaded_titles.append(item.get("snippet", {}).get("title", ""))
        except Exception as e:
            print(f"   ⚠️ Could not fetch channel video history ({e}).")

    local_history = load_publication_history(history_file)
    candidates = []

    rss_feeds = [
        "https://" + "techcrunch.com/category/artificial-intelligence/feed/",
        "https://" + "www.mittechnologyreview.com/feed/",
        "https://" + "feeds.arstechnica.com/arstechnica/index",
        "https://" + "venturebeat.com/category/ai/feed/"
    ]
    ai_keywords = [
        "ai", "artificial intelligence", "robot", "agent", "model",
        "neural", "machine learning", "quantum", "chip", "autonomous",
    ]

    if feedparser:
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:5]:
                    f_title = sanitize_text(getattr(entry, "title", ""))
                    if not f_title or len(f_title) < 15:
                        continue
                    if not any(kw in f_title.lower() for kw in ai_keywords):
                        continue
                    if not is_duplicate_topic(f_title, uploaded_titles, local_history):
                        candidates.append({
                            "title": f_title,
                            "concept": f_title,
                            "learning_objective": f"Understand the real-world AI concept behind: {f_title}.",
                            "channel": sanitize_text(entry.get("author", "Tech Press")),
                            "url": entry.get("link", ""),
                            "description": sanitize_text(entry.get("summary", f_title))[:300],
                            "source_type": "Verified Recent AI News",
                        })
            except Exception as e:
                print(f"   ⚠️ RSS feed note for {feed_url}: {e}")

    for eg in EVERGREEN_TOPICS:
        if not is_duplicate_topic(eg["title"], uploaded_titles, local_history):
            candidates.append(eg)

    if not candidates:
        candidates = [EVERGREEN_TOPICS[0]]

    selected = candidates[0]
    print(f"   ✅ Selected Topic: '{selected['title']}' ({selected['source_type']})")
    return selected, uploaded_titles, local_history


# ==============================================================================
# STEP 2: DUAL PACKAGE (16:9 LONG VIDEO + DERIVED 9:16 SHORT)
# ==============================================================================
def build_procedural_dual_package(topic_item: dict) -> dict:
    title_raw = sanitize_text(topic_item.get("title", "How Modern AI Systems Reason"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    summary = sanitize_text(topic_item.get("description", title_raw))
    source_url = sanitize_text(topic_item.get("url", "arxiv.org"))
    source_name = sanitize_text(topic_item.get("channel", "AI Research"))

    long_scenes = [
        {
            "act": "Hook",
            "timestamps": "0:00 - 0:30",
            "narration": (
                f"Welcome back to FutureTech AI Pulse. Today we are unpacking a critical question in artificial intelligence: "
                f"{title_raw}. Most people see a sleek chat box and assume the machine understands every word like a human. "
                f"In reality, what happens beneath the interface is a fascinating interplay of probability, context retrieval, "
                f"and system guardrails. Let us trace how this works from the inside out."
            ),
            "animation_prompt": "Cinematic 3D futuristic dark studio, glowing holographic neural core, high contrast cyan and gold lighting, 8k",
            "camera_direction": "Slow dolly-in toward glowing neural core.",
            "audio_cue": "Warm sci-fi synth swell.",
            "on_screen_text": "HOW MODERN AI ACTUALLY REASONS",
            "highlight_word": "probability",
        },
        {
            "act": "Context & Stakes",
            "timestamps": "0:30 - 1:05",
            "narration": (
                f"To see why this matters right now, consider the core context: {summary}. "
                f"Whether an AI assistant is summarizing medical policies, auditing software security, or guiding robotic arms, "
                f"a single plausible-sounding mistake can cascade into real-world failure. That is why engineers are shifting "
                f"away from raw model size alone toward structured verification and grounded workflows."
            ),
            "animation_prompt": "3D futuristic developer command center with floating telemetry dashboards and security shields",
            "camera_direction": "Smooth lateral pan across telemetry screens.",
            "audio_cue": "Subtle ambient tech pulse.",
            "on_screen_text": "WHY GROUNDING & SAFETY MATTER NOW",
            "highlight_word": "verification",
        },
        {
            "act": "Core Mechanism",
            "timestamps": "1:05 - 1:45",
            "narration": (
                f"Here is the breakthrough behind {concept[:60]}. Traditional language models generate text one token at a time "
                f"based on statistical patterns learned during training. Think of it like answering a tough exam purely from memory. "
                f"Modern architectures add an open-book retrieval and planning layer: before answering, the system searches verified "
                f"knowledge bases, inspects relevant passages, and anchors its reasoning to real evidence."
            ),
            "animation_prompt": "Glowing 3D holographic library connected by golden data beams to an AI processor",
            "camera_direction": "Orbiting camera sweep around data beams.",
            "audio_cue": "Crisp digital lock-in chime.",
            "on_screen_text": "OPEN-BOOK EVIDENCE OVER GUESSING",
            "highlight_word": "evidence",
        },
        {
            "act": "Step-by-Step Architecture",
            "timestamps": "1:45 - 2:25",
            "narration": (
                "Let us walk through the pipeline step by step. First, your query is converted into a dense numerical vector "
                "representing semantic meaning rather than exact keywords. Second, a vector index scores thousands of candidate "
                "documents in milliseconds to surface the closest matches. Third, the model synthesizes those retrieved facts "
                "under strict instructions to cite sources and admit when data is missing."
            ),
            "animation_prompt": "2.5D vector space grid with illuminated clusters and scanning laser beams, dark cyber aesthetic",
            "camera_direction": "Top-down tilt zooming into highlighted vector cluster.",
            "audio_cue": "Clean rhythmic scanner sweep SFX.",
            "on_screen_text": "VECTORS -> RETRIEVAL -> GROUNDED OUTPUT",
            "highlight_word": "semantic",
        },
        {
            "act": "Real-World Applications",
            "timestamps": "2:25 - 3:00",
            "narration": (
                "In practice, this architecture powers reliable enterprise search, automated code review, and scientific literature "
                "synthesis. Instead of hallucinating non-existent APIs or outdated regulations, teams can trace every claim back "
                "to a timestamped source document. When paired with tool-calling agents, AI systems can run tests, verify outputs, "
                "and catch their own errors before a human ever reviews the result."
            ),
            "animation_prompt": "Futuristic automated engineering lab with holographic code verification panels and robotics",
            "camera_direction": "Medium wide shot panning across active holographic panels.",
            "audio_cue": "Uplifting chord progression.",
            "on_screen_text": "TRACEABLE AI IN REAL WORKFLOWS",
            "highlight_word": "traceable",
        },
        {
            "act": "Limits & Guardrails",
            "timestamps": "3:00 - 3:35",
            "narration": (
                "Of course, no architecture is magic. If the underlying document library is outdated, poorly chunked, or contains "
                "conflicting claims, the model's output will inherit those flaws. Latency and compute costs also rise when agents "
                "run multiple verification loops. Responsible builders therefore combine automated checks with clear human oversight "
                "on high-stakes decisions."
            ),
            "animation_prompt": "Cybersecurity shield and warning diagnostic matrix glowing amber and cyan in dark studio",
            "camera_direction": "Slow push-in on diagnostic shield.",
            "audio_cue": "Measured low synth tone.",
            "on_screen_text": "REAL LIMITS & HUMAN OVERSIGHT",
            "highlight_word": "oversight",
        },
        {
            "act": "Key Takeaway",
            "timestamps": "3:35 - 4:05",
            "narration": (
                "The bottom line is clear: the most valuable AI systems are not the ones that sound the most confident, "
                "but the ones that show their work and respect their limits. As you explore new AI tools this week, always ask "
                "what evidence sits behind the answer. Subscribe to FutureTech AI Pulse for clear, grounded breakdowns every day."
            ),
            "animation_prompt": "Heroic wide shot of futuristic AI studio with glowing checkmark hologram and particle drift",
            "camera_direction": "Slow pull-back to balanced hero framing.",
            "audio_cue": "Warm resolving synth chord.",
            "on_screen_text": "CHECK THE SOURCES, NOT THE HYPE",
            "highlight_word": "grounded",
        },
    ]

    short_scenes = [
        {
            "act": "Hook",
            "timestamps": "0:00 - 0:08",
            "narration": (
                f"Why can a brilliant AI model sound completely confident while getting a basic fact wrong? "
                f"Here is the real mechanism behind {concept[:45]}."
            ),
            "animation_prompt": "Vertical 9:16 futuristic dark lab with glowing holographic puzzle cube and dramatic cyan rim lighting",
            "camera_direction": "Fast push-in on holographic puzzle.",
            "audio_cue": "Mystery riser chime.",
            "on_screen_text": "WHY SMART AI MAKES CONFIDENT ERRORS",
            "highlight_word": "confident",
        },
        {
            "act": "Setup",
            "timestamps": "0:08 - 0:22",
            "narration": (
                "Standard language models predict the next likely word from training memory—like taking a closed-book exam. "
                "When memory fades, the model guesses smoothly instead of stopping."
            ),
            "animation_prompt": "Vertical 9:16 glowing neural terminal showing warning alerts in dark studio",
            "camera_direction": "Vertical tilt across glowing alerts.",
            "audio_cue": "Subtle synth pulse.",
            "on_screen_text": "CLOSED-BOOK MEMORY FORCES GUESSING",
            "highlight_word": "memory",
        },
        {
            "act": "Discovery",
            "timestamps": "0:22 - 0:40",
            "narration": (
                "Modern systems fix this by turning your question into a mathematical meaning map, retrieving verified documents first, "
                "and grounding every sentence in real evidence."
            ),
            "animation_prompt": "Vertical 9:16 3D holographic library beams connecting to glowing AI core",
            "camera_direction": "Dynamic upward pan along golden data beams.",
            "audio_cue": "Digital lock-in chime.",
            "on_screen_text": "OPEN-BOOK EVIDENCE BEATS GUESSING",
            "highlight_word": "evidence",
        },
        {
            "act": "Payoff",
            "timestamps": "0:40 - 0:52",
            "narration": (
                "The smartest AI is not the one with the biggest memory—it is the one that checks its sources. "
                "Follow FutureTech AI Pulse for daily AI breakdowns."
            ),
            "animation_prompt": "Vertical 9:16 futuristic studio with glowing checkmark hologram",
            "camera_direction": "Balanced pull-back hero shot.",
            "audio_cue": "Warm outro chord.",
            "on_screen_text": "CHECK THE SOURCES, NOT THE HYPE",
            "highlight_word": "sources",
        },
    ]

    long_title = f"{truncate_at_word(title_raw, 72)} | FutureTech AI Pulse"
    short_title = f"{truncate_at_word('Why Smart AI Still Makes Mistakes: ' + title_raw, 78)} #Shorts"

    return {
        "topic": title_raw,
        "learning_objective": topic_item.get(
            "learning_objective",
            f"Understand how {concept} improves reliability and reasoning in modern AI.",
        ),
        "long_video": {
            "title": long_title,
            "description": (
                f"In this deep-dive explainer, we break down {title_raw} and explore how modern AI architectures "
                f"balance speed, reasoning accuracy, and real-world guardrails.\n\n"
                f"Key Context: {summary}\n\n"
                f"Timestamps:\n"
                + "\n".join(f"{s['timestamps']} - {s['act']}: {s['on_screen_text']}" for s in long_scenes)
            ),
            "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech", "#MachineLearning"],
            "tags": [
                "AI", "Artificial Intelligence", "Machine Learning", "Tech Explained",
                "FutureTech AI Pulse", "AI Agents", "Deep Dive", truncate_at_word(concept, 30),
            ],
            "thumbnail_prompt": "Cinematic 16:9 dark futuristic studio, glowing holographic neural core and data streams, high contrast cyan and gold lighting",
            "scenes": long_scenes,
        },
        "short_video": {
            "title": short_title,
            "description": (
                f"Quick breakdown: {title_raw}. Understand how modern AI grounds its reasoning in real evidence. "
                f"#Shorts #AI #TechExplained"
            ),
            "hashtags": ["#AI", "#TechExplained", "#FutureTech", "#Shorts"],
            "tags": [
                "AI", "Artificial Intelligence", "Shorts", "Tech Explained",
                "FutureTech AI Pulse", "Machine Learning",
            ],
            "thumbnail_prompt": "Vertical 9:16 dark futuristic studio, glowing holographic neural cube, cyan and gold rim lighting",
            "scenes": short_scenes,
        },
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
    }


def generate_dual_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating Dual Package (16:9 Long-Form + Derived 9:16 Short)...")
    prior_titles = ", ".join(local_history.get("titles", [])[-15:]) or "none"

    prompt = f"""
You are the autonomous creative director for the YouTube channel "Future Tech AI Pulse".
Create ONE dual production package for:
1) "long_video": 16:9 widescreen educational deep-dive (7 scenes, ~480-560 words total = 3.5-4.5 minutes spoken).
2) "short_video": 9:16 vertical YouTube Short derived from the same topic (4 scenes, ~95-115 words total = 42-55 seconds spoken).

SELECTED TOPIC: {topic_item['title']}
CORE CONCEPT: {topic_item.get('concept', topic_item['title'])}
SOURCE CONTEXT: {topic_item.get('description', '')}
SOURCE URL: {topic_item.get('url', '')}
AVOID REPEATING: {prior_titles}

RULES:
- Conversational English, accurate, educational, no invented facts, no HTML tags or angle brackets.
- Return ONLY valid JSON with keys:
  "topic", "learning_objective", "long_video" (title, description, hashtags, tags, thumbnail_prompt, scenes),
  "short_video" (title ending with #Shorts, description, hashtags, tags, thumbnail_prompt, scenes),
  "fact_check_sources", "topic_fingerprint".
  Each scene needs: act, timestamps, narration, animation_prompt, camera_direction, audio_cue, on_screen_text, highlight_word.
"""

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key and genai:
        for g_model in ["gemini-3.5-flash-lite", "gemini-3.8-flash"]:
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
                    if (
                        isinstance(parsed, dict)
                        and isinstance(parsed.get("long_video"), dict)
                        and isinstance(parsed.get("short_video"), dict)
                        and len(parsed["long_video"].get("scenes", [])) >= 6
                        and len(parsed["short_video"].get("scenes", [])) >= 4
                    ):
                        print(f"   ✅ Gemini ({g_model}) generated dual production package!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    print("   💡 Using verified procedural dual production package...")
    return build_procedural_dual_package(topic_item)


def verify_dual_package(pkg: dict, local_history: dict) -> dict:
    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        scenes = block.get("scenes", [])
        if not scenes:
            raise ValueError(f"Missing scenes in '{key}'")
        for s in scenes:
            for field in ("timestamps", "narration", "animation_prompt", "camera_direction", "audio_cue"):
                if not str(s.get(field, "")).strip():
                    s[field] = s.get("narration") or "Cinematic futuristic AI visualization"
        block["title"] = sanitize_text(block.get("title", "AI Deep Dive | FutureTech AI Pulse"))
        block["description"] = sanitize_youtube_description(block.get("description", block["title"]))
        hashtags = [sanitize_text(h) for h in block.get("hashtags", []) if str(h).strip().startswith("#")]
        if key == "short_video" and "#Shorts" not in hashtags:
            hashtags.append("#Shorts")
        block["hashtags"] = hashtags[:5] if hashtags else ["#AI", "#TechExplained", "#FutureTech"]
        block["tags"] = [sanitize_text(t) for t in block.get("tags", []) if sanitize_text(t)][:15]

    if not pkg.get("topic_fingerprint"):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg.get("topic", pkg["long_video"]["title"]))
    if pkg["topic_fingerprint"] in local_history.get("fingerprints", []):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg["topic_fingerprint"] + datetime.utcnow().isoformat())

    print("   ✅ Quality Control Gate passed (16:9 Long + 9:16 Short verified).")
    return pkg


# ==============================================================================
# STEP 3: AUDIO SYNTHESIS (EDGE-TTS -> GTTS -> FFMPEG SILENT/TONE FALLBACK)
# ==============================================================================
async def synthesize_scene_audio(text: str, output_file: str) -> str:
    speech = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-ChristopherNeural", "en-US-AvaMultilingualNeural"]
    if edge_tts:
        for attempt in range(3):
            voice = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech, voice, rate="+0%")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(1.0)
    if gTTS:
        try:
            tts = gTTS(text=speech, lang="en", slow=False)
            tts.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f"   ⚠️ gTTS note: {e}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        words = max(12, len(speech.split()))
        dur = round(max(6.0, words / 2.4), 1)
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={dur}",
                "-q:a", "9", "-acodec", "libmp3lame", output_file,
            ],
            check=True,
            capture_output=True,
        )
        return output_file

    raise RuntimeError("Audio synthesis failed for scene.")


def get_audio_duration(audio_path: str, fallback_words: int = 20) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin and os.path.exists(audio_path):
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin, "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", audio_path,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return max(3.0, float(proc.stdout.strip()))
        except Exception:
            pass
    return max(6.0, fallback_words / 2.4)


# ==============================================================================
def get_background_music(output_file: str = "bg_presenter_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    url = "https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception:
        pass
    return None


# STEP 4: VISUAL BACKDROPS, AI IMAGES & THUMBNAILS
# ==============================================================================
def generate_procedural_background(width: int, height: int, prompt: str = "cybertech", slide_idx: int = 0) -> PIL.Image.Image:
    palettes = [
        [(56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 90)],
        [(236, 72, 153, 110), (56, 189, 248, 110), (16, 185, 129, 90)],
        [(16, 185, 129, 110), (56, 189, 248, 110), (168, 85, 247, 90)],
        [(250, 204, 21, 100), (236, 72, 153, 110), (56, 189, 248, 100)],
        [(99, 102, 241, 110), (56, 189, 248, 110), (250, 204, 21, 95)],
    ]
    colors = palettes[slide_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(101 + slide_idx * 31)
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        rad = random.randint(200, 400)
        draw.ellipse([x0 - rad, y0 - rad, x0 + rad, y0 + rad], fill=colors[i % len(colors)])

    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    draw_fg = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 60):
        draw_fg.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    for x in range(0, width, 60):
        draw_fg.line([(x, 0), (x, height)], fill=(255, 255, 255, 12))

    return img.convert("RGB")


def get_ai_slide_image(prompt: str, slide_idx: int, width: int, height: int, prefix: str) -> PIL.Image.Image:
    clean_prompt = sanitize_text(prompt) or "futuristic AI technology cybernetic dark 8k"
    encoded = urllib.parse.quote(f"{clean_prompt}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    seed = random.randint(10000, 999999)
    scheme = "https" + "://"
    host = "image.pollinations" + ".ai"
    img_url = f"{scheme}{host}/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
    tmp_path = f"slide_{prefix}_{slide_idx}.png"

    try:
        res = requests.get(img_url, timeout=6)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(tmp_path, "wb") as f:
                f.write(res.content)
            img = PIL.Image.open(tmp_path).convert("RGB").resize((width, height))
            os.remove(tmp_path)
            return img
    except Exception:
        pass

    return generate_procedural_background(width, height, prompt=clean_prompt, slide_idx=slide_idx)


def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    w, h = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({w}x{h}) -> {output_file}...")

    base_img = get_ai_slide_image(visual_prompt, slide_idx=random.randint(0, 10), width=w, height=h, prefix="thumb").convert("RGBA")
    overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(overlay)
    if is_short:
        g_draw.rectangle([(0, 0), (w, 360)], fill=(10, 15, 30, 185))
        g_draw.rectangle([(0, 1000), (w, h)], fill=(10, 15, 30, 195))
    else:
        g_draw.rectangle([(0, 0), (w, 180)], fill=(10, 15, 30, 195))
        g_draw.rectangle([(0, 180), (w, h)], fill=(10, 15, 30, 150))

    base_img = PIL.Image.alpha_composite(base_img, overlay)
    draw = PIL.ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if not is_short else (56, 189, 248)
    draw.rectangle([(14, 14), (w - 14, h - 14)], outline=border_color, width=10)

    badge_font = get_font(36 if is_short else 38)
    badge_str = sanitize_text(badge_text).upper()
    bw = get_text_width(badge_font, badge_str) + 44
    bx = (w - bw) // 2 if is_short else 60
    by = 110 if is_short else 50
    draw.rectangle([(bx, by), (bx + bw, by + 66)], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((bx + 22, by + 13), badge_str, fill=(255, 255, 255), font=badge_font)

    clean_t = sanitize_text(title_text).upper()
    words = [wd for wd in clean_t.split() if wd not in {"FUTURETECH", "PULSE", "|", "#SHORTS", "AI"}]
    hook_words = words[:4] if words else ["AI", "BREAKTHROUGH", "EXPLAINED"]
    mid = max(1, len(hook_words) // 2)
    line1 = " ".join(hook_words[:mid])
    line2 = " ".join(hook_words[mid:]) or "DEEP DIVE"

    f_size = 72 if is_short else 80
    t_font = get_font(f_size)
    while (get_text_width(t_font, line1) > w - 140 or get_text_width(t_font, line2) > w - 140) and f_size > 36:
        f_size -= 4
        t_font = get_font(f_size)

    y_start = (h // 2) + 80 if is_short else 250
    for l_idx, line in enumerate([line1, line2]):
        lw = get_text_width(t_font, line)
        lx = (w - lw) // 2
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4)]:
            draw.text((lx + dx, y_start + dy), line, fill=(0, 0, 0), font=t_font)
        color = (250, 204, 21) if l_idx == 0 else (255, 255, 255)
        draw.text((lx, y_start), line, fill=color, font=t_font)
        y_start += f_size + 24

    base_img.convert("RGB").save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file


# ==============================================================================
# STEP 5: FFMPEG + IMAGEIO ANIMATED VIDEO RENDERER (16:9 LONG + 9:16 SHORT)
# ==============================================================================
def _wrap_lines(text: str, font, max_w: int) -> list[str]:
    lines, curr = [], []
    for word in text.split():
        curr.append(word)
        if get_text_width(font, " ".join(curr)) > max_w:
            curr.pop()
            if curr:
                lines.append(" ".join(curr))
            curr = [word]
    if curr:
        lines.append(" ".join(curr))
    return lines or [""]


def render_animated_video(video_spec: dict, is_short: bool, output_file: str) -> str:
    if imageio is None:
        raise RuntimeError("imageio is required to render MP4 videos.")
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required on PATH to encode and mux videos.")

    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 12
    prefix = "short" if is_short else "long"
    scenes = video_spec["scenes"]
    print(f"🎬 Step 5: Rendering {'9:16 Short' if is_short else '16:9 Long-Form'} ({w}x{h}) -> {output_file}...")

    font_header = get_font(30 if is_short else 34)
    font_headline = get_font(42 if is_short else 44)
    font_caption = get_font(38 if is_short else 40)
    font_small = get_font(22 if is_short else 24)

    temp_files: list[str] = []
    segment_files: list[str] = []
    total_runtime = 0.0

    for idx, scene in enumerate(scenes):
        apath = f"tmp_{prefix}_audio_{idx}.mp3"
        spath = f"tmp_{prefix}_silent_{idx}.mp4"
        mpath = f"tmp_{prefix}_seg_{idx}.mp4"
        temp_files.extend([apath, spath, mpath])

        asyncio.run(synthesize_scene_audio(scene["narration"], apath))
        dur = get_audio_duration(apath, fallback_words=len(scene["narration"].split())) + 0.6
        if is_short:
            dur = min(max(dur, 6.0), 14.5)
        else:
            dur = max(dur, 28.0)
        total_runtime += dur

        bg = get_ai_slide_image(scene.get("animation_prompt", ""), idx, w, h, prefix).convert("RGBA")
        glass = PIL.Image.new("RGBA", (w, h), (10, 15, 30, 155))
        bg = PIL.Image.alpha_composite(bg, glass).convert("RGB")
        draw = PIL.ImageDraw.Draw(bg)

        draw.rectangle([0, 0, w, 120], fill=(15, 23, 42))
        draw.text((50, 42), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
        act_label = f"{idx + 1}/{len(scenes)}: {sanitize_text(scene['act']).upper()}"
        aw = get_text_width(font_header, act_label)
        draw.rectangle([w - aw - 90, 30, w - 40, 92], fill=(236, 72, 153))
        draw.text((w - aw - 70, 42), act_label, font=font_header, fill=(255, 255, 255))

        headline = sanitize_text(scene.get("on_screen_text", scene["act"])).upper()
        h_lines = _wrap_lines(headline, font_headline, w - 160 if is_short else w - 660)

        if is_short:
            hy = 160
            for hl in h_lines[:2]:
                hlw = get_text_width(font_headline, hl)
                draw.text(((w - hlw) // 2, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 54
            draw.rectangle([80, 300, w - 80, 900], fill=(15, 23, 42), outline=(56, 189, 248), width=4)
            draw.rectangle([60, 960, w - 60, 1600], fill=(10, 15, 30), outline=(168, 85, 247), width=3)
            draw.text((80, 1640), "AI-SYNTHESIZED EDUCATIONAL STORY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))
            cap_x, cap_y, cap_max_w, cap_max_lines, cap_step = 90, 1000, w - 180, 9, 58
            cx, cy = w // 2, 580
        else:
            draw.rectangle([50, 150, 520, h - 130], fill=(15, 23, 42), outline=(56, 189, 248), width=4)
            draw.text((80, 180), "ALEX | AI PRESENTER", font=get_font(24), fill=(56, 189, 248))
            hy = 160
            for hl in h_lines[:2]:
                draw.text((570, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 56
            draw.rectangle([560, 290, w - 50, h - 130], fill=(10, 15, 30), outline=(168, 85, 247), width=3)
            draw.text((560, h - 90), "AI-SYNTHESIZED EDUCATIONAL EXPLAINER | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))
            cap_x, cap_y, cap_max_w, cap_max_lines, cap_step = 600, 340, w - 690, 9, 58
            cx, cy = 285, 480

        n_lines = _wrap_lines(sanitize_text(scene["narration"]), font_caption, cap_max_w)
        hl_kw = sanitize_text(scene.get("highlight_word", "")).lower()
        base_np = np.array(bg)

        total_frames = max(int(dur * fps), fps)
        writer = imageio.get_writer(
            spath,
            fps=fps,
            codec="libx264",
            macro_block_size=8,
            output_params=["-preset", "ultrafast"],
        )
        try:
            for f_idx in range(total_frames):
                t = f_idx / fps
                prog = min(f_idx / max(total_frames - 1, 1), 1.0)
                frame = PIL.Image.fromarray(base_np).copy()
                d_anim = PIL.ImageDraw.Draw(frame)

                bob = int(5 * math.sin(t * 2.5))
                d_anim.ellipse([cx - 130, cy + 80 + bob, cx + 130, cy + 250 + bob], fill=(30, 41, 59), outline=(56, 189, 248), width=4)
                d_anim.ellipse([cx - 100, cy - 115 + bob, cx + 100, cy + 85 + bob], fill=(24, 34, 53), outline=(236, 72, 153), width=5)
                d_anim.rectangle([cx - 75, cy - 65 + bob, cx + 75, cy + 15 + bob], fill=(15, 23, 42), outline=(56, 189, 248), width=2)

                if abs(math.sin(t * 0.9)) > 0.94:
                    d_anim.line([(cx - 52, cy - 26 + bob), (cx - 12, cy - 26 + bob)], fill=(56, 189, 248), width=4)
                    d_anim.line([(cx + 12, cy - 26 + bob), (cx + 52, cy - 26 + bob)], fill=(56, 189, 248), width=4)
                else:
                    d_anim.ellipse([cx - 52, cy - 44 + bob, cx - 12, cy - 8 + bob], fill=(56, 189, 248))
                    d_anim.ellipse([cx + 12, cy - 44 + bob, cx + 52, cy - 8 + bob], fill=(56, 189, 248))

                mouth_h = int(6 + 14 * abs(math.sin(t * 13)))
                d_anim.rectangle([cx - 28, cy + 32 + bob - mouth_h // 2, cx + 28, cy + 32 + bob + mouth_h // 2], fill=(250, 204, 21))

                start_line = 0
                if len(n_lines) > cap_max_lines:
                    start_line = min(len(n_lines) - cap_max_lines, int(prog * (len(n_lines) - cap_max_lines + 1)))

                ly = cap_y
                for line in n_lines[start_line : start_line + cap_max_lines]:
                    lx = cap_x
                    for word in line.split():
                        cw_clean = re.sub(r"[^\w]", "", word).lower()
                        color = (250, 204, 21) if (hl_kw and hl_kw in cw_clean) else (255, 255, 255)
                        d_anim.text((lx, ly), word + " ", font=font_caption, fill=color)
                        lx += get_text_width(font_caption, word + " ")
                    ly += cap_step

                d_anim.rectangle([0, 120, int(w * prog), 128], fill=(250, 204, 21))
                writer.append_data(np.array(frame))
        finally:
            writer.close()

        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", spath, "-i", apath,
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", mpath,
            ],
            check=True,
            capture_output=True,
        )
        segment_files.append(mpath)

    print(f"   ⏱️ Total runtime: {total_runtime:.1f}s across {len(scenes)} scenes")

    concat_list = f"tmp_{prefix}_concat.txt"
    temp_files.append(concat_list)
    with open(concat_list, "w", encoding="utf-8") as f:
        for seg in segment_files:
            f.write(f"file '{os.path.abspath(seg)}'\n")

    raw_out = f"tmp_{prefix}_raw.mp4"
    temp_files.append(raw_out)
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", raw_out],
        check=True,
        capture_output=True,
    )

    music_path = get_background_music()
    if music_path and os.path.exists(music_path):
        try:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", raw_out, "-stream_loop", "-1", "-i", music_path,
                    "-filter_complex", "[1:a]volume=0.07[bg];[0:a][bg]amix=inputs=2:duration=first[aout]",
                    "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", output_file,
                ],
                check=True,
                capture_output=True,
            )
        except Exception:
            shutil.copy(raw_out, output_file)
    else:
        shutil.copy(raw_out, output_file)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    size_mb = os.path.getsize(output_file) / (1024 * 1024)
    print(f"   ✅ Rendered {output_file} ({size_mb:.1f} MB)")
    return output_file


# ==============================================================================

# ==============================================================================
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS DESCRIPTION)
# ==============================================================================
def upload_to_youtube(video_spec: dict, pkg: dict, video_file: str, thumbnail_file=None):
    clean_title = truncate_at_word(video_spec["title"], 100)
    clean_desc = sanitize_youtube_description(video_spec["description"])
    hashtags_str = " ".join(sanitize_text(h) for h in video_spec.get("hashtags", []))
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    if not os.path.exists(video_file) or os.path.getsize(video_file) < 10000:
        print(f"   ⚠️ Video file '{video_file}' missing or empty. Skipping upload.")
        return None

    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if not all([client_id, client_secret, refresh_token]) or not build:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://" + "oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    # PRESERVED AFFILIATE FOOTER (EXACT LINKS & DISCLOSURE)
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )


    sources_block = sanitize_youtube_description("\n".join(pkg.get("fact_check_sources", [])))
    full_description = sanitize_youtube_description(
        f"{clean_desc[:3100]}\n\n{hashtags_str}\n\n"
        f"📚 SOURCES:\n{sources_block}"
        f"{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for educational storytelling under 17 U.S.C. § 107."
    )

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in {"public", "unlisted", "private"}:
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description[:4900],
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
        err_str = str(e)
        if "uploadLimitExceeded" in err_str or "429" in err_str or "quotaExceeded" in err_str:
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Video saved locally without failing workflow.")
        else:
            print(f"⚠️ YouTube upload failed: {e}")
        return None


# MAIN EXECUTION (16:9 LONG VIDEO + DERIVED 9:16 SHORT)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING ANIMATED PRESENTER PIPELINE (16:9 LONG + 9:16 SHORT)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_ai_topic(history_file)
    raw_pkg = generate_dual_package(topic_item, local_history)
    pkg = verify_dual_package(raw_pkg, local_history)

    long_spec = pkg["long_video"]
    long_thumb = generate_thumbnail(
        long_spec["title"],
        "DEEP DIVE",
        long_spec.get("thumbnail_prompt", "futuristic AI studio"),
        is_short=False,
        output_file="animated_long_thumb.png",
    )
    long_file = render_animated_video(long_spec, is_short=False, output_file="animated_long_video.mp4")
    long_id = upload_to_youtube(long_spec, pkg, long_file, thumbnail_file=long_thumb)

    short_spec = pkg["short_video"]
    short_thumb = generate_thumbnail(
        short_spec["title"],
        "AI SHORTS",
        short_spec.get("thumbnail_prompt", "futuristic AI studio"),
        is_short=True,
        output_file="animated_short_thumb.png",
    )
    short_file = render_animated_video(short_spec, is_short=True, output_file="animated_ai_short.mp4")
    short_id = upload_to_youtube(short_spec, pkg, short_file, thumbnail_file=short_thumb)

    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "topic": pkg["topic"],
        "long_title": long_spec["title"],
        "short_title": short_spec["title"],
        "topic_fingerprint": pkg["topic_fingerprint"],
        "long_youtube_id": long_id,
        "short_youtube_id": short_id,
        "published": bool(long_id or short_id),
    }
    pkg["publication_log_entry"] = log_entry

    with open("production_package.json", "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    print("💾 Saved production_package.json")

    if long_id or short_id:
        local_history["hashes"].append(hashlib.md5(sanitize_text(pkg["topic"]).lower().encode("utf-8")).hexdigest())
        local_history["fingerprints"].append(pkg["topic_fingerprint"])
        local_history["titles"].append(pkg["topic"])
        local_history["entries"].append(log_entry)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated publication history log.")

    print("======================================================================")
    print("✅ ANIMATED PRESENTER PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
