# ==============================================================================
# GAMING & PARODY AI ACADEMY PIPELINE (EVERY 6 HOURS)
# 100% Original Parody Avatars, Transformative Fair Use (17 U.S.C. § 107), 16:9 5+ Min Video
# ==============================================================================
import os
import re
import html
import json
import time
import math
import random
import shutil
import socket
import hashlib
import asyncio
import warnings
import subprocess
import unicodedata
import requests
import urllib.parse
import imageio
import numpy as np
from datetime import datetime, timedelta, timezone

socket.setdefaulttimeout(30)

# Explicit PIL imports & deprecation warning fix
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter
warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = getattr(PIL.Image, 'LANCZOS', getattr(PIL.Image, 'Resampling', PIL.Image).LANCZOS)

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
        VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
        CompositeAudioClip, concatenate_videoclips
    )
except ImportError:
    VideoClip = ImageClip = AudioFileClip = CompositeVideoClip = CompositeAudioClip = concatenate_videoclips = None

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None

try:
    from viral_skill_engine import acquire_consolidated_viral_skill, format_skill_prompt_block
except ImportError:
    acquire_consolidated_viral_skill = None
    format_skill_prompt_block = None

GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.8-flash").split(",")
    if m.strip()
]
GROQ_MODELS = [
    m.strip()
    for m in os.environ.get("GROQ_MODELS", "llama-3.3-70b-versatile,llama-3.1-8b-instant").split(",")
    if m.strip()
]


def _acquire_workflow_viral_skill(workflow_name: str, niche_focus: str, youtube=None):
    if acquire_consolidated_viral_skill and format_skill_prompt_block:
        try:
            skill = acquire_consolidated_viral_skill(
                workflow_name=workflow_name,
                niche_focus=niche_focus,
                youtube=youtube,
            )
            return skill, format_skill_prompt_block(skill)
        except Exception as e:
            print(f"   ⚠️ Viral Skill Engine note: {e}")
    return {}, ""

_FONT_CACHE = {}

# Helper function to load crisp system TTF fonts
def get_font(size):
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    font_paths = [
        '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                f = PIL.ImageFont.truetype(p, size)
                _FONT_CACHE[size] = f
                return f
            except Exception:
                pass
    f = PIL.ImageFont.load_default()
    _FONT_CACHE[size] = f
    return f

# Helper function to calculate text width safely
def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

# Helper function to sanitize text strictly for PIL & YouTube API
def strip_html_and_angles(text):
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    return s.replace("<", " ").replace(">", " ")


def sanitize_text(text):
    if not text:
        return ""
    clean = strip_html_and_angles(str(text))
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean


def sanitize_youtube_description(text):
    if not text:
        return ""
    lines = []
    for line in strip_html_and_angles(str(text)).splitlines():
        cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', line).strip()
        lines.append(cleaned)
    return "\n".join(lines).strip()


def is_english_text(text):
    if not text:
        return False
    s = html.unescape(str(text))
    non_ascii_letters = 0
    for ch in s:
        cp = ord(ch)
        if cp > 0x00FF and unicodedata.category(ch).startswith("L"):
            non_ascii_letters += 1
        elif 0x00C0 <= cp <= 0x00FF and unicodedata.category(ch).startswith("L"):
            non_ascii_letters += 1
    return non_ascii_letters <= 1

# Anti-Duplicate Check
def is_duplicate_topic(topic_title, channel_titles, local_history):
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode('utf-8')).hexdigest()
    if topic_hash in local_history.get("hashes", []):
        return True
    for uploaded in channel_titles:
        uploaded_clean = sanitize_text(uploaded).lower()
        words_topic = set(clean_topic.split())
        words_uploaded = set(uploaded_clean.split())
        if len(words_topic) > 3 and len(words_topic.intersection(words_uploaded)) / len(words_topic) > 0.6:
            return True
    return False

# List of Parody Character Personas
PARODY_PERSONAS = [
    {
        "name": "PIXEL PLUMBER AI",
        "title_prefix": "Pixel Plumber Explains",
        "theme_badge": "RETRO ARCADE AI ACADEMY",
        "topic": "Pathfinding Algorithms & A* Search Neural Networks",
        "bg_color": (15, 23, 42),
        "accent_color": (239, 68, 68),
        "hat_color": (220, 38, 38)
    },
    {
        "name": "BLOCK CRAFTER AI",
        "title_prefix": "Block Builder Explains",
        "theme_badge": "VOXEL WORLDGEN AI LAB",
        "topic": "Procedural Generation & Infinite World Algorithms",
        "bg_color": (20, 35, 25),
        "accent_color": (34, 197, 94),
        "hat_color": (22, 163, 74)
    },
    {
        "name": "MONSTER PROFESSOR AI",
        "title_prefix": "Monster Trainer Explains",
        "theme_badge": "EVOLUTIONARY AI INSTITUTE",
        "topic": "Reinforcement Learning & Decision Tree Classifier Models",
        "bg_color": (30, 20, 45),
        "accent_color": (168, 85, 247),
        "hat_color": (147, 51, 234)
    },
    {
        "name": "CYBER KNIGHT AI",
        "title_prefix": "Cyber Knight Explains",
        "theme_badge": "CYBERPUNK NEURAL NETWORKS",
        "topic": "Transformer Architectures & High-Speed GPU Parallel Compute",
        "bg_color": (10, 25, 40),
        "accent_color": (56, 189, 248),
        "hat_color": (14, 165, 233)
    }
]

# ==============================================================================
# STEP 1: Multi-Source Ingestion & Parody Persona Selection
# ==============================================================================
def fetch_gaming_ai_trends():
    print("📰 Step 1: Ingesting AI trends & selecting Gaming/Parody character persona...")
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")
    
    uploaded_titles = []
    if client_id and client_secret and refresh_token and build:
        try:
            token_url = "https://" + "oauth2.googleapis.com/token"
            creds = Credentials(token=None, refresh_token=refresh_token, token_uri=token_url, client_id=client_id, client_secret=client_secret)
            creds.refresh(Request())
            youtube = build("youtube", "v3", credentials=creds)
            res = youtube.search().list(part="snippet", forMine=True, maxResults=25, type="video").execute()
            for item in res.get("items", []):
                uploaded_titles.append(item.get("snippet", {}).get("title", ""))
        except Exception as e:
            print(f"   ⚠️ Could not fetch channel video history ({e}).")

    history_file = "posted_gaming_ai_history.json"
    local_history = {"hashes": [], "titles": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                local_history = json.load(f)
        except Exception:
            pass

    time_48h_ago = (datetime.utcnow() - timedelta(hours=48)).isoformat() + "Z"
    news_items = []

    if client_id and client_secret and refresh_token and build:
        try:
            yt_request = youtube.search().list(
                q="AI Pathfinding OR Game AI neural network OR Procedural Generation AI OR Reinforcement Learning",
                part="snippet", type="video", order="viewCount", publishedAfter=time_48h_ago, maxResults=8
            )
            yt_response = yt_request.execute()
            for item in yt_response.get("items", []):
                snippet = item.get("snippet", {})
                vid_id = item.get("id", {}).get("videoId")
                raw_title = sanitize_text(snippet.get("title", ""))
                title = re.sub(r"#shorts?\b", "", raw_title, flags=re.IGNORECASE).strip()
                if vid_id and len(title) >= 12 and is_english_text(title) and not is_duplicate_topic(title, uploaded_titles, local_history):
                    news_items.append({
                        "title": title,
                        "channel": snippet.get("channelTitle", "AI Gaming Lab"),
                        "url": "https://" + "www.youtube.com/watch?v=" + str(vid_id),
                        "description": snippet.get("description", ""),
                        "source_type": "YouTube Gaming AI"
                    })
        except Exception as e:
            print(f"   ⚠️ YouTube API trend search note: {e}")

    rss_feeds = [
        "https://" + "techcrunch.com/category/artificial-intelligence/feed/",
        "https://" + "www.mittechnologyreview.com/feed/",
        "https://" + "feeds.arstechnica.com/arstechnica/index"
    ]
    for feed_url in rss_feeds:
        try:
            if feedparser:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:3]:
                    f_title = sanitize_text(entry.title)
                    if not is_duplicate_topic(f_title, uploaded_titles, local_history):
                        news_items.append({
                            "title": f_title,
                            "channel": entry.get("author", "Tech Press Digest"),
                            "url": entry.link,
                            "description": sanitize_text(entry.get("summary", f_title)),
                            "source_type": "Press RSS News"
                        })
        except Exception as e:
            print(f"   ⚠️ RSS feed note for {feed_url}: {e}")

    # Fallback topics if web trend matches are duplicates
    if not news_items:
        news_items = [
            {
                "title": "Pathfinding Algorithms & A* Search in Games: How AI Navigates Virtual Worlds",
                "channel": "Pixel Arcade Lab",
                "url": "https://" + "youtube.com",
                "description": "Deep dive into A* pathfinding, Navigation Meshes, and Decision Trees in game development.",
                "source_type": "Educational Gaming AI"
            },
            {
                "title": "Procedural Generation & Voxel WorldGen AI: How Infinite Universes are Rendered",
                "channel": "Block Architect Wire",
                "url": "https://" + "youtube.com",
                "description": "Explaining Perlin Noise, Wave Function Collapse, and AI Procedural Generation.",
                "source_type": "Voxel AI Report"
            }
        ]

    random.shuffle(news_items)
    selected_item = news_items[0]
    persona = random.choice(PARODY_PERSONAS)
    
    print(f"   ✅ Selected Persona: '{persona['name']}' presenting '{selected_item['title']}'")
    return {"news": selected_item, "persona": persona}

# ==============================================================================
# STEP 2: Script Generation (14 Slides, 5+ Minutes Runtime)
# ==============================================================================
def generate_gaming_script(bundle):
    news = bundle["news"]
    persona = bundle["persona"]
    print(f"📝 Step 2: Generating 14-slide Educational Parody Script for {persona['name']} (~5-6 minutes runtime)...")
    
    clean_title = sanitize_text(news["title"])
    source_channel = sanitize_text(news["channel"])
    _, skill_block = _acquire_workflow_viral_skill("game_parody_presenter_pipeline.py", clean_title)

    prompt_lines = [
        skill_block,
        f"You are the host of a fun, highly educational 16:9 YouTube show called '{persona['theme_badge']}'.",
        f"CHARACTER PERSONA: {persona['name']} ({persona['title_prefix']}).",
        f"TOPIC TO EXPLAIN: '{clean_title}'.",
        "",
        "RULES:",
        "1. Produce an original, exciting 14-slide educational script.",
        "2. CRITICAL: Each slide MUST contain 60 to 75 words of spoken commentary (~24 seconds per slide = ~5.5 minutes total runtime).",
        "3. Explain the technical AI concept using fun gaming/cartoon analogies, pixel math, and real developer insights.",
        "4. Provide an SEO Title starting with persona's title prefix, 1200+ char Description with timestamps, 15 Tags, and Badge labels.",
        "5. Comply 100% with YouTube Fair Use (17 U.S.C. § 107) and Partner Program monetization guidelines.",
        "",
        "Return ONLY valid JSON with keys: title, description, tags, badge_text, slides (list of objects with badge, text, highlight_word, sticker)."
    ]
    prompt = "\n".join(prompt_lines)

    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key and genai:
        for g_model in GEMINI_MODELS:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(model=g_model, contents=prompt, config=types.GenerateContentConfig(response_mime_type="application/json"))
                if response and response.text:
                    parsed = json.loads(response.text)
                    if "slides" in parsed and len(parsed["slides"]) >= 8:
                        print(f"   ✅ Gemini ({g_model}) script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key and Groq:
        for q_model in GROQ_MODELS:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(model=q_model, messages=[{"role": "user", "content": prompt}], response_format={"type": "json_object"})
                if completion.choices and completion.choices[0].message.content:
                    parsed = json.loads(completion.choices[0].message.content)
                    if "slides" in parsed and len(parsed["slides"]) >= 8:
                        print(f"   ✅ Groq ({q_model}) script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Groq model '{q_model}' note: {e}")

    print("   💡 Using local procedural 14-slide Gaming AI Academy script generator (~5.5 mins)...")
    clean_short = clean_title[:45]
    slides = [
        {"badge": "WELCOME ACADEMY", "text": f"Welcome back to the Gaming AI Academy! I am your host, {persona['name']}. Today we are breaking down '{clean_short}' and how modern artificial intelligence powers virtual worlds.", "highlight_word": "artificial", "sticker": "🎮 WELCOME LEVEL 1!"},
        {"badge": "THE CORE MECHANIC", "text": f"Whether navigating complex game maps or processing multi-step algorithms, neural models developed at {source_channel} rely on specialized logic loops to calculate optimal outcomes.", "highlight_word": "algorithms", "sticker": "💡 CORE LOGIC!"},
        {"badge": "PATHFINDING & A* SEARCH", "text": "In game engines, autonomous characters use A-star pathfinding algorithms to calculate the shortest node distance across grid maps, avoiding obstacles while optimizing movement speed.", "highlight_word": "pathfinding", "sticker": "🗺️ A* PATHFINDING!"},
        {"badge": "PROCEDURAL WORLDGEN", "text": "Procedural generation uses mathematical noise functions like Perlin and Simplex noise to generate endless terrain, seed-based voxel structures, and dynamic dungeon layouts in real time.", "highlight_word": "Procedural", "sticker": "🧱 WORLDGEN NOISE!"},
        {"badge": "REINFORCEMENT LEARNING", "text": "Reinforcement learning trains AI agents through trial, error, and reward functions. By penalizing mistakes and boosting success scores, neural agents master complex tasks automatically.", "highlight_word": "Reinforcement", "sticker": "🏆 REWARD BOOST!"},
        {"badge": "DECISION TREE LOGIC", "text": "Game state machines evaluate decision trees to choose combat actions, non-player character dialogue paths, and tactical maneuvers dynamically based on player behavior.", "highlight_word": "decision", "sticker": "🌳 DECISION TREE!"},
        {"badge": "GPU ACCELERATION", "text": "Modern graphics processing units execute massive matrix multiplications in parallel, allowing neural networks to evaluate billions of floating point operations per second.", "highlight_word": "matrix", "sticker": "⚡ 10X GPU SPEED!"},
        {"badge": "COMPUTER VISION IN GAMES", "text": "Vision transformers process incoming pixel buffers, identifying target objects, depth maps, and structural boundaries instantly to guide autonomous agent actions.", "highlight_word": "transformers", "sticker": "👁️ VISION AI!"},
        {"badge": "OPEN SOURCE TOOLS", "text": "Open-source machine learning libraries and quantized models enable developers to embed intelligent agent behaviors locally without relying on expensive cloud servers.", "highlight_word": "quantized", "sticker": "🛠️ OPEN SOURCE!"},
        {"badge": "NEURAL NAVIGATION MESH", "text": "Navigation meshes define walkable surface geometry, allowing non-player characters to navigate complex three-dimensional environments without clipping through terrain walls.", "highlight_word": "Navigation", "sticker": "📐 NAV MESH!"},
        {"badge": "FUTURE HORIZON", "text": "Looking ahead, multi-modal generative models will create real-time voice, procedural dialogue, adaptive music, and dynamic quests tailored specifically to your playstyle.", "highlight_word": "generative", "sticker": "🚀 FUTURE TECH!"},
        {"badge": "KEY TAKEAWAY", "text": "Understanding these foundational AI mechanics empowers creators and game developers to build smarter interactive experiences and master modern artificial intelligence.", "highlight_word": "interactive", "sticker": "🧠 LEVEL UP!"},
        {"badge": "COMMUNITY CHALLENGE", "text": "Which game AI mechanic surprised you the most? Drop your thoughts in the comments below and let us know which algorithm we should break down next!", "highlight_word": "comments", "sticker": "💬 COMMENT BELOW!"},
        {"badge": "SUBSCRIBE & LEVEL UP", "text": "Subscribe to FutureTech AI for weekly Gaming AI Academy lessons, algorithm breakdowns, and cutting-edge artificial intelligence deep dives!", "highlight_word": "Subscribe", "sticker": "⭐ SUBSCRIBE!"}
    ]
    
    return {
        "title": f"{persona['title_prefix']} {clean_title[:50]}: How AI Works! #AINews",
        "description": f"Gaming AI Academy broadcast hosted by {persona['name']} analyzing '{clean_title}'.\n\nTimestamps:\n0:00 - Academy Intro\n0:45 - Core AI Mechanic\n1:45 - Pathfinding & WorldGen\n3:00 - Neural GPU Hardware\n4:30 - Final Verdict\n\nFeatured Source: {source_channel} ({news['url']})",
        "tags": ["AI", "GameAI", "ArtificialIntelligence", "SuperMario", "Minecraft", "AIAgents", "TechNews", "FutureTech"],
        "badge_text": persona["theme_badge"],
        "slides": slides
    }

# ==============================================================================
# STEP 3: Multi-Voice Audio Synthesis
# ==============================================================================
def prepare_speech_text(text):
    if not text:
        return ""
    clean = str(text)
    replacements = {
        r'\bAI\b': 'A.I.',
        r'\bOpenAI\b': 'Open A.I.',
        r'\bAPI\b': 'A.P.I.',
        r'\bAPIs\b': 'A.P.I.s',
        r'\bGPU\b': 'G.P.U.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bLLM\b': 'L.L.M.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bGPT\b': 'G.P.T.',
        r'\bTTS\b': 'T.T.S.',
        r'\bUI\b': 'U.I.',
        r'\bHUD\b': 'H.U.D.'
    }
    for pattern, repl in replacements.items():
        clean = re.sub(pattern, repl, clean)
    return clean

async def synthesize_slide_audio(text, output_file, voice="en-US-AndrewMultilingualNeural"):
    """
    Synthesizes ultra-realistic human voiceover audio using edge-tts with voice modulation 
    (speech rate +3%, pitch -1Hz), natural tech acronym prosody, and consistent single-narrator delivery.
    """
    speech_text = prepare_speech_text(text)
    
    neural_voices = [
        voice,
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural",
        "en-US-ChristopherNeural"
    ]
    seen = set()
    voice_candidates = [v for v in neural_voices if not (v in seen or seen.add(v))]

    if edge_tts:
        for candidate_voice in voice_candidates:
            for attempt in range(2):
                try:
                    communicate = edge_tts.Communicate(speech_text, candidate_voice, rate="+3%", pitch="-1Hz")
                    await communicate.save(output_file)
                    if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                        return output_file
                except Exception:
                    await asyncio.sleep(0.8)

    try:
        from gtts import gTTS
        tts = gTTS(text=text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ Audio synthesis fallback note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError("Voice synthesis failed across all neural TTS providers.")


def get_background_music(output_file="bg_gaming_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    url = "https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception:
        pass
    return None

def generate_procedural_background(width, height, bg_color):
    img = PIL.Image.new("RGBA", (width, height), (*bg_color, 255))
    draw = PIL.ImageDraw.Draw(img)
    colors = [(56, 189, 248, 80), (239, 68, 68, 80), (34, 197, 94, 80), (250, 204, 21, 80)]
    for i in range(20):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-250, y0-250, x0+250, y0+250], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(25))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 40):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    for x in range(0, width, 40):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 12))
    return img.convert("RGB")

# ==============================================================================
# STEP 4: 16:9 Thumbnail Generator (1280x720)
# ==============================================================================
def generate_gaming_thumbnail(title_text, badge_text, persona, source_channel, output_file="gaming_thumbnail.png"):
    print("🖼️ Step 4: Generating 16:9 Gaming AI Academy thumbnail (1280x720)...")
    w, h = 1280, 720
    base_img = generate_procedural_background(w, h, persona["bg_color"])
    draw = PIL.ImageDraw.Draw(base_img)

    font_large = get_font(50)
    font_badge = get_font(26)
    font_credit = get_font(20)

    draw.rectangle([15, 15, w-15, h-15], outline=persona["accent_color"], width=6)
    draw.rectangle([60, 50, 480, 110], fill=persona["accent_color"], outline=(255, 255, 255), width=2)
    draw.text((80, 65), badge_text, font=font_badge, fill=(255, 255, 255))

    # Draw Parody Character Face Preview on Thumbnail Left
    cx, cy = 200, 380
    draw.rectangle([cx-110, cy-140, cx+110, cy+140], fill=(15, 23, 42, 230), outline=persona["accent_color"], width=4)
    draw.ellipse([cx-75, cy-75, cx+75, cy+75], fill=persona["accent_color"])
    draw.rectangle([cx-85, cy-95, cx+85, cy-55], fill=persona["hat_color"])
    draw.ellipse([cx-40, cy-25, cx-15, cy], fill=(255, 255, 255))
    draw.ellipse([cx+15, cy-25, cx+40, cy], fill=(255, 255, 255))
    draw.ellipse([cx-32, cy-18, cx-22, cy-8], fill=(0, 0, 0))
    draw.ellipse([cx+22, cy-18, cx+32, cy-8], fill=(0, 0, 0))
    draw.text((cx-70, cy+90), persona["name"], font=get_font(18), fill=(250, 204, 21))

    words = title_text.split()
    lines_list = []
    curr = []
    for word in words:
        curr.append(word)
        if get_text_width(font_large, " ".join(curr)) > w - 460:
            curr.pop()
            lines_list.append(" ".join(curr))
            curr = [word]
    if curr:
        lines_list.append(" ".join(curr))

    y_start = 180
    for line in lines_list[:3]:
        lw = get_text_width(font_large, line)
        draw.rectangle([360, y_start - 8, 360 + lw + 30, y_start + 65], fill=(15, 23, 42, 235))
        draw.text((375, y_start), line, font=font_large, fill=(250, 204, 21))
        y_start += 85

    credit_text = f"PARODY ACADEMY: {persona['name']} • SOURCE: {source_channel.upper()} • FAIR USE"
    cw = get_text_width(font_credit, credit_text)
    draw.rectangle([(w - cw)//2 - 15, h - 90, (w + cw)//2 + 15, h - 45], fill=(30, 41, 59, 240), outline=persona["accent_color"], width=2)
    draw.text(((w - cw)//2, h - 75), credit_text, font=font_credit, fill=(255, 255, 255))

    base_img.save(output_file)
    print(f"   ✅ Thumbnail generated: {output_file}")
    return output_file

# ==============================================================================
# STEP 5: 16:9 MoviePy Video Renderer with 2D Parody Presenter Avatar
# ==============================================================================
def get_audio_duration(audio_path):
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
    return 14.0


def render_gaming_video(script_data, bundle, output_file="gaming_ai_video.mp4"):
    persona = bundle["persona"]
    news = bundle["news"]
    print(f"🎬 Step 5: Rendering 16:9 Gaming AI Academy video with {persona['name']} (1920x1080 @ 12fps)...")

    w, h, fps = 1920, 1080, 12
    slides = script_data.get("slides", [])
    total_slides = len(slides)
    source_channel = sanitize_text(news.get("channel", "Gaming AI Digest"))

    font_header = get_font(34)
    font_body = get_font(44)
    font_badge = get_font(28)
    font_credit = get_font(22)
    font_sticker = get_font(24)
    font_name = get_font(22)
    font_status = get_font(20)
    font_hat = get_font(28)

    temp_files = []
    audio_files = []
    base_bg_pil = generate_procedural_background(w, h, persona["bg_color"])

    silent_video = "gaming_silent_tmp.mp4"
    voice_concat_mp3 = "gaming_voice_concat.mp3"
    temp_files.extend([silent_video, voice_concat_mp3])

    writer = imageio.get_writer(
        silent_video,
        fps=fps,
        codec="libx264",
        macro_block_size=8,
        ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"],
    )

    voice_map = {
        "PIXEL PLUMBER AI": "en-US-BrianNeural",
        "BLOCK CRAFTER AI": "en-US-GuyNeural",
        "MONSTER PROFESSOR AI": "en-US-ChristopherNeural",
        "CYBER KNIGHT AI": "en-US-AndrewMultilingualNeural",
    }
    persona_voice = voice_map.get(persona["name"].upper(), "en-US-AndrewMultilingualNeural")

    try:
        for idx, slide in enumerate(slides):
            audio_file = f"gaming_audio_{idx}.mp3"
            temp_files.append(audio_file)
            slide_text = sanitize_text(slide.get("text", ""))
            if os.environ.get("ALLOW_SYNTHETIC_AUDIO") == "1":
                ffmpeg_bin = shutil.which("ffmpeg")
                dur = max(3.5, len(slide_text.split()) * 0.25)
                subprocess.run(
                    [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=24000",
                     "-t", f"{dur:.2f}", "-q:a", "9", audio_file],
                    check=True, capture_output=True,
                )
            else:
                asyncio.run(synthesize_slide_audio(slide_text, audio_file, voice=persona_voice))
            audio_files.append(audio_file)

            audio_dur = get_audio_duration(audio_file)
            slide_duration = max(audio_dur + 0.4, 4.0)
            num_frames = max(fps * 2, int(round(slide_duration * fps)))

            badge_str = sanitize_text(slide.get("badge", f"LEVEL {idx+1} OF {total_slides}"))
            highlight_str = sanitize_text(slide.get("highlight_word", "")).lower()
            sticker_str = sanitize_text(slide.get("sticker", "GAMING AI!"))

            # Pre-render static slide layout AND static spoken text once per slide
            frame_pil = base_bg_pil.copy()
            draw = PIL.ImageDraw.Draw(frame_pil)

            draw.rectangle([0, 0, w, 110], fill=(15, 23, 42))
            draw.text((60, 35), f"GAMING AI ACADEMY  |  {persona['theme_badge']}", font=font_header, fill=persona["accent_color"])
            draw.line([(0, 110), (w, 110)], fill=(250, 204, 21), width=4)

            counter_str = f"LEVEL {idx+1} / {total_slides}"
            cw = get_text_width(font_header, counter_str)
            draw.rectangle([w - cw - 80, 25, w - 40, 85], fill=(30, 41, 59), outline=persona["accent_color"], width=2)
            draw.text((w - cw - 60, 35), counter_str, font=font_header, fill=(250, 204, 21))

            draw.rectangle([60, 160, 520, h - 140], fill=(15, 23, 42), outline=persona["accent_color"], width=3)
            draw.rectangle([60, 160, 520, 220], fill=(30, 41, 59))
            draw.text((80, 175), persona["name"], font=font_name, fill=persona["accent_color"])
            draw.text((120, h - 180), f"LESSON {idx+1} IN PROGRESS", font=font_status, fill=(250, 204, 21))

            draw.rectangle([560, 160, 960, 220], fill=persona["accent_color"])
            draw.text((580, 175), badge_str.upper(), font=font_badge, fill=(255, 255, 255))

            words = slide_text.split()
            lines_list = []
            curr = []
            for word in words:
                curr.append(word)
                if get_text_width(font_body, " ".join(curr)) > w - 680:
                    curr.pop()
                    if curr:
                        lines_list.append(" ".join(curr))
                    curr = [word]
            if curr:
                lines_list.append(" ".join(curr))

            panel_h = len(lines_list) * 75 + 80
            y_center = (h // 2) - (panel_h // 2) + 20
            draw.rectangle([560, y_center, w - 60, y_center + panel_h], fill=(10, 15, 30), outline=(168, 85, 247), width=3)

            line_y = y_center + 40
            for line in lines_list:
                lw = get_text_width(font_body, line)
                x_pos = 600 + ((w - 680 - lw) // 2) if (w - 680 > lw) else 580
                for word in line.split():
                    clean_w = re.sub(r"[^\w]", "", word).lower()
                    color = (250, 204, 21) if (highlight_str and highlight_str in clean_w) else (255, 255, 255)
                    draw.text((x_pos, line_y), word + " ", font=font_body, fill=color)
                    x_pos += get_text_width(font_body, word + " ")
                line_y += 75

            attr_str = f"PARODY & EDUCATIONAL AI SHOW • SOURCE: {source_channel.upper()[:35]} • FAIR USE (17 U.S.C. § 107)"
            aw = get_text_width(font_credit, attr_str)
            draw.rectangle([(w - aw)//2 - 20, h - 110, (w + aw)//2 + 20, h - 55], fill=(30, 41, 59), outline=persona["accent_color"], width=2)
            draw.text(((w - aw)//2, h - 98), attr_str, font=font_credit, fill=(250, 204, 21))

            sw = get_text_width(font_sticker, sticker_str)

            for f_idx in range(num_frames):
                t = f_idx / fps
                frame = frame_pil.copy()
                draw_anim = PIL.ImageDraw.Draw(frame)

                prog_w = int(((f_idx + 1) / num_frames) * w)
                draw_anim.rectangle([0, 110, prog_w, 116], fill=(250, 204, 21))

                cx, cy = 290, 390
                draw_anim.rectangle([cx-110, cy+80, cx+110, cy+210], fill=(30, 41, 59), outline=persona["accent_color"], width=3)
                draw_anim.ellipse([cx-90, cy-90, cx+90, cy+90], fill=(254, 215, 170), outline=persona["accent_color"], width=4)

                draw_anim.rectangle([cx-100, cy-110, cx+100, cy-65], fill=persona["hat_color"])
                draw_anim.polygon([(cx-100, cy-65), (cx+110, cy-65), (cx+90, cy-50), (cx-90, cy-50)], fill=persona["hat_color"])
                draw_anim.text((cx-18, cy-105), "AI", font=font_hat, fill=(255, 255, 255))

                eye_y = cy - 20
                is_blinking = abs(math.sin(t * 0.8)) > 0.94
                if is_blinking:
                    draw_anim.line([(cx-55, eye_y), (cx-15, eye_y)], fill=(0, 0, 0), width=4)
                    draw_anim.line([(cx+15, eye_y), (cx+55, eye_y)], fill=(0, 0, 0), width=4)
                else:
                    draw_anim.ellipse([cx-55, eye_y-20, cx-15, eye_y+20], fill=(255, 255, 255), outline=(0,0,0), width=2)
                    draw_anim.ellipse([cx+15, eye_y-20, cx+55, eye_y+20], fill=(255, 255, 255), outline=(0,0,0), width=2)
                    pupil_shift = int(10 * math.sin(t * 2.2))
                    draw_anim.ellipse([cx-40+pupil_shift, eye_y-10, cx-30+pupil_shift, eye_y+10], fill=(0, 0, 0))
                    draw_anim.ellipse([cx+30+pupil_shift, eye_y-10, cx+40+pupil_shift, eye_y+10], fill=(0, 0, 0))

                brow_tilt = int(6 * math.sin(t * 1.5))
                draw_anim.line([(cx-60, eye_y-30 - brow_tilt), (cx-15, eye_y-30 + brow_tilt)], fill=(0, 0, 0), width=4)
                draw_anim.line([(cx+15, eye_y-30 + brow_tilt), (cx+60, eye_y-30 - brow_tilt)], fill=(0, 0, 0), width=4)

                mouth_y = cy + 30
                mouth_open = int(14 * abs(math.sin(t * 15.0)))
                if mouth_open > 3:
                    draw_anim.ellipse([cx-35, mouth_y - 2, cx+35, mouth_y + mouth_open + 4], fill=(185, 28, 28), outline=(0,0,0), width=2)
                    draw_anim.line([(cx-25, mouth_y + 3), (cx+25, mouth_y + 3)], fill=(255, 255, 255), width=3)
                else:
                    draw_anim.arc([cx-30, mouth_y-10, cx+30, mouth_y+15], start=10, end=170, fill=(0, 0, 0), width=4)

                draw_anim.line([(cx-95, cy-40), (cx-115, cy+30)], fill=(56, 189, 248), width=5)
                draw_anim.ellipse([cx-125, cy+20, cx-105, cy+40], fill=(239, 68, 68))

                callout_y = int(cy - 170 + 8 * math.sin(t * 3.0))
                draw_anim.rectangle([cx - sw//2 - 15, callout_y, cx + sw//2 + 15, callout_y + 45], fill=(250, 204, 21), outline=(0,0,0), width=3)
                draw_anim.text((cx - sw//2, callout_y + 8), sticker_str, font=font_sticker, fill=(15, 23, 42))

                eq_x = 90
                for eq_i in range(10):
                    bar_h = int(28 + 22 * math.sin(t * 9 + eq_i * 0.8))
                    draw_anim.rectangle([eq_x, 620 - bar_h, eq_x + 28, 620], fill=persona["accent_color"])
                    eq_x += 42

                writer.append_data(np.asarray(frame, dtype=np.uint8))
    finally:
        writer.close()

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found on PATH; cannot mux gaming audio.")

    concat_list = "gaming_concat_list.txt"
    temp_files.append(concat_list)
    with open(concat_list, "w", encoding="utf-8") as cf:
        for af in audio_files:
            cf.write(f"file '{os.path.abspath(af)}'\n")

    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_list,
         "-c:a", "libmp3lame", "-q:a", "4", voice_concat_mp3],
        check=True, capture_output=True,
    )

    music_path = get_background_music()
    if music_path and os.path.exists(music_path):
        subprocess.run(
            [ffmpeg_bin, "-y", "-i", silent_video, "-i", voice_concat_mp3,
             "-stream_loop", "-1", "-i", music_path,
             "-filter_complex", "[1:a]volume=1.0[v];[2:a]volume=0.08[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
             "-map", "0:v:0", "-map", "[aout]",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", output_file],
            check=True, capture_output=True,
        )
    else:
        subprocess.run(
            [ffmpeg_bin, "-y", "-i", silent_video, "-i", voice_concat_mp3,
             "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", output_file],
            check=True, capture_output=True,
        )

    for f in temp_files:
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass

    print(f"   ✅ 16:9 Gaming AI Academy video rendered: {output_file}")
    return output_file


# ==============================================================================
# STEP 6: YouTube Upload & Persistent History Logging
# ==============================================================================
def upload_gaming_to_youtube(video_file, title, description, tags, bundle, thumbnail_file=None):
    clean_title = re.sub(r"#shorts?\b", "", sanitize_text(title), flags=re.IGNORECASE).strip()
    clean_desc = sanitize_youtube_description(description)
    persona = bundle["persona"]
    news = bundle["news"]
    print(f"🚀 Step 6: Uploading Gaming AI Academy video '{clean_title}' to YouTube...")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]) or not build:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    token_url = "https://" + "oauth2.googleapis.com/token"
    creds = Credentials(token=None, refresh_token=refresh_token, token_uri=token_url, client_id=client_id, client_secret=client_secret)
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    legal_attribution = (
        "📌 GAMING AI ACADEMY CREDIT & ATTRIBUTION:\n"
        f"Host Persona: {persona['name']} ({persona['title_prefix']})\n"
        f"Featured Topic: {news['title']}\n"
        f"Source Channel/Press: {news['channel']}\n"
        f"Source Link: {news['url']}\n\n"
        "⚖️ LEGAL STATEMENT, PARODY & COPYRIGHT COMPLIANCE:\n"
        "This video is an original parody, educational synthesis, and commentary show. All character avatars and graphics are original 2D procedural designs. Content re-use adheres to Fair Use principles under 17 U.S.C. Section 107.\n\n"
        "🤖 AI PRODUCTION DISCLAIMER:\n"
        "Hosted by synthetic AI persona using automated technical visual academy tools for education and research."
    )

    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    full_description = sanitize_youtube_description(clean_desc[:3000] + affiliate_footer + "\n\n" + legal_attribution)[:5000]
    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": [sanitize_text(t) for t in tags if sanitize_text(t).lower() not in {"shorts", "#shorts"}][:15],
            "categoryId": "20" # Gaming category
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(video_file, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"   Upload Progress: {int(status.progress() * 100)}%")

    video_id = response.get("id")
    pub_link = "https://" + "youtu.be/" + str(video_id)
    print(f"   SUCCESS! Published Gaming AI Academy video live: {pub_link}")

    if thumbnail_file and os.path.exists(thumbnail_file):
        try:
            youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
            print("   💵 Thumbnail updated successfully!")
        except Exception as e:
            print(f"   Could not set thumbnail: {e}")

    history_file = "posted_gaming_ai_history.json"
    local_history = {"hashes": [], "titles": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                local_history = json.load(f)
        except Exception:
            pass
    
    clean_topic = clean_title.lower()
    local_history["hashes"].append(hashlib.md5(clean_topic.encode('utf-8')).hexdigest())
    local_history["titles"].append(clean_title)
    try:
        with open(history_file, "w") as f:
            json.dump(local_history, f, indent=2)
    except Exception:
        pass

    return video_id

# ==============================================================================
# MAIN EXECUTION PIPELINE (EVERY 6 HOURS)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING 6-HOUR GAMING & PARODY AI ACADEMY PIPELINE")
    print("======================================================================")
    
    bundle = fetch_gaming_ai_trends()
    script_data = generate_gaming_script(bundle)

    thumb_file = generate_gaming_thumbnail(
        title_text=script_data.get("title", "GAMING AI ACADEMY"),
        badge_text=script_data.get("badge_text", "PARODY AI ACADEMY"),
        persona=bundle["persona"],
        source_channel=bundle["news"].get("channel", "AI Creator")
    )

    video_file = render_gaming_video(
        script_data=script_data,
        bundle=bundle
    )

    upload_gaming_to_youtube(
        video_file=video_file,
        title=script_data.get("title", "GAMING AI ACADEMY BROADCAST"),
        description=script_data.get("description", "Gaming AI Academy Educational Show."),
        tags=script_data.get("tags", ["AI", "GameAI", "TechNews"]),
        bundle=bundle,
        thumbnail_file=thumb_file
    )

    print("======================================================================")
    print("✅ 6-HOUR GAMING & PARODY AI ACADEMY PIPELINE COMPLETE")
    print("======================================================================")

if __name__ == "__main__":
    main()
