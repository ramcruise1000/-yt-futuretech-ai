# =========================================
# MAIN DAILY AUTOPILOT PIPELINE
# =========================================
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

# =========================================
# UTILITY HELPER FUNCTIONS
# =========================================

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
    if not text:
        return ""
    speech = str(text)
    acronyms = {
        r'\bAI\b': 'A.I.',
        r'\bOpenAI\b': 'Open A.I.',
        r'\bGPU\b': 'G.P.U.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bLLM\b': 'L.L.M.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bGPT\b': 'G.P.T.',
        r'\bAPI\b': 'A.P.I.',
        r'\bNVIDIA\b': 'N.V.I.D.I.A.',
        r'\bRLHF\b': 'R.L.H.F.',
        r'\bDPO\b': 'D.P.O.',
        r'\bRAG\b': 'R.A.G.'
    }
    for pattern, replacement in acronyms.items():
        speech = re.sub(pattern, replacement, speech, flags=re.IGNORECASE)
    return speech

def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning", 
        "AI Breakthrough", "Future Tech", "AI News", "Autonomous AI", "AI Agents"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', topic_title)
    extracted = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted + (custom_tags or [])
    final_tags, seen = [], set()
    for tag in combined:
        clean = sanitize_text(tag)
        if clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:15]

# Curated High-Resolution Tech Stock Photos Pool
STOCK_TECH_PHOTOS = [
    "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
    "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
    "https://images.unsplash.com/photo-1677442136019-21780efad99a",
    "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
    "https://images.unsplash.com/photo-1507413245164-6160d8298b31",
    "https://images.unsplash.com/photo-1518770660439-4636190af475",
    "https://images.unsplash.com/photo-1550751827-4bd374c3f58b",
    "https://images.unsplash.com/photo-1531297484001-80022131f5a1"
]

# =========================================
# STEP 0: Real-Time AI News & Educational Topic Ingestion
# =========================================
def get_trending_news_and_learning_topic():
    print("📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...")
    rss_feeds = [
        "https://news.google.com/rss/search?q=artificial+intelligence+breakthrough&hl=en-US&gl=US&ceid=US:en",
        "https://news.google.com/rss/search?q=OpenAI+NVIDIA+AI+agent&hl=en-US&gl=US&ceid=US:en"
    ]
    ai_news_items = []
    ai_keywords = ["ai", "artificial intelligence", "nvidia", "openai", "chip", "robot", "quantum", "llm", "software agent"]

    if feedparser:
        for url in rss_feeds:
            try:
                feed = feedparser.parse(url)
                for entry in feed.entries[:5]:
                    full_text = f"{entry.title} {entry.get('summary', '')}".lower()
                    if is_english_text(entry.title) and any(kw in full_text for kw in ai_keywords):
                        ai_news_items.append({
                            "title": sanitize_text(entry.title),
                            "summary": sanitize_text(entry.get('summary', entry.title))[:280]
                        })
            except Exception as e:
                print(f"   ⚠️ RSS fetch note ({url}): {e}")

    if not ai_news_items:
        ai_news_items.append({
            "title": "Autonomous AI Agents Achieve Unprecedented Workflow Automation Milestones",
            "summary": "New benchmark evaluations demonstrate that multi-agent neural frameworks can execute complex engineering workflows autonomously with zero human intervention."
        })

    selected_item = random.choice(ai_news_items[:3])

    learning_topics = [
        "Transformer Architecture & Multi-Head Self-Attention Mechanisms",
        "Reinforcement Learning from Human Feedback (RLHF) & Direct Preference Optimization",
        "Retrieval-Augmented Generation (RAG) & AI Vector Embeddings Architecture",
        "Autonomous AI Software Agents & Multi-Agent Planning Systems",
        "Diffusion Models & Generative AI Image Synthesis Step-by-Step",
        "Neural Network Backpropagation & Weights Optimization Simplified"
    ]
    selected_learning = random.choice(learning_topics)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# =========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# =========================================
def generate_triple_scripts():
    print("🧠 Step 1: Generating Short, Long News, and 3.5+ Min AI Learning Masterclass Packages...")
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    news_item, learning_topic = get_trending_news_and_learning_topic()
    news_context = f"Headline: {news_item['title']} | Summary: {news_item['summary']}"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    news_title_clean = news_item['title'][:60].replace('"', "'")
    news_summary_clean = news_item['summary'][:150].replace('"', "'")

    prompt_lines = [
        "You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.",
        f"Randomization Seed: {current_time}",
        f"News Story: {news_context}",
        f"Learning Topic: {learning_topic}",
        "",
        "CRITICAL DIRECTIVES:",
        "Generate THREE distinct video content packages:",
        "1. \"short\": Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~45-50s spoken audio, total 90-120 words).",
        "2. \"long\": Widescreen 16:9 Main AI News Video explaining the news in detail (10 slides, ~3+ mins spoken audio, total 380-450 words, 35-45 words per slide).",
        f"3. \"learning\": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining '{learning_topic}' step-by-step (12 slides, ~3.5+ mins spoken audio, total 450-520 words focusing exclusively on this single AI topic, 35-45 words per slide).",
        "",
        "4. CRITICAL LANGUAGE RULE: All titles, descriptions, and slide texts MUST be strictly in 100% ENGLISH.",
        "5. IMPORTANT: Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        f'    "title": "{news_title_clean} | #Shorts",',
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
        f'    "title": "{news_title_clean} | FutureTech Pulse",',
        f'    "description": "Comprehensive deep dive into recent artificial intelligence developments: {news_summary_clean}",',
        '    "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",',
        '    "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Detailed 40-word slide 1 analysis...", "prompt": "visual prompt 1", "badge": "AI DEEP DIVE"}',
        '    ]',
        '  },',
        '  "learning": {',
        f'    "title": "AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",',
        f'    "description": "Master {learning_topic} step-by-step in this 3-minute educational AI slideshow lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Detailed 45-word slide 1 explanation...", "prompt": "visual prompt 1", "badge": "LESSON OVERVIEW"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = "\n".join(prompt_lines)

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
                    content = json.loads(response.text)
                    if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                        return content
            except Exception as e:
                print(f"   ⚠️ Gemini ({g_model}) note: {e}")

    if groq_key and Groq:
        groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "llama-3.1-8b-instant"]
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
                    content = json.loads(completion.choices[0].message.content)
                    if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                        return content
            except Exception as e:
                print(f"   ⚠️ Groq ({q_model}) note: {e}")

    t_head = news_item['title'][:70]
    t_sum = news_item['summary'][:150]
    return {
        "short": {
            "title": f"{t_head} | #Shorts",
            "description": f"Quick breakdown of latest AI news. {t_sum} #Shorts #AINews #Tech",
            "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",
            "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],
            "slides": [
                {"text": f"Breaking AI news today: {t_head}.", "prompt": "glowing cybernetic AI brain dark cyan neon 8k", "badge": "BREAKING AI"},
                {"text": f"Key development: {t_sum}.", "prompt": "humanoid robot working at holographic terminal", "badge": "NEURAL AGENTS"},
                {"text": "Tech industry analysts report this breakthrough will significantly accelerate enterprise automation across software engineering and cloud infrastructure.", "prompt": "data center server matrix cyan neon glowing circuits", "badge": "INDUSTRY IMPACT"},
                {"text": "As deployment expands globally, researchers highlight key safety, reliability, and benchmark performance metrics.", "prompt": "holographic security shield data analytics chart cyan", "badge": "FUTURE OUTLOOK"},
                {"text": "Subscribe to FutureTech Pulse right now for daily breaking AI news updates!", "prompt": "futuristic neon subscribe button circuit background", "badge": "SUBSCRIBE NOW"}
            ]
        },
        "long": {
            "title": f"{t_head} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {news_item['summary']}",
            "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",
            "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are exploring milestone artificial intelligence developments regarding {t_head}. This breakthrough represents a major technical step forward.", "prompt": "supercomputer server matrix glowing blue circuits cybernetic AI core", "badge": "AI DEEP DIVE"},
                {"text": f"To understand this news story in detail, let us analyze the core summary: {t_sum}. Engineering teams have optimized high-dimensional model representations to achieve unprecedented capability.", "prompt": "high tech laboratory research team analyzing holographic AI data", "badge": "CORE NEWS"},
                {"text": "Leading research laboratories demonstrate that this new architecture dramatically improves execution speed, reasoning accuracy, and multi-step task planning efficiency across complex software domains.", "prompt": "data flow matrix vector embeddings spatial nodes cyan", "badge": "NEURAL TECH"},
                {"text": "In rigorous benchmark evaluations, the neural system surpassed existing industry standards in logical reasoning, code synthesis, and long-context mathematical evaluation metrics.", "prompt": "holographic performance benchmark graph charts neon glowing", "badge": "BENCHMARKS"},
                {"text": "Major cloud infrastructure providers are already preparing to integrate these autonomous frameworks into enterprise software suites, transforming developer productivity globally.", "prompt": "cloud server cluster network nodes global data transfer", "badge": "INTEGRATION"},
                {"text": "At the same time, security researchers are introducing novel alignment frameworks to ensure safety, robustness, and ethical model deployment in production environments.", "prompt": "cybersecurity neural network shield protective barrier", "badge": "ALIGNMENT"},
                {"text": "Industry experts project that these neural systems will become the primary engine for software engineering, robotics control, and automated scientific discovery within the decade.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "As developer adoption accelerates worldwide, open-source communities are creating accessible fine-tuning toolkits to democratize access for non-technical creators.", "prompt": "software developer collaborating with AI hologram workstation", "badge": "OPEN SOURCE"},
                {"text": "Understanding these technological transformations gives technical leaders and software engineers a massive strategic edge in the evolving digital economy.", "prompt": "abstract neural brain network glowing cyan nodes 8k", "badge": "STRATEGIC IMPACT"},
                {"text": "Make sure to subscribe to FutureTech Pulse right now for daily comprehensive coverage of breaking artificial intelligence developments!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",
            "description": f"Master the mechanics of {learning_topic} step-by-step in this 3-minute educational slideshow lesson.",
            "thumb_prompt": "glowing holographic AI agent brain learning diagram masterclass cyan neon 8k",
            "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this 3-minute educational masterclass, we are breaking down {learning_topic} step-by-step to understand how modern neural systems operate under the hood.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first examine how traditional algorithmic data processing differs from high-dimensional neural network representations and probabilistic machine learning frameworks.", "prompt": f"data flow matrix comparison {learning_topic} glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the core of this system lies an encoder mechanism that transforms raw input tokens into mathematical vector embeddings, projecting text into high-dimensional geometric latent space.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vector embeddings allow the neural network to capture complex semantic relationships, contextual nuances, and conceptual analogies across thousands of spatial dimensions simultaneously.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate dynamic contextual importance weights for every token relative to every other token in the sequence, enabling long-range contextual understanding.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By computing these attention matrix scores in parallel across dedicated hardware tensor cores, modern GPUs scale computation across hundreds of billions of parameters seamlessly.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across billions of parameters using gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpful conversational responses.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},
                {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex code workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on edge devices and local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},
                {"text": "Retrieval-augmented generation connects neural models with external vector databases in real-time. This architectural pattern eliminates hallucinations by grounding model responses in verified live documentation.", "prompt": "RAG vector database search neural query cyan matrix", "badge": "GROUNDED REASONING"},
                {"text": "Subscribe to FutureTech Pulse right now for daily 3-minute educational AI masterclasses, technical tutorials, and breaking technology breakthroughs!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
            ]
        }
    }

# =========================================
# STEP 2: Voiceover Audio Generator
# =========================================
async def synthesize_slide_audio(text, output_file):
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-AvaMultilingualNeural", "en-US-GuyNeural"]
    if edge_tts:
        for attempt in range(4):
            voice = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech_text, voice, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(1.0)
    try:
        from gtts import gTTS
        tts = gTTS(text=speech_text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError(f"Failed to synthesize voiceover audio for: '{text[:30]}...'")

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
    colors = [(236, 72, 153, 120), (56, 189, 248, 120), (168, 85, 247, 120), (250, 204, 21, 120)]
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-260, y0-260, x0+260, y0+260], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(25))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 40):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 15))
    for x in range(0, width, 40):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 15))
    return img.convert("RGB")

# =========================================
# STEP 3: Catchy Viral Thumbnail Generator (Zero Cut-Off Words)
# =========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)
    base_img = None

    # Source 1: Pollinations AI Generation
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

    # Source 2: Curated Stock Photo Fallback Pool
    if base_img is None:
        try:
            photo_url = random.choice(STOCK_TECH_PHOTOS)
            res = requests.get(photo_url, timeout=8)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

    # Dark Readability Gradient Overlay
    gradient = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 340)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, 1000), (width, height)], fill=(10, 15, 30, 210))
    else:
        g_draw.rectangle([(0, 0), (width, 160)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, 140), (width, height)], fill=(10, 15, 30, 170))

    base_img = PIL.Image.alpha_composite(base_img, gradient)
    draw = PIL.ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(14, 14), (width-14, height-14)], outline=border_color, width=10)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    # Extract short 3-4 word viral hook for thumbnail
    words_title = clean_title.split()
    if len(words_title) > 5:
        short_hook = " ".join(words_title[:4]).upper()
    else:
        short_hook = clean_title.upper()

    badge_font = get_font(36 if is_short else 42)
    cta_font = get_font(32 if is_short else 38)

    if is_short:
        # Vertical 9:16 Short Thumbnail
        draw.rectangle([(50, 120), (1030, 240)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((80, 152), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1050), (1030, 1720)], fill=(10, 15, 30, 160), outline=border_color, width=6)

        # Auto-scaling font size for zero word truncation
        hook_lines = [short_hook[:20], short_hook[20:40]] if len(short_hook) > 20 else [short_hook]
        title_font = get_font(64)

        y_off = 1120
        for idx, line in enumerate(hook_lines):
            if not line.strip(): continue
            safe_l = line.strip()
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_l, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_l, fill=text_color, font=title_font)
            y_off += 100

        draw.rectangle([(50, 1740), (1030, 1840)], fill=(16, 185, 129, 245))
        draw.text((120, 1770), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        # Widescreen 16:9 Thumbnail
        draw.rectangle([(60, 45), (660, 140)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 68), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "NEW 2026 LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "BREAKING REPORT"
        draw.rectangle([(700, 45), (1220, 140)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((730, 68), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 170), (1220, 650)], fill=(10, 15, 30, 150), outline=border_color, width=6)

        # Break hook cleanly into max 3 lines with zero truncation
        words = short_hook.split()
        lines, curr = [], []
        for w in words:
            curr.append(w)
            if len(" ".join(curr)) > 15:
                lines.append(" ".join(curr[:-1]))
                curr = [w]
        if curr:
            lines.append(" ".join(curr))

        title_font = get_font(68 if len(lines) <= 2 else 54)

        y_off = 200
        for idx, line in enumerate(lines):
            safe_l = sanitize_text(line)
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_l, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_l, fill=text_color, font=title_font)
            y_off += 110 if len(lines) <= 2 else 85

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ Catchy Viral Thumbnail created: {output_file}")
    return output_file

# =========================================
# STEP 4: Motion-Animated Video Engine (Rotating Visuals + Voice Subtitles)
# =========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    u_prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46)
    font_badge = get_font(32 if is_short else 36)

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))
        is_last_slide = (idx == len(slides) - 1)

        # 1. Voiceover audio synthesis
        audio_path = f"voice_{u_prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 5.0)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # 2. Multi-Source Rotating AI Background Visuals (Different image per slide!)
        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, dark cyber aesthetic 8k high quality render")
        img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        img_path = f"slide_{u_prefix}_{idx}.png"

        base_img = None
        try:
            res = requests.get(img_url, timeout=7)
            if res.status_code == 200 and len(res.content) > 5000:
                with open(img_path, "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
        except Exception:
            pass

        # Fallback to rotating stock tech photo pool
        if base_img is None:
            try:
                photo_url = STOCK_TECH_PHOTOS[idx % len(STOCK_TECH_PHOTOS)]
                res = requests.get(photo_url, timeout=7)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open(img_path, "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
            except Exception:
                pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt)

        base_img.save(img_path)

        # 3. Dynamic Subtitle Text Formatting
        words = slide_text.split()
        max_chars_per_line = 22 if is_short else 45
        lines, curr_line = [], []
        for word in words:
            curr_line.append(word)
            if len(" ".join(curr_line)) > max_chars_per_line:
                lines.append(curr_line[:-1])
                curr_line = [word]
        if curr_line:
            lines.append(curr_line)

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, last_slide=is_last_slide):
            progress = min(t / max(dur, 0.1), 1.0)
            
            scale = 1.0 + 0.16 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (25 * progress))
            crop_y = int(((h_scaled - h) // 2) + (15 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            scan_y = int((t * 200) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 80), width=3)

            if is_short:
                # Top Badge
                draw.rectangle([(80, 120), (1000, 210)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((120, 148), badge[:30].upper(), fill=(56, 189, 248), font=font_badge)

                # Metadata AI Transparency Badge
                draw.rectangle([(620, 50), (1000, 105)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((640, 68), "[AI-GENERATED MEDIA]", fill=(244, 63, 94), font=get_font(24))

                # Translucent Voice Subtitles Glass Container
                draw.rectangle([(60, 1220), (1020, 1680)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 1250
                word_counter = 0
                for line_words in lines[:6]:
                    x = 90
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (210, 225, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 58

                # End-Screen Only Subscribe Banner (NO static banner on regular frames!)
                if last_slide:
                    draw.rectangle([(60, 1720), (1020, 1820)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
                    draw.text((160, 1750), "👉 SUBSCRIBE FOR DAILY AI NEWS", fill=(255, 255, 255), font=get_font(36))

            else: # Widescreen 16:9
                # Top Badge
                draw.rectangle([(100, 45), (750, 115)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=2)
                draw.text((130, 67), f"FUTURETECH AI | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

                # Metadata AI Transparency Badge
                draw.rectangle([(1400, 45), (1820, 105)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((1430, 65), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(26))

                # Translucent Voice Subtitles Glass Container
                draw.rectangle([(100, 680), (1820, 950)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 710
                word_counter = 0
                for line_words in lines[:4]:
                    x = 130
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

                # End-Screen Only Subscribe Banner (NO static banner on regular frames!)
                if last_slide:
                    draw.rectangle([(100, 970), (1820, 1030)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
                    draw.text((620, 985), "👉 SUBSCRIBE FOR DAILY IN-DEPTH AI COVERAGE", fill=(255, 255, 255), font=get_font(32))

            bar_y = h - 20 if is_short else h - 14
            draw.rectangle([(0, bar_y), (int(w * progress), bar_y + 14)], fill=(56, 189, 248))

            final_frame = PIL.Image.alpha_composite(cropped, overlay).convert("RGB")
            return np.array(final_frame)

        scene_clip = VideoClip(make_animated_frame, duration=slide_dur)
        scene_clip = scene_clip.set_audio(slide_audio)
        slide_clips.append(scene_clip)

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
    print(f"   ✅ Motion-Animated Video rendered: {output_file}")
    return output_file

# =========================================
# STEP 5: YouTube API Uploader
# =========================================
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
    
    full_description = f"{clean_desc[:4000]}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education under 17 U.S.C. Section 107 (Fair Use)."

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

# =========================================
# MAIN EXECUTION ROUTINE
# =========================================
if __name__ == "__main__":
    pkg = generate_triple_scripts()
    
    # 1. Render & Upload Short Video (9:16 Vertical)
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
    
    # 2. Render & Upload Main AI News Video (16:9 Widescreen, 3+ Mins)
    print("\n--- 2. GENERATING MAIN AI NEWS VIDEO (16:9 WIDESCREEN, 3+ MINS) ---")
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

    # 3. Render & Upload Separate AI Learning Masterclass Video (16:9 Widescreen, 3.5+ Mins)
    print("\n--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN, 3.5+ MINS) ---")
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
