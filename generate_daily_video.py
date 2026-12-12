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

import imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

# Global socket timeout to prevent hung network connections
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
    headline: str = Field(description="Punchy on-screen title, max 6 words")
    subtext: str = Field(description="Supporting takeaway, max 15 words")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique identifier in snake_case")
    long_title: str = Field(description="Widescreen YouTube title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Shorts title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="3-4 sentence comprehensive educational description")
    long_script: str = Field(description="FULL 3.5 TO 5 MINUTE SPOKEN SCRIPT (450-600 words minimum). Detailed breakdown with intro, architecture, deep dive, and takeaways.")
    short_script: str = Field(description="SNAPPY 45-55 SECOND SPOKEN SCRIPT (110-130 words). Punchy hook and quick takeaway.")
    long_beats: list[VideoBeat] = Field(min_length=8, max_length=12, description="8 to 12 visual beats for the long video")
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7, description="5 to 7 visual beats for the short video")

_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}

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
    clean = "".join(c for c in clean if (32 <= ord(c) <= 126 or c in '\n\r\t'))
    return clean.strip()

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
            "Why Bad Chunking Breaks RAG #Shorts | FutureTech AI Pulse",
            "A comprehensive technical deep-dive into Retrieval-Augmented Generation context window engineering and document chunking strategies.",
            (
                "Welcome to FutureTech AI Pulse. In today's architectural masterclass, we are examining why bad document chunking breaks Retrieval-Augmented Generation systems in production. "
                "Many AI developers assume that simply feeding raw PDF files or markdown documentation into a vector database is enough to build an accurate RAG pipeline. "
                "However, when documents are split indiscriminately by character count or naive paragraph breaks, critical sentence context and semantic relationships are severed. "
                "For instance, if a legal policy or technical specification splits a conditional rule across two separate chunks, the embedding model stores two incomplete vectors. "
                "When a user asks a complex query, the retriever fetches a fragment that lacks the qualifying clause, causing the LLM to generate plausible but incorrect hallucinations. "
                "To solve this, senior AI engineers implement semantic chunking, recursive character splitters with sentence overlap, and parent-child document retrievers. "
                "By decoupling the small chunk used for vector search from the larger context block passed to the LLM, systems achieve significantly higher retrieval precision. "
                "Always test your chunk boundaries on real edge-case queries and inspect the raw retrieved passages before sending them to the generator. "
                "Subscribe to FutureTech AI Pulse for practical, production-ready AI engineering guides."
            ),
            (
                "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy mid-sentence strips critical context before the LLM ever sees it. "
                "Inspect your retrieved passages, implement parent-child retrieval, and enforce source citations. Follow FutureTech AI Pulse for practical AI engineering."
            ),
            [
                ("THE RAG CHUNKING PROBLEM", "Naive character splits sever critical semantic context."),
                ("RETRIEVAL CEILING", "Bad chunks limit even the strongest language models."),
                ("PARADOX OF VECTOR SEARCH", "Matching keywords isn't matching logical truth."),
                ("SEMANTIC & RECURSIVE SPLITTING", "Group text by ideas and natural clause boundaries."),
                ("PARENT-CHILD RETRIEVAL", "Search small vectors but pass full sections to the LLM."),
                ("METRIC DRIVEN EVALUATION", "Test retrieval recall on real production queries."),
                ("ENFORCE CITATION CONSTRAINTS", "Require models to ground every answer in context."),
                ("@FUTURETECHAI PULSE", "Subscribe for practical AI systems without hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify context before sending to prompt."),
                ("PARENT-CHILD RETRIEVAL", "Separate search vectors from context blocks."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Critical Checks Before Adopting Any AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting AI Tools #Shorts | FutureTech AI Pulse",
            "An enterprise engineering framework for evaluating new AI tools, checking rate limits, privacy policies, and latency budgets.",
            (
                "Welcome to FutureTech AI Pulse. Today we are sharing a 3-step evaluation framework for technical leaders and developers adopting new AI software tools. "
                "With dozens of AI frameworks and models launching every week, it is easy to get caught up in marketing benchmarks and cherry-picked demo videos. "
                "Before integrating any new AI tool into your core production stack, you must run three rigorous verification checks. "
                "First, evaluate latency and reliability under real load. Synthetic demos rarely reveal API rate limits, cold-start delays, or memory leaks during high concurrency. "
                "Second, inspect the data retention and security terms. Confirm whether customer data is logged, retained for model training, or stored in unencrypted third-party caches. "
                "Third, test the system on messy real-world edge cases. Measure failure modes, graceful degradation, and how easily your team can swap out the provider if pricing changes. "
                "Conducting structured evaluations early prevents costly architectural rewrites down the line. Subscribe to FutureTech AI Pulse for grounded tech analysis."
            ),
            (
                "New AI releases arrive every week with polished marketing demos. Before adopting any tool, test it on messy real inputs, inspect data retention settings, and measure true API latency. "
                "Careful evaluation prevents costly rework later. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("BEYOND DEMO HIGHLIGHTS", "Evaluate AI tools on real production workloads."),
                ("1. LATENCY & RELIABILITY", "Measure throughput, rate limits, and cold starts."),
                ("2. SECURITY & DATA PRIVACY", "Verify data retention and model training terms."),
                ("3. EDGE-CASE RESILIENCE", "Test failure handling on noisy unstructured inputs."),
                ("VENDOR LOCK-IN RISKS", "Ensure provider interfaces can be swapped easily."),
                ("COST SCALING ANALYSIS", "Model token costs at 10x your current volume."),
                ("BUILD VS BUY MATRIX", "Quantify maintenance overhead vs managed APIs."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption strategies for builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI tools on messy real edge cases."),
                ("1. LATENCY & RELIABILITY", "Measure speed and throughput under load."),
                ("2. DATA RETENTION", "Confirm privacy and security settings early."),
                ("3. EDGE-CASE RESILIENCE", "Verify failure handling before launching."),
                ("@FUTURETECHAI PULSE", "Grounded AI evaluation for builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power Production Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Search #Shorts | FutureTech AI Pulse",
            "A deep technical breakdown of vector spaces, cosine similarity, HNSW indexing, and hybrid search architectures.",
            (
                "Welcome back to FutureTech AI Pulse. In this technical deep dive, we are breaking down how vector embeddings power modern semantic search and information retrieval. "
                "Traditional search engines rely on exact keyword matching, inverted indexes, and TF-IDF algorithms, which fail when users query using different vocabulary or synonyms. "
                "Embeddings transform text, code, or images into dense mathematical vectors in a high-dimensional space, capturing latent semantic meaning. "
                "When a search query is submitted, the system calculates distance metrics like cosine similarity or dot product against stored document vectors. "
                "To scale this across millions of items in real-time, modern vector databases utilize approximate nearest neighbor algorithms like Hierarchical Navigable Small World graphs. "
                "However, pure vector search can miss exact product SKUs or proper names. Production systems combine vector embeddings with BM25 keyword search using Reciprocal Rank Fusion. "
                "Mastering hybrid search architecture ensures both conceptual understanding and precise keyword accuracy. Subscribe to FutureTech AI Pulse for more deep dives."
            ),
            (
                "Embeddings convert text into mathematical vectors so systems can search by conceptual meaning rather than exact keywords. "
                "Combine vector similarity with traditional BM25 keyword search for robust hybrid retrieval. Follow FutureTech AI Pulse for core AI concepts made practical."
            ),
            [
                ("VECTOR SEARCH FUNDAMENTALS", "Representing semantic meaning as high-dimensional vectors."),
                ("CONCEPTS OVER KEYWORDS", "Connecting related ideas across different phrasing."),
                ("DISTANCE METRICS", "Using cosine similarity and dot products to score relevance."),
                ("HNSW GRAPH INDEXING", "Scaling nearest-neighbor queries to millions of vectors."),
                ("HYBRID RETRIEVAL", "Combining vector embeddings with BM25 keyword search."),
                ("RECIPROCAL RANK FUSION", "Re-ranking search hits from sparse and dense indexes."),
                ("PREVENTING VECTOR DRIFT", "Monitoring embedding alignment as domain data evolves."),
                ("@FUTURETECHAI PULSE", "Deep technical explainers for modern developers."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers capturing semantic concept similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related ideas without exact word overlaps."),
                ("DISTANCE = RELEVANCE", "Related documents sit closer in vector space."),
                ("HYBRID RETRIEVAL", "Pair vector search with BM25 keyword matches."),
                ("@FUTURETECHAI PULSE", "Core AI engineering made practical."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Context Engineering vs Prompt Engineering Masterclass (Full Masterclass) | FutureTech AI Pulse",
            "Context Engineering Basics #Shorts | FutureTech AI Pulse",
            "Why structured system prompts, few-shot examples, dynamic context windows, and output schemas shape reliable AI behavior.",
            (
                "Welcome to FutureTech AI Pulse. Today we are contrasting basic prompt engineering with enterprise context engineering. "
                "While prompt engineering focuses on clever wording and magical magic phrases, context engineering is the disciplined software craft of curating the model's entire runtime environment. "
                "This includes managing system instructions, injecting dynamic retrieved facts, maintaining chat memory history, enforcing JSON schema constraints, and providing few-shot examples. "
                "As context windows grow to millions of tokens, developers often pollute the prompt with irrelevant information, leading to attention degradation and lost accuracy. "
                "Effective context engineering selectively prunes historical messages, uses structured XML delimiters, and places high-priority instructions at the very end of the prompt context. "
                "Focusing on clean, deterministic context architecture yields far more consistent model outputs than tweaking prompt phrasing. Subscribe to FutureTech AI Pulse."
            ),
            (
                "Consistent AI performance comes from context engineering—shaping instructions, dynamic facts, and output constraints available during runtime. "
                "Cut context clutter and use structured schemas. Subscribe to FutureTech AI Pulse for practical AI workflows."
            ),
            [
                ("CONTEXT VS PROMPT CRAFT", "Shift focus from magic wording to runtime context design."),
                ("THE ATTENTION DEGRADATION PROBLEM", "Excessive context clutter reduces model accuracy."),
                ("STRUCTURED DELIMITERS", "Organize context with clear XML tags and headers."),
                ("FEW-SHOT IN-CONTEXT EXAMPLES", "Guide complex output logic using verified target samples."),
                ("DYNAMIC CONTEXT PRUNING", "Remove redundant historical turns from active memory."),
                ("STRICT SCHEMA ENFORCEMENT", "Guarantee structured JSON output using validation schemas."),
                ("SYSTEM INSTRUCTION PLACEMENT", "Position critical constraints where attention is highest."),
                ("@FUTURETECHAI PULSE", "Engineering reliable AI applications every day."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters far more than phrasing."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant message history and noise."),
                ("USE STRUCTURED DELIMITERS", "Organize prompts with explicit XML tags."),
                ("ENFORCE OUTPUT SCHEMAS", "Require JSON validation for downstream tools."),
                ("@FUTURETECHAI PULSE", "Clearer AI engineering workflows."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps to Safely Automate Workflows with AI Agents (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps for AI Automation #Shorts | FutureTech AI Pulse",
            "A step-by-step guide to mapping processes, establishing quality criteria, adding human-in-the-loop validation, and fallback handling.",
            (
                "Welcome to FutureTech AI Pulse. In our final masterclass breakdown for today, we are outlining the 4 essential steps to safely automate workflows with AI agents. "
                "Deploying autonomous agents without safeguards can lead to runaway loops, corrupted data, or unintended external actions. "
                "Step one is process standardisation. Never attempt to automate an unstructured process; document every manual step and decision tree first. "
                "Step two is defining explicit output quality criteria. Use secondary LLM evaluators or rule-based schemas to score outputs before downstream execution. "
                "Step three is implementing human-in-the-loop checkpoints for high-stakes actions like sending emails or executing database writes. "
                "Step four is building deterministic fallbacks. When an agent's confidence score drops or an API fails, route the task back to a human operator or legacy script. "
                "Building resilient agentic workflows requires pairing LLM intelligence with traditional software safeguards. Subscribe to FutureTech AI Pulse."
            ),
            (
                "Automating tasks with AI agents works best when processes are standardized and guarded by human checkpoints. "
                "Define explicit quality criteria and maintain deterministic fallbacks when tools fail. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("STANDARDIZE PROCESSES FIRST", "Document manual decision trees before adding AI agents."),
                ("STEP 1: CLEAR BOUNDARIES", "Define what the agent can and cannot execute."),
                ("STEP 2: QUALITY EVALUATORS", "Score outputs using programmatic schemas and rules."),
                ("STEP 3: HUMAN-IN-THE-LOOP", "Require human authorization on high-stakes actions."),
                ("STEP 4: DETERMINISTIC FALLBACKS", "Route low-confidence results back to human queues."),
                ("AGENT MONITORING & LOGGING", "Track tool calls, token usage, and latency metrics."),
                ("GRADUAL ROLLOUT STRATEGY", "Test agents on synthetic inputs before live deployment."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation engineering."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set clear schemas for valid outputs."),
                ("HUMAN CHECKPOINTS", "Review high-stakes actions before execution."),
                ("BUILD DETERMINISTIC FALLBACKS", "Plan for tool failures and low confidence."),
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
        "You are creating a comprehensive dual video package for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics: {avoid_list}.\n\n"
        "CRITICAL REQUIREMENTS:\n"
        "1. `long_script`: MUST BE A FULL 3.5 TO 5 MINUTE SPOKEN NARRATION SCRIPT (minimum 450 words, target 500-600 words). Highly detailed, multi-paragraph educational breakdown with intro, architecture, practical examples, failure modes, and takeaways.\n"
        "2. `short_script`: MUST BE A SNAPPY 45-55 SECOND SPOKEN SCRIPT (110-130 words). Punchy hook and quick takeaway.\n"
        "3. `long_title`: Must end with ' (Full Masterclass) | FutureTech AI Pulse' (under 95 chars).\n"
        "4. `short_title`: Must end with ' #Shorts | FutureTech AI Pulse' (under 90 chars).\n"
        "5. Provide 8 to 12 visual beats for `long_beats` and 5 to 7 visual beats for `short_beats`.\n"
        "6. Tone: Accurate, calm, non-hype, practical AI engineering focus."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
                print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}' (attempt {attempt + 1})...")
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
                time.sleep(1.5)

    raise RuntimeError("All Gemini model API attempts failed or timed out.")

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
                communicate = edge_tts.Communicate(speech_text, voice, rate="+0%", pitch="-1Hz")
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
            return max(5.0, float(proc.stdout.strip()))
        except Exception:
            pass

    words = len(audio_path.stem.split("_"))
    return max(20.0, float(words) * 0.4)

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

    if is_short:
        title_font = load_font(52, bold=True)
        body_font = load_font(34, bold=False)
        tag_font = load_font(24, bold=True)
        small_font = load_font(20, bold=False)

        draw.rounded_rectangle([60, 120, width - 60, 200], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((90, 144), f"FUTURETECH AI PULSE  •  SHORT", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 90 - (s_bbox[2] - s_bbox[0]), 144), step_label, fill=accent_hex, font=tag_font)

        card_top = 380
        card_bottom = height - 420
        draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([100, card_top + 50, 200, card_top + 64], fill=accent_hex)

        y = card_top + 100
        for line in wrap_text(draw, headline, title_font, width - 200):
            draw.text((100, y), line, fill="#FFFFFF", font=title_font)
            y += 65

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 200):
            draw.text((100, y), line, fill="#CBD5E1", font=body_font)
            y += 46

        bar_x0, bar_x1 = 100, width - 100
        bar_y = card_bottom - 60
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12], radius=6, fill=accent_hex)

        d_y = height - 300
        for line in wrap_text(draw, disclosure, small_font, width - 140):
            draw.text((70, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 28
    else:
        title_font = load_font(60, bold=True)
        body_font = load_font(38, bold=False)
        tag_font = load_font(28, bold=True)
        small_font = load_font(22, bold=False)

        draw.rounded_rectangle([100, 60, width - 100, 140], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((140, 84), f"FUTURETECH AI PULSE  •  MASTERCLASS: {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"STEP {step_num} OF {total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 140 - (s_bbox[2] - s_bbox[0]), 84), step_label, fill=accent_hex, font=tag_font)

        card_top = 190
        card_bottom = height - 160
        draw.rounded_rectangle([100, card_top, width - 100, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([160, card_top + 60, 300, card_top + 76], fill=accent_hex)

        y = card_top + 110
        for line in wrap_text(draw, headline, title_font, width - 320):
            draw.text((160, y), line, fill="#FFFFFF", font=title_font)
            y += 75

        y += 40
        for line in wrap_text(draw, subtext, body_font, width - 320):
            draw.text((160, y), line, fill="#CBD5E1", font=body_font)
            y += 52

        bar_x0, bar_x1 = 160, width - 160
        bar_y = card_bottom - 70
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 16], radius=8, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 16], radius=8, fill=accent_hex)

        d_y = height - 120
        for line in wrap_text(draw, disclosure, small_font, width - 200):
            draw.text((100, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 26

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats = spec.get("short_beats" if is_short else "long_beats") or spec.get("beats") or []
    if not beats:
        beats = [{"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering breakdowns."}]

    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=7)
    try:
        for b_idx, beat in enumerate(beats):
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI MASTERCLASS"),
                    headline=beat.get("headline", "AI ENGINEERING"),
                    subtext=beat.get("subtext", "Practical takeaways."),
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
        raise RuntimeError("ffmpeg binary not found; cannot mux voiceover audio into MP4.")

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

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool, output_file: str) -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    accent_hex = "#38BDF8" if is_short else "#FACC15"
    draw.rectangle([0, 0, width, height], fill=bg_color)
    draw.rectangle([10, 10, width - 10, height - 10], outline=accent_hex, width=8)

    tag_font = load_font(26 if is_short else 28, bold=True)
    title_font = load_font(54 if is_short else 58, bold=True)

    draw.rounded_rectangle([40, 40, width - 40, 110], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((70, 62), badge_text.upper(), fill="#FACC15" if is_short else "#38BDF8", font=tag_font)

    y = 220 if is_short else 200
    clean_title = title_text.replace(" | FutureTech AI Pulse", "").replace(" (Full Masterclass)", "").replace(" #Shorts", "")
    for line in wrap_text(draw, clean_title.upper(), title_font, width - 120):
        draw.text((62, y + 4), line, fill="#000000", font=title_font)
        draw.text((60, y), line, fill="#FFFFFF", font=title_font)
        y += 75

    img.save(output_file, quality=90)
    return output_file

def build_viral_tags(title: str, is_short: bool = False) -> list[str]:
    base_tags = ["FutureTech AI Pulse", "Artificial Intelligence", "AI News", "Machine Learning", "Software Engineering", "Tech Explainer", "Python", "RAG", "LLMs", "Developer"]
    if is_short:
        base_tags.extend(["Shorts", "TechShorts", "AIShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "FullTutorial", "AIArchitecture", "Engineering"])
    
    words = re.findall(r'\b[A-Za-z]{4,}\b', title)
    for w in words[:5]:
        if w not in base_tags:
            base_tags.append(w)
    return base_tags[:15]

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
        print("   ⚠️ YouTube OAuth credentials missing or incomplete in environment. Skipping live upload.")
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
        print("   ✅ YouTube OAuth client authenticated successfully via JSON credentials!")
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
) -> str | None:
    affiliate_footer = (
        "\n\n🎁 RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT TRANSPARENCY DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and educational software demonstration."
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
    
    try:
        while response is None:
            _, response = request.next_chunk()
        video_id = response.get("id", "")
        if not video_id:
            raise RuntimeError(f"YouTube upload returned no video id: {response}")
        
        if thumbnail_path and thumbnail_path.exists():
            try:
                print(f"   🎨 Uploading custom thumbnail: {thumbnail_path.name}...")
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
                ).execute()
                print("   ✅ Custom thumbnail uploaded successfully!")
            except Exception as t_err:
                print(f"   ⚠️ Thumbnail upload warning: {t_err}")

        return video_id
    except (ResumableUploadError, HttpError) as quota_err:
        err_str = str(quota_err)
        if "quotaExceeded" in err_str or "429" in err_str or "rateLimitExceeded" in err_str:
            print(f"   ⚠️ YouTube Daily Upload Quota Exceeded (429 / quotaExceeded). Video saved locally at {video_path}")
            return None
        raise quota_err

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
        print("\n----------------------------------------------------------------------")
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

        print("\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_script_text = spec.get("long_script", "")
        long_title_text = spec.get("long_title", "")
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
            badge_text=f"🎓 {fmt['name']} MASTERCLASS",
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
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        print("\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script_text = spec.get("short_script", "")
        short_title_text = spec.get("short_title", "")
        short_audio_path = short_dir / "voiceover.mp3"
        generate_voiceover_mp3(short_script_text, short_audio_path, slot_index=idx)
        short_duration = min(58.0, get_audio_duration_seconds(short_audio_path))

        short_silent_path = short_dir / "silent.mp4"
        render_silent_video(spec, short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = short_dir / "video.mp4"
        mux_voiceover_into_mp4(silent_video_path=short_silent_path, audio_path=short_audio_path, final_mp4_path=short_final_mp4)

        thumb_short_path = short_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=short_title_text,
            badge_text=f"🔥 {fmt['name']} SHORT",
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
                if short_video_id:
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
