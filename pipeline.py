# =========================================
# PIPELINE.PY: AUTOPILOT YOUTUBE AI CONTENT ENGINE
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
import math
from datetime import datetime

import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

warnings.filterwarnings('ignore', category=DeprecationWarning)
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
            if unicodedata.category(char).startswith(('L', 'N', 'M', 'S')):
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
        return ''
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def prepare_speech_text(text):
    clean = sanitize_text(text)
    acronyms = {
        'AI': 'A.I.',
        'LLM': 'L.L.M.',
        'LLMs': 'L.L.M.s',
        'GPU': 'G.P.U.',
        'GPUs': 'G.P.U.s',
        'GPT': 'G.P.T.',
        'API': 'A.P.I.',
        'OpenAI': 'Open A.I.',
        'NVIDIA': 'N.V.I.D.I.A.',
        'RAG': 'R.A.G.',
        'RLHF': 'R.L.H.F.',
        'DPO': 'D.P.O.'
    }
    for word, replacement in acronyms.items():
        clean = re.sub(rf'\b{word}\b', replacement, clean)
    return clean

def build_viral_tags(title, tags):
    base_tags = ['AI', 'Artificial Intelligence', 'Tech News', 'FutureTech', 'Machine Learning']
    if isinstance(tags, list):
        for t in tags:
            st = sanitize_text(t)
            if st and st not in base_tags:
                base_tags.append(st)
    words = [w for w in re.sub(r'[^\w\s]', '', str(title)).split() if len(w) > 3]
    for w in words[:6]:
        if w not in base_tags:
            base_tags.append(w)
    return base_tags[:15]

# =========================================
# STEP 0: REAL-TIME AI NEWS & TOPIC INGESTION
# =========================================
def get_trending_news_and_learning_topic():
    print('📰 Step 0: Scraping real-time AI news and selecting AI Learning topic...')
    rss_feeds = [
        'https://news.google.com/rss/search?q=artificial+intelligence+breakthrough&hl=en-US&gl=US&ceid=US:en',
        'https://news.google.com/rss/search?q=NVIDIA+OpenAI+Gemini+AI&hl=en-US&gl=US&ceid=US:en',
        'https://techcrunch.com/category/artificial-intelligence/feed/'
    ]
    scraped_items = []
    if feedparser:
        for feed in rss_feeds:
            try:
                parsed = feedparser.parse(feed)
                for entry in parsed.entries[:5]:
                    title = sanitize_text(entry.get('title', ''))
                    summary = sanitize_text(entry.get('summary', title))
                    if title and is_english_text(title) and len(title) > 15:
                        scraped_items.append({'title': title, 'summary': summary[:300]})
            except Exception as e:
                print(f'   ⚠️ RSS fetch note: {e}')

    selected_item = scraped_items[0] if scraped_items else {
        'title': 'Next-Gen Autonomous AI Agents Achieve Revolutionary Benchmark Efficiency',
        'summary': 'Researchers announce major breakthroughs in multi-agent orchestration, vector memory reasoning, and inference acceleration.'
    }

    learning_topics = [
        'How Transformer Neural Networks Work (Self-Attention & Tokens)',
        'Building Autonomous AI Agents with LangGraph & Vector Memory',
        'Fine-Tuning LLMs with LoRA, QLoRA, and Direct Preference Optimization',
        'Understanding Vector Embeddings & Vector Databases in RAG Pipelines',
        'Quantization & Speculative Decoding for Local LLM Execution',
        'Multimodal AI Models (Vision, Voice, and Robotics Control)'
    ]
    selected_learning = random.choice(learning_topics)

    sel_t = selected_item['title']
    print(f'   ✅ Selected News: {sel_t[:70]}...')
    print(f'   🎓 Selected AI Learning Topic: {selected_learning}')
    return selected_item, selected_learning

# =========================================
# STEP 1: MULTI-PROVIDER SCRIPT GENERATOR
# =========================================
def generate_triple_scripts():
    print('🧠 Step 1: Generating Short, Long News Deep Dive (3+ Mins), and Separate AI Masterclass (3.5+ Mins)...')
    gemini_key = os.environ.get('GEMINI_API_KEY')
    groq_key = os.environ.get('GROQ_API_KEY')
    openrouter_key = os.environ.get('OPENROUTER_API_KEY')
    news_item, learning_topic = get_trending_news_and_learning_topic()
    news_context = f'Headline: {news_item["title"]} | Summary: {news_item["summary"]}'
    current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')

    clean_n_title = sanitize_text(news_item['title'])
    clean_n_summary = sanitize_text(news_item['summary'])

    prompt_lines = [
        'You are an elite YouTube AI content creator specializing in viral AI news and engaging educational AI lessons.',
        f'Randomization Seed: {current_time}',
        f'News Story: Headline: {clean_n_title} | Summary: {clean_n_summary}',
        f'Learning Topic: {learning_topic}',
        '',
        'CRITICAL DIRECTIVES:',
        'Generate THREE distinct video content packages:',
        '1. "short": Vertical 9:16 Short DERIVED DIRECTLY from the main AI news story (5 slides, ~40-50s spoken audio, total 90-120 words).',
        '2. "long": Widescreen 16:9 Main AI News Video explaining the latest news in comprehensive detail (10 slides, 3.0+ minutes spoken audio, total 380-450 words, where EVERY slide contains 3-4 detailed sentences).',
        f'3. "learning": SEPARATE Widescreen 16:9 Educational AI Masterclass Lesson explaining \'{learning_topic}\' step-by-step (12 slides, 3.5+ minutes spoken audio, total 450-520 words, where EVERY slide contains 3-4 detailed sentences focusing exclusively on this single AI topic).',
        '',
        'CRITICAL CONSTRAINTS:',
        '- Do NOT include any "Subscribe to..." or channel callout text in the slide text. Focus 100% on high-value news and technical explanations.',
        '- All slide text MUST be strictly in 100% ENGLISH.',
        '',
        'Return ONLY a valid JSON object with this exact structure:',
        '{',
        '  "short": {',
        '    "title": "' + clean_n_title[:60] + ' | #Shorts",',
        '    "description": "Quick breakdown of latest AI news. #Shorts #AINews #Tech",',
        '    "thumb_prompt": "cybernetic humanoid robot head glowing cyan neon dark technical background 8k",',
        '    "tags": ["AI News", "Shorts", "Tech", "Artificial Intelligence"],',
        '    "slides": [',
        '      {"text": "Slide 1 sentence...", "prompt": "visual prompt 1", "badge": "BREAKING AI"},',
        '      {"text": "Slide 2 sentence...", "prompt": "visual prompt 2", "badge": "NEURAL AGENTS"},',
        '      {"text": "Slide 3 sentence...", "prompt": "visual prompt 3", "badge": "INDUSTRY IMPACT"},',
        '      {"text": "Slide 4 sentence...", "prompt": "visual prompt 4", "badge": "FUTURE OUTLOOK"},',
        '      {"text": "Slide 5 sentence concluding the news...", "prompt": "visual prompt 5", "badge": "KEY TAKEAWAY"}',
        '    ]',
        '  },',
        '  "long": {',
        '    "title": "' + clean_n_title[:80] + ' | FutureTech Pulse",',
        '    "description": "Comprehensive deep dive into recent artificial intelligence developments.",',
        '    "thumb_prompt": "supercomputer matrix glowing blue circuits cybernetic AI core 8k render",',
        '    "tags": ["AI Breakthrough", "Artificial Intelligence", "Tech News", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 detailed 40-word explanation...", "prompt": "visual prompt 1", "badge": "AI DEEP DIVE"},',
        '      {"text": "Slide 2 detailed 40-word explanation...", "prompt": "visual prompt 2", "badge": "NEURAL TECH"},',
        '      {"text": "Slide 3 detailed 40-word explanation...", "prompt": "visual prompt 3", "badge": "INNOVATION"},',
        '      {"text": "Slide 4 detailed 40-word explanation...", "prompt": "visual prompt 4", "badge": "BENCHMARKS"},',
        '      {"text": "Slide 5 detailed 40-word explanation...", "prompt": "visual prompt 5", "badge": "INTEGRATION"},',
        '      {"text": "Slide 6 detailed 40-word explanation...", "prompt": "visual prompt 6", "badge": "ALIGNMENT"},',
        '      {"text": "Slide 7 detailed 40-word explanation...", "prompt": "visual prompt 7", "badge": "FUTURE HORIZON"},',
        '      {"text": "Slide 8 detailed 40-word explanation...", "prompt": "visual prompt 8", "badge": "MARKET IMPACT"},',
        '      {"text": "Slide 9 detailed 40-word explanation...", "prompt": "visual prompt 9", "badge": "EXPERT VERDICT"},',
        '      {"text": "Slide 10 detailed 40-word technical takeaway...", "prompt": "visual prompt 10", "badge": "STRATEGIC OUTLOOK"}',
        '    ]',
        '  },',
        '  "learning": {',
        '    "title": "AI EXPLAINED: ' + learning_topic + ' (3.5-Min Masterclass) | FutureTech Pulse",',
        '    "description": "Master ' + learning_topic + ' step-by-step in this 3.5 minute educational AI slideshow lesson.",',
        '    "thumb_prompt": "glowing holographic neural network diagram learning class technical 8k render",',
        '    "tags": ["AI Learning", "AI Explained", "Machine Learning", "Tech Tutorial", "FutureTech"],',
        '    "slides": [',
        '      {"text": "Slide 1 detailed 45-word lesson overview...", "prompt": "visual prompt 1", "badge": "LESSON OVERVIEW"},',
        '      {"text": "Slide 2 detailed 45-word foundation...", "prompt": "visual prompt 2", "badge": "CORE FOUNDATION"},',
        '      {"text": "Slide 3 detailed 45-word token embeddings...", "prompt": "visual prompt 3", "badge": "TOKEN EMBEDDINGS"},',
        '      {"text": "Slide 4 detailed 45-word positional encoding...", "prompt": "visual prompt 4", "badge": "POSITIONAL ENCODING"},',
        '      {"text": "Slide 5 detailed 45-word attention mechanism...", "prompt": "visual prompt 5", "badge": "SELF ATTENTION"},',
        '      {"text": "Slide 6 detailed 45-word QKV projections...", "prompt": "visual prompt 6", "badge": "QKV MATRICES"},',
        '      {"text": "Slide 7 detailed 45-word multi head attention...", "prompt": "visual prompt 7", "badge": "MULTI HEAD ATTENTION"},',
        '      {"text": "Slide 8 detailed 45-word feedforward layers...", "prompt": "visual prompt 8", "badge": "FEEDFORWARD LAYERS"},',
        '      {"text": "Slide 9 detailed 45-word gradient descent...", "prompt": "visual prompt 9", "badge": "GRADIENT DESCENT"},',
        '      {"text": "Slide 10 detailed 45-word backpropagation...", "prompt": "visual prompt 10", "badge": "WEIGHT UPDATES"},',
        '      {"text": "Slide 11 detailed 45-word autonomous agents...", "prompt": "visual prompt 11", "badge": "REAL WORLD AGENTS"},',
        '      {"text": "Slide 12 detailed 45-word strategic conclusion...", "prompt": "visual prompt 12", "badge": "STRATEGIC SUMMARY"}',
        '    ]',
        '  }',
        '}'
    ]
    prompt = '\n'.join(prompt_lines)

    if gemini_key and genai:
        try:
            client = genai.Client(api_key=gemini_key)
            for g_model in ['gemini-2.0-flash', 'gemini-1.5-flash', 'gemini-1.5-pro']:
                try:
                    print(f'   [Provider 1] Gemini API trying model "{g_model}"...')
                    response = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type='application/json')
                    )
                    content = json.loads(response.text.strip())
                    if isinstance(content, dict) and 'short' in content and 'long' in content and 'learning' in content:
                        print(f'   ✅ Gemini ({g_model}) success!')
                        return content
                except Exception as e:
                    print(f'   ⚠️ Gemini model "{g_model}" note: {e}')
                    time.sleep(1)
        except Exception as e:
            print(f'   ⚠️ Gemini client error: {e}')

    if groq_key and Groq:
        try:
            print('   [Provider 2] Switching to Groq API...')
            groq_client = Groq(api_key=groq_key)
            groq_models = ['llama-3.3-70b-versatile', 'llama-3.1-70b-versatile', 'llama3-70b-8192', 'llama3-8b-8192']
            for model in groq_models:
                try:
                    print(f'   Trying Groq model: "{model}"...')
                    completion = groq_client.chat.completions.create(
                        model=model,
                        messages=[{'role': 'user', 'content': prompt}],
                        response_format={'type': 'json_object'},
                        max_tokens=3200
                    )
                    raw_text = completion.choices[0].message.content.strip()
                    content = json.loads(raw_text)
                    if isinstance(content, dict) and 'short' in content and 'long' in content and 'learning' in content:
                        print(f'   ✅ Groq ({model}) success!')
                        return content
                except Exception as err:
                    print(f'   ⚠️ Groq model "{model}" skipped: {err}')
        except Exception as e:
            print(f'   ⚠️ Groq API error: {e}')

    print('   ⚠️ Remote AI APIs busy. Generating Dynamic Comprehensive Technical Script Package...')
    t_head = news_item['title']
    t_sum = news_item['summary']

    return {
        'short': {
            'title': f'BREAKING: {t_head[:55]} | #Shorts',
            'description': f'Latest AI news update: {t_sum[:200]} #Shorts #AINews #Tech',
            'thumb_prompt': 'humanoid robot engineer glowing holographic cybernetics dark neon tech',
            'tags': ['AI News', 'Shorts', 'Tech', 'Artificial Intelligence'],
            'slides': [
                {'text': f'Breaking AI news today: {t_head}.', 'prompt': 'glowing cybernetic AI brain dark cyan neon 8k', 'badge': 'BREAKING AI'},
                {'text': f'Here are the core technical details: {t_sum}', 'prompt': 'humanoid robot working at holographic terminal', 'badge': 'NEWS BREAKDOWN'},
                {'text': 'Tech industry analysts report this breakthrough will significantly accelerate enterprise software automation globally.', 'prompt': 'quantum computing server room glowing blue data streams', 'badge': 'INDUSTRY IMPACT'},
                {'text': 'As deployment expands across cloud infrastructure, researchers highlight key benchmark safety and capability milestones.', 'prompt': 'cybersecurity shield glowing neon circuit background', 'badge': 'SAFETY & CONTROL'},
                {'text': 'Mastering these rapid artificial intelligence developments provides a massive competitive edge for modern software creators.', 'prompt': 'futuristic software developer collaborating with AI hologram', 'badge': 'KEY TAKEAWAY'}
            ]
        },
        'long': {
            'title': f'INSANE: {t_head[:75]} | FutureTech Pulse',
            'description': f'Comprehensive deep dive into recent artificial intelligence developments: {t_sum}',
            'thumb_prompt': 'quantum supercomputing server matrix glowing cyan AI brain 8k render',
            'tags': ['AI Breakthrough', 'Artificial Intelligence', 'Tech News', 'FutureTech'],
            'slides': [
                {'text': f'Welcome to FutureTech Pulse. Today we are conducting a comprehensive technical analysis of milestone AI developments regarding {t_head}.', 'prompt': 'futuristic glowing cybernetic AI brain 8k', 'badge': 'AI DEEP DIVE'},
                {'text': f'To fully understand this story, let us examine the primary technical summary: {t_sum}', 'prompt': 'high tech robotics laboratory dark aesthetic', 'badge': 'NEWS ANALYSIS'},
                {'text': 'Leading research laboratories demonstrate that this new neural architecture dramatically improves execution speed while reducing energy consumption.', 'prompt': 'floating holographic code matrix glowing cyan', 'badge': 'SOFTWARE INNOVATION'},
                {'text': 'In rigorous standardized benchmark evaluations, the updated system surpassed previous state-of-the-art models in mathematical reasoning and code generation.', 'prompt': 'supercomputer server room glowing neon circuit trails', 'badge': 'BENCHMARK METRICS'},
                {'text': 'Major cloud infrastructure providers are already deploying specialized hardware accelerators to integrate these neural models into enterprise workflows.', 'prompt': 'futuristic digital globe with connected data streams', 'badge': 'ENTERPRISE DEPLOYMENT'},
                {'text': 'At the same time, leading security researchers are introducing novel alignment frameworks to ensure reliable and predictable autonomous operations.', 'prompt': 'cybersecurity shield visual glowing neon lock code', 'badge': 'SAFETY & ALIGNMENT'},
                {'text': 'By combining sparse mixture-of-experts routing with high-speed key-value caching, inference latency drops significantly for real-time interactive systems.', 'prompt': 'neural network matrix nodes firing blue light beams', 'badge': 'INFERENCE SPEEDUP'},
                {'text': 'Retrieval-augmented generation pipelines connect these foundation models directly with live external vector databases to eliminate factual hallucinations.', 'prompt': 'RAG vector database search neural query cyan matrix', 'badge': 'GROUNDED REASONING'},
                {'text': 'Industry executives project that these autonomous technical capabilities will become the core engine for software engineering over the coming decade.', 'prompt': 'futuristic city skyline at night floating glowing network', 'badge': 'FUTURE HORIZON'},
                {'text': 'Understanding these architectural shifts enables developers and technology leaders to build resilient, next-generation AI software systems.', 'prompt': 'futuristic developer interacting with AI hologram dashboard', 'badge': 'STRATEGIC OUTLOOK'}
            ]
        },
        'learning': {
            'title': f'AI EXPLAINED: {learning_topic} (3.5-Min Masterclass) | FutureTech Pulse',
            'description': f'Master the mechanics of {learning_topic} in this 3.5 minute educational technical slideshow lesson.',
            'thumb_prompt': 'glowing holographic AI agent brain learning diagram masterclass cyan neon 8k',
            'tags': ['AI Learning', 'AI Explained', 'Machine Learning', 'Tech Tutorial', 'FutureTech'],
            'slides': [
                {'text': f'Welcome to FutureTech AI Academy. In this 3.5 minute educational masterclass, we are breaking down {learning_topic} step-by-step.', 'prompt': f'futuristic holographic academy classroom explaining {learning_topic} glowing neural diagram 8k', 'badge': 'LESSON OVERVIEW'},
                {'text': f'To master {learning_topic}, we first examine how traditional sequential data algorithms differ from high-dimensional neural network representations.', 'prompt': f'data flow matrix comparison {learning_topic} glowing cyan data streams', 'badge': 'CORE FOUNDATION'},
                {'text': 'At the heart of modern language models, tokenizer vocabulary lookup tables transform raw text input into discrete numerical token IDs.', 'prompt': 'data tokens matrix stream converting to numerical vectors', 'badge': 'TOKENIZATION'},
                {'text': 'High-dimensional embedding matrices then map these individual token IDs into dense mathematical vectors that capture deep semantic relationships.', 'prompt': 'vector embeddings space 3d spatial data nodes glowing blue', 'badge': 'VECTOR EMBEDDINGS'},
                {'text': 'Because Transformer architectures process all tokens in parallel, sinusoidal positional encodings are added to preserve word sequence order.', 'prompt': 'positional encoding mathematical wave sine curve 3d graph', 'badge': 'POSITIONAL ENCODING'},
                {'text': 'Multi-head self-attention mechanisms calculate contextual importance weights, allowing each token to dynamically focus on every other token.', 'prompt': 'multi head attention mechanism visualization glowing beams', 'badge': 'SELF ATTENTION'},
                {'text': 'By projecting embeddings into Query, Key, and Value matrices, the model computes scaled dot-product attention scores across parallel heads.', 'prompt': 'QKV query key value matrix dot product calculation 3d diagram', 'badge': 'QKV MATRICES'},
                {'text': 'Position-wise feedforward layers and residual skip connections then process these attention outputs, preventing vanishing gradients across deep layers.', 'prompt': 'feedforward neural network layers residual connections glowing', 'badge': 'FEEDFORWARD LAYERS'},
                {'text': 'During the training phase, mathematical loss functions continuously evaluate model predictions against target outputs using gradient descent.', 'prompt': 'gradient descent mathematical surface optimization 3d graph', 'badge': 'GRADIENT DESCENT'},
                {'text': 'Backpropagation then calculates partial derivatives, updating synaptic weights across billions of parameters using advanced optimizers.', 'prompt': 'backpropagation neural network weight updates glowing nodes', 'badge': 'WEIGHT UPDATES'},
                {'text': 'To align raw model outputs with human intent, reinforcement learning from human feedback and direct preference optimization fine-tune behavior.', 'prompt': 'human feedback alignment neural network reward optimization', 'badge': 'MODEL ALIGNMENT'},
                {'text': 'Mastering these architectural foundations gives developers a massive strategic advantage as artificial intelligence transforms software globally.', 'prompt': 'futuristic software developer collaborating with AI hologram', 'badge': 'STRATEGIC SUMMARY'}
            ]
        }
    }

# =========================================
# STEP 2: HUMANOID VOICE AUDIO ENGINE
# =========================================
async def synthesize_slide_audio(text, output_file, slide_idx=0):
    speech_text = prepare_speech_text(text)
    voices = ['en-US-AndrewMultilingualNeural', 'en-US-BrianNeural', 'en-US-AvaMultilingualNeural', 'en-US-GuyNeural']
    for attempt in range(5):
        voice = voices[(slide_idx + attempt) % len(voices)]
        try:
            communicate = edge_tts.Communicate(speech_text, voice, rate='+3%', pitch='-1Hz')
            await communicate.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f'   ⚠️ edge-tts attempt {attempt+1}/5 failed ({e}). Retrying...')
            await asyncio.sleep(1.5 * (attempt + 1))
    
    try:
        print('   ⚠️ edge-tts endpoints busy. Switching to gTTS fallback engine...')
        from gtts import gTTS
        tts = gTTS(text=speech_text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f'   ⚠️ gTTS fallback note: {e}')

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError(f'Failed to synthesize voiceover audio for slide text: "{speech_text[:30]}..."')

def get_background_music(output_file='bg_music.mp3'):
    if os.path.exists(output_file):
        return output_file
    print('🎵 Fetching background music track...')
    url = 'https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3'
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, 'wb') as f:
                f.write(res.content)
            return output_file
    except Exception as e:
        print(f'   ⚠️ Music download note: {e}')
    return None

def generate_procedural_ai_visual(width, height, slide_idx=0, prompt='cybertech'):
    img = PIL.Image.new('RGBA', (width, height), (8, 12, 24, 255))
    draw = PIL.ImageDraw.Draw(img)
    
    palettes = [
        [(56, 189, 248), (236, 72, 153), (168, 85, 247)],
        [(250, 204, 21), (56, 189, 248), (16, 185, 129)],
        [(244, 63, 94), (168, 85, 247), (56, 189, 248)],
        [(16, 185, 129), (250, 204, 21), (56, 189, 248)]
    ]
    theme = palettes[slide_idx % len(palettes)]
    c_primary, c_secondary, c_accent = theme[0], theme[1], theme[2]
    
    vanish_x, vanish_y = width // 2, int(height * 0.45)
    for i in range(16):
        angle = (i / 16.0) * math.pi * 2
        end_x = vanish_x + int(math.cos(angle) * width * 1.5)
        end_y = vanish_y + int(math.sin(angle) * height * 1.5)
        draw.line([(vanish_x, vanish_y), (end_x, end_y)], fill=(*c_primary, 35), width=2)
        
    for r in range(40, width, 60):
        draw.ellipse([vanish_x - r, vanish_y - int(r*0.6), vanish_x + r, vanish_y + int(r*0.6)], outline=(*c_secondary, 30), width=1)
        
    core_r = 180 + (slide_idx * 15) % 80
    glow_img = PIL.Image.new('RGBA', (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(glow_img)
    g_draw.ellipse([vanish_x - core_r, vanish_y - core_r, vanish_x + core_r, vanish_y + core_r], fill=(*c_primary, 100))
    glow_img = glow_img.filter(PIL.ImageFilter.GaussianBlur(35))
    img = PIL.Image.alpha_composite(img, glow_img)
    draw = PIL.ImageDraw.Draw(img)
    
    draw.ellipse([vanish_x - 60, vanish_y - 60, vanish_x + 60, vanish_y + 60], fill=(255, 255, 255, 220), outline=(*c_primary, 255), width=4)
    
    random.seed(42 + slide_idx * 100)
    nodes = []
    for _ in range(12):
        nx = random.randint(100, width - 100)
        ny = random.randint(100, height - 200)
        nodes.append((nx, ny))
        
    for i, (n1x, n1y) in enumerate(nodes):
        for j, (n2x, n2y) in enumerate(nodes[i+1:i+4]):
            draw.line([(n1x, n1y), (n2x, n2y)], fill=(*c_secondary, 110), width=2)
            
    for nx, ny in nodes:
        draw.ellipse([nx-12, ny-12, nx+12, ny+12], fill=(*c_accent, 220), outline=(255, 255, 255, 255), width=2)
        
    bw, bh = 80, 80
    margin = 40
    draw.line([(margin, margin), (margin + bw, margin)], fill=(*c_primary, 255), width=4)
    draw.line([(margin, margin), (margin, margin + bh)], fill=(*c_primary, 255), width=4)
    draw.line([(width - margin - bw, margin), (width - margin, margin)], fill=(*c_primary, 255), width=4)
    draw.line([(width - margin, margin), (width - margin, margin + bh)], fill=(*c_primary, 255), width=4)
    
    return img.convert('RGB')

def get_ai_slide_image(slide_prompt, slide_idx, width, height, prefix):
    stock_images = [
        'https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1620712943543-bcc4688e7485?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1558494949-ef010cbdcc31?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1531297484001-80022131f5a1?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1485827404703-89b55fcc595e?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1507413245164-6160d8298b31?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1511512578047-dfb367046420?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1504384308090-c894fdcc538d?auto=format&fit=crop&w=1920&q=80',
        'https://images.unsplash.com/photo-1516110833967-0b5716ca1387?auto=format&fit=crop&w=1920&q=80'
    ]
    
    seed = random.randint(10000, 999999)
    clean_prompt = sanitize_text(slide_prompt) or 'futuristic AI technology cybernetic neon dark 8k'
    encoded_prompt = urllib.parse.quote(f'{clean_prompt}, vibrant cyberpunk lighting 3d render cinematic quality 8k')
    img_url = f'https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}'
    img_path = f'slide_{prefix}_{slide_idx}.png'

    try:
        res = requests.get(img_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, 'wb') as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert('RGB').resize((width, height))
    except Exception:
        pass

    try:
        stock_url = stock_images[slide_idx % len(stock_images)]
        res = requests.get(stock_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, 'wb') as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert('RGB').resize((width, height))
    except Exception:
        pass

    return generate_procedural_ai_visual(width, height, slide_idx=slide_idx, prompt=clean_prompt)

# =========================================
# STEP 3: HIGH-CTR VIRTUAL THUMBNAIL GENERATOR
# =========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file='thumbnail.png'):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f'🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...')
    
    clean_visual = sanitize_text(visual_prompt) or 'futuristic AI brain cybernetic neon dark 8k'
    base_img = get_ai_slide_image(clean_visual, slide_idx=random.randint(0, 10), width=width, height=height, prefix='thumb')
    
    gradient = PIL.Image.new('RGBA', (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 180))
        g_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 190))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
        g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))

    base_img = PIL.Image.alpha_composite(base_img.convert('RGBA'), gradient)
    draw = PIL.ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if 'LESSON' in badge_text.upper() or 'MASTERCLASS' in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(12, 12), (width-12, height-12)], outline=border_color, width=12)

    badge_font = get_font(36 if is_short else 40)
    badge_str = f'🔥 {sanitize_text(badge_text).upper()}'
    bw = get_text_width(badge_font, badge_str) + 40
    badge_x = (width - bw) // 2 if is_short else 60
    badge_y = 100 if is_short else 50
    draw.rectangle([(badge_x, badge_y), (badge_x + bw, badge_y + 65)], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((badge_x + 20, badge_y + 12), badge_str, fill=(255, 255, 255), font=badge_font)

    clean_t = sanitize_text(title_text).upper()
    words = [w for w in clean_t.split() if w not in ['INSANE:', 'BREAKING:', 'FUTURETECH', 'PULSE', '|', '#SHORTS']]
    hook_words = words[:4] if words else ['AI', 'BREAKTHROUGH', '2026']
    
    if len(hook_words) >= 3:
        line1 = ' '.join(hook_words[:2])
        line2 = ' '.join(hook_words[2:])
    else:
        line1 = ' '.join(hook_words)
        line2 = 'REVOLUTION!'

    f_size = 72 if is_short else 80
    t_font = get_font(f_size)
    while (get_text_width(t_font, line1) > width - 140 or get_text_width(t_font, line2) > width - 140) and f_size > 36:
        f_size -= 4
        t_font = get_font(f_size)

    y_start = (height // 2) if is_short else 240
    for l_idx, line in enumerate([line1, line2]):
        lw = get_text_width(t_font, line)
        lx = (width - lw) // 2
        for dx, dy in [(-5,-5), (5,-5), (-5,5), (5,5), (0,6), (0,-6), (6,0), (-6,0)]:
            draw.text((lx+dx, y_start+dy), line, fill=(0, 0, 0), font=t_font)
        color = (250, 204, 21) if l_idx == 0 else (255, 255, 255)
        draw.text((lx, y_start), line, fill=color, font=t_font)
        y_start += f_size + 20

    final_img = base_img.convert('RGB')
    final_img.save(output_file)
    print(f'   ✅ High-CTR Catchy Thumbnail created: {output_file}')
    return output_file

# =========================================
# STEP 4: VIDEO RENDERER (DYNAMIC SYNCHRONIZED CAPTIONS)
# =========================================
def render_multislide_video(title_text, slides, is_short=True, output_file='video.mp4'):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace('.mp4', '')
    print(f'🎬 Rendering Motion-Animated Multi-Slide Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...')

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(56 if is_short else 64)

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get('text', ''))
        slide_prompt = sanitize_text(slide.get('prompt', 'futuristic AI technology dark'))

        audio_path = f'voice_{prefix}_slide_{idx}.mp3'
        asyncio.run(synthesize_slide_audio(slide_text, audio_path, slide_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 3.5)
        print(f'   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s')

        base_img = get_ai_slide_image(slide_prompt, idx, width, height, prefix)
        img_path = f'slide_{prefix}_{idx}.png'
        base_img.save(img_path)

        words = slide_text.split()
        chunk_size = 4
        chunks = [words[i:i+chunk_size] for i in range(0, len(words), chunk_size)]
        if not chunks:
            chunks = [['AI', 'BREAKTHROUGH']]

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, phrase_chunks=chunks):
            progress = min(t / max(dur, 0.1), 1.0)
            
            scale = 1.0 + 0.18 * progress
            w_scaled, h_scaled = int(w * scale), int(h * scale)
            resized = base_pil.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
            
            crop_x = int(((w_scaled - w) // 2) + (30 * progress))
            crop_y = int(((h_scaled - h) // 2) + (20 * progress))
            cropped = resized.crop((crop_x, crop_y, crop_x + w, crop_y + h)).convert('RGBA')

            overlay = PIL.Image.new('RGBA', (w, h), (0, 0, 0, 0))
            draw = PIL.ImageDraw.Draw(overlay)

            scan_y = int((t * 220) % h)
            draw.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 80), width=3)

            c_idx = min(int(progress * len(phrase_chunks)), len(phrase_chunks) - 1)
            active_chunk = phrase_chunks[c_idx]
            
            c_progress = (progress * len(phrase_chunks)) - c_idx
            w_idx = min(int(c_progress * len(active_chunk)), len(active_chunk) - 1)

            phrase_str = ' '.join(active_chunk)
            p_width = get_text_width(font_caption, phrase_str)
            start_x = (w - p_width) // 2
            y_pos = int(h * 0.72) if is_short else int(h * 0.75)

            curr_x = start_x
            for word_i, word in enumerate(active_chunk):
                w_str = word + ' '
                w_len = get_text_width(font_caption, w_str)
                
                for dx, dy in [(-5,-5), (5,-5), (-5,5), (5,5), (0,6), (0,-6), (6,0), (-6,0)]:
                    draw.text((curr_x + dx, y_pos + dy), w_str, fill=(0, 0, 0), font=font_caption)
                
                color = (250, 204, 21) if word_i == w_idx else (255, 255, 255)
                draw.text((curr_x, y_pos), w_str, fill=color, font=font_caption)
                curr_x += w_len

            bar_y = h - 20 if is_short else h - 14
            draw.rectangle([(0, bar_y), (int(w * progress), bar_y + 14)], fill=(56, 189, 248))

            final_frame = PIL.Image.alpha_composite(cropped, overlay).convert('RGB')
            return np.array(final_frame)

        scene_clip = VideoClip(make_animated_frame, duration=slide_dur)
        scene_clip = scene_clip.set_audio(slide_audio)
        slide_clips.append(scene_clip)

    full_video = concatenate_videoclips(slide_clips, method='compose')

    if bg_music_file:
        try:
            total_dur = full_video.duration
            bg_music = AudioFileClip(bg_music_file).volumex(0.07).set_duration(total_dur)
            final_audio = CompositeAudioClip([full_video.audio, bg_music])
            full_video = full_video.set_audio(final_audio)
        except Exception as e:
            print(f'   ⚠️ Music overlay note: {e}')

    full_video.write_videofile(output_file, fps=24, codec='libx264', audio_codec='aac')
    print(f'   ✅ Motion-Animated Video rendered: {output_file}')
    return output_file

# =========================================
# STEP 5: YOUTUBE UPLOADER & MAIN
# =========================================
def upload_to_youtube(video_file, title, description, tags, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f'🚀 Uploading {video_file} to YouTube | Title: "{clean_title}"...')
    
    client_id = os.environ.get('YOUTUBE_CLIENT_ID')
    client_secret = os.environ.get('YOUTUBE_CLIENT_SECRET')
    refresh_token = os.environ.get('YOUTUBE_REFRESH_TOKEN')
    
    if not all([client_id, client_secret, refresh_token]):
        print('⚠️ YouTube OAuth credentials not fully set in environment. Skipping live upload step.')
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri='https://oauth2.googleapis.com/token',
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    
    youtube = build('youtube', 'v3', credentials=creds)
    
    full_description = f'{clean_desc[:3800]}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education.'

    body = {
        'snippet': {
            'title': clean_title[:100],
            'description': full_description,
            'tags': build_viral_tags(clean_title, tags),
            'categoryId': '28'
        },
        'status': {
            'privacyStatus': 'public',
            'selfDeclaredMadeForKids': False
        }
    }
    
    media = MediaFileUpload(video_file, chunksize=-1, resumable=True, mimetype='video/mp4')
    request = youtube.videos().insert(part='snippet,status', body=body, media_body=media)
    
    try:
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f'   Upload Progress: {int(status.progress() * 100)}%')
                
        video_id = response.get('id')
        print(f'🎉 SUCCESS! Published live to YouTube: https://youtu.be/{video_id}')

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                print(f'🖼️ Setting custom thumbnail for Video ID {video_id}...')
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print('   ✅ Custom thumbnail published successfully!')
            except Exception as e:
                print(f'   ⚠️ Could not set thumbnail ({e}). Ensure channel is phone-verified.')

        return video_id

    except HttpError as e:
        if 'uploadLimitExceeded' in str(e):
            print('⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Uploads paused for 24 hours.')
        else:
            print(f'⚠️ YouTube API Error ({e.resp.status}): {e}')
        return None
    except Exception as e:
        print(f'⚠️ Upload Exception: {e}')
        return None

if __name__ == '__main__':
    pkg = generate_triple_scripts()
    
    print('\n--- 1. GENERATING YOUTUBE SHORT VIDEO (9:16 VERTICAL) ---')
    short_data = pkg['short']
    short_slides = short_data.get('slides', [])
    
    thumb_short = generate_thumbnail(
        short_data['title'], 
        'BREAKING SHORTS', 
        short_data.get('thumb_prompt', 'futuristic AI brain cybernetic neon'), 
        is_short=True, 
        output_file='thumb_short.png'
    )
    
    short_file = render_multislide_video(
        short_data['title'], 
        short_slides, 
        is_short=True, 
        output_file='short_video.mp4'
    )
    upload_to_youtube(short_file, short_data['title'], short_data['description'], short_data['tags'], thumbnail_file=thumb_short)
    
    print('\n--- 2. GENERATING MAIN AI NEWS VIDEO (16:9 WIDESCREEN, 3.0+ MINS) ---')
    long_data = pkg['long']
    long_slides = long_data.get('slides', [])
    
    thumb_long = generate_thumbnail(
        long_data['title'], 
        'AI BREAKTHROUGH', 
        long_data.get('thumb_prompt', 'supercomputer server matrix glowing cyan AI brain'), 
        is_short=False, 
        output_file='thumb_long.png'
    )
    
    long_file = render_multislide_video(
        long_data['title'], 
        long_slides, 
        is_short=False, 
        output_file='long_video.mp4'
    )
    upload_to_youtube(long_file, long_data['title'], long_data['description'], long_data['tags'], thumbnail_file=thumb_long)

    print('\n--- 3. GENERATING SEPARATE AI LEARNING MASTERCLASS (16:9 WIDESCREEN, 3.5+ MINS) ---')
    learning_data = pkg['learning']
    learning_slides = learning_data.get('slides', [])
    
    thumb_learning = generate_thumbnail(
        learning_data['title'], 
        'AI MASTERCLASS', 
        learning_data.get('thumb_prompt', 'glowing holographic AI neural diagram classroom masterclass'), 
        is_short=False, 
        output_file='thumb_learning.png'
    )
    
    learning_file = render_multislide_video(
        learning_data['title'], 
        learning_slides, 
        is_short=False, 
        output_file='learning_video.mp4'
    )
    upload_to_youtube(learning_file, learning_data['title'], learning_data['description'], learning_data['tags'], thumbnail_file=thumb_learning)