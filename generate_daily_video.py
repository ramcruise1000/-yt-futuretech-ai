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

# Prevent any network request or upload chunk from hanging indefinitely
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

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError, ResumableUploadError
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = None
    Request = None
    build = None
    HttpError = Exception
    ResumableUploadError = Exception
    MediaFileUpload = None

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
DAILY_SLOT_COUNT = 3  # 3 slots * 2 (Long + Short) = 6 videos/day (quota-safe)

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
        "name": "Workflow Swap & Verification",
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
    subtext: str = Field(description="Concise supporting takeaway, max 16 words")


class GeneratedDualVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="YouTube 16:9 video title ending with ' | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube Short title including '#Shorts' and ending with ' | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="3-4 sentence educational description of the video")
    long_script: str = Field(description="3.5 to 4 minute spoken narration script (~420-500 words), factual and conversational")
    short_script: str = Field(description="45 to 55 second spoken narration script (~110-130 words), punchy and factual")
    long_beats: list[VideoBeat] = Field(min_length=8, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6)
    tags: list[str] = Field(min_length=5, max_length=12)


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
    clean = re.sub(r"[^\x00-\x7F]+", "", clean).strip()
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


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 6:
        return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    return (56, 189, 248)


def load_history(history_path: Path) -> list[dict[str, Any]]:
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def build_viral_tags(topic_title: str, custom_tags: list[str] | None = None) -> list[str]:
    base = [
        "FutureTech AI Pulse",
        "Artificial Intelligence",
        "AI Engineering",
        "Machine Learning",
        "Software Engineering",
        "Tech Explainer",
    ]
    cleaned_words = [
        w for w in re.sub(r"[^a-zA-Z0-9\s]", "", sanitize_text(topic_title)).split() if len(w) > 3
    ]
    combined = base + (custom_tags or []) + cleaned_words[:6]
    seen: set[str] = set()
    result: list[str] = []
    for tag in combined:
        t = sanitize_text(tag)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            result.append(t)
    return result[:15]


def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Systems (Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "A practical engineering breakdown of why document chunking boundaries determine Retrieval-Augmented Generation accuracy, and how teams design, inspect, and evaluate retrieval pipelines.",
            (
                "Retrieval-Augmented Generation has become the standard pattern for connecting large language models to private or updated knowledge bases. "
                "Yet when teams see inaccurate or incomplete answers in production, they often blame the language model itself rather than inspecting what was retrieved. "
                "In practice, retrieval sets the absolute ceiling on answer quality. If the right context never enters the prompt, even the strongest frontier model cannot synthesize a reliable response. "
                "One of the most common failure modes starts at document ingestion: naive fixed-size chunking. "
                "When a pipeline splits text every five hundred tokens without respecting headings, paragraphs, or list boundaries, it routinely cuts policies, tables, and conditional rules right down the middle. "
                "Imagine a compliance rule that states an exception in the second sentence, but the chunk boundary separates the exception from the main rule. "
                "The retriever fetches only the first half, and the model confidently gives an incomplete answer. "
                "To fix this, strong engineering teams treat chunking as a first-class design decision rather than an afterthought. "
                "First, use structure-aware splitting that respects markdown headers, section boundaries, and table rows so logical units stay intact. "
                "Second, include parent metadata—such as document title, section path, and effective date—inside every chunk's text or metadata payload so the model knows where a snippet came from. "
                "Third, test chunk boundaries directly against real user questions, especially multi-part queries that require combining two related clauses. "
                "Fourth, log and inspect the exact top-k passages returned by your vector or hybrid search before generation happens. "
                "When you inspect raw retrieved passages, missing context becomes immediately obvious. "
                "Finally, enforce strict grounding instructions: require the system to cite retrieved passages or abstain cleanly when the retrieved context does not support a claim. "
                "By fixing chunk boundaries and retrieval visibility first, teams consistently achieve larger accuracy gains than by swapping models alone. "
                "Follow FutureTech AI Pulse for practical, hype-free breakdowns of real-world AI architecture."
            ),
            (
                "Retrieval-Augmented Generation only works as well as the chunks it retrieves. "
                "When teams split documents by a rigid token count, they often slice rules, tables, and exceptions right in half. "
                "The model never sees the missing half, so it gives an incomplete or wrong answer—even if you use the best frontier model. "
                "Instead, split on headings and paragraphs, attach section titles to every chunk, and inspect your retrieved passages before blaming the model. "
                "Follow FutureTech AI Pulse for practical AI engineering breakdowns."
            ),
            [
                ("RETRIEVAL SETS THE CEILING", "Bad context limits even frontier models."),
                ("FIXED-SIZE CHUNKING TRAPS", "Rigid token splits slice rules in half."),
                ("MISSING EXCEPTION CLAUSES", "Half-retrieved policies cause confident errors."),
                ("STRUCTURE-AWARE SPLITTING", "Split on headings, sections, and tables."),
                ("PRESERVE PARENT METADATA", "Keep document and section titles attached."),
                ("TEST ON REAL QUESTIONS", "Evaluate multi-part and edge-case queries."),
                ("INSPECT TOP-K PASSAGES", "Verify raw context before generation."),
                ("GROUNDED ABSTENTION", "Cite sources or abstain when context is missing."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("USE STRUCTURE SPLITTING", "Respect headings, paragraphs, and tables."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
            ],
            ["RAG", "Chunking", "Vector Search", "AI Architecture", "LLM Engineering"],
        ),
        (
            "ai_launch_evaluation_checklist",
            "How Engineers Evaluate New AI Tools (Full Guide) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Tool #Shorts | FutureTech AI Pulse",
            "A grounded engineering checklist for evaluating new AI releases on real-world reliability, rate limits, scaling costs, and data retention policies before production adoption.",
            (
                "Every week brings a wave of new AI product launches, benchmark charts, and polished demo videos. "
                "For builders and engineering teams, the hardest skill is not finding new tools—it is deciding which ones are dependable enough to put into a real workflow. "
                "Public benchmarks and cherry-picked demos rarely tell you how a system behaves on your own messy inputs. "
                "Before adopting a new AI tool or API into production, disciplined teams run a structured four-part evaluation. "
                "First, test reliability on real edge cases from your actual workload. Take twenty to fifty historical examples—including malformed inputs, ambiguous phrasing, and long documents—and measure both accuracy and latency variance. "
                "A model that looks impressive on clean prompts may stall or hallucinate when formatting is inconsistent. "
                "Second, inspect rate limits, concurrency caps, and scaling costs early. Free or introductory tiers often have strict requests-per-minute limits or sudden latency spikes during peak traffic. "
                "Calculate what your cost and latency look like at ten times your initial volume, not just during a prototype. "
                "Third, review data retention, privacy, and training policies before sending any sensitive or proprietary records. "
                "Confirm whether inputs are logged for model training by default, where data is processed, and whether zero-data-retention options are available on your tier. "
                "Fourth, design a clean fallback path from day one. External APIs experience occasional outages and demand spikes, so resilient workflows include timeouts, retries, and graceful degradation. "
                "When you evaluate new launches through reliability, unit economics, data governance, and fallback readiness, you avoid costly rewrites and keep your systems predictable. "
                "Subscribe to FutureTech AI Pulse for measured, engineering-first AI coverage."
            ),
            (
                "New AI releases arrive every week with polished demos, but demos rarely reflect production reality. "
                "Before relying on any new AI tool in your workflow, run three quick checks. "
                "First, test it on messy real inputs from your own edge cases, not clean sample prompts. "
                "Second, check rate limits, latency spikes, and scaling costs before you commit. "
                "Third, verify data retention and training opt-out settings first. "
                "Careful testing saves costly rework later. Subscribe to FutureTech AI Pulse for grounded AI updates."
            ),
            [
                ("BEYOND LAUNCH DEMOS", "Polished demos hide real-world edge cases."),
                ("1. TEST MESSY INPUTS", "Run 20-50 historical edge cases first."),
                ("MEASURE LATENCY VARIANCE", "Check p95 response times under load."),
                ("2. RATE LIMITS & QUOTAS", "Inspect requests-per-minute and daily caps."),
                ("MODEL SCALING COSTS", "Project token costs at 10x volume."),
                ("3. DATA RETENTION RULES", "Verify logging and training opt-outs."),
                ("4. DESIGN FALLBACK PATHS", "Add timeouts, retries, and local backups."),
                ("MEASURED ADOPTION", "Predictable systems beat hype cycles."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy and training settings first."),
                ("BUILD SAFE FALLBACKS", "Plan for API spikes and timeouts."),
            ],
            ["AI Evaluation", "AI Tools", "Software Engineering", "LLM Ops", "Tech Checklist"],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power Semantic Search | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "An architectural walkthrough of how vector embeddings encode semantic meaning, how similarity search works, and why hybrid search outperforms vectors alone.",
            (
                "Traditional keyword search works by matching exact words. If a user searches for 'laptop battery draining fast' and your help article is titled 'notebook power consumption troubleshooting,' exact keyword matching may miss the article completely. "
                "Vector embeddings solve this gap by representing meaning as geometry. "
                "An embedding model takes a piece of text, code, or media and converts it into a dense list of numbers—often hundreds or thousands of dimensions—called a vector. "
                "During training, the model learns to place concepts with similar meanings close together in that high-dimensional space, even when they use completely different words. "
                "When a user submits a query, the search system converts that query into a vector using the same embedding model, then measures the mathematical distance—typically cosine similarity or dot product—against stored document vectors. "
                "The closest vectors represent the most semantically related passages. "
                "However, vector search is not magic, and relying on it alone introduces its own blind spots. "
                "Because embeddings compress meaning into a fixed-length vector, they can struggle with exact product codes, error strings, version numbers, or rare proper nouns. "
                "If someone searches for error code E-4029, a pure semantic search might return generic error articles instead of the exact match. "
                "That is why production search systems combine semantic vector search with lexical keyword search like BM25—an approach called hybrid search—and often add a cross-encoder reranker on the top candidates. "
                "Hybrid search captures both conceptual meaning and exact identifiers, while reranking filters out weak matches before a language model ever writes an answer. "
                "Follow FutureTech AI Pulse for clear, practical explanations of core AI building blocks."
            ),
            (
                "Exact keyword search fails when users phrase questions differently from your documents. "
                "Embeddings fix this by converting text into numerical vectors that capture semantic meaning, placing related concepts close together in vector space. "
                "But pure vector search has a blind spot: it can miss exact error codes, IDs, or model numbers. "
                "Production teams pair vector search with keyword search—hybrid search—plus relevance filtering for dependable results. "
                "More practical AI explainers on FutureTech AI Pulse."
            ),
            [
                ("THE KEYWORD GAP", "Exact matching misses different phrasing."),
                ("MEANING AS VECTORS", "Embeddings map text into numerical space."),
                ("GEOMETRY = SIMILARITY", "Related concepts sit close together."),
                ("COSINE DISTANCE SEARCH", "Queries match nearest stored vectors."),
                ("THE VECTOR BLIND SPOT", "Embeddings can miss exact IDs and codes."),
                ("HYBRID SEARCH WINS", "Combine semantic vectors with BM25 keywords."),
                ("RERANK TOP CANDIDATES", "Score relevance before generating answers."),
                ("CORE AI BUILDING BLOCK", "Reliable retrieval powers reliable AI."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("WATCH THE BLIND SPOT", "Exact codes still need keyword search."),
                ("PAIR WITH RERANKING", "Filter weak matches before answering."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
            ["Embeddings", "Semantic Search", "Vector Database", "Hybrid Search", "RAG"],
        ),
        (
            "context_engineering_fundamentals",
            "Context Engineering: Why Prompts Alone Fail | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "Why shaping system instructions, retrieved facts, and output constraints systematically outperforms clever prompt wording.",
            (
                "For a long time, people treated getting better results from language models as a search for magic phrasing—so-called prompt tricks. "
                "As AI systems move from one-off chat experiments into repeatable workflows, engineers increasingly focus on a broader discipline: context engineering. "
                "Context engineering is the practice of deliberately designing everything inside the model's context window at the moment it generates a response. "
                "That includes the system instructions, the task constraints, the retrieved reference facts, tool outputs, and the conversation history. "
                "Even with huge context windows, dumping everything into a prompt degrades output quality. "
                "Irrelevant history, conflicting instructions, and noisy boilerplate dilute attention and increase both latency and token cost. "
                "Effective context engineering follows four core principles. "
                "First, keep system instructions explicit and unambiguous, stating the role, scope boundaries, and what the model should do when information is missing. "
                "Second, curate retrieved facts aggressively so only high-relevance passages enter the window. "
                "Third, enforce structured outputs using schemas—like JSON models—whenever downstream code consumes the result, eliminating brittle text parsing. "
                "Fourth, trim or summarize stale conversation turns so earlier mistakes do not anchor future responses. "
                "When you treat the context window like a scarce, high-value memory budget rather than a dumping ground, model behavior becomes far more consistent and debuggable. "
                "Follow FutureTech AI Pulse for practical AI workflow engineering."
            ),
            (
                "Consistent AI behavior rarely comes from clever prompt wording alone—it comes from context engineering. "
                "That means curating everything inside the model's window: clear system rules, relevant facts, and strict output schemas. "
                "Dumping cluttered history or noisy documents into a huge context window still degrades accuracy and slows responses. "
                "Keep instructions explicit, feed only relevant context, and test with real edge cases. "
                "Follow FutureTech AI Pulse for practical AI workflows."
            ),
            [
                ("BEYOND PROMPT TRICKS", "Structure beats clever phrasing."),
                ("WHAT IS CONTEXT?", "Instructions, facts, history, and schemas."),
                ("NOISE HURTS ACCURACY", "Cluttered windows dilute model attention."),
                ("1. EXPLICIT BOUNDARIES", "Define rules and abstention behavior."),
                ("2. CURATE RETRIEVAL", "Feed only high-signal reference facts."),
                ("3. STRUCTURED SCHEMAS", "Use JSON schemas for reliable parsing."),
                ("4. PRUNE STALE HISTORY", "Prevent old errors from anchoring outputs."),
                ("DEBUGGABLE WORKFLOWS", "Clean context yields consistent results."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries early."),
                ("USE OUTPUT SCHEMAS", "Validate structured responses cleanly."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
            ["Context Engineering", "Prompt Engineering", "LLM Workflows", "Structured Outputs", "AI"],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating Workflows With AI | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "How to standardize manual steps, define output checks, keep human checkpoints, and build fallbacks before automating with AI.",
            (
                "Automating a repetitive workflow with AI is tempting, especially when an early prototype looks smooth. "
                "Yet teams that jump straight from a manual process to full autonomy often discover that automation amplifies hidden ambiguities. "
                "If humans were silently fixing edge cases in a manual workflow, an automated pipeline will fail on those exact cases at scale. "
                "Before automating any workflow with AI, follow four practical engineering steps. "
                "Step one: standardize and document the manual process first. If you cannot write down the decision rules clearly for a human, an AI agent will not infer them reliably. "
                "Step two: define objective quality criteria and automated validation checks. Check schemas, required fields, length limits, and error states in code before any output is published or acted upon. "
                "Step three: keep human checkpoints on high-stakes or irreversible actions—such as sending external communications, modifying production records, or publishing content—until accuracy is proven over dozens of runs. "
                "Step four: build deterministic fallbacks for outages, rate limits, and low-confidence outputs. Every external model call should have a timeout and a safe fallback path so one transient error does not crash the entire pipeline. "
                "Start small, measure real-world failure rates, and expand autonomy only where verification is solid. "
                "Subscribe to FutureTech AI Pulse for steady, reliable AI engineering practices."
            ),
            (
                "Automating a workflow with AI works best after the manual process is already clear and predictable. "
                "Before turning on full automation, follow four steps: standardize the manual rules, define objective quality checks in code, keep human checkpoints on high-stakes actions, and build deterministic fallbacks when APIs fail. "
                "Start small and measure real accuracy before scaling. Subscribe to FutureTech AI Pulse."
            ),
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual rules before adding AI."),
                ("HIDDEN HUMAN FIXES", "Automation exposes undocumented edge cases."),
                ("1. DOCUMENT THE STEPS", "Make decision criteria explicit first."),
                ("2. VALIDATE IN CODE", "Check schemas, bounds, and formats."),
                ("3. HUMAN CHECKPOINTS", "Gate high-stakes or external actions."),
                ("4. BUILD FALLBACKS", "Handle timeouts and API limits gracefully."),
                ("MEASURE REAL ACCURACY", "Track failure rates across runs."),
                ("RELIABLE AUTOMATION", "Scale autonomy only after verification."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set clear code checks for valid outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes actions and outputs."),
                ("BUILD A FALLBACK", "Plan for outages or rate limits."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
            ["AI Automation", "Workflow Design", "Agent Engineering", "Reliability", "DevOps"],
        ),
    ]
    topic_key, long_title, short_title, desc, long_script, short_script, raw_long_beats, raw_short_beats, tags = base_topics[
        slot_index % len(base_topics)
    ]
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
        "tags": tags,
    }


def generate_dual_spec_with_gemini(
    client: Any,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a dual educational video package for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- long_script: ~420-500 words (3.5 to 4 minutes spoken) with 8 to 12 detailed visual beats.\n"
        "- short_script: ~110-130 words (45 to 55 seconds spoken) with 5 to 6 concise visual beats.\n"
        "- short_title must contain '#Shorts' and be under 90 chars; long_title under 95 chars."
    )

    # Cleaned-up active Gemini models (deprecated gemini-2.5-flash removed)
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
            try:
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
                print(f"   [Slot {slot_index + 1}] Gemini '{g_model}' attempt {attempt + 1} note: {e}")
                if "404" in str(e) or "NOT_FOUND" in str(e):
                    break
                time.sleep(2)

    raise RuntimeError("All Gemini model API attempts failed.")


def prepare_speech_text(text: str) -> str:
    if not text:
        return ""
    clean = sanitize_text(text)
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
        "en-US-GuyNeural",
    ]
    voice = voices[slot_index % len(voices)]

    if edge_tts:
        try:
            async def run_edge() -> None:
                communicate = edge_tts.Communicate(speech_text, voice, rate="+2%", pitch="-1Hz")
                await communicate.save(str(audio_path))

            asyncio.run(run_edge())
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Edge TTS note ({voice}): {e}. Switching to gTTS fallback...")

    if gTTS is not None:
        tts = gTTS(text=speech_text.strip(), lang=lang, slow=False)
        tts.save(str(audio_path))
        return

    raise RuntimeError("Neither edge-tts nor gTTS is available to generate voiceover audio.")


def get_audio_duration_seconds(audio_path: Path, fallback_script: str = "") -> float:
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

    words = len(fallback_script.split()) if fallback_script else 120
    return max(20.0, float(words) * 0.42)


def render_beat_base_array(
    width: int,
    height: int,
    format_name: str,
    headline: str,
    subtext: str,
    accent_hex: str,
    step_num: int,
    total_steps: int,
    disclosure: str,
    is_short: bool,
) -> tuple[np.ndarray, tuple[int, int, int, int], tuple[int, int, int]]:
    """Pre-render a beat's static frame once and return (rgb_array, bar_box, accent_rgb)."""
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    if is_short:
        title_font = load_font(56, bold=True)
        body_font = load_font(36, bold=False)
        tag_font = load_font(25, bold=True)
        small_font = load_font(22, bold=False)
        margin_x = 80
        header_y0, header_y1 = 140, 220
        card_top, card_bottom = 420, height - 460
        inner_pad = 50
        title_step, body_step = 72, 50
        disc_y = height - 320
        bar_y0, bar_y1 = card_bottom - 70, card_bottom - 56
    else:
        title_font = load_font(62, bold=True)
        body_font = load_font(38, bold=False)
        tag_font = load_font(26, bold=True)
        small_font = load_font(22, bold=False)
        margin_x = 110
        header_y0, header_y1 = 70, 145
        card_top, card_bottom = 200, height - 170
        inner_pad = 60
        title_step, body_step = 78, 52
        disc_y = height - 115
        bar_y0, bar_y1 = card_bottom - 65, card_bottom - 51

    draw.rounded_rectangle(
        [margin_x, header_y0, width - margin_x, header_y1],
        radius=16,
        fill=card_bg,
        outline=accent_hex,
        width=3,
    )
    draw.text(
        (margin_x + 30, header_y0 + 22),
        f"FUTURETECH AI PULSE  •  {format_name.upper()}",
        fill="#F8FAFC",
        font=tag_font,
    )
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text(
        (width - margin_x - 30 - (s_bbox[2] - s_bbox[0]), header_y0 + 22),
        step_label,
        fill=accent_hex,
        font=tag_font,
    )

    draw.rounded_rectangle(
        [margin_x, card_top, width - margin_x, card_bottom],
        radius=28,
        fill=card_bg,
        outline=accent_hex,
        width=4,
    )
    content_x = margin_x + inner_pad
    max_text_w = width - 2 * content_x
    draw.rectangle([content_x, card_top + 55, content_x + 110, card_top + 69], fill=accent_hex)

    y = card_top + 105
    for line in wrap_text(draw, sanitize_text(headline), title_font, max_text_w):
        draw.text((content_x, y), line, fill="#FFFFFF", font=title_font)
        y += title_step

    y += 28
    for line in wrap_text(draw, sanitize_text(subtext), body_font, max_text_w):
        draw.text((content_x, y), line, fill="#CBD5E1", font=body_font)
        y += body_step

    bar_x0, bar_x1 = content_x, width - content_x
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=7, fill="#334155")

    d_y = disc_y
    for line in wrap_text(draw, disclosure, small_font, width - 2 * margin_x):
        draw.text((margin_x, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 28

    return np.asarray(img, dtype=np.uint8), (bar_x0, bar_y0, bar_x1, bar_y1), hex_to_rgb(accent_hex)


def render_silent_video(
    spec: dict[str, Any],
    silent_video_path: Path,
    disclosure: str,
    total_duration: float,
    is_short: bool,
) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats = spec["short_beats"] if is_short else spec["long_beats"]
    if is_short:
        total_duration = min(total_duration, 58.0)

    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / max(1, len(beats))))

    # Both 1920 and 1080 are divisible by 8 -> macro_block_size=8 avoids 1088 resizing warnings
    writer = imageio.get_writer(
        str(silent_video_path),
        fps=fps,
        codec="libx264",
        macro_block_size=8,
        ffmpeg_params=["-preset", "ultrafast"],
    )
    try:
        for b_idx, beat in enumerate(beats):
            base_arr, (bar_x0, bar_y0, bar_x1, bar_y1), accent_rgb = render_beat_base_array(
                width=width,
                height=height,
                format_name=spec["format_name"],
                headline=beat["headline"],
                subtext=beat["subtext"],
                accent_hex=spec["accent"],
                step_num=b_idx + 1,
                total_steps=len(beats),
                disclosure=disclosure,
                is_short=is_short,
            )
            bar_span = bar_x1 - bar_x0
            frame_buf = base_arr.copy()
            for f_idx in range(frames_per_beat):
                progress = max(0.05, min(1.0, (f_idx + 1) / frames_per_beat))
                fill_x1 = bar_x0 + int(bar_span * progress)
                frame_buf[bar_y0:bar_y1, bar_x0:fill_x1] = accent_rgb
                writer.append_data(frame_buf)
    finally:
        writer.close()


def generate_thumbnail(
    title_text: str,
    badge_text: str,
    accent_hex: str,
    is_short: bool,
    output_path: Path,
) -> Path:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    draw.rectangle([14, 14, width - 14, height - 14], outline=accent_hex, width=10)
    badge_font = load_font(36 if is_short else 40, bold=True)
    title_font = load_font(68 if is_short else 72, bold=True)

    badge_y = 140 if is_short else 55
    badge_box = [60, badge_y, width - 60 if is_short else 660, badge_y + 85]
    draw.rounded_rectangle(badge_box, radius=14, fill="#E11D48", outline="#FFFFFF", width=3)
    draw.text((90, badge_y + 20), sanitize_text(badge_text).upper(), fill="#FFFFFF", font=badge_font)

    clean_t = sanitize_text(title_text).split("|")[0].replace("#Shorts", "").strip().upper()
    words = clean_t.split()[:6]
    hook_text = " ".join(words) if words else "AI ENGINEERING BREAKDOWN"

    box_top = 560 if is_short else 200
    box_bottom = height - 480 if is_short else height - 70
    draw.rounded_rectangle([60, box_top, width - 60, box_bottom], radius=24, fill=card_bg, outline=accent_hex, width=5)

    y = box_top + 70
    for idx, line in enumerate(wrap_text(draw, hook_text, title_font, width - 180)[:4]):
        color = "#FACC15" if idx == 0 else "#FFFFFF"
        draw.text((95, y), line, fill=color, font=title_font)
        y += 88

    img.save(str(output_path))
    return output_path


def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path, max_seconds: float | None = None) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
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
    ]
    if max_seconds is not None:
        cmd.extend(["-t", f"{max_seconds:.2f}"])
    cmd.append(str(final_mp4_path))
    subprocess.run(cmd, check=True)


def get_youtube_client() -> Any | None:
    if Credentials is None or build is None:
        return None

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
    tags: list[str],
    privacy_status: str,
    thumbnail_path: Path | None = None,
) -> str | None:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "🤖 AI TRANSPARENCY: Educational commentary with synthetic visuals and AI voiceover.\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    full_description = f"{description[:3600]}{affiliate_footer}"

    body = {
        "snippet": {
            "title": sanitize_text(title)[:100],
            "description": full_description,
            "tags": build_viral_tags(title, tags),
            "categoryId": "28",  # Science & Technology
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    try:
        response = None
        while response is None:
            _, response = request.next_chunk()
        video_id = response.get("id", "")
        if not video_id:
            raise RuntimeError(f"YouTube upload returned no video id: {response}")

        if thumbnail_path and thumbnail_path.exists():
            try:
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path)),
                ).execute()
            except Exception as thumb_exc:
                print(f"   ⚠️ Thumbnail upload note: {thumb_exc}")
        return video_id
    except (ResumableUploadError, HttpError) as exc:
        err_str = str(exc)
        if "429" in err_str or "quota" in err_str.lower() or "uploadLimitExceeded" in err_str:
            print(f"⚠️ YouTube Daily Upload Quota Exceeded (429): {exc}. Preserving local MP4.")
            return None
        raise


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

    # Rotate 3 slots per run (3 Longs + 3 Shorts = 6 videos/day, YouTube quota-safe)
    day_offset = now_utc.timetuple().tm_yday % len(CONTENT_FORMATS)
    selected_formats = [
        CONTENT_FORMATS[(day_offset + i) % len(CONTENT_FORMATS)]
        for i in range(DAILY_SLOT_COUNT)
    ]

    print("=" * 70)
    print(f"🚀 STARTING QUOTA-SAFE 3-SLOT DUAL VIDEO AUTOMATION (3 LONGS + 3 SHORTS = 6 VIDEOS)")
    print("=" * 70)

    manifest: list[dict[str, Any]] = []
    quota_hit = False

    for idx, fmt in enumerate(selected_formats):
        print(f"\n🎬 SLOT #{idx + 1}/{DAILY_SLOT_COUNT}: {fmt['name']}")
        if gemini_client is not None:
            try:
                spec = generate_dual_spec_with_gemini(
                    client=gemini_client,
                    slot_index=idx,
                    fmt=fmt,
                    recent_topics=recent_topics,
                    run_id=run_id,
                )
            except Exception as exc:
                print(f"   [Slot {idx + 1}] Gemini fallback ({exc})")
                spec = fallback_spec((day_offset + idx) % len(CONTENT_FORMATS), fmt, run_id, used_keys)
        else:
            spec = fallback_spec((day_offset + idx) % len(CONTENT_FORMATS), fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # --- 1. Long-Form Masterclass (16:9 Widescreen, 3.5-4.0 mins) ---
        long_audio = slot_dir / "voiceover_long.mp3"
        generate_voiceover_mp3(spec["long_script"], long_audio, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio, spec["long_script"])

        long_silent = slot_dir / "silent_long.mp4"
        render_silent_video(spec, long_silent, disclosure, long_duration, is_short=False)

        long_mp4 = slot_dir / "video_long.mp4"
        mux_voiceover_into_mp4(long_silent, long_audio, long_mp4)
        thumb_long = generate_thumbnail(spec["long_title"], "MASTERCLASS", spec["accent"], is_short=False, output_path=slot_dir / "thumb_long.png")

        long_id = None
        if youtube_client is not None and not quota_hit:
            try:
                print(f"   🚀 [Slot {idx + 1}/{DAILY_SLOT_COUNT} LONG] Uploading '{spec['long_title']}'...")
                long_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_mp4,
                    title=spec["long_title"],
                    description=spec["summary_description"],
                    tags=spec.get("tags", []),
                    privacy_status=privacy_status,
                    thumbnail_path=thumb_long,
                )
                if long_id:
                    print(f"   🎉 [Slot {idx + 1} LONG] Live: https://youtu.be/{long_id}")
                else:
                    quota_hit = True
            except Exception as exc:
                print(f"   ⚠️ [Slot {idx + 1} LONG] Upload failed: {exc}")

        # --- 2. YouTube Short (9:16 Vertical, <= 58.0 seconds) ---
        short_audio = slot_dir / "voiceover_short.mp3"
        generate_voiceover_mp3(spec["short_script"], short_audio, slot_index=idx)
        short_duration = min(58.0, get_audio_duration_seconds(short_audio, spec["short_script"]))

        short_silent = slot_dir / "silent_short.mp4"
        render_silent_video(spec, short_silent, disclosure, short_duration, is_short=True)

        short_mp4 = slot_dir / "video_short.mp4"
        mux_voiceover_into_mp4(short_silent, short_audio, short_mp4, max_seconds=58.0)
        thumb_short = generate_thumbnail(spec["short_title"], "HOT SHORT", spec["accent"], is_short=True, output_path=slot_dir / "thumb_short.png")

        short_id = None
        if youtube_client is not None and not quota_hit:
            try:
                print(f"   🚀 [Slot {idx + 1}/{DAILY_SLOT_COUNT} SHORT] Uploading '{spec['short_title']}'...")
                short_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_mp4,
                    title=spec["short_title"],
                    description=spec["summary_description"] + " #Shorts",
                    tags=spec.get("tags", []) + ["Shorts"],
                    privacy_status=privacy_status,
                    thumbnail_path=thumb_short,
                )
                if short_id:
                    print(f"   🎉 [Slot {idx + 1} SHORT] Live: https://youtu.be/{short_id}")
                else:
                    quota_hit = True
            except Exception as exc:
                print(f"   ⚠️ [Slot {idx + 1} SHORT] Upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "title": spec["long_title"],
            "short_title": spec["short_title"],
            "format_key": fmt["key"],
            "long_video_path": str(long_mp4),
            "short_video_path": str(short_mp4),
            "long_youtube_id": long_id,
            "short_youtube_id": short_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)
        recent_topics.append(spec["long_title"])
        used_keys.add(spec["topic_key"])
        history.append(entry)

    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n✅ All {DAILY_SLOT_COUNT * 2} daily videos ({DAILY_SLOT_COUNT} Longs + {DAILY_SLOT_COUNT} Shorts) processed! Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
