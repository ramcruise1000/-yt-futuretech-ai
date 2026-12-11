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
    base_tags = ["FutureTech AI Pulse", "Artificial Intelligence", "AI", "Tech", "Machine Learning"]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "TechExplainer", "AIArchitecture", "SoftwareEngineering", "DeepDive"])
    
    clean_words = re.findall(r'\b[A-Za-z]{4,}\b', title_text)
    for word in clean_words:
        if word.lower() not in ["futuretech", "pulse", "full", "masterclass", "shorts", "with", "this", "from"]:
            if word not in base_tags and len(base_tags) < 15:
                base_tags.append(word)
    return base_tags[:15]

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
    long_title: str = Field(description="Catchy long video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Short video title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="Comprehensive educational description of the video for YouTube SEO")
    long_script: str = Field(description="Detailed 3.5 to 4.0 minute spoken narration script (~420-500 words total)")
    short_script: str = Field(description="Snappy 50-second spoken narration script (~110-130 words total)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12, description="10 to 12 visual beats for the long video")
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7, description="5 to 7 visual beats for the short video")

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
            "Comprehensive deep dive into Retrieval-Augmented Generation (RAG) chunking boundaries, semantic retrieval accuracy, and enterprise search architecture.",
            (
                "Welcome to FutureTech AI Pulse. Today we are exploring a fundamental engineering challenge in AI applications: why document chunking boundaries directly dictate retrieval accuracy in RAG systems. "
                "Retrieval-Augmented Generation only performs as effectively as the context chunks retrieved from your vector store. When software pipelines split a policy document, legal contract, or code snippet mid-rule, critical semantic context is stripped away before the language model ever inspects the prompt. "
                "To understand why this happens, consider how vector embeddings convert text into mathematical coordinates. When a rule or instruction is severed across two separate chunks, neither chunk contains the full logic. During semantic search, the retrieval engine scores both chunks poorly, returning incomplete context to your LLM. "
                "Leading engineering teams solve this by moving beyond naive character-based splitting. Instead, they implement structural AST chunking for code, parent-child document retrievers, and semantic boundary detection. By preserving intact headers, bullet lists, and functional rules within single chunks, retrieval precision increases dramatically. "
                "Furthermore, hybrid search strategies combining BM25 keyword matching with dense vector embeddings ensure that exact terminology and broad concepts are retrieved reliably. Always inspect raw retrieved passages on complex edge-case questions and mandate source citation constraints. "
                "Subscribe to FutureTech AI Pulse right now for daily practical AI architecture masterclasses and engineering breakdowns!"
            ),
            (
                "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or rule mid-sentence strips away critical context before the language model ever sees it. Test chunk boundaries on real messy inputs, inspect retrieved passages directly, and mandate source citations. Subscribe to FutureTech AI Pulse for practical AI engineering breakdowns!"
            ),
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("VECTOR EMBEDDINGS MECHANICS", "Severed text loses semantic orientation."),
                ("NAIVE CHARACTER SPLITTING", "Fixed byte counts break complex logic."),
                ("STRUCTURAL AST CHUNKING", "Parse code and markdown by structural nodes."),
                ("PARENT-CHILD RETRIEVAL", "Retrieve wide context while searching small units."),
                ("HYBRID SEARCH INTEGRATION", "Combine BM25 keywords with vector search."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Require source citations or abstain on missing facts."),
                ("EVALUATION & BENCHMARKS", "Benchmark chunking strategies on real test sets."),
                ("FUTURETECH AI PULSE", "Practical AI systems without the hype."),
                ("SUBSCRIBE FOR LESSONS", "Daily AI engineering masterclasses."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS CEILING", "Bad chunks limit even strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Tool #Shorts | FutureTech AI Pulse",
            "A structured 3-part evaluation framework for testing AI reliability, rate limits, pricing scaling, and data privacy before enterprise workflow adoption.",
            (
                "Welcome to FutureTech AI Pulse. Today we are detailing an essential 3-part evaluation framework for technical leaders and developers assessing new AI tools and framework releases. "
                "New AI platforms arrive every single week accompanied by polished benchmark demos. However, relying on unverified tools in production workflows often leads to unexpected outages, latency spikes, and security vulnerabilities. "
                "The first critical check is Reliability and Latency testing under heavy load. Never evaluate an AI tool solely on clean demo data. Test the model against messy real-world inputs, edge cases, and peak traffic concurrency to measure actual p99 response latency and error rates. "
                "The second check covers Rate Limits, Concurrency Caps, and Scaling Costs. Analyze API pricing tiers early to calculate projected monthly costs at 10x usage. High API call frequency can rapidly exceed initial budget estimates. "
                "The third check is Data Security, Retention, and Privacy Compliance. Review vendor data policies to ensure user prompts and proprietary code are not stored or utilized for base model training without explicit consent. "
                "By systematically applying these three evaluation gates, teams avoid costly rework and build resilient AI integrations. Subscribe to FutureTech AI Pulse for measured AI adoption guides!"
            ),
            (
                "New AI releases arrive every week with polished demos. Before relying on a tool in your workflow, test it on messy real inputs, check rate limits and pricing scaling early, and review data retention settings. Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse for grounded updates!"
            ),
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your real edge cases."),
                ("CHECK 1: RELIABILITY", "Measure latency and p99 error rates under load."),
                ("MESSY INPUT TESTING", "Evaluate edge cases and malformed prompts."),
                ("CHECK 2: PRICING & LIMITS", "Calculate scaling costs at 10x traffic."),
                ("API RATE CAPS", "Identify token limits before production deploy."),
                ("CHECK 3: DATA RETENTION", "Confirm privacy and model training policies."),
                ("SECURITY COMPLIANCE", "Ensure proprietary data remains protected."),
                ("HUMAN CHECKPOINTS", "Keep human verification on high-stakes actions."),
                ("BUILDING FALLBACKS", "Plan for outages with secondary model routing."),
                ("SYSTEMATIC EVALUATION", "Standardize testing across your entire team."),
                ("FUTURETECH AI PULSE", "Measured AI adoption for digital builders."),
                ("SUBSCRIBE FOR MORE", "Daily strategic AI guides."),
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
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "An architectural breakdown of high-dimensional vector embeddings, cosine similarity metrics, and semantic retrieval mechanics.",
            (
                "Welcome to FutureTech AI Pulse. In this lesson, we are breaking down how vector embeddings transform unstructured text, code, and media into searchable semantic space. "
                "Traditional database search relies on exact keyword matching, which fails when users query concepts using synonymous or contextual phrasing. Embeddings resolve this by converting text into high-dimensional numerical vectors that capture underlying meaning. "
                "When text passes through an embedding model, mathematical operations map words into a multi-dimensional vector space. Concepts with similar meanings are positioned near each other, enabling semantic vector search. "
                "Retrieval systems measure similarity using distance metrics such as cosine similarity or dot product. When a user submits a query, the system generates its vector representation and retrieves nearest-neighbor document chunks in real time. "
                "To optimize retrieval accuracy, combine dense vector search with metadata filtering and re-ranking models. Subscribe to FutureTech AI Pulse for daily clear architectural AI explainers!"
            ),
            (
                "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic similarity. Instead of matching exact keywords, vector search connects related concepts across different wording. Pair semantic search with relevance checks for dependable results. Subscribe to FutureTech AI Pulse!"
            ),
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("BEYOND EXACT KEYWORDS", "Match related concepts across phrasing."),
                ("HIGH-DIMENSIONAL SPACE", "Represent complex text relationships."),
                ("COSINE SIMILARITY METRICS", "Calculate vector distance and relevance."),
                ("NEAREST NEIGHBOR SEARCH", "Retrieve context chunks efficiently."),
                ("VECTOR DATABASE ENGINE", "Index millions of embeddings in milliseconds."),
                ("METADATA FILTERING", "Combine hard filters with semantic search."),
                ("RE-RANKING MODELS", "Refine top results before prompt injection."),
                ("REDUCE LLM HALLUCINATIONS", "Provide accurate context to language models."),
                ("REAL-WORLD APPLICATIONS", "Power enterprise search, QA, and agents."),
                ("FUTURETECH AI PULSE", "Core AI architecture concepts made clear."),
                ("SUBSCRIBE FOR LESSONS", "Daily educational tech masterclasses."),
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
            "Master context engineering principles: structuring prompt context, eliminating window clutter, enforcing constraints, and optimizing LLM performance.",
            (
                "Welcome to FutureTech AI Pulse. Today we are exploring context engineering—the discipline of curating exact instructions, reference facts, and system constraints for AI models. "
                "Many developers rely on complex prompt tricks, but consistent model behavior depends primarily on the quality of context provided during generation. "
                "Cluttered chat history and ambiguous instructions degrade response quality. By explicitly structuring system prompts, feeding relevant reference documents, and stating clear negative constraints, you guide models to accurate outputs. "
                "Iterate on your context design using real test datasets, and inspect prompt inputs regularly to ensure clean context flow. Subscribe to FutureTech AI Pulse for clearer AI engineering workflows!"
            ),
            (
                "Consistent AI behavior depends heavily on context engineering—shaping exact instructions, reference facts, and constraints available during generation. Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed relevant context. Subscribe to FutureTech AI Pulse!"
            ),
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant conversation history."),
                ("SYSTEM INSTRUCTION RULES", "State output guidelines explicitly."),
                ("NEGATIVE CONSTRAINTS", "Define forbidden behavior and outputs."),
                ("REFERENCE DOCUMENT INJECTION", "Provide precise grounding material."),
                ("PROMPT STRUCTURE DESIGN", "Organize sections logically for clarity."),
                ("REDUCE AMBIGUITY", "Eliminate vague phrasing in instructions."),
                ("ITERATIVE BENCHMARKING", "Test prompt updates against evaluation sets."),
                ("INSPECT MODEL INPUTS", "Verify prompt context before generation."),
                ("WORKFLOW REPRODUCIBILITY", "Ensure consistent behavior across runs."),
                ("FUTURETECH AI PULSE", "Clearer AI engineering workflows daily."),
                ("SUBSCRIBE FOR MORE", "Daily practical AI tutorials."),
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
            "A practical guide to task automation with AI: standardizing manual workflows, defining quality metrics, implementing human review checkpoints, and building fallback systems.",
            (
                "Welcome to FutureTech AI Pulse. Automating tasks with AI works best when the underlying process is already structured and predictable. "
                "Before connecting AI models to autonomous workflows, follow these four essential steps. First, standardize manual steps so inputs and outputs follow a clear protocol. "
                "Second, define explicit quality criteria for valid outputs. Third, maintain human verification checkpoints on high-stakes actions. Fourth, build fallback mechanisms for low-confidence model responses. "
                "Starting with verified steps ensures reliable automation at scale. Subscribe to FutureTech AI Pulse for steady, dependable AI automation strategies!"
            ),
            (
                "Automating a task with AI works best after the underlying process is clear and predictable. Define what a valid output looks like, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. Start small and measure accuracy. Subscribe to FutureTech AI Pulse!"
            ),
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("STEP 1: STANDARDIZE INPUTS", "Define clear protocols for manual workflows."),
                ("STEP 2: QUALITY CRITERIA", "Establish explicit standards for valid outputs."),
                ("STEP 3: HUMAN CHECKPOINTS", "Review high-stakes actions before execution."),
                ("STEP 4: BUILD FALLBACKS", "Plan for low-confidence model outputs."),
                ("MONITOR LATENCY & ERRORS", "Track system health during automated runs."),
                ("REDUCE OPERATIONAL RISK", "Guard against uncontrolled autonomous actions."),
                ("ITERATIVE ROLLOUT", "Expand automation gradually as confidence grows."),
                ("MEASURE REAL ACCURACY", "Evaluate success rates against baseline metrics."),
                ("RELIABLE AGENT SYSTEMS", "Combine automated tasks with safety guardrails."),
                ("FUTURETECH AI PULSE", "Dependable AI automation for builders."),
                ("SUBSCRIBE FOR LESSONS", "Daily practical tech breakdowns."),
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
        "title": l_title,
        "summary_description": desc,
        "long_script": l_script,
        "short_script": s_script,
        "spoken_script": l_script,
        "long_beats": [{"headline": h, "subtext": s} for h, s in l_beats],
        "short_beats": [{"headline": h, "subtext": s} for h, s in s_beats],
        "beats": [{"headline": h, "subtext": s} for h, s in l_beats],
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
        f"You are creating a comprehensive dual video content package for @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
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
                print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}'...")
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
                print(f"   ✅ Gemini API model '{g_model}' generated dual video spec successfully!")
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

    words = len(script_text_words_count(audio_path))
    return max(20.0, float(words) * 0.4)

def script_text_words_count(path: Path) -> list[str]:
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
    
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    border_color = (56, 189, 248) if not is_short else (244, 63, 94)
    
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59), width=1)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59), width=1)

    draw.rectangle([(16, 16), (width - 16, height - 16)], outline=border_color, width=8)

    badge_font = load_font(28 if is_short else 32, bold=True)
    title_font = load_font(48 if is_short else 54, bold=True)
    channel_font = load_font(24 if is_short else 28, bold=True)

    if is_short:
        draw.rounded_rectangle([60, 140, width - 60, 230], radius=16, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((85, 168), badge_text.upper(), fill="#FFFFFF", font=badge_font)

        card_top, card_bottom = 450, height - 400
        draw.rounded_rectangle([50, card_top, width - 50, card_bottom], radius=24, fill=(15, 23, 42), outline=border_color, width=4)
        
        y = card_top + 80
        clean_title = title_text.replace(" | FutureTech AI Pulse", "").replace(" #Shorts", "")
        for line in wrap_text(draw, clean_title.upper(), title_font, width - 180):
            draw.text((82, y + 3), line, fill="#000000", font=title_font)
            draw.text((80, y), line, fill="#FACC15", font=title_font)
            y += 68

        draw.text((80, card_bottom - 80), "@FUTURETECHAI PULSE", fill="#38BDF8", font=channel_font)
    else:
        draw.rounded_rectangle([60, 60, 650, 140], radius=14, fill=(56, 189, 248), outline=(255, 255, 255), width=3)
        draw.text((85, 84), badge_text.upper(), fill="#0F172A", font=badge_font)

        card_top, card_bottom = 180, height - 100
        draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=20, fill=(15, 23, 42), outline=border_color, width=4)

        y = card_top + 70
        clean_title = title_text.replace(" (Full Masterclass) | FutureTech AI Pulse", "").replace(" | FutureTech AI Pulse", "")
        for line in wrap_text(draw, clean_title.upper(), title_font, width - 200):
            draw.text((103, y + 4), line, fill="#000000", font=title_font)
            draw.text((100, y), line, fill="#FFFFFF", font=title_font)
            y += 72

        draw.text((100, card_bottom - 70), "FUTURETECH AI PULSE  •  FULL MASTERCLASS", fill="#38BDF8", font=channel_font)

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

    title_font = load_font(46 if is_short else 56, bold=True)
    body_font = load_font(30 if is_short else 36, bold=False)
    tag_font = load_font(22 if is_short else 26, bold=True)
    small_font = load_font(18 if is_short else 22, bold=False)

    if is_short:
        draw.rounded_rectangle([60, 100, width - 60, 170], radius=14, fill=card_bg, outline=accent_hex, width=3)
        draw.text((80, 120), f"FUTURETECH AI  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 80 - (s_bbox[2] - s_bbox[0]), 120), step_label, fill=accent_hex, font=tag_font)

        card_top, card_bottom = 320, height - 380
        draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([100, card_top + 45, 180, card_top + 57], fill=accent_hex)

        y = card_top + 90
        for line in wrap_text(draw, headline, title_font, width - 200):
            draw.text((100, y), line, fill="#FFFFFF", font=title_font)
            y += 60

        y += 25
        for line in wrap_text(draw, subtext, body_font, width - 200):
            draw.text((100, y), line, fill="#CBD5E1", font=body_font)
            y += 42

        bar_x0, bar_x1 = 100, width - 100
        bar_y = card_bottom - 50
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
            radius=6,
            fill=accent_hex,
        )

        d_y = height - 260
        for line in wrap_text(draw, disclosure, small_font, width - 120):
            draw.text((60, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 26
    else:
        draw.rounded_rectangle([80, 60, width - 80, 130], radius=14, fill=card_bg, outline=accent_hex, width=3)
        draw.text((110, 80), f"FUTURETECH AI PULSE  •  {format_name.upper()} MASTERCLASS", fill="#F8FAFC", font=tag_font)
        step_label = f"STEP {step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 80), step_label, fill=accent_hex, font=tag_font)

        card_top, card_bottom = 200, height - 160
        draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([130, card_top + 50, 230, card_top + 64], fill=accent_hex)

        y = card_top + 95
        for line in wrap_text(draw, headline, title_font, width - 260):
            draw.text((130, y), line, fill="#FFFFFF", font=title_font)
            y += 68

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 260):
            draw.text((130, y), line, fill="#CBD5E1", font=body_font)
            y += 48

        bar_x0, bar_x1 = 130, width - 130
        bar_y = card_bottom - 60
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
            radius=7,
            fill=accent_hex,
        )

        d_y = height - 110
        for line in wrap_text(draw, disclosure, small_font, width - 160):
            draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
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
    
    raw_beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or []
    if not raw_beats:
        raw_beats = [
            {"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without the hype."},
            {"headline": "ARCHITECTURE MATTERS", "subtext": "Build reliable automated AI workflows."},
        ]

    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(raw_beats)))
    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    
    try:
        for b_idx, beat in enumerate(raw_beats):
            num_samples = 5
            sample_step = max(1, frames_per_beat // num_samples)
            
            for f_idx in range(frames_per_beat):
                if f_idx % sample_step == 0 or f_idx == frames_per_beat - 1:
                    frame = render_frame(
                        width=width,
                        height=height,
                        format_name=spec.get("format_name", "AI MASTERCLASS"),
                        headline=beat.get("headline", "AI ARCHITECTURE"),
                        subtext=beat.get("subtext", "Practical engineering workflows."),
                        accent_hex=spec.get("accent", "#38BDF8"),
                        step_num=b_idx + 1,
                        total_steps=len(raw_beats),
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
    if not ffmpeg_bin and imageio_ffmpeg:
        try:
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass

    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary was not found on PATH; cannot merge voiceover audio into MP4.")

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
        print("   ⚠️ YouTube OAuth credentials missing or incomplete in environment variables. Skipping live upload.")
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
        print("   ✅ YouTube OAuth client authenticated successfully via JSON tokens!")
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
        "\n\n🎁 RECOMMENDED CREATOR & AI TOOLS:\n"
        "🎙️ ElevenLabs AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."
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

    if thumbnail_path and os.path.exists(thumbnail_path):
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

        # -------------------------------------------------------------
        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
        # -------------------------------------------------------------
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
