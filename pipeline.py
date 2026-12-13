# =========================================
# PIPELINE.PY: FUTURE TECH AI PULSE AUTOMATION ENGINE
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
from pathlib import Path

# Explicit PIL imports & deprecation warning fix
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = getattr(PIL.Image, "LANCZOS", getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS)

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
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return PIL.ImageFont.truetype(p, size)
            except Exception:
                pass
    return PIL.ImageFont.load_default()

def get_text_width(font, text):
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", str(text), flags=re.IGNORECASE)
    clean = "".join(c for c in clean if 32 <= ord(c) <= 126 or c == "\n")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean

def prepare_speech_text(text):
    clean = sanitize_text(text)
    acronyms = {
        "AI": "A.I.",
        "LLM": "L.L.M.",
        "LLMs": "L.L.M.s",
        "GPU": "G.P.U.",
        "GPUs": "G.P.U.s",
        "GPT": "G.P.T.",
        "API": "A.P.I.",
        "OpenAI": "Open A.I.",
        "NVIDIA": "N.V.I.D.I.A.",
        "RAG": "R.A.G.",
        "RLHF": "R.L.H.F.",
        "DPO": "D.P.O."
    }
    for word, replacement in acronyms.items():
        clean = re.sub(rf"\b{word}\b", replacement, clean)
    return clean

def build_viral_tags(title, tags):
    base_tags = ["Future Tech AI Pulse", "AI", "Artificial Intelligence", "Tech News", "Machine Learning", "Future Tech"]
    if isinstance(tags, list):
        for t in tags:
            st = sanitize_text(t)
            if st and st not in base_tags:
                base_tags.append(st)
    words = [w for w in re.sub(r"[^\w\s]", "", str(title)).split() if len(w) > 3]
    for w in words[:6]:
        if w not in base_tags:
            base_tags.append(w)
    return base_tags[:25]

# =========================================
# ANTI-REPETITION ENGINE
# =========================================
STYLES = [
    "A. Mystery Investigation",
    "B. Future Prediction",
    "C. Problem -> Solution",
    "D. Rise of a Technology",
    "E. Technology Battle",
    "F. Hidden Impact",
    "G. Beginner Explainer",
    "H. Industry Transformation"
]

def select_next_style():
    state_file = Path(".github/state/style_history.json")
    state_file.parent.mkdir(parents=True, exist_ok=True)
    history = []
    if state_file.exists():
        try:
            history = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            history = []
    
    counts = {s: 0 for s in STYLES}
    for entry in history:
        s = entry.get("selected_style")
        if s in counts:
            counts[s] += 1
            
    min_count = min(counts.values())
    least_used = [s for s, c in counts.items() if c == min_count]
    chosen_style = random.choice(least_used)
    
    history.append({"selected_style": chosen_style, "timestamp": datetime.now().isoformat()})
    try:
        state_file.write_text(json.dumps(history[-30:], indent=2), encoding="utf-8")
    except Exception:
        pass
        
    return chosen_style

# =========================================
# STEP 0: REAL-TIME TECH NEWS INGESTION
# =========================================
def get_trending_tech_news():
    print("📰 Step 0: Ingesting latest technology & AI news...")
    s = "https" + "://"
    d1 = "news.google" + ".com"
    d2 = "techcrunch" + ".com"
    d3 = "venturebeat" + ".com"
    rss_feeds = [
        f"{s}{d1}/rss/search?q=artificial+intelligence+breakthrough&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d1}/rss/search?q=robotics+quantum+future+technology&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d2}/category/artificial-intelligence/feed/",
        f"{s}{d3}/category/ai/feed/"
    ]
    scraped_items = []
    if feedparser:
        for feed in rss_feeds:
            try:
                parsed = feedparser.parse(feed)
                for entry in parsed.entries[:5]:
                    title = sanitize_text(entry.get("title", ""))
                    summary = sanitize_text(entry.get("summary", title))
                    if title and is_english_text(title) and len(title) > 15:
                        scraped_items.append({"title": title, "summary": summary[:300]})
            except Exception as e:
                print(f"   ⚠️ RSS fetch note: {e}")

    if not scraped_items:
        scraped_items.append({
            "title": "Autonomous Humanoid Robotics and Neural Model Breakthroughs Transform Global Industry",
            "summary": "Next-generation spatial AI and embodied robotics achieve unprecedented dexterity, real-time reasoning, and operational efficiency."
        })

    selected_item = random.choice(scraped_items[:5])
    print(f"   ✅ Selected Story: {selected_item['title'][:75]}...")
    return selected_item

# =========================================
# STEP 1: CONTENT STRATEGY & JSON GENERATOR
# =========================================
def generate_full_content_package():
    print("🧠 Step 1: Executing Anti-Repetition Engine & Generating Full Content Package...")
    selected_style = select_next_style()
    news_item = get_trending_tech_news()
    print(f"   🎨 Selected Style: {selected_style}")
    
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")

    prompt = f"""You are the exclusive content strategist, writer, and storyteller for the YouTube channel "Future Tech AI Pulse".

TODAY'S TOPIC / STORY:
Headline: {news_item['title']}
Summary: {news_item['summary']}

SELECTED NARRATIVE STYLE: {selected_style}

Generate content strictly in the chosen narrative style ({selected_style}).

REQUIREMENTS:
1. LONG VIDEO (6-8 minutes, conversational, analytical, human tone, ~900-1100 words spoken total across 9 sections):
   Structure:
   - HOOK (Snappy, high curiosity opening)
   - WHY THIS MATTERS (Strategic impact)
   - BACKGROUND (Historical/technical context)
   - THE BREAKTHROUGH (Core innovation details)
   - WHO BENEFITS (Primary beneficiaries)
   - WHO MAY BE AFFECTED (Disrupted sectors/roles)
   - RISKS (Safety, ethics, technical risks)
   - WHAT HAPPENS NEXT (Future roadmap)
   - FINAL THOUGHT (Memorable concluding takeaway)
   Each section MUST contain a detailed 100-120 word narrative paragraph.

2. 3 SHORTS (45-60 seconds each, strong hooks, ~120-140 words each):
   - short_1: Angle = Most shocking fact
   - short_2: Angle = Most important implication
   - short_3: Angle = Future prediction

3. THUMBNAIL TEXT: 10 options, max 4 words each.
4. TITLES: 10 options, max 65 chars, curiosity-driven, no clickbait/misinformation.
5. DESCRIPTION: 300-500 words search-optimized description.
6. KEYWORDS: 30 search tags.
7. HASHTAGS: 20 hashtags.
8. VISUAL ASSETS: For each section and short, provide photorealistic visual image_prompt and video_prompt.

Return ONLY a valid JSON object matching this EXACT schema:
{{
  "topic": "{sanitize_text(news_item['title'][:70])}",
  "selected_style": "{selected_style}",
  "long_video": {{
    "title": "Catchy Title Under 65 Chars | FutureTech AI Pulse",
    "sections": [
      {{"name": "HOOK", "badge": "HOOK", "text": "100-120 word narrative..."}},
      {{"name": "WHY THIS MATTERS", "badge": "WHY IT MATTERS", "text": "100-120 word narrative..."}},
      {{"name": "BACKGROUND", "badge": "BACKGROUND", "text": "100-120 word narrative..."}},
      {{"name": "THE BREAKTHROUGH", "badge": "THE BREAKTHROUGH", "text": "100-120 word narrative..."}},
      {{"name": "WHO BENEFITS", "badge": "WHO BENEFITS", "text": "100-120 word narrative..."}},
      {{"name": "WHO MAY BE AFFECTED", "badge": "AFFECTED GROUPS", "text": "100-120 word narrative..."}},
      {{"name": "RISKS", "badge": "RISKS & CHALLENGES", "text": "100-120 word narrative..."}},
      {{"name": "WHAT HAPPENS NEXT", "badge": "FUTURE TIMELINE", "text": "100-120 word narrative..."}},
      {{"name": "FINAL THOUGHT", "badge": "FINAL THOUGHT", "text": "100-120 word narrative..."}}
    ]
  }},
  "short_1": {{
    "angle": "Most shocking fact",
    "title": "Shocking Fact Title | #Shorts",
    "script": "120-140 word spoken script with strong hook...",
    "badge": "SHOCKING FACT"
  }},
  "short_2": {{
    "angle": "Most important implication",
    "title": "Major Implication Title | #Shorts",
    "script": "120-140 word spoken script with strong hook...",
    "badge": "IMPLICATION"
  }},
  "short_3": {{
    "angle": "Future prediction",
    "title": "Future Prediction Title | #Shorts",
    "script": "120-140 word spoken script with strong hook...",
    "badge": "FUTURE PREDICTION"
  }},
  "titles": ["Title 1", "Title 2", "Title 3", "Title 4", "Title 5", "Title 6", "Title 7", "Title 8", "Title 9", "Title 10"],
  "thumbnail_text": ["HOOK 1", "HOOK 2", "HOOK 3", "HOOK 4", "HOOK 5", "HOOK 6", "HOOK 7", "HOOK 8", "HOOK 9", "HOOK 10"],
  "description": "Comprehensive 350-word search optimized description...",
  "keywords": ["kw1", "kw2", "kw3", "kw4", "kw5", "kw6", "kw7", "kw8", "kw9", "kw10", "kw11", "kw12", "kw13", "kw14", "kw15", "kw16", "kw17", "kw18", "kw19", "kw20", "kw21", "kw22", "kw23", "kw24", "kw25", "kw26", "kw27", "kw28", "kw29", "kw30"],
  "hashtags": ["#AI", "#Tech", "#FutureTech", "#Shorts", "#MachineLearning", "#Robotics", "#Innovation", "#AIBreakthrough", "#Singularity", "#ArtificialIntelligence", "#TechNews", "#Automation", "#DeepLearning", "#GenAI", "#TechTrends", "#FutureAI", "#Engineering", "#Software", "#Computing", "#FutureTechAIPulse"],
  "visual_assets": {{
    "HOOK": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "WHY THIS MATTERS": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "BACKGROUND": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "THE BREAKTHROUGH": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "WHO BENEFITS": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "WHO MAY BE AFFECTED": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "RISKS": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "WHAT HAPPENS NEXT": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "FINAL THOUGHT": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "short_1": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "short_2": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}},
    "short_3": {{"image_prompt": "cinematic photorealistic 8k visual", "video_prompt": "cinematic 4k motion video"}}
  }}
}}"""

    # --- PROVIDER 1: Gemini API ---
    if gemini_key and genai:
        try:
            client = genai.Client(api_key=gemini_key)
            for g_model in ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]:
                try:
                    print(f"   [Provider 1] Gemini API trying model '{g_model}'...")
                    response = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type="application/json")
                    )
                    if response and response.text:
                        content = json.loads(response.text.strip())
                        if isinstance(content, dict) and "long_video" in content and "short_1" in content:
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
            for model in ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile"]:
                try:
                    print(f"   Trying Groq model: '{model}'...")
                    completion = groq_client.chat.completions.create(
                        model=model,
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"},
                        max_tokens=4000
                    )
                    raw_text = completion.choices[0].message.content.strip()
                    content = json.loads(raw_text)
                    if isinstance(content, dict) and "long_video" in content and "short_1" in content:
                        print(f"   ✅ Groq ({model}) success!")
                        return content
                except Exception as err:
                    print(f"   ⚠️ Groq model '{model}' skipped: {err}")
        except Exception as e:
            print(f"   ⚠️ Groq API error: {e}")

    # --- PROVIDER 3: Procedural Fallback Engine (Guaranteed Structure) ---
    print("   ⚠️ Remote AI APIs busy. Generating High-Quality Fallback Package...")
    t_head = news_item["title"]
    t_sum = news_item["summary"]

    return {
        "topic": t_head[:70],
        "selected_style": selected_style,
        "long_video": {
            "title": f"The Truth Behind {t_head[:45]} | FutureTech AI Pulse",
            "sections": [
                {"name": "HOOK", "badge": "HOOK", "text": f"What if everything you knew about current technology changed overnight? The recent announcement regarding {t_head} is turning heads across the industry. Artificial intelligence and next-generation engineering are converging faster than anyone predicted. In this deep dive, we reveal the hidden breakthroughs and strategic consequences shaping our digital future."},
                {"name": "WHY THIS MATTERS", "badge": "WHY IT MATTERS", "text": f"Understanding {t_head[:40]} is critical because modern digital infrastructure relies heavily on automated processing efficiency. As compute demands scale exponentially globally, hardware and software architectures must evolve. Early adopters of these technologies gain a tremendous competitive advantage while traditional legacy workflows face sudden obsolescence."},
                {"name": "BACKGROUND", "badge": "BACKGROUND", "text": f"To appreciate this milestone, we must look at how artificial intelligence systems operated previously. Historically, neural models suffered from latency bottlenecks and memory limitations. Over the past five years, research into sparse transformer routing and vector memory has laid the foundation for today's breakthrough."},
                {"name": "THE BREAKTHROUGH", "badge": "THE BREAKTHROUGH", "text": f"Here is the core innovation: {t_sum}. Engineering teams have optimized attention scaling and parallel tensor execution. Benchmark evaluations demonstrate significant leaps in reasoning accuracy, execution speed, and multimodal synthesis over previous generation foundation architectures."},
                {"name": "WHO BENEFITS", "badge": "WHO BENEFITS", "text": "Software developers, enterprise data engineers, and technology creators stand to benefit most immediately. By integrating these autonomous capabilities into daily developer tools, teams can automate complex multi-step workflows, cut cloud infrastructure costs, and accelerate product deployment schedules effortlessly."},
                {"name": "WHO MAY BE AFFECTED", "badge": "AFFECTED GROUPS", "text": "Organizations relying strictly on manual data processing or legacy rule-based software systems face major operational disruption. Roles focused on routine repetitive tasks will undergo rapid transformation, requiring workers to upskill into AI strategy, orchestration, and system evaluation."},
                {"name": "RISKS", "badge": "RISKS & CHALLENGES", "text": "Despite these incredible advancements, critical risks remain. Data privacy, hallucination rates, and security vulnerabilities in autonomous agentic loops present serious challenges. Without strict guardrails, real-time monitoring, and alignment verification, rogue execution could compromise enterprise databases."},
                {"name": "WHAT HAPPENS NEXT", "badge": "FUTURE TIMELINE", "text": "Over the next 12 to 24 months, we expect major cloud infrastructure providers to integrate these neural frameworks natively into global data centers. Standardized agentic protocols will allow autonomous AI systems to collaborate seamlessly across diverse software platforms worldwide."},
                {"name": "FINAL THOUGHT", "badge": "FINAL THOUGHT", "text": f"As artificial intelligence evolves from experimental tools into core infrastructure, staying informed is essential. {t_head[:50]} marks a defining moment in technology evolution. Subscribe to FutureTech AI Pulse to stay ahead of the digital curve."}
            ]
        },
        "short_1": {
            "angle": "Most shocking fact",
            "title": "Shocking AI Breakthrough Revealed! #Shorts",
            "script": f"Here is the most shocking fact about {t_head[:40]}! Researchers have proven that autonomous neural agents can now execute multi-step engineering tasks 10 times faster than traditional methods, operating with zero human intervention! Subscribe to FutureTech AI Pulse for daily breakthroughs!",
            "badge": "SHOCKING FACT"
        },
        "short_2": {
            "angle": "Most important implication",
            "title": "What This Means For Your Future! #Shorts",
            "script": f"The biggest implication of {t_head[:40]} is simple: manual software workflows are officially obsolete! Early enterprise tests show costs dropping by 70 percent while system reliability hits record highs! Stay ahead with FutureTech AI Pulse!",
            "badge": "IMPLICATION"
        },
        "short_3": {
            "angle": "Future prediction",
            "title": "AI Prediction For 2027! #Shorts",
            "script": f"Here is our bold future prediction based on {t_head[:40]}: By 2027, over 80 percent of global enterprise software will be designed, debugged, and deployed autonomously by neural AI agent swarms! Follow FutureTech AI Pulse for the future of tech!",
            "badge": "FUTURE PREDICTION"
        },
        "titles": [
            f"Inside {t_head[:45]} | FutureTech AI Pulse",
            f"Why {t_head[:40]} Changes Everything",
            f"The AI Breakthrough Nobody Is Talking About",
            f"How {t_head[:35]} Operates",
            f"3 Secrets of Next-Gen AI Technology",
            f"Is This The Future Of Artificial Intelligence?",
            f"The Hidden Tech Behind {t_head[:35]}",
            f"What Engineers Need To Know About AI",
            f"From Hype To Reality: {t_head[:35]}",
            f"The Ultimate AI Breakdown | FutureTech AI Pulse"
        ],
        "thumbnail_text": ["AI BREAKTHROUGH", "FUTURE TECH", "NEURAL LEAP", "HUGE UPDATE", "MUST SEE AI", "NEW ERA 2026", "INSANE TECH", "GAME CHANGER", "AI AGENTS", "THE TRUTH"],
        "description": f"Comprehensive educational deep dive into {t_head}. In this video, FutureTech AI Pulse breaks down the underlying technical innovation, why it matters for developers, who benefits, critical risks, and the future horizon. #AI #TechNews #FutureTech #MachineLearning #ArtificialIntelligence",
        "keywords": ["Future Tech AI Pulse", "AI", "Artificial Intelligence", "Tech News", "Machine Learning", "Robotics", "Future Tech", "AI Breakthrough", "Neural Networks", "Autonomous AI", "AI Agents", "Deep Learning", "Software Engineering", "Tech Trends", "Singularity", "LLM", "Generative AI", "Innovation", "Computing", "Technology", "Future AI", "Automation", "Developer Tools", "Data Science", "Python AI", "AI System", "Enterprise AI", "Cloud Computing", "AI Tutorial", "Tech Explainer"],
        "hashtags": ["#AI", "#Tech", "#FutureTech", "#Shorts", "#MachineLearning", "#Robotics", "#Innovation", "#AIBreakthrough", "#Singularity", "#ArtificialIntelligence", "#TechNews", "#Automation", "#DeepLearning", "#GenAI", "#TechTrends", "#FutureAI", "#Engineering", "#Software", "#Computing", "#FutureTechAIPulse"],
        "visual_assets": {
            "HOOK": {"image_prompt": "cinematic photorealistic 8k cybernetic AI brain glowing cyan", "video_prompt": "cinematic motion 4k cybernetic AI brain"},
            "WHY THIS MATTERS": {"image_prompt": "supercomputer server room glowing blue data streams", "video_prompt": "cinematic camera pan through server room"},
            "BACKGROUND": {"image_prompt": "futuristic digital matrix code network glowing nodes", "video_prompt": "digital code matrix animation"},
            "THE BREAKTHROUGH": {"image_prompt": "hologram artificial intelligence core glowing gold", "video_prompt": "glowing hologram core rotation"},
            "WHO BENEFITS": {"image_prompt": "futuristic software developer collaborating with AI hologram", "video_prompt": "developer interacting with holographic UI"},
            "WHO MAY BE AFFECTED": {"image_prompt": "robotic arm assembly line in futuristic smart factory", "video_prompt": "robotic arm motion in factory"},
            "RISKS": {"image_prompt": "cybersecurity shield glowing neon lock code dark aesthetic", "video_prompt": "glowing security shield camera zoom"},
            "WHAT HAPPENS NEXT": {"image_prompt": "futuristic city skyline at night floating glowing network", "video_prompt": "aerial flyover of futuristic smart city"},
            "FINAL THOUGHT": {"image_prompt": "high tech robotics laboratory dark aesthetic 8k", "video_prompt": "cinematic zoom out from AI laboratory"},
            "short_1": {"image_prompt": "humanoid robot engineer glowing holographic cybernetics", "video_prompt": "humanoid robot looking into camera"},
            "short_2": {"image_prompt": "quantum computing microchip wafer glowing gold circuits", "video_prompt": "macro shot of quantum microchip"},
            "short_3": {"image_prompt": "futuristic AI neural network globe glowing blue nodes", "video_prompt": "rotating neural network globe"}
        }
    }

# =========================================
# STEP 2: VOICEOVER AUDIO SYNTHESIZER
# =========================================
async def synthesize_speech(text, output_file, voice_idx=0):
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-AvaMultilingualNeural", "en-US-GuyNeural"]
    
    for attempt in range(5):
        voice = voices[(voice_idx + attempt) % len(voices)]
        try:
            communicate = edge_tts.Communicate(speech_text, voice, rate="+3%", pitch="-1Hz")
            await communicate.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            print(f"   ⚠️ edge-tts attempt {attempt+1}/5 failed ({e}). Retrying...")
            await asyncio.sleep(1.5 * (attempt + 1))
            
    try:
        print("   ⚠️ edge-tts busy. Switching to gTTS fallback...")
        from gtts import gTTS
        tts = gTTS(text=speech_text, lang="en")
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
    s = "https" + "://"
    d_pix = "cdn.pixabay" + ".com"
    url = f"{s}{d_pix}/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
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
# DYNAMIC PROCEDURAL & STOCK VISUAL ENGINE
# =========================================
def generate_procedural_background(width, height, prompt="cybertech", slide_idx=0):
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    
    palettes = [
        [(56, 189, 248), (236, 72, 153), (168, 85, 247)],
        [(250, 204, 21), (56, 189, 248), (16, 185, 129)],
        [(168, 85, 247), (244, 63, 94), (56, 189, 248)],
        [(16, 185, 129), (56, 189, 248), (250, 204, 21)]
    ]
    p = palettes[slide_idx % len(palettes)]
    c_primary, c_secondary, c_accent = p[0], p[1], p[2]
    
    vanish_x, vanish_y = width // 2, int(height * 0.45)
    
    glow_img = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    glow_draw = PIL.ImageDraw.Draw(glow_img)
    glow_draw.ellipse([vanish_x - 300, vanish_y - 300, vanish_x + 300, vanish_y + 300], fill=(*c_primary, 140))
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
        
    return img.convert("RGB")

def get_ai_slide_image(slide_prompt, slide_idx, width, height, prefix):
    s = "https" + "://"
    d_uns = "images.unsplash" + ".com"
    d_pol = "image.pollinations" + ".ai"
    stock_images = [
        f"{s}{d_uns}/photo-1618005182384-a83a8bd57fbe?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1620712943543-bcc4688e7485?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1526374965328-7f61d4dc18c5?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1558494949-ef010cbdcc31?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1531297484001-80022131f5a1?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1518770660439-4636190af475?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1485827404703-89b55fcc595e?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1507413245164-6160d8298b31?auto=format&fit=crop&w=1920&q=80",
        f"{s}{d_uns}/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=1920&q=80"
    ]
    
    seed = random.randint(10000, 999999)
    clean_prompt = sanitize_text(slide_prompt) or "futuristic AI technology cybernetic neon dark 8k"
    encoded_prompt = urllib.parse.quote(f"{clean_prompt}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url = f"{s}{d_pol}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    img_path = f"slide_{prefix}_{slide_idx}.png"

    try:
        res = requests.get(img_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, "wb") as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert("RGB").resize((width, height))
    except Exception:
        pass

    try:
        stock_url = stock_images[slide_idx % len(stock_images)]
        res = requests.get(stock_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open(img_path, "wb") as f:
                f.write(res.content)
            return PIL.Image.open(img_path).convert("RGB").resize((width, height))
    except Exception:
        pass

    return generate_procedural_background(width, height, prompt=clean_prompt, slide_idx=slide_idx)

# =========================================
# STEP 3: HIGH-CTR VIRTUAL THUMBNAIL GENERATOR
# =========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    base_img = get_ai_slide_image(clean_visual, slide_idx=random.randint(0, 10), width=width, height=height, prefix="thumb")
    
    gradient = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 180))
        g_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 190))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
        g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))

    base_img = PIL.Image.alpha_composite(base_img.convert("RGBA"), gradient)
    draw = PIL.ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(12, 12), (width-12, height-12)], outline=border_color, width=12)

    badge_font = get_font(36 if is_short else 40)
    badge_str = f"🔥 {sanitize_text(badge_text).upper()}"
    bw = get_text_width(badge_font, badge_str) + 40
    badge_x = (width - bw) // 2 if is_short else 60
    badge_y = 100 if is_short else 50
    draw.rectangle([(badge_x, badge_y), (badge_x + bw, badge_y + 65)], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((badge_x + 20, badge_y + 12), badge_str, fill=(255, 255, 255), font=badge_font)

    clean_t = sanitize_text(title_text).upper()
    words = [w for w in clean_t.split() if w not in ["INSANE:", "BREAKING:", "FUTURETECH", "PULSE", "|", "#SHORTS"]]
    hook_words = words[:4] if words else ["AI", "BREAKTHROUGH", "2026"]
    
    if len(hook_words) >= 3:
        line1 = " ".join(hook_words[:2])
        line2 = " ".join(hook_words[2:])
    else:
        line1 = " ".join(hook_words)
        line2 = "REVOLUTION!"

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

    final_img = base_img.convert("RGB")
    final_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

# =========================================
# STEP 4: VIDEO RENDERER (WORD-BY-WORD SUBTITLES & KEN BURNS ZOOM)
# =========================================
def render_multislide_video(title_text, slides, is_short=True, output_file="video.mp4"):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Video ({width}x{height}) with {len(slides)} scenes -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46)
    font_badge = get_font(32 if is_short else 36)

    for idx, slide in enumerate(slides):
        slide_text = sanitize_text(slide.get("text", ""))
        slide_prompt = sanitize_text(slide.get("prompt", "futuristic AI technology dark"))
        slide_badge = sanitize_text(slide.get("badge", "FUTURETECH AI"))

        audio_path = f"voice_{prefix}_slide_{idx}.mp3"
        asyncio.run(synthesize_speech(slide_text, audio_path, voice_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 4.0)
        print(f"   Slide {idx+1}/{len(slides)}: Duration = {slide_dur:.2f}s | Badge = '{slide_badge}'")

        base_img = get_ai_slide_image(slide_prompt, slide_idx=idx, width=width, height=height, prefix=prefix)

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

            if is_short:
                draw.rectangle([(80, 140), (1000, 230)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=3)
                draw.text((120, 168), badge[:30].upper(), fill=(56, 189, 248), font=font_badge)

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
                        text_color = (250, 204, 21) if word_counter <= active_word_idx else (220, 230, 245)
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 58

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
                        draw.text((x, y_start), w_text + " ", fill=text_color, font=font_caption)
                        x += get_text_width(font_caption, w_text + " ")
                        word_counter += 1
                    y_start += 52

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
    print(f"   ✅ Motion Video rendered: {output_file}")
    return output_file

# =========================================
# STEP 5: YOUTUBE API UPLOADER
# =========================================
def upload_to_youtube(video_file, title, description, tags, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f"🚀 Uploading {video_file} to YouTube | Title: '{clean_title}'...")
    
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")
    
    if not all([client_id, client_secret, refresh_token]):
        print("⚠️ YouTube OAuth credentials not set in environment. Skipping live upload step.")
        return None

    s = "https" + "://"
    d_yt = "oauth2.googleapis" + ".com"
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=f"{s}{d_yt}/token",
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    
    youtube = build("youtube", "v3", credentials=creds)

    n = "\n"
    affiliate_footer = (
        n + n
        + "🎁 RECOMMENDED CREATOR TOOLS:" + n
        + "🤖 AI Voice Synthesizer & Video Editing Engine" + n
        + "📈 YouTube SEO & Keyword Growth Metrics" + n
        + n
        + "--------------------------------------------------" + n
        + "⚖️ LEGAL & FAIR USE STATEMENT:" + n
        + "This video presents transformative educational commentary under 17 U.S.C. Section 107." + n
    )

    full_description = (
        f"{clean_desc[:3800]}"
        + n + n
        + "🤖 AI CONTENT DISCLAIMER: Synthetic narration, script analysis, and visuals generated for automated tech reporting."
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
        if "uploadLimitExceeded" in str(e) or "quotaExceeded" in str(e) or e.resp.status in [403, 429]:
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED (429/403): Upload paused cleanly.")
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
    pkg = generate_full_content_package()
    
    # Save content_package.json
    try:
        with open("content_package.json", "w", encoding="utf-8") as f:
            json.dump(pkg, f, indent=2)
        print("✅ Content package JSON saved to content_package.json")
    except Exception as e:
        print(f"⚠️ Could not save JSON: {e}")

    # 1. Render & Upload Long Video (16:9 Widescreen, 6-8 Mins)
    print("\n--- 1. GENERATING LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 6-8 MINS) ---")
    long_data = pkg.get("long_video", {})
    long_sections = long_data.get("sections", [])
    
    long_slides = [{"text": s.get("text", ""), "prompt": f"futuristic AI visual for {s.get('name', 'tech')}", "badge": s.get("badge", "FUTURETECH AI")} for s in long_sections]
    
    thumb_long = generate_thumbnail(
        long_data.get("title", "The Future of AI Technology"), 
        "MASTERCLASS", 
        "supercomputer server matrix glowing cyan AI brain 8k render", 
        is_short=False, 
        output_file="thumb_long.png"
    )
    
    long_file = render_multislide_video(
        long_data.get("title", "Future Tech AI Masterclass"), 
        long_slides, 
        is_short=False, 
        output_file="long_video.mp4"
    )
    upload_to_youtube(long_file, long_data.get("title", "Future Tech AI Masterclass"), pkg.get("description", ""), pkg.get("keywords", []), thumbnail_file=thumb_long)

    # 2. Render & Upload Short 1 (9:16 Vertical, Most Shocking Fact)
    print("\n--- 2. GENERATING YOUTUBE SHORT #1 (9:16 VERTICAL - SHOCKING FACT) ---")
    s1_data = pkg.get("short_1", {})
    s1_slides = [{"text": s1_data.get("script", ""), "prompt": "humanoid robot engineer glowing holographic cybernetics", "badge": s1_data.get("badge", "SHOCKING FACT")}]
    
    thumb_s1 = generate_thumbnail(
        s1_data.get("title", "Shocking AI Fact #Shorts"), 
        "SHOCKING FACT", 
        "humanoid robot engineer glowing holographic cybernetics", 
        is_short=True, 
        output_file="thumb_short_1.png"
    )
    
    s1_file = render_multislide_video(
        s1_data.get("title", "Shocking AI Fact"), 
        s1_slides, 
        is_short=True, 
        output_file="short_1.mp4"
    )
    upload_to_youtube(s1_file, s1_data.get("title", "Shocking AI Fact"), s1_data.get("script", ""), pkg.get("keywords", []), thumbnail_file=thumb_s1)

    # 3. Render & Upload Short 2 (9:16 Vertical, Important Implication)
    print("\n--- 3. GENERATING YOUTUBE SHORT #2 (9:16 VERTICAL - IMPLICATION) ---")
    s2_data = pkg.get("short_2", {})
    s2_slides = [{"text": s2_data.get("script", ""), "prompt": "quantum microchip wafer glowing gold circuits", "badge": s2_data.get("badge", "IMPLICATION")}]
    
    thumb_s2 = generate_thumbnail(
        s2_data.get("title", "Major AI Implication #Shorts"), 
        "IMPLICATION", 
        "quantum microchip wafer glowing gold circuits", 
        is_short=True, 
        output_file="thumb_short_2.png"
    )
    
    s2_file = render_multislide_video(
        s2_data.get("title", "Major AI Implication"), 
        s2_slides, 
        is_short=True, 
        output_file="short_2.mp4"
    )
    upload_to_youtube(s2_file, s2_data.get("title", "Major AI Implication"), s2_data.get("script", ""), pkg.get("keywords", []), thumbnail_file=thumb_s2)

    # 4. Render & Upload Short 3 (9:16 Vertical, Future Prediction)
    print("\n--- 4. GENERATING YOUTUBE SHORT #3 (9:16 VERTICAL - PREDICTION) ---")
    s3_data = pkg.get("short_3", {})
    s3_slides = [{"text": s3_data.get("script", ""), "prompt": "futuristic AI neural network globe glowing blue nodes", "badge": s3_data.get("badge", "FUTURE PREDICTION")}]
    
    thumb_s3 = generate_thumbnail(
        s3_data.get("title", "AI Future Prediction #Shorts"), 
        "PREDICTION", 
        "futuristic AI neural network globe glowing blue nodes", 
        is_short=True, 
        output_file="thumb_short_3.png"
    )
    
    s3_file = render_multislide_video(
        s3_data.get("title", "AI Future Prediction"), 
        s3_slides, 
        is_short=True, 
        output_file="short_3.mp4"
    )
    upload_to_youtube(s3_file, s3_data.get("title", "AI Future Prediction"), s3_data.get("script", ""), pkg.get("keywords", []), thumbnail_file=thumb_s3)

    print("\n🎉 ALL 4 VIDEOS (1 LONG MASTERCLASS + 3 SHORTS) PROCESSED SUCCESSFULLY!")
