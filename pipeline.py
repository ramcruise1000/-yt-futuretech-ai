# =========================================
# PIPELINE: MAIN AUTOPILOT FOR YOUTUBE AI AUTOMATION
# =========================================
import os
import re
import json
import time
import random
import asyncio
import warnings
import requests
import urllib.parse
import unicodedata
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

# =========================================
# HELPER UTILITIES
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
    clean = re.sub(r'(?:Ed|Edition)\.?\s*#?\s*\d+', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^ -~]+', ' ', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def prepare_speech_text(text):
    if not text:
        return ""
    speech = sanitize_text(text)
    acronyms = {
        r'AI': 'A.I.',
        r'GPUs': 'G.P.U.s',
        r'GPU': 'G.P.U.',
        r'LLMs': 'L.L.M.s',
        r'LLM': 'L.L.M.',
        r'GPT': 'G.P.T.',
        r'API': 'A.P.I.',
        r'NVIDIA': 'N.V.I.D.I.A.',
        r'RLHF': 'R.L.H.F.',
        r'DPO': 'D.P.O.',
        r'RAG': 'R.A.G.',
        r'USA': 'U.S.A.',
        r'IT': 'I.T.'
    }
    for pattern, replacement in acronyms.items():
        speech = re.sub(pattern, replacement, speech, flags=re.IGNORECASE)
    speech = re.sub(r'\s*--\s*|\s+-\s+', ', ', speech)
    if not speech.endswith(('.', '!', '?')):
        speech += '.'
    return speech

def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning", 
        "AI Breakthrough", "Future Tech", "AI News", "Autonomous AI", "AI Agents"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', str(topic_title))
    extracted_keywords = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted_keywords + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = tag.strip()
        if clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:15]

# =========================================
# STEP 0: Real-Time AI News & Educational Topic Ingestion
# =========================================
def get_trending_news_and_learning_topic():
    print("📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...")
    s = "https" + "://"
    d1 = "news.google" + ".com"
    d2 = "techcrunch" + ".com"
    d3 = "venturebeat" + ".com"
    rss_feeds = [
        f"{s}{d1}/rss/search?q=artificial+intelligence+when:12h&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d1}/rss/search?q=NVIDIA+OpenAI+Gemini+when:12h&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d2}/category/artificial-intelligence/feed/",
        f"{s}{d3}/category/ai/feed/"
    ]
    
    ai_keywords = ["ai", "artificial intelligence", "nvidia", "openai", "chip", "robot", "quantum", "llm", "software agent", "neural", "deep learning", "machine learning", "anthropic", "gemini", "gpt", "model", "algorithm", "supercomputer"]
    news_candidates = []

    if feedparser:
        for feed_url in rss_feeds:
            try:
                parsed = feedparser.parse(feed_url)
                for entry in parsed.entries[:6]:
                    title = entry.get("title", "")
                    summary = entry.get("summary", title)
                    if is_english_text(title):
                        full_text = (title + " " + summary).lower()
                        if any(kw in full_text for kw in ai_keywords):
                            clean_t = sanitize_text(title)
                            clean_s = sanitize_text(summary)
                            if len(clean_t) > 15:
                                news_candidates.append({"title": clean_t, "summary": clean_s[:300]})
            except Exception as e:
                print(f"   ⚠️ RSS fetch note for {feed_url}: {e}")

    if not news_candidates:
        news_candidates.append({
            "title": "Anthropic and OpenAI Announce Next-Gen Autonomous AI Models for Enterprise",
            "summary": "Leading AI laboratories have released updated benchmarks demonstrating massive automation breakthroughs in software engineering and data analysis."
        })

    selected_item = random.choice(news_candidates[:5])
    
    learning_topics = [
        "How Transformer Neural Networks Work (Self-Attention & Tokens)",
        "Diffusion Models & Generative AI Image Synthesis Step-by-Step",
        "Neural Network Backpropagation & Weights Optimization Simplified",
        "AI Vector Databases & Embeddings Concept Guide",
        "Large Language Model Quantization & Local GPU Inference",
        "Retrieval-Augmented Generation (RAG) Architecture Explained",
        "Autonomous AI Agentic Swarms & Multi-Agent Planning Systems"
    ]
    selected_learning = random.choice(learning_topics)

    print(f"   ✅ Selected News: {selected_item['title'][:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# =========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# =========================================
def generate_triple_scripts():
    print("🧠 Step 1: Generating Short, Long News, and Separate 3+ Min AI Learning Masterclass Packages...")
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    news_item, learning_topic = get_trending_news_and_learning_topic()
    news_context = f"Headline: {news_item['title']} | Summary: {news_item['summary']}"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    prompt_lines = [
        "You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.",
        f"Randomization Seed: {current_time}",
        f"News Story: {news_context}",
        f"Learning Topic: {learning_topic}",
        "",
        "CRITICAL DIRECTIVES:",
        "Generate THREE distinct video content packages:",
        "1. 'short': Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~40-50s spoken audio, total 90-120 words).",
        "2. 'long': Widescreen 16:9 Main AI News Video explaining the latest news in detail (10 slides, ~3 to 3.5 mins spoken audio, total 380-450 words, each slide containing 3-4 detailed sentences).",
        f"3. 'learning': SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining '{learning_topic}' step-by-step (12 slides, ~3.5 to 4 mins spoken audio, total 450-520 words, each slide containing 3-4 detailed technical sentences focusing exclusively on this single AI topic).",
        "",
        "CRITICAL CONTENT & MONETIZATION RULES:",
        "1. Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "2. CRITICAL: Do NOT make any slide a dedicated 'subscribe' slide! Every single slide must be packed with educational/news value.",
        "3. All titles, descriptions, and slide texts MUST be strictly in 100% ENGLISH.",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        f'    "title": "{sanitize_text(news_item["title"][:55])} | #Shorts",',
        '    "description": "Quick breakdown of latest AI news. #Shorts #AINews #Tech",',
        '    "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",',
        '    "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],',
        '    "slides": [',
        '      {"text": "Slide 1 sentence...", "prompt": "visual prompt 1", "badge": "BREAKING AI"},',
        '      {"text": "Slide 2 sentence...", "prompt": "visual prompt 2", "badge": "NEURAL AGENTS"},',
        '      {"text": "Slide 3 sentence...", "prompt": "visual prompt 3", "badge": "INDUSTRY IMPACT"},',
        '      {"text": "Slide 4 sentence...", "prompt": "visual prompt 4", "badge": "FUTURE OUTLOOK"},',
        '      {"text": "Slide 5 summary sentence...", "prompt": "visual prompt 5", "badge": "FINAL VERDICT"}',
        '    ]',
        '  },',
        '  "long": {',
        f'    "title": "{sanitize_text(news_item["title"][:75])} | FutureTech Pulse",',
        f'    "description": "Comprehensive deep dive into recent artificial intelligence developments: {sanitize_text(news_item["summary"])}",',
        '    "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",',
        '    "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 detailed 3-sentence paragraph...", "prompt": "visual prompt 1", "badge": "AI DEEP DIVE"},',
        '      {"text": "Slide 2 detailed 3-sentence paragraph...", "prompt": "visual prompt 2", "badge": "NEURAL TECH"},',
        '      {"text": "Slide 3 detailed 3-sentence paragraph...", "prompt": "visual prompt 3", "badge": "INNOVATION"},',
        '      {"text": "Slide 4 detailed 3-sentence paragraph...", "prompt": "visual prompt 4", "badge": "BENCHMARKS"},',
        '      {"text": "Slide 5 detailed 3-sentence paragraph...", "prompt": "visual prompt 5", "badge": "INTEGRATION"},',
        '      {"text": "Slide 6 detailed 3-sentence paragraph...", "prompt": "visual prompt 6", "badge": "ALIGNMENT"},',
        '      {"text": "Slide 7 detailed 3-sentence paragraph...", "prompt": "visual prompt 7", "badge": "SCALABILITY"},',
        '      {"text": "Slide 8 detailed 3-sentence paragraph...", "prompt": "visual prompt 8", "badge": "ENTERPRISE"},',
        '      {"text": "Slide 9 detailed 3-sentence paragraph...", "prompt": "visual prompt 9", "badge": "FUTURE HORIZON"},',
        '      {"text": "Slide 10 conclusion 3-sentence paragraph...", "prompt": "visual prompt 10", "badge": "FINAL INSIGHT"}',
        '    ]',
        '  },',
        '  "learning": {',
        f'    "title": "AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",',
        f'    "description": "Master {learning_topic} step-by-step in this comprehensive 3-minute educational AI slideshow lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 detailed 4-sentence masterclass introduction...", "prompt": "visual prompt 1", "badge": "LESSON OVERVIEW"},',
        '      {"text": "Slide 2 detailed 4-sentence core foundation...", "prompt": "visual prompt 2", "badge": "CORE FOUNDATION"},',
        '      {"text": "Slide 3 detailed 4-sentence vector embeddings...", "prompt": "visual prompt 3", "badge": "VECTOR EMBEDDINGS"},',
        '      {"text": "Slide 4 detailed 4-sentence semantic matrix...", "prompt": "visual prompt 4", "badge": "SEMANTIC MATRIX"},',
        '      {"text": "Slide 5 detailed 4-sentence attention mechanism...", "prompt": "visual prompt 5", "badge": "ATTENTION LAYERS"},',
        '      {"text": "Slide 6 detailed 4-sentence parallel computation...", "prompt": "visual prompt 6", "badge": "PARALLEL COMPUTATION"},',
        '      {"text": "Slide 7 detailed 4-sentence loss functions...", "prompt": "visual prompt 7", "badge": "GRADIENT DESCENT"},',
        '      {"text": "Slide 8 detailed 4-sentence backpropagation...", "prompt": "visual prompt 8", "badge": "WEIGHT UPDATES"},',
        '      {"text": "Slide 9 detailed 4-sentence alignment DPO...", "prompt": "visual prompt 9", "badge": "ALIGNMENT & DPO"},',
        '      {"text": "Slide 10 detailed 4-sentence autonomous agents...", "prompt": "visual prompt 10", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "Slide 11 detailed 4-sentence quantization inference...", "prompt": "visual prompt 11", "badge": "INFERENCE SPEEDUP"},',
        '      {"text": "Slide 12 detailed 4-sentence strategic conclusion...", "prompt": "visual prompt 12", "badge": "STRATEGIC IMPACT"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = chr(10).join(prompt_lines)

    # --- PROVIDER 1: Gemini API ---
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
                        content = json.loads(response.text.strip())
                        if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                            print(f"   ✅ Gemini ({g_model}) success!")
                            return content
                except Exception as e:
                    print(f"   ⚠️ Gemini model '{g_model}' note: {e}")
                    time.sleep(1)
        except Exception as e:
            print(f"   ⚠️ Gemini client error: {e}")

    # --- PROVIDER 2: Groq API ---
    if groq_key and Groq:
        try:
            print("   [Provider 2] Switching to Groq API...")
            groq_client = Groq(api_key=groq_key)
            groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "llama3-70b-8192"]

            for model in groq_models:
                try:
                    print(f"   Trying Groq model: '{model}'...")
                    completion = groq_client.chat.completions.create(
                        model=model,
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"},
                        max_tokens=3200
                    )
                    raw_text = completion.choices[0].message.content.strip()
                    content = json.loads(raw_text)
                    if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                        print(f"   ✅ Groq ({model}) success!")
                        return content
                except Exception as err:
                    print(f"   ⚠️ Groq model '{model}' skipped: {err}")
        except Exception as e:
            print(f"   ⚠️ Groq API error: {e}")

    # --- PROVIDER 3: OpenRouter API ---
    if openrouter_key:
        try:
            print("   [Provider 3] Switching to OpenRouter Free API...")
            headers = {"Authorization": f"Bearer {openrouter_key}", "Content-Type": "application/json"}
            openrouter_models = ["google/gemini-2.0-flash-exp:free", "meta-llama/llama-3.3-70b-instruct:free", "deepseek/deepseek-r1:free"]
            s_op = "https" + "://"
            d_op = "openrouter" + ".ai"
            for model in openrouter_models:
                try:
                    res = requests.post(f"{s_op}{d_op}/api/v1/chat/completions", headers=headers, json={"model": model, "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_object"}}, timeout=20)
                    if res.status_code == 200:
                        content = json.loads(res.json()["choices"][0]["message"]["content"])
                        if isinstance(content, dict) and "short" in content and "long" in content and "learning" in content:
                            print(f"   ✅ OpenRouter ({model}) success!")
                            return content
                except Exception:
                    pass
        except Exception as e:
            print(f"   ⚠️ OpenRouter API error: {e}")

    # --- PROVIDER 4: Rich Procedural Script Generator (3.5+ Minute Depth) ---
    print("   ⚠️ Remote AI APIs busy. Generating Rich 3.5+ Minute Script Package...")
    t_head = sanitize_text(news_item['title'])
    t_sum = sanitize_text(news_item['summary'])

    return {
        "short": {
            "title": f"BREAKING: {t_head[:55]} | #Shorts",
            "description": f"Latest AI news update: {t_sum[:200]} #Shorts #AINews #Tech",
            "thumb_prompt": "humanoid robot engineer glowing holographic cybernetics dark neon tech",
            "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],
            "slides": [
                {"text": f"Breaking AI news today: {t_head}.", "prompt": "glowing cybernetic AI brain dark cyan neon 8k", "badge": "BREAKING AI"},
                {"text": f"Here are the primary details: {t_sum}", "prompt": "humanoid robot working at holographic terminal", "badge": "NEWS BREAKDOWN"},
                {"text": "Tech industry analysts report this breakthrough will significantly accelerate enterprise automation across multiple sectors.", "prompt": "quantum computing server room glowing blue data streams", "badge": "INDUSTRY IMPACT"},
                {"text": "As deployment expands globally, leading researchers highlight key safety and benchmark performance metrics.", "prompt": "cybersecurity shield glowing neon circuit background", "badge": "SAFETY & CONTROL"},
                {"text": "Stay ahead of the curve as artificial intelligence reshapes software engineering and hardware infrastructure globally.", "prompt": "futuristic city skyline floating network glowing nodes", "badge": "FUTURE HORIZON"}
            ]
        },
        "long": {
            "title": f"INSANE: {t_head[:75]} | FutureTech Pulse",
            "description": f"Comprehensive deep dive into recent artificial intelligence developments: {t_sum}",
            "thumb_prompt": "quantum supercomputing server matrix glowing cyan AI brain 8k render",
            "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech Pulse. Today we are conducting an in-depth analysis of landmark developments regarding {t_head}. This breakthrough represents a major milestone in modern autonomous AI engineering.", "prompt": "futuristic glowing cybernetic AI brain 8k", "badge": "AI DEEP DIVE"},
                {"text": f"To understand the significance of this news, let us analyze the core summary: {t_sum}. Engineering teams have been optimizing latency and throughput to support large-scale enterprise deployments.", "prompt": "high tech robotics laboratory dark aesthetic", "badge": "NEWS ANALYSIS"},
                {"text": "Leading research laboratories demonstrate that this new architecture dramatically improves execution speed and task efficiency. Benchmark results show consistent gains over previous generation foundation models.", "prompt": "floating holographic code matrix glowing cyan", "badge": "SOFTWARE INNOVATION"},
                {"text": "In rigorous evaluations, the neural system surpassed industry standards in complex logical reasoning, code synthesis, and multi-modal understanding. Researchers attribute this leap to optimized attention scaling.", "prompt": "supercomputer server room glowing neon circuit trails", "badge": "BENCHMARK MILESTONE"},
                {"text": "Major cloud infrastructure providers are already preparing to integrate these models directly into enterprise developer platforms. This integration will enable seamless automated agent workflows for enterprise clients.", "prompt": "futuristic digital globe with connected data streams", "badge": "ENTERPRISE INTEGRATION"},
                {"text": "At the same time, safety researchers are introducing novel alignment frameworks to ensure reliable and predictable model behavior. Guardrails and real-time monitoring prevent unintended system outputs.", "prompt": "cybersecurity shield visual glowing neon lock code", "badge": "SAFETY & ALIGNMENT"},
                {"text": "Hardware manufacturers are expanding specialized TPU and GPU accelerator clusters to handle the massive compute demands of these models. Energy efficiency remains a key design parameter for next-gen data centers.", "prompt": "GPU silicon microchip wafer glowing gold circuits", "badge": "HARDWARE COMPUTATION"},
                {"text": "Open-source communities are rapidly developing lightweight quantized versions of these architectures. This allows independent developers to run advanced neural models on consumer-grade local hardware.", "prompt": "local workstation computer glowing cyan matrix code", "badge": "OPEN SOURCE AGILITY"},
                {"text": "Industry analysts project that these autonomous systems will become the primary foundation for software engineering within the decade. Organizations adopting early are gaining significant operational advantages.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "As these models evolve from experimental benchmarks into core technical infrastructure, remaining informed on fundamental breakthroughs is essential for every developer and technology leader.", "prompt": "futuristic software engineer analyzing holographic data dashboard", "badge": "FINAL VERDICT"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (3-Min Masterclass) | FutureTech Pulse",
            "description": f"Master the mechanics of {learning_topic} in this 3-minute educational slideshow lesson.",
            "thumb_prompt": "glowing holographic AI agent brain learning diagram masterclass cyan neon 8k",
            "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this 3-minute lesson, we are breaking down {learning_topic} step-by-step. Understanding these technical foundations gives software engineers and creators a strategic advantage.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first look at how traditional deterministic algorithms differ from high-dimensional neural representations. Modern neural models map complex inputs into continuous vector spaces.", "prompt": f"data flow matrix comparison {learning_topic} glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into dense mathematical vector embeddings. These high-dimensional embeddings encode rich semantic and contextual properties.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vectors allow the neural model to capture nuanced relationships across thousands of dimensions simultaneously. Geometry in vector space determines semantic similarity between concepts.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence. This allows the model to process long-range dependencies dynamically.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By computing these attention scores in parallel across dedicated tensor cores, modern GPUs scale computation to billions of parameters seamlessly. Parallel processing is the key to training massive models.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across parameters.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "Optimizers like AdamW use momentum and adaptive learning rates to navigate non-convex loss landscapes efficiently. Proper hyperparameter tuning prevents vanishing gradients and model divergence during training.", "prompt": "backpropagation neural network weight updates glowing nodes", "badge": "OPTIMIZATION DYNAMICS"},
                {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpfulness.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},
                {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex workflows.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},
                {"text": "Mastering these architectural foundations gives software engineers and tech creators a massive strategic edge as artificial intelligence transforms software development and technology infrastructure globally.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC IMPACT"}
            ]
        }
    }

# =========================================
# STEP 2: Voiceover Audio Generator
# =========================================
async def synthesize_slide_audio(text, output_file, slide_idx=0):
    """
    Synthesizes ultra-realistic human voiceover audio using edge-tts with voice rotation,
    speech rate tuning, exponential backoff retries, and automatic gTTS fallback.
    """
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-AvaMultilingualNeural", "en-US-GuyNeural"]
    
    for attempt in range(5):
        voice = voices[(slide_idx + attempt) % len(voices)]
        try:
            communicate = edge_tts.Communicate(speech_text, voice, rate="+3%", pitch="-1Hz")
            await communicate.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f"   ⚠️ edge-tts attempt {attempt+1}/5 failed ({e}). Retrying...")
            await asyncio.sleep(1.5 * (attempt + 1))
            
    try:
        print("   ⚠️ edge-tts endpoints busy. Switching to gTTS fallback engine...")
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
    s_music = "https" + "://"
    d_music = "cdn.pixabay" + ".com"
    url = f"{s_music}{d_music}/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception as e:
        print(f"   ⚠️ Music download note: {e}")
    return None

# =========================================
# DYNAMIC VISUAL ENGINE: PROCEDURAL & STOCK AI IMAGES
# =========================================
s_u = "https" + "://"
d_u = "images.unsplash" + ".com"
UNSPLASH_TECH_PHOTOS = [
    f"{s_u}{d_u}/photo-1618005182384-a83a8bd57fbe?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1620712943543-bcc4688e7485?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1526374965328-7f61d4dc18c5?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1550751827-4bd374c3f58b?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1518770660439-4636190af475?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1677442136019-21780efad99a?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1639762681485-074b7f938ba0?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1507413245164-6160d8298b31?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1531297484001-80022131f5a1?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1558494949-ef010cbdcc31?auto=format&fit=crop&w={{w}}&h={{h}}&q=80",
    f"{s_u}{d_u}/photo-1504384308090-c894fdcc538d?auto=format&fit=crop&w={{w}}&h={{h}}&q=80"
]

def generate_procedural_background(width, height, prompt="cybertech", slide_idx=0):
    """
    Generates dynamic, visually distinct neural network & cybertech graphic canvases per slide.
    """
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    
    palettes = [
        [(56, 189, 248, 120), (236, 72, 153, 120), (168, 85, 247, 120)],  # Cyan / Pink / Violet
        [(250, 204, 21, 120), (56, 189, 248, 120), (16, 185, 129, 120)],   # Gold / Cyan / Emerald
        [(168, 85, 247, 120), (244, 63, 94, 120), (56, 189, 248, 120)],   # Purple / Crimson / Blue
        [(16, 185, 129, 120), (56, 189, 248, 120), (250, 204, 21, 120)],  # Emerald / Cyan / Gold
        [(244, 63, 94, 120), (147, 51, 234, 120), (56, 189, 248, 120)]    # Crimson / Purple / Blue
    ]
    colors = palettes[slide_idx % len(palettes)]
    
    # Glowing Nebulae Orbs
    random.seed(42 + slide_idx * 17)
    for i in range(14):
        cx = random.randint(0, width)
        cy = random.randint(0, height)
        rad = random.randint(180, 320)
        draw.ellipse([cx-rad, cy-rad, cx+rad, cy+rad], fill=colors[i % len(colors)])
        
    img = img.filter(PIL.ImageFilter.GaussianBlur(30))
    draw_fg = PIL.ImageDraw.Draw(img)
    
    # Circuit Grid Overlay
    grid_spacing = 40
    for y in range(0, height, grid_spacing):
        draw_fg.line([(0, y), (width, y)], fill=(255, 255, 255, 10))
    for x in range(0, width, grid_spacing):
        draw_fg.line([(x, 0), (x, height)], fill=(255, 255, 255, 10))
        
    # Floating Glowing Neural Nodes & Connection Lines
    nodes = []
    for _ in range(12):
        nx = random.randint(100, width - 100)
        ny = random.randint(100, height - 100)
        nodes.append((nx, ny))
        
    for i in range(len(nodes)):
        for j in range(i+1, len(nodes)):
            dist = np.hypot(nodes[i][0] - nodes[j][0], nodes[i][1] - nodes[j][1])
            if dist < 420:
                draw_fg.line([nodes[i], nodes[j]], fill=(56, 189, 248, 45), width=2)
                
    for nx, ny in nodes:
        draw_fg.ellipse([nx-12, ny-12, nx+12, ny+12], fill=(250, 204, 21, 220), outline=(255, 255, 255), width=2)
        
    return img.convert("RGB")

# =========================================
# STEP 3: High-CTR Catchy Thumbnail Generator (Zero Truncation)
# =========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)
    base_img = None

    # Source 1: Pollinations AI
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    s_pol = "https" + "://"
    d_pol = "image.pollinations" + ".ai"
    img_url_pollinations = f"{s_pol}{d_pol}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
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
            u_url = UNSPLASH_TECH_PHOTOS[0].format(w=width, h=height)
            res = requests.get(u_url, timeout=8)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    # Source 3: Procedural Radial Canvas
    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual, slide_idx=1).convert("RGBA")

    # Readability Overlay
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

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    # Extract 3 to 4 Word Punchy Viral Hook (Zero Truncation)
    words = clean_title.split()
    short_hook = " ".join(words[:4]).upper()
    if len(short_hook) > 28:
        short_hook = " ".join(words[:3]).upper()
    if not short_hook:
        short_hook = "AI BREAKTHROUGH 2026"

    badge_font = get_font(38 if is_short else 44)
    cta_font = get_font(34 if is_short else 40)

    if is_short:
        # Vertical 9:16 Thumbnail Design
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        # Translucent Glass Box
        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 160), outline=border_color, width=6)
        
        # Split short hook into 2 punchy lines
        words_hook = short_hook.split()
        mid = max(1, len(words_hook) // 2)
        line1 = " ".join(words_hook[:mid])
        line2 = " ".join(words_hook[mid:])
        
        title_font = get_font(68)
        y_off = 1200
        for idx, line in enumerate([line1, line2]):
            if not line: continue
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx == 0 else (56, 189, 248)
            draw.text((90, y_off), line, fill=text_color, font=title_font)
            y_off += 130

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
        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=6)

        words_hook = short_hook.split()
        mid = max(1, len(words_hook) // 2)
        line1 = " ".join(words_hook[:mid])
        line2 = " ".join(words_hook[mid:])

        title_font = get_font(72)
        y_off = 260
        for idx, line in enumerate([line1, line2]):
            if not line: continue
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx == 0 else (255, 255, 255)
            draw.text((90, y_off), line, fill=text_color, font=title_font)
            y_off += 140

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# =========================================
# STEP 4: Motion-Animated Video Engine (Word-by-Word Subtitles + Ken Burns Zoom)
# =========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46)
    font_badge = get_font(32 if is_short else 36)

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        # 1. Synthesize voiceover audio for this slide
        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, slide_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 3.5)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # 2. Copyright-Safe Multi-Tier Image Provider
        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{slide_prompt}, dark cyber aesthetic 8k high quality render")
        scheme_pol = "https" + "://"
        d_pol = "image.pollinations" + ".ai"
        img_url = f"{scheme_pol}{d_pol}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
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
                u_url = UNSPLASH_TECH_PHOTOS[idx % len(UNSPLASH_TECH_PHOTOS)].format(w=width, h=height)
                res = requests.get(u_url, timeout=6)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open(img_path, "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
            except Exception:
                pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt, slide_idx=idx)

        base_img.save(img_path)

        # 3. Dynamic Motion Frame Generator with Real-Time Word-by-Word Subtitles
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

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge):
            progress = min(t / max(dur, 0.1), 1.0)
            
            # Ken Burns Continuous Motion Zoom & Pan
            scale = 1.0 + 0.18 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (30 * progress))
            crop_y = int(((h_scaled - h) // 2) + (20 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert("RGBA")

            # Draw Overlays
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
                draw.rectangle([(60, 1240), (1020, 1680)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                # Word-by-Word Yellow Highlight Animation
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 1270
                word_counter = 0
                for line_words in lines[:6]:
                    x = 90
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 58

            else: # Widescreen 16:9
                # Top Badge
                draw.rectangle([(100, 50), (750, 120)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=2)
                draw.text((130, 72), f"FUTURETECH AI | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

                # AI Content Disclaimer Badge
                draw.rectangle([(1400, 50), (1820, 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
                draw.text((1430, 70), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(26))

                # Subtitle Container Box
                draw.rectangle([(100, 700), (1820, 960)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

                # Word-by-Word Yellow Highlight Animation
                total_words = max(len(words), 1)
                active_word_idx = int(progress * total_words)

                y_start = 730
                word_counter = 0
                for line_words in lines[:4]:
                    x = 130
                    for w_text in line_words:
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

            # Bottom Moving Progress Bar
            bar_y = h - 20 if is_short else h - 14
            draw.rectangle([(0, bar_y), (int(w * progress), bar_y + 14)], fill=(56, 189, 248))

            final_frame = PIL.Image.alpha_composite(cropped, overlay).convert("RGB")
            return np.array(final_frame)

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

    scheme_yt = "https" + "://"
    d_yt = "oauth2.googleapis" + ".com"
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=f"{scheme_yt}{d_yt}/token",
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    
    youtube = build("youtube", "v3", credentials=creds)
    
    aff_link1 = scheme_yt + "elevenlabs" + ".io/affiliates"
    aff_link2 = scheme_yt + "vidiq" + ".com/affiliate/"
    aff_link3 = scheme_yt + "digitalocean" + ".com/affiliates"
    aff_link4 = scheme_yt + "grammarly" + ".com/affiliates"

    n = chr(10)
    affiliate_footer = (
        n + n
        + "🎁 FREE AI & DEVELOPER TOOLS (TRY FOR FREE):" + n
        + f"🤖 Free AI Voice Synthesis (ElevenLabs): {aff_link1}" + n
        + f"📈 Free YouTube SEO & Keyword Tool (VidIQ): {aff_link2}" + n
        + f"💻 Get $200 Free Cloud Server Credits (DigitalOcean): {aff_link3}" + n
        + f"✍️ Free AI Writing Assistant (Grammarly): {aff_link4}" + n
        + n
        + "--------------------------------------------------" + n
        + "⚖️ AFFILIATE DISCLOSURE:" + n
        + "Some links above are affiliate links. If you sign up or purchase through them, this channel earns a small commission at no extra cost to you. Thank you for supporting the channel!" + n
    )

    full_description = (
        f"{clean_desc[:3800]}"
        + n + n
        + "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education."
        + n + n
        + "⚖️ LEGAL COMPLIANCE & FAIR USE STATEMENT:"
        + n
        + "This video presents transformative educational commentary under 17 U.S.C. Section 107."
        + affiliate_footer
    )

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
    
    # 1. Render & Upload Short Video (9:16 Vertical, derived from Main News)
    print(chr(10) + "--- 1. GENERATING YOUTUBE SHORT VIDEO (9:16 VERTICAL) ---")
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
    print(chr(10) + "--- 2. GENERATING MAIN AI NEWS VIDEO (16:9 WIDESCREEN, 3.5+ MINS) ---")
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
    print(chr(10) + "--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN, 3.5+ MINS) ---")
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
