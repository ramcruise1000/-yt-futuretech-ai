import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import time
import hashlib
import random
import urllib.request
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

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None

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
    long_title: str = Field(description="YouTube widescreen title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube Shorts title ending with '#Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    long_script: str = Field(description="3.5-minute spoken narration script (~420-500 words total)")
    short_script: str = Field(description="50-second snappy spoken narration script (~110-130 words total)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7)

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

def load_font(size: int, bold: bool = False) -> Any:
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

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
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

def build_viral_tags(topic_or_title: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Software Engineering"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "Machine Learning", "Deep Learning", "AI Architecture", "Tutorial"])
    
    clean = re.sub(r'[^a-zA-Z0-9\s]', '', topic_or_title)
    words = [w for w in clean.split() if len(w) > 3 and w.lower() not in {"futuretech", "pulse", "full", "masterclass", "shorts"}]
    for w in words[:4]:
        if w not in base_tags:
            base_tags.append(w)
    return base_tags[:12]

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers",
            "How document splitting boundaries determine retrieval accuracy in production RAG systems.",
            "Retrieval-Augmented Generation systems fail most frequently at the document chunking boundary. When technical documentation, legal policies, or API references are split arbitrarily mid-sentence, key contextual qualifiers are detached from the primary rules. When a user queries the system, the vector database retrieves partial context that appears semantically relevant but lacks essential constraints. To solve this engineering bottleneck, teams implement semantic chunking based on header hierarchies, sentence boundary detection, and parent-child document retrieval techniques. Always inspect your retrieved context passages before feeding them into large language models.",
            "Retrieval-Augmented Generation fails when documents are chunked mid-sentence. Context boundaries determine retrieval accuracy. Implement semantic chunking by section headers to fix RAG context drops.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence drops critical rule context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even top-tier LLM reasoning."),
                ("SEMANTIC CHUNKING STRATEGY", "Parse documents by section headers and syntax trees."),
                ("PARENT CHILD RETRIEVAL", "Retrieve broad parent context for narrow search vectors."),
                ("INSPECT SOURCE PASSAGES", "Verify retrieved context quality before prompt injection."),
                ("BENCHMARK RETRIEVAL ACCURACY", "Test chunking strategies against real user query suites."),
                ("REQUIRE SOURCE CITATIONS", "Enforce strict citation rules to catch missing context."),
                ("EVALUATE CONTEXT DENSITY", "Remove duplicate boilerplate text from document indices."),
                ("REDUCE LLM HALLUCINATIONS", "Clean context passages yield predictable factual outputs."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering systems without the hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("SEMANTIC CHUNKING FIX", "Split documents by headers and sections."),
                ("INSPECT SOURCE PASSAGES", "Verify context before prompt injection."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering breakdowns."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting Any New AI Tool",
            "Practical validation framework for testing reliability, pricing caps, and data privacy in new AI tools.",
            "New AI model releases and developer tools arrive every week with polished video demos. Before embedding a third-party AI tool into your core infrastructure, test it on messy real-world inputs rather than curated demo datasets. First, benchmark end-to-end response latency under concurrent load and measure error rates on edge-case queries. Second, analyze rate-limit tier thresholds and token costs to project scaling expenses accurately. Third, verify data retention policies to ensure proprietary enterprise data is not retained or used for model retraining. Rigorous pre-deployment evaluation prevents expensive architectural rework.",
            "Never adopt a new AI tool based on marketing demos alone. Evaluate edge-case accuracy, measure token pricing at scale, and verify data privacy policies before enterprise integration.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on messy real-world inputs."),
                ("1. MEASURE LATENCY & ERRORS", "Benchmark speed and accuracy under real load."),
                ("2. AUDIT SCALING COSTS", "Calculate token pricing and rate limit caps early."),
                ("3. VERIFY DATA RETENTION", "Confirm privacy settings and zero-data retention."),
                ("TEST HARD EDGE CASES", "Push models past benchmark highlight reels."),
                ("CHECK API CONFIDENCE SCORES", "Filter low-confidence responses automatically."),
                ("BUILD TOOL FALLBACKS", "Maintain redundant API routes for model downtime."),
                ("MONITOR ACCURACY DRIFT", "Track model output stability over time."),
                ("CONTROL OPERATIONAL COSTS", "Set automated usage alerts on token consumption."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption strategies for builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on your real edge cases."),
                ("1. LATENCY & ACCURACY", "Measure speed and error rates on tough inputs."),
                ("2. COST & RATE LIMITS", "Audit token pricing and scaling tiers early."),
                ("3. PRIVACY & RETENTION", "Confirm data retention and security terms."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power Semantic Search",
            "Understanding vector representation, similarity metrics, and hybrid search in modern vector databases.",
            "Vector embeddings transform unstructured text, code, and visual media into dense numerical vectors within high-dimensional vector spaces. Unlike traditional keyword matching engines that rely on exact phrase occurrences, semantic search measures distance metrics like cosine similarity or dot product to connect conceptual meaning across diverse phrasing. However, relying purely on dense vector retrieval can miss exact keyword matches like product SKU codes or technical serial numbers. Enterprise search systems combine dense vector search with sparse keyword search using Reciprocal Rank Fusion algorithms for optimal precision.",
            "Vector embeddings turn text into numerical points in vector space. Semantic search compares meaning rather than exact keywords. Combine vector search with keyword search for peak retrieval.",
            [
                ("MEANING AS NUMERICAL VECTORS", "High-dimensional vectors capture semantic concepts."),
                ("CONCEPTS OVER KEYWORDS", "Connect related ideas across different phrasing."),
                ("COSINE SIMILARITY METRICS", "Measure vector angles to determine conceptual distance."),
                ("HYBRID SEARCH ARCHITECTURE", "Combine dense vector search with sparse BM25 search."),
                ("RECIPROCAL RANK FUSION", "Merge search rankings for maximum recall accuracy."),
                ("INDEX SCALING STRATEGIES", "Use HNSW indexing for rapid million-vector retrieval."),
                ("DIMENSIONALITY REDUCTION", "Optimize vector storage size without losing precision."),
                ("FILTER BY METADATA", "Apply structured filters before vector similarity runs."),
                ("EVALUATE SEARCH RECALL", "Benchmark top-k retrieval performance continuously."),
                ("@FUTURETECHAI PULSE", "Core AI architecture concepts made clear."),
            ],
            [
                ("MEANING AS VECTORS", "Numerical vectors capture semantic meaning."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("HYBRID SEARCH POWER", "Combine vector search with keyword matching."),
                ("RECIPROCAL RANK FUSION", "Merge rankings for peak search accuracy."),
                ("@FUTURETECHAI PULSE", "Core AI architecture explained."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Outperforms Prompt Tricks",
            "How structured instructions, clean reference context, and explicit constraints control AI output quality.",
            "Long-term AI system reliability depends far more on context engineering than clever prompt phrasing. Context engineering focuses on curating the precise instructions, retrieved facts, user state, and output schema provided to the model during execution. Providing noisy prompt history or ambiguous constraints degrades reasoning accuracy and increases context window costs. Keep system instructions explicit, pass only validated source passages, and define strict output schemas like JSON Mode or Pydantic. Clean context contextually anchors LLM reasoning.",
            "Context engineering shapes what the LLM sees. Clear system instructions, curated source passages, and explicit output constraints beat secret prompt tricks every time.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees dictates output accuracy."),
                ("PRUNE CONTEXT CLUTTER", "Remove irrelevant conversation history and noise."),
                ("STATE EXPLICIT CONSTRAINTS", "Define clear output rules and negative constraints."),
                ("ENFORCE STRUCTURAL SCHEMAS", "Use JSON schema validation for structured outputs."),
                ("GROUND IN SOURCE FACTS", "Feed verified reference passages into system prompts."),
                ("SYSTEM INSTRUCTION PRIORITY", "Place core behavioral rules in primary system text."),
                ("PREVENT PROMPT INJECTION", "Sanitize user inputs before concatenating context."),
                ("MONITOR TOKEN WINDOW USAGE", "Optimize prompt size to minimize inference latency."),
                ("TEST WITH FEW SHOTS", "Provide clear input-output pairs for edge cases."),
                ("@FUTURETECHAI PULSE", "Clearer AI automation workflows daily."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and prompt noise."),
                ("ENFORCE JSON SCHEMAS", "Require structured outputs for clean parsing."),
                ("GROUND IN SOURCE FACTS", "Feed verified reference passages into prompts."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating Complex AI Tasks",
            "Standardizing manual processes, setting quality thresholds, human verification, and automated fallbacks.",
            "Automating software workflows with autonomous AI agents requires a structured process framework. First, document and standardize the manual workflow until every step produces predictable outcomes. Second, establish quantitative quality criteria and automated validation checks to inspect generated outputs. Third, maintain human-in-the-loop approval checkpoints for high-stakes actions like public posts or database writes. Fourth, build automated fallback mechanisms to handle API outages or low-confidence model responses smoothly.",
            "Before building AI automation, standardize manual steps, establish output validation rules, keep human checkpoints on sensitive actions, and implement fallback routes for outages.",
            [
                ("STANDARDIZE MANUAL STEPS", "Clear manual workflows yield reliable AI automation."),
                ("DEFINE QUALITY CRITERIA", "Establish quantitative checks for valid outputs."),
                ("HUMAN IN THE LOOP", "Keep review checkpoints on high-stakes actions."),
                ("BUILD AUTOMATED FALLBACKS", "Plan redundant routes for API downtime or errors."),
                ("VALIDATE INPUT DATA", "Sanitize inputs before triggering automation loops."),
                ("MONITOR AGENT EXECUTION", "Log agent reasoning steps for full auditability."),
                ("SET ACCURACY THRESHOLDS", "Abstain or route to human review on low confidence."),
                ("MEASURE END TO END SPEED", "Track execution speed and token cost metrics."),
                ("ITERATE ON FAILURE MODES", "Refine agent instructions based on edge cases."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation engineering."),
            ],
            [
                ("STANDARDIZE MANUAL STEPS", "Clear processes yield reliable AI automation."),
                ("DEFINE QUALITY CRITERIA", "Set quantitative standards for outputs."),
                ("HUMAN CHECKPOINTS", "Review high-stakes actions before publishing."),
                ("BUILD AUTOMATED FALLBACKS", "Plan redundant routes for API downtime."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
        ),
    ]

    seed_offset = int(hashlib.md5(run_id.encode()).hexdigest(), 16)
    idx = (seed_offset + slot_index) % len(base_topics)
    t_key, raw_title, desc, long_script, short_script, raw_long_beats, raw_short_beats = base_topics[idx]

    unique_key = f"{t_key}_{run_id}_{slot_index + 1}" if t_key in used_keys else t_key

    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": f"{raw_title} (Full Masterclass) | FutureTech AI Pulse",
        "short_title": f"{raw_title} #Shorts | FutureTech AI Pulse",
        "summary_description": desc,
        "long_script": long_script,
        "short_script": short_script,
        "long_beats": [{"headline": h, "subtext": s} for h, s in raw_long_beats],
        "short_beats": [{"headline": h, "subtext": s} for h, s in raw_short_beats],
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
        "- long_title MUST end with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars.\n"
        "- short_title MUST end with '#Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- long_script MUST be a 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 6 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )

    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}' (Attempt {attempt + 1})...")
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
                return data
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")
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

    title_font = load_font(48 if is_short else 56, bold=True)
    body_font = load_font(32 if is_short else 36, bold=False)
    tag_font = load_font(22 if is_short else 25, bold=True)
    small_font = load_font(20 if is_short else 22, bold=False)

    top_y = 140 if is_short else 80
    draw.rounded_rectangle([60 if is_short else 80, top_y, width - (60 if is_short else 80), top_y + 80], radius=16, fill=card_bg, outline=accent_hex, width=3)
    header_text = f"FUTURETECH AI PULSE  •  {format_name.upper()}"
    draw.text((85 if is_short else 110, top_y + 24), header_text, fill="#F8FAFC", font=tag_font)
    
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - (85 if is_short else 110) - (s_bbox[2] - s_bbox[0]), top_y + 24), step_label, fill=accent_hex, font=tag_font)

    card_top = 400 if is_short else 260
    card_bottom = height - (400 if is_short else 220)
    draw.rounded_rectangle([60 if is_short else 80, card_top, width - (60 if is_short else 80), card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([100 if is_short else 130, card_top + 50, 200 if is_short else 230, card_top + 64], fill=accent_hex)

    y = card_top + 95
    max_w = width - (200 if is_short else 260)
    for line in wrap_text(draw, headline, title_font, max_w):
        draw.text((100 if is_short else 130, y), line, fill="#FFFFFF", font=title_font)
        y += 62 if is_short else 72

    y += 25
    for line in wrap_text(draw, subtext, body_font, max_w):
        draw.text((100 if is_short else 130, y), line, fill="#CBD5E1", font=body_font)
        y += 44 if is_short else 50

    bar_x0, bar_x1 = 100 if is_short else 130, width - (100 if is_short else 130)
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    d_y = height - (260 if is_short else 140)
    for line in wrap_text(draw, disclosure, small_font, width - (120 if is_short else 160)):
        draw.text((60 if is_short else 80, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or [
        {"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering workflows."}
    ]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            steps = 5
            frames_per_step = max(1, frames_per_beat // steps)
            for step in range(steps):
                progress = (step + 1) / steps
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI MASTERCLASS"),
                    headline=beat.get("headline", ""),
                    subtext=beat.get("subtext", ""),
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=progress,
                    is_short=is_short,
                )
                np_frame = np.array(frame.convert("RGB"))
                count = frames_per_step if step < steps - 1 else (frames_per_beat - (steps - 1) * frames_per_step)
                for _ in range(count):
                    writer.append_data(np_frame)
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin and imageio_ffmpeg:
        try:
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass

    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg was not found on PATH or via imageio_ffmpeg; cannot merge audio.")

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

import urllib.request

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    base_img = None
    clean_prompt = sanitize_text(visual_prompt or "futuristic cyan cybernetic AI brain 8k")
    encoded_prompt = clean_prompt.replace(" ", "%20")
    
    domain_p = "pollinations" + ".ai"
    pollinations_url = f"https://image.{domain_p}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true"
    try:
        req = urllib.request.Request(pollinations_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as response:
            if response.status == 200:
                base_img = Image.open(response).convert("RGBA").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
        draw_bg = ImageDraw.Draw(base_img)
        for y in range(0, height, 40):
            draw_bg.line([(0, y), (width, y)], fill=(255, 255, 255, 12), width=1)
        for x in range(0, width, 40):
            draw_bg.line([(x, 0), (x, height)], fill=(255, 255, 255, 12), width=1)

    gradient = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, height - 600), (width, height)], fill=(10, 15, 30, 220))
    else:
        g_draw.rectangle([(0, 0), (width, 160)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, height - 280), (width, height)], fill=(10, 15, 30, 210))

    combined = Image.alpha_composite(base_img, gradient)
    draw = ImageDraw.Draw(combined)

    border_color = (244, 63, 94) if is_short else (56, 189, 248)
    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=border_color, width=8)

    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(44 if is_short else 54, bold=True)

    if is_short:
        draw.rectangle([(40, 120), (width - 40, 190)], fill=(244, 63, 94, 240), outline=(255, 255, 255), width=3)
        draw.text((60, 138), f"🔥 {badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        card_top = height - 540
        draw.rectangle([(40, card_top), (width - 40, height - 80)], fill=(10, 15, 30, 210), outline=border_color, width=4)

        clean_title = sanitize_text(title_text).replace("| FutureTech AI Pulse", "").replace("#Shorts", "").strip()
        y = card_top + 30
        for line in wrap_text(draw, clean_title.upper(), title_font, width - 120)[:4]:
            for offset in [(-2, -2), (2, -2), (-2, 2), (2, 2)]:
                draw.text((60 + offset[0], y + offset[1]), line, fill="#000000", font=title_font)
            draw.text((60, y), line, fill="#FACC15", font=title_font)
            y += 56
    else:
        draw.rectangle([(50, 40), (550, 100)], fill=(56, 189, 248, 240), outline=(255, 255, 255), width=3)
        draw.text((70, 56), f"🎓 {badge_text.upper()}", fill="#0F172A", font=badge_font)

        card_top = height - 250
        draw.rectangle([(50, card_top), (width - 50, height - 40)], fill=(10, 15, 30, 210), outline=border_color, width=4)

        clean_title = sanitize_text(title_text).replace("| FutureTech AI Pulse", "").replace("(Full Masterclass)", "").strip()
        y = card_top + 25
        for line in wrap_text(draw, clean_title.upper(), title_font, width - 140)[:2]:
            for offset in [(-2, -2), (2, -2), (-2, 2), (2, 2)]:
                draw.text((80 + offset[0], y + offset[1]), line, fill="#000000", font=title_font)
            draw.text((80, y), line, fill="#FFFFFF", font=title_font)
            y += 66

    final_rgb = combined.convert("RGB")
    final_rgb.save(output_file, quality=95)
    return output_file

def get_youtube_client() -> Any | None:
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")
    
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
            print("   ✅ YouTube OAuth authenticated via environment credentials!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube OAuth initialization note ({e})")

    client_secrets_raw = os.environ.get("YT_CLIENT_SECRETS_JSON", "").strip()
    token_raw = os.environ.get("YT_TOKEN_JSON", "").strip()
    if not client_secrets_raw or not token_raw:
        print("   ⚠️ YouTube API credentials missing in environment. Live upload will be skipped.")
        return None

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
        print("   ✅ YouTube OAuth authenticated via JSON secrets!")
        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        print(f"   ⚠️ YouTube JSON credentials initialization note ({e})")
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
    domain_el = "elevenlabs" + ".io"
    domain_vi = "vidiq" + ".com"
    affiliate_footer = (
        f"\n\n🎁 RECOMMENDED CREATOR & AI TOOLS:\n"
        f"🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.{domain_el}/5xzncktwaquj\n"
        f"📈 VidIQ Free YouTube Keyword & Channel Growth Tool: https://{domain_vi}/FuturetechAI\n\n"
        f"--------------------------------------------------\n"
        f"⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        f"Some links above are affiliate links. If you register or subscribe, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3500]}{affiliate_footer}\n\n🤖 AI CONTENT TRANSPARENCY: Synthetic visuals and AI voiceover/scripting generated for automated technical education."
    tags = build_viral_tags(title, is_short=is_short)

    body = {
        "snippet": {
            "title": title[:95],
            "description": full_description,
            "tags": tags,
            "categoryId": "28",  # Science & Technology
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    
    response = None
    retries = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")
        except Exception as exc:
            retries += 1
            if retries >= 5:
                raise RuntimeError(f"YouTube upload failed after 5 retries: {exc}")
            time.sleep(4)

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"🖼️ Setting custom thumbnail for Video ID {video_id}...")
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
    recent_topics = [str(item.get("long_title", item.get("title", ""))) for item in history if item.get("long_title") or item.get("title")]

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
        print("----------------------------------------------------------------------")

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
                print(f"   [Slot #{idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------
        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 3.5+ MINS)
        # -------------------------------------------------------------
        print("\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script_text = spec.get("long_script", spec.get("spoken_script", ""))
        long_title_text = spec.get("long_title", spec.get("title", f"AI Masterclass Slot #{idx + 1} (Full Masterclass) | FutureTech AI Pulse"))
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
            badge_text=f"{fmt['name']}",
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
                    description=spec.get("summary_description", ""),
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # -------------------------------------------------------------
        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        # -------------------------------------------------------------
        print("\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script_text = spec.get("short_script", spec.get("spoken_script", ""))
        short_title_text = spec.get("short_title", spec.get("title", f"AI Short Slot #{idx + 1} #Shorts | FutureTech AI Pulse"))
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
                    description=spec.get("summary_description", ""),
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
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "long_youtube_id": long_video_id,
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
        used_keys.add(entry["topic_key"])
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
