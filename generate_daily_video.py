# Complete Overhauled generate_daily_video.py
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
from typing import Any, Dict, List, Optional, Tuple

import imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

socket.setdefaulttimeout(30)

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
from googleapiclient.errors import HttpError
try:
    from googleapiclient.errors import ResumableUploadError
except ImportError:
    ResumableUploadError = HttpError

from gTTS import gTTS

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

CONTENT_FORMATS: List[Dict[str, str]] = [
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
    long_title: str = Field(description="Catchy long video title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Snappy short video title ending with '#Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    long_script: str = Field(description="Full 3.5 to 4.0 minute spoken narration script (~420-500 words)")
    short_script: str = Field(description="Snappy 45-55 second spoken narration script (~110-130 words)")
    long_beats: List[VideoBeat] = Field(min_length=8, max_length=12)
    short_beats: List[VideoBeat] = Field(min_length=5, max_length=7)

_FONT_CACHE: Dict[Tuple[int, bool], Any] = {}

def load_font(size: int, bold: bool = False) -> Any:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    font_obj = None
    for path in candidates:
        if os.path.exists(path):
            try:
                font_obj = ImageFont.truetype(path, size=size)
                break
            except Exception:
                pass
    if font_obj is None:
        font_obj = ImageFont.load_default()
    _FONT_CACHE[key] = font_obj
    return font_obj

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = "".join(c for c in clean if 32 <= ord(c) <= 126 or c in ' \n\r\t')
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> List[str]:
    words = text.split()
    lines: List[str] = []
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

def load_history(history_path: Path) -> List[Dict[str, Any]]:
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []

def fallback_spec(slot_index: int, fmt: Dict[str, str], run_id: str, used_keys: set) -> Dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Systems (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Systems #Shorts | FutureTech AI Pulse",
            "A deep technical masterclass explaining why document chunking boundaries ruin RAG accuracy and how teams fix context loss.",
            (
                "Retrieval Augmented Generation systems live and die by the quality of their chunking strategy. "
                "When you split long documents, codebases, or policy manuals mid-sentence or mid-function, you strip away essential context before the language model ever sees it. "
                "In this masterclass breakdown, we analyze how bad chunk boundaries create hallucination traps in AI applications. "
                "First, fixed-size character chunking often cuts off critical qualifiers, definitions, and rule conditions. "
                "When a query retrieves an incomplete chunk, the LLM is forced to guess missing facts, producing confident errors. "
                "Second, semantic chunking and layout-aware parsing preserve structural integrity by respecting document headings, paragraphs, and code blocks. "
                "Third, hybrid search pairing dense vector embeddings with sparse keyword matching ensures both conceptual meaning and exact term matches are retrieved. "
                "To build reliable production RAG pipelines, always inspect the raw context entering your prompt template, mandate source citations, and test retrieval accuracy against messy real-world questions. "
                "Subscribe to FutureTech AI Pulse for practical, hype-free AI engineering architecture tutorials."
            ),
            (
                "Retrieval Augmented Generation only works as well as the chunks it retrieves. "
                "Splitting documents mid-sentence strips away critical context before the model ever sees it. "
                "Test chunk boundaries on real questions, inspect retrieved context, and enforce source citations. "
                "Follow FutureTech AI Pulse for practical AI engineering breakdowns."
            ),
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even the strongest LLMs."),
                ("FIXED-SIZE TRAPS", "Character slicing breaks definitions and logic."),
                ("USE SEMANTIC PARSING", "Respect headings, paragraphs, and code blocks."),
                ("HYBRID SEARCH POWER", "Combine vector embeddings with sparse keyword lookup."),
                ("INSPECT PROMPT CONTEXT", "Verify exactly what enters the LLM prompt."),
                ("MEASURE RETRIEVAL RECALL", "Benchmark chunks against real messy queries."),
                ("ENFORCE SOURCE CITATIONS", "Require grounded claims or safe abstentions."),
                ("PRODUCTION SAFEGUARDS", "Guard against context overflow and missing data."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting Any AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting Any AI Tool #Shorts | FutureTech AI Pulse",
            "A structured evaluation framework for engineering teams testing reliability, latency traps, and data privacy in new AI tools.",
            (
                "Every week brings shiny new AI framework releases and viral product demos promising instant workflow automation. "
                "However, moving from a polished launch demo to a dependable production system requires rigorous engineering evaluation. "
                "In this masterclass guide, we break down the three essential checks every team must run before adopting a new AI tool. "
                "Check number one is stress-testing reliability and latency under noisy inputs. Benchmark how the tool handles edge cases, corrupted data, and API rate limits during peak usage. "
                "Check number two is analyzing cost scaling and rate caps. Multi-step AI agent workflows can consume token budgets exponentially faster than traditional APIs. "
                "Check number three is auditing data retention, privacy settings, and zero-data-retention compliance. Confirm whether your prompts or user data will be stored for model training. "
                "By systematically verifying these three pillars, engineering teams prevent costly platform migration and security incidents. "
                "Subscribe to FutureTech AI Pulse for grounded AI system evaluations."
            ),
            (
                "New AI releases arrive every week with polished launch demos. "
                "Before relying on a tool in your workflow, test it on messy real inputs, check rate limits and token costs early, and review privacy settings. "
                "Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on messy real edge cases."),
                ("1. STRESS TEST LATENCY", "Measure speed and stability under heavy load."),
                ("2. COST SCALING CHECKS", "Audit token consumption before scaling up."),
                ("3. DATA PRIVACY AUDIT", "Review retention rules and training opt-outs."),
                ("VERIFY FALLBACK PATHS", "Ensure systems degrade gracefully when APIs fail."),
                ("BENCHMARK AGENT LOOPS", "Track step count and infinite loop risks."),
                ("EVALUATE ACCURACY SLIDE", "Monitor model performance over long runs."),
                ("PRODUCTION READINESS", "Document failure modes before deployment."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for real builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy and training settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power AI Search (Full Masterclass) | FutureTech AI Pulse",
            "How Vector Embeddings Power AI Search #Shorts | FutureTech AI Pulse",
            "An architectural masterclass on mathematical vector space, distance metrics, and hybrid retrieval techniques.",
            (
                "Vector embeddings serve as the foundational mathematical representation for modern AI search, memory, and retrieval. "
                "By converting text, code, or unstructured media into high-dimensional numerical vectors, systems capture underlying conceptual meaning rather than matching exact keywords. "
                "In this architectural explainer, we explore how dense vector space enables semantic similarity search across massive datasets. "
                "First, embedding models map semantically related phrases close together in vector space, allowing a search for legal liability to retrieve insurance risk documents automatically. "
                "Second, distance metrics like cosine similarity and Euclidean distance calculate how closely two concepts relate. "
                "Third, relying purely on vector search can lead to keyword blindspots. Pairing vector search with traditional sparse BM25 keyword indexing creates powerful hybrid retrieval systems. "
                "Mastering vector search fundamentals allows developers to build fast, accurate AI memory systems. "
                "Follow FutureTech AI Pulse for core AI architecture breakdowns."
            ),
            (
                "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic meaning. "
                "Instead of matching exact keywords, vector search connects related concepts across different phrasing. "
                "Pair semantic search with relevance checks for dependable results. Follow FutureTech AI Pulse."
            ),
            [
                ("MEANING AS VECTORS", "High-dimensional numbers that capture semantics."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing across vocabulary."),
                ("COSINE SIMILARITY", "Calculate angular distance between concepts."),
                ("HYBRID SEARCH POWER", "Combine vector embeddings with BM25 keyword search."),
                ("FILTER POOR MATCHES", "Set strict relevance thresholds before prompt ingestion."),
                ("RE-RANKING PIPELINES", "Refine top vector hits with cross-encoder models."),
                ("INDEX SCALING", "Use HNSW indexing for fast million-scale retrieval."),
                ("VECTOR DATABASE ARCHITECTURE", "Store and query embeddings efficiently at scale."),
                ("@FUTURETECHAI PULSE", "Core AI engineering concepts made clear."),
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
            "Mastering AI Context Window Engineering (Full Masterclass) | FutureTech AI Pulse",
            "Mastering AI Context Windows #Shorts | FutureTech AI Pulse",
            "A deep technical breakdown of context compression, system prompt design, and managing model attention limits.",
            (
                "As modern LLMs expand to million-token context windows, a common misconception is that prompt engineering is obsolete. "
                "In reality, context engineering—curating the exact structure, constraints, and reference facts inside the context window—is more critical than ever. "
                "In this masterclass breakdown, we analyze how context pollution degrades model performance and how engineers maintain high execution accuracy. "
                "First, context pollution occurs when irrelevant chat history, redundant data, or vague instructions distract the model's attention mechanism. "
                "Second, placing key rules and constraints at the beginning and end of the context window combats needle-in-a-haystack recall loss. "
                "Third, structured context formats like JSON, XML tags, or key-value schemas help models parse reference facts cleanly. "
                "By mastering context engineering, developers build deterministic, highly reliable AI workflows. "
                "Subscribe to FutureTech AI Pulse for advanced AI engineering tutorials."
            ),
            (
                "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, facts, and constraints available during generation. "
                "Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed clean context. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees dictates accuracy."),
                ("AVOID CONTEXT POLLUTION", "Remove irrelevant history and redundant text."),
                ("NEEDLE IN A HAYSTACK", "Place core constraints at prompt boundaries."),
                ("STRUCTURED FORMATS", "Use XML tags and JSON for unambiguous facts."),
                ("DYNAMIC CONTEXT PRUNING", "Trim chat history automatically as sessions grow."),
                ("SYSTEM INSTRUCTION CLARITY", "Define output boundaries and formatting rules."),
                ("EVALUATE ATTENTION LOSS", "Test recall on ultra-long context inputs."),
                ("RELIABLE AI WORKFLOWS", "Build deterministic agents with explicit context."),
                ("@FUTURETECHAI PULSE", "Clearer AI engineering workflows every day."),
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
            "4 Steps Before Automating AI Agent Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "A complete operational guide for building safe, deterministic AI agents with human checkpoints and automated fallbacks.",
            (
                "Automating business and software workflows with autonomous AI agents offers huge efficiency gains, but deploying ungoverned agents creates severe operational risks. "
                "In this masterclass tutorial, we outline the four mandatory steps required before granting an AI system automated execution power. "
                "Step one is standardizing manual process rules. Never automate a chaotic workflow; define exact inputs, expected outputs, and edge-case behaviors first. "
                "Step two is establishing strict schema verification. Validate every LLM output using strict JSON schemas or Pydantic models before triggering downstream API actions. "
                "Step three is embedding human-in-the-loop review checkpoints for high-stakes decisions like database writes or financial transactions. "
                "Step four is configuring deterministic fallback routines. When an AI tool fails or hits low confidence, the workflow should fall back safely to a human operator or default script. "
                "Follow these four pillars to build production-grade AI automation. "
                "Subscribe to FutureTech AI Pulse for steady, reliable AI engineering insights."
            ),
            (
                "Automating a task with AI works best after the underlying process is clear and predictable. "
                "Define valid output schemas, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. "
                "Start small and measure real accuracy. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("STANDARDIZE PROCESS FIRST", "Define exact rules before adding AI automation."),
                ("STRICT SCHEMA VALIDATION", "Verify outputs with Pydantic or JSON schemas."),
                ("HUMAN IN THE LOOP", "Keep review checkpoints on high-stakes actions."),
                ("DETERMINISTIC FALLBACKS", "Build automatic fail-safes for low confidence."),
                ("RATE LIMIT GOVERNANCE", "Cap API tool execution loops to prevent runaway costs."),
                ("AUDIT TRAIL LOGGING", "Log all agent actions and reasoning steps for review."),
                ("START WITH SMALL SCOPE", "Test automation on low-risk tasks before scaling."),
                ("PRODUCTION DEPENDABILITY", "Build resilient AI agents that fail safely."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation workflows."),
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
    fmt: Dict[str, str],
    recent_topics: List[str],
    run_id: str,
) -> Dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a comprehensive dual video content package for @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- short_title MUST end with '#Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "- long_script MUST be a 3.5 to 4.0 minute spoken narration script (~420 to 500 words total). Calm, factual, in-depth AI engineering tone.\n"
        "- short_script MUST be a snappy 45 to 55 second spoken narration script (~110 to 130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 7 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
    for g_model in gemini_models:
        for attempt in range(2):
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
                print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' attempt {attempt + 1} note: {e}")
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

    # Fallback to gTTS
    tts = gTTS(text=script_text.strip(), lang=lang, slow=False)
    tts.save(str(audio_path))

def get_audio_duration_seconds(audio_path: Path, script_text: str = "") -> float:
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
            val = float(proc.stdout.strip())
            if val > 1.0:
                return val
        except Exception:
            pass

    words = len(script_text.split()) if script_text else 200
    return max(15.0, float(words) / 2.2)

def build_viral_tags(title: str, is_short: bool = False) -> List[str]:
    base_tags = [
        "FutureTech AI Pulse",
        "Artificial Intelligence",
        "AI",
        "Machine Learning",
        "Software Engineering",
        "Tech Explainer",
        "AI News 2026",
    ]
    if is_short:
        base_tags.extend(["Shorts", "YTShorts", "TechShorts", "AIShorts"])
    else:
        base_tags.extend(["Masterclass", "Tutorial", "AI Architecture", "System Design", "Deep Dive"])
    
    clean_t = re.sub(r'[^a-zA-Z0-9\s]', '', title)
    for w in clean_t.split():
        if len(w) > 3 and w.lower() not in {"with", "that", "this", "from", "your", "have", "pulse"}:
            if w not in base_tags and len(base_tags) < 20:
                base_tags.append(w)
    return base_tags[:25]

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool,
    output_file: str
) -> None:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg = Image.new("RGB", (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(bg)

    accent = "#38BDF8" if is_short else "#FACC15"
    for r in range(min(width, height) // 2, 0, -20):
        alpha = int(25 * (1 - r / (min(width, height) // 2)))
        draw.ellipse(
            [width // 2 - r, height // 2 - r, width // 2 + r, height // 2 + r],
            fill=None,
            outline=(56, 189, 248, alpha)
        )

    draw.rectangle([0, 0, width, height], outline=accent, width=12 if is_short else 10)

    badge_font = load_font(32 if is_short else 28, bold=True)
    b_top = 160 if is_short else 60
    b_left = 60 if is_short else 70
    draw.rounded_rectangle([b_left, b_top, b_left + 450, b_top + 60], radius=12, fill="#1E293B", outline=accent, width=3)
    draw.text((b_left + 20, b_top + 12), badge_text.upper()[:28], fill="#FFFFFF", font=badge_font)

    t_font = load_font(58 if is_short else 54, bold=True)
    clean_title = re.sub(r'\|.*$', '', title_text).strip().upper()
    lines = wrap_text(draw, clean_title, t_font, width - (120 if is_short else 140))

    y = (height // 2 - 120) if is_short else 180
    for line in lines[:4]:
        draw.text((82 if is_short else 72, y + 4), line, fill="#000000", font=t_font)
        draw.text((80 if is_short else 70, y), line, fill="#FACC15" if "AI" in line or "RAG" in line else "#FFFFFF", font=t_font)
        y += 75 if is_short else 70

    brand_font = load_font(26, bold=True)
    draw.text((b_left, height - (140 if is_short else 70)), "FUTURETECH AI PULSE", fill="#94A3B8", font=brand_font)

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    bg.save(output_file, quality=95)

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

    title_font = load_font(52 if is_short else 48, bold=True)
    body_font = load_font(34 if is_short else 30, bold=False)
    tag_font = load_font(24, bold=True)
    small_font = load_font(20, bold=False)

    padding = 60 if is_short else 100
    draw.rounded_rectangle([padding, 100, width - padding, 180], radius=16, fill=card_bg, outline=accent_hex, width=3)
    header_title = f"FUTURETECH AI PULSE  •  {format_name.upper()}" if is_short else f"FUTURETECH AI PULSE  •  MASTERCLASS: {format_name.upper()}"
    draw.text((padding + 30, 124), header_title, fill="#F8FAFC", font=tag_font)
    
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - padding - 30 - (s_bbox[2] - s_bbox[0]), 124), step_label, fill=accent_hex, font=tag_font)

    card_top = 340 if is_short else 240
    card_bottom = height - (360 if is_short else 220)
    draw.rounded_rectangle([padding, card_top, width - padding, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([padding + 50, card_top + 50, padding + 150, card_top + 64], fill=accent_hex)

    y = card_top + 100
    for line in wrap_text(draw, headline, title_font, width - (padding * 2 + 100)):
        draw.text((padding + 50, y), line, fill="#FFFFFF", font=title_font)
        y += 68 if is_short else 62

    y += 30
    for line in wrap_text(draw, subtext, body_font, width - (padding * 2 + 100)):
        draw.text((padding + 50, y), line, fill="#CBD5E1", font=body_font)
        y += 48 if is_short else 42

    bar_x0, bar_x1 = padding + 50, width - (padding + 50)
    bar_y = card_bottom - 60
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    d_y = height - (240 if is_short else 140)
    for line in wrap_text(draw, disclosure, small_font, width - (padding * 2)):
        draw.text((padding, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

    return img

def render_silent_video(
    spec: Dict[str, Any],
    silent_video_path: Path,
    disclosure: str,
    total_duration: float,
    is_short: bool = False
) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats_key = "short_beats" if is_short else "long_beats"
    beats = spec.get(beats_key) or spec.get("beats") or [
        {"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without hype."}
    ]
    
    total_frames = int(max(15.0, total_duration) * fps)
    frames_per_beat = max(fps * 2, total_frames // len(beats))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=7)
    try:
        frame_count = 0
        for b_idx, beat in enumerate(beats):
            h_text = beat.get("headline", "AI ENGINEERING FOCUS")
            s_text = beat.get("subtext", "Practical system design.")
            for f_idx in range(frames_per_beat):
                frame_count += 1
                if frame_count > total_frames + fps * 2:
                    break
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI Pulse"),
                    headline=h_text,
                    subtext=s_text,
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=(f_idx + 1) / frames_per_beat,
                    is_short=is_short,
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
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"⚠️ YouTube OAuth initialization failed ({e})")

    client_secrets_raw = os.environ.get("YT_CLIENT_SECRETS_JSON", "").strip()
    token_raw = os.environ.get("YT_TOKEN_JSON", "").strip()
    if not client_secrets_raw or not token_raw:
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
    thumbnail_path: Optional[Path] = None
) -> Optional[str]:
    affiliate_footer = (
        "\n\n🎁 FREE RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = (
        f"{clean_desc[:3500]}{affiliate_footer}\n\n"
        "🤖 AI CONTENT DISCLAIMER: Synthetic narration and visual graphics generated for automated tech education."
    )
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
    
    try:
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            _, response = request.next_chunk()
        video_id = response.get("id", "")
        if not video_id:
            print(f"⚠️ YouTube upload returned no video id: {response}")
            return None

        if thumbnail_path and thumbnail_path.exists():
            try:
                print(f"   🎨 Setting custom thumbnail ({thumbnail_path.name}) for video ID '{video_id}'...")
                thumb_media = MediaFileUpload(str(thumbnail_path), mimetype="image/png")
                youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
                print("   ✅ Custom thumbnail applied successfully!")
            except Exception as t_err:
                print(f"   ⚠️ Thumbnail upload note: {t_err}")

        return video_id
    except (ResumableUploadError, HttpError) as u_err:
        print(f"⚠️ YouTube Upload API limit or error encountered: {u_err}")
        return None
    except Exception as exc:
        print(f"⚠️ YouTube Upload execution note: {exc}")
        return None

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
    if youtube_client is not None:
        print("✅ YouTube OAuth client authenticated successfully!")
    else:
        print("⚠️ YouTube OAuth credentials missing or unverified in environment. Rendered videos will be saved locally.")

    disclosure = "Synthetic visuals and AI voiceover/scripting used for educational explanation; no guaranteed outcomes."
    manifest: List[Dict[str, Any]] = []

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
                print(f"   [Slot {idx + 1}] Gemini API note ({exc}). Using full local fallback spec.")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 3.5+ MINS)
        print("\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script = spec.get("long_script", spec.get("spoken_script", ""))
        long_title = spec.get("long_title", spec.get("title", ""))
        long_audio_path = long_dir / "voiceover.mp3"
        
        generate_voiceover_mp3(long_script, long_audio_path, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio_path, long_script)
        print(f"   🎙️ Long Masterclass Voiceover duration: {long_duration:.1f} seconds (~{long_duration/60.0:.1f} mins)")

        long_silent_path = long_dir / "silent.mp4"
        render_silent_video(spec, long_silent_path, disclosure, long_duration, is_short=False)

        long_final_mp4 = long_dir / "video.mp4"
        mux_voiceover_into_mp4(long_silent_path, long_audio_path, long_final_mp4)

        thumb_long_path = long_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=long_title,
            badge_text=f"🎓 MASTERCLASS",
            visual_prompt=fmt["focus"],
            is_short=False,
            output_file=str(thumb_long_path)
        )

        long_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 LONG] Uploading '{long_title}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=long_title,
                    description=spec.get("summary_description", ""),
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                if long_video_id:
                    print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] Upload note: {exc}")

        # 2. YOUTUBE SHORT (9:16 VERTICAL, <= 58 SECONDS)
        print("\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script = spec.get("short_script", spec.get("spoken_script", ""))
        short_title = spec.get("short_title", spec.get("title", ""))
        short_audio_path = short_dir / "voiceover.mp3"

        generate_voiceover_mp3(short_script, short_audio_path, slot_index=idx)
        short_duration = min(58.0, get_audio_duration_seconds(short_audio_path, short_script))
        print(f"   🎙️ Short Voiceover duration: {short_duration:.1f} seconds")

        short_silent_path = short_dir / "silent.mp4"
        render_silent_video(spec, short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = short_dir / "video.mp4"
        mux_voiceover_into_mp4(short_silent_path, short_audio_path, short_final_mp4)

        thumb_short_path = short_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=short_title,
            badge_text=f"🔥 HOT SHORT",
            visual_prompt=fmt["focus"],
            is_short=True,
            output_file=str(thumb_short_path)
        )

        short_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 SHORT] Uploading '{short_title}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=short_title,
                    description=f"{spec.get('summary_description', '')}\n\n#Shorts #AINews #Tech #FutureTech",
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                if short_video_id:
                    print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] Upload note: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec.get("topic_key", f"topic_{idx}"),
            "long_title": long_title,
            "short_title": short_title,
            "format_key": fmt["key"],
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "long_youtube_id": long_video_id,
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)
        recent_topics.append(long_title)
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
