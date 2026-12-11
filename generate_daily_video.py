import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import imageio
import numpy as np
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

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from gtts import gTTS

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
        "name": "60-Second Workflow Swap",
        "focus": "Contrast a manual workflow with a structured AI-assisted workflow, noting verification steps and limits.",
        "accent": "#FBBF24",
    },
    {
        "key": "signal_vs_noise",
        "name": "Signal vs. Noise Check",
        "focus": "Help builders and learners separate durable engineering practices from short-lived launch hype.",
        "accent": "#A78BFA",
    },
]

class VideoBeat(BaseModel):
    headline: str = Field(description="Short punchy on-screen title, max 6 words")
    subtext: str = Field(description="Concise supporting takeaway, max 14 words")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="Catchy widescreen YouTube title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Punchy short title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    long_script: str = Field(description="3.5-minute spoken narration script for widescreen video (~420-500 words)")
    short_script: str = Field(description="50-second spoken narration script for vertical Short (~110-130 words)")
    long_beats: list[VideoBeat] = Field(min_length=8, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7)

_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    font = None
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size=size)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def build_viral_tags(topic_title: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech", "Machine Learning", "Software Engineering"]
    clean_words = re.findall(r'\b[A-Za-z]{3,}\b', topic_title)
    extra_tags = [w.capitalize() for w in clean_words if w.lower() not in {"the", "and", "for", "with", "this", "that", "pulse", "futuretech"}]
    if is_short:
        return list(dict.fromkeys(["Shorts", "AINews", "TechShorts"] + extra_tags + base_tags))[:15]
    return list(dict.fromkeys(extra_tags + ["Masterclass", "AIExplained", "TechNews"] + base_tags))[:15]

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        test = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]

def load_history(history_path: Path) -> list[dict[str, Any]]:
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "How splitting documents mid-rule hurts retrieval accuracy and how engineering teams fix chunk boundaries.",
            "Welcome to FutureTech AI Pulse. In this 3.5-minute masterclass, we analyze why chunking strategy is the single most critical factor in Retrieval-Augmented Generation architectures. Splitting a policy document or technical specification mid-sentence strips away crucial context before the model ever sees it. In production search systems, vector embeddings only calculate similarity based on the exact tokens in the chunk. When boundary splitting isolates a rule from its condition, retrieval returns partial facts, leading to hallucinated answers. To fix this, high-accuracy AI teams implement semantic boundary chunking, parent-document retrieval, and source citation verification. Follow FutureTech AI Pulse for practical AI engineering breakdowns.",
            "Why bad document chunking breaks RAG retrieval accuracy and how AI teams fix boundary splitting.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule strips context from retrieval."),
                ("VECTOR SEARCH LIMITS", "Embeddings only see isolated chunk tokens."),
                ("PARENT DOCUMENT RETRIEVAL", "Retrieve full context window for accuracy."),
                ("INSPECT RETRIEVED PASSAGES", "Verify source chunks before prompt construction."),
                ("ENFORCE GROUNDED ANSWERS", "Require citation or abstain on missing data."),
                ("SEMANTIC CHUNKING STRATEGY", "Split by headings and logical paragraphs."),
                ("EVALUATE RETRIEVAL LATENCY", "Balance chunk size with vector DB query speed."),
                ("PRODUCTION RAG TESTING", "Test edge cases with ambiguous user queries."),
                ("REDUCE HALLUCINATIONS", "Clean context prevents model extrapolation."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule strips context from retrieval."),
                ("PARENT DOCUMENT RETRIEVAL", "Retrieve full context window for accuracy."),
                ("INSPECT RETRIEVED PASSAGES", "Verify source chunks before prompt construction."),
                ("ENFORCE GROUNDED ANSWERS", "Require citation or abstain on missing data."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ]
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting New AI Tools #Shorts | FutureTech AI Pulse",
            "Practical evaluation checks for reliability, usage caps, and data privacy when testing new AI tools.",
            "New AI tools and model releases arrive every week with polished marketing demos. Before incorporating a tool into your production workflow, evaluate it on three core engineering pillars. First, measure latency and reliability on your messiest real-world edge cases rather than curated benchmark examples. Second, check API rate caps, scaling costs, and token limits. Third, review data retention settings to confirm your code and data remain private. Thorough evaluation prevents costly technical debt. Subscribe to FutureTech AI Pulse.",
            "3 practical engineering checks before adopting new AI tools in production workflows.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test new AI tools on messy edge cases."),
                ("1. MEASURE LATENCY & ACCURACY", "Benchmark real speed on complex inputs."),
                ("2. CHECK RATE CAPS & COST", "Calculate scaling costs and token quotas."),
                ("3. REVIEW DATA RETENTION", "Confirm privacy and non-training policies."),
                ("AVOID VENDOR LOCK-IN", "Build modular wrappers around model APIs."),
                ("MONITOR API FAILURE MODES", "Implement exponential retries and fallbacks."),
                ("VERIFY BENCHMARK CLAIMS", "Run independent evaluations on your data."),
                ("GOVERNANCE & COMPLIANCE", "Ensure security compliance before rollout."),
                ("START WITH SMALL PILOTS", "Validate output quality before full automation."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test new AI tools on messy edge cases."),
                ("1. MEASURE LATENCY", "Benchmark real speed on complex inputs."),
                ("2. CHECK RATE CAPS", "Calculate scaling costs and token quotas."),
                ("3. REVIEW DATA PRIVACY", "Confirm privacy and non-training policies."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ]
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "A clear architectural breakdown of how vector embeddings capture semantic meaning for search systems.",
            "Embeddings convert text, code, or unstructured media into high-dimensional numerical vectors so systems can measure semantic similarity. Instead of matching exact keyword strings, vector search connects related concepts across different phrasing. By calculating cosine distance between vectors in spatial embedding space, AI applications retrieve contextually relevant passages seamlessly. Pair vector search with hybrid keyword matching for dependable results. Follow FutureTech AI Pulse.",
            "How vector embeddings represent semantic meaning for search and retrieval.",
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related concepts across different phrasing."),
                ("COSINE DISTANCE METRICS", "Spatial proximity measures semantic overlap."),
                ("HYBRID SEARCH PIPELINES", "Combine vector search with keyword BM25."),
                ("DIMENSIONAL REDUCTION", "Optimize vector storage for low latency."),
                ("INDEXING VECTOR DBS", "HNSW indexing accelerates nearest neighbor search."),
                ("EMBEDDING MODEL SELECTION", "Match domain language with tailored models."),
                ("RE-RANKING RETRIEVALS", "Apply cross-encoders to refine top results."),
                ("PRODUCTION SCALING", "Shard vector databases for high query throughput."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related concepts across different phrasing."),
                ("HYBRID SEARCH PIPELINES", "Combine vector search with keyword BM25."),
                ("RE-RANKING RETRIEVALS", "Apply cross-encoders to refine top results."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ]
        )
    ]
    
    seed_offset = int(hashlib.md5(run_id.encode()).hexdigest(), 16) if 'hashlib' in globals() else 0
    idx = (seed_offset + slot_index) % len(base_topics)
    topic_key, long_title, short_title, desc, long_script, short_script, long_raw_beats, short_raw_beats = base_topics[idx]
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    
    long_beats = [{"headline": h, "subtext": s} for h, s in long_raw_beats]
    short_beats = [{"headline": h, "subtext": s} for h, s in short_raw_beats]
    
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": long_title,
        "short_title": short_title,
        "title": long_title,
        "summary_description": desc,
        "long_script": long_script,
        "short_script": short_script,
        "spoken_script": long_script,
        "long_beats": long_beats,
        "short_beats": short_beats,
        "beats": long_beats,
    }

def generate_unique_spec_with_gemini(
    client: Any,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a comprehensive dual video content package for @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- long_script MUST be a 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 7 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=GeneratedVideoSpec,
                        temperature=0.8,
                    ),
                )
                parsed = GeneratedVideoSpec.model_validate_json(response.text or "{}")
                data = parsed.model_dump()
                data["format_key"] = fmt["key"]
                data["format_name"] = fmt["name"]
                data["accent"] = fmt["accent"]
                data["title"] = data.get("long_title", "")
                data["spoken_script"] = data.get("long_script", "")
                data["beats"] = data.get("long_beats", [])
                return data
            except Exception as e:
                err_str = str(e)
                print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' attempt {attempt+1} note: {err_str[:120]}")
                time.sleep(2)

    raise RuntimeError("All Gemini API candidate models failed or unavailable.")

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
    
    voices = [
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural"
    ]
    voice = voices[slot_index % len(voices)]

    if edge_tts:
        try:
            async def run_edge():
                communicate = edge_tts.Communicate(speech_text, voice, rate="+2%", pitch="-1Hz")
                await communicate.save(str(audio_path))
            asyncio.run(run_edge())
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Edge TTS note ({voice}): {e}. Switching to gTTS fallback...")

    tts = gTTS(text=script_text.strip(), lang=lang, slow=False)
    tts.save(str(audio_path))

def get_audio_duration_seconds(audio_path: Path) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(audio_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return max(5.0, float(proc.stdout.strip()))
        except Exception:
            pass

    words = len(path_words_count(audio_path))
    return max(20.0, float(words) * 0.4)

def path_words_count(path: Path) -> list[str]:
    return path.stem.split("_")

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    img = Image.new("RGB", (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    
    accent_color = "#38BDF8" if is_short else "#FACC15"
    border_color = (56, 189, 248) if is_short else (250, 204, 21)
    
    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=border_color, width=8)
    
    badge_font = load_font(28 if is_short else 34, bold=True)
    title_font = load_font(52 if is_short else 60, bold=True)
    
    b_text = badge_text.upper()
    if is_short:
        draw.rounded_rectangle([60, 80, width - 60, 160], radius=16, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((90, 102), b_text[:35], fill="#FFFFFF", font=badge_font)
        
        card_top = 400
        card_bottom = height - 400
        draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=(30, 41, 59, 240), outline=border_color, width=4)
        
        y = card_top + 80
        clean_hook = sanitize_text(title_text).replace(" #Shorts", "").replace(" | FutureTech AI Pulse", "")
        for line in wrap_text(draw, clean_hook, title_font, width - 200):
            draw.text((100 + 3, y + 3), line, fill="#000000", font=title_font)
            draw.text((100, y), line, fill="#FACC15", font=title_font)
            y += 70
    else:
        draw.rounded_rectangle([60, 50, 600, 115], radius=12, fill=(250, 204, 21), outline=(255, 255, 255), width=3)
        draw.text((80, 68), b_text[:32], fill="#0F172A", font=badge_font)
        
        draw.rounded_rectangle([60, 140, width - 60, height - 80], radius=24, fill=(15, 23, 42, 230), outline=border_color, width=4)
        
        y = 200
        clean_hook = sanitize_text(title_text).replace(" (Full Masterclass)", "").replace(" | FutureTech AI Pulse", "")
        for line in wrap_text(draw, clean_hook, title_font, width - 200):
            draw.text((100 + 3, y + 3), line, fill="#000000", font=title_font)
            draw.text((100, y), line, fill="#FFFFFF", font=title_font)
            y += 76
            
    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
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
    is_short: bool = False,
) -> Image.Image:
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font = load_font(48 if is_short else 52, bold=True)
    body_font = load_font(32 if is_short else 36, bold=False)
    tag_font = load_font(24, bold=True)
    small_font = load_font(20, bold=False)

    if is_short:
        draw.rounded_rectangle([60, 120, width - 60, 190], radius=14, fill=card_bg, outline=accent_hex, width=3)
        draw.text((90, 142), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 90 - (s_bbox[2] - s_bbox[0]), 142), step_label, fill=accent_hex, font=tag_font)

        card_top = 380
        card_bottom = height - 400
        draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([100, card_top + 50, 180, card_top + 62], fill=accent_hex)

        y = card_top + 100
        for line in wrap_text(draw, headline, title_font, width - 200):
            draw.text((100, y), line, fill="#FFFFFF", font=title_font)
            y += 62

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 200):
            draw.text((100, y), line, fill="#CBD5E1", font=body_font)
            y += 46
    else:
        draw.rounded_rectangle([80, 80, width - 80, 150], radius=14, fill=card_bg, outline=accent_hex, width=3)
        draw.text((110, 102), f"FUTURETECH AI PULSE MASTERCLASS  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"STEP {step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 102), step_label, fill=accent_hex, font=tag_font)

        card_top = 220
        card_bottom = height - 200
        draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([130, card_top + 50, 250, card_top + 64], fill=accent_hex)

        y = card_top + 100
        for line in wrap_text(draw, headline, title_font, width - 260):
            draw.text((130, y), line, fill="#FFFFFF", font=title_font)
            y += 66

        y += 35
        for line in wrap_text(draw, subtext, body_font, width - 260):
            draw.text((130, y), line, fill="#CBD5E1", font=body_font)
            y += 48

    bar_x0, bar_x1 = (100, width - 100) if is_short else (130, width - 130)
    bar_y = (height - 350) if is_short else (height - 250)
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    d_y = height - 120 if is_short else height - 120
    for line in wrap_text(draw, disclosure, small_font, width - 160):
        draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

    return img

def render_silent_video(
    spec: dict[str, Any],
    silent_video_path: Path,
    disclosure: str,
    total_duration: float,
    is_short: bool = False,
) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or []
    if not beats:
        beats = [
            {"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without hype."},
            {"headline": "KEY ARCHITECTURE LESSONS", "subtext": "Core concepts and actionable insights."},
            {"headline": "SUBSCRIBE FOR MORE", "subtext": "Daily AI engineering masterclasses."}
        ]
        
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            h_text = beat.get("headline", "AI ENGINEERING")
            s_text = beat.get("subtext", "Practical takeaways for digital builders.")
            
            sample_frames = 5
            steps = max(1, frames_per_beat // sample_frames)
            for f_idx in range(frames_per_beat):
                if f_idx % steps == 0 or f_idx == frames_per_beat - 1:
                    frame = render_frame(
                        width=width,
                        height=height,
                        format_name=spec.get("format_name", "AI MASTERCLASS"),
                        headline=h_text,
                        subtext=s_text,
                        accent_hex=spec.get("accent", "#38BDF8"),
                        step_num=b_idx + 1,
                        total_steps=len(beats),
                        disclosure=disclosure,
                        progress=(f_idx + 1) / frames_per_beat,
                        is_short=is_short,
                    )
                    cached_arr = np.array(frame.convert("RGB"))
                writer.append_data(cached_arr)
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        try:
            import imageio_ffmpeg
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_bin = "ffmpeg"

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
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    
    if client_id and client_secret and refresh_token:
        try:
            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=[YOUTUBE_UPLOAD_SCOPE],
            )
            creds.refresh(Request())
            print("   ✅ YouTube OAuth client authenticated successfully via Client ID & Refresh Token!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube OAuth initialization failed ({e})")

    client_secrets_raw = os.environ.get("YT_CLIENT_SECRETS_JSON", "").strip()
    token_raw = os.environ.get("YT_TOKEN_JSON", "").strip()
    if client_secrets_raw and token_raw:
        try:
            client_secrets = json.loads(client_secrets_raw)
            token_data = json.loads(token_raw)
            installed = client_secrets.get("installed") or client_secrets.get("web") or {}

            creds = Credentials(
                token=token_data.get("token"),
                refresh_token=token_data.get("refresh_token"),
                token_uri=token_data.get("token_uri") or installed.get("token_uri") or "https://oauth2.googleapis.com/token",
                client_id=token_data.get("client_id") or installed.get("client_id"),
                client_secret=token_data.get("client_secret") or installed.get("client_secret"),
                scopes=[YOUTUBE_UPLOAD_SCOPE],
            )
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube JSON credentials initialization failed ({e})")

    print("   ⚠️ YouTube OAuth credentials missing or invalid in environment. Skipping live upload.")
    return None

def upload_to_youtube(
    youtube: Any,
    video_path: Path,
    title: str,
    description: str,
    privacy_status: str,
    is_short: bool = False,
    thumbnail_path: Path | None = None
) -> str:
    affiliate_footer = (
        "\n\n🎁 RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ YouTube Growth Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. This channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visual graphics generated for automated tech news reporting and education."
    tags = build_viral_tags(title, is_short=is_short)

    body = {
        "snippet": {
            "title": title[:95],
            "description": full_description,
            "tags": tags,
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    
    import socket
    socket.setdefaulttimeout(30)
    
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    
    response = None
    max_retries = 5
    retries = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")
            retries = 0
        except Exception as exc:
            retries += 1
            print(f"   ⚠️ Upload chunk retry {retries}/{max_retries} ({exc})...")
            if retries >= max_retries:
                raise RuntimeError(f"YouTube upload failed after {max_retries} retries: {exc}")
            time.sleep(5)

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and os.path.exists(thumbnail_path):
        try:
            print(f"   🖼️ Setting custom thumbnail for Video ID {video_id}...")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            ).execute()
            print("   ✅ Custom thumbnail published successfully!")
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

    print("======================================================================")
    print("🚀 STARTING DAILY 5-SLOT DUAL VIDEO AUTOMATION (5 LONGS + 5 SHORTS)")
    print("======================================================================")

    for idx, fmt in enumerate(CONTENT_FORMATS):
        print(f"\n----------------------------------------------------------------------")
        print(f"🎬 SLOT #{idx + 1}/5: {fmt['name']} ({fmt['focus']})")
        print(f"----------------------------------------------------------------------")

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
                print(f"   [Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script_text = spec.get("long_script", spec.get("spoken_script", ""))
        long_title_text = spec.get("long_title", spec.get("title", f"AI Masterclass Slot #{idx+1} | FutureTech AI Pulse"))
        long_audio_path = long_dir / "voiceover.mp3"
        generate_voiceover_mp3(long_script_text, long_audio_path, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio_path)

        long_silent_path = long_dir / "silent.mp4"
        render_silent_video(spec, long_silent_path, disclosure, long_duration, is_short=False)

        long_final_mp4 = long_dir / "video.mp4"
        mux_voiceover_into_mp4(long_silent_path, long_audio_path, long_final_mp4)

        thumb_long_path = long_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=long_title_text,
            badge_text=f"{fmt['name']} MASTERCLASS",
            visual_prompt=fmt["focus"],
            is_short=False,
            output_file=str(thumb_long_path)
        )

        long_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 LONG] Uploading '{long_title_text}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=long_title_text,
                    description=spec.get("summary_description", "Educational AI engineering masterclass."),
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script_text = spec.get("short_script", spec.get("spoken_script", ""))
        short_title_text = spec.get("short_title", f"{long_title_text[:60]} #Shorts | FutureTech AI Pulse")
        short_audio_path = short_dir / "voiceover.mp3"
        generate_voiceover_mp3(short_script_text, short_audio_path, slot_index=idx)
        short_duration = min(58.0, get_audio_duration_seconds(short_audio_path))

        short_silent_path = short_dir / "silent.mp4"
        render_silent_video(spec, short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = short_dir / "video.mp4"
        mux_voiceover_into_mp4(short_silent_path, short_audio_path, short_final_mp4)

        thumb_short_path = short_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=short_title_text,
            badge_text=f"{fmt['name']} SHORT",
            visual_prompt=fmt["focus"],
            is_short=True,
            output_file=str(thumb_short_path)
        )

        short_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 SHORT] Uploading '{short_title_text}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=short_title_text,
                    description=spec.get("summary_description", "Quick AI engineering update."),
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec.get("topic_key", f"topic_{idx}"),
            "long_title": long_title_text,
            "short_title": short_title_text,
            "format_key": fmt["key"],
            "long_video_id": long_video_id,
            "short_video_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
        used_keys.add(spec.get("topic_key", ""))
        history.append(entry)

    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n🎉 ALL 10 DAILY VIDEOS (5 LONGS + 5 SHORTS) PROCESSED SUCCESSFULLY! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()
