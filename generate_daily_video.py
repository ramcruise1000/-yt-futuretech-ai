# ==============================================================================
# GENERATE DAILY VIDEO PIPELINE - 5 UNIQUE 3.5-MIN MASTERCLASS VIDEOS DAILY
# ==============================================================================
import datetime as dt
import json
import math
import os
import random
import re
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

import imageio
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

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
    import edge_tts
    import asyncio
except ImportError:
    edge_tts = None

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
except ImportError:
    build = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

CONTENT_FORMATS: list[dict[str, str]] = [
    {
        "key": "news_impact_filter",
        "name": "News-to-Impact Filter",
        "focus": "Break down a timely AI release or update into: what changed, who benefits, and what to ignore.",
        "accent": "#38BDF8",
    },
    {
        "key": "failure_edge_cases",
        "name": "Real-World Failure & Edge-Case Showcase",
        "focus": "Highlight practical failure modes, latency traps, or edge cases in AI tools and how teams guard against them.",
        "accent": "#F87171",
    },
    {
        "key": "architecture_bridge",
        "name": "Architecture-to-Headline Bridge",
        "focus": "Explain how an underlying AI concept (embeddings, RAG, context windows, evaluation, or agent loops) shapes real outcomes.",
        "accent": "#34D399",
    },
    {
        "key": "workflow_swap",
        "name": "Strategic AI Workflow Masterclass",
        "focus": "Contrast a manual workflow with a structured AI-assisted workflow, noting verification steps and limits.",
        "accent": "#FBBF24",
    },
    {
        "key": "signal_vs_noise",
        "name": "Signal vs. Noise Engineering Deep Dive",
        "focus": "Help builders and learners separate durable engineering practices from short-lived launch hype.",
        "accent": "#A78BFA",
    },
]

class VideoBeat(BaseModel):
    headline: str = Field(description="ALL CAPS 2-4 word punchy visual header (e.g., 'CHUNK BOUNDARIES MATTER')")
    subtext: str = Field(description="2-3 rich educational sentences (~35-45 words) explaining the step in detail")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    title: str = Field(description="YouTube video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    summary_description: str = Field(description="3-4 sentence educational description of the video")
    spoken_script: str = Field(description="Full spoken narration script (~3.5 minutes, 380-480 words total across all beats)")
    beats: list[VideoBeat] = Field(min_length=10, max_length=12)

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf" if bold else "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in font_paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def build_viral_tags(topic: str = "AI News", default_tags: list[str] = None) -> list[str]:
    if default_tags is None:
        default_tags = ["AI", "TechNews", "ArtificialIntelligence", "FutureTech"]
    base_tags = ["AI", "Artificial Intelligence", "Tech News", "FutureTech", "Machine Learning", "Shorts"]
    raw = [sanitize_text(t) for t in default_tags] + [sanitize_text(topic)[:30]] + base_tags
    unique_tags = []
    for tag in raw:
        if tag and tag.lower() not in [ut.lower() for ut in unique_tags]:
            unique_tags.append(tag)
    return unique_tags[:15]

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current: list[str] = []

    for word in words:
        test_line = " ".join(current + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current.append(word)
        else:
            if current:
                lines.append(" ".join(current))
            current = [word]

    if current:
        lines.append(" ".join(current))
    return lines

def load_history(history_path: Path) -> list[dict[str, Any]]:
    if not history_path.exists():
        return []
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Systems (Full Masterclass) | FutureTech AI Pulse",
            "How splitting technical documents mid-rule severely degrades vector retrieval accuracy and how engineering teams optimize chunking strategies.",
            "Welcome to FutureTech AI Pulse. In this comprehensive 3.5-minute masterclass lesson, we are breaking down why document chunking is the single most critical factor in Retrieval-Augmented Generation systems. Most developers focus on model selection or prompt engineering, but retrieval-augmented generation only works as well as the underlying context chunks it retrieves. When text splitters split a complex policy, code function, or legal contract mid-sentence, key semantic relationships are severed. High-dimensional vector embeddings generated from fragmented text lose critical context. When a user queries the system, cosine similarity scores may pull incomplete passages, leading directly to model hallucination or incomplete answers. To fix chunk boundaries, modern engineering teams implement semantic header-aware splitters, sentence-aligned parent-child indexing, and dynamic context windows. By evaluating chunk retrieval against actual test questions and inspecting retrieved passages before feed-forward generation, you ensure factual grounding and high accuracy. Subscribe to FutureTech AI Pulse for daily practical AI engineering breakdowns.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence severs critical semantic context before retrieval."),
                ("RETRIEVAL SETS CEILING", "Incomplete context chunks limit model reasoning regardless of parameter scale."),
                ("EMBEDDINGS & VECTOR SPACE", "High-dimensional vectors map chunk meaning into mathematical coordinate space."),
                ("PARENT-CHILD INDEXING", "Link granular search chunks to full parent document context dynamically."),
                ("HEADER-AWARE SPLITTING", "Preserve document structure and section hierarchy during document ingestion."),
                ("INSPECT RETRIEVED PASSAGES", "Verify exact retrieved context entering the prompt prior to generation."),
                ("EVALUATE RETRIEVAL LATENCY", "Balance chunk size against search latency and embedding model cost."),
                ("PREVENT HALLUCINATIONS", "Grounded retrieval forces models to cite verified sources or abstain."),
                ("SEMANTIC SEARCH OPTIMIZATION", "Combine dense vector embeddings with sparse keyword search for best recall."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily practical AI engineering masterclasses and tutorials."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Deploying AI Tools (Full Masterclass) | FutureTech AI Pulse",
            "Practical evaluation frameworks for latency, rate limits, and data handling when testing new AI models in production.",
            "Welcome to FutureTech AI Pulse. Today we are exploring a rigorous engineering checklist for evaluating new artificial intelligence releases before integrating them into production systems. Every week brings new model announcements accompanied by impressive benchmark charts and marketing demos. However, production readiness requires evaluating real-world edge cases. First, test candidate models against messy, uncurated input data, measuring true p99 latency and token throughput under concurrent user load. Second, evaluate rate limits, context window pricing tiers, and API retry policies to ensure cost sustainability at scale. Third, inspect data retention policies and privacy guarantees to verify user data is not retained for model training. Conducting these systematic checks protects your infrastructure from unexpected outages and cost spikes. Subscribe to FutureTech AI Pulse for daily grounded technical analysis.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Evaluate models against messy, uncurated edge-case inputs."),
                ("MEASURE P99 LATENCY", "Benchmark token throughput and response speed under concurrent load."),
                ("API PRICING TIERS", "Calculate context window costs and token consumption at scale."),
                ("RATE LIMIT GUARANTEES", "Verify API concurrency limits and automated exponential backoff."),
                ("DATA PRIVACY CHECKS", "Inspect data retention rules and confirm enterprise privacy compliance."),
                ("SANDBOXED EXECUTION", "Isolate automated tool execution inside secure containerized environments."),
                ("EVALUATION SUITES", "Build automated test suites to catch regression across model updates."),
                ("FALLBACK MODEL ROUTING", "Implement secondary LLM routing when primary endpoints experience latency."),
                ("COST CONTROLS & QUOTAS", "Set hard budget caps and monitoring alerts on model API keys."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption frameworks for developers and builders."),
            ],
        ),
    ]
    topic_key, title, desc, script, raw_beats = base_topics[slot_index % len(base_topics)]
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "title": title,
        "summary_description": desc,
        "spoken_script": script,
        "beats": [{"headline": h, "subtext": s} for h, s in raw_beats],
    }

def generate_unique_spec_with_gemini(
    client: genai.Client,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a comprehensive 3.5-minute long-form educational video for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- Spoken script MUST be a comprehensive, long-form educational breakdown taking 3.0 to 3.8 minutes to read aloud (~420-500 words total across the full script).\n"
        "- Provide 10 to 12 detailed visual beats (each beat covering 35-45 words of subtext narration).\n"
        "- Title MUST end with ' (Full Masterclass) | FutureTech AI Pulse'."
    )
    
    gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-1.5-pro"]
    for g_model in gemini_models:
        try:
            response = client.models.generate_content(
                model=g_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=GeneratedVideoSpec,
                    temperature=0.7,
                ),
            )
            parsed = GeneratedVideoSpec.model_validate_json(response.text or "{}")
            data = parsed.model_dump()
            data["format_key"] = fmt["key"]
            data["format_name"] = fmt["name"]
            data["accent"] = fmt["accent"]
            return data
        except Exception as e:
            print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' note: {e}")

    raise RuntimeError("All Gemini model API attempts failed.")

def prepare_speech_text(text: str) -> str:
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

def generate_voiceover_mp3(script_text: str, audio_path: Path, slot_index: int = 0, lang: str = "en") -> None:
    speech_text = prepare_speech_text(script_text)
    
    neural_voices = [
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural",
        "en-US-AriaNeural"
    ]

    if edge_tts and asyncio:
        for attempt in range(len(neural_voices)):
            try:
                voice_to_use = neural_voices[(slot_index + attempt) % len(neural_voices)]
                communicate = edge_tts.Communicate(speech_text, voice_to_use, rate="+2%", pitch="-1Hz")
                asyncio.run(communicate.save(str(audio_path)))
                if audio_path.exists() and audio_path.stat().st_size > 1000:
                    return
            except Exception:
                time.sleep(0.5)

    if gTTS:
        try:
            tts = gTTS(text=script_text, lang=lang)
            tts.save(str(audio_path))
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ gTTS fallback note: {e}")

    if audio_path.exists() and audio_path.stat().st_size > 100:
        return
    raise RuntimeError("Failed to synthesize voiceover audio.")

def get_audio_duration_seconds(audio_path: Path) -> float:
    try:
        from moviepy.editor import AudioFileClip
        clip = AudioFileClip(str(audio_path))
        dur = clip.duration
        clip.close()
        return float(dur)
    except Exception:
        pass

    try:
        if audio_path.exists():
            return max(float(audio_path.stat().st_size) / 4000.0, 180.0)
    except Exception:
        pass
    return 180.0

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str = "", output_file: str = "thumbnail.png") -> str:
    width, height = 1280, 720
    print(f"🎨 Generating High-CTR Catchy Widescreen Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None

    # Source 1: Pollinations AI Generation
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception:
        pass

    # Source 2: Unsplash Tech Stock Photo Fallback
    if base_img is None:
        stock_tech_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
            "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        ]
        photo_url = f"{stock_tech_photos[seed % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    # Source 3: Procedural High-Contrast Radial Canvas
    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
        b_draw = ImageDraw.Draw(base_img)
        colors = [(236, 72, 153, 110), (56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 110)]
        for i in range(16):
            x0 = random.randint(0, width)
            y0 = random.randint(0, height)
            b_draw.ellipse([x0-250, y0-250, x0+250, y0+250], fill=colors[i % len(colors)])

    # Apply Translucent Overlay for High Readability
    gradient = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
    g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))

    base_img = Image.alpha_composite(base_img, gradient)
    draw = ImageDraw.Draw(base_img)

    # Outer Neon Glowing Frame
    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=8)

    badge_font = load_font(38, bold=True)
    title_font = load_font(62, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    # Widescreen 16:9 Thumbnail Design
    draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
    draw.text((90, 75), f"🔥 {clean_badge[:22]}", fill=(255, 255, 255), font=badge_font)

    right_badge_text = "🎓 MASTERCLASS LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
    draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
    draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

    # Translucent Glass Box for Hook Text
    draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 130), outline=border_color, width=5)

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
    for idx, line in enumerate(lines[:5]):
        safe_line = sanitize_text(line)
        for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
            draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
        text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
        draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
        y_off += 85

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Widescreen Thumbnail created: {output_file}")
    return output_file

def render_frame(
    width: int,
    height: int,
    format_name: str,
    headline: str,
    subtext: str,
    accent_hex: str,
    step_num: int,
    total_steps: int,
    disclosure: str,
    progress: float,
    is_last_beat: bool = False,
    beat_idx: int = 0,
) -> Image.Image:
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)

    # Curated High-Res AI Stock Photo Pool for Widescreen Slides
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1518770660439-4636190af475",
        "https://images.unsplash.com/photo-1504384308090-c894fdcc538d",
    ]
    
    photo_url = f"{stock_tech_photos[beat_idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
    base_img = None
    try:
        res = requests.get(photo_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("beat_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        base_img = Image.new("RGB", (width, height), bg_color)

    # Overlay translucent dark background for high text readability
    overlay = Image.new("RGBA", (width, height), (10, 15, 30, 170))
    img = Image.alpha_composite(base_img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    title_font = load_font(52, bold=True)
    body_font = load_font(34, bold=False)
    tag_font = load_font(26, bold=True)
    small_font = load_font(22, bold=False)

    # Top Header Badge
    draw.rounded_rectangle([100, 50, width - 100, 130], radius=14, fill=card_bg, outline=accent_hex, width=3)
    draw.text((130, 72), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 130 - (s_bbox[2] - s_bbox[0]), 72), step_label, fill=accent_hex, font=tag_font)

    # Center Glass Content Container
    card_top = 180
    card_bottom = height - 160
    draw.rounded_rectangle([100, card_top, width - 100, card_bottom], radius=24, fill=(15, 23, 42, 210), outline=accent_hex, width=4)
    draw.rectangle([(140, card_top + 40), (240, card_top + 52)], fill=accent_hex)

    y = card_top + 80
    for line in wrap_text(draw, headline, title_font, width - 280):
        draw.text((140, y), line, fill="#FFFFFF", font=title_font)
        y += 65

    y += 25
    for line in wrap_text(draw, subtext, body_font, width - 280):
        draw.text((140, y), line, fill="#CBD5E1", font=body_font)
        y += 48

    # Dynamic Progress Bar
    bar_x0, bar_x1 = 140, width - 140
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    # Subscribe Call-to-Action Banner ONLY on the Final End-Screen Beat
    if is_last_beat:
        cta_top = height - 140
        draw.rounded_rectangle([100, cta_top, width - 100, cta_top + 80], radius=16, fill=(56, 189, 248), outline=(255, 255, 255), width=3)
        cta_font = load_font(32, bold=True)
        draw.text((180, cta_top + 22), "👉 SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY LESSONS!", fill=(15, 23, 42), font=cta_font)

    # AI Content Disclaimer Footer
    d_y = height - 100
    for line in wrap_text(draw, disclosure, small_font, width - 200):
        draw.text((100, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float) -> None:
    width, height, fps = 1920, 1080, 24
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8, macro_block_size=None)
    try:
        for b_idx, beat in enumerate(beats):
            is_last = (b_idx == len(beats) - 1)
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec["format_name"],
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec["accent"],
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=(f_idx + 1) / frames_per_beat,
                    is_last_beat=is_last,
                    beat_idx=b_idx
                )
                writer.append_data(np.array(frame.convert("RGB")))
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        try:
            import imageio_ffmpeg
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_bin = None

    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary not found on system PATH or imageio_ffmpeg package.")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(silent_video_path),
        "-i",
        str(audio_path),
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(final_mp4_path),
    ]
    subprocess.run(cmd, check=True)

def get_youtube_client() -> Any | None:
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if not (client_id and client_secret and refresh_token) or not build:
        print("⚠️ YouTube OAuth environment variables missing. Skipping live upload step.")
        return None

    try:
        clean_token_uri = "https://oauth2.googleapis.com/token".strip("<>")
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=clean_token_uri,
            client_id=client_id,
            client_secret=client_secret,
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        print(f"⚠️ YouTube OAuth client error: {e}")
        return None

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, thumbnail_path: Path = None) -> str:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    full_description = f"{description[:3800]}{affiliate_footer}"

    body = {
        "snippet": {
            "title": title[:100],
            "description": full_description,
            "tags": build_viral_tags(title, ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Masterclass"]),
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and Path(thumbnail_path).exists():
        try:
            print(f"   🖼️ Setting custom thumbnail for Video ID {video_id}...")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            ).execute()
            print("   ✅ Custom thumbnail uploaded successfully!")
        except Exception as e:
            print(f"   ⚠️ Could not set thumbnail ({e}). Ensure channel is phone-verified.")

    return video_id

def main() -> None:
    repo_root = Path(__file__).resolve().parent
    state_dir = repo_root / ".github" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    history_path = state_dir / "video_history.json"

    now_utc = dt.datetime.now(dt.timezone.utc)
    run_id = now_utc.strftime("%Y-%m-%d_%H%M%S")
    batch_dir = repo_root / "outputs" / run_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    history = load_history(history_path)
    used_keys = {str(item.get("topic_key", "")) for item in history if item.get("topic_key")}
    recent_topics = [str(item.get("title", "")) for item in history if item.get("title")]

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini_client = genai.Client(api_key=gemini_key) if (gemini_key and genai) else None

    privacy_status = os.environ.get("YOUTUBE_PRIVACY_STATUS", "public").strip().lower()
    if privacy_status not in {"private", "unlisted", "public"}:
        privacy_status = "public"

    youtube_client = get_youtube_client()
    disclosure = "Synthetic visuals and AI voiceover/scripting used for educational explanation; no guaranteed outcomes."

    manifest: list[dict[str, Any]] = []

    for idx, fmt in enumerate(CONTENT_FORMATS):
        if gemini_client is not None:
            try:
                spec = generate_unique_spec_with_gemini(
                    client=gemini_client,
                    slot_index=idx,
                    fmt=fmt,
                    recent_topics=recent_topics,
                    run_id=run_id,
                )
            except Exception as exc:
                print(f"[Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        audio_path = slot_dir / "voiceover.mp3"
        generate_voiceover_mp3(spec["spoken_script"], audio_path, slot_index=idx)
        duration = get_audio_duration_seconds(audio_path)

        silent_path = slot_dir / "silent.mp4"
        render_silent_video(spec, silent_path, disclosure, duration)

        final_mp4_path = slot_dir / "video.mp4"
        mux_voiceover_into_mp4(silent_path, audio_path, final_mp4_path)

        thumb_path = slot_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=spec["title"],
            badge_text=fmt["name"],
            visual_prompt=spec.get("summary_description", ""),
            output_file=str(thumb_path)
        )

        video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5] Uploading '{spec['title']}' to YouTube ({privacy_status})...")
                video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=final_mp4_path,
                    title=spec["title"],
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5] SUCCESS! Live at https://youtu.be/{video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "title": spec["title"],
            "format_key": fmt["key"],
            "video_path": str(final_mp4_path),
            "youtube_id": video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(spec["title"])
        used_keys.add(spec["topic_key"])
        history.append(entry)

    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n✅ All 5 daily videos processed successfully! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()
