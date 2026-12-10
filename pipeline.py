import os
import re
import json
import time
import random
import asyncio
import warnings
import requests
import urllib.parse
import hashlib
import numpy as np
from datetime import datetime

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
    import groq
    from groq import Groq
except ImportError:
    Groq = None

import edge_tts
from moviepy.editor import (
    VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
    CompositeAudioClip, concatenate_videoclips
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError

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

def build_viral_tags(topic="AI News", default_tags=None):
    if default_tags is None:
        default_tags = ["AI", "TechNews", "ArtificialIntelligence", "FutureTech"]
    base_tags = ["AI", "Artificial Intelligence", "Tech News", "FutureTech", "Machine Learning", "Shorts"]
    raw = [sanitize_text(t) for t in default_tags] + [sanitize_text(topic)[:30]] + base_tags
    unique_tags = []
    for tag in raw:
        if tag and tag.lower() not in [ut.lower() for ut in unique_tags]:
            unique_tags.append(tag)
    return unique_tags[:15]

def get_trending_news_and_learning_topic():
    print("📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...")
    rss_feeds = [
        "https://techcrunch.com/category/artificial-intelligence/feed/",
        "https://www.mittechnologyreview.com/feed/",
        "https://feeds.arstechnica.com/arstechnica/index",
        "https://venturebeat.com/category/ai/feed/"
    ]
    ai_keywords = ["ai", "artificial intelligence", "nvidia", "openai", "chip", "robot", "quantum", "llm", "software agent", "neural", "deep learning", "machine learning", "anthropic", "gemini", "gpt", "model", "algorithm", "supercomputer"]
    news_items = []

    random.seed(int(time.time() * 1000))

    history_file = ".github/state/video_history.json"
    past_topics = []
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                hist_data = json.load(f)
                past_topics = [str(item.get("title", "")).lower() for item in hist_data if item.get("title")]
        except Exception:
            pass

    for url in rss_feeds:
        try:
            if feedparser:
                feed = feedparser.parse(url)
                for entry in feed.entries[:10]:
                    title = entry.get("title", "")
                    summary = entry.get("summary", "")[:300]
                    full_text = f"{title} {summary}".lower()
                    
                    if any(kw in full_text for kw in ai_keywords):
                        clean_title = sanitize_text(title.replace('"', "'").replace("\n", " "))
                        clean_summary = sanitize_text(summary.replace('"', "'").replace("\n", " "))
                        if not any(pt in clean_title.lower() for pt in past_topics if len(pt) > 5):
                            news_items.append({"title": clean_title, "summary": clean_summary})
        except Exception as e:
            print(f"   ⚠️ RSS Feed error ({url}): {e}")

    if not news_items:
        news_items = [{
            "title": "OpenAI Advances Autonomous AI Coding Agents for Enterprise Workflows",
            "summary": "Next-generation neural models automate end-to-end software engineering workflows with extreme reasoning efficiency."
        }]

    selected_item = random.choice(news_items)

    learning_topics = [
        "How Transformer Neural Networks Work (Self-Attention & Tokens)",
        "Understanding Agentic AI & Autonomous Decision Loops",
        "Large Language Models (LLMs) Explained Simply: Training to Inference",
        "Retrieval-Augmented Generation (RAG) Architecture Masterclass",
        "Diffusion Models & Generative AI Image Synthesis Step-by-Step",
        "Neural Network Backpropagation & Weights Optimization Simplified",
        "AI Vector Databases & Embeddings Concept Guide",
        "System Prompt Engineering & Context Curation Masterclass",
        "Fine-Tuning LLMs with LoRA & PEFT Quantization",
        "Building Stateful AI Workflows with LangGraph & ReAct",
        "AI Model Evaluation & Benchmarking in Production",
        "Multi-Modal AI Vision & Audio Synthesis Pipelines",
        "Graph Neural Networks & Spatial Knowledge Graphs",
        "Reinforcement Learning from Human Feedback (RLHF) Explained",
        "AI Hardware Acceleration: GPUs, TPUs & Neural Engines",
        "Mixture of Experts (MoE) Architecture Deep Dive",
        "AI Safety, Alignment & Jailbreak Guardrails",
        "Autonomous Coding Agents & Repository Refactoring",
        "AI Web Scraping & Unstructured Data Ingestion",
        "AI Search vs Keyword Search: Hybrid Retrieval",
        "Function Calling & Structured JSON Output Guardrails",
        "AI Latency Optimization & Speculative Decoding",
        "Local LLM Deployment with Ollama & llama.cpp",
        "Synthetic Data Generation for ML Model Training",
        "AI Agent Memory Systems: Short-Term vs Vector Memory"
    ]
    
    unused_learning = [t for t in learning_topics if not any(pt in t.lower() for pt in past_topics if len(pt) > 5)]
    if not unused_learning:
        unused_learning = learning_topics

    selected_learning = random.choice(unused_learning)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

def generate_triple_scripts():
    news_item, learning_topic = get_trending_news_and_learning_topic()
    n_title = news_item.get("title", "")
    n_summary = news_item.get("summary", "")
    print(f"📝 Step 1: Generating triple scripts for News: '{n_title[:45]}...' & Lesson: '{learning_topic}'...")

    news_context = f"Headline: {n_title} | Summary: {n_summary}"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    n_title_short = n_title[:60]
    n_title_long = n_title[:80]
    n_sum_short = n_summary[:200]

    prompt_lines = [
        "You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.",
        f"Randomization Seed: {current_time}",
        f"News Story: {news_context}",
        f"Learning Topic: {learning_topic}",
        "",
        "CRITICAL DIRECTIVES:",
        "Generate THREE distinct video content packages:",
        "1. \"short\": Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~40-50s spoken audio, total 90-120 words).",
        "2. \"long\": Widescreen 16:9 Main AI News Video explaining the latest news in detail (8 slides, ~1.5-2 mins spoken audio, total 250-300 words).",
        f"3. \"learning\": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining '{learning_topic}' step-by-step (11 slides, ~2.5-3 mins spoken audio, total 350-450 words focusing exclusively on this single AI topic).",
        "",
        "IMPORTANT: Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "CRITICAL LANGUAGE RULE: Must be strictly 100% in ENGLISH.",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        f'    "title": "{n_title_short} | #Shorts",',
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
        f'    "title": "{n_title_long} | FutureTech Pulse",',
        f'    "description": "Comprehensive deep dive into recent artificial intelligence developments: {n_sum_short}",',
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
        f'    "title": "AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse",',
        f'    "description": "Master {learning_topic} step-by-step in this educational AI masterclass lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        f'      {{"text": "Welcome to FutureTech AI Academy. In this lesson, we are breaking down {learning_topic} step-by-step.", "prompt": "futuristic holographic academy classroom explaining neural diagram 8k", "badge": "LESSON OVERVIEW"}},',
        '      {"text": "To master this concept, we first look at how traditional data algorithms differ from high-dimensional neural representations.", "prompt": "data flow matrix comparison glowing cyan data streams", "badge": "CORE FOUNDATION"},',
        '      {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into mathematical vector embeddings.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},',
        '      {"text": "These mathematical vectors allow the neural model to capture semantic relationships across thousands of dimensions simultaneously.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},',
        '      {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},',
        '      {"text": "By computing these attention scores in parallel, modern GPUs scale computation across billions of parameters seamlessly.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},',
        '      {"text": "During the training phase, mathematical loss functions evaluate model predictions and guide gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},',
        '      {"text": "Backpropagation then calculates partial derivatives, updating synaptic weights across all neural network layers continuously.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "WEIGHT UPDATES"},',
        '      {"text": "In production environments, this enables autonomous software agents to reason, plan, and execute complex workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "Understanding these architectural foundations gives you a massive strategic edge as artificial intelligence transforms software engineering globally.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"},',
        '      {"text": "Subscribe to FutureTech Pulse for daily educational AI masterclasses and breaking technology lessons!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = "\n".join(prompt_lines)

    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key and genai:
        for g_model in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-1.5-pro"]:
            try:
                print(f"   [Provider 1] Gemini API trying model '{g_model}'...")
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                content = json.loads(response.text.strip())
                if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                    print(f"   ✅ Gemini ({g_model}) success!")
                    return content
            except Exception as e:
                print(f"   ⚠️ Gemini triple script note ({g_model}): {e}")

    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key and Groq:
        for q_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                print(f"   [Provider 2] Groq API trying model '{q_model}'...")
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                    max_tokens=2800
                )
                content = json.loads(completion.choices[0].message.content.strip())
                if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                    print(f"   ✅ Groq ({q_model}) success!")
                    return content
            except Exception as e:
                print(f"   ⚠️ Groq triple script note ({q_model}): {e}")

    clean_news = sanitize_text(n_title)
    clean_summary = sanitize_text(n_summary)
    return {
        "short": {
            "title": f"BREAKING: {clean_news[:55]} | #Shorts",
            "description": f"Quick breakdown of latest AI news regarding {clean_news[:80]}. #Shorts #AINews #Tech",
            "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",
            "tags": build_viral_tags(clean_news, ["AI News", "Shorts", "Tech", "Artificial Intelligence"]),
            "slides": [
                {"text": f"Breaking artificial intelligence news: {clean_news[:70]}.", "prompt": "futuristic neural network breaking news glowing cyan", "badge": "BREAKING AI"},
                {"text": f"Here are the primary details: {clean_summary[:180]}", "prompt": "humanoid robot working at holographic terminal", "badge": "NEWS BREAKDOWN"},
                {"text": "Tech industry analysts report this breakthrough will significantly accelerate enterprise automation.", "prompt": "quantum computing server room glowing blue data streams", "badge": "INDUSTRY IMPACT"},
                {"text": "As deployment expands globally, researchers highlight key safety and benchmark performance metrics.", "prompt": "cybersecurity shield glowing neon circuit background", "badge": "SAFETY & CONTROL"},
                {"text": "Subscribe to FutureTech Pulse right now for daily breaking AI news updates!", "prompt": "futuristic neon subscribe button circuit background", "badge": "SUBSCRIBE NOW"}
            ]
        },
        "long": {
            "title": f"INSANE: {clean_news[:75]} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {clean_summary[:200]}",
            "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",
            "tags": build_viral_tags(clean_news, ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"]),
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are exploring milestone AI developments regarding {clean_news[:60]}.", "prompt": "futuristic glowing cybernetic AI brain 8k", "badge": "AI DEEP DIVE"},
                {"text": f"To understand this news story, let us examine the summary: {clean_summary[:200]}.", "prompt": "high tech robotics laboratory dark aesthetic", "badge": "NEWS ANALYSIS"},
                {"text": "Leading research laboratories demonstrate that this new architecture dramatically improves execution speed.", "prompt": "floating holographic code matrix glowing cyan", "badge": "SOFTWARE INNOVATION"},
                {"text": "In rigorous benchmark evaluations, the neural system surpassed existing industry standards in reasoning.", "prompt": "supercomputer server room glowing neon circuit trails", "badge": "BENCHMARK PERFORMANCE"},
                {"text": "Major cloud infrastructure providers are already preparing to integrate these models into enterprise software.", "prompt": "futuristic digital globe with connected data streams", "badge": "ENTERPRISE INTEGRATION"},
                {"text": "At the same time, security researchers are introducing novel alignment frameworks to ensure reliable operations.", "prompt": "cybersecurity shield visual glowing neon lock code", "badge": "SAFETY & ALIGNMENT"},
                {"text": "Industry experts project that these neural systems will become the primary engine for tech within the decade.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "Make sure to subscribe to FutureTech Pulse for daily comprehensive coverage of artificial intelligence!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse",
            "description": f"Master {learning_topic} step-by-step in this educational AI masterclass lesson.",
            "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",
            "tags": build_viral_tags(learning_topic, ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"]),
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this lesson, we are breaking down {learning_topic} step-by-step.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first look at how traditional data algorithms differ from high-dimensional neural representations.", "prompt": "data flow matrix comparison glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into mathematical vector embeddings.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vectors allow the neural model to capture semantic relationships across thousands of dimensions simultaneously.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By computing these attention scores in parallel, modern GPUs scale computation across billions of parameters seamlessly.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the training phase, mathematical loss functions evaluate model predictions and guide gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "Backpropagation then calculates partial derivatives, updating synaptic weights across all neural network layers continuously.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "WEIGHT UPDATES"},
                {"text": "In production environments, this enables autonomous software agents to reason, plan, and execute complex workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "Understanding these architectural foundations gives you a massive strategic edge as artificial intelligence transforms software engineering globally.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"},
                {"text": "Subscribe to FutureTech Pulse for daily educational AI masterclasses and breaking technology lessons!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
            ]
        }
    }

def prepare_speech_text(text):
    if not text:
        return ""
    clean = str(text)
    replacements = {
        r'\bAI\b': 'A.I.',
        r'\bOpenAI\b': 'Open A.I.',
        r'\bAPI\b': 'A.P.I.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bGPU\b': 'G.P.U.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bLLM\b': 'L.L.M.',
        r'\bGPT\b': 'G.P.T.',
        r'\bRAG\b': 'R.A.G.',
    }
    for pattern, repl in replacements.items():
        clean = re.sub(pattern, repl, clean)
    return clean

async def synthesize_slide_audio(text, output_file, slide_idx=0):
    speech_text = prepare_speech_text(text)
    neural_voices = [
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural"
    ]
    voice_to_use = neural_voices[slide_idx % len(neural_voices)]

    if edge_tts:
        for attempt in range(3):
            try:
                communicate = edge_tts.Communicate(speech_text, voice_to_use, rate="+2%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(1)

    try:
        from gtts import gTTS
        tts = gTTS(text=text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    return output_file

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

def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        ]
        try:
            photo_url = f"{stock_photos[seed % len(stock_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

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

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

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
        for idx_l, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 MASTERCLASS LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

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
        for idx_l, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(56 if is_short else 64)
    font_badge = get_font(32 if is_short else 36)

    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
    ]

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, slide_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        is_last_slide = (idx == len(slides) - 1)
        extra_pause = 1.5 if is_last_slide else 0.05
        slide_dur = max(slide_audio.duration + extra_pause, 1.0)

        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, dark cyber aesthetic 8k high quality render")
        img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        img_path = f"slide_{prefix}_{idx}.png"

        base_img = None
        try:
            res = requests.get(img_url, timeout=7)
            if res.status_code == 200 and len(res.content) > 5000:
                with open(img_path, "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
        except Exception:
            pass

        if base_img is None:
            try:
                photo_url = f"{stock_tech_photos[idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
                res = requests.get(photo_url, timeout=5)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open(img_path, "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
            except Exception:
                pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt)

        base_img.save(img_path)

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

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, is_last=is_last_slide):
            progress = min(t / max(dur, 0.1), 1.0)
            
            scale = 1.0 + 0.18 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (30 * progress))
            crop_y = int(((h_scaled - h) // 2) + (20 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            scan_y = int((t * 220) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 90), width=3)

            top_badge_y = 140 if is_short else 50
            draw.rectangle([(80 if is_short else 100, top_badge_y), (1000 if is_short else 750, top_badge_y + 90)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
            draw.text((120 if is_short else 130, top_badge_y + 22), f"FUTURETECH AI | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

            draw.rectangle([(620 if is_short else 1400, top_badge_y), (1000 if is_short else 1820, top_badge_y + 60)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
            draw.text((640 if is_short else 1430, top_badge_y + 15), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(24 if is_short else 26))

            caption_box_y = 1100 if is_short else 680
            draw.rectangle([(60 if is_short else 100, caption_box_y), (1020 if is_short else 1820, caption_box_y + 450 if is_short else caption_box_y + 280)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

            total_words = max(len(words), 1)
            active_word_idx = int(progress * total_words)

            y_start = caption_box_y + 30
            word_counter = 0
            for line_words in lines[:6 if is_short else 4]:
                x = 90 if is_short else 130
                for w_text in line_words:
                    text_color = (250, 204, 21) if word_counter <= active_word_idx else (255, 255, 255)
                    for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,3), (0,-3), (3,0), (-3,0)]:
                        draw.text((x+dx, y_start+dy), w_text + " ", fill=(0, 0, 0), font=font_caption)
                    draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                    x += get_text_width(font_caption, w_text + " ")
                    word_counter += 1
                y_start += 65 if is_short else 60

            if is_last:
                cta_y = 1720 if is_short else 980
                draw.rectangle([(60 if is_short else 100, cta_y), (1020 if is_short else 1820, cta_y + 90 if is_short else cta_y + 60)], fill=(56, 189, 248, 240))
                draw.text((120 if is_short else 550, cta_y + 22 if is_short else cta_y + 12), "SUBSCRIBE FOR DAILY IN-DEPTH AI COVERAGE", fill=(15, 23, 42), font=get_font(32 if is_short else 30))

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

def upload_to_youtube(video_file, title, description, tags, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f"🚀 Uploading {video_file} to YouTube | Title: '{clean_title}'...")
    
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")
    
    if not all([client_id, client_secret, refresh_token]):
        print("⚠️ YouTube OAuth credentials not fully set in environment. Skipping live upload step.")
        return None

    clean_token_uri = "https://oauth2.googleapis.com/token".strip("<> ")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=clean_token_uri,
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    
    youtube = build("youtube", "v3", credentials=creds)
    
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education."

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": [sanitize_text(t) for t in tags],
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

        history_file = ".github/state/video_history.json"
        os.makedirs(os.path.dirname(history_file), exist_ok=True)
        local_history = []
        if os.path.exists(history_file):
            try:
                with open(history_file, "r") as f:
                    local_history = json.load(f)
            except Exception:
                pass
        
        local_history.append({
            "title": clean_title,
            "video_id": video_id,
            "hash": hashlib.md5(clean_title.lower().encode('utf-8')).hexdigest(),
            "timestamp": datetime.now().isoformat()
        })
        try:
            with open(history_file, "w") as f:
                json.dump(local_history, f, indent=2)
        except Exception:
            pass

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

if __name__ == "__main__":
    pkg = generate_triple_scripts()
    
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

    print("\n--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN) ---")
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
