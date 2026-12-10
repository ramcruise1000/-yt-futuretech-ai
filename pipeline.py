import os
import re
import json
import time
import random
import asyncio
import warnings
import requests
import hashlib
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

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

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
def get_font(size, bold=True):
    font_paths = [
        '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf' if bold else '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf'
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

# ==========================================
# STEP 0: Real-Time AI News & Educational Topic Ingestion
# ==========================================
def get_trending_news_and_learning_topic():
    print("📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...")
    
    # Load history to prevent repeating news or masterclass topics
    history_file = ".github/state/video_history.json"
    local_history = {"hashes": [], "titles": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        t = item.get("title") or item.get("long_title") or ""
                        if t:
                            local_history["titles"].append(t.lower())
        except Exception:
            pass

    rss_feeds = [
        "https://techcrunch.com/category/artificial-intelligence/feed/",
        "https://www.mittechnologyreview.com/feed/",
        "https://feeds.arstechnica.com/arstechnica/index",
        "https://venturebeat.com/category/ai/feed/"
    ]
    ai_keywords = ["ai", "artificial intelligence", "nvidia", "openai", "chip", "robot", "quantum", "llm", "software agent", "neural", "deep learning", "machine learning", "anthropic", "gemini", "gpt", "model", "algorithm", "supercomputer"]
    news_items = []

    random.seed(int(time.time() * 1000))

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
                        if clean_title.lower() not in local_history["titles"]:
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
        "Context Window Optimization & Dynamic Prompt Engineering",
        "Model Quantization & Lightweight Inference Scaling",
        "Multi-Modal AI Architecture: Vision, Audio, and Code Fusion",
        "Fine-Tuning Open Source LLMs with LoRA & QLoRA",
        "Autonomous Multi-Agent Orchestration & Tool Calling",
        "AI Alignment, RLHF, and Constitutional AI Guardrails",
        "System Prompts vs RAG: When to Use Which Architecture",
        "AI Evaluation Benchmarks: MMLU, GSM8K, and Custom Evaluation",
        "Synthetic Data Generation for Training Specialized Models",
        "AI Memory Systems: Short-Term Scratchpads & Long-Term Vector Memory",
        "Edge AI Deployment: Running Models On-Device with WebGPU & ONNX",
        "AI Code Assistants: How Copilots Index and Refactor Codebases",
        "Generative Video Synthesis: Diffusion Transformers & Motion Models",
        "Prompt Injection Defense & LLM Security Best Practices",
        "Semantic Search vs Keyword Search: Hybrid Retrieval Architectures",
        "AI Cost Optimization: Token Budgeting & Model Cascading Strategies",
        "Autonomous Web Browsing & Data Extraction Agents",
        "Neural Architecture Search & Next-Gen Hardware Accelerators"
    ]
    
    # Filter learning topics against history
    available_learning = [t for t in learning_topics if t.lower() not in local_history["titles"]]
    if not available_learning:
        available_learning = learning_topics

    selected_learning = random.choice(available_learning)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# ==========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# ==========================================
def generate_triple_scripts():
    print("🧠 Step 1: Generating Short, Long News, and Separate 3.5-Min AI Learning Masterclass Packages...")
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    news_item, learning_topic = get_trending_news_and_learning_topic()
    
    n_title = sanitize_text(news_item["title"])
    n_summary = sanitize_text(news_item["summary"])
    news_context = f"Headline: {n_title} | Summary: {n_summary}"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    prompt = (
        f"You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.\n"
        f"Randomization Seed: {current_time}\n"
        f"News Story: {news_context}\n"
        f"Learning Topic: {learning_topic}\n\n"
        "CRITICAL DIRECTIVES:\n"
        "Generate THREE distinct video content packages:\n"
        "1. 'short': Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~50s spoken audio, total 110-130 words).\n"
        "2. 'long': Widescreen 16:9 Main AI News Video explaining the latest news in detail (10 slides, total 400-450 words, ~3.5 minutes spoken audio). Each slide MUST contain 38 to 45 words of detailed narration.\n"
        "3. 'learning': SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining '{learning_topic}' step-by-step (12 slides, total 480-520 words, ~3.8 minutes spoken audio). Each slide MUST contain 40 to 48 words of detailed technical narration focusing exclusively on this single topic.\n\n"
        "IMPORTANT: Do NOT include any edition numbers, run IDs, or false minute claims in titles or descriptions!\n"
        "Title for 'learning' MUST be formatted as: 'AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse'\n"
        "CRITICAL LANGUAGE RULE: Must be strictly 100% in ENGLISH.\n\n"
        "Return ONLY a valid JSON object matching the requested schema."
    )

    news_title_short = f"{n_title[:55]}"
    news_title_long = f"{n_title[:75]}"
    news_summary_text = f"{n_summary[:200]}"

    # Try Gemini API
    if gemini_key and genai:
        for g_model in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-1.5-pro"]:
            try:
                print(f"   [Provider 1] Trying Gemini API ({g_model})...")
                client = genai.Client(api_key=gemini_key)
                res = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                parsed = json.loads(res.text)
                if isinstance(parsed, dict) and "short" in parsed and "long" in parsed and "learning" in parsed:
                    print(f"   ✅ Gemini ({g_model}) script generation success!")
                    return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini triple script note ({g_model}): {e}")

    # Fallback to Procedural Engine
    print("   ⚠️ Remote AI APIs busy or unavailable. Generating Dynamic Scraped News Script Package...")
    return {
        "short": {
            "title": f"BREAKING: {news_title_short} | #Shorts",
            "description": f"Quick breakdown of latest AI news regarding {news_summary_text}. #Shorts #AINews #Tech",
            "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",
            "tags": build_viral_tags(n_title, ["AI News", "Shorts", "Tech", "Artificial Intelligence"]),
            "slides": [
                {"text": f"Breaking artificial intelligence news today: {n_title}.", "prompt": "futuristic neural network breaking news glowing cyan", "badge": "BREAKING AI"},
                {"text": f"Here are the primary details: {n_summary_text}", "prompt": "humanoid robot working at holographic terminal", "badge": "NEWS BREAKDOWN"},
                {"text": "Enterprise engineering teams and software developers report massive efficiency gains from this architecture.", "prompt": "supercomputer cluster parallel processing trails", "badge": "EFFICIENCY GAINS"},
                {"text": "Autonomous software agents are integrating these models directly into production cloud pipelines.", "prompt": "autonomous software agent holographic dashboard", "badge": "ENTERPRISE IMPACT"},
                {"text": "Subscribe to FutureTech Pulse right now for daily breaking AI news and engineering updates!", "prompt": "futuristic neon subscribe button circuit background", "badge": "SUBSCRIBE NOW"}
            ]
        },
        "long": {
            "title": f"{news_title_long} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {news_summary_text}",
            "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",
            "tags": build_viral_tags(n_title, ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"]),
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are examining major milestone artificial intelligence developments regarding {news_title_short}. This update introduces fundamental architectural enhancements across cloud infrastructure.", "prompt": "cybernetic neural core glowing blue matrix 8k", "badge": "AI DEEP DIVE"},
                {"text": f"To understand why this news matters, let us examine the core technical summary: {news_summary_text}. Researchers engineered these systems specifically to minimize latency while maintaining context retention.", "prompt": "high tech robotics laboratory dark aesthetic", "badge": "NEWS ANALYSIS"},
                {"text": "Underlying neural network optimization dramatically improves inference speed across complex multi-step reasoning workflows. Early benchmarks demonstrate significant acceleration compared to legacy model baselines.", "prompt": "neural transformer architecture visualization glowing", "badge": "NEURAL ARCHITECTURE"},
                {"text": "Enterprise development teams can now deploy autonomous software agents capable of refactoring large codebases without human intervention. This shift drastically accelerates software release cycles globally.", "prompt": "software developer reviewing holographic code AI assistant", "badge": "DEVELOPER IMPACT"},
                {"text": "High-bandwidth GPU hardware clusters process vector calculations in parallel with minimal token overhead. Efficient hardware scaling ensures that enterprise workloads scale seamlessly under heavy concurrent traffic.", "prompt": "GPU server rack cluster glowing cyan trails", "badge": "HARDWARE SCALING"},
                {"text": "In addition, research laboratories implemented novel alignment guardrails and sandboxed execution environments. Safety protocols prevent prompt injection risks and guarantee deterministic system outputs.", "prompt": "digital security guardrails shield neural core 8k", "badge": "SAFETY & ALIGNMENT"},
                {"text": "As multi-modal models evolve, real-time synthesis of voice, vision, and code will redefine modern software engineering practices. Keeping up with these foundational shifts is essential for tech leaders.", "prompt": "futuristic multi modal AI agent synthesizing data streams", "badge": "FUTURE HORIZON"},
                {"text": "Integrating these systems into production requires careful token budgeting, structured error handling, and robust evaluation suites. Systematic testing ensures application stability as models scale.", "prompt": "quantum computing server room glowing blue data streams", "badge": "SYSTEM INTEGRATION"},
                {"text": "Industry analysts project that autonomous generative architectures will become the backbone of enterprise automation within the decade, transforming traditional software workflows completely.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "STRATEGIC OUTLOOK"},
                {"text": "Make sure to subscribe to FutureTech Pulse right now for daily comprehensive artificial intelligence news, deep dives, and technical masterclasses!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse",
            "description": f"Master {learning_topic} step-by-step in this comprehensive 3.5-minute educational AI masterclass.",
            "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",
            "tags": build_viral_tags(learning_topic, ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"]),
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this 3.5-minute masterclass, we are breaking down {learning_topic} step-by-step. Understanding these foundational mechanics gives you a massive advantage in modern software engineering.", "prompt": "futuristic holographic academy classroom glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first examine how traditional deterministic algorithms differ from high-dimensional neural representations. Neural networks represent complex real-world data as continuous mathematical vectors.", "prompt": "data flow matrix comparison traditional vs neural networks cyan", "badge": "CORE FOUNDATION"},
                {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into mathematical vector embeddings. Embeddings capture deep semantic context across thousands of mathematical dimensions.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vector representations allow the neural model to identify semantic relationships and contextual nuances across vast datasets, connecting related concepts regardless of superficial vocabulary differences.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence. Multi-head projections allow the network to evaluate grammar, syntax, and facts in parallel.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By executing these attention score calculations in parallel, modern GPU hardware clusters scale computation across billions of neural parameters seamlessly, achieving unprecedented processing throughput.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the model training phase, mathematical loss functions evaluate predictions against ground truth data, calculating error gradients to guide continuous backpropagation optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "Backpropagation then calculates partial derivatives across every network layer, updating synaptic weights continuously. Gradient descent optimization minimizes error margin iteratively over billions of training cycles.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "WEIGHT UPDATES"},
                {"text": "In production environments, this refined parameter architecture enables autonomous software agents to reason, plan, and execute complex multi-step technical workflows with minimal human oversight.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "Implementing these architectures in real applications requires clean context engineering, strict token budgeting, and robust guardrails to prevent hallucinated outputs during inference.", "prompt": "digital security guardrails shield neural core 8k", "badge": "PRODUCTION SAFETY"},
                {"text": "Mastering these architectural concepts provides a clear roadmap for building durable, scalable AI systems that transform enterprise software engineering globally.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"},
                {"text": "Subscribe to FutureTech Pulse right now for daily 3.5-minute educational AI masterclasses, technical tutorials, and breaking technology breakdowns!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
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
    voice = neural_voices[slide_idx % len(neural_voices)]

    if edge_tts:
        for attempt in range(4):
            try:
                v = neural_voices[(slide_idx + attempt) % len(neural_voices)]
                communicate = edge_tts.Communicate(speech_text, v, rate="+2%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1}/4 note: {e}")

    try:
        tts = gTTS(text=text, lang="en")
        tts.save(output_file)
        return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS audio error: {e}")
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

    # Source 1: Pollinations AI Generation (100% Royalty Free)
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

    # Source 2: Unsplash Tech Photo Fallback
    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a"
        ]
        photo_url = f"{random.choice(stock_photos)}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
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
    draw.rectangle([(12, 12), (width-12, height-12)], outline=border_color, width=8)

    badge_font = get_font(38 if is_short else 44, bold=True)
    title_font = get_font(52 if is_short else 64, bold=True)
    cta_font = get_font(32 if is_short else 38, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 150), outline=border_color, width=6)
        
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
            y_off += 85

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 45), (680, 145)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 70), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 2026 MASTERCLASS" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(720, 45), (1220, 145)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 70), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 170), (1220, 660)], fill=(10, 15, 30, 140), outline=border_color, width=6)

        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 20:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 200
        for idx, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 85

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# ==========================================
# STEP 4: Motion-Animated Video Engine
# ==========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46, bold=True)
    font_badge = get_font(32 if is_short else 36, bold=True)

    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1518770660439-4636190af475"
    ]

    for idx, slide in enumerate(slides):
        is_last = (idx == len(slides) - 1)
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        # Synthesize voiceover audio
        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, slide_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        extra_pause = 1.5 if is_last else 0.05
        slide_dur = max(slide_audio.duration + extra_pause, 1.0)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # Copyright-Safe Image Fetcher
        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, dark cyber aesthetic 8k high quality render")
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
            photo_url = f"{stock_tech_photos[idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
            try:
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
        lines = []
        curr_line = []
        for word in words:
            curr_line.append(word)
            if len(" ".join(curr_line)) > max_chars_per_line:
                lines.append(curr_line[:-1])
                curr_line = [word]
        if curr_line:
            lines.append(curr_line)

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, is_last_slide=is_last):
            progress = min(t / max(dur, 0.1), 1.0)
            
            # Ken Burns Continuous Motion Zoom & Pan
            scale = 1.0 + 0.18 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (30 * progress))
            crop_y = int(((h_scaled - h) // 2) + (20 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            # Animated HUD Laser Scanline
            scan_y = int((t * 220) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 90), width=3)

            top_badge_y = 140 if is_short else 50
            if is_short:
                draw.rectangle([(80, top_badge_y), (1000, top_badge_y + 90)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((120, top_badge_y + 28), badge[:30].upper(), fill=(56, 189, 248), font=font_badge)

                draw.rectangle([(620, 60), (1000, 120)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((640, 80), "[AI-GENERATED MEDIA]", fill=(244, 63, 94), font=get_font(24))

                draw.rectangle([(60, 1240), (1020, 1680)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 1270
                word_counter = 0
                for line_words in lines[:6]:
                    x = 90
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (200, 215, 235)
                        for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2)]:
                            draw.text((x+dx, y_start+dy), w_text + " ", fill=(0, 0, 0), font=font_caption)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 58

                if is_last_slide:
                    draw.rectangle([(60, 1720), (1020, 1820)], fill=(56, 189, 248, 240))
                    draw.text((180, 1750), "SUBSCRIBE FOR DAILY AI NEWS", fill=(15, 23, 42), font=get_font(36))

            else:
                draw.rectangle([(100, 50), (750, 120)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=2)
                draw.text((130, 72), f"FUTURETECH AI | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

                draw.rectangle([(1400, 50), (1820, 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((1430, 70), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(26))

                draw.rectangle([(100, 700), (1820, 960)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 730
                word_counter = 0
                for line_words in lines[:4]:
                    x = 130
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2)]:
                            draw.text((x+dx, y_start+dy), w_text + " ", fill=(0, 0, 0), font=font_caption)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

                if is_last_slide:
                    draw.rectangle([(100, 980), (1820, 1040)], fill=(56, 189, 248, 230))
                    draw.text((650, 995), "SUBSCRIBE FOR DAILY IN-DEPTH AI COVERAGE", fill=(15, 23, 42), font=get_font(32))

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
    
    # 2. Render & Upload Main AI News Video (16:9 Widescreen, 3.5+ Mins)
    print("\n--- 2. GENERATING MAIN AI NEWS VIDEO (16:9 WIDESCREEN, 3.5+ MINS) ---")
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

    # 3. Render & Upload Separate AI Learning Masterclass Video (16:9 Widescreen, 3.8+ Mins)
    print("\n--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN, 3.8+ MINS) ---")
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
