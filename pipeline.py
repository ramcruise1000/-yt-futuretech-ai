# =========================================
# PIPELINE.PY: MAIN 3-PACKAGE AI AUTOMATION PIPELINE
# =========================================
import unicodedata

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

import os
import re
import json
import time
import random
import asyncio
import warnings
import math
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

# Helper function to load crisp system TTF fonts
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

# Helper function to calculate text width safely
def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

# Helper function to sanitize text strictly for PIL & YouTube API
def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

# Acronym & Speech Prosody Formatter
def prepare_speech_text(text):
    if not text:
        return ""
    clean = str(text)
    replacements = {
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
    }
    for pattern, repl in replacements.items():
        clean = re.sub(pattern, repl, clean)
    return clean

# Multi-Tier SEO Tag Generator
def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning", 
        "AI Breakthrough", "Future Tech", "AI News", "Autonomous AI", "AI Masterclass"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', str(topic_title))
    extracted = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = tag.strip()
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
                    if is_english_text(title) and len(title) > 15:
                        news_items.append({
                            "title": title,
                            "summary": summary[:280],
                            "link": entry.get("link", "https://news.google.com")
                        })
            except Exception as e:
                print(f"   ⚠️ RSS feed note: {e}")

    if not news_items:
        news_items.append({
            "title": "New Autonomous AI Framework Shocks Software Developers with 10X Speedup",
            "summary": "Next-generation agentic AI architectures achieve multi-step reasoning capabilities, executing complex programming workflows autonomously.",
            "link": "https://techcrunch.com/category/artificial-intelligence/"
        })

    selected_item = random.choice(news_items[:3])

    learning_topics = [
        "Transformer Architecture & Multi-Head Self-Attention Mechanisms",
        "Autonomous AI Agents & Multi-Agent LangGraph Frameworks",
        "Large Language Model Fine-Tuning & Direct Preference Optimization",
        "Retrieval-Augmented Generation & Vector Space Embeddings",
        "Generative Diffusion Models & Neural Latent Space Sampling",
        "Reinforcement Learning from Human Feedback & Reward Model Tuning",
        "Quantization & Efficient Inference with LLaMA Models"
    ]
    selected_learning = random.choice(learning_topics)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# ==========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# ==========================================
def generate_triple_scripts():
    print("🧠 Step 1: Generating Short, Long News, and 3+ Min AI Learning Masterclass Packages...")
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
        '2. "long": Widescreen 16:9 Main AI News Video explaining the latest news in detail (8 slides, ~1.5-2 mins spoken audio, total 250-300 words).',
        f'3. "learning": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining {learning_topic} step-by-step (12 slides, ~3 to 3.5 mins spoken audio, total 420-500 words with 3-4 detailed sentences per slide).',
        "4. CRITICAL LANGUAGE RULE: All titles, descriptions, and slide texts MUST be strictly in 100% ENGLISH.",
        "",
        "IMPORTANT: Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        '    "title": "' + clean_news_title[:60] + ' | #Shorts",',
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
        '    "title": "' + clean_news_title[:80] + ' | FutureTech Pulse",',
        '    "description": "Comprehensive deep dive into recent artificial intelligence developments: ' + clean_news_summary[:200] + '",',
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
        '    "title": "AI EXPLAINED: ' + str(learning_topic) + ' (3-Min Masterclass) | FutureTech Pulse",',
        '    "description": "Master ' + str(learning_topic) + ' step-by-step in this 3-minute educational AI masterclass lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Welcome to FutureTech AI Academy. In this 3-minute masterclass lesson, we are breaking down ' + str(learning_topic) + ' step-by-step. Understanding this concept is essential for mastering modern artificial intelligence.", "prompt": "futuristic holographic academy classroom glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},',
        '      {"text": "To understand this concept deeply, we first compare traditional deterministic software algorithms with high-dimensional neural representations. Traditional programs follow rigid hardcoded logic, whereas neural architectures learn complex mathematical relationships directly from raw training data.", "prompt": "data flow matrix comparison traditional vs neural networks cyan", "badge": "CORE FOUNDATION"},',
        '      {"text": "At the heart of modern artificial intelligence lies high-dimensional vector representations. Every input token is mapped into a dense continuous embedding space, capturing subtle semantic relationships across thousands of mathematical dimensions simultaneously.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},',
        '      {"text": "Multi-head self-attention mechanisms calculate dynamic contextual weights for every token in a sequence. By processing these attention scores in parallel across dedicated GPU clusters, models understand long-range dependencies with unprecedented speed and accuracy.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},',
        '      {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across billions of parameters using gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},',
        '      {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpful conversational responses.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},',
        '      {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex code workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on edge devices and local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},',
        '      {"text": "Retrieval-augmented generation connects neural models with external vector databases in real-time. This architectural pattern eliminates hallucinations by grounding model responses in verified live documentation.", "prompt": "RAG vector database search neural query cyan matrix", "badge": "GROUNDED REASONING"},',
        '      {"text": "As multimodal architectures integrate vision, audio, and robotics control natively, artificial intelligence is transforming every domain of software engineering and industry globally.", "prompt": "multimodal AI brain robotics control cybernetic vision", "badge": "MULTIMODAL FUTURE"},',
        '      {"text": "Mastering these architectural foundations gives software engineers and tech creators a massive strategic advantage in the rapidly evolving AI landscape.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC ADVANTAGE"},',
        '      {"text": "Subscribe to FutureTech Pulse right now for daily 3-minute educational AI masterclasses, technical tutorials, and breaking technology breakthroughs!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = chr(10).join(prompt_lines)

    # Provider 1: Gemini API
    if gemini_key and genai:
        try:
            client = genai.Client(api_key=gemini_key)
            gemini_models = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
            for g_model in gemini_models:
                try:
                    print(f"   [Provider 1] Gemini API trying model '{g_model}'...")
                    response = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type="application/json")
                    )
                    if response and response.text:
                        return json.loads(response.text)
                except Exception as g_err:
                    print(f"   ⚠️ Gemini ({g_model}) note: {g_err}")
        except Exception as e:
            print(f"   ⚠️ Gemini client setup note: {e}")

    # Provider 2: Groq API
    if groq_key and Groq:
        try:
            client = Groq(api_key=groq_key)
            groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "llama3-8b-8192"]
            for q_model in groq_models:
                try:
                    print(f"   [Provider 2] Groq API trying model '{q_model}'...")
                    completion = client.chat.completions.create(
                        model=q_model,
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"}
                    )
                    if completion.choices:
                        return json.loads(completion.choices[0].message.content)
                except Exception as q_err:
                    print(f"   ⚠️ Groq ({q_model}) note: {q_err}")
        except Exception as e:
            print(f"   ⚠️ Groq client setup note: {e}")

    print("   ⚙️ External LLM APIs busy/unreachable. Using robust procedural AI script generator...")
    return {
        "short": {
            "title": f"{clean_news_title[:60]} | #Shorts",
            "description": "Quick breakdown of recent artificial intelligence news. #Shorts #AINews #Tech",
            "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",
            "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],
            "slides": [
                {"text": f"A major artificial intelligence breakthrough was just announced: {clean_news_title[:70]}.", "prompt": "futuristic breaking AI news glowing holographic screen cyan", "badge": "BREAKING AI"},
                {"text": "Autonomous software agents and neural architectures achieve unprecedented speed and multi-step reasoning capabilities.", "prompt": "autonomous neural network agents processing high speed data", "badge": "NEURAL TECH"},
                {"text": "Developers and technology leaders are integrating these intelligent models to automate end-to-end software workflows.", "prompt": "supercomputer cluster parallel computing neon cyan matrix", "badge": "INDUSTRY IMPACT"},
                {"text": "This architectural evolution marks a fundamental shift toward self-improving artificial intelligence systems.", "prompt": "futuristic AI core matrix glowing cyan purple 8k", "badge": "FUTURE HORIZON"},
                {"text": "Subscribe to FutureTech Pulse right now for daily breaking AI news and technical breakdowns!", "prompt": "futuristic neon subscribe button circuit background", "badge": "SUBSCRIBE NOW"}
            ]
        },
        "long": {
            "title": f"{clean_news_title[:80]} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {clean_news_summary}",
            "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",
            "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are exploring a major artificial intelligence development: {clean_news_title}.", "prompt": "futuristic cyber studio news desk glowing cyan holographic screen", "badge": "AI DEEP DIVE"},
                {"text": f"{clean_news_summary} This represents a massive architectural milestone for autonomous systems.", "prompt": "neural network matrix data stream glowing cyan nodes", "badge": "NEWS BREAKDOWN"},
                {"text": "By leveraging high-dimensional vector space representations and parallel GPU clusters, modern AI models scale exponentially.", "prompt": "GPU cluster parallel computing supercomputer matrix", "badge": "SCALABILITY"},
                {"text": "Multi-head self-attention mechanisms evaluate contextual token relationships, enabling precise reasoning across massive sequences.", "prompt": "multi head self attention mechanism visual beam matrix", "badge": "ATTENTION LAYERS"},
                {"text": "In enterprise production environments, autonomous software agents execute complex multi-stage tasks with minimal latency.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "ENTERPRISE IMPACT"},
                {"text": "These continuous benchmarks demonstrate that neural systems are rapidly surpassing traditional software paradigms.", "prompt": "performance benchmark analytics graph 3d glowing neon", "badge": "BENCHMARKS"},
                {"text": "Industry leaders project that these foundation models will form the primary engine for future software engineering.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "Make sure to subscribe to FutureTech Pulse for daily comprehensive coverage of artificial intelligence!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",
            "description": f"Master the mechanics of {learning_topic} in this 3-minute educational slideshow lesson.",
            "thumb_prompt": "glowing holographic AI agent brain learning diagram masterclass cyan neon 8k",
            "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this 3-minute masterclass lesson, we are breaking down {learning_topic} step-by-step. Understanding this concept is essential for mastering modern artificial intelligence.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": f"To understand this concept deeply, we first compare traditional deterministic software algorithms with high-dimensional neural representations. Traditional programs follow rigid hardcoded logic, whereas neural architectures learn complex mathematical relationships directly from raw training data.", "prompt": f"data flow matrix comparison {learning_topic} glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the heart of modern artificial intelligence lies high-dimensional vector representations. Every input token is mapped into a dense continuous embedding space, capturing subtle semantic relationships across thousands of mathematical dimensions simultaneously.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "Multi-head self-attention mechanisms calculate dynamic contextual weights for every token in a sequence. By processing these attention scores in parallel across dedicated GPU clusters, models understand long-range dependencies with unprecedented speed and accuracy.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "ATTENTION LAYERS"},
                {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across billions of parameters using gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpful conversational responses.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},
                {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex code workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on edge devices and local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},
                {"text": "Retrieval-augmented generation connects neural models with external vector databases in real-time. This architectural pattern eliminates hallucinations by grounding model responses in verified live documentation.", "prompt": "RAG vector database search neural query cyan matrix", "badge": "GROUNDED REASONING"},
                {"text": "As multimodal architectures integrate vision, audio, and robotics control natively, artificial intelligence is transforming every domain of software engineering and industry globally.", "prompt": "multimodal AI brain robotics control cybernetic vision", "badge": "MULTIMODAL FUTURE"},
                {"text": "Mastering these architectural foundations gives software engineers and tech creators a massive strategic advantage in the rapidly evolving AI landscape.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC ADVANTAGE"},
                {"text": "Subscribe to FutureTech Pulse right now for daily 3-minute educational AI masterclasses, technical tutorials, and breaking technology breakthroughs!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
            ]
        }
    }

# ==========================================
# STEP 2: Voiceover Audio Generator
# ==========================================
async def synthesize_slide_audio(text, output_file):
    """
    Synthesizes ultra-realistic human voiceover audio using edge-tts with voice rotation
    and automatic gTTS fallback for 100% execution reliability.
    """
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-AvaMultilingualNeural", "en-US-GuyNeural"]
    for attempt in range(4):
        voice = voices[attempt % len(voices)]
        try:
            if edge_tts:
                communicate = edge_tts.Communicate(speech_text, voice, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
        except Exception as e:
            print(f"   ⚠️ edge-tts attempt {attempt+1}/4 note ({e}). Retrying...")
            await asyncio.sleep(1.0)
    
    try:
        print("   ⚠️ edge-tts busy. Switching to gTTS fallback engine...")
        from gtts import gTTS
        tts = gTTS(text=speech_text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError(f"Failed to synthesize voiceover audio for slide text: '{text[:30]}...'")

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

# Procedural High-Tech AI Neural Graphic Generator (Guarantees Distinct AI Visual per Slide)
def generate_procedural_background(width, height, prompt="cybertech", slide_idx=0):
    palettes = [
        ((15, 23, 42), (56, 189, 248), (236, 72, 153), (250, 204, 21)),
        ((10, 15, 30), (168, 85, 247), (56, 189, 248), (52, 211, 153)),
        ((18, 10, 32), (244, 63, 94), (250, 204, 21), (56, 189, 248)),
        ((10, 25, 40), (52, 211, 153), (56, 189, 248), (245, 158, 11)),
    ]
    bg_color, c1, c2, c3 = palettes[slide_idx % len(palettes)]
    
    img = PIL.Image.new("RGBA", (width, height), bg_color + (255,))
    draw = PIL.ImageDraw.Draw(img)
    
    # 1. Vibrant Glowing Blobs
    random.seed(slide_idx + 42)
    for i in range(12):
        x = random.randint(0, width)
        y = random.randint(0, height)
        r = random.randint(180, 350)
        color = [c1, c2, c3][i % 3]
        draw.ellipse([x-r, y-r, x+r, y+r], fill=color + (90,))
        
    img = img.filter(PIL.ImageFilter.GaussianBlur(30))
    draw_fg = PIL.ImageDraw.Draw(img)
    
    # 2. Tech Grid Lines
    grid_size = 50
    for y in range(0, height, grid_size):
        draw_fg.line([(0, y), (width, y)], fill=(255, 255, 255, 18))
    for x in range(0, width, grid_size):
        draw_fg.line([(x, 0), (x, height)], fill=(255, 255, 255, 18))
        
    # 3. Neural Network Nodes & Connections
    random.seed(slide_idx + 100)
    nodes = []
    for _ in range(22):
        nx = random.randint(80, width - 80)
        ny = random.randint(80, height - 80)
        nodes.append((nx, ny))
        
    for i, (x1, y1) in enumerate(nodes):
        for x2, y2 in nodes[i+1:i+4]:
            dist = math.hypot(x2 - x1, y2 - y1)
            if dist < 350:
                alpha = int(max(20, 180 - dist * 0.4))
                draw_fg.line([(x1, y1), (x2, y2)], fill=c1[:3] + (alpha,), width=2)
                
    for nx, ny in nodes:
        draw_fg.ellipse([nx-8, ny-8, nx+8, ny+8], fill=c3[:3] + (240,), outline=(255, 255, 255, 255), width=2)
        
    return img.convert("RGB")

# ==========================================
# STEP 3: Multi-Source High-CTR Flashy Thumbnail Generator
# ==========================================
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
        res = requests.get(img_url_pollinations, timeout=6)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception as e:
        print(f"   ⚠️ Pollinations thumbnail note: {e}")

    # Source 2: Curated High-Res Unsplash Tech Photo Pool
    if base_img is None:
        unsplash_ids = [
            "photo-1618005182384-a83a8bd57fbe", "photo-1620712943543-bcc4688e7485",
            "photo-1677442136019-21780efad99a", "photo-1614741118887-7a4ee193a5fa",
            "photo-1526374965328-7f61d4dc18c5", "photo-1507146426996-ef05306b995a"
        ]
        sel_id = unsplash_ids[seed % len(unsplash_ids)]
        unsplash_url = f"https://images.unsplash.com/{sel_id}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
            res = requests.get(unsplash_url, timeout=5)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual, slide_idx=seed % 10).convert("RGBA")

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

    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=10)

    badge_font = get_font(38 if is_short else 44)
    title_font = get_font(56 if is_short else 68)
    cta_font = get_font(34 if is_short else 40)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    # Extract bold 3-4 word hook for thumbnail
    words = clean_title.split()
    hook_words = words[:4]

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 160), outline=border_color, width=6)
        
        lines, current_line = [], []
        for word in hook_words:
            current_line.append(word)
            if len(" ".join(current_line)) > 14:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 1180
        for idx, line in enumerate(lines[:4]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 105

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "NEW AI MASTERCLASS" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "BREAKING AI REPORT"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=6)

        lines, current_line = [], []
        for word in words[:7]:
            current_line.append(word)
            if len(" ".join(current_line)) > 18:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 220
        for idx, line in enumerate(lines[:4]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 95

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# ==========================================
# STEP 4: Motion-Animated Video Engine (Rotating Visuals + Karaoke Subtitles)
# ==========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    total_slides = len(slides)
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {total_slides} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46)
    font_badge = get_font(32 if is_short else 36)

    unsplash_pool = [
        "photo-1618005182384-a83a8bd57fbe", "photo-1620712943543-bcc4688e7485",
        "photo-1677442136019-21780efad99a", "photo-1614741118887-7a4ee193a5fa",
        "photo-1526374965328-7f61d4dc18c5", "photo-1507146426996-ef05306b995a",
        "photo-1518770660439-4636190af475", "photo-1531297484001-80022131f5a1",
        "photo-1485827404703-89b55fcc595e", "photo-1516321318423-f06f85e504b3"
    ]

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))
        is_last_slide = (idx == total_slides - 1)

        # 1. Synthesize voiceover audio for this slide
        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 3.5)
        print(f"   Slide {idx+1}/{total_slides}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # 2. Copyright-Safe Rotating AI Visual Fetcher
        seed = random.randint(10000, 999999) + idx * 500
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
        img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        img_path = f"slide_{prefix}_{idx}.png"

        base_img = None
        try:
            res = requests.get(img_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open(img_path, "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
        except Exception:
            pass

        if base_img is None:
            sel_photo = unsplash_pool[idx % len(unsplash_pool)]
            u_url = f"https://images.unsplash.com/{sel_photo}?auto=format&fit=crop&w={width}&h={height}&q=80"
            try:
                res = requests.get(u_url, timeout=5)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open(img_path, "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
            except Exception:
                pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt, slide_idx=idx)

        base_img.save(img_path)

        # 3. Dynamic Motion Frame Generator with Subtitles & End Screen CTA
        words = slide_text.split()
        max_chars_per_line = 22 if is_short else 45
        lines = []
        curr_line = []
        for word in words:
            curr_line.append(word)
            if len(" ".join(curr_line)) > max_chars_per_line:
                lines.append(curr_line[:-1])
                curr_line = [word]
        if curr_line:
            lines.append(curr_line)

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, is_end=is_last_slide):
            progress = min(t / max(dur, 0.1), 1.0)
            
            # Ken Burns Continuous Motion Zoom & Pan
            scale = 1.0 + 0.18 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (30 * progress))
            crop_y = int(((h_scaled - h) // 2) + (20 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            # Overlay Canvas
            overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            # Animated HUD Laser Scanline
            scan_y = int((t * 220) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 90), width=3)

            if is_short:
                # Top Badge
                draw.rectangle([(80, 140), (1000, 230)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((120, 168), badge[:30].upper(), fill=(56, 189, 248), font=font_badge)

                # AI Content Disclaimer Badge
                draw.rectangle([(620, 60), (1000, 120)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((640, 80), "[AI-GENERATED MEDIA]", fill=(244, 63, 94), font=get_font(24))

                # Subtitle Container Box
                panel_h = min(len(lines) * 62 + 40, 500)
                y_sub = 1200
                draw.rectangle([(60, y_sub), (1020, y_sub + panel_h)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                # Word-by-Word Highlight Subtitles
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = y_sub + 20
                word_counter = 0
                for line_words in lines[:6]:
                    x = 90
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 235, 255)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 58

                # CTA Banner ONLY on the Final Slide (Prevents Static Cover Box)
                if is_end:
                    draw.rectangle([(60, 1720), (1020, 1830)], fill=(56, 189, 248, 245), outline=(250, 204, 21), width=4)
                    draw.text((120, 1755), "👉 SUBSCRIBE FOR DAILY AI NEWS!", fill=(15, 23, 42), font=get_font(36))

            else: # Widescreen 16:9
                # Top Badge
                draw.rectangle([(100, 50), (750, 120)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=2)
                draw.text((130, 72), f"FUTURETECH AI | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

                # AI Content Disclaimer Badge
                draw.rectangle([(1400, 50), (1820, 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((1430, 70), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(26))

                # Subtitle Container Box
                panel_h = min(len(lines) * 58 + 40, 320)
                y_sub = 680
                draw.rectangle([(100, y_sub), (1820, y_sub + panel_h)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                # Word-by-Word Highlight Subtitles
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = y_sub + 20
                word_counter = 0
                for line_words in lines[:5]:
                    x = 130
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 235, 255)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

                # CTA Banner ONLY on the Final Slide
                if is_end:
                    draw.rectangle([(100, 980), (1820, 1045)], fill=(56, 189, 248, 240), outline=(250, 204, 21), width=3)
                    draw.text((580, 998), "👉 SUBSCRIBE FOR DAILY IN-DEPTH AI COVERAGE!", fill=(15, 23, 42), font=get_font(32))

            # Bottom Moving Progress Bar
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
    
    full_description = f"{clean_desc[:4500]}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education.\n\n⚖️ LEGAL STATEMENT & COPYRIGHT COMPLIANCE: Content re-use adheres to Creative Commons Attribution (CC-BY) and Fair Use principles under 17 U.S.C. Section 107."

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
