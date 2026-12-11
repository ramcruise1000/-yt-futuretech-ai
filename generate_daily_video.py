import datetime as dt
import hashlib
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

class GeneratedDualVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="Widescreen video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Vertical video title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video topic")
    long_script: str = Field(description="Detailed 3.5-minute spoken narration script (~420-500 words total)")
    short_script: str = Field(description="Snappy 50-second spoken narration script (~110-130 words total)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6)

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

def build_viral_tags(title: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "Tech", "ShortsFeed", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "Machine Learning", "Software Engineering", "AI Architecture", "Deep Learning", "AI Tutorial"])
    
    clean_words = re.findall(r'\b[A-Za-z]{4,}\b', title)
    for word in clean_words:
        if len(base_tags) < 15 and word.lower() not in [w.lower() for w in base_tags]:
            base_tags.append(word.capitalize())
    return base_tags[:15]

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG #Shorts | FutureTech AI Pulse",
            "A complete engineering masterclass on document chunk boundaries, context preservation, and retrieval accuracy in RAG systems.",
            (
                "Welcome to FutureTech AI Pulse. Today we are conducting a deep dive into Retrieval-Augmented Generation, specifically examining why poor document chunking breaks AI retrieval accuracy. "
                "When engineering RAG pipelines, developers often default to fixed-size chunking like 500 characters with a small overlap. However, splitting documents mid-sentence or mid-rule strips away critical context before the language model ever processes the input. "
                "First, consider chunk boundaries. If a complex legal clause, safety policy, or code function is severed across two chunks, neither chunk contains the full semantic meaning. When the vector database retrieves the top matches, the LLM receives incomplete facts and hallucinated conclusions follow. "
                "Second, retrieval sets the hard quality ceiling for your entire AI pipeline. Even the most powerful frontier model cannot answer correctly if the retrieved context is truncated or missing key rules. Optimization must begin at the chunking stage. "
                "Third, implementing semantic chunking based on document structure—such as headers, paragraphs, or markdown sections—ensures that related ideas stay intact. Inspecting retrieved passages manually during testing reveals where context fragmentation occurs. "
                "Fourth, enforcing strict citation requirements and fallback abstain rules prevents the model from guessing when context is insufficient. Test your chunk boundaries on real edge-case questions. "
                "Subscribe to FutureTech AI Pulse for daily practical AI engineering breakdowns and production system design guides."
            ),
            (
                "Why do bad chunk boundaries break RAG systems? Splitting policies or code mid-sentence strips away critical context before the LLM sees it. "
                "Fix your RAG accuracy by implementing semantic chunking by headers, verifying retrieved context, and enforcing source citations. Subscribe to FutureTech AI Pulse for daily AI engineering tips!"
            ),
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("SEMANTIC CHUNKING RULES", "Group text by headers and paragraphs."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Require citations or abstain when facts miss."),
                ("TEST REAL EDGE CASES", "Evaluate retrieval on complex user queries."),
                ("PRESERVE PARENT CONTEXT", "Pass surrounding text to the LLM window."),
                ("MEASURE COSINE DISTANCE", "Filter weak vector matches early."),
                ("DEDUPLICATE OVERLAPS", "Remove redundant chunks before generation."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering without hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("SEMANTIC CHUNKING RULES", "Group text by headers and paragraphs."),
                ("ENFORCE GROUNDED ANSWERS", "Require citations or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering without hype."),
            ],
        ),
        (
            "ai_evaluations_framework_guide",
            "3 Critical Checks Before Deploying AI Tools (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting AI Tools #Shorts | FutureTech AI Pulse",
            "Practical framework for evaluating AI tool reliability, latency traps, rate limits, and enterprise data privacy.",
            (
                "Welcome to FutureTech AI Pulse. In this lesson, we break down the 3 critical evaluation checks every engineering team must run before adopting a new AI tool or vendor model. "
                "Polished marketing demos often highlight best-case scenarios while masking edge-case failures, API rate limits, and latency spikes under heavy load. "
                "Check number one: Test reliability and latency on messy, real-world inputs rather than sanitized demo samples. Measure response times, token throughput, and error rates across diverse prompts. "
                "Check number two: Analyze usage limits, tier scaling costs, and concurrency caps. Models that perform well during individual testing can suffer severe throttle delays when scaled to concurrent enterprise users. "
                "Check number three: Audit data retention policies, privacy controls, and training opt-outs. Confirm whether prompt inputs or sensitive telemetry are stored or used for model fine-tuning. "
                "Careful systematic evaluation prevents expensive architectural rework and security breaches down the road. Subscribe to FutureTech AI Pulse for practical AI engineering updates."
            ),
            (
                "Before adopting any new AI tool, run these 3 critical checks: test reliability on messy real inputs, check rate limits and scaling costs under heavy load, and audit data retention policies. "
                "Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse for daily AI insights!"
            ),
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your messy edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & SCALING COSTS", "Check rate caps and API pricing early."),
                ("3. DATA RETENTION AUDIT", "Confirm privacy and training settings first."),
                ("MEASURE CONCURRENCY", "Test how models perform under heavy load."),
                ("AUDIT PROMPT TELEMETRY", "Ensure sensitive data is not logged."),
                ("VERIFY SLA GUARANTEES", "Check provider uptime and API stability."),
                ("BUILD DECOUPLING LAYERS", "Swap model providers without code rewrites."),
                ("MONITOR COST PER QUERY", "Track token expenses in production."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for real builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your messy edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & SCALING COSTS", "Check rate caps and API pricing early."),
                ("3. DATA RETENTION AUDIT", "Confirm privacy and training settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for real builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Vector Search #Shorts | FutureTech AI Pulse",
            "An architectural breakdown of vector embeddings, high-dimensional spaces, and semantic search algorithms.",
            (
                "Welcome to FutureTech AI Pulse. Today we explain how vector embeddings power modern semantic search and information retrieval in AI applications. "
                "Traditional search engines rely on exact keyword matching, which fails when users search using synonyms, related concepts, or different phrasing. Vector embeddings solve this fundamental problem. "
                "An embedding model converts text, code, or images into mathematical vectors in high-dimensional space. Words or paragraphs with similar semantic meaning sit close together in this vector space. "
                "When a search query is submitted, it is also converted into a vector. Similarity algorithms like Cosine Similarity or Euclidean Distance find the nearest neighbor vectors instantly. "
                "Pairing semantic vector search with keyword filtering produces hybrid search, giving applications extreme accuracy across technical document sets. "
                "Subscribe to FutureTech AI Pulse for clear, practical breakdowns of foundational AI engineering concepts."
            ),
            (
                "How do vector embeddings power semantic search? They convert text into mathematical coordinates in high-dimensional space so systems compare meaning rather than exact keywords. "
                "Pair semantic search with relevance filtering for maximum accuracy. Subscribe to FutureTech AI Pulse for daily explainers!"
            ),
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("HIGH DIMENSIONAL SPACE", "Thousands of dimensions represent context."),
                ("DISTANCE = SIMILARITY", "Related concepts sit nearer in vector space."),
                ("COSINE SIMILARITY MATH", "Calculate angles between query and document."),
                ("PAIR WITH HYBRID SEARCH", "Combine keywords with semantic vectors."),
                ("INDEX FOR SPEED", "Use HNSW graphs for fast nearest neighbors."),
                ("RE-RANK TOP RESULTS", "Apply cross-encoders to top matches."),
                ("FILTER LOW CONFIDENCE", "Drop weak vector distance scores."),
                ("@FUTURETECHAI PULSE", "Core AI architecture concepts made practical."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("DISTANCE = SIMILARITY", "Related concepts sit nearer in vector space."),
                ("PAIR WITH HYBRID SEARCH", "Combine keywords with semantic vectors."),
                ("@FUTURETECHAI PULSE", "Core AI architecture concepts made practical."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Matters #Shorts | FutureTech AI Pulse",
            "Why structured instructions, clean reference facts, and strict constraints outperform prompt tricks in AI production.",
            (
                "Welcome to FutureTech AI Pulse. Today we explore context engineering—the discipline of designing clean, structured input environments for large language models. "
                "Many developers rely on complex prompt engineering tricks. However, consistent AI behavior depends far more on the quality and structure of the surrounding context. "
                "First, clear system instructions establish explicit boundaries, rules, and required output formats before generation begins. "
                "Second, removing irrelevant history and context clutter prevents attention drift and reduces cost. LLMs perform best when given concise, relevant facts. "
                "Third, providing explicit negative constraints and grounded source material prevents hallucinated claims. "
                "Subscribe to FutureTech AI Pulse for practical workflows and production AI system design advice."
            ),
            (
                "Consistent AI behavior depends on context engineering: structured instructions, clean reference facts, and explicit output rules. "
                "Remove context clutter and keep system prompts clear. Subscribe to FutureTech AI Pulse for daily AI engineering workflows!"
            ),
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant chat history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries early."),
                ("PROVIDE FEW-SHOT EXAMPLES", "Show valid output formats explicitly."),
                ("GROUND IN SOURCE FACTS", "Feed reference documents directly."),
                ("STRUCTURE SYSTEM PROMPTS", "Use clear section tags like markdown."),
                ("TEST PROMPT STABILITY", "Verify outputs across temperature settings."),
                ("AUDIT TOKEN BUDGETS", "Optimize context length for cost and speed."),
                ("GUARD AGAINST DRIFT", "Reset context when switching sub-tasks."),
                ("@FUTURETECHAI PULSE", "Clearer AI system design every day."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant chat history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries early."),
                ("GROUND IN SOURCE FACTS", "Feed reference documents directly."),
                ("@FUTURETECHAI PULSE", "Clearer AI system design every day."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI #Shorts | FutureTech AI Pulse",
            "A practical 4-step framework for automating business and software workflows safely with autonomous AI agents.",
            (
                "Welcome to FutureTech AI Pulse. In this explainer, we outline 4 essential steps for safely automating complex workflows with AI agents. "
                "Step 1: Standardize manual processes first. Automating an ambiguous or unstructured process only leads to unpredictable errors. "
                "Step 2: Define explicit quality criteria and validation checks. Establish automated tests that verify whether an AI output meets production standards. "
                "Step 3: Keep human checkpoints on high-stakes actions, such as sending external emails, writing to databases, or deploying code. "
                "Step 4: Build robust fallback routines when tools fail or confidence scores drop. "
                "Subscribe to FutureTech AI Pulse for reliable, production-ready AI automation patterns."
            ),
            (
                "Safely automate AI workflows with 4 key steps: standardize manual steps first, define output quality criteria, keep human checkpoints on high-stakes actions, and build tool fallbacks. "
                "Subscribe to FutureTech AI Pulse for steady AI automation guidance!"
            ),
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("1. STANDARDIZE STEPS", "Document manual workflows clearly first."),
                ("2. DEFINE QUALITY RULES", "Set clear validation standards for outputs."),
                ("3. HUMAN CHECKPOINTS", "Review high-stakes actions before execution."),
                ("4. BUILD FALLBACK PATHS", "Plan for API outages or low confidence."),
                ("VALIDATE TOOL INPUTS", "Sanitize inputs before calling external APIs."),
                ("LOG AGENT DECISIONS", "Keep full audit trails of automated steps."),
                ("SET TIMEOUT LIMITS", "Prevent infinite execution loops in code."),
                ("START WITH SMALL SCOPE", "Automate low-risk sub-tasks incrementally."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation guidance."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("1. STANDARDIZE STEPS", "Document manual workflows clearly first."),
                ("2. DEFINE QUALITY RULES", "Set clear validation standards for outputs."),
                ("3. HUMAN CHECKPOINTS", "Review high-stakes actions before execution."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation guidance."),
            ],
        ),
    ]
    seed_offset = int(hashlib.md5(run_id.encode()).hexdigest(), 16)
    t_idx = (seed_offset + slot_index) % len(base_topics)
    topic_key, long_title, short_title, desc, long_script, short_script, raw_long_beats, raw_short_beats = base_topics[t_idx]
    
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": long_title,
        "short_title": short_title,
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
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- long_script MUST be a detailed 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 6 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}'...")
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=GeneratedDualVideoSpec,
                        temperature=0.8,
                    ),
                )
                parsed = GeneratedDualVideoSpec.model_validate_json(response.text or "{}")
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

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")

    clean_visual = sanitize_text(visual_prompt)
    bg_color = (15, 23, 42)
    border_color = (244, 63, 94) if is_short else (56, 189, 248)

    base_img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(base_img)

    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59), width=1)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59), width=1)

    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=border_color, width=8)

    tag_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(48 if is_short else 54, bold=True)
    cta_font = load_font(24 if is_short else 28, bold=True)

    if is_short:
        draw.rounded_rectangle([40, 100, width - 40, 180], radius=16, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((60, 125), f"🔥 {badge_text.upper()}", fill="#FFFFFF", font=tag_font)

        draw.rounded_rectangle([40, 700, width - 40, height - 300], radius=24, fill=(15, 23, 42), outline=border_color, width=4)

        lines = wrap_text(draw, title_text.upper(), title_font, width - 140)
        y_text = 750
        for line in lines[:4]:
            for offset_x, offset_y in [(-3, -3), (3, -3), (-3, 3), (3, 3)]:
                draw.text((70 + offset_x, y_text + offset_y), line, fill="#000000", font=title_font)
            draw.text((70, y_text), line, fill="#FACC15", font=title_font)
            y_text += 65

        draw.rounded_rectangle([60, height - 240, width - 60, height - 140], radius=16, fill=(56, 189, 248), outline=(255, 255, 255), width=2)
        draw.text((80, height - 205), "WATCH NOW • @FUTURETECHAI PULSE", fill="#0F172A", font=cta_font)
    else:
        draw.rounded_rectangle([60, 50, 600, 120], radius=14, fill=(56, 189, 248), outline=(255, 255, 255), width=3)
        draw.text((80, 70), f"🎓 {badge_text.upper()}", fill="#0F172A", font=tag_font)

        draw.rounded_rectangle([60, 160, width - 60, height - 140], radius=24, fill=(15, 23, 42), outline=border_color, width=4)

        lines = wrap_text(draw, title_text.upper(), title_font, width - 200)
        y_text = 200
        for line in lines[:3]:
            for offset_x, offset_y in [(-4, -4), (4, -4), (-4, 4), (4, 4)]:
                draw.text((100 + offset_x, y_text + offset_y), line, fill="#000000", font=title_font)
            draw.text((100, y_text), line, fill="#FFFFFF", font=title_font)
            y_text += 75

        draw.rounded_rectangle([100, height - 110, width - 100, height - 40], radius=14, fill=(244, 63, 94), outline=(255, 255, 255), width=2)
        draw.text((120, height - 90), "FULL MASTERCLASS BREAKDOWN • SUBSCRIBE NOW", fill="#FFFFFF", font=cta_font)

    base_img.save(output_file)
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

    title_font = load_font(42 if is_short else 52, bold=True)
    body_font = load_font(28 if is_short else 34, bold=False)
    tag_font = load_font(22 if is_short else 26, bold=True)
    small_font = load_font(18 if is_short else 22, bold=False)

    if is_short:
        draw.rounded_rectangle([40, 100, width - 40, 180], radius=14, fill=card_bg, outline=accent_hex, width=3)
        draw.text((60, 125), f"FUTURETECH AI  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 60 - (s_bbox[2] - s_bbox[0]), 125), step_label, fill=accent_hex, font=tag_font)

        card_top = 350
        card_bottom = height - 400
        draw.rounded_rectangle([40, card_top, width - 40, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([80, card_top + 40, 160, card_top + 52], fill=accent_hex)

        y = card_top + 80
        for line in wrap_text(draw, headline, title_font, width - 160):
            draw.text((80, y), line, fill="#FFFFFF", font=title_font)
            y += 54

        y += 25
        for line in wrap_text(draw, subtext, body_font, width - 160):
            draw.text((80, y), line, fill="#CBD5E1", font=body_font)
            y += 40

        bar_x0, bar_x1 = 80, width - 80
        bar_y = card_bottom - 50
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
            radius=6,
            fill=accent_hex,
        )

        d_y = height - 250
        for line in wrap_text(draw, disclosure, small_font, width - 100):
            draw.text((50, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 25
    else:
        draw.rounded_rectangle([80, 60, width - 80, 130], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((110, 80), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"LESSON BEAT {step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 80), step_label, fill=accent_hex, font=tag_font)

        card_top = 180
        card_bottom = height - 160
        draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([130, card_top + 50, 230, card_top + 64], fill=accent_hex)

        y = card_top + 90
        for line in wrap_text(draw, headline, title_font, width - 260):
            draw.text((130, y), line, fill="#FFFFFF", font=title_font)
            y += 66

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 260):
            draw.text((130, y), line, fill="#CBD5E1", font=body_font)
            y += 46

        bar_x0, bar_x1 = 130, width - 130
        bar_y = card_bottom - 60
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
            radius=7,
            fill=accent_hex,
        )

        d_y = height - 120
        for line in wrap_text(draw, disclosure, small_font, width - 160):
            draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 24

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or [
        {"headline": "FUTURETECH AI PULSE", "subtext": "Practical AI engineering breakdowns."}
    ]
    
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            h_text = beat.get("headline", "FUTURETECH AI")
            s_text = beat.get("subtext", "Practical AI Engineering")
            
            sample_frames = []
            steps = 5
            for s in range(steps):
                prog = (s + 1) / steps
                f = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI EXPLAINER"),
                    headline=h_text,
                    subtext=s_text,
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short,
                )
                sample_frames.append(np.array(f.convert("RGB")))

            for f_idx in range(frames_per_beat):
                s_idx = min(steps - 1, int((f_idx / frames_per_beat) * steps))
                writer.append_data(sample_frames[s_idx])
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
        raise RuntimeError("ffmpeg executable was not found on PATH or in imageio_ffmpeg; cannot merge voiceover audio into MP4.")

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
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip("<>\"' \t\r\n")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip("<>\"' \t\r\n")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip("<>\"' \t\r\n")
    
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
            print("   ✅ YouTube OAuth client authenticated successfully!")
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
            print("   ✅ YouTube JSON client authenticated successfully!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube JSON credentials initialization failed ({e})")

    print("   ⚠️ YouTube client credentials missing or incomplete in environment. Live upload will be skipped.")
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
        "⚖️ AFFILIATE DISCLOSURE:\n"
        "This video features affiliate links. If you register through them, this channel may earn a small commission at no extra cost to you. Thank you for supporting FutureTech AI!"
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
            print(f"   ⚠️ Chunk upload warning ({exc}). Retry {retries}/{max_retries}...")
            if retries >= max_retries:
                raise RuntimeError(f"YouTube upload failed after {max_retries} retries: {exc}")
            time.sleep(5)

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"   🖼️ Uploading custom high-CTR thumbnail for Video ID {video_id}...")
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
                print(f"   [Slot #{idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------
        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
        # -------------------------------------------------------------
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script_text = spec.get("long_script", spec.get("spoken_script", ""))
        long_title_text = spec.get("long_title", spec.get("title", ""))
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
                    description=spec["summary_description"],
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
                    description=f"{spec['summary_description']} #Shorts #AINews #Tech #FutureTech",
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
