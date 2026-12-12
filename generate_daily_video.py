import datetime as dt
import json
import math
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

# Set global socket timeout to prevent indefinite network hangs
socket.setdefaulttimeout(30)

import imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None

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
from googleapiclient.errors import HttpError, ResumableUploadError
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
    long_title: str = Field(description="YouTube long video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube short title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="Detailed 3-4 sentence educational description of the video")
    long_script: str = Field(description="Full 3.5-minute spoken narration script (~420-500 words), in-depth and educational")
    short_script: str = Field(description="Snappy 50-second spoken narration script (~110-130 words) for Shorts")
    long_beats: list[VideoBeat] = Field(min_length=8, max_length=12, description="8-12 visual beats for long-form video")
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7, description="5-7 visual beats for Shorts")

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size=size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                pass
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = "".join(char for char in clean if 32 <= ord(char) <= 126 or char in '\n\r\t')
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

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

def build_viral_tags(title: str, is_short: bool = False) -> list[str]:
    base_tags = [
        "FutureTech AI Pulse",
        "AI",
        "Artificial Intelligence",
        "Tech Explainer",
        "Machine Learning",
        "Software Engineering",
        "AI Systems",
    ]
    if is_short:
        base_tags.extend(["Shorts", "AIShorts", "TechShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "DeepDive", "AIArchitecture", "EngineeringGuide"])
    
    words = re.findall(r'\b[A-Za-z]{4,}\b', title)
    for w in words:
        if w.lower() not in {"futuretech", "pulse", "full", "masterclass", "shorts", "with", "from", "that", "this"}:
            if w.capitalize() not in base_tags:
                base_tags.append(w.capitalize())
    return base_tags[:15]

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "Retrieval-Augmented Generation only works as well as the context chunks it retrieves. In this comprehensive breakdown, we examine why splitting documents mid-sentence or mid-rule strips critical context, leading to hallucinations and poor search performance. We walk through boundary strategies, overlap tuning, metadata enrichment, and source verification practices used by production engineering teams.",
            (
                "Welcome to FutureTech AI Pulse. Retrieval-Augmented Generation only works as well as the chunks it retrieves from your knowledge base. "
                "When system pipelines split documents mid-sentence or mid-rule, they strip away vital context before the model ever sees the query. "
                "For example, splitting a compliance policy right before a critical exception clause causes the model to give confident but incorrect answers. "
                "To fix this, engineering teams use semantic chunking, boundary parsing based on document headers, and sentence-level sliding windows. "
                "Always inspect raw retrieved passages in your evaluation logs, verify chunk boundary integrity, and enforce strict source citations. "
                "By keeping chunks contextually coherent, you eliminate a major source of RAG failures. Follow FutureTech AI Pulse for grounded AI engineering insights."
            ),
            (
                "Retrieval-Augmented Generation fails when document chunking splits mid-rule! "
                "Stripping context before prompt insertion causes hallucinations. "
                "Fix chunk boundaries, inspect raw search passages, and enforce source citations. "
                "Follow FutureTech AI Pulse for practical AI engineering!"
            ),
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context before model retrieval."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit accuracy regardless of model strength."),
                ("SEMANTIC CHUNKING STRATEGY", "Split by headers, paragraphs, or sentence boundaries."),
                ("SLIDING WINDOW OVERLAPS", "Maintain 10-20% overlap between adjacent context chunks."),
                ("INSPECT SOURCE PASSAGES", "Audit retrieved context directly in query logs."),
                ("ENFORCE GROUNDED ANSWERS", "Require source citations or abstain when context is missing."),
                ("EVALUATE RETRIEVAL RECALL", "Test recall on real user questions before deployment."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering without hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks break RAG search."),
                ("INSPECT SOURCE PASSAGES", "Verify context in prompt logs."),
                ("ENFORCE GROUNDED ANSWERS", "Require source citations always."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering daily."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Tool #Shorts | FutureTech AI Pulse",
            "New AI releases arrive every week with polished marketing demos. Before integrating a new AI model or tool into your core production workflow, engineering leaders must evaluate real-world edge cases, rate limits, latency bottlenecks, and data retention policies.",
            (
                "Welcome to FutureTech AI Pulse. New AI tools launch every single week with impressive demo videos and benchmark charts. "
                "However, demo performance rarely matches production reality under heavy load or messy user data. "
                "Before adopting any new AI service, run three mandatory evaluation checks. "
                "First, test reliability and latency on your messiest edge cases rather than curated sample prompts. "
                "Second, inspect rate limits, concurrent request caps, and token pricing to calculate true scaling costs. "
                "Third, review data privacy, retention policies, and opt-out settings to protect confidential information. "
                "Rigorous evaluation prevents expensive migration rework down the line. Subscribe to FutureTech AI Pulse for rational AI guides."
            ),
            (
                "Evaluating new AI tools? Run these 3 checks before adopting! "
                "1. Test messy edge cases. "
                "2. Check rate limits and scaling costs. "
                "3. Verify data privacy and retention settings. "
                "Subscribe to FutureTech AI Pulse for grounded AI engineering!"
            ),
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on messy production edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure real response speed under heavy concurrent load."),
                ("2. LIMITS & COST SCALING", "Calculate true API costs and throughput caps early."),
                ("3. DATA PRIVACY & RETENTION", "Confirm data security, retention, and training policies."),
                ("BENCHMARK ON REAL DATA", "Never trust synthetic vendor benchmarks alone."),
                ("STAGING ENVIRONMENT TEST", "Run shadow traffic tests before full production rollouts."),
                ("ESTABLISH FALLBACK PATHS", "Maintain secondary model fallbacks for service outages."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for real engineering teams."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed under load."),
                ("2. LIMITS & COST SCALING", "Calculate true API costs early."),
                ("3. DATA PRIVACY CHECK", "Verify security settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption daily."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "Vector embeddings transform text, code, and media into numerical representations that capture semantic meaning. Learn how vector search connects related concepts across different phrasing and how to pair distance metrics with relevance filtering.",
            (
                "Welcome to FutureTech AI Pulse. Vector embeddings are the mathematical foundation of modern AI semantic search. "
                "Unlike traditional keyword search that looks for exact character matches, embedding models map text into high-dimensional numerical space where concepts with similar meanings sit near each other. "
                "This allows your search system to connect query intent with relevant documents even when users use completely different vocabulary. "
                "To build a dependable search engine, pair cosine similarity or dot product distance metrics with metadata filtering and re-ranking models. "
                "Follow FutureTech AI Pulse for clear explainers on core AI architecture."
            ),
            (
                "How do AI vector embeddings power semantic search? "
                "Embeddings convert text into high-dimensional numbers representing meaning. "
                "Search matches query intent even with different phrasing! "
                "Pair distance metrics with re-ranking for top accuracy. "
                "Follow FutureTech AI Pulse!"
            ),
            [
                ("MEANING AS VECTORS", "High-dimensional numbers capturing semantic intent."),
                ("CONCEPTS OVER KEYWORDS", "Match related concepts without exact word overlap."),
                ("DISTANCE = SIMILARITY", "Related topics sit closer together in vector space."),
                ("COSINE SIMILARITY METRICS", "Measure vector angles to rank search results."),
                ("RE-RANKING FOR ACCURACY", "Use cross-encoders to refine top vector matches."),
                ("METADATA PRE-FILTERING", "Filter by date, tag, or permissions before vector search."),
                ("EMBEDDING MODEL SELECTION", "Choose models tuned for your specific domain."),
                ("@FUTURETECHAI PULSE", "Core AI architecture made practical."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers capturing semantic intent."),
                ("CONCEPTS OVER KEYWORDS", "Match intent, not exact words."),
                ("DISTANCE = SIMILARITY", "Related concepts sit closer in vector space."),
                ("RE-RANK TOP MATCHES", "Use cross-encoders for accuracy."),
                ("@FUTURETECHAI PULSE", "Core AI architecture daily."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "Consistent AI model behavior depends on context engineering—shaping system instructions, reference facts, and constraints available during prompt generation. Learn how to eliminate context clutter and improve output quality.",
            (
                "Welcome to FutureTech AI Pulse. Context engineering has become more critical than prompt phrasing when building production AI workflows. "
                "Large language models react dynamically to everything present in their active context window. "
                "Cluttering the prompt with irrelevant chat history, conflicting instructions, or unstructured data degrades response accuracy. "
                "Effective context engineering involves structuring system prompts cleanly, isolating external facts in clear blocks, and defining explicit output formatting constraints. "
                "Keep context lean and test changes against structured benchmarks. Subscribe to FutureTech AI Pulse for modular AI engineering."
            ),
            (
                "Why is context engineering vital for AI output? "
                "Models react to everything in their active window! "
                "Context clutter degrades accuracy and introduces hallucinations. "
                "Keep context clean, structured, and tightly constrained. "
                "Follow FutureTech AI Pulse!"
            ),
            [
                ("CONTEXT SHAPES OUTPUTS", "What enters the prompt window dictates final quality."),
                ("ELIMINATE CONTEXT CLUTTER", "Strip irrelevant conversation history and noise."),
                ("EXPLICIT SYSTEM RULES", "State output requirements and boundaries clearly."),
                ("ISOLATE REFERENCE DATA", "Separate user query from reference context blocks."),
                ("JSON STRUCTURED OUTPUTS", "Enforce strict schema enforcement for reliability."),
                ("CONTEXT WINDOW BUDGING", "Monitor token usage to prevent silent context truncation."),
                ("SYSTEMATIC PROMPT TESTING", "Benchmark prompt versions against fixed test datasets."),
                ("@FUTURETECHAI PULSE", "Clear, modular AI engineering workflows."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What enters the prompt dictates quality."),
                ("ELIMINATE CONTEXT CLUTTER", "Strip irrelevant history and noise."),
                ("EXPLICIT SYSTEM RULES", "Define output requirements clearly."),
                ("ENFORCE JSON SCHEMAS", "Use structured outputs for reliability."),
                ("@FUTURETECHAI PULSE", "Modular AI engineering workflows."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "Automating business and technical processes with AI requires clear manual baselines, strict output criteria, human checkpoints, and robust fallbacks. Follow these four engineering steps for safe AI automation.",
            (
                "Welcome to FutureTech AI Pulse. Automating tasks with AI agents offers massive efficiency, but deploying unverified loops creates serious operational risk. "
                "Before handing full execution over to an AI agent, follow four fundamental engineering steps. "
                "First, standardize and document the manual workflow until inputs and outputs are completely predictable. "
                "Second, establish machine-readable quality validation rules for every generated output. "
                "Third, insert human review checkpoints for high-stakes decisions or low-confidence confidence scores. "
                "Fourth, build automated fallback paths for API failures or tool exceptions. "
                "Build safe, reliable automation with FutureTech AI Pulse."
            ),
            (
                "4 steps before automating workflows with AI: "
                "1. Standardize manual steps. "
                "2. Define clear output quality rules. "
                "3. Keep human checkpoints for high-stakes tasks. "
                "4. Build automated fallback paths. "
                "Subscribe to FutureTech AI Pulse!"
            ),
            [
                ("STANDARDIZE MANUAL STEPS", "Document the workflow before adding AI tools."),
                ("DEFINE QUALITY CRITERIA", "Set machine-readable validation rules for outputs."),
                ("HUMAN-IN-THE-LOOP CHECKPOINTS", "Review high-stakes actions and low-confidence cases."),
                ("AUTOMATED FALLBACK PATHS", "Plan for model downtime, rate limits, or errors."),
                ("INCREMENTAL DEPLOYMENT", "Start with assistant mode before full autonomy."),
                ("MONITOR ERROR RATES", "Track failure patterns across daily execution runs."),
                ("AUDIT TRAIL LOGGING", "Log all agent actions and tool calls for compliance."),
                ("@FUTURETECHAI PULSE", "Steady, production-grade AI automation."),
            ],
            [
                ("STANDARDIZE MANUAL STEPS", "Document workflow before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set strict validation rules."),
                ("HUMAN CHECKPOINTS", "Review high-stakes output cases."),
                ("BUILD FALLBACK PATHS", "Plan for API errors or timeouts."),
                ("@FUTURETECHAI PULSE", "Production-grade AI automation."),
            ],
        ),
    ]
    topic_key, long_title, short_title, desc, long_script, short_script, raw_long_beats, raw_short_beats = base_topics[slot_index % len(base_topics)]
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
        f"You are creating a comprehensive dual video package for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "- long_script MUST be a 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 8 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 7 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}' (Attempt {attempt+1})...")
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
                timeout=15,
            )
            val = float(proc.stdout.strip())
            if val > 1.0:
                return val
        except Exception:
            pass

    try:
        text = audio_path.read_text(encoding="utf-8", errors="ignore")
        words = len(text.split())
        return max(20.0, float(words) * 0.4)
    except Exception:
        return 60.0

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> None:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    bg_img = Image.new("RGB", (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(bg_img)
    
    # Draw dark tech gradient grid background
    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59, 100), width=1)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59, 100), width=1)
        
    card_bg = (30, 41, 59)
    border_color = (56, 189, 248) # Sky blue
    
    # Outer frame
    draw.rectangle([(16, 16), (width - 16, height - 16)], outline=border_color, width=8)
    
    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(44 if is_short else 54, bold=True)
    sub_font = load_font(24 if is_short else 28, bold=False)
    
    if is_short:
        # Top Badge Pill
        draw.rounded_rectangle([60, 100, width - 60, 180], radius=20, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((80, 125), f"🔥 {badge_text.upper()}", fill="#FFFFFF", font=badge_font)
        
        # Center Content Card
        draw.rounded_rectangle([50, 400, width - 50, height - 400], radius=28, fill=card_bg, outline=border_color, width=4)
        
        y_pos = 450
        lines = wrap_text(draw, title_text, title_font, width - 140)
        for line in lines[:5]:
            # Drop shadow
            draw.text((83, y_pos + 3), line, fill="#000000", font=title_font)
            draw.text((80, y_pos), line, fill="#FACC15", font=title_font) # Yellow text
            y_pos += 65
            
        draw.text((80, height - 480), "FUTURETECH AI PULSE", fill="#94A3B8", font=sub_font)
    else:
        # Long Widescreen Layout
        draw.rounded_rectangle([60, 60, 500, 130], radius=16, fill=(56, 189, 248), outline=(255, 255, 255), width=3)
        draw.text((80, 80), f"🎓 {badge_text.upper()}", fill="#0F172A", font=badge_font)
        
        draw.rounded_rectangle([60, 170, width - 60, height - 80], radius=24, fill=card_bg, outline=border_color, width=4)
        
        y_pos = 220
        lines = wrap_text(draw, title_text, title_font, width - 180)
        for line in lines[:4]:
            draw.text((103, y_pos + 4), line, fill="#000000", font=title_font)
            draw.text((100, y_pos), line, fill="#FFFFFF", font=title_font)
            y_pos += 75
            
        draw.text((100, height - 140), "FUTURETECH AI PULSE  •  PRACTICAL AI ENGINEERING", fill="#FACC15", font=sub_font)
        
    bg_img.save(output_file)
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
    tag_font = load_font(22 if is_short else 26, bold=True)
    small_font = load_font(18 if is_short else 20, bold=False)

    top_margin = 120 if is_short else 60
    draw.rounded_rectangle([60, top_margin, width - 60, top_margin + 70], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((80, top_margin + 20), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 80 - (s_bbox[2] - s_bbox[0]), top_margin + 20), step_label, fill=accent_hex, font=tag_font)

    card_top = top_margin + 120
    card_bottom = height - (360 if is_short else 180)
    draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([100, card_top + 45, 180, card_top + 57], fill=accent_hex)

    y = card_top + 90
    for line in wrap_text(draw, headline, title_font, width - 200):
        draw.text((100, y), line, fill="#FFFFFF", font=title_font)
        y += (62 if is_short else 68)

    y += 25
    for line in wrap_text(draw, subtext, body_font, width - 200):
        draw.text((100, y), line, fill="#CBD5E1", font=body_font)
        y += (42 if is_short else 46)

    bar_x0, bar_x1 = 100, width - 100
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    d_y = height - (240 if is_short else 110)
    for line in wrap_text(draw, disclosure, small_font, width - 140):
        draw.text((60, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 24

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
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or [
        {"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without hype."}
    ]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=7)
    try:
        for b_idx, beat in enumerate(beats):
            for f_idx in range(0, frames_per_beat, 2):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI MASTERCLASS"),
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=(f_idx + 1) / frames_per_beat,
                    is_short=is_short,
                )
                writer.append_data(np.array(frame.convert("RGB")))
                if f_idx + 1 < frames_per_beat:
                    writer.append_data(np.array(frame.convert("RGB")))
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
        raise RuntimeError("ffmpeg was not found on PATH; cannot merge voiceover audio into MP4.")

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
    subprocess.run(cmd, check=True, timeout=120)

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
            print("✅ YouTube OAuth client authenticated successfully via Client ID & Refresh Token!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"⚠️ YouTube OAuth initialization failed ({e})")

    client_secrets_raw = os.environ.get("YT_CLIENT_SECRETS_JSON", "").strip()
    token_raw = os.environ.get("YT_TOKEN_JSON", "").strip()
    if not client_secrets_raw or not token_raw:
        print("⚠️ YouTube API environment secrets not found. Skipping live upload step.")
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
        print("✅ YouTube OAuth client authenticated successfully via JSON credentials!")
        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        print(f"⚠️ YouTube JSON credentials initialization failed ({e})")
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
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI-GENERATED CONTENT DISCLAIMER: Synthetic narration and visual graphics generated for educational technology reporting."
    tags = build_viral_tags(title, is_short=is_short)

    body = {
        "snippet": {
            "title": title[:95],
            "description": full_description,
            "tags": tags,
            "categoryId": "28", # Science & Technology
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
        try:
            _, response = request.next_chunk()
        except ResumableUploadError as e:
            if "429" in str(e) or "quotaExceeded" in str(e):
                print(f"⚠️ YouTube Daily Upload Quota Exceeded (429): {e}. Video saved locally at {video_path}.")
                return "QUOTA_EXCEEDED"
            raise e
        except HttpError as e:
            if e.resp.status == 429:
                print(f"⚠️ YouTube Daily Upload Quota Exceeded (429): {e}. Video saved locally at {video_path}.")
                return "QUOTA_EXCEEDED"
            raise e

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")
        
    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"🖼️ Setting custom thumbnail for Video ID '{video_id}'...")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path))
            ).execute()
            print("   ✅ Custom thumbnail updated successfully!")
        except Exception as e:
            print(f"   ⚠️ Could not set thumbnail for video {video_id}: {e}")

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

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 3.5+ MINS)
        print("\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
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
                if long_video_id != "QUOTA_EXCEEDED":
                    print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        print("\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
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
                if short_video_id != "QUOTA_EXCEEDED":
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
