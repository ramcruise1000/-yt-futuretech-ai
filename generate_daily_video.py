import datetime as dt
import json
import math
import os
import re
import shutil
import socket
import subprocess
import time
import asyncio
from pathlib import Path
from typing import Any

# Global socket timeout to prevent hung network connections (max 30s per call)
socket.setdefaulttimeout(30)

import imageio
import imageio_ffmpeg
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
    long_title: str = Field(description="Widescreen Masterclass YouTube video title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Shorts YouTube video title ending with '#Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    long_script: str = Field(description="3.5 to 4.0 minute spoken narration script (~420-500 words total) providing an in-depth educational masterclass.")
    short_script: str = Field(description="50-second snappy spoken narration script (~110-130 words total) focusing on a viral hook.")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12, description="10 to 12 detailed visual beats for the long video")
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6, description="5 to 6 concise visual beats for the short video")

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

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

def build_viral_tags(title: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Machine Learning"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts"])
    else:
        base_tags.extend(["Masterclass", "AIEngineering", "SoftwareEngineering", "TechTutorial"])
    
    words = re.findall(r'\b[A-Za-z]{4,}\b', title)
    for w in words:
        if w.lower() not in ["futuretech", "pulse", "masterclass", "shorts", "full", "with", "from", "your", "that", "this"]:
            if len(base_tags) < 12:
                base_tags.append(w.capitalize())
    return base_tags[:12]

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
            "How splitting documents mid-sentence destroys retrieval accuracy in Retrieval-Augmented Generation, and how production AI teams fix chunk boundaries for maximum semantic precision.",
            "Retrieval-Augmented Generation systems only perform as accurately as the document chunks retrieved into the context window. When text splitters divide policies, code functions, or medical rules mid-sentence, essential semantic context is stripped away before the language model ever evaluates the input. In this masterclass, we explore chunk overlap strategies, recursive character splitters, and semantic vector embeddings that preserve document meaning. By testing retrieval precision on real edge cases and enforcing source citation requirements, software engineers prevent hallucinated answers and build reliable AI enterprise agents. Subscribe to FutureTech AI Pulse for practical AI architecture lessons.",
            "Retrieval-Augmented Generation fails when documents are split mid-sentence. Stripping context corrupts vector embeddings and leads to hallucinated answers. Inspect retrieved passages and fix chunk boundaries today! Subscribe to FutureTech AI Pulse.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence strips vital context before retrieval."),
                ("VECTOR EMBEDDING QUALITY", "High-dimensional vectors require clean, intact semantic chunks."),
                ("RECURSIVE TEXT SPLITTING", "Use natural paragraphs and section headings as boundary splitters."),
                ("INSPECT RETRIEVED PASSAGES", "Log exact retrieved text chunks before passing them to LLMs."),
                ("ENFORCE SOURCE CITATIONS", "Require models to cite retrieved chunk IDs or abstain from answering."),
                ("MEASURE RETRIEVAL PRECISION", "Benchmark top-k retrieval accuracy against real user questions."),
                ("CONTEXT CLUTTER REDUCTION", "Filter irrelevant retrieved passages to reduce token noise."),
                ("HYBRID VECTOR & KEYWORD SEARCH", "Combine sparse BM25 keyword matching with dense vector search."),
                ("GUARDRAILS IN PRODUCTION", "Implement verification steps to catch incomplete context early."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily practical AI architecture breakdowns."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence strips context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong LLMs."),
                ("INSPECT RETRIEVED PASSAGES", "Verify context before prompting."),
                ("ENFORCE SOURCE CITATIONS", "Cite retrieved chunks or abstain."),
                ("@FUTURETECHAI PULSE", "Grounded AI engineering without hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting New AI Tools #Shorts | FutureTech AI Pulse",
            "A practical engineering evaluation framework for testing reliability, latency traps, rate limits, and data privacy policies before deploying new AI tools into production.",
            "New artificial intelligence releases arrive every week with polished video demos and synthetic benchmark claims. Before relying on any third-party AI tool or framework in software engineering workflows, developers must conduct three rigorous evaluation checks. First, test reliability and latency on messy real-world inputs rather than curated demo samples. Second, verify API rate limits, concurrency caps, and cost scaling parameters early to prevent unexpected cloud bills. Third, carefully review data retention terms to confirm sensitive user data is not stored or used for model retraining. Careful systematic evaluation prevents costly technical debt. Subscribe to FutureTech AI Pulse for grounded AI adoption guides.",
            "Evaluating a new AI tool? Don't rely on polished video demos! Test messy edge cases, audit rate caps and API pricing tiers, and verify data privacy settings first. Subscribe to FutureTech AI Pulse.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI software on messy real-world edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure execution speed and error rates on tough inputs."),
                ("2. RATE LIMITS & SCALING", "Verify API concurrency caps and cost tier scaling early."),
                ("3. DATA PRIVACY AUDIT", "Confirm vendor data retention rules and opt-out settings."),
                ("BENCHMARK ON REAL DATA", "Create an in-house evaluation dataset for fair testing."),
                ("FALLBACK STRATEGIES", "Maintain alternative model provider fallbacks for high availability."),
                ("COST CONTROLS", "Implement token budget caps per user request in production."),
                ("MONITOR MODEL DRIFT", "Track response quality continuously across API version updates."),
                ("BUILDER CHECKLIST", "Standardize security reviews before enterprise deployment."),
                ("@FUTURETECHAI PULSE", "Practical AI evaluation for software engineering teams."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy and training settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Vector Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "A complete visual guide to vector embeddings, high-dimensional coordinate spaces, and cosine similarity algorithms that drive modern semantic search engines.",
            "Vector embeddings translate human language, source code, and multi-modal assets into mathematical vectors in high-dimensional coordinate spaces. Instead of relying solely on exact keyword matches, vector search engines calculate mathematical distance—such as cosine similarity—to connect conceptually related ideas regardless of different phrasing. In this masterclass, we break down how transformer models generate token embeddings, how vector databases index high-dimensional space using HNSW graphs, and how engineering teams pair semantic retrieval with strict relevance thresholds. Mastering vector representations gives software developers a foundational edge in building AI systems. Subscribe to FutureTech AI Pulse.",
            "Embeddings convert text into high-dimensional vectors so search engines understand actual meaning! Match concepts across different phrasing using vector distance algorithms. Subscribe to FutureTech AI Pulse.",
            [
                ("MEANING AS MATHEMATICS", "Represent text concepts as high-dimensional numerical vectors."),
                ("BEYOND KEYWORD MATCHING", "Connect related concepts across different vocabulary."),
                ("COSINE SIMILARITY DISTANCE", "Calculate geometric angles between vectors to measure meaning."),
                ("TRANSFORMER EMBEDDERS", "Generate contextual vectors using multi-head attention layers."),
                ("VECTOR DATABASE INDEXING", "Organize vector spaces with HNSW graph algorithms for fast search."),
                ("HYBRID RETRIEVAL PIPELINES", "Combine vector search with keyword filters for precise accuracy."),
                ("RELEVANCE THRESHOLDS", "Filter weak vector matches before passing context to LLMs."),
                ("DIMENSIONALITY REDUCTION", "Balance retrieval speed and precision across vector dimensions."),
                ("SCALING VECTOR SEARCH", "Deploy enterprise vector clusters for low-latency queries."),
                ("@FUTURETECHAI PULSE", "Core AI architecture concepts explained simply."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("DISTANCE = SIMILARITY", "Related items sit nearer in vector space."),
                ("PAIR WITH RELEVANCE CHECKS", "Filter weak matches before answering."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "Mastering context engineering: why providing clean instructions, relevant facts, structured schemas, and explicit constraints outperforms prompt tricks.",
            "Consistent artificial intelligence behavior depends heavily on context engineering—the deliberate curation of system instructions, reference facts, output schemas, and operational constraints provided inside the model context window. Vague prompts and cluttered historical context degrade reasoning accuracy and induce hallucinations. In this educational lesson, we examine strategies for structuring context windows, isolating system prompts, enforcing JSON schema constraints, and pruning stale conversational turns. By maintaining clean context streams, AI engineers build deterministic, production-grade applications. Subscribe to FutureTech AI Pulse for daily technology masterclasses.",
            "AI model quality depends on clean context engineering! Vague prompts and cluttered history degrade reasoning accuracy. Structure explicit constraints and clean context. Subscribe to FutureTech AI Pulse.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What enters the context window dictates response quality."),
                ("CUT CONTEXT CLUTTER", "Remove stale historical turns and irrelevant document text."),
                ("EXPLICIT CONSTRAINTS", "State formatting, negative constraints, and output schema rules early."),
                ("SYSTEM PROMPT ISOLATION", "Separate administrative rules from untrusted user input."),
                ("STRUCTURED JSON SCHEMAS", "Enforce typed schemas for reliable programmatic parsing."),
                ("FEW-SHOT EXAMPLES", "Provide concrete input-output demonstration pairs in context."),
                ("DYNAMIC CONTEXT PRUNING", "Truncate context window streams based on token significance."),
                ("PREVENT PROMPT INJECTION", "Sanitize user inputs to protect system directive integrity."),
                ("PRODUCTION RELIABILITY", "Build predictable software workflows with structured context."),
                ("@FUTURETECHAI PULSE", "Practical context engineering workflows for developers."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries early."),
                ("ITERATE WITH EXAMPLES", "Refine context using real test cases."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "A step-by-step framework for standardizing manual processes, setting quality verification gates, maintaining human review, and building fallbacks before automating with AI.",
            "Automating software tasks with artificial intelligence agents works best after the underlying manual workflow is fully standardized and predictable. Attempting to automate an ill-defined process with AI only accelerates errors and unexpected behavior. In this breakdown, we outline a four-step framework for safe task automation: standardizing manual steps, defining programmatic quality criteria, implementing human-in-the-loop checkpoints for high-stakes actions, and building deterministic fallback routines when models fail. Following structured safety protocols ensures reliable long-term automation. Subscribe to FutureTech AI Pulse.",
            "Automating tasks with AI? Standardize manual steps first, set strict output quality criteria, keep human checkpoints on critical actions, and build offline fallbacks! Subscribe to FutureTech AI Pulse.",
            [
                ("STANDARDIZE FIRST", "Document and refine manual processes before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Establish clear programmatic standards for valid outputs."),
                ("HUMAN-IN-THE-LOOP", "Keep human review checkpoints on high-stakes operations."),
                ("FALLBACK ROUTINES", "Maintain deterministic fallback paths when model APIs fail."),
                ("SANDBOX EXECUTION", "Run automated code and tool actions in isolated environments."),
                ("LOG ALL DECISIONS", "Record audit trails of agent tool calls for compliance."),
                ("INCREMENTAL ROLLOUT", "Deploy automation gradually across non-critical tasks first."),
                ("MONITOR EXCEPTION RATES", "Track fallback triggers and error spikes in real time."),
                ("GOVERNANCE & SAFETY", "Ensure compliance with security and privacy policies."),
                ("@FUTURETECHAI PULSE", "Reliable AI task automation strategies."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set clear standards for valid outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes actions and outputs."),
                ("BUILD A FALLBACK", "Plan for outages or low-confidence results."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
        ),
    ]
    t_key, l_title, s_title, desc, l_script, s_script, l_beats, s_beats = base_topics[slot_index % len(base_topics)]
    unique_key = f"{t_key}_{run_id}_{slot_index + 1}" if t_key in used_keys else t_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": l_title,
        "short_title": s_title,
        "summary_description": desc,
        "long_script": l_script,
        "short_script": s_script,
        "long_beats": [{"headline": h, "subtext": s} for h, s in l_beats],
        "short_beats": [{"headline": h, "subtext": s} for h, s in s_beats],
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
        "CRITICAL DIRECTIVES:\n"
        "1. Generate TWO distinct scripts and beat sets for this single topic:\n"
        "   - long_title: Widescreen Masterclass title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy.\n"
        "   - short_title: Shorts title ending with '#Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "   - long_script: Comprehensive 3.5 to 4.0 minute educational masterclass spoken narration script (~420-500 words total).\n"
        "   - short_script: Snappy 50-second viral hook spoken narration script (~110-130 words total).\n"
        "   - long_beats: 10 to 12 detailed visual beats for the widescreen video.\n"
        "   - short_beats: 5 to 6 concise visual beats for the short video.\n"
        "2. Tone: Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "3. Absolutely NO deceptive clickbait, NO fake edition numbers, NO false claims."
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
                timeout=10,
            )
            return max(5.0, float(proc.stdout.strip()))
        except Exception:
            pass

    if audio_path.exists():
        size_bytes = audio_path.stat().st_size
        return max(15.0, size_bytes / 4000.0)
    return 30.0

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> None:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    accent_hex = "#F43F5E" if is_short else "#38BDF8"

    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    # Background grid lines for high-tech aesthetic
    grid_step = 60 if is_short else 45
    for y in range(0, height, grid_step):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59), width=1)
    for x in range(0, width, grid_step):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59), width=1)

    # Outer glowing border
    border_w = 10 if is_short else 8
    draw.rectangle([(border_w, border_w), (width - border_w, height - border_w)], outline=accent_hex, width=border_w)

    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(52 if is_short else 60, bold=True)
    sub_font = load_font(30 if is_short else 34, bold=False)

    if is_short:
        # Top Pill Badge
        draw.rounded_rectangle([60, 120, width - 60, 210], radius=20, fill=card_bg, outline=accent_hex, width=3)
        draw.text((90, 145), f"🔥 HOT: {badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        # Center Card Title
        card_top, card_bot = 400, height - 400
        draw.rounded_rectangle([60, card_top, width - 60, card_bot], radius=28, fill=card_bg, outline=accent_hex, width=4)
        
        y = card_top + 80
        clean_title = sanitize_text(title_text.split("|")[0])
        for line in wrap_text(draw, clean_title, title_font, width - 200):
            draw.text((92, y + 2), line, fill="#000000", font=title_font)
            draw.text((90, y), line, fill="#FACC15", font=title_font)
            y += 68

        draw.text((90, card_bot - 100), "FUTURETECH AI PULSE", fill="#CBD5E1", font=sub_font)
    else:
        # Widescreen Layout
        draw.rounded_rectangle([80, 80, 600, 150], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((105, 98), f"🎓 {badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        card_top, card_bot = 220, height - 120
        draw.rounded_rectangle([80, card_top, width - 80, card_bot], radius=24, fill=card_bg, outline=accent_hex, width=4)

        y = card_top + 60
        clean_title = sanitize_text(title_text.split("|")[0])
        for line in wrap_text(draw, clean_title, title_font, width - 240):
            draw.text((122, y + 3), line, fill="#000000", font=title_font)
            draw.text((120, y), line, fill="#FFFFFF", font=title_font)
            y += 76

        draw.text((120, card_bot - 80), "FUTURETECH AI PULSE  •  2026 MASTERCLASS", fill="#FACC15", font=sub_font)

    img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")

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

    title_font = load_font(48 if is_short else 54, bold=True)
    body_font = load_font(30 if is_short else 34, bold=False)
    tag_font = load_font(22 if is_short else 24, bold=True)
    small_font = load_font(18 if is_short else 20, bold=False)

    top_y = 120 if is_short else 70
    draw.rounded_rectangle([60, top_y, width - 60, top_y + 70], radius=14, fill=card_bg, outline=accent_hex, width=2)
    draw.text((85, top_y + 20), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 85 - (s_bbox[2] - s_bbox[0]), top_y + 20), step_label, fill=accent_hex, font=tag_font)

    card_top = 350 if is_short else 200
    card_bottom = height - 350 if is_short else height - 160
    draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=3)
    draw.rectangle([100, card_top + 45, 180, card_top + 57], fill=accent_hex)

    y = card_top + 90
    for line in wrap_text(draw, headline, title_font, width - 200):
        draw.text((100, y), line, fill="#FFFFFF", font=title_font)
        y += 62 if is_short else 68

    y += 25
    for line in wrap_text(draw, subtext, body_font, width - 200):
        draw.text((100, y), line, fill="#CBD5E1", font=body_font)
        y += 42 if is_short else 46

    bar_x0, bar_x1 = 100, width - 100
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    d_y = height - 220 if is_short else height - 100
    for line in wrap_text(draw, disclosure, small_font, width - 120):
        draw.text((60, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 24

    return img

def render_silent_video(
    spec: dict[str, Any],
    silent_video_path: Path,
    disclosure: str,
    total_duration: float,
    is_short: bool = False
) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or []
    if not beats:
        beats = [{"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded AI engineering without hype."}]

    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            samples_per_beat = 5
            steps = [int(i * (frames_per_beat - 1) / (samples_per_beat - 1)) for i in range(samples_per_beat)]
            
            frame_cache = {}
            for f_idx in steps:
                prog = (f_idx + 1) / frames_per_beat
                frame_img = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI EXPLAINED"),
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short,
                )
                frame_cache[f_idx] = np.array(frame_img.convert("RGB"))

            for f_idx in range(frames_per_beat):
                closest_step = min(steps, key=lambda s: abs(s - f_idx))
                writer.append_data(frame_cache[closest_step])
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary was not found; cannot merge voiceover audio into MP4.")

    cmd = [
        str(ffmpeg_bin),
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
    if not client_secrets_raw or not token_raw:
        print("   ⚠️ YouTube credentials missing or incomplete in environment. Skipping live upload.")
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
        print("   ✅ YouTube JSON client authenticated successfully!")
        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        print(f"   ⚠️ YouTube JSON credentials initialization failed ({e})")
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
        "Some links above are affiliate links. If you register through them, this channel may earn a commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = (
        f"{clean_desc[:3800]}{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."
    )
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
            print(f"   ⚠️ Upload chunk warning ({exc}). Retry {retries}/{max_retries}...")
            if retries >= max_retries:
                raise RuntimeError(f"YouTube upload failed after {max_retries} retries: {exc}")
            time.sleep(5)

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"   🖼️ Setting custom thumbnail for Video ID {video_id}...")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            ).execute()
            print("   ✅ Custom thumbnail set successfully!")
        except Exception as e:
            print(f"   ⚠️ Could not set custom thumbnail ({e}). Ensure channel is phone-verified.")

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
                print(f"   [Slot #{idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------
        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 3.5+ MINS)
        # -------------------------------------------------------------
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script_text = spec.get("long_script", spec.get("spoken_script", ""))
        long_title_text = spec.get("long_title", spec.get("title", ""))
        long_audio_path = long_dir / "voiceover.mp3"
        generate_voiceover_mp3(long_script_text, long_audio_path, slot_index=idx)
        long_duration = max(210.0, get_audio_duration_seconds(long_audio_path))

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
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # -------------------------------------------------------------
        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58S)
        # -------------------------------------------------------------
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script_text = spec.get("short_script", spec.get("spoken_script", ""))
        short_title_text = spec.get("short_title", spec.get("title", ""))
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
                    description=f"{spec['summary_description']}\n\n#Shorts #AINews #Tech #FutureTech",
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
