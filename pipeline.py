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

try:
    from moviepy.editor import (
        VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
        CompositeAudioClip, concatenate_videoclips
    )
except ImportError:
    try:
        from moviepy.video.VideoClip import VideoClip
        from moviepy.video.compositing.concatenate import concatenate_videoclips
        from moviepy.audio.io.AudioFileClip import AudioFileClip
        from moviepy.audio.AudioClip import CompositeAudioClip
        from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
        from moviepy.video.VideoClip import ImageClip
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

# Language filter to enforce 100% English script text
def is_english_text(text):
    if not text:
        return True
    clean = str(text)
    non_ascii_count = sum(1 for char in clean if ord(char) > 127)
    if non_ascii_count > 3:
        return False
    return True

# ==========================================
# STEP 0: Real-Time AI News & Educational Topic Ingestion
# ==========================================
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

    for url in rss_feeds:
        try:
            if feedparser:
                feed = feedparser.parse(url)
                for entry in feed.entries[:10]:
                    title = entry.get("title", "")
                    summary = entry.get("summary", "")[:300]
                    full_text = f"{title} {summary}".lower()
                    
                    if is_english_text(title) and any(kw in full_text for kw in ai_keywords):
                        clean_title = sanitize_text(title.replace('"', "'").replace("\n", " "))
                        clean_summary = sanitize_text(summary.replace('"', "'").replace("\n", " "))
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
        "AI Vector Databases & Embeddings Concept Guide"
    ]
    selected_learning = random.choice(learning_topics)

    sel_t = selected_item.get("title", "")
    print(f"   ✅ Selected News: {sel_t[:70]}...")
    print(f"   🎓 Selected AI Learning Topic: {selected_learning}")
    return selected_item, selected_learning

# ==========================================
# STEP 1: Multi-Provider AI Script Generation Engine
# ==========================================
def generate_triple_scripts():
    """
    Generates 3 distinct script packages:
    1. Short (9:16 vertical)
    2. Long (16:9 news deep dive)
    3. Learning (16:9 educational masterclass)
    """
    news_item, learning_topic = get_trending_news_and_learning_topic()
    n_title = news_item.get("title", "Breaking AI Update")
    n_summary = news_item.get("summary", "")
    print(f"📝 Step 1: Generating triple scripts for News: '{n_title[:45]}...' & Lesson: '{learning_topic}'...")

    news_context = f"Headline: {n_title} | Summary: {n_summary}"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    n_short = n_title[:60]
    n_long = n_title[:80]
    n_sum = n_summary[:200]

    prompt_lines = [
        "You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.",
        f"Randomization Seed: {current_time}",
        f"News Story: {news_context}",
        f"Learning Topic: {learning_topic}",
        "",
        "CRITICAL DIRECTIVES:",
        "Generate THREE distinct video content packages:",
        "1. \"short\": Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~40-50s spoken audio, total 90-120 words).",
        "2. \"long\": Widescreen 16:9 Main AI News Video explaining the latest news in detail (10 slides, ~3.5-4 mins spoken audio, total 380-450 words with 3 to 4 detailed sentences per slide).",
        f"3. \"learning\": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining '{learning_topic}' step-by-step (12 slides, ~3.5-4 mins spoken audio, total 480-550 words focusing exclusively on this single AI topic). CRITICAL: Each slide in 'learning' MUST contain 2 to 3 rich, detailed technical sentences (40-45 words per slide) to ensure deep educational coverage and a full 3.5-minute video duration. The 12th slide MUST be an explicit, warm subscribe call-to-action thanking viewers and asking them to like and subscribe for daily AI lessons.",
        "",
        "IMPORTANT: Do NOT include any edition numbers, run IDs, or 'Ed. #' tags in titles or descriptions!",
        "CRITICAL LANGUAGE RULE: Must be strictly 100% in ENGLISH.",
        "",
        "Return ONLY a valid JSON object with this exact structure:",
        "{",
        '  "short": {',
        f'    "title": "{n_short} | #Shorts",',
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
        f'    "title": "{n_long} | FutureTech Pulse",',
        f'    "description": "Comprehensive deep dive into recent artificial intelligence developments: {n_sum}",',
        '    "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",',
        '    "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 detailed explanation...", "prompt": "visual prompt 1", "badge": "AI DEEP DIVE"},',
        '      {"text": "Slide 2 detailed explanation...", "prompt": "visual prompt 2", "badge": "NEURAL TECH"},',
        '      {"text": "Slide 3 detailed explanation...", "prompt": "visual prompt 3", "badge": "INNOVATION"},',
        '      {"text": "Slide 4 detailed explanation...", "prompt": "visual prompt 4", "badge": "BENCHMARKS"},',
        '      {"text": "Slide 5 detailed explanation...", "prompt": "visual prompt 5", "badge": "INTEGRATION"},',
        '      {"text": "Slide 6 detailed explanation...", "prompt": "visual prompt 6", "badge": "ALIGNMENT"},',
        '      {"text": "Slide 7 detailed explanation...", "prompt": "visual prompt 7", "badge": "FUTURE HORIZON"},',
        '      {"text": "Slide 8 detailed explanation...", "prompt": "visual prompt 8", "badge": "GLOBAL IMPACT"},',
        '      {"text": "Slide 9 detailed explanation...", "prompt": "visual prompt 9", "badge": "STRATEGIC VISION"},',
        '      {"text": "Thank you for watching FutureTech Pulse! Like this video and subscribe right now for daily comprehensive coverage of artificial intelligence!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}',
        '    ]',
        '  },',
        '  "learning": {',
        f'    "title": "AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse",',
        f'    "description": "Master {learning_topic} step-by-step in this comprehensive educational AI masterclass lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Welcome to FutureTech AI Academy. In this comprehensive masterclass lesson, we are breaking down the core principles of artificial intelligence step-by-step from fundamental architecture to real-world deployment.", "prompt": "futuristic holographic academy classroom glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},',
        '      {"text": "To master this concept, we first examine how traditional data algorithms differ from high-dimensional neural representations. Modern AI models process information by projecting unstructured input data into continuous mathematical vector spaces.", "prompt": "data flow matrix comparison glowing cyan data streams", "badge": "CORE FOUNDATION"},',
        '      {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into dense mathematical vector embeddings. These high-dimensional vectors capture complex semantic relationships across thousands of contextual dimensions simultaneously.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},',
        '      {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence. This allows the neural network to focus dynamically on key relationships regardless of distance within the text.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},',
        '      {"text": "By computing these multi-head attention scores in parallel, modern GPU clusters scale computation across hundreds of billions of parameters seamlessly. This parallel processing architecture is what enables massive foundation models to train efficiently.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},',
        '      {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across billions of parameters using gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},',
        '      {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpful conversational responses.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},',
        '      {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex code workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on edge devices and local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},',
        '      {"text": "Retrieval-augmented generation connects neural models with external vector databases in real-time. This architectural pattern eliminates hallucinations by grounding model responses in verified live documentation.", "prompt": "RAG vector database search neural query cyan matrix", "badge": "GROUNDED REASONING"},',
        '      {"text": "Mastering these architectural foundations gives software engineers and tech creators a massive strategic advantage in the rapidly evolving artificial intelligence landscape globally.", "prompt": "multimodal AI brain robotics control cybernetic vision", "badge": "STRATEGIC ADVANTAGE"},',
        '      {"text": "Thank you for watching this FutureTech Pulse AI masterclass! Make sure to like this video, leave your thoughts in the comments below, and subscribe right now for daily cutting-edge AI lessons and tech updates!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = "\n".join(prompt_lines)

    # 1. Gemini API Fallbacks
    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key and genai:
        gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro", "models/gemini-2.0-flash"]
        for g_model in gemini_models:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                if response and response.text:
                    parsed = json.loads(response.text.strip())
                    if isinstance(parsed, dict) and "short" in parsed and "long" in parsed and "learning" in parsed:
                        print(f"   ✅ Gemini ({g_model}) script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")
                time.sleep(0.5)

    # 2. Groq API Fallbacks
    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key and Groq:
        groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile", "llama-3.1-8b-instant", "mixtral-8x7b-32768", "gemma2-9b-it", "llama-3.2-11b-vision-preview"]
        for q_model in groq_models:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                    max_tokens=3500
                )
                if completion.choices and completion.choices[0].message.content:
                    parsed = json.loads(completion.choices[0].message.content.strip())
                    if isinstance(parsed, dict) and "short" in parsed and "long" in parsed and "learning" in parsed:
                        print(f"   ✅ Groq ({q_model}) script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Groq model '{q_model}' note: {e}")

    # 3. Local Procedural Script Generator Fallback
    print("   💡 Using local procedural 12-slide masterclass & news script generator...")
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
                {"text": "Leading research laboratories demonstrate that this new architecture dramatically improves execution speed and context retention.", "prompt": "floating holographic code matrix glowing cyan", "badge": "SOFTWARE INNOVATION"},
                {"text": "In rigorous benchmark evaluations, the neural system surpassed existing industry standards in reasoning and multi-step planning.", "prompt": "supercomputer server room glowing neon circuit trails", "badge": "BENCHMARK PERFORMANCE"},
                {"text": "Major cloud infrastructure providers are already preparing to integrate these models into enterprise software workflows globally.", "prompt": "futuristic digital globe with connected data streams", "badge": "ENTERPRISE INTEGRATION"},
                {"text": "At the same time, security researchers are introducing novel alignment frameworks to ensure reliable and safe operations.", "prompt": "cybersecurity shield visual glowing neon lock code", "badge": "SAFETY & ALIGNMENT"},
                {"text": "Industry experts project that these neural systems will become the primary engine for software engineering within the decade.", "prompt": "futuristic city skyline at night floating glowing network", "badge": "FUTURE HORIZON"},
                {"text": "Autonomous software agents will soon execute full product lifecycles independently based on natural language commands.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "AUTONOMOUS FUTURE"},
                {"text": "Understanding these technological shifts gives software creators and researchers a massive strategic edge in the evolving tech ecosystem.", "prompt": "futuristic software developer collaborating with AI hologram", "badge": "STRATEGIC ADVANTAGE"},
                {"text": "Thank you for watching FutureTech Pulse! Make sure to like this video, leave a comment, and subscribe right now for daily comprehensive AI coverage!", "prompt": "futuristic neon subscribe banner cyan dark", "badge": "SUBSCRIBE FOR MORE"}
            ]
        },
        "learning": {
            "title": f"AI EXPLAINED: {learning_topic} (Full Masterclass) | FutureTech Pulse",
            "description": f"Master the mechanics of {learning_topic} in this comprehensive educational slideshow lesson.",
            "thumb_prompt": "glowing holographic AI agent brain learning diagram masterclass cyan neon 8k",
            "tags": build_viral_tags(learning_topic, ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"]),
            "slides": [
                {"text": f"Welcome to FutureTech AI Academy. In this comprehensive lesson, we are breaking down {learning_topic} step-by-step from core math to real-world code implementation.", "prompt": f"futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k", "badge": "LESSON OVERVIEW"},
                {"text": "To master this concept, we first examine how traditional data algorithms differ from high-dimensional neural representations. Modern AI models process information by projecting unstructured data into continuous mathematical vector spaces.", "prompt": f"data flow matrix comparison {learning_topic} glowing cyan data streams", "badge": "CORE FOUNDATION"},
                {"text": "At the heart of this system lies an encoder mechanism that transforms raw input tokens into dense mathematical vector embeddings. These high-dimensional vectors capture complex semantic relationships across thousands of contextual dimensions simultaneously.", "prompt": "vector embeddings space 3d spatial data nodes glowing blue", "badge": "VECTOR EMBEDDINGS"},
                {"text": "These mathematical vectors allow the neural model to capture semantic relationships across thousands of dimensions simultaneously. By calculating dot-product similarities, the model determines how concepts correlate in high-dimensional space.", "prompt": "synaptic neural connections firing glowing nodes network", "badge": "SEMANTIC MATRIX"},
                {"text": "Next, multi-head self-attention mechanisms calculate contextual importance weights for every token relative to the overall sequence. This allows the neural network to focus dynamically on key relationships regardless of distance within the text.", "prompt": "multi head attention mechanism visualization glowing beams", "badge": "ATTENTION LAYERS"},
                {"text": "By computing these attention scores in parallel, modern GPU clusters scale computation across hundreds of billions of parameters seamlessly. This parallel processing architecture is what enables massive foundation models to train efficiently.", "prompt": "supercomputer parallel processing GPU cluster neon trails", "badge": "PARALLEL COMPUTATION"},
                {"text": "During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs. Backpropagation calculates partial derivatives, updating synaptic weights across billions of parameters using gradient descent optimization.", "prompt": "gradient descent mathematical surface optimization 3d graph", "badge": "GRADIENT DESCENT"},
                {"text": "To align raw neural outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune model behavior. This process ensures safety, factual grounding, and helpful conversational responses.", "prompt": "human feedback alignment neural network reward optimization", "badge": "ALIGNMENT & DPO"},
                {"text": "In real-world deployment, these trained foundation models power autonomous AI software agents. These digital agents perceive environments, formulate strategic multi-step plans, and execute complex code workflows independently.", "prompt": "autonomous AI software agent working on holographic dashboard", "badge": "REAL WORLD AGENTS"},
                {"text": "To reduce computational overhead and latency, modern models utilize INT8 quantization and speculative decoding. These architectural optimizations enable powerful AI models to run efficiently on edge devices and local hardware.", "prompt": "chip architecture local AI edge computing neural processor", "badge": "INFERENCE SPEEDUP"},
                {"text": "Retrieval-augmented generation connects neural models with external vector databases in real-time. This architectural pattern eliminates hallucinations by grounding model responses in verified live documentation.", "prompt": "RAG vector database search neural query cyan matrix", "badge": "GROUNDED REASONING"},
                {"text": "Thank you for watching this FutureTech Pulse AI masterclass! Make sure to like this video, leave your thoughts in the comments below, and subscribe right now for daily cutting-edge AI lessons and tech updates!", "prompt": "futuristic neon academy subscribe button glowing circuit", "badge": "SUBSCRIBE FOR LESSONS"}
            ]
        }
    }

# ==========================================
# STEP 2: Voiceover Audio Generator
# ==========================================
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
        r'\bHUD\b': 'H.U.D.',
        r'\bNVIDIA\b': 'N.V.I.D.I.A.',
        r'\bRLHF\b': 'R.L.H.F.',
        r'\bDPO\b': 'D.P.O.',
        r'\bRAG\b': 'R.A.G.'
    }
    for pattern, repl in replacements.items():
        clean = re.sub(pattern, repl, clean)
    return clean

async def synthesize_slide_audio(text, output_file, slide_idx=0):
    """
    Synthesizes ultra-realistic human voiceover audio using edge-tts with voice modulation 
    (speech rate +2%, pitch -1Hz), alternating male & female voices across slides, and gTTS fallback.
    """
    speech_text = prepare_speech_text(text)
    
    # Alternating Male & Female Neural Voices for Natural Human Conversation
    voices = [
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural",
        "en-US-AriaNeural",
        "en-US-ChristopherNeural"
    ]
    
    if edge_tts:
        for attempt in range(4):
            voice_candidate = voices[(slide_idx + attempt) % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech_text, voice_candidate, rate="+2%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(0.6)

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

# Procedural Cyberpunk Dynamic Background Generator
def generate_procedural_background(width, height, prompt="cybertech", slide_idx=0):
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    color_palettes = [
        [(56, 189, 248, 110), (236, 72, 153, 110), (168, 85, 247, 110)],
        [(250, 204, 21, 110), (16, 185, 129, 110), (56, 189, 248, 110)],
        [(168, 85, 247, 110), (244, 63, 94, 110), (250, 204, 21, 110)],
        [(16, 185, 129, 110), (56, 189, 248, 110), (236, 72, 153, 110)]
    ]
    colors = color_palettes[slide_idx % len(color_palettes)]
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        r = random.randint(180, 320)
        draw.ellipse([x0-r, y0-r, x0+r, y0+r], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(28))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 50):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    for x in range(0, width, 50):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 12))
    
    # Draw central neural network nodes
    cx, cy = width // 2, height // 2
    for angle in range(0, 360, 45):
        rad = np.radians(angle)
        nx = int(cx + 250 * np.cos(rad))
        ny = int(cy + 250 * np.sin(rad))
        draw_grid.line([(cx, cy), (nx, ny)], fill=(56, 189, 248, 80), width=2)
        draw_grid.ellipse([nx-12, ny-12, nx+12, ny+12], fill=(250, 204, 21, 200))
    draw_grid.ellipse([cx-25, cy-25, cx+25, cy+25], fill=(236, 72, 153, 240))
    
    return img.convert("RGB")

# ==========================================
# STEP 3: Copyright-Safe Multi-Source High-CTR Catchy Thumbnail Generator
# ==========================================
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
        res = requests.get(img_url_pollinations, timeout=8)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception as e:
        print(f"   ⚠️ Pollinations thumbnail note: {e}")

    # Source 2: Unsplash Tech Photo Fallback (License Free)
    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5"
        ]
        for photo in stock_photos:
            try:
                unsplash_url = f"{photo}?auto=format&fit=crop&w={width}&h={height}&q=80"
                res = requests.get(unsplash_url, timeout=6)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open("thumb_bg_temp.png", "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
                    break
            except Exception:
                pass

    # Source 3: Procedural High-Contrast Radial Canvas
    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

    # Apply Translucent Overlay for High Readability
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
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=12)

    # Crisp System TTF Fonts
    badge_font = get_font(38 if is_short else 44)
    cta_font = get_font(34 if is_short else 40)

    clean_badge = sanitize_text(badge_text).upper()
    
    # Extract punchy 3-4 word viral hook for thumbnail
    clean_title = sanitize_text(title_text).upper()
    if ":" in clean_title:
        short_hook = clean_title.split(":")[1].split("|")[0].strip()
    elif "|" in clean_title:
        short_hook = clean_title.split("|")[0].strip()
    else:
        short_hook = clean_title
    
    words_hook = short_hook.split()
    if len(words_hook) > 5:
        short_hook = " ".join(words_hook[:5])

    if is_short:
        # Vertical 9:16 Thumbnail Design
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        # Glass Container Box
        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 160), outline=border_color, width=6)
        
        # Calculate dynamic font size to guarantee ZERO word cutoff
        font_size = 72
        title_font = get_font(font_size)
        while font_size > 42 and get_text_width(title_font, short_hook) > 880:
            font_size -= 4
            title_font = get_font(font_size)

        words = short_hook.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if get_text_width(title_font, " ".join(current_line)) > 840:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 1180
        for idx_l, line in enumerate(lines[:4]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += font_size + 24

        # Bottom Call to Action Sticker
        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        # Widescreen 16:9 Thumbnail Design
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 MASTERCLASS LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

        # Glass Container Box
        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=6)

        # Calculate dynamic font size to guarantee ZERO word cutoff
        font_size = 76
        title_font = get_font(font_size)
        while font_size > 44 and get_text_width(title_font, short_hook) > 1100:
            font_size -= 4
            title_font = get_font(font_size)

        words = short_hook.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if get_text_width(title_font, " ".join(current_line)) > 1050:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 230
        for idx_l, line in enumerate(lines[:3]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += font_size + 28

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# ==========================================
# STEP 4: Motion-Animated Video Engine (Word-by-Word Highlight Captions + Ken Burns Zoom)
# ==========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(56 if is_short else 64)
    font_badge = get_font(32 if is_short else 36)

    # Curated High-Res AI Stock Photo Pool
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1507146426996-ef05306b995a",
        "https://images.unsplash.com/photo-1518770660439-4636190af475",
        "https://images.unsplash.com/photo-1531297484001-80022131f5a1",
        "https://images.unsplash.com/photo-1485827404703-89b55fcc595e",
        "https://images.unsplash.com/photo-1519389950473-47ba0277781c",
        "https://images.unsplash.com/photo-1526374870839-e155464bb9b2",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1516321318423-f06f85e504b3"
    ]

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        # 1. Synthesize voiceover audio for this slide
        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, slide_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        is_last_slide = (idx == len(slides) - 1)
        extra_pause = 1.5 if is_last_slide else 0.05
        slide_dur = max(slide_audio.duration + extra_pause, 1.0)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        # 2. Copyright-Safe Image Fetcher (Pollinations AI -> Unsplash Stock -> Procedural)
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
            cur_photo = stock_tech_photos[idx % len(stock_tech_photos)]
            photo_url = f"{cur_photo}?auto=format&fit=crop&w={width}&h={height}&q=80"
            try:
                res = requests.get(photo_url, timeout=6)
                if res.status_code == 200 and len(res.content) > 5000:
                    with open(img_path, "wb") as f:
                        f.write(res.content)
                    base_img = PIL.Image.open(img_path).convert("RGB").resize((width, height))
            except Exception:
                pass

        if base_img is None:
            base_img = generate_procedural_background(width, height, slide_prompt, slide_idx=idx)

        base_img.save(img_path)

        # 3. Dynamic Motion Frame Generator with Active Phrase Word-by-Word Highlight Subtitles
        words = slide_text.split()
        chunk_size = 4 if is_short else 5
        chunks = []
        for c_i in range(0, len(words), chunk_size):
            chunks.append(words[c_i:c_i + chunk_size])
        if not chunks:
            chunks = [["FutureTech", "AI"]]

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=slide_badge, is_last=is_last_slide):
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

            # Top Badge
            top_badge_y = 140 if is_short else 50
            draw.rectangle([(80 if is_short else 100, top_badge_y), (1000 if is_short else 750, top_badge_y + 90)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
            upper_badge = badge[:25].upper()
            draw.text((120 if is_short else 130, top_badge_y + 22), f"FUTURETECH AI | {upper_badge}", fill=(56, 189, 248), font=font_badge)

            # AI Content Disclaimer Badge
            disc_x = 620 if is_short else 1400
            draw.rectangle([(disc_x, top_badge_y - 80 if is_short else 50), (disc_x + 380, top_badge_y - 20 if is_short else 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
            draw.text((disc_x + 20, top_badge_y - 62 if is_short else 70), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=get_font(24))

            # Dynamic Active Phrase Subtitles
            total_chunks = max(len(chunks), 1)
            chunk_idx = min(int(progress * total_chunks), total_chunks - 1)
            current_chunk = chunks[chunk_idx]
            
            chunk_text = " ".join(current_chunk)
            c_words = len(current_chunk)
            local_prog = (progress * total_chunks) - chunk_idx
            active_word_in_chunk = min(int(local_prog * c_words), c_words - 1)

            # Center-Screen Dynamic Subtitle
            sub_y = 1350 if is_short else 780
            phrase_w = get_text_width(font_caption, chunk_text)
            start_x = (w - phrase_w) // 2

            curr_x = start_x
            for w_idx, w_text in enumerate(current_chunk):
                # 6px Drop Shadow Outline
                for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                    draw.text((curr_x + dx, sub_y + dy), w_text + " ", fill=(0, 0, 0), font=font_caption)
                
                text_color = (250, 204, 21) if w_idx == active_word_in_chunk else (255, 255, 255)
                draw.text((curr_x, sub_y), w_text + " ", fill=text_color, font=font_caption)
                curr_x += get_text_width(font_caption, w_text + " ")

            # End Screen Call to Action Overlay on Last Slide
            if is_last:
                cta_y = h - 280 if is_short else h - 180
                draw.rectangle([(60 if is_short else 120, cta_y), (w - (60 if is_short else 120), cta_y + 110)], fill=(56, 189, 248, 245), outline=(250, 204, 21), width=4)
                draw.text((100 if is_short else 180, cta_y + 30), "👉 SUBSCRIBE TO FUTURETECH PULSE FOR DAILY AI NEWS!", fill=(15, 23, 42), font=get_font(32 if is_short else 36))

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
            "tags": build_viral_tags(clean_title[:30], tags),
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
