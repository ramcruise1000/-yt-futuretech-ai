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

# Global socket timeout to prevent hung network connections
socket.setdefaulttimeout(30)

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
from googleapiclient.errors import HttpError
from gtts import gTTS

try:
    from googleapiclient.errors import ResumableUploadError
except ImportError:
    ResumableUploadError = HttpError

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
    long_title: str = Field(description="YouTube title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video topic")
    long_script: str = Field(description="3.5-minute detailed spoken narration script (~420-500 words)")
    short_script: str = Field(description="50-second snappy spoken narration script (~110-130 words)")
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
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", str(text), flags=re.IGNORECASE)
    clean = "".join(c for c in clean if 32 <= ord(c) <= 126 or ord(c) == 10).strip()
    clean = re.sub(r"\s+", " ", clean)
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

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "How splitting documents mid-sentence strips away critical context before the LLM sees it, and how leading AI engineering teams fix chunk boundaries.",
            "Welcome to FutureTech AI Pulse. Today we break down one of the most common failure modes in production Retrieval-Augmented Generation systems: naive document chunking. When you build a RAG pipeline, your vector search relies entirely on how source documents are split into manageable text chunks. If your ingestion script splits a legal rule, API specification, or compliance requirement right down the middle, the semantic vector embedding loses its context. When a user asks a technical question, vector search retrieves a truncated snippet that fails to answer the query accurately. Even the most capable AI model cannot reconstruct unprovided context. To build robust RAG systems, AI engineers must enforce semantic chunking based on natural document boundaries, inspect retrieved passages in audit logs, and require explicit source citations in model prompts. By implementing structure-aware splitting, testing boundary cases, and evaluating retrieval metrics, engineering teams ensure high accuracy across enterprise knowledge bases. Subscribe to FutureTech AI Pulse for practical AI engineering breakdowns.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy mid-sentence stripped away critical context before the model ever saw it. Test chunk boundaries on real questions, inspect retrieved passages, and require source citations. Follow FutureTech AI Pulse for practical AI engineering breakdowns.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule strips context from RAG."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even state-of-the-art models."),
                ("NAIVE SPLITTING RISKS", "Fixed token splits cut off vital clauses."),
                ("SEMANTIC BOUNDARY SPLITTING", "Use headers and code blocks as break points."),
                ("INSPECT SOURCE PASSAGES", "Log exact context injected into prompt."),
                ("MEASURE RETRIEVAL ACCURACY", "Evaluate hit rate and precision on test sets."),
                ("ENFORCE CITATION CONSTRAINTS", "Require exact passage citations in answers."),
                ("HANDLE OVERLAPPING CONTEXT", "Add context overlap windows to preserve meaning."),
                ("AUDIT FAILED QUERIES", "Analyze missing contexts from real user logs."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS CEILING", "Bad chunks limit strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify context entering prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ],
        ),
        (
            "ai_evaluations_production_checklist",
            "3 Checks Before Adopting New AI Tools (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting New AI Tools #Shorts | FutureTech AI Pulse",
            "Practical checks for reliability, rate limit economics, and data retention settings when evaluating new enterprise AI releases.",
            "New AI releases arrive every week with polished demos and viral benchmarks. Before relying on a tool in your production workflow, engineering teams must conduct three critical checks. First, evaluate reliability and latency on messy, real-world inputs rather than curated vendor examples. Test edge cases, prompt variations, and system degradation during peak traffic. Second, analyze usage limits and pricing tiers early. Hidden rate caps and token cost multipliers can turn a viable prototype into an unsustainable line item as usage scales. Third, audit data retention policies and security settings. Confirm whether your inputs are stored, logged, or used for downstream model retraining. Rigorous testing prevents costly rework and security vulnerabilities. Subscribe to FutureTech AI Pulse for grounded AI evaluation frameworks.",
            "New AI releases arrive every week with polished demos. Before relying on a tool in your workflow, test it on messy real inputs, check rate limits and pricing tiers, and review data retention settings. Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse for grounded updates.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your messy real-world edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy under stress."),
                ("2. LIMITS & PRICING TIERS", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION AUDIT", "Confirm privacy and model training settings."),
                ("BENCHMARK EDGE CASES", "Evaluate failure modes on tough user inputs."),
                ("VERIFY VENDOR CLAIMS", "Reproduce claimed benchmarks independently."),
                ("ESTABLISH FALLBACK PATHS", "Design grace degraded modes for outages."),
                ("MONITOR RUNTIME COSTS", "Track latency and token consumption per call."),
                ("GOVERNANCE & COMPLIANCE", "Ensure regulatory compliance before launch."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for real builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps early."),
                ("3. DATA RETENTION", "Confirm privacy settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
        ),
        (
            "vector_embeddings_semantic_search",
            "How Vector Embeddings Power AI Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "A clear engineering breakdown of vector embeddings, distance metrics, and hybrid search architectures.",
            "Welcome to FutureTech AI Pulse. Today we explore vector embeddings—the foundational technology enabling modern semantic search and RAG systems. Text embeddings convert words, code, and documents into high-dimensional numerical vectors where distance correlates with conceptual similarity. Unlike traditional keyword matching, which fails when users phrase questions using different vocabulary, vector search identifies related meaning across vast datasets. Systems measure distance using cosine similarity or Euclidean metrics to retrieve conceptually relevant passages in milliseconds. However, pure vector search can miss exact code snippets or part numbers. Leading architectures combine vector search with keyword-based BM25 in a hybrid search pipeline. Follow FutureTech AI Pulse for deep technical breakdowns.",
            "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic similarity. Instead of matching exact keywords, vector search connects related concepts across different wording. Pair semantic search with keyword relevance checks for dependable results. Follow FutureTech AI Pulse.",
            [
                ("MEANING AS HIGH-DIM VECTORS", "Numerical arrays capturing semantic meaning."),
                ("CONCEPTS OVER KEYWORDS", "Connect related phrasing across vocabularies."),
                ("DISTANCE = SIMILARITY", "Cosine distance measures conceptual overlap."),
                ("HYBRID SEARCH ARCHITECTURES", "Combine sparse BM25 and dense vector search."),
                ("RE-RANKING FOR ACCURACY", "Use cross-encoders to refine top results."),
                ("INDEXING AT SCALE", "HNSW graphs enable millisecond vector search."),
                ("OPTIMIZING EMBEDDING DIMS", "Select optimal vector dimension sizes."),
                ("HANDLING MULTILINGUAL TEXT", "Map cross-lingual concepts into single space."),
                ("EVALUATING SEARCH QUALITY", "Measure Mean Reciprocal Rank on test sets."),
                ("@FUTURETECHAI PULSE", "Core AI engineering concepts explained."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers capturing similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing naturally."),
                ("DISTANCE = SIMILARITY", "Related items sit near in vector space."),
                ("HYBRID SEARCH PIPELINES", "Pair vector search with exact keywords."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
        ),
        (
            "context_engineering_system_prompts",
            "Mastering Context Engineering for AI (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "Why explicit instruction design, contextual grounding, and structural constraints beat prompt tricks in enterprise AI.",
            "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, reference facts, and constraints available during model generation. Vague system prompts and cluttered conversation history lead to hallucinations, broken formatting, and unpredictable outputs. Professional AI engineers format context cleanly, place system rules at top and bottom positions where model attention is strongest, and strictly limit context windows to relevant information. Keep system instructions explicit, define exact output schemas, and provide few-shot examples for structured data tasks. Follow FutureTech AI Pulse for practical workflows.",
            "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, reference facts, and constraints available during generation. Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed only relevant context. Follow FutureTech AI Pulse.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees determines behavior."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and prompt noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output boundaries and schemas early."),
                ("FEW-SHOT EXAMPLES WORK", "Provide reference inputs and desired outputs."),
                ("ATTENTION HEAD DYNAMICS", "Place key constraints at start and end."),
                ("ENFORCE STRUCTURAL SCHEMA", "Require JSON or typed output schemas."),
                ("DYNAMIC CONTEXT PRUNING", "Summarize or drop stale turn history."),
                ("GROUND IN VERIFIED FACTS", "Inject authoritative knowledge into context."),
                ("TEST PROMPT STABILITY", "Evaluate variance across temperature settings."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows for software teams."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "Model context determines accuracy."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries."),
                ("ITERATE WITH EXAMPLES", "Refine context using real test cases."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
        ),
        (
            "safe_workflow_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "A practical guide to standardizing manual steps, quality benchmarks, human checkpoints, and fallbacks before delegating tasks to AI.",
            "Automating business workflows with AI agents works best after the underlying manual process is clear, structured, and predictable. Before deploying autonomous steps into production, engineering teams must follow four guidelines. First, standardize manual execution steps so the AI operates on clean inputs. Second, define clear validation criteria to automatically score output quality. Third, maintain human review checkpoints for high-stakes actions, financial transactions, or customer communications. Fourth, build robust fallbacks and exception handlers for tool failures or low-confidence predictions. Start small, measure accuracy, and scale safely. Subscribe to FutureTech AI Pulse.",
            "Automating a task with AI works best after the underlying process is clear and predictable. Define what a valid output looks like, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. Start small and measure real accuracy. Subscribe to FutureTech AI Pulse.",
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set unambiguous rules for valid outputs."),
                ("HUMAN-IN-THE-LOOP CHECKPOINTS", "Review high-stakes actions before execution."),
                ("BUILD ROBUST FALLBACKS", "Plan for API outages or low confidence."),
                ("MEASURE STEP-BY-STEP ACCURACY", "Track error rates at every pipeline stage."),
                ("LOG ALL AGENT ACTIONS", "Maintain audit trails for system decisions."),
                ("SET RATE & BUDGET CAPS", "Prevent infinite loops and runaway costs."),
                ("ITERATIVE ROLLOUT STRATEGY", "Test on non-critical workflows first."),
                ("MONITOR SYSTEM DRIFT", "Detect performance changes over time."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps first."),
                ("DEFINE QUALITY CRITERIA", "Set clear standards for outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes actions."),
                ("BUILD A FALLBACK", "Plan for outages or low confidence."),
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
    client: genai.Client,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a comprehensive dual video package for YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these topics: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- long_script MUST be a detailed 3.5-minute spoken script (~420-500 words).\n"
        "- short_script MUST be a snappy 50-second spoken script (~110-130 words).\n"
        "- long_beats MUST contain 10-12 visual beats.\n"
        "- short_beats MUST contain 5-7 visual beats.\n"
        "- Tone: Calm, accurate, practical AI engineering focus without clickbait or hype.\n"
    )
    
    gemini_models = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash"
    ]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                print(f"   [Slot #{slot_index + 1}] Trying Gemini model '{g_model}'...")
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

    raise RuntimeError("All Gemini model API attempts failed.")

def prepare_speech_text(text: str) -> str:
    if not text:
        return ""
    clean = str(text)
    replacements = {
        r"\bAI\b": "A.I.",
        r"\bOpenAI\b": "Open A.I.",
        r"\bAPI\b": "A.P.I.",
        r"\bGPUs\b": "G.P.U.s",
        r"\bGPU\b": "G.P.U.",
        r"\bLLMs\b": "L.L.M.s",
        r"\bLLM\b": "L.L.M.",
        r"\bGPT\b": "G.P.T.",
        r"\bRAG\b": "R.A.G.",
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
            print(f"   ⚠️ Edge TTS note ({voice}): {e}. Fallback to gTTS...")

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
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(48 if is_short else 54, bold=True)
    brand_font = load_font(24 if is_short else 28, bold=True)

    # Glowing Border
    border_color = (56, 189, 248) if is_short else (244, 63, 94)
    draw.rectangle([10, 10, width - 10, height - 10], outline=border_color, width=8)

    # Badge Pill
    badge_y = 60 if is_short else 50
    draw.rounded_rectangle([50, badge_y, width - 50, badge_y + 70], radius=16, fill=border_color)
    draw.text((70, badge_y + 16), badge_text.upper(), fill=(255, 255, 255), font=badge_font)

    # Title Box
    title_y = 180 if is_short else 150
    draw.rounded_rectangle([40, title_y, width - 40, title_y + (600 if is_short else 450)], radius=24, fill=card_bg, outline=border_color, width=3)

    clean_title = sanitize_text(title_text).replace("#Shorts", "").replace("(Full Masterclass)", "").replace("| FutureTech AI Pulse", "").strip()
    lines = wrap_text(draw, clean_title, title_font, width - 120)
    
    y = title_y + 40
    for line in lines[:5]:
        # Drop shadow
        draw.text((64, y + 4), line, fill=(0, 0, 0), font=title_font)
        draw.text((60, y), line, fill="#FACC15", font=title_font)
        y += 65

    # Footer Brand tag
    footer_y = height - 100
    draw.text((60, footer_y), "FUTURETECH AI PULSE", fill="#94A3B8", font=brand_font)

    img.save(output_file, quality=95)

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

    title_font = load_font(48 if is_short else 44, bold=True)
    body_font = load_font(30 if is_short else 28, bold=False)
    tag_font = load_font(22, bold=True)
    small_font = load_font(18, bold=False)

    top_y0, top_y1 = (100, 170) if is_short else (50, 110)
    draw.rounded_rectangle([50, top_y0, width - 50, top_y1], radius=14, fill=card_bg, outline=accent_hex, width=2)
    label_text = f"FUTURETECH AI PULSE  •  {format_name.upper()}"
    draw.text((70, top_y0 + 16), label_text, fill="#F8FAFC", font=tag_font)
    
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 70 - (s_bbox[2] - s_bbox[0]), top_y0 + 16), step_label, fill=accent_hex, font=tag_font)

    card_top = 220 if is_short else 140
    card_bottom = height - 180 if is_short else height - 120
    draw.rounded_rectangle([50, card_top, width - 50, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=3)
    draw.rectangle([90, card_top + 40, 170, card_top + 50], fill=accent_hex)

    y = card_top + 80
    for line in wrap_text(draw, headline, title_font, width - 180):
        draw.text((90, y), line, fill="#FFFFFF", font=title_font)
        y += 56

    y += 25
    for line in wrap_text(draw, subtext, body_font, width - 180):
        draw.text((90, y), line, fill="#CBD5E1", font=body_font)
        y += 40

    bar_x0, bar_x1 = 90, width - 90
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    d_y = height - 120 if is_short else height - 80
    for line in wrap_text(draw, disclosure, small_font, width - 120):
        draw.text((50, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 22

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
    beats_key = "short_beats" if is_short else "long_beats"
    beats = spec.get(beats_key) or spec.get("beats") or [{"headline": "PRACTICAL AI", "subtext": "Grounded AI engineering."}]
    
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=7)
    try:
        for b_idx, beat in enumerate(beats):
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI Breakdown"),
                    headline=beat.get("headline", ""),
                    subtext=beat.get("subtext", ""),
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
            ffmpeg_bin = None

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
    subprocess.run(cmd, check=True)

def build_viral_tags(title_text: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "Artificial Intelligence", "AI", "Tech Explainer", "Machine Learning", "Software Engineering"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts"])
    else:
        base_tags.extend(["Masterclass", "Tutorial", "AI Development", "Architecture"])
    return base_tags[:15]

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
            print("   ✅ YouTube OAuth client authenticated successfully!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube OAuth initialization failed ({e})")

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
) -> str | None:
    affiliate_footer = (
        "\n\n🎁 RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ YouTube Growth Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ DISCLOSURE:\n"
        "This channel features affiliate links. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT TRANSPARENCY: Synthetic visuals and voiceover generated for automated news and education."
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
            raise RuntimeError(f"YouTube upload returned no video id: {response}")

        # Set custom thumbnail if provided
        if thumbnail_path and thumbnail_path.exists():
            try:
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path))
                ).execute()
                print(f"   🖼️ Custom thumbnail set for video {video_id}")
            except Exception as t_err:
                print(f"   ⚠️ Custom thumbnail upload skipped: {t_err}")

        return video_id
    except (ResumableUploadError, HttpError) as exc:
        print(f"   ⚠️ YouTube Daily Upload Quota Exceeded or API Limit hit ({exc}). Video preserved locally.")
        return None
    except Exception as exc:
        print(f"   ⚠️ YouTube upload error: {exc}")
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

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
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
                if long_video_id:
                    print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload skipped/failed: {exc}")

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
                    description=f"{spec['summary_description']} #Shorts #AINews #Tech #FutureTech",
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                if short_video_id:
                    print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload skipped/failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec.get("topic_key", f"topic_{idx}"),
            "long_title": long_title_text,
            "short_title": short_title_text,
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "youtube_long_id": long_video_id,
            "youtube_short_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
        used_keys.add(entry["topic_key"])
        history.append(entry)

    # Save updated history
    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n🎉 ALL 10 DAILY VIDEOS (5 LONGS + 5 SHORTS) PROCESSED SUCCESSFULLY! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()