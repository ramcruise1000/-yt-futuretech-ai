# ==============================================================================
# ANIMATED PRESENTER PIPELINE (v6) - FUTURETECH AI PULSE (GLOBAL NEWS + ZERO-COPYRIGHT + YOUTUBE COMPLIANCE)
# Autonomous Educational AI Storytelling:
#   - 6-Beat Narrative Arc: Hook -> Problem -> Discovery -> Explanation -> Revelation -> Learning Takeaway
#   - Topic-Specific Animated Diagrams (Pipeline Flow, Neural Net, Agent Loop, Vector Space, Comparison, Timeline)
#   - Moving Articulated Cartoon Cast: Nova, Byte, Prof. Ada, Spark
#   - Dual Output: 16:9 Long Video (3-5 min) + 9:16 YouTube Short (90-120s), audio-synced (no truncation)
# ==============================================================================
import os

try:
    from viral_skill_engine import acquire_consolidated_viral_skill, format_skill_prompt_block
except ImportError:
    acquire_consolidated_viral_skill = None
    format_skill_prompt_block = None


def _acquire_workflow_viral_skill(workflow_name: str, niche_focus: str, youtube=None):
    """Acquires and consolidates viral competitor skills before generating content."""
    if not acquire_consolidated_viral_skill:
        return {}, ""
    try:
        skill = acquire_consolidated_viral_skill(
            workflow_name=workflow_name,
            niche_focus=niche_focus,
            youtube=youtube,
        )
        block = format_skill_prompt_block(skill) if format_skill_prompt_block else ""
        return skill, block
    except Exception as e:
        print(f"   ⚠️ Viral skill acquisition note ({workflow_name}): {e}")
        return {}, ""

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
from collections import Counter
from datetime import datetime, timezone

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


YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

# Configurable AI model lists (override via environment variables if needed)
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

REQUIRED_LONG_BEATS = [
    "Hook",
    "Problem",
    "Discovery",
    "Explanation",
    "Revelation",
    "Learning Takeaway",
]

VALID_DIAGRAM_TYPES = (
    "pipeline_flow",
    "neural_network",
    "agent_loop",
    "comparison_split",
    "timeline_evolution",
    "vector_space",
)

VALID_MOTIONS = ("walk_in_left", "float_orbit", "bounce_center", "patrol_across", "zoom_hero")
VALID_EXPRESSIONS = ("curious", "excited", "thinking", "amazed", "confident")


# ==============================================================================
# UTILITIES, TEXT SANITIZATION & FONT CACHING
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
    if not text:
        return 0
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


def wrap_text_lines(text: str, font: PIL.ImageFont.ImageFont, max_width: int) -> list[list[str]]:
    words = sanitize_text(text).split()
    lines: list[list[str]] = []
    curr: list[str] = []
    for word in words:
        curr.append(word)
        if get_text_width(font, " ".join(curr)) > max_width:
            if len(curr) > 1:
                curr.pop()
                lines.append(curr)
                curr = [word]
            else:
                lines.append(curr)
                curr = []
    if curr:
        lines.append(curr)
    return lines or [[""]]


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
        "LoRA": "LoRA",
        "MoE": "Mixture of Experts",
    }
    for word, repl in acronyms.items():
        clean = re.sub(rf"\b{word}\b", repl, clean)
    return clean


def compute_fingerprint(text: str) -> str:
    return hashlib.sha256(sanitize_text(text).lower().encode("utf-8")).hexdigest()[:16]


# ==============================================================================
# PERSISTENT HISTORY & SEMANTIC SIMILARITY ENGINE
# ==============================================================================
STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "about", "what",
    "why", "how", "when", "where", "which", "your", "their", "they", "them",
    "will", "can", "are", "was", "were", "have", "has", "had", "not", "but",
    "shorts", "futuretech", "pulse", "animated", "story", "video", "explained",
}


def _semantic_tokens(text: str) -> list[str]:
    clean = re.sub(r"[^a-z0-9\s]", " ", sanitize_text(text).lower())
    tokens = [t for t in clean.split() if len(t) > 2 and t not in STOPWORDS]
    # Light stemming for better semantic matching
    stemmed = []
    for t in tokens:
        if t.endswith("ing") and len(t) > 5:
            t = t[:-3]
        elif t.endswith("ed") and len(t) > 4:
            t = t[:-2]
        elif t.endswith("s") and len(t) > 4:
            t = t[:-1]
        stemmed.append(t)
    return stemmed


def _char_ngrams(text: str, n: int = 3) -> Counter:
    clean = re.sub(r"[^a-z0-9 ]", "", sanitize_text(text).lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) < n:
        return Counter([clean]) if clean else Counter()
    return Counter(clean[i : i + n] for i in range(len(clean) - n + 1))


def semantic_similarity(text_a: str, text_b: str) -> float:
    """Combines token Jaccard + character 3-gram cosine similarity for robust duplicate detection."""
    toks_a = set(_semantic_tokens(text_a))
    toks_b = set(_semantic_tokens(text_b))
    jaccard = len(toks_a & toks_b) / len(toks_a | toks_b) if (toks_a and toks_b) else 0.0

    ng_a = _char_ngrams(text_a, 3)
    ng_b = _char_ngrams(text_b, 3)
    if not ng_a or not ng_b:
        return jaccard
    dot = sum(ng_a[k] * ng_b[k] for k in ng_a.keys() & ng_b.keys())
    norm_a = math.sqrt(sum(v * v for v in ng_a.values()))
    norm_b = math.sqrt(sum(v * v for v in ng_b.values()))
    cosine = dot / (norm_a * norm_b) if (norm_a and norm_b) else 0.0

    return max(jaccard, 0.5 * jaccard + 0.5 * cosine)


def load_publication_history(history_file: str = "posted_topics_history.json") -> dict:
    default = {
        "hashes": [],
        "fingerprints": [],
        "titles": [],
        "concepts": [],
        "analogies": [],
        "styles": [],
        "entries": [],
    }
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


def is_duplicate_topic(topic_title: str, channel_titles: list, local_history: dict, threshold: float = 0.58) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    if not clean_topic:
        return True
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean_topic)
    if topic_hash in local_history.get("hashes", []) or fp in local_history.get("fingerprints", []):
        return True

    compare_pool = (
        list(channel_titles)
        + list(local_history.get("titles", []))
        + list(local_history.get("concepts", []))
    )
    for prev in compare_pool:
        if semantic_similarity(clean_topic, prev) >= threshold:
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

CURATED_AI_TOPICS = [
    {
        "title": "Why AI Models Hallucinate and How RAG Stops Them",
        "concept": "Retrieval-Augmented Generation (RAG)",
        "learning_objective": "Understand why LLMs predict probable tokens and how RAG grounds answers in verified documents.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2005.11401",
        "description": "Vector retrieval grounds language models in verified documents instead of guessing from frozen weights.",
        "analogy": "An open-book exam with a laser-guided library index instead of guessing from memory.",
        "diagram_focus": "pipeline_flow",
        "nodes": ["User Query", "Vector Search", "Verified Docs", "Grounded Answer"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Attention Mechanisms Let AI Read Context Instantly",
        "concept": "Transformer Self-Attention",
        "learning_objective": "Learn how self-attention weighs relationships across all words simultaneously instead of one by one.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1706.03762",
        "description": "Self-attention connects distant words in parallel so models grasp context, pronouns, and nuance.",
        "analogy": "A spotlight network lighting up every related clue across a whole page at once.",
        "diagram_focus": "neural_network",
        "nodes": ["Tokens", "Query/Key", "Attention Map", "Context Vector"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How AI Agents Plan, Use Tools, and Verify Their Own Work",
        "concept": "Agentic AI Loops",
        "learning_objective": "Discover how autonomous AI agents move beyond single-turn chat using Observe-Plan-Act-Verify cycles.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2210.03629",
        "description": "ReAct loops let AI systems break down goals, call external tools, inspect errors, and self-correct.",
        "analogy": "A robot chef tasting each step and adjusting ingredients instead of plating blind.",
        "diagram_focus": "agent_loop",
        "nodes": ["Observe", "Plan", "Use Tool", "Verify"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Diffusion Models Sculpt Photorealistic Images From Pure Static",
        "concept": "Latent Diffusion Models",
        "learning_objective": "See how generative image models learn to reverse random noise step-by-step into coherent art.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2112.10752",
        "description": "Forward noise training teaches a U-Net denoiser to carve structure out of Gaussian static.",
        "analogy": "A sculptor chipping away random marble dust until a sharp statue emerges.",
        "diagram_focus": "pipeline_flow",
        "nodes": ["Pure Static", "Text Prompt", "Denoise Steps", "Crisp Image"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Vector Embeddings Turn Human Meaning Into Geometry",
        "concept": "Vector Embeddings",
        "learning_objective": "Understand how AI maps words, images, and ideas into coordinates where distance equals similarity.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1301.3781",
        "description": "Semantic embeddings place related ideas close together in high-dimensional space.",
        "analogy": "A 3D grocery store where all fruits live in one aisle and tools in another.",
        "diagram_focus": "vector_space",
        "nodes": ["AI", "Neural", "Robotics", "Banana"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Quantization Shrinks Giant AI Models Onto Everyday Laptops",
        "concept": "Model Quantization",
        "learning_objective": "Learn how reducing 16-bit weights to 4-bit integers cuts memory use dramatically while keeping accuracy.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2208.07339",
        "description": "Quantization compresses neural weights so powerful models run locally with lower energy and latency.",
        "analogy": "Packing a grand piano's sheet music into a pocket synthesizer without losing the melody.",
        "diagram_focus": "comparison_split",
        "nodes": ["FP16 (140 GB)", "INT4 (35 GB)", "4x Less RAM", "Fast Local Run"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Mixture of Experts Makes Giant AI Faster Without Extra Compute",
        "concept": "Mixture of Experts (MoE)",
        "learning_objective": "See how sparse routing activates only the specialist sub-networks needed for each token.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2101.03961",
        "description": "A router network sends each token to a few specialist experts rather than waking up the entire brain.",
        "analogy": "A hospital ER sending each patient straight to the right specialist instead of every doctor.",
        "diagram_focus": "neural_network",
        "nodes": ["Input Token", "Router Gate", "Top-2 Experts", "Merged Output"],
        "source_type": "AI Concept Story",
    },
    {
        "title": "How Vision-Language-Action Models Teach Robots to Understand the Real World",
        "concept": "Vision-Language-Action Robotics",
        "learning_objective": "Explore how modern robots fuse camera vision, language goals, and motor actions in one model.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2307.15818",
        "description": "Embodied AI models translate camera pixels and spoken instructions directly into smooth robotic trajectories.",
        "analogy": "Teaching a robot eye-hand coordination instead of hardcoding every millimeter.",
        "diagram_focus": "pipeline_flow",
        "nodes": ["Camera Pixels", "Language Goal", "VLA Policy", "Robot Grip"],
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
    if cid and csec and rtok and build:
        try:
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
        except Exception as e:
            print(f"   ⚠️ Direct OAuth initialization note: {e}")

    # Optional JSON secret fallback
    client_secrets_raw = (os.environ.get("YT_CLIENT_SECRETS_JSON") or "").strip()
    token_raw = (os.environ.get("YT_TOKEN_JSON") or "").strip()
    if client_secrets_raw and token_raw and build:
        try:
            cs = json.loads(client_secrets_raw)
            td = json.loads(token_raw)
            inst = cs.get("installed") or cs.get("web") or {}
            creds = Credentials(
                token=td.get("token"),
                refresh_token=td.get("refresh_token"),
                token_uri=td.get("token_uri") or inst.get("token_uri") or "https://oauth2.googleapis.com/token",
                client_id=td.get("client_id") or inst.get("client_id"),
                client_secret=td.get("client_secret") or inst.get("client_secret"),
                scopes=[YOUTUBE_UPLOAD_SCOPE],
            )
            creds.refresh(Request())
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ JSON OAuth fallback note: {e}")
    return None


def score_ai_news_demand(title: str, summary: str, channel_top_keywords: set[str] | None = None) -> float:
    """Score global AI news by demand, cross-ecosystem impact, and channel resonance."""
    text = f"{title} {summary}".lower()
    noise_terms = (
        "sponsored", "giveaway", "crypto presale", "casino", "gambling",
        "horoscope", "celebrity gossip", "stock price today", "buy now",
    )
    if any(n in text for n in noise_terms):
        return -10.0

    score = 1.0
    high_demand_terms = {
        "openai": 3.0, "gpt": 2.5, "gemini": 3.0, "google": 1.8, "claude": 2.8,
        "anthropic": 2.5, "deepseek": 3.0, "mistral": 2.2, "llama": 2.2, "meta": 1.8,
        "nvidia": 2.6, "microsoft": 1.8, "apple": 1.8, "robotics": 2.5, "humanoid": 2.6,
        "agent": 2.6, "agentic": 2.6, "reasoning": 2.5, "breakthrough": 2.8,
        "open source": 2.4, "open-weight": 2.4, "multimodal": 2.2, "video": 1.6,
        "benchmark": 2.0, "chip": 1.8, "quantum": 2.0, "safety": 1.5,
    }
    for term, weight in high_demand_terms.items():
        if term in text:
            score += weight

    if channel_top_keywords:
        overlap = sum(1 for kw in channel_top_keywords if kw in text)
        score += min(4.0, overlap * 0.8)
    return score


def fetch_channel_history_and_top_keywords(yt) -> tuple[list[str], set[str]]:
    """Fetch up to 100 channel video titles via low-quota Uploads playlist + top-viewed keywords."""
    uploaded_titles: list[str] = []
    top_keywords: set[str] = set()
    if not yt:
        return uploaded_titles, top_keywords

    try:
        ch_resp = yt.channels().list(part="contentDetails", mine=True).execute()
        items = ch_resp.get("items", [])
        if items:
            uploads_pid = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
            vid_ids: list[str] = []
            page_token = None
            while len(vid_ids) < 100:
                pl_resp = yt.playlistItems().list(
                    part="contentDetails,snippet",
                    playlistId=uploads_pid,
                    maxResults=50,
                    pageToken=page_token,
                ).execute()
                for it in pl_resp.get("items", []):
                    t = it.get("snippet", {}).get("title", "")
                    if t:
                        uploaded_titles.append(t)
                    vid = it.get("contentDetails", {}).get("videoId")
                    if vid:
                        vid_ids.append(vid)
                page_token = pl_resp.get("nextPageToken")
                if not page_token:
                    break

            if vid_ids:
                v_resp = yt.videos().list(part="snippet,statistics", id=",".join(vid_ids[:50])).execute()
                ranked = sorted(
                    v_resp.get("items", []),
                    key=lambda v: int(v.get("statistics", {}).get("viewCount", 0) or 0),
                    reverse=True,
                )
                for top_v in ranked[:8]:
                    for tok in _semantic_tokens(top_v.get("snippet", {}).get("title", "")):
                        if len(tok) >= 3:
                            top_keywords.add(tok)
            return uploaded_titles, top_keywords
    except Exception as e:
        print(f"   ⚠️ Uploads playlist history note: {e}")

    try:
        res = yt.search().list(part="snippet", forMine=True, maxResults=35, type="video").execute()
        for item in res.get("items", []):
            t = item.get("snippet", {}).get("title", "")
            if t:
                uploaded_titles.append(t)
    except Exception as e:
        print(f"   ⚠️ Could not fetch channel video history ({e}).")
    return uploaded_titles, top_keywords


def select_unique_story_topic(history_file: str = "posted_topics_history.json"):
    print("📰 Step 1: Scanning global AI news & channel history with semantic duplicate filtering...")
    yt = get_youtube_client()
    uploaded_titles, channel_top_keywords = fetch_channel_history_and_top_keywords(yt)
    if uploaded_titles:
        print(f"   🔎 Checked {len(uploaded_titles)} existing channel videos for duplicate prevention.")

    local_history = load_publication_history(history_file)
    news_candidates = []
    s_http = "https://"
    rss_feeds = [
        s_http + "news.google" + ".com/rss/search?q=artificial+intelligence+breakthrough+OR+OpenAI+OR+Gemini+OR+Claude+OR+DeepSeek+OR+robotics&hl=en-US&gl=US&ceid=US:en",
        s_http + "news.google" + ".com/rss/search?q=AI+agents+OR+humanoid+robot+OR+open+source+AI+model&hl=en-GB&gl=GB&ceid=GB:en",
        s_http + "news.google" + ".com/rss/search?q=artificial+intelligence+model+launch+OR+NVIDIA+AI&hl=en-IN&gl=IN&ceid=IN:en",
        s_http + "techcrunch" + ".com/category/artificial-intelligence/feed/",
        s_http + "www.mittechnologyreview" + ".com/feed/",
        s_http + "venturebeat" + ".com/category/ai/feed/",
        s_http + "huggingface" + ".co/blog/feed.xml",
        s_http + "export.arxiv" + ".org/rss/cs.AI",
    ]
    ai_keywords = [
        "ai", "artificial intelligence", "robot", "agent", "model", "openai",
        "gemini", "claude", "deepseek", "mistral", "llama", "nvidia",
        "neural", "machine learning", "diffusion", "transformer", "chip", "quantum",
    ]

    if feedparser:
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:6]:
                    f_title = sanitize_text(getattr(entry, "title", ""))
                    f_summary = sanitize_text(entry.get("summary", f_title))[:280]
                    if not f_title or len(f_title) < 18:
                        continue
                    if not any(kw in f_title.lower() for kw in ai_keywords):
                        continue
                    if is_duplicate_topic(f_title, uploaded_titles, local_history):
                        continue
                    demand = score_ai_news_demand(f_title, f_summary, channel_top_keywords)
                    if demand < 0:
                        continue
                    news_candidates.append({
                        "title": f_title,
                        "concept": f_title,
                        "learning_objective": f"Understand the real-world AI mechanism behind: {f_title}.",
                        "channel": sanitize_text(entry.get("author", "Global AI Press / Research")),
                        "url": sanitize_text(entry.get("link", s_http + "arxiv.org")),
                        "description": f_summary,
                        "analogy": "An interactive engineering blueprint turning raw inputs into verified decisions.",
                        "diagram_focus": "pipeline_flow",
                        "nodes": ["Input Signal", "AI Core", "Verification", "Real Impact"],
                        "source_type": "Verified Global AI News / Research",
                        "demand_score": demand,
                    })
            except Exception as e:
                print(f"   ⚠️ RSS note for {feed_url}: {e}")

    # Boost stories corroborated across multiple global outlets
    for idx_a, cand_a in enumerate(news_candidates):
        corroborations = sum(
            1 for idx_b, cand_b in enumerate(news_candidates)
            if idx_a != idx_b and semantic_similarity(cand_a["title"], cand_b["title"]) >= 0.45
        )
        cand_a["demand_score"] += corroborations * 1.5

    news_candidates.sort(key=lambda c: c.get("demand_score", 0.0), reverse=True)

    evergreen_candidates = [
        eg for eg in CURATED_AI_TOPICS if not is_duplicate_topic(eg["title"], uploaded_titles, local_history)
    ]

    # Prioritize high-demand global AI news when available; fall back to unseen evergreen topics
    pool = news_candidates[:6] if news_candidates else (evergreen_candidates or CURATED_AI_TOPICS)
    selected = dict(random.choice(pool[:4]))
    selected["style"] = select_least_used_style(local_history)

    print(f"   ✅ Selected Topic: '{selected['title']}' | Style: {selected['style']} | Demand Score: {selected.get('demand_score', 1.0):.1f}")
    return selected, uploaded_titles, local_history


# ==============================================================================
# STEP 2: 6-BEAT EDUCATIONAL STORYTELLING PACKAGE (LONG 3-5m + SHORT 90-120s)
# ==============================================================================
def build_topic_specific_fallback_package(topic_item: dict) -> dict:
    """Builds a topic-specific, factually grounded 6-beat long story + 5-beat short story."""
    title_raw = sanitize_text(topic_item.get("title", "How AI Systems Reason"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    summary = sanitize_text(topic_item.get("description", concept))
    analogy = sanitize_text(topic_item.get("analogy", "A structured map guiding decisions step by step."))
    style = topic_item.get("style", "Buddy-Robot Adventure")
    source_url = sanitize_text(topic_item.get("url", "https://" + "arxiv.org"))
    source_name = sanitize_text(topic_item.get("channel", "FutureTech AI Research"))
    diag_type = topic_item.get("diagram_focus", "pipeline_flow")
    nodes = topic_item.get("nodes", ["Raw Input", "AI Processing", "Verification", "Output"])

    long_scenes = [
        {
            "act": "Hook",
            "character": "nova",
            "expression": "curious",
            "motion": "walk_in_left",
            "diagram_type": "comparison_split",
            "diagram_data": {
                "left_title": "Surface Guess",
                "left_metric": "Unverified",
                "right_title": concept[:22],
                "right_metric": "Grounded",
                "caption": "Why speed alone is not intelligence",
            },
            "narration": (
                f"Look closely at what happens when an AI answers a complex question about {concept[:55]} in under a second. "
                f"Nova watches the screen light up with a polished, confident response—yet Byte the hover-bot immediately spots a hidden flaw. "
                f"How can a system trained on billions of examples sound completely sure of itself while missing the real mechanism underneath? "
                f"That paradox is the starting point for today's story on {title_raw[:70]}. "
                f"Instead of treating artificial intelligence like a magic black box, let us open the hood and watch the real information flow."
            ),
            "animation_prompt": "Vibrant 2.5D animated cartoon AI lab, glowing holographic puzzle, dramatic cyan and gold lighting, no text",
            "on_screen_text": "THE CONFIDENCE PARADOX",
            "highlight_word": "paradox",
        },
        {
            "act": "Problem",
            "character": "byte",
            "expression": "thinking",
            "motion": "float_orbit",
            "diagram_type": "pipeline_flow",
            "diagram_data": {
                "nodes": ["Static Prompt", "Token Guess", "No Check", "Drift Risk"],
                "caption": "Where naive single-pass predictions break down",
            },
            "narration": (
                f"Byte pulls up the diagnostic trace and highlights the core bottleneck. Standard models predict one token at a time based on statistical patterns "
                f"frozen during training. They do not naturally pause to check live evidence, verify tool outputs, or measure whether a claim matches reality. "
                f"In fast-moving domains like {title_raw[:60]}, relying on static memory alone creates brittle failures: outdated facts, subtle hallucinations, "
                f"and wasted compute. Engineers needed an architecture that could connect raw pattern recognition to structured, verifiable steps."
            ),
            "animation_prompt": "Animated cartoon control room with glowing warning nodes and branching data streams, warm amber and cyan palette, no text",
            "on_screen_text": "THE STATIC MEMORY BOTTLENECK",
            "highlight_word": "bottleneck",
        },
        {
            "act": "Discovery",
            "character": "ada",
            "expression": "excited",
            "motion": "patrol_across",
            "diagram_type": diag_type if diag_type in VALID_DIAGRAM_TYPES else "pipeline_flow",
            "diagram_data": {
                "nodes": nodes,
                "caption": f"Core architecture of {concept[:36]}",
            },
            "narration": (
                f"Professor Ada steps onto the lab bridge and activates the live architecture map. Here is the key insight behind {concept[:50]}: "
                f"{summary[:180]}. Instead of forcing one giant pass to guess everything at once, the system separates work into clear, inspectable stages. "
                f"Each stage passes structured signals forward—turning messy inputs into organized representations before any final answer is generated. "
                f"For Nova and Byte, watching the pipeline light up in sequence makes the whole design click immediately."
            ),
            "animation_prompt": "Animated cartoon holographic architecture bridge with glowing connected nodes snapping into alignment, 3D cartoon style, no text",
            "on_screen_text": f"INSIDE {concept[:24].upper()}",
            "highlight_word": "stages",
        },
        {
            "act": "Explanation",
            "character": "nova",
            "expression": "amazed",
            "motion": "bounce_center",
            "diagram_type": "vector_space" if diag_type != "vector_space" else "neural_network",
            "diagram_data": {
                "nodes": nodes,
                "caption": "Mapping meaning & routing signals step by step",
            },
            "narration": (
                f"To make this crystal clear, picture {analogy} When a request enters the system, it is first encoded into numerical features that capture meaning "
                f"rather than fragile exact keywords. Next, specialized components route or score those features—matching context, weighting relevance, or executing "
                f"targeted verification steps. Finally, the model synthesizes the verified evidence into human-readable output. "
                f"Because every hop is modular, engineers can measure accuracy, audit intermediate states, and tune performance without rebuilding from scratch."
            ),
            "animation_prompt": "Whimsical animated cartoon futuristic library and vector map with golden laser beams connecting glowing nodes, no text",
            "on_screen_text": "HOW THE INFORMATION FLOWS",
            "highlight_word": "verified",
        },
        {
            "act": "Revelation",
            "character": "spark",
            "expression": "excited",
            "motion": "zoom_hero",
            "diagram_type": "agent_loop",
            "diagram_data": {
                "nodes": ["Real Input", "Model Step", "Audit Check", "Safe Action"],
                "caption": "Why feedback loops & guardrails matter in production",
            },
            "narration": (
                f"Spark arrives with a crucial reality check from real-world deployments. Even with {concept[:45]}, no AI system is magic. "
                f"If the underlying dataset is noisy, biased, or stale, the pipeline simply accelerates bad inputs. Running extra verification loops also adds "
                f"compute cost and latency, so teams must balance speed against reliability. The real revelation is that breakthroughs happen when smart algorithms "
                f"are paired with clean data, transparent evaluation benchmarks, and deliberate human oversight."
            ),
            "animation_prompt": "Vibrant animated cartoon futuristic city skyline with glowing safety shields and energy conduits, 3D animation style, no text",
            "on_screen_text": "REAL-WORLD LIMITS & GUARDRAILS",
            "highlight_word": "oversight",
        },
        {
            "act": "Learning Takeaway",
            "character": "ada",
            "expression": "confident",
            "motion": "walk_in_left",
            "diagram_type": "timeline_evolution",
            "diagram_data": {
                "nodes": ["1. Define Goal", "2. Ground Data", "3. Verify Output", "4. Ship Safely"],
                "caption": "Practical engineering checklist you can apply today",
            },
            "narration": (
                f"As the simulation settles, Nova, Byte, Spark, and Ada review what today's journey proved. Whether you are building software or simply using AI tools, "
                f"the takeaway from {concept[:45]} is clear: reliable intelligence comes from structure, context, and verification—not blind guesswork. "
                f"Always inspect what data feeds your model, test edge cases before trusting outputs, and look past surface hype. "
                f"Subscribe to FutureTech AI Pulse for daily animated breakdowns of the ideas shaping modern AI!"
            ),
            "animation_prompt": "Warm golden sunrise over a futuristic cartoon observatory terrace with glowing holographic blueprint, uplifting 3D style, no text",
            "on_screen_text": "STRUCTURE BEATS GUESSWORK",
            "highlight_word": "verification",
        },
    ]

    # 90-120s YouTube Short (~235-265 words across 5 fast-paced beats)
    short_scenes = [
        {
            "act": "Hook",
            "character": "nova",
            "expression": "curious",
            "motion": "bounce_center",
            "diagram_type": "comparison_split",
            "diagram_data": {
                "left_title": "Guessing",
                "left_metric": "Brittle",
                "right_title": concept[:18],
                "right_metric": "Reliable",
                "caption": "Speed vs. real accuracy",
            },
            "narration": (
                f"Wait—why can an AI solve hard coding puzzles in seconds, yet still make confident mistakes on {concept[:36]}? "
                f"Nova and Byte just opened the diagnostic trace inside the lab, and what they found explains why speed alone never equals real understanding."
            ),
            "animation_prompt": "Vertical 2.5D animated cartoon sci-fi lab with glowing mystery hologram, cyan and gold lighting, no text",
            "on_screen_text": "THE HIDDEN AI FLAW",
            "highlight_word": "confident",
        },
        {
            "act": "Problem",
            "character": "byte",
            "expression": "thinking",
            "motion": "float_orbit",
            "diagram_type": "pipeline_flow",
            "diagram_data": {
                "nodes": ["Prompt", "Frozen Weights", "No Check", "Error"],
                "caption": "Why single-pass memory drifts",
            },
            "narration": (
                "Byte spots the bottleneck right away: standard language models predict the next likely word purely from frozen training weights. "
                "Without live context, tool feedback, or an explicit verification step, they generate smooth, persuasive sentences even when key facts are missing or outdated."
            ),
            "animation_prompt": "Vertical animated cartoon control room with glowing amber warning indicators, 3D style, no text",
            "on_screen_text": "FROZEN MEMORY TRAP",
            "highlight_word": "frozen",
        },
        {
            "act": "Discovery",
            "character": "ada",
            "expression": "excited",
            "motion": "patrol_across",
            "diagram_type": diag_type if diag_type in VALID_DIAGRAM_TYPES else "agent_loop",
            "diagram_data": {
                "nodes": nodes,
                "caption": f"How {concept[:24]} fixes it",
            },
            "narration": (
                f"Professor Ada flips on {concept[:40]}. Think of it like {analogy} "
                f"Instead of guessing blind in a single pass, the architecture separates encoding, retrieval, and verification into inspectable stages—grounding every claim in real evidence before answering."
            ),
            "animation_prompt": "Vertical animated cartoon holographic bridge with golden data beams connecting nodes, no text",
            "on_screen_text": "STRUCTURED AI FLOW",
            "highlight_word": "evidence",
        },
        {
            "act": "Explanation",
            "character": "spark",
            "expression": "amazed",
            "motion": "zoom_hero",
            "diagram_type": "vector_space",
            "diagram_data": {
                "nodes": nodes,
                "caption": "Real limits still apply",
            },
            "narration": (
                "Spark flies in with one critical reality check: no AI architecture is magic. "
                "Clean source data, transparent evaluation benchmarks, and human oversight still matter, because noisy inputs and extra reasoning loops cost real compute and latency in production."
            ),
            "animation_prompt": "Vertical animated cartoon skyline with glowing protective energy shields, no text",
            "on_screen_text": "CLEAN DATA MATTERS",
            "highlight_word": "compute",
        },
        {
            "act": "Learning Takeaway",
            "character": "nova",
            "expression": "confident",
            "motion": "walk_in_left",
            "diagram_type": "timeline_evolution",
            "diagram_data": {
                "nodes": ["Ask", "Ground", "Verify", "Trust"],
                "caption": "Smart AI workflow",
            },
            "narration": (
                "The big takeaway is simple: reliable AI is not about bigger guesses—it is about structured context and grounded verification. "
                "Check the evidence behind every output, and follow FutureTech AI Pulse for one clear animated AI story every day!"
            ),
            "animation_prompt": "Vertical warm golden futuristic observatory with glowing checkmark hologram, no text",
            "on_screen_text": "VERIFY BEFORE TRUSTING",
            "highlight_word": "verification",
        },
    ]

    clean_hook = truncate_at_word(title_raw, 48)
    long_title = truncate_at_word(f"{clean_hook} (Animated AI Story) | FutureTech AI Pulse", 95)
    short_title = truncate_at_word(f"How {concept[:40]} Actually Works #Shorts", 90)
    if "#Shorts" not in short_title:
        short_title = truncate_at_word(short_title, 82) + " #Shorts"

    long_desc = (
        f"Join Nova, Byte, Prof. Ada, and Spark in an animated educational AI story exploring: {title_raw}.\n\n"
        f"Story Style: {style}\n"
        f"Learning Objective: {topic_item.get('learning_objective', summary)}\n\n"
        "Story Beats:\n"
        "0:00 - Hook\n"
        "0:35 - Problem\n"
        "1:15 - Discovery\n"
        "1:55 - Explanation\n"
        "2:35 - Revelation\n"
        "3:10 - Learning Takeaway"
    )

    short_desc = (
        f"Watch Nova, Byte, Prof. Ada, and Spark break down {concept} in this 90-120 second animated AI story! "
        f"#Shorts #AI #ArtificialIntelligence #FutureTechAIPulse"
    )

    return {
        "topic": title_raw,
        "concept": concept,
        "analogy": analogy,
        "selected_style": style,
        "learning_objective": topic_item.get("learning_objective", summary),
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
        "long_video": {
            "title": long_title,
            "thumb_hook": truncate_at_word(concept.upper(), 22) or "HOW AI REASONS",
            "thumb_badge": "ANIMATED AI STORY",
            "description": long_desc,
            "tags": ["AI Story", "Artificial Intelligence", "Tech Explained", "Machine Learning", "FutureTech AI Pulse", style],
            "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#AnimatedStory", "#FutureTech"],
            "scenes": long_scenes,
        },
        "short_video": {
            "title": short_title,
            "thumb_hook": "HOW AI ACTUALLY WORKS",
            "thumb_badge": "ANIMATED #SHORTS",
            "description": short_desc,
            "tags": ["AI", "Shorts", "Artificial Intelligence", "Tech Explained", "FutureTech AI Pulse"],
            "hashtags": ["#AI", "#Shorts", "#TechExplained", "#FutureTech"],
            "scenes": short_scenes,
        },
    }


def generate_dual_story_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating 6-Beat Animated Storytelling Package (16:9 Long + 9:16 Short)...")
    yt_client = None
    try:
        yt_client = get_youtube_client()
    except Exception:
        pass
    _, skill_block = _acquire_workflow_viral_skill(
        "animated_presenter_pipeline.py",
        topic_item.get("title", "AI breakthroughs"),
        youtube=yt_client,
    )
    prior_titles = ", ".join(local_history.get("titles", [])[-12:]) or "none"
    prior_analogies = ", ".join(local_history.get("analogies", [])[-8:]) or "none"
    style = topic_item.get("style", "Buddy-Robot Adventure")

    prompt = f"""
You are the senior AI educator and animation director for the YouTube channel "FutureTech AI Pulse".
Create an accurate, engaging, original ANIMATED STORYTELLING package about:
TOPIC: {topic_item['title']}
CONCEPT: {topic_item.get('concept', topic_item['title'])}
VERIFIED CONTEXT: {topic_item.get('description', '')}
STORYTELLING STYLE: {style}
AVOID REPEATING PRIOR TITLES: {prior_titles}
AVOID REPEATING PRIOR ANALOGIES: {prior_analogies}

{skill_block}

CAST OF RECURRING CHARACTERS (exact keys: "nova", "byte", "ada", "spark"):
- "nova": Curious AI Explorer
- "byte": Witty Hover-Bot Sidekick
- "ada": AI Systems Architect
- "spark": Future Tech Scout

VALID DIAGRAM TYPES (exact keys):
- "pipeline_flow" (diagram_data: {{"nodes": ["Step 1", "Step 2", "Step 3", "Step 4"], "caption": "..."}})
- "neural_network" (diagram_data: {{"nodes": ["Input", "Hidden", "Router", "Output"], "caption": "..."}})
- "agent_loop" (diagram_data: {{"nodes": ["Observe", "Plan", "Act", "Verify"], "caption": "..."}})
- "comparison_split" (diagram_data: {{"left_title": "...", "left_metric": "...", "right_title": "...", "right_metric": "...", "caption": "..."}})
- "timeline_evolution" (diagram_data: {{"nodes": ["Phase 1", "Phase 2", "Phase 3", "Phase 4"], "caption": "..."}})
- "vector_space" (diagram_data: {{"nodes": ["Term A", "Term B", "Term C", "Outlier"], "caption": "..."}})

VALID MOTIONS: "walk_in_left", "float_orbit", "bounce_center", "patrol_across", "zoom_hero"
VALID EXPRESSIONS: "curious", "excited", "thinking", "amazed", "confident"

REQUIREMENTS:
1. "long_video" (16:9 Widescreen, 3 to 5 minutes): Exactly 6 scenes following this exact arc:
   "Hook" -> "Problem" -> "Discovery" -> "Explanation" -> "Revelation" -> "Learning Takeaway"
   Each scene must have 80 to 95 words of natural, factually accurate spoken narration (~480-560 words total).
2. "short_video" (9:16 Vertical Short, 90 to 120 seconds): MUST contain EXACTLY 5 scenes ("Hook", "Problem", "Discovery", "Explanation", "Takeaway") with 45 to 60 words EACH (~225-280 words total across all 5 scenes so the voiceover lasts 90-115 seconds; DO NOT write under 200 words).
3. Include topic-specific "diagram_type" and "diagram_data" for every scene so the renderer animates real information flows and visual metaphors.
4. No clickbait, no invented benchmarks, no HTML tags or angle brackets.

Return ONLY valid JSON matching this schema:
{{
  "topic": "{sanitize_text(topic_item['title'])}",
  "concept": "{sanitize_text(topic_item.get('concept', topic_item['title']))}",
  "analogy": "One-sentence fresh visual analogy used in this story",
  "selected_style": "{style}",
  "learning_objective": "...",
  "fact_check_sources": ["{sanitize_text(topic_item.get('channel', 'Source'))}: {sanitize_text(topic_item.get('url', ''))}"],
  "topic_fingerprint": "{compute_fingerprint(topic_item['title'])}",
  "long_video": {{
    "title": "Curiosity-driven educational title under 90 chars | FutureTech AI Pulse",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "ANIMATED AI STORY",
    "description": "Engaging 150-250 word description with chapter timestamps...",
    "tags": ["AI Story", "Artificial Intelligence", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech"],
    "scenes": [
      {{
        "act": "Hook",
        "character": "nova",
        "expression": "curious",
        "motion": "walk_in_left",
        "diagram_type": "comparison_split",
        "diagram_data": {{"left_title": "...", "left_metric": "...", "right_title": "...", "right_metric": "...", "caption": "..."}},
        "narration": "80-95 words...",
        "animation_prompt": "Vivid 2.5D animated cartoon sci-fi lab, no text",
        "on_screen_text": "SHORT SCENE TITLE",
        "highlight_word": "keyword"
      }}
    ]
  }},
  "short_video": {{
    "title": "Curiosity hook under 85 chars #Shorts",
    "thumb_hook": "2-4 WORD HOOK",
    "thumb_badge": "ANIMATED #SHORTS",
    "description": "Punchy description #Shorts #AI",
    "tags": ["AI", "Shorts", "Tech Explained", "FutureTech AI Pulse"],
    "hashtags": ["#AI", "#Shorts", "#TechExplained"],
    "scenes": [
      {{
        "act": "Hook",
        "character": "byte",
        "expression": "excited",
        "motion": "float_orbit",
        "diagram_type": "pipeline_flow",
        "diagram_data": {{"nodes": ["Step 1", "Step 2", "Step 3", "Step 4"], "caption": "..."}},
        "narration": "45-55 words...",
        "animation_prompt": "Vivid vertical 3D cartoon lab, no text",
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
                        l_words = sum(len(sanitize_text(s.get("narration", "")).split()) for s in l_scenes)
                        s_words = sum(len(sanitize_text(s.get("narration", "")).split()) for s in s_scenes)
                        if len(l_scenes) >= 6 and l_words >= 280:
                            if len(s_scenes) >= 4 and s_words >= 185:
                                print(f"   ✅ Gemini ({g_model}) generated 6-beat storytelling package ({l_words} long / {s_words} short words)!")
                                return parsed
                            print(f"   ⚠️ Gemini ({g_model}) short_video had {s_words} words (<185); expanding short_video...")
                            exp_prompt = (
                                f"Expand ONLY the 'short_video' scenes for the topic '{topic_item['title']}' into EXACTLY 5 scenes "
                                f"(Hook, Problem, Discovery, Explanation, Takeaway) with 45-60 words of spoken narration per scene "
                                f"(230-270 words total). Keep the same JSON structure for 'short_video'. Return JSON with key 'short_video'."
                            )
                            try:
                                exp_resp = client.models.generate_content(
                                    model=g_model,
                                    contents=exp_prompt,
                                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.7),
                                )
                                if exp_resp and exp_resp.text:
                                    exp_data = json.loads(exp_resp.text.strip())
                                    exp_short = exp_data.get("short_video", exp_data)
                                    exp_scenes = exp_short.get("scenes", [])
                                    exp_words = sum(len(sanitize_text(s.get("narration", "")).split()) for s in exp_scenes)
                                    if len(exp_scenes) >= 4 and exp_words >= 185:
                                        parsed["short_video"] = exp_short
                                        print(f"   ✅ Expanded short_video to {exp_words} words!")
                                        return parsed
                            except Exception as exp_exc:
                                print(f"   ⚠️ Short expansion note: {exp_exc}")
                            # Supplement short_video from verified topic-specific fallback so long_video is preserved
                            parsed["short_video"] = build_topic_specific_fallback_package(topic_item)["short_video"]
                            print("   ✅ Preserved Gemini long_video and paired with verified topic-specific short_video!")
                            return parsed
                        print(f"   ⚠️ Gemini ({g_model}) output too brief (long={l_words}w, short={s_words}w); retrying...")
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
                raw = completion.choices[0].message.content
                parsed = json.loads(raw)
                l_scenes = parsed.get("long_video", {}).get("scenes", [])
                s_scenes = parsed.get("short_video", {}).get("scenes", [])
                l_words = sum(len(sanitize_text(s.get("narration", "")).split()) for s in l_scenes)
                s_words = sum(len(sanitize_text(s.get("narration", "")).split()) for s in s_scenes)
                if len(l_scenes) >= 6 and l_words >= 280:
                    if len(s_scenes) < 4 or s_words < 185:
                        parsed["short_video"] = build_topic_specific_fallback_package(topic_item)["short_video"]
                    print(f"   ✅ Groq ({q_model}) generated 6-beat storytelling package!")
                    return parsed
            except Exception as e:
                print(f"   ⚠️ Groq '{q_model}' note: {e}")

    strict_ai = os.environ.get("STRICT_AI_ONLY", "false").strip().lower() == "true"
    if strict_ai:
        raise RuntimeError("STRICT_AI_ONLY=true and all LLM providers failed.")

    print("   💡 Using topic-specific procedural 6-beat storytelling package...")
    return build_topic_specific_fallback_package(topic_item)


def verify_story_package(pkg: dict) -> dict:
    """Strict quality gate before rendering or publishing."""
    if not pkg.get("fact_check_sources"):
        raise ValueError("Quality Gate failed: missing fact_check_sources.")

    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        scenes = block.get("scenes", [])
        if not scenes:
            raise ValueError(f"Quality Gate failed: missing scenes in {key}")

        total_words = 0
        for idx, s in enumerate(scenes):
            if s.get("character") not in CHARACTER_ROSTER:
                s["character"] = list(CHARACTER_ROSTER.keys())[idx % len(CHARACTER_ROSTER)]
            if s.get("motion") not in VALID_MOTIONS:
                s["motion"] = VALID_MOTIONS[idx % len(VALID_MOTIONS)]
            if s.get("expression") not in VALID_EXPRESSIONS:
                s["expression"] = VALID_EXPRESSIONS[idx % len(VALID_EXPRESSIONS)]
            if s.get("diagram_type") not in VALID_DIAGRAM_TYPES:
                s["diagram_type"] = VALID_DIAGRAM_TYPES[idx % len(VALID_DIAGRAM_TYPES)]
            if not isinstance(s.get("diagram_data"), dict):
                s["diagram_data"] = {"nodes": ["Input", "Process", "Verify", "Output"], "caption": s.get("act", "AI Flow")}

            s["narration"] = sanitize_text(s.get("narration", ""))
            if len(s["narration"].split()) < 10:
                raise ValueError(f"Quality Gate failed: scene {idx + 1} in {key} has insufficient narration.")
            total_words += len(s["narration"].split())
            s["on_screen_text"] = sanitize_text(s.get("on_screen_text", s.get("act", "AI STORY")))

        if key == "long_video" and total_words < 280:
            raise ValueError(f"Quality Gate failed: long_video too short ({total_words} words).")
        if key == "short_video" and total_words < 185:
            raise ValueError(f"Quality Gate failed: short_video too short ({total_words} words).")

        block["title"] = truncate_at_word(block.get("title", "Animated AI Story"), 95)
        if key == "short_video" and "#Shorts" not in block["title"]:
            block["title"] = truncate_at_word(block["title"], 82) + " #Shorts"
        block["description"] = sanitize_youtube_description(block.get("description", ""))

    # YouTube Monetization & Policy Compliance Check (no misleading claims / spam)
    banned_claim_patterns = (
        r"\bguaranteed\s+(?:money|income|profit|rich)\b",
        r"\bget\s+rich\s+quick\b",
        r"\b100%\s+risk[-\s]?free\b",
    )
    for key in ("long_video", "short_video"):
        block = pkg[key]
        combined_meta = f"{block.get('title', '')} {block.get('description', '')}"
        for pat in banned_claim_patterns:
            if re.search(pat, combined_meta, flags=re.IGNORECASE):
                raise ValueError(f"YouTube Compliance Gate failed: banned claim pattern '{pat}' in {key}.")
        if len(block.get("tags", [])) > 15:
            block["tags"] = block["tags"][:15]
        if len(block.get("hashtags", [])) > 5:
            block["hashtags"] = block["hashtags"][:5]

    print("   ✅ Quality & YouTube Compliance Gate passed (6-beat arc, diagrams, sources, word counts, policy-safe).")
    return pkg


# ==============================================================================
# STEP 3: AUDIO SYNTHESIS (CHARACTER VOICES — NO SILENT/BEEP PRODUCTION UPLOADS)
# ==============================================================================
async def synthesize_scene_audio(text: str, output_file: str, voice: str = "en-US-AndrewMultilingualNeural"):
    speech = prepare_speech_text(text)
    voices = [voice, "en-US-AndrewMultilingualNeural", "en-US-AvaMultilingualNeural", "en-US-BrianNeural"]
    if edge_tts:
        for attempt in range(3):
            v = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech, v, rate="+0%")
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

    # Only allow synthetic tone in explicit local test mode
    if os.environ.get("ALLOW_SYNTHETIC_AUDIO", "0") == "1":
        word_count = max(12, len(speech.split()))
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

    raise RuntimeError("Real TTS synthesis failed (edge-tts and gTTS unavailable). Aborting to prevent silent upload.")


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
    return 15.0


# ==============================================================================
# STEP 4: SCENE BACKDROPS, ANIMATED EDUCATIONAL DIAGRAMS & CARTOON CHARACTERS
# ==============================================================================
def generate_cartoon_story_backdrop(width: int, height: int, scene_idx: int) -> PIL.Image.Image:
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
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*col, 60))

    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    draw_fg = PIL.ImageDraw.Draw(img)

    horizon_y = int(height * 0.76)
    draw_fg.rectangle([0, horizon_y, width, height], fill=(10, 15, 32, 230))
    draw_fg.line([(0, horizon_y), (width, horizon_y)], fill=(*c1, 180), width=4)

    num_towers = 9
    tower_w = width // num_towers
    for t_i in range(num_towers):
        th = random.randint(int(height * 0.08), int(height * 0.24))
        tx0 = t_i * tower_w + 10
        tx1 = tx0 + tower_w - 20
        draw_fg.rectangle([tx0, horizon_y - th, tx1, horizon_y], fill=(18, 27, 54, 210), outline=(*c1, 80), width=2)
        for wy in range(horizon_y - th + 18, horizon_y - 16, 28):
            for wx in range(tx0 + 14, tx1 - 14, 24):
                if random.random() > 0.4:
                    draw_fg.rectangle([wx, wy, wx + 10, wy + 12], fill=(*c2, 150))

    for _ in range(32):
        sx = random.randint(20, width - 20)
        sy = random.randint(20, horizon_y - 40)
        sr = random.randint(2, 5)
        draw_fg.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255, 180))

    return img.convert("RGB")


def get_story_scene_image(prompt_text: str, scene_idx: int, width: int, height: int) -> PIL.Image.Image:
    clean_p = sanitize_text(prompt_text) or "vibrant 3D animated cartoon futuristic AI laboratory, no text"
    if os.environ.get("SKIP_REMOTE_IMAGES", "0") != "1":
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


def draw_educational_diagram(
    draw: PIL.ImageDraw.ImageDraw,
    diagram_type: str,
    diagram_data: dict,
    box: tuple[int, int, int, int],
    progress: float,
    t: float,
):
    """Renders animated, topic-specific educational diagrams synced to narration progress."""
    x0, y0, x1, y1 = box
    bw = x1 - x0
    bh = y1 - y0
    draw.rounded_rectangle([x0, y0, x1, y1], radius=22, fill=(10, 16, 34, 215), outline=(56, 189, 248, 220), width=3)

    f_title = get_font(22)
    f_node = get_font(20)
    f_cap = get_font(18)

    caption = sanitize_text(diagram_data.get("caption", "AI Concept Flow"))[:54]
    draw.text((x0 + 24, y0 + 18), f"LIVE CONCEPT DIAGRAM: {caption.upper()}", font=f_cap, fill=(56, 189, 248))
    draw.line([(x0 + 24, y0 + 48), (x1 - 24, y0 + 48)], fill=(51, 65, 85, 220), width=2)

    nodes = [sanitize_text(n)[:18] for n in diagram_data.get("nodes", ["Input", "Encode", "Verify", "Output"])[:4]]
    while len(nodes) < 4:
        nodes.append(f"Step {len(nodes) + 1}")

    cy = y0 + int(bh * 0.54)
    active_step = int(progress * 4) % 4

    if diagram_type == "comparison_split":
        mid_x = (x0 + x1) // 2
        pad = 28
        left_t = sanitize_text(diagram_data.get("left_title", "Static Memory"))[:20]
        left_m = sanitize_text(diagram_data.get("left_metric", "Unverified"))[:18]
        right_t = sanitize_text(diagram_data.get("right_title", "Grounded AI"))[:20]
        right_m = sanitize_text(diagram_data.get("right_metric", "Verified"))[:18]

        # Left card
        draw.rounded_rectangle([x0 + pad, y0 + 68, mid_x - 14, y1 - 26], radius=16, fill=(30, 41, 59, 230), outline=(244, 63, 94), width=3)
        draw.text((x0 + pad + 18, y0 + 88), left_t, font=f_title, fill=(244, 63, 94))
        draw.text((x0 + pad + 18, y0 + 128), left_m, font=f_node, fill=(226, 232, 240))
        bar_l = int((mid_x - x0 - pad - 56) * min(1.0, 0.35 + 0.1 * math.sin(t * 3)))
        draw.rounded_rectangle([x0 + pad + 18, y1 - 68, x0 + pad + 18 + max(30, bar_l), y1 - 48], radius=8, fill=(244, 63, 94))

        # Right card
        draw.rounded_rectangle([mid_x + 14, y0 + 68, x1 - pad, y1 - 26], radius=16, fill=(20, 46, 56, 230), outline=(16, 185, 129), width=3)
        draw.text((mid_x + 32, y0 + 88), right_t, font=f_title, fill=(52, 211, 153))
        draw.text((mid_x + 32, y0 + 128), right_m, font=f_node, fill=(255, 255, 255))
        bar_r = int((x1 - mid_x - pad - 56) * min(1.0, 0.35 + 0.65 * progress))
        draw.rounded_rectangle([mid_x + 32, y1 - 68, mid_x + 32 + max(30, bar_r), y1 - 48], radius=8, fill=(16, 185, 129))
        return

    if diagram_type == "agent_loop":
        rcx, rcy = (x0 + x1) // 2, y0 + int(bh * 0.56)
        rx, ry = int(bw * 0.27), int(bh * 0.26)
        draw.ellipse([rcx - rx, rcy - ry, rcx + rx, rcy + ry], outline=(56, 189, 248, 150), width=4)
        # Orbiting pulse dot
        ang = progress * math.pi * 4.0 - math.pi / 2
        px = int(rcx + rx * math.cos(ang))
        py = int(rcy + ry * math.sin(ang))
        draw.ellipse([px - 11, py - 11, px + 11, py + 11], fill=(250, 204, 21))

        offsets = [(0, -ry), (rx, 0), (0, ry), (-rx, 0)]
        for i, ((ox, oy), label) in enumerate(zip(offsets, nodes)):
            nx, ny = rcx + ox, rcy + oy
            is_act = (i == active_step)
            fill_c = (236, 72, 153) if is_act else (30, 41, 59)
            out_c = (250, 204, 21) if is_act else (56, 189, 248)
            nw = max(120, get_text_width(f_node, label) + 28)
            draw.rounded_rectangle([nx - nw // 2, ny - 24, nx + nw // 2, ny + 24], radius=12, fill=fill_c, outline=out_c, width=3)
            tw = get_text_width(f_node, label)
            draw.text((nx - tw // 2, ny - 11), label, font=f_node, fill=(255, 255, 255))
        return

    if diagram_type == "neural_network":
        layers = [3, 4, 4, 2]
        lx_positions = [x0 + int(bw * (0.15 + 0.23 * i)) for i in range(len(layers))]
        coords: list[list[tuple[int, int]]] = []
        for l_i, count in enumerate(layers):
            col_pts = []
            span = int(bh * 0.62)
            top_y = y0 + int(bh * 0.25)
            for j in range(count):
                py = top_y + int((j + 0.5) * span / count)
                col_pts.append((lx_positions[l_i], py))
            coords.append(col_pts)

        wave_layer = (progress * 3.0) % 3.0
        for l_i in range(len(coords) - 1):
            is_hot = int(wave_layer) == l_i
            line_col = (250, 204, 21, 200) if is_hot else (56, 189, 248, 85)
            for p1 in coords[l_i]:
                for p2 in coords[l_i + 1]:
                    draw.line([p1, p2], fill=line_col, width=3 if is_hot else 1)

        for l_i, pts in enumerate(coords):
            for px, py in pts:
                active = abs(wave_layer - l_i) < 0.7
                col = (236, 72, 153) if active else (56, 189, 248)
                draw.ellipse([px - 14, py - 14, px + 14, py + 14], fill=col, outline=(255, 255, 255), width=2)
            lbl = nodes[l_i] if l_i < len(nodes) else ""
            lw = get_text_width(f_cap, lbl)
            draw.text((lx_positions[l_i] - lw // 2, y1 - 36), lbl, font=f_cap, fill=(226, 232, 240))
        return

    if diagram_type == "vector_space":
        pts = [
            (x0 + int(bw * 0.24), y0 + int(bh * 0.42), (56, 189, 248), nodes[0]),
            (x0 + int(bw * 0.36), y0 + int(bh * 0.34), (56, 189, 248), nodes[1]),
            (x0 + int(bw * 0.31), y0 + int(bh * 0.62), (16, 185, 129), nodes[2]),
            (x0 + int(bw * 0.76), y0 + int(bh * 0.68), (244, 63, 94), nodes[3]),
        ]
        # Animated query beam
        qx, qy = x0 + int(bw * 0.28), y0 + int(bh * 0.48)
        rad = int(30 + (bw * 0.20) * ((progress * 2.0) % 1.0))
        draw.ellipse([qx - rad, qy - rad, qx + rad, qy + rad], outline=(250, 204, 21, 180), width=3)
        for px, py, col, lbl in pts[:3]:
            draw.line([(qx, qy), (px, py)], fill=(250, 204, 21, 170), width=2)
        for px, py, col, lbl in pts:
            draw.ellipse([px - 16, py - 16, px + 16, py + 16], fill=col, outline=(255, 255, 255), width=2)
            draw.text((px + 20, py - 10), lbl, font=f_cap, fill=(241, 245, 249))
        return

    # Default: pipeline_flow or timeline_evolution
    step_w = (bw - 80) // 4
    centers = [x0 + 40 + step_w * i + step_w // 2 for i in range(4)]
    for i in range(3):
        ax0, ax1 = centers[i] + 55, centers[i + 1] - 55
        if ax1 > ax0:
            draw.line([(ax0, cy), (ax1, cy)], fill=(56, 189, 248), width=4)
            # Moving data packet along arrow
            pkt_x = int(ax0 + (ax1 - ax0) * ((progress * 4.0) % 1.0))
            draw.ellipse([pkt_x - 8, cy - 8, pkt_x + 8, cy + 8], fill=(250, 204, 21))

    for i, (cx_n, label) in enumerate(zip(centers, nodes)):
        is_act = (i == active_step)
        fill_c = (236, 72, 153) if is_act else (30, 41, 59)
        out_c = (250, 204, 21) if is_act else (56, 189, 248)
        box_w = min(step_w - 20, 170)
        draw.rounded_rectangle(
            [cx_n - box_w // 2, cy - 42, cx_n + box_w // 2, cy + 42],
            radius=14, fill=fill_c, outline=out_c, width=3,
        )
        tw = get_text_width(f_node, label)
        draw.text((cx_n - min(tw, box_w - 14) // 2, cy - 11), label, font=f_node, fill=(255, 255, 255))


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

    max_w = w - 140 if is_short else 680
    lines = wrap_text_lines(hook_text.upper(), title_font, max_w)
    y_txt = 1280 if is_short else 190
    for idx, line_tokens in enumerate(lines[:3]):
        line = " ".join(line_tokens)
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
# STEP 5: MOVING CARTOON + DIAGRAM STORY RENDERER (AUDIO-SYNCED, NO TRUNCATION)
# ==============================================================================
def compute_character_pose(motion: str, progress: float, w: int, h: int, is_short: bool) -> tuple[int, int, int]:
    """Positions character beside the live educational diagram without blocking it."""
    if is_short:
        base_y = int(h * 0.65)
        if motion == "walk_in_left":
            cx = int(w * 0.22 + (w * 0.28) * min(1.0, progress * 1.4))
            return cx, base_y, 1
        if motion == "float_orbit":
            cx = int(w * 0.50 + (w * 0.16) * math.sin(progress * math.pi * 2.0))
            cy = int(base_y + (h * 0.025) * math.cos(progress * math.pi * 2.0))
            return cx, cy, (1 if math.cos(progress * math.pi * 2.0) >= 0 else -1)
        if motion == "patrol_across":
            cx = int(w * 0.26 + (w * 0.48) * progress)
            return cx, base_y, 1
        cx = int(w * 0.50 + (w * 0.06) * math.sin(progress * math.pi * 3.0))
        return cx, base_y, 1

    # 16:9 Widescreen: character animates on the left stage while diagram animates on the right stage
    base_y = int(h * 0.52)
    if motion == "walk_in_left":
        cx = int(w * 0.10 + (w * 0.12) * min(1.0, progress * 1.4))
        return cx, base_y, 1
    if motion == "float_orbit":
        cx = int(w * 0.20 + (w * 0.05) * math.sin(progress * math.pi * 2.0))
        cy = int(base_y + (h * 0.03) * math.cos(progress * math.pi * 2.0))
        return cx, cy, 1
    if motion == "patrol_across":
        cx = int(w * 0.14 + (w * 0.12) * progress)
        return cx, base_y, 1
    cx = int(w * 0.20 + (w * 0.03) * math.sin(progress * math.pi * 2.5))
    return cx, base_y, 1


def render_story_video(video_spec: dict, is_short: bool, output_file: str) -> str:
    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 15 if is_short else 12
    scenes = video_spec["scenes"]
    prefix = os.path.splitext(os.path.basename(output_file))[0]
    print(f"🎬 Step 5: Rendering Moving Cartoon + Diagram Story ({w}x{h} @ {fps}fps, {len(scenes)} scenes) -> {output_file}...")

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

    diagram_box = (60, 210, w - 60, 620) if is_short else (700, 200, w - 70, 770)

    for idx, scene in enumerate(scenes):
        char_key = scene.get("character", "nova")
        char_info = CHARACTER_ROSTER.get(char_key, CHARACTER_ROSTER["nova"])
        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        asyncio.run(synthesize_scene_audio(scene["narration"], apath, voice=char_info["voice"]))

        # Always derive exact duration from actual narration audio (never truncate speech)
        audio_dur = get_audio_duration(apath)
        dur = audio_dur + 0.6
        total_dur += dur

        bg_big_w, bg_big_h = int(w * 1.10), int(h * 1.10)
        bg_img = get_story_scene_image(scene.get("animation_prompt", ""), idx, bg_big_w, bg_big_h)

        words = sanitize_text(scene["narration"]).split()
        max_cap_w = w - 140 if is_short else w - 260
        cap_lines = wrap_text_lines(scene["narration"], font_cap, max_cap_w)

        random.seed(900 + idx)
        particles = [(random.randint(40, w - 40), random.randint(120, h - 220), random.randint(4, 9)) for _ in range(12)]

        raw_mp4 = f"seg_raw_{prefix}_{idx}.mp4"
        mux_mp4 = f"seg_mux_{prefix}_{idx}.mp4"
        temp_files.extend([raw_mp4, mux_mp4])

        writer = imageio.get_writer(
            raw_mp4, fps=fps, codec="libx264", macro_block_size=8,
            ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        )
        num_frames = max(fps * 2, int(math.ceil(dur * fps)))
        char_scale = 1.25 if is_short else 1.22
        act_title = sanitize_text(scene.get("on_screen_text", scene.get("act", "STORY"))).upper()
        badge_txt = f"{char_info['name'].upper()} • {scene.get('act', 'STORY').upper()}"
        fade_frames = max(1, int(fps * 0.4))

        try:
            for f_i in range(num_frames):
                t = f_i / fps
                prog = min(1.0, (f_i + 1) / num_frames)

                dx = int((bg_big_w - w) * (prog if idx % 2 == 0 else (1.0 - prog)))
                dy = int((bg_big_h - h) * 0.45 * prog)
                frame = bg_img.crop((dx, dy, dx + w, dy + h)).convert("RGBA")
                draw = PIL.ImageDraw.Draw(frame)

                for p_i, (px, py, pr) in enumerate(particles):
                    oy = int((py - t * (26 + (p_i % 4) * 9)) % (h - 240)) + 100
                    draw.ellipse([px - pr, oy - pr, px + pr, oy + pr], fill=(250, 204, 21, 120))

                # Header Bar
                draw.rectangle([0, 0, w, 96], fill=(10, 15, 30, 200))
                draw.text((40, 30), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
                bw = get_text_width(font_header, badge_txt)
                draw.rounded_rectangle([w - bw - 70, 20, w - 30, 76], radius=12, fill=(236, 72, 153, 230))
                draw.text((w - bw - 50, 30), badge_txt, font=font_header, fill=(255, 255, 255))

                # Scene Title Pill
                aw = get_text_width(font_act, act_title)
                ax = (w - aw) // 2
                draw.rounded_rectangle([ax - 24, 114, ax + aw + 24, 168], radius=12, fill=(15, 23, 42, 210), outline=(250, 204, 21), width=2)
                draw.text((ax, 124), act_title, font=font_act, fill=(250, 204, 21))

                # Animated Educational Diagram
                draw_educational_diagram(
                    draw,
                    scene.get("diagram_type", "pipeline_flow"),
                    scene.get("diagram_data", {}),
                    diagram_box,
                    prog,
                    t,
                )

                # Moving Cartoon Character
                cx, cy, facing = compute_character_pose(scene.get("motion", "patrol_across"), prog, w, h, is_short)
                draw_cartoon_character(
                    draw, char_key, cx=cx, cy=cy, scale=char_scale, t=t,
                    expression=scene.get("expression", "curious"), facing=facing,
                )

                # Synchronized 2-Line Karaoke Captions
                box_top = h - 320 if is_short else h - 200
                box_bot = h - 120 if is_short else h - 55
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
                draw.text((40, h - 38), "AI-SYNTHESIZED ANIMATED STORYTELLING | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))

                rgb_arr = np.array(frame.convert("RGB"))
                # Smooth fade-in / fade-out transitions between scenes
                if f_i < fade_frames:
                    alpha = (f_i + 1) / fade_frames
                    rgb_arr = (rgb_arr * alpha).astype(np.uint8)
                elif f_i >= num_frames - fade_frames:
                    alpha = max(0.05, (num_frames - f_i) / fade_frames)
                    rgb_arr = (rgb_arr * alpha).astype(np.uint8)

                writer.append_data(rgb_arr)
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
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS & RETRY LOGIC)
# ==============================================================================
def build_full_youtube_description(video_spec: dict, sources: list) -> str:
    clean_desc = sanitize_youtube_description(video_spec.get("description", ""))
    hashtags_str = " ".join(video_spec.get("hashtags", []))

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
        "🤖 AI & COPYRIGHT DISCLOSURE: 100% original, non-copyrighted animated visuals, procedural diagrams, and AI-synthesized educational commentary created under 17 U.S.C. § 107."
    )
    return full_description[:5000]


def upload_to_youtube(video_spec: dict, sources: list, video_file: str, thumbnail_file: str | None = None):
    if not os.path.exists(video_file) or os.path.getsize(video_file) < 10000:
        raise RuntimeError(f"Refusing to upload incomplete/missing video file: {video_file}")

    clean_title = truncate_at_word(video_spec["title"], 100)
    full_description = build_full_youtube_description(video_spec, sources)
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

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
                    print("   🖼️ Custom thumbnail set successfully!")
                except Exception as e:
                    print(f"   ⚠️ Thumbnail upload note: {e}")

            return video_id

        except Exception as e:
            err_str = str(e)
            if "uploadLimitExceeded" in err_str or "429" in err_str or "quotaExceeded" in err_str:
                print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Video saved locally without failing workflow.")
                return None
            print(f"⚠️ YouTube upload attempt {attempt + 1} failed: {e}")
            if attempt == 0:
                time.sleep(3)
    return None


# ==============================================================================
# MAIN EXECUTION
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING ANIMATED EDUCATIONAL STORYTELLING PIPELINE (v4)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_story_topic(history_file)
    raw_pkg = generate_dual_story_package(topic_item, local_history)
    pkg = verify_story_package(raw_pkg)
    sources = pkg.get("fact_check_sources", [])

    # 1. 16:9 Animated Long Story (3-5 min)
    long_spec = pkg["long_video"]
    long_thumb = generate_story_thumbnail(
        hook_text=long_spec.get("thumb_hook", "HOW AI REASONS"),
        badge_text=long_spec.get("thumb_badge", "ANIMATED AI STORY"),
        scene_prompt=long_spec["scenes"][0].get("animation_prompt", ""),
        char_key=long_spec["scenes"][0].get("character", "nova"),
        is_short=False,
        output_file="animated_long_thumb.png",
    )
    long_file = render_story_video(long_spec, is_short=False, output_file="animated_long_video.mp4")
    long_id = upload_to_youtube(long_spec, sources, long_file, thumbnail_file=long_thumb)

    # 2. 9:16 Animated Short (90-120s)
    short_spec = pkg["short_video"]
    short_thumb = generate_story_thumbnail(
        hook_text=short_spec.get("thumb_hook", "HOW AI WORKS"),
        badge_text=short_spec.get("thumb_badge", "ANIMATED #SHORTS"),
        scene_prompt=short_spec["scenes"][0].get("animation_prompt", ""),
        char_key=short_spec["scenes"][0].get("character", "byte"),
        is_short=True,
        output_file="animated_short_thumb.png",
    )
    short_file = render_story_video(short_spec, is_short=True, output_file="animated_ai_short.mp4")
    short_id = upload_to_youtube(short_spec, sources, short_file, thumbnail_file=short_thumb)

    log_entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "topic": pkg.get("topic"),
        "concept": pkg.get("concept"),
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
        if pkg.get("concept"):
            local_history["concepts"].append(pkg["concept"])
        if pkg.get("analogy"):
            local_history["analogies"].append(pkg["analogy"])
        local_history["styles"].append(pkg.get("selected_style", ""))
        local_history["entries"].append(log_entry)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated publication history log.")

    print("======================================================================")
    print("✅ ANIMATED EDUCATIONAL STORYTELLING PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
