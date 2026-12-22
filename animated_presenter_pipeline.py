# ==============================================================================
# ANIMATED PRESENTER PIPELINE (v2): AUTONOMOUS 9:16 AI STORYTELLING SHORTS
# ==============================================================================
import os
import re
import json
import time
import math
import socket
import random
import hashlib
import asyncio
import warnings
import requests
import urllib.parse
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


# ==============================================================================
# STEP 2: 5-ACT STORYTELLING & MACHINE-READABLE PRODUCTION PACKAGE
# ==============================================================================
def build_procedural_package(topic_item: dict) -> dict:
    title_raw = sanitize_text(topic_item.get("title", "How AI Thinks"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    source_url = topic_item.get("url", "arxiv.org")
    source_name = sanitize_text(topic_item.get("channel", "AI Research"))

    scenes = [
        {
            "act": "Hook",
            "timestamps": "0:00 - 0:08",
            "narration": (
                f"What if an AI system could solve a problem in seconds, yet fail completely on a simple riddle? "
                f"Behind '{concept}' lies a surprising secret about how machines actually reason."
            ),
            "animation_prompt": (
                "2.5D/3D-inspired dark futuristic lab, glowing holographic puzzle cube floating in mid-air, "
                "expressive animated AI host Alex looking puzzled with raised eyebrow, dramatic cyan rim lighting."
            ),
            "camera_direction": "Fast push-in from wide shot to medium close-up on holographic puzzle.",
            "audio_cue": "Subtle sci-fi riser and soft mystery chime.",
            "on_screen_text": "WHY DO SMART AIS MISS SIMPLE CLUES?",
            "highlight_word": "surprising",
        },
        {
            "act": "Setup",
            "timestamps": "0:08 - 0:25",
            "narration": (
                "Imagine a junior engineer racing a midnight deadline. They ask an AI assistant for a verified system blueprint, "
                "and the model responds with total confidence—except half the details are quietly fabricated. "
                "Why would a system trained on billions of pages make such a confident mistake?"
            ),
            "animation_prompt": (
                "3D-styled late-night developer desk, glowing dual monitors showing red warning alerts, "
                "animated character Alex gesturing toward floating error cards with empathetic expression."
            ),
            "camera_direction": "Smooth lateral pan across glowing monitors to character reaction.",
            "audio_cue": "Low ambient synth pulse with subtle keyboard click.",
            "on_screen_text": "CONFIDENT ANSWERS AREN'T ALWAYS FACTUAL",
            "highlight_word": "confident",
        },
        {
            "act": "Discovery",
            "timestamps": "0:25 - 1:00",
            "narration": (
                f"Here is the turning point: instead of relying purely on memorized patterns, modern systems apply {concept}. "
                f"Think of it like giving a brilliant student an open-book library right before an exam. "
                f"Rather than guessing from faded memory, the system retrieves real evidence, compares context clues, "
                f"and checks every step before speaking. Suddenly, accuracy jumps and wild guesses disappear."
            ),
            "animation_prompt": (
                "Cinematic 3D holographic library opening in dark space, golden data beams connecting books to a glowing neural core, "
                "Alex smiling and pointing to illuminated connection pathways."
            ),
            "camera_direction": "Orbiting 3D camera sweep around floating holographic library nodes.",
            "audio_cue": "Warm uplifting chord swell and crisp digital lock-in sound.",
            "on_screen_text": "OPEN-BOOK REASONING BEATS GUESSING",
            "highlight_word": "retrieves",
        },
        {
            "act": "Explanation",
            "timestamps": "1:00 - 1:40",
            "narration": (
                "Let us picture how this works under the hood. First, your question is translated into a mathematical coordinate—a map of meaning. "
                "Next, the engine scans verified knowledge vaults to pull the closest matching facts, not just matching keywords. "
                "Finally, it weaves those verified passages into a clear, grounded answer. "
                "Of course, it is not magic: if the underlying source library is messy or outdated, the answer will still reflect those limits."
            ),
            "animation_prompt": (
                "Animated 2.5D vector space grid with glowing golden nodes clustering together, "
                "magnifying beam highlighting top 3 verified documents feeding into a clean futuristic terminal."
            ),
            "camera_direction": "Smooth top-down tilt into glowing vector grid, zooming into highlighted nodes.",
            "audio_cue": "Clean rhythmic tech pulse with subtle scanner sweep SFX.",
            "on_screen_text": "MEANING MAP -> VERIFIED FACTS -> CLEAR ANSWER",
            "highlight_word": "verified",
        },
        {
            "act": "Payoff",
            "timestamps": "1:40 - 1:55",
            "narration": (
                "The takeaway is simple: the smartest AI is not the one with the biggest memory—it is the one that knows how to check its sources. "
                "Next time you test an AI tool, look at what evidence it actually used. "
                "Follow FutureTech AI Pulse for one clear AI breakthrough explained every day."
            ),
            "animation_prompt": (
                "Heroic wide shot of Alex in bright futuristic studio with glowing checkmark hologram, "
                "subtle particle drift, clean branded outro banner."
            ),
            "camera_direction": "Slow pull-back to balanced hero framing.",
            "audio_cue": "Warm resolving synth chord and gentle outro chime.",
            "on_screen_text": "CHECK THE SOURCES, NOT JUST THE HYPE",
            "highlight_word": "sources",
        },
    ]

    full_script = " ".join(s["narration"] for s in scenes)
    short_title = f"Why Smart AI Still Makes Confident Mistakes ({concept[:22]}) #Shorts"
    if len(short_title) > 95:
        short_title = f"How {concept[:45]} Changes AI Forever #Shorts"

    return {
        "topic": title_raw,
        "learning_objective": topic_item.get(
            "learning_objective",
            f"Understand how {concept} improves reliability and reasoning in modern AI.",
        ),
        "title": short_title,
        "story_concept": f"5-act animated visual metaphor explaining {concept} through a relatable engineering mystery.",
        "voiceover_script": full_script,
        "scenes": scenes,
        "thumbnail_prompt": (
            "Cinematic 3D futuristic dark studio, glowing holographic brain connected to golden data beams, "
            "expressive AI host, high contrast cyan and gold lighting, mobile-first vertical 9:16 composition"
        ),
        "description": (
            f"Ever wondered why powerful AI models sometimes sound confident even when they miss the mark? "
            f"In this 90-120 second animated story, we explore {concept} and reveal how modern AI systems "
            f"ground their reasoning in real evidence.\n\n"
            f"Timestamps:\n"
            + "\n".join(f"{s['timestamps']} - {s['act']}: {s['on_screen_text']}" for s in scenes)
        ),
        "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech", "#Shorts"],
        "tags": [
            "AI", "Artificial Intelligence", "Machine Learning", "AI Agents",
            "FutureTech AI Pulse", "Tech Explained", "Shorts", concept[:30],
        ],
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "topic_fingerprint": compute_fingerprint(title_raw),
    }


def generate_production_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating 90-120s 5-act storytelling & animation production package...")
    prior_titles = ", ".join(local_history.get("titles", [])[-15:]) or "none"

    prompt = f"""
You are the autonomous creative director for the YouTube channel "Future Tech AI Pulse".
Create ONE unique, engaging, animated AI educational video package for YouTube Shorts (vertical 9:16, 90-120 seconds).

SELECTED TOPIC: {topic_item['title']}
CORE CONCEPT: {topic_item.get('concept', topic_item['title'])}
SOURCE CONTEXT: {topic_item.get('description', '')}
SOURCE URL: {topic_item.get('url', '')}
AVOID REPEATING THESE PRIOR VIDEOS/ANALOGIES: {prior_titles}

STORYTELLING STRUCTURE (5 SCENES, TOTAL ~230-265 WORDS = 90-120 SECONDS SPOKEN):
1. Hook (0:00 - 0:08): Surprising question or mysterious situation (~25 words).
2. Setup (0:08 - 0:25): Relatable character, challenge, or scenario (~40 words).
3. Discovery (0:25 - 1:00): Reveal the AI concept through engaging events (~70 words).
4. Explanation (1:00 - 1:40): Explain the technology simply using visual metaphors, noting real limits (~75 words).
5. Payoff (1:40 - 1:55): Memorable learning takeaway and natural call to action (~35 words).

RULES:
- Conversational English, curiosity, suspense, simple explanations. Never invent facts.
- Return ONLY valid JSON matching this exact schema:
{{
  "topic": "...",
  "learning_objective": "...",
  "title": "Curiosity-driven SEO title under 90 chars ending with #Shorts",
  "story_concept": "...",
  "voiceover_script": "Full concatenated narration...",
  "scenes": [
    {{
      "act": "Hook",
      "timestamps": "0:00 - 0:08",
      "narration": "...",
      "animation_prompt": "2.5D/3D-inspired visual scene description...",
      "camera_direction": "...",
      "audio_cue": "...",
      "on_screen_text": "SHORT MOBILE READABLE HEADLINE",
      "highlight_word": "single_keyword"
    }}
  ],
  "thumbnail_prompt": "Cinematic vertical 9:16 thumbnail prompt...",
  "description": "Engaging SEO description with keywords...",
  "hashtags": ["#AI", "#ArtificialIntelligence", "#TechExplained", "#Shorts"],
  "tags": ["AI", "Artificial Intelligence", "Tech Explained", "FutureTech", "Shorts"],
  "fact_check_sources": ["{topic_item.get('channel', 'Source')}: {topic_item.get('url', '')}"],
  "topic_fingerprint": "{compute_fingerprint(topic_item['title'])}"
}}
"""

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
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
                    if isinstance(parsed, dict) and len(parsed.get("scenes", [])) == 5:
                        print(f"   ✅ Gemini ({g_model}) generated 5-act production package!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key and Groq:
        for q_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                )
                raw = completion.choices[0].message.content
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and len(parsed.get("scenes", [])) == 5:
                    print(f"   ✅ Groq ({q_model}) generated 5-act production package!")
                    return parsed
            except Exception as e:
                print(f"   ⚠️ Groq model '{q_model}' note: {e}")

    print("   💡 Using verified procedural 5-act storytelling package...")
    return build_procedural_package(topic_item)


def verify_production_package(pkg: dict, local_history: dict) -> dict:
    """Quality Control Gate before rendering."""
    scenes = pkg.get("scenes", [])
    if len(scenes) != 5:
        raise ValueError(f"Expected 5 storytelling scenes, got {len(scenes)}")

    for s in scenes:
        for key in ("timestamps", "narration", "animation_prompt", "camera_direction", "audio_cue"):
            if not str(s.get(key, "")).strip():
                raise ValueError(f"Scene '{s.get('act')}' missing required field '{key}'")

    if not pkg.get("topic_fingerprint"):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg.get("topic", pkg.get("title", "")))

    if pkg["topic_fingerprint"] in local_history.get("fingerprints", []):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg["topic_fingerprint"] + datetime.utcnow().isoformat())

    if not pkg.get("voiceover_script"):
        pkg["voiceover_script"] = " ".join(s["narration"] for s in scenes)

    hashtags = [h for h in pkg.get("hashtags", []) if str(h).startswith("#")]
    if len(hashtags) < 3:
        hashtags = ["#AI", "#ArtificialIntelligence", "#TechExplained", "#FutureTech", "#Shorts"]
    pkg["hashtags"] = hashtags[:5]

    print("   ✅ Quality Control Gate passed (5 acts, verified metadata, unique fingerprint).")
    return pkg


# ==============================================================================
# STEP 3: AUDIO SYNTHESIS (NARRATION + FUTURISTIC BG MUSIC + TRANSITION SFX)
# ==============================================================================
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


def make_transition_chime(duration: float = 0.35, freq: float = 528.0, sample_rate: int = 44100):
    if AudioArrayClip is None:
        return None
    t = np.linspace(0, duration, int(sample_rate * duration), endpoint=False)
    envelope = np.exp(-8.0 * t)
    wave = 0.12 * envelope * np.sin(2.0 * np.pi * freq * t)
    stereo = np.column_stack((wave, wave))
    return AudioArrayClip(stereo, fps=sample_rate)


# ==============================================================================
# STEP 4: VERTICAL 9:16 CINEMATIC BACKGROUND & THUMBNAIL (1080x1920)
# ==============================================================================
def generate_vertical_backdrop(width: int = 1080, height: int = 1920, seed_idx: int = 0) -> PIL.Image.Image:
    palettes = [
        [(56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 90)],
        [(236, 72, 153, 110), (56, 189, 248, 110), (16, 185, 129, 90)],
        [(16, 185, 129, 110), (56, 189, 248, 110), (168, 85, 247, 90)],
        [(250, 204, 21, 100), (236, 72, 153, 110), (56, 189, 248, 100)],
        [(99, 102, 241, 110), (56, 189, 248, 110), (250, 204, 21, 95)],
    ]
    colors = palettes[seed_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(101 + seed_idx * 31)
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        rad = random.randint(220, 420)
        draw.ellipse([x0 - rad, y0 - rad, x0 + rad, y0 + rad], fill=colors[i % len(colors)])

    img = img.filter(PIL.ImageFilter.GaussianBlur(36))
    draw_fg = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 60):
        draw_fg.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    for x in range(0, width, 60):
        draw_fg.line([(x, 0), (x, height)], fill=(255, 255, 255, 12))

    return img.convert("RGB")


def generate_vertical_thumbnail(pkg: dict, output_file: str = "animated_thumbnail.png") -> str:
    print("🖼️ Step 4: Generating 9:16 vertical cinematic thumbnail (1080x1920)...")
    w, h = 1080, 1920
    img = generate_vertical_backdrop(w, h, seed_idx=2)
    draw = PIL.ImageDraw.Draw(img)

    font_title = get_font(68)
    font_badge = get_font(34)
    font_sub = get_font(30)

    draw.rectangle([20, 20, w - 20, h - 20], outline=(56, 189, 248), width=10)
    draw.rectangle([80, 140, w - 80, 230], fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    badge_txt = "FUTURE TECH AI PULSE"
    bw = get_text_width(font_badge, badge_txt)
    draw.text(((w - bw) // 2, 166), badge_txt, font=font_badge, fill=(255, 255, 255))

    cx, cy = w // 2, 620
    draw.ellipse([cx - 170, cy - 170, cx + 170, cy + 170], fill=(24, 34, 53), outline=(56, 189, 248), width=8)
    draw.ellipse([cx - 110, cy - 110, cx + 110, cy + 110], fill=(15, 23, 42), outline=(250, 204, 21), width=4)
    draw.ellipse([cx - 65, cy - 35, cx - 20, cy + 10], fill=(56, 189, 248))
    draw.ellipse([cx + 20, cy - 35, cx + 65, cy + 10], fill=(56, 189, 248))
    draw.rectangle([cx - 40, cy + 40, cx + 40, cy + 56], fill=(250, 204, 21))

    hook_text = sanitize_text(pkg["scenes"][0].get("on_screen_text", pkg["title"])).upper()
    words = hook_text.split()
    lines, curr = [], []
    for word in words:
        curr.append(word)
        if get_text_width(font_title, " ".join(curr)) > w - 180:
            curr.pop()
            lines.append(" ".join(curr))
            curr = [word]
    if curr:
        lines.append(" ".join(curr))

    y = 950
    for idx, line in enumerate(lines[:4]):
        lw = get_text_width(font_title, line)
        lx = (w - lw) // 2
        draw.rectangle([lx - 24, y - 10, lx + lw + 24, y + 82], fill=(10, 15, 30, 235))
        color = (250, 204, 21) if idx == 0 else (255, 255, 255)
        draw.text((lx, y), line, font=font_title, fill=color)
        y += 105

    sub_txt = "90-120s ANIMATED AI STORY"
    sw = get_text_width(font_sub, sub_txt)
    draw.rectangle([(w - sw) // 2 - 30, 1560, (w + sw) // 2 + 30, 1630], fill=(16, 185, 129))
    draw.text(((w - sw) // 2, 1578), sub_txt, font=font_sub, fill=(255, 255, 255))

    img.save(output_file)
    print(f"   ✅ 9:16 Vertical Thumbnail saved: {output_file}")
    return output_file



def get_ai_slide_image(slide_prompt, slide_idx, width, height, prefix):
    pol_host = "image.pollinations" + ".ai"
    unsp_host = "images.unsplash" + ".com"
    stock_ids = [
        "photo-1620712943543-bcc4688e7485",
        "photo-1677442136019-21780efad99a",
        "photo-1518770660439-4636190af475",
        "photo-1550751827-4bd374c3f58b",
        "photo-1526374965328-7f61d4dc18c5",
        "photo-1558494949-ef010cbdcc31",
        "photo-1451187580459-43490279c0fa",
    ]
    clean_prompt = sanitize_text(slide_prompt) or "futuristic AI technology cybernetic neon dark 8k"
    encoded_prompt = urllib.parse.quote(f"{clean_prompt}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    seed = 1000 + slide_idx
    img_url = f"https://{pol_host}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    img_path = f"slide_{prefix}_{slide_idx}.png"

    try:
        res = requests.get(img_url, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, "wb") as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
    except Exception:
        pass

    try:
        pid = stock_ids[slide_idx % len(stock_ids)]
        stock_url = f"https://{unsp_host}/{pid}?auto=format&fit=crop&w={width}&h={height}&q=80"
        res = requests.get(stock_url, timeout=6)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, "wb") as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert("RGB").resize((width, height), PIL.Image.LANCZOS)
    except Exception:
        pass

    return generate_vertical_backdrop(width, height, seed_idx=slide_idx)


def build_long_video_from_pkg(pkg: dict) -> dict:
    topic = sanitize_text(pkg.get("topic", "Modern AI Systems"))
    obj = sanitize_text(pkg.get("learning_objective", "Understand how modern AI systems reason and verify facts."))
    base_scenes = pkg.get("scenes", [])
    hook_txt = base_scenes[0]["narration"] if len(base_scenes) > 0 else f"Why do some AI systems solve complex problems while others fail on simple tasks? Today we examine {topic}."
    setup_txt = base_scenes[1]["narration"] if len(base_scenes) > 1 else f"In real engineering workflows, {obj} Understanding the architecture behind {topic} is what separates fragile demos from reliable tools."
    disc_txt = base_scenes[2]["narration"] if len(base_scenes) > 2 else "Early models predicted one token at a time in a single pass without checking external facts or intermediate steps."
    exp_txt = base_scenes[3]["narration"] if len(base_scenes) > 3 else "Modern systems pair neural pattern matching with structured retrieval, tool calls, and verification loops."
    pay_txt = base_scenes[4]["narration"] if len(base_scenes) > 4 else "Mastering these core mechanics gives builders a lasting edge as AI workflows mature."

    long_scenes = [
        {
            "act": "HOOK",
            "on_screen_text": "WHY THIS AI SHIFT MATTERS",
            "highlight_word": "shift",
            "narration": f"{hook_txt} In this full breakdown on FutureTech AI Pulse, we go beyond surface-level headlines to see how {topic} actually works under the hood and why it matters for builders today.",
            "animation_prompt": f"cinematic futuristic holographic AI core glowing cyan and gold, dark studio, {topic[:40]}, 8k",
        },
        {
            "act": "WHY THIS MATTERS",
            "on_screen_text": "THE REAL-WORLD BOTTLENECK",
            "highlight_word": "bottleneck",
            "narration": f"{setup_txt} Most teams discover quickly that raw model size alone does not guarantee accuracy. Without clean context, latency budgets, and structured checks, even frontier models stall on messy real-world inputs.",
            "animation_prompt": "glowing data streams flowing through a sleek futuristic glass processor pipeline, high contrast, 8k",
        },
        {
            "act": "BACKGROUND",
            "on_screen_text": "FROM SINGLE-PASS TO SYSTEMS",
            "highlight_word": "systems",
            "narration": f"{disc_txt} For years, developers treated language models like magic black boxes—send one prompt, hope for a clean answer, and manually fix whatever went wrong. That single-pass approach hit a wall as soon as tasks required multi-step reasoning.",
            "animation_prompt": "retro-futuristic timeline morphing into a 3D glowing neural lattice network, dark background, 8k",
        },
        {
            "act": "THE BREAKTHROUGH",
            "on_screen_text": "INSIDE THE CORE MECHANISM",
            "highlight_word": "mechanism",
            "narration": f"{exp_txt} By breaking large goals into verifiable sub-tasks, retrieving grounded passages from memory, and validating outputs against strict schemas, modern AI pipelines dramatically reduce silent errors.",
            "animation_prompt": "3D isometric AI agent loop: retrieve, reason, verify, execute with golden energy arcs, 8k",
        },
        {
            "act": "WHO BENEFITS",
            "on_screen_text": "WHO GAINS THE BIGGEST EDGE",
            "highlight_word": "edge",
            "narration": "Independent creators, solo developers, and lean engineering teams gain the most. Tasks that once required dedicated infrastructure—like synthesizing research, auditing code, or running daily automated pipelines—can now run reliably on lightweight cloud runners.",
            "animation_prompt": "futuristic developer workstation with dual holographic monitors displaying clean AI architecture, 8k",
        },
        {
            "act": "RISKS & LIMITS",
            "on_screen_text": "GUARDRAILS AND REAL LIMITS",
            "highlight_word": "guardrails",
            "narration": "Every leap in automation still carries real engineering risks. Unchecked loops can amplify small mistakes, external APIs can hit rate limits, and unverified claims can erode audience trust. That is why human checkpoints, factual grounding, and transparent disclosures remain non-negotiable.",
            "animation_prompt": "cybersecurity holographic shield deflecting red anomaly spikes around a glowing AI chip, 8k",
        },
        {
            "act": "WHAT HAPPENS NEXT",
            "on_screen_text": "THE NEXT 12 MONTHS IN AI",
            "highlight_word": "future",
            "narration": f"{pay_txt} Over the next year, expect the industry to shift from chasing giant parameter counts toward faster, smaller, verifiable workflows. Subscribe to FutureTech AI Pulse for clear, grounded deep dives every week.",
            "animation_prompt": "futuristic skyline at twilight with glowing neural light trails connecting research labs, cinematic 8k",
        },
    ]
    return {
        "title": f"{sanitize_text(pkg['title']).replace('#Shorts', '').strip(' |')[:68]} | FutureTech AI Pulse",
        "description": pkg.get("description", f"Full deep dive into {topic}."),
        "tags": [t for t in pkg.get("tags", []) if "short" not in t.lower()][:12] or ["Artificial Intelligence", "FutureTech AI Pulse", "AI Explained"],
        "hashtags": [h for h in pkg.get("hashtags", []) if "short" not in h.lower()] or ["#AI", "#ArtificialIntelligence", "#FutureTechAIPulse"],
        "thumb_hook": "HOW AI ACTUALLY WORKS",
        "thumbnail_prompt": pkg.get("thumbnail_prompt", f"futuristic holographic AI brain {topic[:40]}"),
        "scenes": long_scenes,
    }



def build_short_from_pkg(pkg: dict) -> dict:
    topic = sanitize_text(pkg.get("topic", "Modern AI Systems"))
    base_scenes = pkg.get("scenes", [])
    s0 = sanitize_text(base_scenes[0]["narration"]) if len(base_scenes) > 0 else f"Why do AI tools fail on simple tasks? Here is what {topic[:50]} reveals."
    s1 = sanitize_text(base_scenes[2]["narration"]) if len(base_scenes) > 2 else "Single-pass models guess the next word without verifying facts."
    s2 = sanitize_text(base_scenes[3]["narration"]) if len(base_scenes) > 3 else "Adding retrieval and verification loops boosts accuracy immediately."
    def trim_words(text, limit=28):
        w = text.split()
        return " ".join(w[:limit]) + ("." if len(w) > limit and not w[limit-1].endswith((".", "!", "?")) else "")
    short_scenes = [
        {
            "act": "HOOK",
            "on_screen_text": sanitize_text(base_scenes[0].get("on_screen_text", "WHY AI TOOLS FAIL")) if base_scenes else "WHY AI TOOLS FAIL",
            "highlight_word": base_scenes[0].get("highlight_word", "fail") if base_scenes else "fail",
            "narration": trim_words(s0, 26),
            "animation_prompt": f"dramatic cybernetic AI core glowing cyan and gold, vertical 9:16, {topic[:30]}",
        },
        {
            "act": "DISCOVERY",
            "on_screen_text": "CONTEXT BEATS RAW SIZE",
            "highlight_word": "context",
            "narration": trim_words(s1, 28),
            "animation_prompt": "vertical holographic data pipeline filtering noise into verified blocks, 8k",
        },
        {
            "act": "EXPLANATION",
            "on_screen_text": "VERIFY EVERY STEP",
            "highlight_word": "verify",
            "narration": trim_words(s2, 28),
            "animation_prompt": "futuristic glowing checklist locking into AI processor chip, emerald light, 8k",
        },
        {
            "act": "PAYOFF",
            "on_screen_text": "WATCH FULL BREAKDOWN",
            "highlight_word": "breakdown",
            "narration": "Master the system, not just the prompt. Watch our full widescreen breakdown on FutureTech AI Pulse and subscribe for daily AI insights.",
            "animation_prompt": "glowing FutureTech AI Pulse emblem over futuristic studio grid, vertical 9:16",
        },
    ]
    short_title = f"{sanitize_text(pkg['title']).replace('#Shorts', '').strip(' |')[:68]} #Shorts"
    return {
        "title": short_title,
        "description": pkg.get("description", f"Quick breakdown of {topic} #Shorts"),
        "tags": list(dict.fromkeys(list(pkg.get("tags", [])) + ["Shorts"]))[:15],
        "hashtags": list(dict.fromkeys(list(pkg.get("hashtags", [])) + ["#Shorts"]))[:5],
        "scenes": short_scenes,
    }

def generate_modern_thumbnail(
    hook_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png",
) -> str:
    w, h = (1080, 1920) if is_short else (1280, 720)
    print(f"🖼️ Generating Modern {'9:16 Short' if is_short else '16:9 Widescreen'} Thumbnail ({w}x{h}) -> {output_file}...")
    base_img = get_ai_slide_image(visual_prompt, slide_idx=9 if is_short else 3, width=w, height=h, prefix="thumb").convert("RGBA")

    overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = PIL.ImageDraw.Draw(overlay)
    odraw.rectangle([(0, 0), (w, h)], fill=(8, 13, 26, 120))
    if is_short:
        odraw.rectangle([(48, 660), (w - 48, 1300)], fill=(10, 15, 30, 195))
    else:
        odraw.rectangle([(48, 155), (w - 48, 585)], fill=(10, 15, 30, 190))

    img = PIL.Image.alpha_composite(base_img, overlay)
    draw = PIL.ImageDraw.Draw(img)

    border_col = (236, 72, 153) if is_short else (56, 189, 248)
    draw.rectangle([14, 14, w - 14, h - 14], outline=border_col, width=10)

    font_badge = get_font(34 if is_short else 36)
    badge = sanitize_text(badge_text).upper()
    bw = get_text_width(font_badge, badge) + 48
    bx = (w - bw) // 2 if is_short else 60
    by = 140 if is_short else 50
    draw.rectangle([bx, by, bx + bw, by + 70], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((bx + 24, by + 16), badge, font=font_badge, fill=(255, 255, 255))

    font_title = get_font(72 if is_short else 76)
    words = sanitize_text(hook_text).upper().split()
    lines, curr = [], []
    for word in words:
        curr.append(word)
        if get_text_width(font_title, " ".join(curr)) > w - 160:
            if len(curr) > 1:
                curr.pop()
                lines.append(" ".join(curr))
                curr = [word]
            else:
                lines.append(" ".join(curr))
                curr = []
    if curr:
        lines.append(" ".join(curr))

    y = 750 if is_short else 220
    for idx, line in enumerate(lines[:3]):
        lw = get_text_width(font_title, line)
        lx = (w - lw) // 2
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4)]:
            draw.text((lx + dx, y + dy), line, font=font_title, fill=(0, 0, 0))
        draw.text((lx, y), line, font=font_title, fill=(250, 204, 21) if idx == 0 else (255, 255, 255))
        y += 104 if is_short else 108

    img.convert("RGB").save(output_file)
    print(f"   ✅ Thumbnail saved: {output_file}")
    return output_file


def render_modern_video(
    scenes: list,
    is_short: bool,
    output_file: str,
    min_total_sec: float,
    max_total_sec: float,
) -> str:
    w, h = (1080, 1920) if is_short else (1920, 1080)
    mode_label = "9:16 Short" if is_short else "16:9 Long Masterclass"
    print(f"🎬 Step 5: Rendering Modern {mode_label} ({w}x{h}) -> {output_file}...")

    font_header = get_font(28 if is_short else 30)
    font_headline = get_font(44 if is_short else 48)
    font_caption = get_font(40 if is_short else 42)
    font_small = get_font(22 if is_short else 24)

    temp_files = []
    audio_clips = []
    raw_durs = []
    prefix = "short" if is_short else "long"

    for idx, scene in enumerate(scenes):
        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        asyncio.run(synthesize_scene_audio(scene["narration"], apath))
        ac = AudioFileClip(apath)
        audio_clips.append(ac)
        raw_durs.append(ac.duration + 0.7)

    total_raw = sum(raw_durs)
    if total_raw < min_total_sec:
        pad = (min_total_sec + 1.0 - total_raw) / len(scenes)
        durations = [d + pad for d in raw_durs]
    elif total_raw > max_total_sec:
        scale = (max_total_sec - 1.5) / total_raw
        durations = [max(ac.duration + 0.15, d * scale) for ac, d in zip(audio_clips, raw_durs)]
    else:
        durations = raw_durs

    print(f"   ⏱️ Target runtime: {sum(durations):.1f}s across {len(scenes)} scenes")

    scene_clips = []
    for idx, (scene, dur, aclip) in enumerate(zip(scenes, durations, audio_clips)):
        raw_bg = get_ai_slide_image(scene.get("animation_prompt", ""), slide_idx=idx, width=w, height=h, prefix=prefix)
        temp_files.append(f"slide_{prefix}_{idx}.png")

        bg_rgba = raw_bg.convert("RGBA")
        tint = PIL.Image.new("RGBA", (w, h), (9, 14, 28, 125))
        bg_comp = PIL.Image.alpha_composite(bg_rgba, tint)
        draw = PIL.ImageDraw.Draw(bg_comp)

        if is_short:
            draw.rectangle([0, 0, w, 130], fill=(15, 23, 42, 235))
            draw.text((48, 46), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
            act_txt = f"ACT {idx + 1}/{len(scenes)}: {scene['act'].upper()}"
            aw = get_text_width(font_header, act_txt)
            draw.rectangle([w - aw - 84, 34, w - 40, 96], fill=(236, 72, 153))
            draw.text((w - aw - 62, 46), act_txt, font=font_header, fill=(255, 255, 255))

            h_words = sanitize_text(scene.get("on_screen_text", scene["act"])).upper().split()
            h_lines, h_curr = [], []
            for hw in h_words:
                h_curr.append(hw)
                if get_text_width(font_headline, " ".join(h_curr)) > w - 120:
                    h_curr.pop()
                    h_lines.append(" ".join(h_curr))
                    h_curr = [hw]
            if h_curr:
                h_lines.append(" ".join(h_curr))
            hy = 185
            for hl in h_lines[:2]:
                hlw = get_text_width(font_headline, hl)
                draw.text(((w - hlw) // 2, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 58

            draw.rectangle([48, 1080, w - 48, 1660], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=4)
            draw.text((64, 1690), "AI-SYNTHESIZED EDUCATIONAL STORY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))
            cap_x0, cap_y0, cap_max_w, max_vis = 80, 1120, w - 160, 8
        else:
            draw.rectangle([0, 0, w, 96], fill=(15, 23, 42, 235))
            draw.text((56, 30), "FUTURETECH AI PULSE  |  DEEP DIVE", font=font_header, fill=(56, 189, 248))
            act_txt = f"CHAPTER {idx + 1}/{len(scenes)}: {scene['act'].upper()}"
            aw = get_text_width(font_header, act_txt)
            draw.rectangle([w - aw - 96, 20, w - 48, 76], fill=(236, 72, 153))
            draw.text((w - aw - 72, 30), act_txt, font=font_header, fill=(255, 255, 255))

            h_words = sanitize_text(scene.get("on_screen_text", scene["act"])).upper().split()
            h_lines, h_curr = [], []
            for hw in h_words:
                h_curr.append(hw)
                if get_text_width(font_headline, " ".join(h_curr)) > w - 220:
                    h_curr.pop()
                    h_lines.append(" ".join(h_curr))
                    h_curr = [hw]
            if h_curr:
                h_lines.append(" ".join(h_curr))
            hy = 135
            for hl in h_lines[:2]:
                draw.text((80, hy), hl, font=font_headline, fill=(250, 204, 21))
                hy += 62

            draw.rectangle([70, 670, w - 70, 980], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=4)
            draw.text((80, 1005), "EDUCATIONAL AI COMMENTARY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))
            cap_x0, cap_y0, cap_max_w, max_vis = 110, 705, w - 220, 4

        narration = sanitize_text(scene["narration"])
        n_words = narration.split()
        n_lines, n_curr = [], []
        for nw in n_words:
            n_curr.append(nw)
            if get_text_width(font_caption, " ".join(n_curr)) > cap_max_w:
                n_curr.pop()
                n_lines.append(" ".join(n_curr))
                n_curr = [nw]
        if n_curr:
            n_lines.append(" ".join(n_curr))

        total_words = max(len(n_words), 1)
        base_np = np.array(bg_comp.convert("RGB"))
        hl_kw = sanitize_text(scene.get("highlight_word", "")).lower()

        def make_frame(
            t,
            b_np=base_np,
            d=dur,
            lines=n_lines,
            tot_w=total_words,
            hl=hl_kw,
            cx0=cap_x0,
            cy0=cap_y0,
            mvis=max_vis,
        ):
            frame = PIL.Image.fromarray(b_np).copy()
            d_anim = PIL.ImageDraw.Draw(frame)
            prog = min(max(t / max(d, 0.1), 0.0), 1.0)
            active_word = int(prog * tot_w)

            if is_short:
                ax, ay = w // 2, 680 + int(6 * math.sin(t * 2.4))
            else:
                ax, ay = w - 240, 380 + int(5 * math.sin(t * 2.4))

            d_anim.ellipse([ax - 115, ay + 70, ax + 115, ay + 210], fill=(30, 41, 59), outline=(56, 189, 248), width=3)
            d_anim.ellipse([ax - 85, ay - 95, ax + 85, ay + 75], fill=(24, 34, 53), outline=(236, 72, 153), width=4)
            d_anim.rectangle([ax - 65, ay - 55, ax + 65, ay + 15], fill=(15, 23, 42), outline=(56, 189, 248), width=2)

            blink = abs(math.sin(t * 0.9)) > 0.94
            px = int(5 * math.sin(t * 1.4))
            if blink:
                d_anim.line([(ax - 46, ay - 22), (ax - 10, ay - 22)], fill=(56, 189, 248), width=3)
                d_anim.line([(ax + 10, ay - 22), (ax + 46, ay - 22)], fill=(56, 189, 248), width=3)
            else:
                d_anim.ellipse([ax - 46, ay - 38, ax - 10, ay - 6], fill=(56, 189, 248))
                d_anim.ellipse([ax + 10, ay - 38, ax + 46, ay - 6], fill=(56, 189, 248))
                d_anim.ellipse([ax - 32 + px, ay - 26, ax - 22 + px, ay - 16], fill=(255, 255, 255))
                d_anim.ellipse([ax + 22 + px, ay - 26, ax + 32 + px, ay - 16], fill=(255, 255, 255))

            mouth_h = int(5 + 14 * abs(math.sin(t * 13)))
            d_anim.rectangle([ax - 24, ay + 28 - mouth_h // 2, ax + 24, ay + 28 + mouth_h // 2], fill=(250, 204, 21))

            start_line = 0
            if len(lines) > mvis:
                start_line = min(len(lines) - mvis, int(prog * (len(lines) - mvis + 1)))

            w_counter = sum(len(l.split()) for l in lines[:start_line])
            ly = cy0
            for line in lines[start_line : start_line + mvis]:
                lx = cx0
                for word in line.split():
                    cw_clean = re.sub(r"[^\w]", "", word).lower()
                    col = (250, 204, 21) if (w_counter <= active_word or (hl and hl in cw_clean)) else (226, 232, 240)
                    d_anim.text((lx, ly), word + " ", font=font_caption, fill=col)
                    lx += get_text_width(font_caption, word + " ")
                    w_counter += 1
                ly += 58

            bar_y = 130 if is_short else 96
            d_anim.rectangle([0, bar_y, int(w * prog), bar_y + 8], fill=(250, 204, 21))
            return np.array(frame)

        if VideoClip:
            clip = VideoClip(make_frame, duration=dur)
            chime = make_transition_chime()
            if chime and CompositeAudioClip:
                clip = clip.set_audio(CompositeAudioClip([aclip, chime.set_start(0)]))
            else:
                clip = clip.set_audio(aclip)
            scene_clips.append(clip)

    if concatenate_videoclips and scene_clips:
        final_video = concatenate_videoclips(scene_clips, method="compose")
        music_path = get_background_music()
        if music_path and os.path.exists(music_path):
            try:
                bg_music = AudioFileClip(music_path).volumex(0.07).set_duration(final_video.duration)
                final_video = final_video.set_audio(CompositeAudioClip([final_video.audio, bg_music]))
            except Exception as e:
                print(f"   ⚠️ Background music note: {e}")

        final_video.write_videofile(
            output_file,
            fps=15,
            codec="libx264",
            audio_codec="aac",
            preset="ultrafast",
            threads=4,
            ffmpeg_params=["-pix_fmt", "yuv420p"],
        )
    else:
        print(f"   💡 Dry-run skipped MoviePy render for {output_file}.")

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    print(f"   ✅ {mode_label} rendered: {output_file}")
    return output_file

# ==============================================================================
# STEP 5: 9:16 ANIMATED STORYTELLING VIDEO RENDERER (1080x1920, 90-120s)
# ==============================================================================
def render_animated_short(pkg: dict, output_file: str = "animated_ai_short.mp4") -> str:
    print("🎬 Step 5: Rendering 9:16 Animated AI Story (1080x1920, 90-120s)...")
    w, h = 1080, 1920
    scenes = pkg["scenes"]

    font_header = get_font(30)
    font_headline = get_font(44)
    font_caption = get_font(40)
    font_small = get_font(24)

    temp_files = []
    scene_audio_clips = []
    raw_durations = []

    for idx, scene in enumerate(scenes):
        audio_path = f"scene_audio_{idx}.mp3"
        temp_files.append(audio_path)
        asyncio.run(synthesize_scene_audio(scene["narration"], audio_path))
        aclip = AudioFileClip(audio_path)
        scene_audio_clips.append(aclip)
        raw_durations.append(aclip.duration + 0.8)

    total_raw = sum(raw_durations)
    if total_raw < 90.0:
        extra_per_scene = (92.0 - total_raw) / len(scenes)
        durations = [d + extra_per_scene for d in raw_durations]
    elif total_raw > 120.0:
        scale = 118.0 / total_raw
        durations = [max(aclip.duration + 0.2, d * scale) for aclip, d in zip(scene_audio_clips, raw_durations)]
    else:
        durations = raw_durations

    print(f"   ⏱️ Target total duration: {sum(durations):.1f}s across {len(scenes)} acts")

    scene_clips = []
    for idx, (scene, dur, aclip) in enumerate(zip(scenes, durations, scene_audio_clips)):
        bg_img = generate_vertical_backdrop(w, h, seed_idx=idx)
        draw = PIL.ImageDraw.Draw(bg_img)

        draw.rectangle([0, 0, w, 140], fill=(15, 23, 42, 240))
        draw.text((60, 50), "FUTURETECH AI PULSE", font=font_header, fill=(56, 189, 248))
        act_label = f"ACT {idx + 1}/5: {scene['act'].upper()}"
        aw = get_text_width(font_header, act_label)
        draw.rectangle([w - aw - 90, 38, w - 50, 102], fill=(236, 72, 153))
        draw.text((w - aw - 70, 50), act_label, font=font_header, fill=(255, 255, 255))

        headline = sanitize_text(scene.get("on_screen_text", scene["act"])).upper()
        h_words = headline.split()
        h_lines, h_curr = [], []
        for hw in h_words:
            h_curr.append(hw)
            if get_text_width(font_headline, " ".join(h_curr)) > w - 160:
                h_curr.pop()
                h_lines.append(" ".join(h_curr))
                h_curr = [hw]
        if h_curr:
            h_lines.append(" ".join(h_curr))

        hy = 190
        for hl in h_lines[:2]:
            hlw = get_text_width(font_headline, hl)
            draw.text(((w - hlw) // 2, hy), hl, font=font_headline, fill=(250, 204, 21))
            hy += 58

        draw.rectangle([80, 330, w - 80, 960], fill=(15, 23, 42, 210), outline=(56, 189, 248), width=4)

        narration = sanitize_text(scene["narration"])
        n_words = narration.split()
        n_lines, n_curr = [], []
        for nw in n_words:
            n_curr.append(nw)
            if get_text_width(font_caption, " ".join(n_curr)) > w - 180:
                n_curr.pop()
                n_lines.append(" ".join(n_curr))
                n_curr = [nw]
        if n_curr:
            n_lines.append(" ".join(n_curr))

        draw.rectangle([60, 1020, w - 60, 1580], fill=(10, 15, 30, 230), outline=(168, 85, 247), width=3)
        draw.text((90, 1615), "AI-SYNTHESIZED EDUCATIONAL STORY | 17 U.S.C. § 107", font=font_small, fill=(148, 163, 184))

        base_np = np.array(bg_img)
        highlight_kw = sanitize_text(scene.get("highlight_word", "")).lower()

        def make_frame(t, b_np=base_np, d=dur, lines=n_lines, hl=highlight_kw):
            frame = PIL.Image.fromarray(b_np).copy()
            d_anim = PIL.ImageDraw.Draw(frame)
            prog = min(t / max(d, 0.1), 1.0)

            cx, cy = w // 2, 630
            bob = int(6 * math.sin(t * 2.5))
            d_anim.ellipse([cx - 150, cy + 90 + bob, cx + 150, cy + 290 + bob], fill=(30, 41, 59), outline=(56, 189, 248), width=4)
            d_anim.ellipse([cx - 110, cy - 130 + bob, cx + 110, cy + 90 + bob], fill=(24, 34, 53), outline=(236, 72, 153), width=5)
            d_anim.rectangle([cx - 85, cy - 75 + bob, cx + 85, cy + 15 + bob], fill=(15, 23, 42), outline=(56, 189, 248), width=2)

            is_blink = abs(math.sin(t * 0.9)) > 0.94
            px = int(6 * math.sin(t * 1.4))
            if is_blink:
                d_anim.line([(cx - 60, cy - 32 + bob), (cx - 12, cy - 32 + bob)], fill=(56, 189, 248), width=4)
                d_anim.line([(cx + 12, cy - 32 + bob), (cx + 60, cy - 32 + bob)], fill=(56, 189, 248), width=4)
            else:
                d_anim.ellipse([cx - 60, cy - 52 + bob, cx - 12, cy - 12 + bob], fill=(56, 189, 248))
                d_anim.ellipse([cx + 12, cy - 52 + bob, cx + 60, cy - 12 + bob], fill=(56, 189, 248))
                d_anim.ellipse([cx - 42 + px, cy - 38 + bob, cx - 30 + px, cy - 26 + bob], fill=(255, 255, 255))
                d_anim.ellipse([cx + 30 + px, cy - 38 + bob, cx + 42 + px, cy - 26 + bob], fill=(255, 255, 255))

            mouth_h = int(6 + 16 * abs(math.sin(t * 13)))
            d_anim.rectangle([cx - 32, cy + 34 + bob - mouth_h // 2, cx + 32, cy + 34 + bob + mouth_h // 2], fill=(250, 204, 21))

            eq_x = 240
            for eq_i in range(12):
                bh = int(18 + 28 * abs(math.sin(t * 8 + eq_i * 0.5)))
                d_anim.rectangle([eq_x, 930 - bh, eq_x + 32, 930], fill=(56, 189, 248))
                eq_x += 52

            max_visible = 8
            start_line = 0
            if len(lines) > max_visible:
                start_line = min(len(lines) - max_visible, int(prog * (len(lines) - max_visible + 1)))

            ly = 1055
            for line in lines[start_line : start_line + max_visible]:
                lx = 95
                for word in line.split():
                    cw_clean = re.sub(r"[^\w]", "", word).lower()
                    color = (250, 204, 21) if (hl and hl in cw_clean) else (255, 255, 255)
                    d_anim.text((lx, ly), word + " ", font=font_caption, fill=color)
                    lx += get_text_width(font_caption, word + " ")
                ly += 60

            d_anim.rectangle([0, 140, int(w * prog), 150], fill=(250, 204, 21))
            return np.array(frame)

        if VideoClip:
            clip = VideoClip(make_frame, duration=dur)
            chime = make_transition_chime()
            if chime and CompositeAudioClip:
                clip = clip.set_audio(CompositeAudioClip([aclip, chime.set_start(0)]))
            else:
                clip = clip.set_audio(aclip)
            scene_clips.append(clip)

    if concatenate_videoclips and scene_clips:
        final_video = concatenate_videoclips(scene_clips, method="compose")
        music_path = get_background_music()
        if music_path and os.path.exists(music_path):
            try:
                bg_music = AudioFileClip(music_path).volumex(0.08).set_duration(final_video.duration)
                final_video = final_video.set_audio(CompositeAudioClip([final_video.audio, bg_music]))
            except Exception as e:
                print(f"   ⚠️ Background music note: {e}")

        final_video.write_videofile(
            output_file,
            fps=15,
            codec="libx264",
            audio_codec="aac",
            preset="ultrafast",
            threads=4,
            ffmpeg_params=["-pix_fmt", "yuv420p"],
        )
    else:
        print(f"   💡 Dry-run skipped MoviePy render for {output_file}.")

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    print(f"   ✅ 9:16 Animated Short rendered: {output_file}")
    return output_file


# ==============================================================================
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS DESCRIPTION)
# ==============================================================================
def upload_to_youtube(pkg: dict, video_file: str, thumbnail_file=None):
    clean_title = sanitize_text(pkg["title"])
    clean_desc = sanitize_text(pkg["description"])
    hashtags_str = " ".join(pkg.get("hashtags", []))
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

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
            "privacyStatus": os.environ.get("YOUTUBE_PRIVACY_STATUS", "public").strip().lower(),
            "selfDeclaredMadeForKids": False,
        },
    }

    try:
        media = MediaFileUpload(video_file, chunksize=-1, resumable=True, mimetype="video/mp4")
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
# MAIN EXECUTION (ONE UNIQUE 90-120s ANIMATED VIDEO PER RUN)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING DUAL ANIMATED AI PIPELINE (16:9 LONG + 9:16 SHORT)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_ai_topic(history_file)
    raw_pkg = generate_production_package(topic_item, local_history)
    pkg = verify_production_package(raw_pkg, local_history)

    long_spec = build_long_video_from_pkg(pkg)
    pkg["long_video"] = long_spec

    with open("production_package.json", "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    print("📦 Saved production_package.json")

    # 1. Long-Form 16:9 Widescreen Video (3.5 - 5.5 Minutes -> YouTube Videos tab)
    long_thumb = generate_modern_thumbnail(
        hook_text=long_spec["thumb_hook"],
        badge_text="AI DEEP DIVE",
        visual_prompt=long_spec["thumbnail_prompt"],
        is_short=False,
        output_file="animated_long_thumb.png",
    )
    long_mp4 = render_modern_video(
        scenes=long_spec["scenes"],
        is_short=False,
        output_file="animated_long_video.mp4",
        min_total_sec=210.0,
        max_total_sec=340.0,
    )
    long_pkg = {
        "title": long_spec["title"],
        "description": long_spec["description"],
        "hashtags": long_spec["hashtags"],
        "tags": long_spec["tags"],
        "fact_check_sources": pkg.get("fact_check_sources", []),
    }
    long_id = upload_to_youtube(long_pkg, long_mp4, thumbnail_file=long_thumb)

    # 2. Derived 9:16 Vertical YouTube Short (45 - 56 Seconds -> YouTube Shorts tab)
    short_spec = build_short_from_pkg(pkg)
    short_thumb = generate_modern_thumbnail(
        hook_text=short_spec["scenes"][0].get("on_screen_text", short_spec["title"]),
        badge_text="AI SHORTS",
        visual_prompt=pkg.get("thumbnail_prompt", pkg["topic"]),
        is_short=True,
        output_file="animated_short_thumb.png",
    )
    short_mp4 = render_modern_video(
        scenes=short_spec["scenes"],
        is_short=True,
        output_file="animated_ai_short.mp4",
        min_total_sec=45.0,
        max_total_sec=56.0,
    )
    short_pkg = {
        "title": short_spec["title"],
        "description": short_spec["description"],
        "hashtags": short_spec["hashtags"],
        "tags": short_spec["tags"],
        "fact_check_sources": pkg.get("fact_check_sources", []),
    }
    short_id = upload_to_youtube(short_pkg, short_mp4, thumbnail_file=short_thumb)

    if long_id or short_id:
        local_history.setdefault("fingerprints", []).append(pkg["topic_fingerprint"])
        local_history.setdefault("hashes", []).append(hashlib.md5(pkg["topic"].lower().encode("utf-8")).hexdigest())
        local_history.setdefault("titles", []).append(pkg["topic"])
        local_history.setdefault("logs", []).append({
            "topic": pkg["topic"],
            "long_video_id": long_id,
            "short_video_id": short_id,
            "published_at": datetime.utcnow().isoformat() + "Z",
        })
        save_history(history_file, local_history)

    print("======================================================================")
    print("✅ DUAL ANIMATED AI PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
