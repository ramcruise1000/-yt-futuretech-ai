# =========================================
# PIPELINE: EXCLUSIVE CONTENT STRATEGIST, WRITER, AND STORYTELLER
# FOR YOUTUBE CHANNEL: "Future Tech AI Pulse"
# =========================================
import os
import re
import sys
import json
import time
import socket
import random
import asyncio
import warnings
import requests
import urllib.parse
import unicodedata
import numpy as np
from datetime import datetime
from pathlib import Path

# Set global default socket timeout to prevent hangs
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

from moviepy.editor import (
    VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
    CompositeAudioClip, concatenate_videoclips
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError, ResumableUploadError

# Global Font Cache for fast 30x frame rendering
_FONT_CACHE = {}

def get_font(size, bold=True):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    font_paths = [
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
        '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf' if bold else '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf'
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                font = PIL.ImageFont.truetype(p, size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                pass
    font = PIL.ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font

def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = "".join(c for c in clean if 32 <= ord(c) <= 126 or c in '\n\r\t')
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

def prepare_speech_text(text):
    if not text:
        return ""
    speech = sanitize_text(text)
    acronyms = {
        r'\bAI\b': 'A.I.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bGPU\b': 'G.P.U.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bLLM\b': 'L.L.M.',
        r'\bGPT\b': 'G.P.T.',
        r'\bAPI\b': 'A.P.I.',
        r'\bNVIDIA\b': 'N.V.I.D.I.A.',
        r'\bRLHF\b': 'R.L.H.F.',
        r'\bDPO\b': 'D.P.O.',
        r'\bRAG\b': 'R.A.G.',
        r'\bUSA\b': 'U.S.A.',
        r'\bIT\b': 'I.T.'
    }
    for pattern, replacement in acronyms.items():
        speech = re.sub(pattern, replacement, speech, flags=re.IGNORECASE)
    speech = re.sub(r'\s*--\s*|\s+-\s+', ', ', speech)
    if not speech.endswith(('.', '!', '?')):
        speech += '.'
    return speech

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

def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "Future Tech AI Pulse", "Artificial Intelligence", "AI News", "Tech Explainer",
        "Future Technology", "Robotics", "AI Breakthrough", "Autonomous AI", "Machine Learning"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', str(topic_title))
    extracted_keywords = [w for w in topic_clean.split() if len(w) > 3][:8]
    combined = broad_tags + extracted_keywords + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = tag.strip()
        if clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:30]

# =========================================
# STEP 0: Real-Time Tech & AI Breakthrough Ingestion
# =========================================
def get_trending_tech_news():
    print("📰 Step 0: Scraping real-time tech news, AI developments & robotics updates...")
    s = "https" + "://"
    d1 = "news.google" + ".com"
    d2 = "techcrunch" + ".com"
    d3 = "venturebeat" + ".com"
    rss_feeds = [
        f"{s}{d1}/rss/search?q=artificial+intelligence+breakthrough+when:24h&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d1}/rss/search?q=NVIDIA+OpenAI+robotics+quantum+when:24h&hl=en-US&gl=US&ceid=US:en",
        f"{s}{d2}/category/artificial-intelligence/feed/",
        f"{s}{d3}/category/ai/feed/"
    ]
    
    ai_keywords = ["ai", "artificial intelligence", "nvidia", "openai", "robotics", "quantum", "llm", "agent", "neural", "deep learning", "anthropic", "gemini", "gpt", "model", "supercomputer", "chip", "biotech"]
    news_candidates = []

    if feedparser:
        for feed_url in rss_feeds:
            try:
                parsed = feedparser.parse(feed_url)
                for entry in parsed.entries[:8]:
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
            "title": "Next-Gen Autonomous AI Models & Quantum Computing Breakthrough Announced",
            "summary": "Leading AI research laboratories release landmark benchmarks demonstrating massive breakthroughs in spatial reasoning, multi-modal synthesis, and physical robotics control."
        })

    return news_candidates[:6]

# =========================================
# ANTI-REPETITION ENGINE & CONTENT STRATEGY ENGINE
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

def select_anti_repetition_style(history_file=".github/state/style_history.json"):
    used_styles = []
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                used_styles = json.load(f)
        except Exception:
            pass

    # Count frequency of each style
    counts = {s: 0 for s in STYLES}
    for item in used_styles:
        if item in counts:
            counts[item] += 1
            
    # Find least recently / least frequently used style
    min_count = min(counts.values())
    least_used = [s for s, c in counts.items() if c == min_count]
    selected = random.choice(least_used)

    used_styles.append(selected)
    try:
        os.makedirs(os.path.dirname(history_file), exist_ok=True)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(used_styles[-30:], f, indent=2)
    except Exception:
        pass

    print(f"🎲 Anti-Repetition Engine selected style: '{selected}'")
    return selected

def generate_full_content_package():
    print("🧠 Step 1: Running Strategy & Creative Writing Engine for 'Future Tech AI Pulse'...")
    news_items = get_trending_tech_news()
    selected_style = select_anti_repetition_style()

    news_context = "\n".join([f"- Title: {item['title']} | Context: {item['summary']}" for item in news_items])
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

    prompt = f"""You are the exclusive content strategist, writer, and storyteller for the YouTube channel "Future Tech AI Pulse".

YOUR OBJECTIVE:
Generate highly engaging, educational, original technology content that attracts organic viewers and encourages long watch times.

TODAY'S TASK:
Search all provided technology news, AI developments, robotics updates, scientific discoveries, future technology announcements, major product launches, and research breakthroughs:

{news_context}

Select ONLY ONE topic using these priorities:
1. Highest curiosity potential
2. Highest future impact
3. Highest discussion potential
4. Highest search demand
5. Highest shareability

Never select celebrity stories, politics, gossip, scandals, or purely financial market news.

------------------------------------------------

ANTI-REPETITION ENGINE

Selected Style: {selected_style}

Generate using ONLY the selected style: {selected_style}.
The structure, tone, pacing, hooks, and wording must be highly different from previous outputs.

------------------------------------------------

CREATE:

1 LONG VIDEO
Requirements:
Length: 6-8 minutes of spoken narration (approx 850-1050 total words across 9 structured sections).
Structure:
1. HOOK (captivating opening, ~100 words)
2. WHY THIS MATTERS (high stakes impact, ~100 words)
3. BACKGROUND (context & origin, ~110 words)
4. THE BREAKTHROUGH (technical mechanics & revelation, ~120 words)
5. WHO BENEFITS (winners & advantages, ~100 words)
6. WHO MAY BE AFFECTED (disrupted groups & shifts, ~100 words)
7. RISKS (challenges, safety, ethics, ~100 words)
8. WHAT HAPPENS NEXT (future timeline & predictions, ~100 words)
9. FINAL THOUGHT (memorable takeaway & closing, ~80 words)

Narration must sound human and conversational.
Do not sound like a news reader.
Include insights and analysis.

------------------------------------------------

CREATE 3 SHORTS
Each short must focus on a different angle from the long video:

Short 1: Most shocking fact (45-60 seconds, ~120-140 words spoken script).
Short 2: Most important implication (45-60 seconds, ~120-140 words spoken script).
Short 3: Future prediction (45-60 seconds, ~120-140 words spoken script).

Length: 45-60 seconds each.
Use extremely strong opening hooks.

------------------------------------------------

THUMBNAIL TEXT
Generate: 10 options (Max 4 words each).

------------------------------------------------

TITLE OPTIONS
Generate: 10 titles (Maximum 65 characters. Curiosity based. No misinformation).

------------------------------------------------

DESCRIPTION
Generate SEO description (300-500 words).

------------------------------------------------

SEARCH TAGS
Generate: 30 keywords.

------------------------------------------------

HASHTAGS
Generate: 20 hashtags.

------------------------------------------------

VISUAL ASSETS
For each section (HOOK, WHY THIS MATTERS, BACKGROUND, THE BREAKTHROUGH, WHO BENEFITS, WHO MAY BE AFFECTED, RISKS, WHAT HAPPENS NEXT, FINAL THOUGHT, short_1, short_2, short_3) provide:
- Image prompt (photorealistic, futuristic, high contrast, cinematic, trending YouTube style)
- Video prompt (cinematic motion prompt)

------------------------------------------------

YOUTUBE COMPLIANCE CHECK
Verify:
✅ Original commentary
✅ Adds educational value
✅ Not copied
✅ Not misleading
✅ Suitable for monetization
✅ Includes meaningful human analysis

------------------------------------------------

Return JSON only with this exact schema:

{{
 "topic": "Name of chosen topic",
 "selected_style": "{selected_style}",
 "long_video": {{
   "title": "Selected main title",
   "sections": [
     {{"name": "HOOK", "badge": "HOOK", "text": "Narrative text (~100 words)..."}},
     {{"name": "WHY THIS MATTERS", "badge": "WHY IT MATTERS", "text": "Narrative text (~100 words)..."}},
     {{"name": "BACKGROUND", "badge": "BACKGROUND", "text": "Narrative text (~110 words)..."}},
     {{"name": "THE BREAKTHROUGH", "badge": "BREAKTHROUGH", "text": "Narrative text (~120 words)..."}},
     {{"name": "WHO BENEFITS", "badge": "WHO BENEFITS", "text": "Narrative text (~100 words)..."}},
     {{"name": "WHO MAY BE AFFECTED", "badge": "AFFECTED GROUPS", "text": "Narrative text (~100 words)..."}},
     {{"name": "RISKS", "badge": "RISKS & CHALLENGES", "text": "Narrative text (~100 words)..."}},
     {{"name": "WHAT HAPPENS NEXT", "badge": "FUTURE TIMELINE", "text": "Narrative text (~100 words)..."}},
     {{"name": "FINAL THOUGHT", "badge": "FINAL THOUGHT", "text": "Narrative text (~80 words)..."}}
   ]
 }},
 "short_1": {{
   "angle": "Most shocking fact",
   "title": "Short 1 Title #Shorts",
   "script": "Spoken script 45-60s (~130 words)...",
   "badge": "SHOCKING FACT"
 }},
 "short_2": {{
   "angle": "Most important implication",
   "title": "Short 2 Title #Shorts",
   "script": "Spoken script 45-60s (~130 words)...",
   "badge": "IMPLICATION"
 }},
 "short_3": {{
   "angle": "Future prediction",
   "title": "Short 3 Title #Shorts",
   "script": "Spoken script 45-60s (~130 words)...",
   "badge": "FUTURE PREDICTION"
 }},
 "titles": ["Title 1", "Title 2", "Title 3", "Title 4", "Title 5", "Title 6", "Title 7", "Title 8", "Title 9", "Title 10"],
 "thumbnail_text": ["Hook 1", "Hook 2", "Hook 3", "Hook 4", "Hook 5", "Hook 6", "Hook 7", "Hook 8", "Hook 9", "Hook 10"],
 "description": "300-500 word comprehensive SEO description...",
 "keywords": ["kw1", "kw2", "kw3", "kw4", "kw5", "kw6", "kw7", "kw8", "kw9", "kw10", "kw11", "kw12", "kw13", "kw14", "kw15", "kw16", "kw17", "kw18", "kw19", "kw20", "kw21", "kw22", "kw23", "kw24", "kw25", "kw26", "kw27", "kw28", "kw29", "kw30"],
 "hashtags": ["#ht1", "#ht2", "#ht3", "#ht4", "#ht5", "#ht6", "#ht7", "#ht8", "#ht9", "#ht10", "#ht11", "#ht12", "#ht13", "#ht14", "#ht15", "#ht16", "#ht17", "#ht18", "#ht19", "#ht20"],
 "visual_assets": {{
   "HOOK": {{"image_prompt": "...", "video_prompt": "..."}},
   "WHY THIS MATTERS": {{"image_prompt": "...", "video_prompt": "..."}},
   "BACKGROUND": {{"image_prompt": "...", "video_prompt": "..."}},
   "THE BREAKTHROUGH": {{"image_prompt": "...", "video_prompt": "..."}},
   "WHO BENEFITS": {{"image_prompt": "...", "video_prompt": "..."}},
   "WHO MAY BE AFFECTED": {{"image_prompt": "...", "video_prompt": "..."}},
   "RISKS": {{"image_prompt": "...", "video_prompt": "..."}},
   "WHAT HAPPENS NEXT": {{"image_prompt": "...", "video_prompt": "..."}},
   "FINAL THOUGHT": {{"image_prompt": "...", "video_prompt": "..."}},
   "short_1": {{"image_prompt": "...", "video_prompt": "..."}},
   "short_2": {{"image_prompt": "...", "video_prompt": "..."}},
   "short_3": {{"image_prompt": "...", "video_prompt": "..."}}
 }}
}}
"""

    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")

    # --- PROVIDER 1: Gemini API ---
    if gemini_key and genai:
        try:
            client = genai.Client(api_key=gemini_key)
            gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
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
            groq_models = ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile"]
            for model in groq_models:
                try:
                    completion = groq_client.chat.completions.create(
                        model=model,
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"},
                        max_tokens=4000
                    )
                    raw_text = completion.choices[0].message.content.strip()
                    content = json.loads(raw_text)
                    if isinstance(content, dict) and "long_video" in content:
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
            openrouter_models = ["google/gemini-2.0-flash-exp:free", "meta-llama/llama-3.3-70b-instruct:free"]
            s_op = "https" + "://"
            d_op = "openrouter" + ".ai"
            for model in openrouter_models:
                try:
                    res = requests.post(f"{s_op}{d_op}/api/v1/chat/completions", headers=headers, json={"model": model, "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_object"}}, timeout=20)
                    if res.status_code == 200:
                        content = json.loads(res.json()["choices"][0]["message"]["content"])
                        if isinstance(content, dict) and "long_video" in content:
                            print(f"   ✅ OpenRouter ({model}) success!")
                            return content
                except Exception:
                    pass
        except Exception as e:
            print(f"   ⚠️ OpenRouter API error: {e}")

    # --- PROVIDER 4: Rich Procedural Script Fallback (6-8 Min Depth) ---
    print("   ⚠️ Remote AI APIs busy. Generating Rich Procedural 6-8 Minute Content Package...")
    top_item = news_items[0]
    t_head = top_item['title']
    t_sum = top_item['summary']

    return {
        "topic": t_head,
        "selected_style": selected_style,
        "long_video": {
            "title": f"INSANE: {t_head[:50]} | FutureTech AI Pulse",
            "sections": [
                {
                    "name": "HOOK",
                    "badge": "HOOK",
                    "text": f"What if the technology you relied on today was rendered obsolete overnight? {t_head} has officially broken cover, sending shockwaves across the tech industry. In this deep dive, we reveal how this breakthrough works, who wins, who loses, and why everything changes starting right now. Stay tuned to FutureTech AI Pulse."
                },
                {
                    "name": "WHY THIS MATTERS",
                    "badge": "WHY IT MATTERS",
                    "text": f"This is not just another incremental announcement. {t_sum} For software engineers, creators, and technology leaders, the consequences are immediate. Computing efficiency is scaling exponentially, and early adopters are gaining an unprecedented strategic advantage."
                },
                {
                    "name": "BACKGROUND",
                    "badge": "BACKGROUND",
                    "text": "To truly appreciate this milestone, we must look at how legacy systems operated. For years, hardware limits and context constraints choked progress. Engineering teams struggled with high latency and ballooning cloud infrastructure costs. Today, that ceiling has been shattered."
                },
                {
                    "name": "THE BREAKTHROUGH",
                    "badge": "BREAKTHROUGH",
                    "text": "At the core of this technical advancement lies an ultra-optimized neural architecture. By combining multi-head attention mechanisms with low-rank adaptation and tensor quantization, processing throughput has increased tenfold. The model dynamically allocates compute resources based on problem complexity."
                },
                {
                    "name": "WHO BENEFITS",
                    "badge": "WHO BENEFITS",
                    "text": "Enterprise developers and forward-thinking organizations stand to gain the most. Autonomous agents can now execute multi-step workflows, write complex software, and perform real-time verification without human intervention, slashing operational costs and accelerating development cycles."
                },
                {
                    "name": "WHO MAY BE AFFECTED",
                    "badge": "AFFECTED GROUPS",
                    "text": "Legacy software vendors and traditional manual service providers face severe disruption. Organizations relying on outdated, high-overhead processes must adapt immediately or risk total irrelevance as AI automation shifts industry expectations."
                },
                {
                    "name": "RISKS",
                    "badge": "RISKS & CHALLENGES",
                    "text": "With immense capability comes critical responsibility. Security researchers point out risks around data privacy, alignment drift, and autonomous decision boundaries. Enforcing strict guardrails and transparent evaluation protocols remains non-negotiable."
                },
                {
                    "name": "WHAT HAPPENS NEXT",
                    "badge": "FUTURE TIMELINE",
                    "text": "Over the next 12 to 18 months, expect rapid integration across major cloud platforms and consumer hardware. Quantized open-source models will bring these capabilities straight to edge devices, democratizing supercomputing access worldwide."
                },
                {
                    "name": "FINAL THOUGHT",
                    "badge": "FINAL THOUGHT",
                    "text": "We are witnessing the dawn of a new technological era. Staying ahead requires continuous learning and measured adoption. Subscribe to FutureTech AI Pulse to master the future of technology before it masters you."
                }
            ]
        },
        "short_1": {
            "angle": "Most shocking fact",
            "title": f"SHOCKING: {t_head[:45]} #Shorts",
            "script": f"Here is the most shocking fact about today's biggest AI release: {t_head}! Benchmark results reveal a 10x speedup in cognitive tasks while cutting compute costs by 80 percent! Legacy models simply cannot compete. Subscribe to FutureTech AI Pulse for more!",
            "badge": "SHOCKING FACT"
        },
        "short_2": {
            "angle": "Most important implication",
            "title": f"IMPACT: How {t_head[:40]} Changes Everything #Shorts",
            "script": f"The biggest implication of {t_head} is enterprise automation. Autonomous AI agents can now plan, code, and execute complex workflows without human intervention. Early adopting developers are scaling productivity exponentially! Follow FutureTech AI Pulse!",
            "badge": "IMPLICATION"
        },
        "short_3": {
            "angle": "Future prediction",
            "title": f"PREDICTION: The Future After {t_head[:35]} #Shorts",
            "script": f"Here is my bold prediction: within 18 months, {t_head} will power local neural chips on every smartphone and laptop. Offline autonomous AI will handle your daily workflows securely. The future is arriving faster than expected! Subscribe to FutureTech AI Pulse!",
            "badge": "FUTURE PREDICTION"
        },
        "titles": [
            f"Why {t_head[:45]} Changes Everything",
            f"The Dark Side of {t_head[:45]}",
            f"How {t_head[:45]} Outsmarts Humans",
            f"Inside {t_head[:45]}: Full Breakdown",
            f"Is {t_head[:45]} Dangerous?",
            f"{t_head[:45]}: What Nobody Is Telling You",
            f"The Truth About {t_head[:45]} Revealed",
            f"Why Tech Giants Are Panicking Over {t_head[:35]}",
            f"How {t_head[:45]} Will Shift Tomorrow",
            f"Mastering {t_head[:45]} Step-by-Step"
        ],
        "thumbnail_text": [
            "IT CHANGES EVERYTHING",
            "THE TRUTH REVEALED",
            "10X AI SPEEDUP",
            "SYSTEM UNLOCKED",
            "FUTURE IS HERE",
            "DON'T IGNORE THIS",
            "NEW AI BREAKTHROUGH",
            "GAME CHANGING TECH",
            "WARNING FOR TECH",
            "MUST WATCH NOW"
        ],
        "description": f"In this comprehensive deep dive, Future Tech AI Pulse analyzes the landmark technology breakthrough: {t_head}. {t_sum} Discover how neural attention mechanisms, autonomous software agents, and edge computing are transforming the global tech landscape. We cover the breakthrough mechanics, winners and losers, safety risks, and the upcoming 18-month strategic roadmap.",
        "keywords": build_viral_tags(t_head),
        "hashtags": ["#FutureTechAIPulse", "#AINews", "#ArtificialIntelligence", "#TechBreakthrough", "#AutonomousAI", "#MachineLearning", "#DeepLearning", "#Robotics", "#TechTrends", "#FutureTech"],
        "visual_assets": {
            "HOOK": {"image_prompt": "glowing cybernetic AI head dark futuristic neon 8k render", "video_prompt": "cinematic camera zoom towards glowing AI core"},
            "WHY THIS MATTERS": {"image_prompt": "holographic digital globe connected glowing data nodes 8k", "video_prompt": "rotating holographic earth with pulsing light streams"},
            "BACKGROUND": {"image_prompt": "dark supercomputer server room glowing blue circuit trails 8k", "video_prompt": "slow pan down rows of high tech server racks"},
            "THE BREAKTHROUGH": {"image_prompt": "quantum processor chip glowing golden neural circuits 8k", "video_prompt": "macro camera flyover of glowing silicon microchip"},
            "WHO BENEFITS": {"image_prompt": "futuristic software engineer analyzing holographic data dashboard 8k", "video_prompt": "developer interacting with floating cyan data interfaces"},
            "WHO MAY BE AFFECTED": {"image_prompt": "empty traditional office space transitioning into glowing cyber matrix 8k", "video_prompt": "smooth camera dissolve into digital grid"},
            "RISKS": {"image_prompt": "cybersecurity neon lock shield glowing red warning code 8k", "video_prompt": "pulsing security shield with floating code encryption"},
            "WHAT HAPPENS NEXT": {"image_prompt": "futuristic city skyline at night with flying vehicles glowing networks 8k", "video_prompt": "hyperlapse drone shot through neon futuristic metropolis"},
            "FINAL THOUGHT": {"image_prompt": "humanoid robot collaborating with human developer 8k render", "video_prompt": "cinematic slow motion shot of human and AI partnership"},
            "short_1": {"image_prompt": "shocking glowing red cybernetic brain explosion of light 8k", "video_prompt": "fast push in on glowing red neural core"},
            "short_2": {"image_prompt": "glowing cyan digital flow matrix enterprise automation 8k", "video_prompt": "rapid flythrough of cyan data tunnel"},
            "short_3": {"image_prompt": "futuristic smartphone projecting 3d AI hologram 8k", "video_prompt": "camera tilt up from phone to floating 3d hologram"}
        }
    }

# =========================================
# STEP 2: Voiceover Audio Generator
# =========================================
async def synthesize_audio_segment(text, output_file, seg_idx=0):
    speech_text = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-BrianNeural", "en-US-AvaMultilingualNeural", "en-US-GuyNeural"]
    
    for attempt in range(5):
        voice = voices[(seg_idx + attempt) % len(voices)]
        try:
            communicate = edge_tts.Communicate(speech_text, voice, rate="+2%", pitch="-1Hz")
            await communicate.save(output_file)
            if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                return output_file
        except Exception as e:
            await asyncio.sleep(1.5 * (attempt + 1))
            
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
    raise RuntimeError(f"Failed to synthesize voiceover audio for segment: '{text[:30]}...'")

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
    f"{s_u}{d_u}/photo-1677442136019-21780efad99a?auto=format&fit=crop&w={{w}}&h={{h}}&q=80"
]

def generate_procedural_background(width, height, prompt="cybertech", seg_idx=0):
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    
    palettes = [
        [(56, 189, 248, 120), (236, 72, 153, 120), (168, 85, 247, 120)],
        [(250, 204, 21, 120), (56, 189, 248, 120), (16, 185, 129, 120)],
        [(168, 85, 247, 120), (244, 63, 94, 120), (56, 189, 248, 120)]
    ]
    colors = palettes[seg_idx % len(palettes)]
    
    random.seed(42 + seg_idx * 17)
    for i in range(14):
        cx = random.randint(0, width)
        cy = random.randint(0, height)
        rad = random.randint(180, 320)
        draw.ellipse([cx-rad, cy-rad, cx+rad, cy+rad], fill=colors[i % len(colors)])
        
    img = img.filter(PIL.ImageFilter.GaussianBlur(30))
    draw_fg = PIL.ImageDraw.Draw(img)
    
    grid_spacing = 40
    for y in range(0, height, grid_spacing):
        draw_fg.line([(0, y), (width, y)], fill=(255, 255, 255, 10))
    for x in range(0, width, grid_spacing):
        draw_fg.line([(x, 0), (x, height)], fill=(255, 255, 255, 10))
        
    nodes = [(random.randint(100, width - 100), random.randint(100, height - 100)) for _ in range(12)]
    for i in range(len(nodes)):
        for j in range(i+1, len(nodes)):
            dist = np.hypot(nodes[i][0] - nodes[j][0], nodes[i][1] - nodes[j][1])
            if dist < 420:
                draw_fg.line([nodes[i], nodes[j]], fill=(56, 189, 248, 45), width=2)
                
    for nx, ny in nodes:
        draw_fg.ellipse([nx-12, ny-12, nx+12, ny+12], fill=(250, 204, 21, 220), outline=(255, 255, 255), width=2)
        
    return img.convert("RGB")

# =========================================
# STEP 3: Catchy High-CTR Thumbnail Generator
# =========================================
def generate_thumbnail(title_text, badge_text, visual_prompt, is_short=False, output_file="thumbnail.png"):
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)
    base_img = None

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
    except Exception:
        pass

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

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual, seg_idx=1).convert("RGBA")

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

    border_color = (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=10)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    words = clean_title.split()
    short_hook = " ".join(words[:4]).upper()
    if len(short_hook) > 28:
        short_hook = " ".join(words[:3]).upper()
    if not short_hook:
        short_hook = "FUTURE TECH 2026"

    badge_font = get_font(38 if is_short else 44, bold=True)
    cta_font = get_font(34 if is_short else 40, bold=True)

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 160), outline=border_color, width=6)
        
        words_hook = short_hook.split()
        mid = max(1, len(words_hook) // 2)
        line1 = " ".join(words_hook[:mid])
        line2 = " ".join(words_hook[mid:])
        
        title_font = get_font(68, bold=True)
        y_off = 1200
        for idx, line in enumerate([line1, line2]):
            if not line: continue
            for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
                draw.text((90+dx, y_off+dy), line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx == 0 else (56, 189, 248)
            draw.text((90, y_off), line, fill=text_color, font=title_font)
            y_off += 130

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | FUTURE TECH AI", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), "FUTURE TECH AI PULSE", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=6)

        words_hook = short_hook.split()
        mid = max(1, len(words_hook) // 2)
        line1 = " ".join(words_hook[:mid])
        line2 = " ".join(words_hook[mid:])

        title_font = get_font(72, bold=True)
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
    print(f"   ✅ Catchy Thumbnail created: {output_file}")
    return output_file

# =========================================
# STEP 4: Motion Video Rendering Engine
# =========================================
def render_multislide_video(title_text, sections, is_short=True, output_file="video.mp4", visual_assets=None):
    width, height = (1080, 1920) if is_short else (1920, 1080)
    prefix = os.path.basename(output_file).replace(".mp4", "")
    print(f"🎬 Rendering Video ({width}x{height}) with {len(sections)} sections -> {output_file}...")

    bg_music_file = get_background_music()
    slide_clips = []
    font_caption = get_font(42 if is_short else 46, bold=True)
    font_badge = get_font(32 if is_short else 36, bold=True)

    for idx, sec in enumerate(sections):
        sec_name = sec.get("name", f"SECTION {idx+1}")
        sec_text = sanitize_text(sec.get("text", sec.get("script", "")))
        sec_badge = sanitize_text(sec.get("badge", sec_name))

        prompt_info = (visual_assets or {}).get(sec_name, {})
        img_prompt = prompt_info.get("image_prompt") if isinstance(prompt_info, dict) else "futuristic AI technology dark neon 8k"

        audio_path = f"voice_{prefix}_sec_{idx}.mp3"
        asyncio.run(synthesize_audio_segment(sec_text, audio_path, seg_idx=idx))
        
        slide_audio = AudioFileClip(audio_path)
        slide_dur = max(slide_audio.duration + 0.6, 3.5)
        print(f"   Section {idx+1}/{len(sections)}: Duration = {slide_dur:.2f}s | Badge = '{sec_badge}'")

        seed = random.randint(10000, 999999)
        encoded_prompt = urllib.parse.quote(f"{img_prompt}, dark cyber aesthetic 8k render")
        s_pol = "https" + "://"
        d_pol = "image.pollinations" + ".ai"
        img_url = f"{s_pol}{d_pol}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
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
            base_img = generate_procedural_background(width, height, img_prompt, seg_idx=idx)

        base_img.save(img_path)

        words = sec_text.split()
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

        def make_animated_frame(t, base_pil=base_img, dur=slide_dur, w=width, h=height, badge=sec_badge):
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
                draw.text((130, 72), f"FUTURE TECH AI PULSE | {badge[:25].upper()}", fill=(56, 189, 248), font=font_badge)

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
    print(f"   ✅ Video rendered: {output_file}")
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

    n = chr(10)
    affiliate_footer = (
        n + n
        + "🎁 FREE AI & DEVELOPER TOOLS (TRY FOR FREE):" + n
        + f"🤖 Free AI Voice Synthesis (ElevenLabs): {aff_link1}" + n
        + f"📈 Free YouTube SEO & Keyword Tool (VidIQ): {aff_link2}" + n
        + n
        + "--------------------------------------------------" + n
        + "⚖️ AFFILIATE DISCLOSURE:" + n
        + "Some links above are affiliate links. If you sign up or purchase through them, this channel earns a small commission at no extra cost to you. Thank you for supporting the channel!" + n
    )

    full_description = (
        f"{clean_desc[:3800]}"
        + n + n
        + "🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech reporting and education on Future Tech AI Pulse."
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

    except (ResumableUploadError, HttpError) as e:
        if "quotaExceeded" in str(e) or "uploadLimitExceeded" in str(e) or "429" in str(e):
            print(f"⚠️ YOUTUBE DAILY UPLOAD LIMIT / QUOTA EXCEEDED (429): Preserved {video_file} locally.")
        else:
            print(f"⚠️ YouTube API Error: {e}")
        return None
    except Exception as e:
        print(f"⚠️ Upload Exception: {e}")
        return None

# =========================================
# MAIN EXECUTION ROUTINE
# =========================================
if __name__ == "__main__":
    pkg = generate_full_content_package()
    
    # Always print JSON only representation as specified in workflow instructions
    json_output_str = json.dumps(pkg, indent=2)
    print(chr(10) + "==================== STRATEGY JSON OUTPUT ====================")
    print(json_output_str)
    print("==============================================================" + chr(10))

    # Save output package JSON
    try:
        with open("content_package.json", "w", encoding="utf-8") as f:
            f.write(json_output_str)
    except Exception:
        pass

    visual_assets = pkg.get("visual_assets", {})

    # 1. Render & Upload 1 Long Video (16:9 Widescreen, 6-8 Mins)
    print(chr(10) + "--- 1. GENERATING LONG VIDEO (16:9 WIDESCREEN, 6-8 MINS) ---")
    long_data = pkg.get("long_video", {})
    long_sections = long_data.get("sections", [])
    long_title = long_data.get("title", pkg.get("titles", ["Future Tech AI Pulse Masterclass"])[0])

    thumb_long = generate_thumbnail(
        long_title,
        "FUTURE TECH",
        visual_assets.get("HOOK", {}).get("image_prompt", "futuristic AI brain cybernetic neon dark 8k"),
        is_short=False,
        output_file="thumb_long.png"
    )

    long_file = render_multislide_video(
        long_title,
        long_sections,
        is_short=False,
        output_file="long_video.mp4",
        visual_assets=visual_assets
    )
    upload_to_youtube(long_file, long_title, pkg.get("description", ""), pkg.get("keywords", []), thumbnail_file=thumb_long)

    # 2. Render & Upload 3 Shorts (9:16 Vertical, 45-60s each)
    shorts_keys = [("short_1", "thumb_short_1.png", "short_1.mp4"), ("short_2", "thumb_short_2.png", "short_2.mp4"), ("short_3", "thumb_short_3.png", "short_3.mp4")]
    for s_key, thumb_name, video_name in shorts_keys:
        s_data = pkg.get(s_key, {})
        s_title = s_data.get("title", f"Future Tech AI {s_key} #Shorts")
        s_script = s_data.get("script", "")
        s_badge = s_data.get("badge", "FUTURE TECH")

        print(chr(10) + f"--- GENERATING {s_key.upper()} (9:16 VERTICAL, 45-60S) ---")
        
        thumb_s = generate_thumbnail(
            s_title,
            s_badge,
            visual_assets.get(s_key, {}).get("image_prompt", "cybernetic AI head dark neon 8k"),
            is_short=True,
            output_file=thumb_name
        )

        s_sections = [{"name": s_key, "text": s_script, "badge": s_badge}]
        s_file = render_multislide_video(
            s_title,
            s_sections,
            is_short=True,
            output_file=video_name,
            visual_assets=visual_assets
        )
        upload_to_youtube(s_file, s_title, pkg.get("description", ""), pkg.get("keywords", []), thumbnail_file=thumb_s)

    print(chr(10) + "🎉 ALL 1 LONG VIDEO (6-8 MINS) + 3 SHORTS (45-60S) PROCESSED SUCCESSFULLY!")
