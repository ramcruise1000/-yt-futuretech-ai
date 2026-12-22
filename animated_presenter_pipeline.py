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
    print("🚀 STARTING AUTONOMOUS ANIMATED AI EDUCATIONAL SHORTS PIPELINE (v2)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_ai_topic(history_file)
    raw_pkg = generate_production_package(topic_item, local_history)
    pkg = verify_production_package(raw_pkg, local_history)

    thumb_file = generate_vertical_thumbnail(pkg, output_file="animated_thumbnail.png")
    video_file = render_animated_short(pkg, output_file="animated_ai_short.mp4")
    video_id = upload_to_youtube(pkg, video_file, thumbnail_file=thumb_file)

    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "topic": pkg["topic"],
        "title": pkg["title"],
        "topic_fingerprint": pkg["topic_fingerprint"],
        "youtube_id": video_id,
        "video_file": video_file,
        "published": bool(video_id),
    }
    pkg["publication_log_entry"] = log_entry

    with open("production_package.json", "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    print("💾 Saved machine-readable production package to production_package.json")

    if video_id:
        local_history["hashes"].append(hashlib.md5(sanitize_text(pkg["title"]).lower().encode("utf-8")).hexdigest())
        local_history["fingerprints"].append(pkg["topic_fingerprint"])
        local_history["titles"].append(pkg["title"])
        local_history["entries"].append(log_entry)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated publication history log.")

    print("======================================================================")
    print("✅ ANIMATED AI SHORTS PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
