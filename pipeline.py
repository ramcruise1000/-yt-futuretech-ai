import unicodedata
import os
import re
import json
import time
import random
import asyncio
import warnings
import requests
import urllib.parse
import numpy as np
from datetime import datetime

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

from moviepy.editor import (
    VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
    CompositeAudioClip, concatenate_videoclips
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError

# ==========================================
# UTILITY & TEXT PRE-PROCESSING HELPERS
# ==========================================

def is_english_text(text):
    if not text:
        return False
    foreign_chars = 0
    for char in str(text):
        cp = ord(char)
        if cp > 0x024F:
            if unicodedata.category(char).startswith(("L", "N", "M", "S")):
                foreign_chars += 1
    return foreign_chars <= 1

def get_font(size):
    font_paths = [
        '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return PIL.ImageFont.truetype(p, size)
            except Exception:
                pass
    return PIL.ImageFont.load_default()

def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def prepare_speech_text(text):
    """
    Formats technical AI acronyms and adds subtle punctuation pauses
    for natural, human-like voice synthesis prosody.
    """
    if not text:
        return ""
    clean = sanitize_text(text)
    acronym_map = {
        r'\bAI\b': 'A.I.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bGPU\b': 'G.P.U.',
        r'\bLLM\b': 'L.L.M.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bGPT\b': 'G.P.T.',
        r'\bAPI\b': 'A.P.I.',
        r'\bOpenAI\b': 'Open A.I.',
        r'\bNVIDIA\b': 'N.V.I.D.I.A.',
        r'\bRLHF\b': 'R.L.H.F.',
        r'\bRAG\b': 'R.A.G.'
    }
    for pattern, replacement in acronym_map.items():
        clean = re.sub(pattern, replacement, clean)
    clean = clean.replace(' - ', ', ').replace(' — ', ', ')
    return clean

def build_viral_tags(topic_title, custom_tags=None):
    """
    Generates a compliant 15-tag array combining broad niche tags,
    topic keywords, and custom search tags to avoid metadata spam.
    """
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning", 
        "AI Breakthrough", "Future Tech", "AI News", "Autonomous AI", "AI Masterclass"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', str(topic_title))
    extracted_keywords = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted_keywords + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = sanitize_text(tag)
        if clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:15]

# ==========================================
# STEP 0: Real-Time AI News & Educational Topic Ingestion
# ==========================================
def get_trending_news_and_learning_topic():
    print("📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...")
    rss_feeds = [
        "https://news.google.com/rss/search?q=artificial+intelligence+breakthrough&hl=en-US&gl=US&ceid=US:en",
        "https://techcrunch.com/category/artificial-intelligence/feed/",
        "https://venturebeat.com/category/ai/feed/"
    ]
    news_items = []
    if feedparser:
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:5]:
                    title = sanitize_text(entry.title)
                    summary = sanitize_text(entry.get("summary", title))
                    if len(title) > 15 and is_english_text(title):
                        news_items.append({"title": title, "summary": summary})
            except Exception as e:
                print(f"   ⚠️ Feed note ({feed_url}): {e}")

    if not news_items:
        news_items.append({
            "title": "Autonomous AI Agents Achieve Unprecedented Multi-Step Workflow Milestones",
            "summary": "New neural agentic frameworks demonstrate human-level reasoning across software development, data synthesis, and complex enterprise automation pipelines."
        })

    selected_item = random.choice(news_items[:4])
    
    learning_topics = [
        "Transformer Architecture & Self-Attention Mechanisms Explained",
        "Autonomous AI Agents & Tool Calling Workflows Complete Deep Dive",
        "Large Language Model Fine-Tuning & Quantization Mechanics",
        "Retrieval-Augmented Generation (RAG) Architecture Masterclass",
        "Diffusion Models & Generative AI Image Synthesis Step-by-Step",
        "Neural Network Backpropagation & Weights Optimization Simplified",
        "AI Vector Databases & High-Dimensional Embeddings Concept Guide"
    ]
    selected_learning = random.choice(learning_topics)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# ==========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# ==========================================
def generate_triple_scripts():
    print("🧠 Step 1: Generating Short, Long News, and Separate 3-Min AI Masterclass Packages...")
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    news_item, learning_topic = get_trending_news_and_learning_topic()
    
    clean_news_title = sanitize_text(news_item['title'])
    clean_news_summary = sanitize_text(news_item['summary'])
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    prompt_lines = [
        "You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.",
        f"Randomization Seed: {current_time}",
        f"News Story: Headline: {clean_news_title} | Summary: {clean_news_summary}",
        f"Learning Topic: {learning_topic}",
        "",
        "CRITICAL DIRECTIVES:",
        "Generate THREE distinct video content packages:",
        '1. "short": Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~40-50s spoken audio, total 90-120 words).',
        '2. "long": Widescreen 16:9 Main AI News Video explaining the latest news in detail (8 slides, ~2.5 mins spoken audio, total 300-350 words).',
        f'3. "learning": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining "{learning_topic}" step-by-step (12 detailed slides, EACH SLIDE MUST CONTAIN 3-4 COMPREHENSIVE SENTENCES WITH 35-45 WORDS PER SLIDE, TOTAL SPOKEN WORD COUNT MUST BE 450-500 WORDS FOR A FULL 3+ MINUTE VIDEO).',
        "4. CRITICAL LANGUAGE RULE: All titles, descriptions, and slide texts MUST be strictly in 100% ENGLISH.",
        "",
        "IMPORTANT: Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        f'    "title": "{clean_news_title[:60]} | #Shorts",',
        '    "description": "Quick breakdown of latest AI news. #Shorts #AINews #Tech",',
        '    "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",',
        '    "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],',
        '    "slides": [',
        '      {"text": "Slide 1 sentence...", "prompt": "visual prompt 1", "badge": "BREAKING AI"},',
        '      {"text": "Slide 2 sentence...", "prompt": "visual prompt 2", "badge": "NEURAL AGENTS"},',
        '      {"text": "Slide 3 sentence...", "prompt": "visual prompt 3", "badge": "INDUSTRY IMPACT"},',
        '      {"text": "Slide 4 sentence...", "prompt": "visual prompt 4", "badge": "FUTURE OUTLOOK"},',
        '      {"text": "Subscribe to FutureTech Pulse right now for daily breaking AI news!", "prompt": "futuristic neon subscribe button circuit background", "badge": "SUBSCRIBE NOW"}',
        '    ]',
        '  },',
        '  "long": {',
        f'    "title": "{clean_news_title[:80]} | FutureTech Pulse",',
        f'    "description": "Comprehensive deep dive into recent artificial intelligence developments: {clean_news_summary[:200]}",',
        '    "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",',
        '    "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 sentence...", "prompt": "visual prompt 1", "badge": "AI DEEP DIVE"},',
        '      {"text": "Slide 2 sentence...", "prompt": "visual prompt 2", "badge": "NEURAL TECH"},',
        '      {"text": "Slide 3 sentence...", "prompt": "visual prompt 3", "badge": "INNOVATION"},',
        '      {"text": "Slide 4 sentence...", "prompt": "visual prompt 4", "badge": "BENCHMARKS"},',
        '      {"text": "Slide 5 sentence...", "prompt": "visual prompt 5", "badge": "INTEGRATION"},',
        '      {"text": "Slide 6 sentence...", "prompt": "visual prompt 6", "badge": "ALIGNMENT"},',
        '      {"text": "Slide 7 sentence...", "prompt": "visual prompt 7", "badge": "FUTURE HORIZON"},',
        '      {"text": "Make sure to subscribe to FutureTech Pulse for daily comprehensive AI coverage!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}',
        '    ]',
        '  },',
        '  "learning": {',
        f'    "title": "AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",',
        f'    "description": "Master {learning_topic} step-by-step in this comprehensive 3-minute educational AI slideshow lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        f'      {{"text": "Welcome to FutureTech AI Academy. In this comprehensive 3-minute masterclass lesson, we are breaking down {learning_topic} step-by-step to understand its underlying technical architecture.", "prompt": "futuristic holographic academy classroom glowing neural diagram 8k", "badge": "LESSON OVERVIEW"}},',
        '      {"text": "To master this concept, we first examine how high-dimensional neural representations differ fundamentally from traditional algorithmic data pipelines in modern computing systems.", "prompt": "data flow matrix comparison traditional vs neural networks cyan", "badge": "CORE FOUNDATION"},',
        '      {"text": "At the core of this architecture lies an advanced encoder mechanism that transforms raw input tokens into mathematical vector embeddings within a multidimensional latent space.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},',
        '      {"text": "These mathematical vectors allow deep learning models to capture rich semantic relationships, contextual nuances, and long-range dependencies across thousands of dimensions simultaneously.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},',
        '      {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence, enabling dynamic information routing.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},',
        '      {"text": "By computing these attention matrix operations in parallel, high-performance GPU clusters scale computation across billions of parameters seamlessly during execution.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},',
        '      {"text": "During the model optimization phase, mathematical loss functions continuously evaluate predictions and guide gradient descent algorithms toward optimal parameter convergence.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},',
        '      {"text": "Backpropagation then calculates partial derivatives across network layers, updating synaptic weights systematically to maximize task accuracy and generalization performance.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "WEIGHT UPDATES"},',
        '      {"text": "In real-world deployment environments, this foundational framework enables autonomous AI agents to reason, plan multi-step actions, and execute complex workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "Furthermore, integrating specialized retrieval modules and tool-calling interfaces allows neural systems to reference external knowledge stores dynamically in real time.", "prompt": "retrieval augmented generation database search glowing cyan", "badge": "RETRIEVAL & TOOLS"},',
        '      {"text": "Understanding these architectural foundations gives engineers and tech creators a massive strategic advantage as artificial intelligence transforms global software development.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"},',
        '      {"text": "Subscribe to FutureTech Pulse right now for daily comprehensive 3-minute educational AI masterclasses and breaking technology lessons!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = chr(10).join(prompt_lines)

    # --- PROVIDER 1: Gemini API ---
    if gemini_key and genai:
        gemini_models = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
        for g_model in gemini_models:
            try:
                print(f"   [Provider 1] Gemini API trying model '{g_model}'...")
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                if response and response.text:
                    parsed = json.loads(response.text)
                    if "short" in parsed and "long" in parsed and "learning" in parsed:
                        print("   ✅ Successfully generated triple scripts via Gemini API!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini ({g_model}) note: {e}")

    # --- PROVIDER 2: Groq API ---
    if groq_key and Groq:
        groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "mixtral-8x7b-32768"]
        for q_model in groq_models:
            try:
                print(f"   [Provider 2] Groq API trying model '{q_model}'...")
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"}
                )
                if completion.choices:
                    parsed = json.loads(completion.choices[0].message.content)
                    if "short" in parsed and "long" in parsed and "learning" in parsed:
                        print("   ✅ Successfully generated triple scripts via Groq API!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Groq ({q_model}) note: {e}")

    print("   ⚠️ External LLM APIs busy/unreachable. Utilizing rich procedural script fallback engine...")
    return {
        "short": {
            "title": f"{clean_news_title[:60]} | #Shorts",
            "description": f"Quick breakdown of latest AI developments: {clean_news_summary[:150]}. #Shorts #AINews",
            "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",
            "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],
            "slides": [
                {"text": f"Breaking AI News: {clean_news_title}.", "prompt": "futuristic breaking news AI globe cyan 8k", "badge": "BREAKING AI"},
                {"text": f"{clean_news_summary[:140]}", "prompt": "neural network matrix data stream glowing blue", "badge": "BREAKTHROUGH"},
                {"text": "This innovation enables autonomous systems to reason, plan, and automate complex workflows.", "prompt": "autonomous AI agent working on digital interface", "badge": "INDUSTRY IMPACT"},
                {"text": "Tech leaders project rapid adoption across software engineering, creative design, and research.", "prompt": "future tech city skyline neural network glowing", "badge": "FUTURE OUTLOOK"},
                {"text": "Subscribe to FutureTech Pulse right now for daily breaking artificial intelligence updates!", "prompt": "futuristic neon subscribe button glowing circuit", "badge": "SUBSCRIBE NOW"}
            ]
        },
        "long": {
            "title": f"{clean_news_title[:80]} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {clean_news_summary}",
            "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",
            "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are analyzing a major milestone: {clean_news_title}.", "prompt": "futuristic newsroom holographic AI display 8k", "badge": "AI DEEP DIVE"},
                {"text": f"Looking into the details, {clean_news_summary}", "prompt": "glowing data nodes neural network architecture", "badge": "NEURAL TECH"},
                {"text": "This architectural breakthrough optimizes token processing speed while scaling computational efficiency.", "prompt": "supercomputer GPU cluster parallel processing neon", "badge": "INNOVATION"},
                {"text": "Benchmarking results confirm superior performance in reasoning, coding accuracy, and multi-step execution.", "prompt": "3d mathematical benchmark chart glowing cyan", "badge": "BENCHMARKS"},
                {"text": "Enterprise platforms are integrating these neural capabilities directly into production software pipelines.", "prompt": "cloud enterprise software architecture AI integration", "badge": "INTEGRATION"},
                {"text": "Researchers emphasize that safety alignment and robust guardrails remain crucial for autonomous deployment.", "prompt": "cybersecurity shield glowing AI safety alignment", "badge": "ALIGNMENT"},
                {"text": "Industry experts project that these neural systems will become the primary engine for software within the decade.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "Make sure to subscribe to FutureTech Pulse for daily comprehensive coverage of artificial intelligence!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",
            "description": f"Master the mechanics of {learning_topic} in this comprehensive 3-minute educational slideshow lesson.",
            "thumb_prompt": "glowing holographic AI agent brain learning diagram masterclass cyan neon 8k",
            "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this comprehensive 3-minute masterclass lesson, we are breaking down {learning_topic} step-by-step to understand its underlying technical architecture.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first examine how high-dimensional neural representations differ fundamentally from traditional algorithmic data pipelines in modern computing systems.", "prompt": f"data flow matrix comparison {learning_topic} glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the core of this architecture lies an advanced encoder mechanism that transforms raw input tokens into mathematical vector embeddings within a multidimensional latent space.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vectors allow deep learning models to capture rich semantic relationships, contextual nuances, and long-range dependencies across thousands of dimensions simultaneously.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence, enabling dynamic information routing.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By computing these attention matrix operations in parallel, high-performance GPU clusters scale computation across billions of parameters seamlessly during execution.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the model optimization phase, mathematical loss functions continuously evaluate predictions and guide gradient descent algorithms toward optimal parameter convergence.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "Backpropagation then calculates partial derivatives across network layers, updating synaptic weights systematically to maximize task accuracy and generalization performance.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "WEIGHT UPDATES"},
                {"text": "In real-world deployment environments, this foundational framework enables autonomous AI agents to reason, plan multi-step actions, and execute complex workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "Furthermore, integrating specialized retrieval modules and tool-calling interfaces allows neural systems to reference external knowledge stores dynamically in real time.", "prompt": "retrieval augmented generation database search glowing cyan", "badge": "RETRIEVAL & TOOLS"},
                {"text": "Understanding these architectural foundations gives engineers and tech creators a massive strategic advantage as artificial intelligence transforms global software development.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"},
                {"text": "Subscribe to FutureTech Pulse right now for daily comprehensive 3-minute educational AI masterclasses and breaking technology lessons!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
            ]
        }
    }

# ==========================================
# STEP 2: Natural Human Voice Synthesis Engine
# ==========================================
async def synthesize_slide_audio(text, output_file, voice="en-US-AndrewMultilingualNeural"):
    """
    Synthesizes voiceover audio using edge-tts with 5-attempt voice rotation
    and gTTS fallback. Applies natural rate/pitch modulation for human prosody.
    """
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-GuyNeural", "en-US-AvaMultilingualNeural"]
    
    if edge_tts:
        for attempt in range(5):
            chosen_voice = voices[attempt % len(voices)] if attempt > 0 else voice
            try:
                communicate = edge_tts.Communicate(speech_text, chosen_voice, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1}/5 note ({e}). Retrying...")
                await asyncio.sleep(1.2 * (attempt + 1))
                
    try:
        from gtts import gTTS
        tts = gTTS(text=sanitize_text(text), lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError(f"Failed to synthesize audio for text: '{text[:30]}...'")

def get_background_music(output_file="bg_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    print("🎵 Fetching background music track...")
    url = "https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception as e:
        print(f"   ⚠️ Music download note: {e}")
    return None

def generate_procedural_background(width, height, prompt="cybertech"):
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    colors = [(236, 72, 153, 110), (56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 110)]
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-260, y0-260, x0+260, y0+260], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(25))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 45):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 14))
    for x in range(0, width, 45):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 14))
    return img.convert("RGB")

# ==========================================
# STEP 3: High-CTR Viral Thumbnail Generator
# ==========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Flashy Thumbnail ({width}x{height}) -> {output_file}...")
    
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

    # Source 2: Unsplash Tech Photo Fallback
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

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

    # Dark Gradient Overlay for Typography Legibility
    draw_bg = PIL.ImageDraw.Draw(base_img)
    draw_bg.rectangle([0, 0, width, height], fill=(10, 15, 30, 130))

    # Outer Neon Glowing Border
    draw_bg.rectangle([12, 12, width-12, height-12], outline=(56, 189, 248), width=8)

    # Top Pill Badge
    font_badge = get_font(32 if is_short else 30)
    font_hook = get_font(72 if is_short else 68)
    font_footer = get_font(24 if is_short else 22)

    badge_str = f"🔥 {badge_text.upper()}"
    bw = get_text_width(font_badge, badge_str)
    draw_bg.rectangle([50, 45, 70 + bw, 105], fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    draw_bg.text((60, 58), badge_str, font=font_badge, fill=(255, 255, 255))

    # Extract 3-Word Viral Hook
    words = sanitize_text(title_text).split()
    short_words = words[:4] if len(words) >= 4 else words
    mid = max(1, len(short_words) // 2)
    line1 = " ".join(short_words[:mid]).upper()
    line2 = " ".join(short_words[mid:]).upper()

    y_pos = 220 if is_short else 180
    for line in [line1, line2]:
        if not line:
            continue
        lw = get_text_width(font_hook, line)
        x_center = (width - lw) // 2
        
        # High-Contrast Background Box
        draw_bg.rectangle([x_center - 20, y_pos - 10, x_center + lw + 20, y_pos + 85], fill=(15, 23, 42, 240), outline=(250, 204, 21), width=3)
        
        # Heavy Text Stroke / Drop Shadow
        for dx in [-3, 0, 3]:
            for dy in [-3, 0, 3]:
                draw_bg.text((x_center + dx, y_pos + dy), line, font=font_hook, fill=(0, 0, 0))
                
        # Main Flashy Yellow Text
        draw_bg.text((x_center, y_pos), line, font=font_hook, fill=(250, 204, 21))
        y_pos += 105

    # Footer On-Screen Attribution & Legal Notice
    footer_text = f"PRESENTER: AI ANCHOR • FUTURETECH PULSE • FAIR USE (17 U.S.C. § 107)"
    fw = get_text_width(font_footer, footer_text)
    draw_bg.rectangle([(width - fw)//2 - 15, height - 80, (width + fw)//2 + 15, height - 35], fill=(30, 41, 59, 240), outline=(56, 189, 248), width=2)
    draw_bg.text(((width - fw)//2, height - 68), footer_text, font=font_footer, fill=(255, 255, 255))

    final_thumb = base_img.convert("RGB")
    final_thumb.save(output_file)
    return output_file

# ==========================================
# STEP 4: Motion-Animated Interactive Video Engine
# ==========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(40 if is_short else 44)
    font_badge = get_font(32 if is_short else 34)

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        # 1. Synthesize voiceover audio for this slide
        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, voice="en-US-AndrewMultilingualNeural"))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 5.0)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # 2. Multi-Source AI Image Fetcher (Unique Image Per Slide)
        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, vibrant cyberpunk lighting 3d render 8k cinematic quality")
        img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        img_path = f"slide_{prefix}_{idx}.png"

        base_img = None
        try:
            res = requests.get(img_url, timeout=8)
            if res.status_code == 200 and len(res.content) > 5000:
                with open(img_path, "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
        except Exception:
            pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt)

        base_img.save(img_path)

        # 3. Dynamic Motion Frame Generator with Word-by-Word Highlight Captions & Dynamic HUD
        words = slide_text.split()
        max_chars_per_line = 24 if is_short else 48
        lines = []
        curr_line = []
        for word in words:
            curr_line.append(word)
            if len(" ".join(curr_line)) > max_chars_per_line:
                lines.append(curr_line[:-1])
                curr_line = [word]
        if curr_line:
            lines.append(curr_line)

        is_final_slide = (idx == len(slides) - 1)

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, final_slide=is_final_slide):
            progress = min(t / max(dur, 0.1), 1.0)
            
            # Ken Burns Continuous Motion Zoom & Pan
            scale = 1.0 + 0.16 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (25 * progress))
            crop_y = int(((h_scaled - h) // 2) + (15 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            # Overlay Canvas
            overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            # Animated HUD Laser Scanline
            scan_y = int((t * 240) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 120), width=3)

            if is_short:
                # Top Badge
                draw.rectangle([(60, 120), (1020, 210)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((90, 148), badge[:30].upper(), fill=(56, 189, 248), font=font_badge)

                # AI Content Transparency Badge
                draw.rectangle([(620, 50), (1020, 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((640, 70), "[AI-GENERATED MEDIA]", fill=(244, 63, 94), font=get_font(22))

                # Caption Container Panel
                draw.rectangle([(50, 1200), (1030, 1680)], fill=(10, 15, 30, 225), outline=(168, 85, 247), width=3)

                # Word-by-Word Highlight Animation
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 1230
                word_counter = 0
                for line_words in lines[:7]:
                    x = 80
                    for w_text in line_words:
                        clean_w = re.sub(r'[^\w]', '', w_text).lower()
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 56

                # Bottom Pulsing CTA Bar
                cta_bg = (236, 72, 153) if final_slide else (56, 189, 248)
                draw.rectangle([(50, 1710), (1030, 1820)], fill=(*cta_bg, 240), outline=(255, 255, 255), width=3)
                cta_text = "👉 SUBSCRIBE RIGHT NOW FOR DAILY AI NEWS!" if final_slide else "SUBSCRIBE FOR DAILY AI NEWS"
                draw.text((120, 1745), cta_text, fill=(15, 23, 42), font=get_font(32))

            else: # Widescreen 16:9
                # Top Badge
                draw.rectangle([(80, 45), (780, 115)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((110, 68), f"FUTURETECH PULSE | {badge[:28].upper()}", fill=(56, 189, 248), font=font_badge)

                # AI Content Transparency Badge
                draw.rectangle([(1420, 45), (1840, 105)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((1440, 65), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(24))

                # Caption Container Panel
                panel_h = min(300, len(lines) * 60 + 50)
                y_panel = 680
                draw.rectangle([(80, y_panel), (1840, y_panel + panel_h)], fill=(10, 15, 30, 225), outline=(168, 85, 247), width=3)

                # Word-by-Word Highlight Animation
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = y_panel + 25
                word_counter = 0
                for line_words in lines[:5]:
                    x = 110
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

                # Bottom Pulsing CTA Bar
                cta_bg = (236, 72, 153) if final_slide else (56, 189, 248)
                draw.rectangle([(80, 980), (1840, 1045)], fill=(*cta_bg, 240), outline=(255, 255, 255), width=2)
                cta_text = "👉 SUBSCRIBE TO FUTURETECH PULSE FOR DAILY IN-DEPTH AI MASTERCLASSES!" if final_slide else "SUBSCRIBE FOR DAILY IN-DEPTH AI COVERAGE"
                draw.text((380 if final_slide else 520, 998), cta_text, fill=(15, 23, 42), font=get_font(30))

            # Bottom Moving Progress Bar
            bar_y = h - 20 if is_short else h - 14
            draw.rectangle([(0, bar_y), (int(w * progress), bar_y + 14)], fill=(250, 204, 21))

            final_frame = PIL.Image.alpha_composite(cropped, overlay).convert("RGB")
            return np.array(final_frame.convert("RGB"))

        scene_clip = VideoClip(make_animated_frame, duration=slide_dur)
        scene_clip = scene_clip.set_audio(slide_audio)
        slide_clips.append(scene_clip)

    # 4. Concatenate all synchronized motion slide clips
    full_video = concatenate_videoclips(slide_clips, method="compose")

    if bg_music_file:
        try:
            total_dur = full_video.duration
            bg_music = AudioFileClip(bg_music_file).volumex(0.07).set_duration(total_dur)
            final_audio = CompositeAudioClip([full_video.audio, bg_music])
            full_video = full_video.set_audio(final_audio)
        except Exception as e:
            print(f"   ⚠️ Music overlay note: {e}")

    full_video.write_videofile(output_file, fps=24, codec="libx264", audio_codec="aac")
    print(f"   ✅ Motion-Animated Video rendered ({full_video.duration:.1f}s): {output_file}")
    return output_file

# ==========================================
# STEP 5: YouTube API Uploader
# ==========================================
def upload_to_youtube(video_file, title, description, tags, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f"🚀 Uploading {video_file} to YouTube | Title: '{clean_title}'...")
    
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")
    
    if not all([client_id, client_secret, refresh_token]):
        print("⚠️ YouTube OAuth credentials not fully set in environment. Skipping live upload step.")
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    
    youtube = build("youtube", "v3", credentials=creds)
    
    legal_disclosure = (
        "📌 LEGAL STATEMENT & FAIR USE COMPLIANCE:\n"
        "This video presents an original, transformative news synthesis, commentary, and educational breakdown of recent AI developments under 17 U.S.C. Section 107 (Fair Use).\n\n"
        "🤖 AI PRODUCTION DISCLAIMER:\n"
        "Produced with automated AI synthesis, human-guided script engineering, and motion graphics for educational and research purposes.\n"
    )
    full_description = f"{clean_desc[:3800]}\n\n{legal_disclosure}"

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": build_viral_tags(clean_title, tags),
            "categoryId": "28"
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }
    
    media = MediaFileUpload(video_file, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    
    try:
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")
                
        video_id = response.get("id")
        print(f"🎉 SUCCESS! Published live to YouTube: https://youtu.be/{video_id}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                print(f"🖼️ Setting custom thumbnail for Video ID {video_id}...")
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   ✅ Custom thumbnail published successfully!")
            except Exception as e:
                print(f"   ⚠️ Could not set thumbnail ({e}). Ensure channel is phone-verified.")

        return video_id

    except HttpError as e:
        if "uploadLimitExceeded" in str(e):
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Uploads paused for 24 hours.")
        else:
            print(f"⚠️ YouTube API Error ({e.resp.status}): {e}")
        return None
    except Exception as e:
        print(f"⚠️ Upload Exception: {e}")
        return None

# ==========================================
# MAIN EXECUTION ROUTINE
# ==========================================
if __name__ == "__main__":
    pkg = generate_triple_scripts()
    
    # 1. Render & Upload Short Video (9:16 Vertical, derived from Main News)
    print("\n--- 1. GENERATING YOUTUBE SHORT VIDEO (9:16 VERTICAL) ---")
    short_data = pkg["short"]
    short_slides = short_data.get("slides", [])
    
    thumb_short = generate_thumbnail(
        short_data["title"], 
        "BREAKING SHORTS", 
        short_data.get("thumb_prompt", "futuristic AI brain cybernetic neon"), 
        is_short=True, 
        output_file="thumb_short.png"
    )
    
    short_file = render_multislide_video(
        short_data["title"], 
        short_slides, 
        is_short=True, 
        output_file="short_video.mp4"
    )
    upload_to_youtube(short_file, short_data["title"], short_data["description"], short_data["tags"], thumbnail_file=thumb_short)
    
    # 2. Render & Upload Main AI News Video (16:9 Widescreen)
    print("\n--- 2. GENERATING MAIN AI NEWS VIDEO (16:9 WIDESCREEN) ---")
    long_data = pkg["long"]
    long_slides = long_data.get("slides", [])
    
    thumb_long = generate_thumbnail(
        long_data["title"], 
        "AI BREAKTHROUGH", 
        long_data.get("thumb_prompt", "supercomputer server matrix glowing cyan AI brain"), 
        is_short=False, 
        output_file="thumb_long.png"
    )
    
    long_file = render_multislide_video(
        long_data["title"], 
        long_slides, 
        is_short=False, 
        output_file="long_video.mp4"
    )
    upload_to_youtube(long_file, long_data["title"], long_data["description"], long_data["tags"], thumbnail_file=thumb_long)

    # 3. Render & Upload Separate AI Learning Masterclass Video (16:9 Widescreen, 3+ Mins)
    print("\n--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN, 3+ MINS) ---")
    learning_data = pkg["learning"]
    learning_slides = learning_data.get("slides", [])
    
    thumb_learning = generate_thumbnail(
        learning_data["title"], 
        "AI MASTERCLASS", 
        learning_data.get("thumb_prompt", "glowing holographic AI neural diagram classroom masterclass"), 
        is_short=False, 
        output_file="thumb_learning.png"
    )
    
    learning_file = render_multislide_video(
        learning_data["title"], 
        learning_slides, 
        is_short=False, 
        output_file="learning_video.mp4"
    )
    upload_to_youtube(learning_file, learning_data["title"], learning_data["description"], learning_data["tags"], thumbnail_file=thumb_learning)
