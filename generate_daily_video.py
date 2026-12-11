import datetime as dt
import json
import math
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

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
    long_title: str = Field(description="Widescreen title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Vertical Short title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    long_script: str = Field(description="3.5-minute spoken narration script (~420-500 words total)")
    short_script: str = Field(description="50-second spoken narration script (~110-130 words total)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6)

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cache_key = (size, bold)
    if cache_key in _FONT_CACHE:
        return _FONT_CACHE[cache_key]

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size=size)
                _FONT_CACHE[cache_key] = font
                return font
            except Exception:
                pass

    font = ImageFont.load_default()
    _FONT_CACHE[cache_key] = font
    return font

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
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

def build_viral_tags(title_text: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "Artificial Intelligence", "AI", "Tech Explainer"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "Machine Learning", "AI Architecture", "Software Engineering", "Deep Learning"])

    words = re.findall(r'\b[A-Za-z]{4,}\b', title_text)
    keywords = [w.capitalize() for w in words if w.lower() not in {"futuretech", "pulse", "masterclass", "shorts", "full", "with", "from", "that", "this"}]
    
    combined = list(dict.fromkeys(base_tags + keywords))
    return combined[:15]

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
            (
                "Welcome to FutureTech AI Pulse. In today's masterclass breakdown, we are exploring why bad document chunking destroys Retrieval-Augmented Generation accuracy in production AI systems. "
                "When you build a RAG pipeline, raw text documents must be divided into smaller chunks before generating vector embeddings. "
                "However, naive character-based or line-based splitters frequently slice critical rules, code blocks, or policy constraints directly in half. "
                "When a query enters the retrieval engine, the similarity search pulls back only a fraction of the necessary rule, leaving out vital context. "
                "The neural model then receives incomplete information in its system prompt, resulting in subtle hallucinations or confident misstatements. "
                "To fix this architectural flaw, senior AI engineers implement semantic chunking, boundary-aware parsing, and sliding window overlaps. "
                "Semantic chunking respects document structure such as headers, code functions, and bullet points, keeping related statements intact. "
                "Furthermore, pairing vector similarity search with a re-ranking model ensures that only high-density, contextually complete passages reach the prompt. "
                "Always inspect your retrieved chunks on difficult edge-case queries, enforce strict source citations, and require your model to abstain when context is missing. "
                "Subscribe to FutureTech AI Pulse for practical, grounded AI engineering masterclasses without the hype."
            ),
            "Why bad document chunking breaks RAG retrieval accuracy and how AI teams fix chunk boundaries. Test chunks on real edge cases, inspect retrieved passages, and require source citations. Subscribe to FutureTech AI Pulse!",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence strips vital context."),
                ("RETRIEVAL SETS THE CEILING", "Incomplete chunks limit even strong models."),
                ("NAIVE SPLITTING RISKS", "Character counts ignore document rules."),
                ("SEMANTIC PARSING FIX", "Respect headers, code blocks, and bullets."),
                ("SLIDING WINDOW OVERLAPS", "Preserve context across chunk seams."),
                ("INSPECT RETRIEVED CHUNKS", "Verify what context enters the prompt."),
                ("RE-RANKING PASSAGES", "Filter out low-density vector matches."),
                ("ENFORCE CITATION RULES", "Require models to cite sources directly."),
                ("ABSTAIN WHEN MISSING", "Prevent hallucinations when data lacks."),
                ("GROUNDED AI PIPELINES", "Reliable engineering over prompt tricks."),
                ("TEST REAL EDGE CASES", "Evaluate performance on messy inputs."),
                ("@FUTURETECHAI PULSE", "Practical AI architecture breakdown."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops vital context."),
                ("SEMANTIC PARSING FIX", "Keep document rules intact."),
                ("INSPECT RETRIEVED CHUNKS", "Verify context before generation."),
                ("ENFORCE CITATIONS", "Require grounded answers always."),
                ("@FUTURETECHAI PULSE", "Practical AI systems breakdown."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Tool #Shorts | FutureTech AI Pulse",
            "Practical checks for reliability, usage limits, latency, and data retention when evaluating new AI releases.",
            (
                "Welcome to FutureTech AI Pulse. Every week brings a flood of new AI tool launches boasting impressive demo highlights. "
                "However, transitioning an AI model from a polished vendor video into production requires rigorous engineering evaluation. "
                "First, evaluate reliability and latency under degraded conditions. Test the tool against messy, real-world edge cases rather than curated sample prompts. "
                "Second, scrutinize rate caps, API pricing tiers, and scaling bottlenecks. Unexpected token costs or quota throttle limits can stall business operations overnight. "
                "Third, perform a thorough data security and retention audit. Verify whether your input data is logged, shared with third parties, or used for model training. "
                "Establishing clear benchmarking criteria early prevents costly architectural rework later. "
                "Subscribe to FutureTech AI Pulse for steady, practical AI adoption guides."
            ),
            "Three critical evaluation steps before adopting any AI tool in production: test real edge cases, audit rate caps and token pricing, and review privacy settings. Subscribe to FutureTech AI Pulse!",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Evaluate tools on messy real inputs."),
                ("1. LATENCY & RELIABILITY", "Measure speed and accuracy under load."),
                ("TEST TOUGH EDGE CASES", "Avoid relying on vendor demo samples."),
                ("2. LIMITS & COST SCALING", "Audit rate caps and token pricing early."),
                ("PREVENT RATE THROTTLING", "Plan for peak traffic bottlenecks."),
                ("3. DATA PRIVACY AUDIT", "Review retention and training settings."),
                ("PROTECT PROPRIETARY DATA", "Confirm privacy policies before deployment."),
                ("BENCHMARK COMPARISONS", "Track output consistency across runs."),
                ("HUMAN IN THE LOOP", "Keep review checkpoints on key tasks."),
                ("BUILD FALLBACK ROUTES", "Maintain backups during API outages."),
                ("MEASURED ADOPTION", "Systematic testing over impulsive hype."),
                ("@FUTURETECHAI PULSE", "Actionable AI engineering guides."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on messy real inputs."),
                ("1. LATENCY & RELIABILITY", "Measure speed under heavy load."),
                ("2. PRICING & LIMITS", "Audit rate caps and scaling costs."),
                ("3. DATA PRIVACY AUDIT", "Confirm retention settings early."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for teams."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "A clear breakdown of how high-dimensional vector embeddings represent meaning for AI search and retrieval.",
            (
                "Welcome to FutureTech AI Pulse. Today we are breaking down how vector embeddings transform unstructured text into mathematical representations of meaning. "
                "Traditional search engines rely on exact keyword matching, which fails when users query concepts using different phrasing or terminology. "
                "Embeddings solve this limitation by projecting text, code, or media into dense mathematical vector spaces containing hundreds of dimensions. "
                "Words and sentences with similar conceptual meanings sit closer together in this vector space, measured by cosine similarity or Euclidean distance. "
                "During retrieval, vector databases compare query vectors against stored document embeddings in milliseconds, returning semantically relevant content. "
                "Pairing vector search with keyword hybrid search and re-ranking yields production-grade retrieval accuracy. "
                "Subscribe to FutureTech AI Pulse for deep dives into fundamental AI concepts."
            ),
            "How high-dimensional vector embeddings capture semantic meaning beyond simple keyword search. Learn how vector distance enables intelligent AI retrieval. Subscribe to FutureTech AI Pulse!",
            [
                ("MEANING AS VECTORS", "Numbers representing concept similarity."),
                ("BEYOND KEYWORD MATCHES", "Connect related ideas across phrasing."),
                ("HIGH DIMENSIONAL SPACE", "Dense vectors across hundreds of axes."),
                ("COSINE SIMILARITY", "Mathematical distance reveals relatedness."),
                ("VECTOR RETRIEVAL", "Locate matching passages in milliseconds."),
                ("HYBRID SEARCH STRATEGY", "Combine sparse keywords with dense vectors."),
                ("RE-RANKING MATTERS", "Fine-tune candidate passages for context."),
                ("REDUCE SEARCH NOISE", "Filter out weak distance matches early."),
                ("EMBEDDING MODEL CHOICE", "Match embedding dimensions to your domain."),
                ("SCALABLE VECTOR DB", "Store and query millions of embeddings."),
                ("CORE AI FOUNDATION", "Empower intelligent retrieval systems."),
                ("@FUTURETECHAI PULSE", "Fundamental AI concepts simplified."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers capturing concept similarity."),
                ("BEYOND KEYWORDS", "Match related concepts, not exact words."),
                ("COSINE SIMILARITY", "Distance measures semantic closeness."),
                ("HYBRID RETRIEVAL", "Combine keyword search with vectors."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made clear."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "Why providing clean system instructions, relevant facts, and clear output constraints outperforms prompt tricks.",
            (
                "Welcome to FutureTech AI Pulse. Reliable AI performance relies far more on structured context engineering than clever prompt tricks. "
                "Context engineering is the practice of designing the exact instructions, reference data, and behavioral constraints available to an AI model. "
                "Cluttered chat histories and vague system prompts degrade reasoning clarity and increase model drift. "
                "Keep system prompts explicit, prune irrelevant message history, and inject only vetted, high-density context into the prompt window. "
                "Specify clear negative constraints and output formatting rules to ensure consistent downstream processing. "
                "Iterate on your context design using real test inputs and structured evaluation benchmarks. "
                "Subscribe to FutureTech AI Pulse for actionable AI engineering breakdowns."
            ),
            "Why structured context engineering outperforms prompt tricks. Prune irrelevant history, supply clean reference data, and state explicit constraints. Subscribe to FutureTech AI Pulse!",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees dictates accuracy."),
                ("CUT CONTEXT CLUTTER", "Prune historical noise and irrelevant facts."),
                ("EXPLICIT SYSTEM RULES", "Define role boundaries and expectations."),
                ("STATE CONSTRAINTS EARLY", "Specify formatting rules and restrictions."),
                ("HIGH-DENSITY FACTS", "Feed clean, curated reference context."),
                ("PREVENT MODEL DRIFT", "Maintain predictable system behavior."),
                ("NEGATIVE CONSTRAINTS", "Tell the model what to avoid explicitly."),
                ("STRUCTURED EXAMPLES", "Guide output styles with concrete samples."),
                ("EVALUATE WITH BENCHMARKS", "Test context rules against real queries."),
                ("ITERATIVE REFINEMENT", "Continuously improve context inputs."),
                ("PRODUCTION STABILITY", "Consistent output for automated workflows."),
                ("@FUTURETECHAI PULSE", "Clearer AI engineering workflows."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees dictates accuracy."),
                ("CUT CONTEXT CLUTTER", "Remove historical noise and fluff."),
                ("STATE CONSTRAINTS EARLY", "Define output boundaries explicitly."),
                ("PRODUCTION STABILITY", "Consistent results for workflows."),
                ("@FUTURETECHAI PULSE", "Practical AI engineering guides."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "How to validate manual processes, quality criteria, human review, and fallback paths before automating with AI.",
            (
                "Welcome to FutureTech AI Pulse. Automating business workflows with AI agents works best after the underlying process is predictable. "
                "Step one: Standardize manual steps and clarify decision rules before introducing autonomous models. "
                "Step two: Define unambiguous quality criteria for valid outputs, establishing automated validation checks. "
                "Step three: Retain human review checkpoints for high-stakes actions such as financial transactions or external communications. "
                "Step four: Build robust fallback mechanisms for API timeouts or low-confidence model responses. "
                "Starting with small, verifiable automation steps builds steady organizational trust. "
                "Subscribe to FutureTech AI Pulse for reliable AI implementation strategies."
            ),
            "Four essential steps before automating workflows with AI: standardize manual rules, set quality criteria, keep human review, and build fallback routes. Subscribe to FutureTech AI Pulse!",
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("1. DEFINE PROCESS RULES", "Eliminate ambiguity in manual workflows."),
                ("2. QUALITY CRITERIA", "Set unambiguous standards for valid outputs."),
                ("AUTOMATED VALIDATION", "Check response schemas automatically."),
                ("3. HUMAN CHECKPOINTS", "Review high-stakes actions before execution."),
                ("PREVENT UNINTENDED ACTIONS", "Keep human oversight on critical steps."),
                ("4. BUILD FALLBACK ROUTES", "Plan for API downtime or low confidence."),
                ("GRACEFUL DEGRADATION", "Maintain system stability during failures."),
                ("MEASURE REAL ACCURACY", "Track error rates on production data."),
                ("START WITH SMALL SCOPE", "Expand automation as confidence grows."),
                ("BUILD TRUSTED SYSTEMS", "Reliable workflows over hasty automation."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize steps before adding AI."),
                ("1. DEFINE PROCESS RULES", "Clear decision rules prevent errors."),
                ("2. QUALITY CRITERIA", "Set unambiguous standards for outputs."),
                ("3. HUMAN CHECKPOINTS", "Review high-stakes actions first."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
        ),
    ]
    
    selected_topic = base_topics[slot_index % len(base_topics)]
    topic_key, long_title, short_title, desc, long_script, short_script, raw_long_beats, raw_short_beats = selected_topic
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
        f"You are creating a comprehensive dual video content package for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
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
                print(f"   ✅ Gemini ({g_model}) spec generated successfully!")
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

    try:
        words = len(audio_path.stem.split("_"))
        return max(20.0, float(words) * 0.4)
    except Exception:
        return 30.0

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (10, 15, 30)
    card_bg = (30, 41, 59)
    border_color = (244, 63, 94) if is_short else (56, 189, 248)

    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59), width=1)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59), width=1)

    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(54 if is_short else 64, bold=True)

    if is_short:
        draw.rounded_rectangle([60, 160, width - 60, 240], radius=18, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((90, 182), f"🔥 {badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        draw.rounded_rectangle([60, 400, width - 60, height - 300], radius=24, fill=(15, 23, 42, 235), outline=border_color, width=4)
        y = 440
        for line in wrap_text(draw, title_text, title_font, width - 180):
            draw.text((92, y+2), line, fill="#000000", font=title_font)
            draw.text((90, y), line, fill="#FACC15", font=title_font)
            y += 70
    else:
        draw.rounded_rectangle([80, 70, 700, 140], radius=16, fill=(56, 189, 248), outline=(255, 255, 255), width=3)
        draw.text((110, 90), f"🎓 {badge_text.upper()}", fill="#0F172A", font=badge_font)

        draw.rounded_rectangle([80, 180, width - 180, height - 120], radius=24, fill=(15, 23, 42), outline=border_color, width=5)
        y = 220
        for line in wrap_text(draw, title_text, title_font, width - 260):
            draw.text((122, y+3), line, fill="#000000", font=title_font)
            draw.text((120, y), line, fill="#FFFFFF", font=title_font)
            y += 76

    draw.rectangle([0, 0, width-1, height-1], outline=border_color, width=10)
    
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

    title_font = load_font(48 if is_short else 54, bold=True)
    body_font = load_font(30 if is_short else 34, bold=False)
    tag_font = load_font(24 if is_short else 26, bold=True)
    small_font = load_font(20 if is_short else 22, bold=False)

    margin = 60 if is_short else 100
    draw.rounded_rectangle([margin, 100, width - margin, 180], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((margin + 30, 124), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - margin - 30 - (s_bbox[2] - s_bbox[0]), 124), step_label, fill=accent_hex, font=tag_font)

    card_top = 260 if is_short else 240
    card_bottom = height - 260 if is_short else height - 200
    draw.rounded_rectangle([margin, card_top, width - margin, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([margin + 40, card_top + 50, margin + 140, card_top + 64], fill=accent_hex)

    y = card_top + 100
    for line in wrap_text(draw, headline, title_font, width - (margin * 2) - 80):
        draw.text((margin + 40, y), line, fill="#FFFFFF", font=title_font)
        y += 64 if is_short else 70

    y += 30
    for line in wrap_text(draw, subtext, body_font, width - (margin * 2) - 80):
        draw.text((margin + 40, y), line, fill="#CBD5E1", font=body_font)
        y += 44 if is_short else 48

    bar_x0, bar_x1 = margin + 40, width - margin - 40
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    d_y = height - 180 if is_short else height - 140
    for line in wrap_text(draw, disclosure, small_font, width - (margin * 2)):
        draw.text((margin, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or [
        {"headline": "PRACTICAL AI ENGINEERING", "subtext": "Grounded breakdowns without the hype."}
    ]
    
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))
    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    
    try:
        for b_idx, beat in enumerate(beats):
            sampled_frames: list[np.ndarray] = []
            sample_steps = 5
            for s in range(sample_steps):
                prog = (s + 1) / sample_steps
                frame_img = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI PULSE"),
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short,
                )
                sampled_frames.append(np.array(frame_img.convert("RGB")))

            for f_idx in range(frames_per_beat):
                s_idx = min(sample_steps - 1, int((f_idx / frames_per_beat) * sample_steps))
                writer.append_data(sampled_frames[s_idx])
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
        print("   ⚠️ YouTube OAuth credentials missing or incomplete in environment secrets. Skipping live upload.")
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
        print("   ✅ YouTube OAuth client authenticated via JSON secrets!")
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
        "\n\n📚 FUTURETECH AI PULSE RESOURCES:\n"
        "Explore practical AI engineering guides, architecture breakdowns, and tech tutorials."
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."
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
            print(f"   ⚠️ Upload chunk warning ({exc}). Retry {retries}/{max_retries}...")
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
                print(f"🚀 [Slot #{idx + 1}/5 LONG] Uploading '{long_title_text}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=long_title_text,
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot #{idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot #{idx + 1}/5 LONG] YouTube upload failed: {exc}")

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
                print(f"🚀 [Slot #{idx + 1}/5 SHORT] Uploading '{short_title_text}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=short_title_text,
                    description=f"{spec['summary_description']}\n\n#Shorts #AINews #Tech #FutureTech",
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                print(f"🎉 [Slot #{idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot #{idx + 1}/5 SHORT] YouTube upload failed: {exc}")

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
