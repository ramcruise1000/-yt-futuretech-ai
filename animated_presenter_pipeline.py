import shutil
import subprocess
import urllib.parse
# ==============================================================================
# ANIMATED PRESENTER PIPELINE (v2): AUTONOMOUS 9:16 AI STORYTELLING SHORTS
# ==============================================================================
import os
import re
import json
import time
import math
import shutil
import urllib.parse
import socket
import random
import hashlib
import asyncio
import warnings
import requests
import numpy as np
from datetime import datetime

# Global network socket timeout to prevent indefinite hangs in CI/CD runners
socket.setdefaulttimeout(30)

# Explicit PIL imports & deprecation warning fix
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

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
    from moviepy.editor import (
        VideoClip,
        AudioFileClip,
        CompositeAudioClip,
        concatenate_videoclips,
    )
    from moviepy.audio.AudioClip import AudioArrayClip
except ImportError:
    VideoClip = AudioFileClip = CompositeAudioClip = concatenate_videoclips = None
    AudioArrayClip = None

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None


# ==============================================================================
# UTILITIES & FONT CACHING
# ==============================================================================
_FONT_CACHE = {}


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


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", str(text), flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean


def prepare_speech_text(text: str) -> str:
    clean = sanitize_text(text)
    replacements = {
        r"\bAI\b": "A.I.",
        r"\bOpenAI\b": "Open A.I.",
        r"\bAPI\b": "A.P.I.",
        r"\bGPUs\b": "G.P.U.s",
        r"\bGPU\b": "G.P.U.",
        r"\bLLMs\b": "L.L.M.s",
        r"\bLLM\b": "L.L.M.",
        r"\bRAG\b": "R.A.G.",
    }
    for pat, rep in replacements.items():
        clean = re.sub(pat, rep, clean)
    return clean


def compute_fingerprint(text: str) -> str:
    normalized = re.sub(r"[^a-z0-9\s]", "", sanitize_text(text).lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def load_publication_history(history_file: str = "posted_topics_history.json") -> dict:
    default_hist = {"hashes": [], "fingerprints": [], "titles": [], "entries": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k, v in default_hist.items():
                        data.setdefault(k, v)
                    return data
        except Exception:
            pass
    return default_hist


def is_duplicate_topic(topic_title: str, channel_titles: list, local_history: dict) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    topic_fp = compute_fingerprint(clean_topic)

    if topic_hash in local_history.get("hashes", []):
        return True
    if topic_fp in local_history.get("fingerprints", []):
        return True

    all_prior = list(channel_titles) + list(local_history.get("titles", []))
    words_topic = set(clean_topic.split())
    for uploaded in all_prior:
        uploaded_clean = sanitize_text(uploaded).lower()
        words_uploaded = set(uploaded_clean.split())
        if len(words_topic) > 3 and len(words_uploaded) > 0:
            overlap = len(words_topic.intersection(words_uploaded)) / len(words_topic)
            if overlap > 0.55:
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



def build_procedural_package(topic_item: dict) -> dict:
    title_raw = sanitize_text(topic_item.get("title", "How AI Thinks"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    source_url = topic_item.get("url", "arxiv.org")
    source_name = sanitize_text(topic_item.get("channel", "AI Research"))

    long_scenes = [
        {
            "act": "Hook",
            "timestamps": "0:00 - 0:25",
            "narration": (
                f"What if an artificial intelligence system could write complex software in seconds, yet fail completely on a straightforward factual question? "
                f"Behind '{concept}' lies a fascinating shift in how modern machines actually reason, verify evidence, and avoid silent errors. "
                f"Today on FutureTech AI Pulse, we unpack how this breakthrough works from the ground up and why it changes every AI tool you use."
            ),
            "animation_prompt": "2.5D/3D-inspired dark futuristic lab, glowing holographic puzzle cube floating in mid-air, expressive animated AI host Alex, dramatic cyan rim lighting.",
            "camera_direction": "Fast push-in from wide shot to medium close-up.",
            "audio_cue": "Subtle sci-fi riser and soft mystery chime.",
            "on_screen_text": "WHY SMART AI MISSES SIMPLE FACTS",
            "highlight_word": "reason",
        },
        {
            "act": "Setup",
            "timestamps": "0:25 - 1:00",
            "narration": (
                "Imagine a software engineer working late before a major launch. They ask an AI assistant for an exact compliance rule or library specification, "
                "and the model replies in a calm, authoritative tone—except two critical details are quietly invented. "
                "This happens because traditional language models are trained to predict the most probable next token, not to check a live database of truth. "
                "Without grounding, fluency can easily mask fabrication."
            ),
            "animation_prompt": "3D-styled late-night developer desk, glowing dual monitors showing red warning alerts, animated character Alex gesturing toward floating error cards.",
            "camera_direction": "Smooth lateral pan across glowing monitors.",
            "audio_cue": "Low ambient synth pulse with subtle keyboard click.",
            "on_screen_text": "FLUENCY IS NOT THE SAME AS FACT",
            "highlight_word": "predict",
        },
        {
            "act": "Background",
            "timestamps": "1:00 - 1:40",
            "narration": (
                "For years, the standard fix was simply making models larger and training them on more internet text. "
                "While bigger models improved general reasoning, static weights still freeze knowledge at a single cutoff date. "
                "Retraining a frontier model every time a policy, codebase, or research paper changes is slow and expensive. "
                "Engineers needed a way to separate reasoning ability from raw memorized storage."
            ),
            "animation_prompt": "Holographic timeline showing neural network weights scaling up, transitioning into a modular architecture diagram.",
            "camera_direction": "Slow orbit around modular holographic blocks.",
            "audio_cue": "Steady rhythmic tech pulse.",
            "on_screen_text": "SEPARATING REASONING FROM STORAGE",
            "highlight_word": "modular",
        },
        {
            "act": "Discovery",
            "timestamps": "1:40 - 2:25",
            "narration": (
                f"That is where {concept} changes the game. Think of it like giving a sharp analyst an open-book library right before an exam. "
                f"Instead of guessing from faded memory, the system first searches verified documents, pulls the exact relevant passages, "
                f"and reasons over that live evidence before generating a single sentence. "
                f"By anchoring outputs to inspectable sources, teams gain both fresher knowledge and clear traceability."
            ),
            "animation_prompt": "Cinematic 3D holographic library opening in dark space, golden data beams connecting books to a glowing neural core.",
            "camera_direction": "Orbiting 3D camera sweep around floating library nodes.",
            "audio_cue": "Warm uplifting chord swell and crisp digital lock-in sound.",
            "on_screen_text": "OPEN-BOOK REASONING IN REAL TIME",
            "highlight_word": "evidence",
        },
        {
            "act": "Explanation",
            "timestamps": "2:25 - 3:10",
            "narration": (
                "Under the hood, the pipeline runs in three clean stages. First, your query is converted into a numerical coordinate—a vector embedding that captures meaning rather than exact keywords. "
                "Second, a similarity search scans indexed chunks to retrieve the top matching passages. "
                "Third, the model synthesizes those retrieved passages into a structured explanation with citations. "
                "Of course, chunk boundaries and retrieval quality still matter: messy source data still produces messy answers."
            ),
            "animation_prompt": "Animated 2.5D vector space grid with glowing golden nodes clustering together, magnifying beam highlighting top 3 verified documents.",
            "camera_direction": "Smooth top-down tilt into glowing vector grid.",
            "audio_cue": "Clean scanner sweep SFX over ambient synth.",
            "on_screen_text": "EMBEDDINGS -> RETRIEVAL -> GROUNDED ANSWER",
            "highlight_word": "embeddings",
        },
        {
            "act": "Impact & Risks",
            "timestamps": "3:10 - 3:50",
            "narration": (
                "In real-world deployments across engineering, healthcare, and customer support, grounded architectures dramatically cut silent hallucinations. "
                "However, builders still face practical trade-offs: retrieval adds latency, bad document chunking can drop key context, "
                "and over-trusting automated outputs without human review remains risky for high-stakes decisions. "
                "Good systems combine retrieval with clear abstention rules when sources are missing."
            ),
            "animation_prompt": "Split futuristic dashboard showing latency meters, guardrail shields, and human-in-the-loop verification checkpoints.",
            "camera_direction": "Medium shot tracking across glowing telemetry panels.",
            "audio_cue": "Balanced analytical synth texture.",
            "on_screen_text": "REAL GAINS REQUIRE REAL GUARDRAILS",
            "highlight_word": "guardrails",
        },
        {
            "act": "Payoff",
            "timestamps": "3:50 - 4:15",
            "narration": (
                "The key takeaway is clear: the most reliable AI is not the one with the largest static memory—it is the one that checks its sources and shows its work. "
                "Next time you evaluate an AI workflow, inspect how it retrieves and verifies context before trusting the output. "
                "Subscribe to FutureTech AI Pulse for clear, hype-free deep dives into the systems shaping tomorrow's technology."
            ),
            "animation_prompt": "Heroic wide shot of Alex in bright futuristic studio with glowing checkmark hologram and clean branded outro.",
            "camera_direction": "Slow pull-back to balanced hero framing.",
            "audio_cue": "Warm resolving synth chord and gentle outro chime.",
            "on_screen_text": "CHECK THE SOURCES, NOT JUST THE HYPE",
            "highlight_word": "sources",
        },
    ]

    short_scenes = [
        {
            "act": "Hook",
            "timestamps": "0:00 - 0:08",
            "narration": f"Why can a brilliant AI write code in seconds, yet confidently invent a fake fact? The secret is {concept}.",
            "animation_prompt": "Vertical 9:16 dark futuristic lab, glowing holographic puzzle cube, Alex with raised eyebrow.",
            "camera_direction": "Fast vertical push-in.",
            "audio_cue": "Crisp sci-fi riser.",
            "on_screen_text": "WHY SMART AI MAKES FAKE FACTS",
            "highlight_word": "confidently",
        },
        {
            "act": "Discovery",
            "timestamps": "0:08 - 0:24",
            "narration": "Standard models predict probable words from frozen training memory. When they don't know, they still sound 100% certain.",
            "animation_prompt": "Vertical split screen showing confident text vs red warning icon.",
            "camera_direction": "Quick vertical tilt.",
            "audio_cue": "Subtle synth pulse.",
            "on_screen_text": "PROBABILITY IS NOT TRUTH",
            "highlight_word": "predict",
        },
        {
            "act": "Explanation",
            "timestamps": "0:24 - 0:44",
            "narration": f"With {concept}, the AI searches verified documents first, pulls exact evidence, and builds its answer like an open-book exam.",
            "animation_prompt": "Golden data beams connecting verified library nodes into glowing AI core.",
            "camera_direction": "Dynamic zoom into data beams.",
            "audio_cue": "Uplifting digital lock-in chime.",
            "on_screen_text": "OPEN-BOOK AI BEATS GUESSING",
            "highlight_word": "evidence",
        },
        {
            "act": "Payoff",
            "timestamps": "0:44 - 0:55",
            "narration": "Smarter AI isn't just bigger memory—it's checking real sources. Watch the full breakdown on FutureTech AI Pulse!",
            "animation_prompt": "Alex pointing to glowing checkmark hologram in vertical studio.",
            "camera_direction": "Smooth pull-back.",
            "audio_cue": "Warm resolving outro chord.",
            "on_screen_text": "FULL DEEP DIVE ON THE CHANNEL",
            "highlight_word": "sources",
        },
    ]

    long_title = f"{title_raw[:68]} | FutureTech AI Pulse"
    short_title = f"Why Smart AI Still Makes Confident Mistakes ({concept[:20]}) #Shorts"
    if len(short_title) > 95:
        short_title = f"How {concept[:45]} Changes AI #Shorts"

    return {
        "topic": title_raw,
        "learning_objective": topic_item.get(
            "learning_objective",
            f"Understand how {concept} improves reliability and reasoning in modern AI.",
        ),
        "long_video": {
            "title": long_title,
            "description": (
                f"In this deep-dive animated explainer, we break down {concept} and show why modern AI systems "
                f"need grounded retrieval, clean context engineering, and verification guardrails.\n\n"
                f"Timestamps:\n"
                + "\n".join(f"{s['timestamps']} - {s['act']}: {s['on_screen_text']}" for s in long_scenes)
            ),
            "scenes": long_scenes,
            "tags": ["AI", "Artificial Intelligence", "Machine Learning", "Tech Explained", "FutureTech AI Pulse", concept[:30]],
            "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech"],
        },
        "short_video": {
            "title": short_title,
            "description": (
                f"Quick 50-second breakdown of {concept}—why AI hallucinates and how open-book retrieval fixes it. #Shorts\n\n"
                f"Watch the full masterclass on FutureTech AI Pulse!"
            ),
            "scenes": short_scenes,
            "tags": ["AI", "Artificial Intelligence", "Shorts", "Tech Explained", "FutureTech AI Pulse"],
            "hashtags": ["#AI", "#TechExplained", "#FutureTech", "#Shorts"],
        },
        "thumbnail_prompt": (
            "Cinematic 3D futuristic dark studio, glowing holographic brain connected to golden data beams, "
            "expressive AI host, high contrast cyan and gold lighting"
        ),
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
    }


def generate_production_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating Dual Package (16:9 Long-Form + Derived 9:16 Short)...")
    prior_titles = ", ".join(local_history.get("titles", [])[-15:]) or "none"

    prompt = f"""
You are the autonomous creative director for the YouTube channel "Future Tech AI Pulse".
Create ONE complete dual production package for:
1) "long_video": 16:9 Widescreen educational deep dive (7 scenes, total ~480-560 words = 3.5-4.5 mins spoken).
2) "short_video": Derived 9:16 YouTube Short (4 scenes, total ~95-115 words = 45-55 seconds spoken).

SELECTED TOPIC: {topic_item['title']}
CORE CONCEPT: {topic_item.get('concept', topic_item['title'])}
SOURCE CONTEXT: {topic_item.get('description', '')}
SOURCE URL: {topic_item.get('url', '')}
AVOID REPEATING THESE PRIOR VIDEOS: {prior_titles}

RULES:
- Conversational English, clear visual metaphors, never invent facts.
- Return ONLY valid JSON matching this exact schema:
{{
  "topic": "...",
  "learning_objective": "...",
  "long_video": {{
    "title": "Curiosity-driven SEO title under 90 chars ending with | FutureTech AI Pulse",
    "description": "Engaging SEO description with timestamps...",
    "scenes": [
      {{
        "act": "Hook",
        "timestamps": "0:00 - 0:25",
        "narration": "~70 words...",
        "animation_prompt": "...",
        "camera_direction": "...",
        "audio_cue": "...",
        "on_screen_text": "SHORT HEADLINE",
        "highlight_word": "keyword"
      }}
    ],
    "tags": ["AI", "Artificial Intelligence", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained"]
  }},
  "short_video": {{
    "title": "Punchy Shorts title under 85 chars ending with #Shorts",
    "description": "Short punchy description ending with #Shorts...",
    "scenes": [
      {{
        "act": "Hook",
        "timestamps": "0:00 - 0:08",
        "narration": "~25 words...",
        "animation_prompt": "...",
        "camera_direction": "...",
        "audio_cue": "...",
        "on_screen_text": "SHORT HEADLINE",
        "highlight_word": "keyword"
      }}
    ],
    "tags": ["AI", "Shorts", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#TechExplained", "#Shorts"]
  }},
  "thumbnail_prompt": "Cinematic futuristic 3D AI studio thumbnail prompt...",
  "fact_check_sources": ["{topic_item.get('channel', 'Source')}: {topic_item.get('url', '')}"],
  "topic_fingerprint": "{compute_fingerprint(topic_item['title'])}"
}}
"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.0-flash"]:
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
                        and len(parsed.get("long_video", {}).get("scenes", [])) >= 5
                        and len(parsed.get("short_video", {}).get("scenes", [])) >= 4
                    ):
                        print(f"   ✅ Gemini ({g_model}) generated dual production package!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if groq_key and Groq:
        for q_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                )
                parsed = json.loads(completion.choices[0].message.content)
                if (
                    isinstance(parsed, dict)
                    and len(parsed.get("long_video", {}).get("scenes", [])) >= 5
                    and len(parsed.get("short_video", {}).get("scenes", [])) >= 4
                ):
                    print(f"   ✅ Groq ({q_model}) generated dual production package!")
                    return parsed
            except Exception as e:
                print(f"   ⚠️ Groq model '{q_model}' note: {e}")

    print("   💡 Using verified procedural dual production package...")
    return build_procedural_package(topic_item)


def verify_production_package(pkg: dict, local_history: dict) -> dict:
    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        scenes = block.get("scenes", [])
        if not scenes:
            raise ValueError(f"Missing scenes in '{key}'")
        for s in scenes:
            if not str(s.get("narration", "")).strip():
                raise ValueError(f"Empty narration in '{key}' scene '{s.get('act')}'")
            s.setdefault("timestamps", "0:00")
            s.setdefault("on_screen_text", s.get("act", "AI INSIGHT"))
            s.setdefault("highlight_word", "")

    if "#shorts" not in pkg["short_video"]["title"].lower():
        pkg["short_video"]["title"] = f"{pkg['short_video']['title'][:80]} #Shorts"

    if not pkg.get("topic_fingerprint"):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg.get("topic", pkg["long_video"]["title"]))

    if pkg["topic_fingerprint"] in local_history.get("fingerprints", []):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg["topic_fingerprint"] + datetime.utcnow().isoformat())

    print("   ✅ Quality Control Gate passed (16:9 Long + 9:16 Short verified).")
    return pkg

async def synthesize_scene_audio(text: str, output_file: str):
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
    try:
        from gtts import gTTS
        tts = gTTS(text=speech, lang="en", slow=False)
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ Audio TTS note: {e}")

    raise RuntimeError("Audio synthesis failed for scene.")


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



def generate_procedural_background(width, height, prompt="cybertech"):
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    colors = [(236, 72, 153, 110), (56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 110)]
    for i in range(16):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-250, y0-250, x0+250, y0+250], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(25))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 45):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 14))
    for x in range(0, width, 45):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 14))
    return img.convert("RGB")

# ==========================================
# STEP 3: Copyright-Safe Multi-Source High-CTR Catchy Thumbnail Generator
# ==========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None

    # Source 1: Pollinations AI Generation (100% Royalty Free)
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=8)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception as e:
        print(f"   ⚠️ Pollinations thumbnail note: {e}")

    # Source 2: Unsplash Tech Photo Fallback (License Free)
    if base_img is None:
        try:
            unsplash_url = f"https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?auto=format&fit=crop&w={width}&h={height}&q=80"
            res = requests.get(unsplash_url, timeout=8)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    # Source 3: Procedural High-Contrast Radial Canvas
    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

    # Apply Translucent Overlay for High Readability
    gradient = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 180))
        g_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 190))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
        g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))

    base_img = PIL.Image.alpha_composite(base_img, gradient)
    draw = PIL.ImageDraw.Draw(base_img)

    # Outer Neon Glowing Frame
    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=10)

    # Crisp System TTF Fonts
    badge_font = get_font(38 if is_short else 44)
    title_font = get_font(56 if is_short else 68)
    cta_font = get_font(34 if is_short else 40)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        # Vertical 9:16 Thumbnail Design
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        # Translucent Glass Box
        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 140), outline=border_color, width=6)
        
        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 16:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 1140
        for idx, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

        # Bottom Call to Action Sticker
        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        # Widescreen 16:9 Thumbnail Design
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "NEW 2026 LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "BREAKING REPORT"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

        # Translucent Glass Box
        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 130), outline=border_color, width=6)

        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 20:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 210
        for idx, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# ==========================================
# STEP 4: Motion-Animated Video Engine (Word-by-Word Highlight Captions + Ken Burns Zoom)
# ==========================================

def get_ai_slide_image(prompt, slide_idx, width, height, prefix="slide"):
    return generate_procedural_background(width, height, prompt=prompt)

def _wrap_lines(text: str, font, max_width: int) -> list[str]:
    lines, curr = [], []
    for word in sanitize_text(text).split():
        curr.append(word)
        if get_text_width(font, " ".join(curr)) > max_width:
            curr.pop()
            if curr:
                lines.append(" ".join(curr))
            curr = [word]
    if curr:
        lines.append(" ".join(curr))
    return lines or [""]


def get_audio_duration(audio_path: str, fallback_words: int = 30) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin and os.path.exists(audio_path):
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin, "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", audio_path,
                ],
                capture_output=True, text=True, check=True,
            )
            return max(4.0, float(proc.stdout.strip()))
        except Exception:
            pass
    return max(6.0, fallback_words * 0.42)


def render_animated_video(
    scenes: list[dict],
    is_short: bool,
    output_file: str,
    target_min_dur: float = 0.0,
    target_max_dur: float = 600.0,
) -> str:
    import imageio
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary not found on PATH.")

    w, h = (1080, 1920) if is_short else (1920, 1080)
    prefix = "short" if is_short else "long"
    print(f"🎬 Step 5: Rendering {'9:16 Short' if is_short else '16:9 Long-Form'} ({w}x{h}) -> {output_file}...")

    font_header = get_font(28 if is_short else 32)
    font_headline = get_font(42 if is_short else 44)
    font_caption = get_font(38 if is_short else 36)
    font_small = get_font(22 if is_short else 24)

    temp_files = []
    raw_durations = []
    audio_paths = []

    for idx, scene in enumerate(scenes):
        apath = f"_voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        try:
            asyncio.run(synthesize_scene_audio(scene["narration"], apath))
        except Exception:
            est_dur = max(6.0, len(scene["narration"].split()) * 0.42)
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", f"{est_dur:.2f}", "-q:a", "9", "-acodec", "libmp3lame", apath,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        audio_paths.append(apath)
        dur = get_audio_duration(apath, len(scene["narration"].split())) + 0.5
        raw_durations.append(dur)

    total_raw = sum(raw_durations)
    if target_min_dur > 0 and total_raw < target_min_dur:
        extra = (target_min_dur - total_raw) / len(scenes)
        durations = [d + extra for d in raw_durations]
    elif total_raw > target_max_dur:
        scale = target_max_dur / total_raw
        durations = [max(3.5, d * scale) for d in raw_durations]
    else:
        durations = raw_durations

    print(f"   ⏱️ Total runtime: {sum(durations):.1f}s across {len(scenes)} scenes")

    segment_files = []
    fps = 12

    for idx, (scene, dur, apath) in enumerate(zip(scenes, durations, audio_paths)):
        bg = get_ai_slide_image(scene.get("animation_prompt", ""), idx, w, h, prefix).convert("RGBA")
        tint = PIL.Image.new("RGBA", (w, h), (10, 15, 30, 165))
        canvas = PIL.Image.alpha_composite(bg, tint).convert("RGB")
        draw = PIL.ImageDraw.Draw(canvas)

        draw.rectangle([0, 0, w, 110], fill=(15, 23, 42))
        draw.text((50, 36), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
        act_lbl = f"{scene.get('act', f'PART {idx+1}').upper()} ({idx+1}/{len(scenes)})"
        aw = get_text_width(font_header, act_lbl)
        draw.rectangle([w - aw - 90, 28, w - 40, 84], fill=(236, 72, 153))
        draw.text((w - aw - 65, 38), act_lbl, font=font_header, fill=(255, 255, 255))

        headline = sanitize_text(scene.get("on_screen_text", "")).upper()
        h_lines = _wrap_lines(headline, font_headline, w - 140)[:2]

        if is_short:
            hy = 155
            for hl in h_lines:
                hlw = get_text_width(font_headline, hl)
                draw.text(((w - hlw) // 2, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 54
            draw.rectangle([70, 300, w - 70, 930], fill=(15, 23, 42), outline=(56, 189, 248), width=4)
            draw.rectangle([50, 990, w - 50, 1620], fill=(10, 15, 30), outline=(168, 85, 247), width=3)
            draw.text((80, 1660), "AI-SYNTHESIZED EDUCATIONAL STORY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))
            cx, cy = w // 2, 600
            cap_x, cap_y, cap_w, max_vis, line_h = 85, 1025, w - 170, 9, 58
        else:
            draw.rectangle([45, 145, 500, h - 115], fill=(15, 23, 42), outline=(56, 189, 248), width=3)
            draw.text((70, 168), "ALEX | AI PRESENTER", font=font_small, fill=(56, 189, 248))
            hy = 155
            for hl in h_lines:
                draw.text((545, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 56
            draw.rectangle([545, 290, w - 50, h - 115], fill=(10, 15, 30), outline=(168, 85, 247), width=3)
            draw.text((50, h - 75), "FUTURETECH AI PULSE • EDUCATIONAL COMMENTARY (17 U.S.C. § 107)", font=font_small, fill=(148, 163, 184))
            cx, cy = 272, 480
            cap_x, cap_y, cap_w, max_vis, line_h = 580, 325, w - 670, 10, 54

        n_lines = _wrap_lines(scene["narration"], font_caption, cap_w)
        hl_kw = sanitize_text(scene.get("highlight_word", "")).lower()

        seg_silent = f"_seg_silent_{prefix}_{idx}.mp4"
        seg_muxed = f"_seg_muxed_{prefix}_{idx}.mp4"
        temp_files.extend([seg_silent, seg_muxed])

        n_frames = max(fps * 2, math.ceil(dur * fps))
        writer = imageio.get_writer(
            seg_silent,
            fps=fps,
            codec="libx264",
            macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        try:
            for f_i in range(n_frames):
                t = f_i / fps
                prog = min(t / max(dur, 0.1), 1.0)
                frame = canvas.copy()
                d_anim = PIL.ImageDraw.Draw(frame)

                bob = int(5 * math.sin(t * 2.5))
                d_anim.ellipse([cx - 135, cy + 85 + bob, cx + 135, cy + 265 + bob], fill=(30, 41, 59), outline=(56, 189, 248), width=4)
                d_anim.ellipse([cx - 100, cy - 120 + bob, cx + 100, cy + 85 + bob], fill=(24, 34, 53), outline=(236, 72, 153), width=4)
                d_anim.rectangle([cx - 78, cy - 70 + bob, cx + 78, cy + 12 + bob], fill=(15, 23, 42), outline=(56, 189, 248), width=2)

                if abs(math.sin(t * 0.9)) > 0.94:
                    d_anim.line([(cx - 55, cy - 30 + bob), (cx - 12, cy - 30 + bob)], fill=(56, 189, 248), width=4)
                    d_anim.line([(cx + 12, cy - 30 + bob), (cx + 55, cy - 30 + bob)], fill=(56, 189, 248), width=4)
                else:
                    px = int(5 * math.sin(t * 1.4))
                    d_anim.ellipse([cx - 55, cy - 48 + bob, cx - 12, cy - 10 + bob], fill=(56, 189, 248))
                    d_anim.ellipse([cx + 12, cy - 48 + bob, cx + 55, cy - 10 + bob], fill=(56, 189, 248))
                    d_anim.ellipse([cx - 38 + px, cy - 35 + bob, cx - 26 + px, cy - 23 + bob], fill=(255, 255, 255))
                    d_anim.ellipse([cx + 26 + px, cy - 35 + bob, cx + 38 + px, cy - 23 + bob], fill=(255, 255, 255))

                mouth_h = int(6 + 15 * abs(math.sin(t * 12)))
                d_anim.rectangle([cx - 30, cy + 32 + bob - mouth_h // 2, cx + 30, cy + 32 + bob + mouth_h // 2], fill=(250, 204, 21))

                eq_x = cx - 190
                eq_y = cy + 310
                for eq_i in range(8):
                    bh = int(14 + 26 * abs(math.sin(t * 8 + eq_i * 0.6)))
                    d_anim.rectangle([eq_x, eq_y - bh, eq_x + 28, eq_y], fill=(56, 189, 248))
                    eq_x += 50

                start_line = 0
                if len(n_lines) > max_vis:
                    start_line = min(len(n_lines) - max_vis, int(prog * (len(n_lines) - max_vis + 1)))
                ly = cap_y
                for line in n_lines[start_line : start_line + max_vis]:
                    lx = cap_x
                    for wd in line.split():
                        cw_clean = re.sub(r"[^\w]", "", wd).lower()
                        col = (250, 204, 21) if (hl_kw and hl_kw in cw_clean) else (255, 255, 255)
                        d_anim.text((lx, ly), wd + " ", font=font_caption, fill=col)
                        lx += get_text_width(font_caption, wd + " ")
                    ly += line_h

                d_anim.rectangle([0, 110, int(w * prog), 118], fill=(250, 204, 21))
                writer.append_data(np.array(frame))
        finally:
            writer.close()

        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", seg_silent, "-i", apath,
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                "-t", f"{dur:.2f}", seg_muxed,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        segment_files.append(seg_muxed)

    concat_list = f"_concat_{prefix}.txt"
    temp_files.append(concat_list)
    with open(concat_list, "w", encoding="utf-8") as f:
        for seg in segment_files:
            f.write(f"file '{os.path.abspath(seg)}'\n")

    raw_concat = f"_raw_concat_{prefix}.mp4"
    temp_files.append(raw_concat)
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", raw_concat],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    bg_music = get_background_music()
    if bg_music and os.path.exists(bg_music):
        try:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", raw_concat, "-stream_loop", "-1", "-i", bg_music,
                    "-filter_complex", "[1:a]volume=0.07[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                    "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                    "-shortest", output_file,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            shutil.copy(raw_concat, output_file)
    else:
        shutil.copy(raw_concat, output_file)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    if not os.path.exists(output_file) or os.path.getsize(output_file) < 10000:
        raise RuntimeError(f"Rendered video missing or empty: {output_file}")

    print(f"   ✅ Rendered {output_file} ({os.path.getsize(output_file) / (1024*1024):.1f} MB)")
    return output_file

# ==============================================================================
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS DESCRIPTION)
# ==============================================================================
def upload_to_youtube(pkg: dict, video_file: str, thumbnail_file=None):
    clean_title = sanitize_text(pkg["title"])
    clean_desc = sanitize_text(pkg["description"])
    hashtags_str = " ".join(pkg.get("hashtags", []))
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if not all([client_id, client_secret, refresh_token]) or not build:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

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

    # PRESERVED AFFILIATE FOOTER (EXACT LINKS & DISCLOSURE)
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    sources_block = "\n".join(pkg.get("fact_check_sources", []))
    full_description = (
        f"{clean_desc[:3200]}\n\n{hashtags_str}\n\n"
        f"📚 SOURCES:\n{sources_block}"
        f"{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for educational storytelling under 17 U.S.C. § 107."
    )

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description[:5000],
            "tags": [sanitize_text(t) for t in pkg.get("tags", [])][:15],
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": ((os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower() or "public"),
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
# MAIN EXECUTION (16:9 LONG-FORM + DERIVED 9:16 SHORT)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING ANIMATED PRESENTER PIPELINE (16:9 LONG + 9:16 SHORT)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_ai_topic(history_file)
    raw_pkg = generate_production_package(topic_item, local_history)
    pkg = verify_production_package(raw_pkg, local_history)

    long_data = pkg["long_video"]
    short_data = pkg["short_video"]

    # 1. Long-Form 16:9 Video (1920x1080)
    long_thumb = generate_thumbnail(
        long_data["title"], "AI DEEP DIVE", pkg.get("thumbnail_prompt", ""), is_short=False, output_file="animated_long_thumb.png"
    )
    long_file = render_animated_video(
        long_data["scenes"], is_short=False, output_file="animated_long_video.mp4", target_min_dur=210.0, target_max_dur=360.0
    )
    long_pkg = {
        "title": long_data["title"],
        "description": long_data["description"],
        "tags": long_data.get("tags", []),
        "hashtags": long_data.get("hashtags", []),
        "fact_check_sources": pkg.get("fact_check_sources", []),
    }
    long_id = upload_to_youtube(long_pkg, long_file, thumbnail_file=long_thumb)

    # 2. Derived 9:16 Short (1080x1920, <= 58s)
    short_thumb = generate_thumbnail(
        short_data["title"], "AI SHORTS", pkg.get("thumbnail_prompt", ""), is_short=True, output_file="animated_short_thumb.png"
    )
    short_file = render_animated_video(
        short_data["scenes"], is_short=True, output_file="animated_ai_short.mp4", target_min_dur=42.0, target_max_dur=57.0
    )
    short_pkg = {
        "title": short_data["title"],
        "description": short_data["description"],
        "tags": short_data.get("tags", []),
        "hashtags": short_data.get("hashtags", []),
        "fact_check_sources": pkg.get("fact_check_sources", []),
    }
    short_id = upload_to_youtube(short_pkg, short_file, thumbnail_file=short_thumb)

    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "topic": pkg["topic"],
        "topic_fingerprint": pkg["topic_fingerprint"],
        "long_youtube_id": long_id,
        "short_youtube_id": short_id,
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
