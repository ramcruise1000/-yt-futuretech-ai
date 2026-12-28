import datetime as dt
import html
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
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = Request = build = HttpError = MediaFileUpload = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

try:
    from viral_skill_engine import acquire_consolidated_viral_skill, format_skill_prompt_block
except ImportError:
    acquire_consolidated_viral_skill = None
    format_skill_prompt_block = None

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
DEFAULT_GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.8-flash").split(",")
    if m.strip()
]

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
        "name": "Workflow Swap Deep Dive",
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


class DualVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="16:9 Long-form YouTube title ending with ' | FutureTech AI Pulse', under 95 chars, NO #Shorts")
    long_description: str = Field(description="3-4 sentence educational description for the long-form video with key takeaways")
    long_spoken_script: str = Field(description="2.5 to 3.5 minute spoken narration script (~340-440 words), factual and non-hype")
    long_beats: list[VideoBeat] = Field(min_length=7, max_length=10)
    short_title: str = Field(description="9:16 Short title with '#Shorts' at the end, under 90 chars")
    short_description: str = Field(description="1-2 sentence punchy summary for the YouTube Short")
    short_spoken_script: str = Field(description="40-55 second spoken narration script (~100-130 words) summarizing the core insight")
    short_beats: list[VideoBeat] = Field(min_length=4, max_length=6)
    thumb_hook: str = Field(description="Bold 2-4 word uppercase thumbnail hook (e.g. 'WHY RAG FAILS')")


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = html.unescape(str(text))
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = clean.replace("<", " ").replace(">", " ")
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", clean, flags=re.IGNORECASE)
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
            "Why Bad Chunking Breaks RAG Answers | FutureTech AI Pulse",
            "How splitting documents mid-rule hurts retrieval accuracy, how hybrid search and overlap fix chunk boundaries, and how teams evaluate RAG pipelines in production.",
            (
                "Retrieval-Augmented Generation only performs as well as the text chunks it retrieves. "
                "When engineering teams split a policy manual, API reference, or contract by a fixed character count, they often slice right through a critical condition or exception. "
                "The language model then receives a half-finished rule and confidently fills in the missing logic from general training priors. "
                "To prevent silent retrieval failures, start with structure-aware chunking that respects headings, paragraphs, and table boundaries rather than arbitrary token counts. "
                "Add a small sliding overlap between neighboring chunks so cross-sentence references stay intact, and store parent section titles in metadata so the model knows where a snippet came from. "
                "Next, pair dense vector search with keyword or BM25 matching—because exact error codes, model IDs, and product names are often missed by pure semantic similarity. "
                "After retrieval, apply a lightweight reranker to promote the passages that directly answer the user's question and drop noisy distractors. "
                "Finally, build a small evaluation set of real messy questions and inspect the exact retrieved passages before blaming the generator model. "
                "Require the system to cite its source passages or abstain when evidence is missing. Follow FutureTech AI Pulse for practical AI engineering deep dives."
            ),
            [
                ("CHUNK BOUNDARIES MATTER", "Fixed-size splits silently sever critical rules."),
                ("USE DOCUMENT STRUCTURE", "Split on headings, paragraphs, and tables first."),
                ("ADD SMART OVERLAP", "Preserve context across adjacent chunk borders."),
                ("ATTACH SECTION METADATA", "Keep parent titles and source IDs attached."),
                ("COMBINE DENSE + KEYWORD", "Hybrid search catches exact codes and IDs."),
                ("RERANK RETRIEVED CHUNKS", "Filter noisy matches before prompt assembly."),
                ("INSPECT SOURCE PASSAGES", "Debug retrieval quality before changing prompts."),
                ("ENFORCE CITATIONS", "Require grounded answers or honest abstention."),
            ],
            "Why Bad Chunking Breaks RAG #Shorts",
            "How fixed-size chunking breaks RAG answers and the 3 fixes teams use. #Shorts",
            (
                "Retrieval-Augmented Generation only works as well as the chunks it retrieves. "
                "Splitting a document by a fixed character count often slices right through a rule, causing the model to guess the rest. "
                "Fix it with structure-aware splitting, small chunk overlap, and hybrid vector plus keyword search. "
                "Follow FutureTech AI Pulse for daily practical AI breakdowns."
            ),
            [
                ("WHY RAG ANSWERS FAIL", "Bad chunking breaks strong models."),
                ("RESPECT DOC STRUCTURE", "Split by headings and paragraphs."),
                ("ADD HYBRID SEARCH", "Combine vectors with exact keywords."),
                ("INSPECT RETRIEVAL", "Verify passages before blaming the LLM."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ],
            "WHY RAG FAILS",
        ),
        (
            "ai_launch_evaluation_checklist",
            "5 Checks Before Adopting Any New AI Tool | FutureTech AI Pulse",
            "Practical engineering checks for reliability, latency, rate limits, data retention, and fallback paths before shipping a new AI tool.",
            (
                "Every week brings a new AI model launch with polished demo videos and impressive benchmark charts. "
                "Before your team relies on a new tool in production, run five practical engineering checks that demos rarely show. "
                "First, test on your own messy edge cases—abbreviations, malformed tables, and ambiguous user requests—rather than clean benchmark prompts. "
                "Second, measure tail latency and throughput under concurrent load, because a three-second demo response can turn into a thirty-second bottleneck at scale. "
                "Third, inspect rate limits, token quotas, and pricing tiers so a traffic spike does not break your budget or stall your pipeline. "
                "Fourth, review data retention, zero-data-retention options, and training opt-out policies to ensure sensitive customer records stay protected. "
                "Fifth, verify that you can swap models or fall back cleanly when an upstream endpoint degrades or deprecates an older model ID. "
                "Teams that standardize these five checks adopt new AI capabilities faster while avoiding painful rewrites later. "
                "Subscribe to FutureTech AI Pulse for grounded AI engineering breakdowns."
            ),
            [
                ("BEYOND LAUNCH DEMOS", "Polished clips hide real production edge cases."),
                ("1. MESSY REAL INPUTS", "Test noisy text, tables, and ambiguous queries."),
                ("2. TAIL LATENCY", "Measure p95 response time under real load."),
                ("3. QUOTAS & PRICING", "Audit rate limits and scaling cost early."),
                ("4. DATA RETENTION", "Verify privacy and training opt-out rules."),
                ("5. CLEAN FALLBACKS", "Avoid lock-in to a single model endpoint."),
                ("TRACK MODEL LIFECYCLES", "Plan ahead for model deprecations."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
            "5 Checks Before Using New AI Tools #Shorts",
            "Run these 5 engineering checks before trusting a new AI launch. #Shorts",
            (
                "New AI launches look effortless in demos, but production is different. "
                "Before adopting a new tool, test it on messy real inputs, measure tail latency, check rate limits and pricing, "
                "verify data retention policies, and build a fallback model path. "
                "Subscribe to FutureTech AI Pulse for grounded AI engineering."
            ),
            [
                ("BEYOND THE DEMO", "Test tools on messy edge cases."),
                ("CHECK LATENCY & CAPS", "Measure p95 speed and rate limits."),
                ("VERIFY DATA PRIVACY", "Confirm retention and training rules."),
                ("KEEP A FALLBACK", "Never depend on one single endpoint."),
                ("@FUTURETECHAI PULSE", "Practical AI without the hype."),
            ],
            "TEST BEFORE TRUSTING",
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings & Vector Search Actually Work | FutureTech AI Pulse",
            "A clear technical walkthrough of how embeddings encode meaning into vectors, how similarity search works, and where vector search needs guardrails.",
            (
                "Traditional keyword search looks for exact character matches, which fails when two people describe the same idea with different words. "
                "Embeddings solve this by mapping sentences, documents, code, or images into dense numerical vectors inside a high-dimensional space. "
                "During training, the embedding model learns to place passages with similar meaning closer together and unrelated topics farther apart. "
                "When a user asks a question, the system converts that query into a vector using the exact same embedding model and measures geometric distance—most often cosine similarity—against stored document vectors. "
                "To keep search fast across millions of chunks, vector databases use approximate nearest neighbor indexes such as HNSW instead of comparing every single vector one by one. "
                "However, semantic search has blind spots: negation, rare product codes, and strict date filters can confuse pure vector similarity. "
                "That is why production systems combine vector search with metadata filters, keyword matching, and minimum similarity thresholds before passing context to an LLM. "
                "Follow FutureTech AI Pulse for clear breakdowns of core AI building blocks."
            ),
            [
                ("MEANING AS VECTORS", "Convert text into coordinates of meaning."),
                ("SAME MODEL REQUIRED", "Query and docs must share one embedder."),
                ("COSINE SIMILARITY", "Measure angle between query and doc vectors."),
                ("FAST ANN INDEXES", "HNSW scales search to millions of chunks."),
                ("BLIND SPOTS EXIST", "Negation and exact IDs can fool vectors."),
                ("ADD METADATA FILTERS", "Enforce dates, categories, and permissions."),
                ("SET SCORE THRESHOLDS", "Drop weak matches before prompting."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
            "How Embeddings Power Semantic Search #Shorts",
            "How vector embeddings map meaning and where hybrid filters help. #Shorts",
            (
                "Embeddings convert text into numerical vectors so AI systems can search by meaning instead of exact keywords. "
                "Related ideas sit close together in vector space, allowing fast nearest-neighbor retrieval. "
                "Pair vectors with metadata filters and keyword matching to catch exact IDs and dates. "
                "Follow FutureTech AI Pulse for daily AI explainers."
            ),
            [
                ("MEANING AS NUMBERS", "Vectors capture semantic similarity."),
                ("DISTANCE = RELEVANCE", "Similar concepts cluster together."),
                ("WATCH BLIND SPOTS", "Combine vectors with keyword filters."),
                ("FILTER WEAK MATCHES", "Keep noisy passages out of prompts."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made clear."),
            ],
            "HOW VECTORS WORK",
        ),
        (
            "context_engineering_fundamentals",
            "Context Engineering Explained: Better AI Outputs | FutureTech AI Pulse",
            "Why structuring instructions, retrieved facts, tool outputs, and memory budgets outperforms clever prompt phrasing.",
            (
                "Many teams spend hours tweaking a single sentence in a prompt when the real bottleneck is context engineering. "
                "Context engineering is the discipline of deciding everything the model sees at inference time: system rules, retrieved facts, tool outputs, and conversation history. "
                "Even the strongest frontier model degrades when irrelevant chat history, conflicting instructions, or bloated tool logs crowd its context window. "
                "Start by keeping system instructions crisp, ordered, and unambiguous, placing critical output constraints where they are easy to follow. "
                "Second, curate retrieved context aggressively—include only passages relevant to the current turn instead of dumping entire files. "
                "Third, summarize or compact older conversation turns so long sessions retain key decisions without repeating noise. "
                "Fourth, separate verified source facts from user hypotheses so the model never confuses an assumption with ground truth. "
                "When you treat the context window like scarce working memory, accuracy improves and token costs drop at the same time. "
                "Subscribe to FutureTech AI Pulse for practical AI workflow engineering."
            ),
            [
                ("CONTEXT IS THE ENGINE", "Everything in the window shapes outputs."),
                ("CUT HISTORY CLUTTER", "Compact old turns to keep signal high."),
                ("CLEAR CONSTRAINTS", "State rules and format boundaries explicitly."),
                ("CURATE RETRIEVAL", "Pass only relevant passages, not full dumps."),
                ("SEPARATE FACTS", "Distinguish user claims from source evidence."),
                ("LOWER TOKEN WASTE", "Cleaner context cuts latency and cost."),
                ("TEST WITH REAL CASES", "Evaluate changes on actual user workflows."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
            "Why Context Engineering Beats Prompt Tricks #Shorts",
            "How managing the context window improves AI reliability and cuts cost. #Shorts",
            (
                "Prompt wording matters far less than context engineering—controlling the instructions, retrieved facts, "
                "and conversation history inside the model's working memory. "
                "Cut irrelevant history, pass only verified passages, and separate assumptions from source facts. "
                "Follow FutureTech AI Pulse for practical AI workflows."
            ),
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("REMOVE CLUTTER", "Compact old turns and noisy logs."),
                ("GROUND IN EVIDENCE", "Keep only relevant source passages."),
                ("LOWER COST & LATENCY", "Focused context runs faster and cleaner."),
                ("@FUTURETECHAI PULSE", "Practical AI systems daily."),
            ],
            "CONTEXT ENGINEERING",
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating Any AI Workflow | FutureTech AI Pulse",
            "How to standardize manual steps, define validation checks, add human review gates, and build resilient fallbacks before automating with AI.",
            (
                "Automating a messy manual workflow with AI rarely fixes the mess—it usually just scales errors faster. "
                "Before turning any multi-step process into an autonomous pipeline, lock down four foundational steps. "
                "First, document and stabilize the manual workflow so inputs, edge cases, and expected outputs are crystal clear. "
                "Second, define automated quality gates: schema validation, word-count checks, and factual verification before anything is published or sent. "
                "Third, place human-in-the-loop review on irreversible or high-stakes actions such as financial transfers, external emails, or public releases. "
                "Fourth, design explicit fallbacks and timeouts so an API outage or rate-limit error fails gracefully instead of silently corrupting state. "
                "Teams that follow these four steps build automations they can actually leave running unattended with confidence. "
                "Subscribe to FutureTech AI Pulse for steady, reliable AI engineering."
            ),
            [
                ("STANDARDIZE FIRST", "Clarify manual steps before adding AI."),
                ("ADD QUALITY GATES", "Validate schemas, counts, and safety rules."),
                ("KEEP HUMAN CHECKS", "Gate irreversible or high-stakes actions."),
                ("HANDLE API TIMEOUTS", "Set explicit network timeouts and retries."),
                ("DESIGN FALLBACKS", "Fail safely without corrupting saved state."),
                ("LOG EVERY DECISION", "Keep an audit trail of inputs and outputs."),
                ("SCALE GRADUALLY", "Start with low-risk tasks and measure."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
            "4 Steps Before Automating With AI #Shorts",
            "Standardize, validate, gate, and build fallbacks before automating. #Shorts",
            (
                "Automating a broken process with AI just creates faster errors. "
                "Before automating any workflow, standardize the manual steps, add automated schema and quality checks, "
                "keep human review on high-stakes actions, and build clean timeouts and fallbacks. "
                "Subscribe to FutureTech AI Pulse."
            ),
            [
                ("FIX THE PROCESS FIRST", "Never automate an unclear workflow."),
                ("VALIDATE OUTPUTS", "Check schemas and rules automatically."),
                ("ADD FALLBACK PATHS", "Handle API limits and timeouts cleanly."),
                ("SCALE WITH PROOF", "Measure real accuracy before expanding."),
                ("@FUTURETECHAI PULSE", "Reliable AI automation."),
            ],
            "AUTOMATE SAFELY",
        ),
    ]
    tkey, ltitle, ldesc, lscript, lbeats, stitle, sdesc, sscript, sbeats, hook = base_topics[slot_index % len(base_topics)]
    unique_key = f"{tkey}_{run_id}_{slot_index + 1}" if tkey in used_keys else tkey
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "thumb_hook": hook,
        "long_title": ltitle,
        "long_description": ldesc,
        "long_spoken_script": lscript,
        "long_beats": [{"headline": h, "subtext": s} for h, s in lbeats],
        "short_title": stitle,
        "short_description": sdesc,
        "short_spoken_script": sscript,
        "short_beats": [{"headline": h, "subtext": s} for h, s in sbeats],
    }


def generate_dual_spec_with_gemini(
    client: Any,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
    skill_block: str = "",
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a DUAL educational video package (1 Long-Form 16:9 video + 1 derived 9:16 Short) "
        f"for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n\n"
        f"{skill_block}\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- long_spoken_script: 2.5 to 3.5 minutes (~340-440 words), deep step-by-step explanation, with 7 to 10 long_beats.\n"
        "- short_spoken_script: 40-55 seconds (~100-130 words) distilling the sharpest insight for vertical Shorts, with 4 to 6 short_beats.\n"
        "- long_title must NOT include #Shorts; short_title MUST end with #Shorts.\n"
        "- thumb_hook must be 2 to 4 bold uppercase words."
    )

    for g_model in DEFAULT_GEMINI_MODELS:
        try:
            response = client.models.generate_content(
                model=g_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DualVideoSpec,
                    temperature=0.8,
                ),
            )
            parsed = DualVideoSpec.model_validate_json(response.text or "{}")
            data = parsed.model_dump()
            data["format_key"] = fmt["key"]
            data["format_name"] = fmt["name"]
            data["accent"] = fmt["accent"]
            return data
        except Exception as e:
            print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' note: {e}")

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

    if os.environ.get("ALLOW_SYNTHETIC_AUDIO") == "1":
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            dur_sec = max(4.0, min(12.0, len(script_text.split()) * 0.04))
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur_sec}",
                    "-c:a", "libmp3lame", "-q:a", "4", str(audio_path),
                ],
                check=True,
                capture_output=True,
            )
            return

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
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(audio_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return max(5.0, float(proc.stdout.strip()))
        except Exception:
            pass
    return 45.0


def generate_thumbnail(
    thumb_hook: str,
    format_name: str,
    accent_hex: str,
    is_short: bool,
    output_path: Path,
) -> Path:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (12, 18, 38)
    card_bg = (22, 33, 62)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    for step in range(0, width, 64):
        draw.line([(step, 0), (step, height)], fill=(25, 38, 70), width=1)
    for step in range(0, height, 64):
        draw.line([(0, step), (width, step)], fill=(25, 38, 70), width=1)

    draw.rectangle([16, 16, width - 16, height - 16], outline=accent_hex, width=8)
    badge_font = load_font(34 if is_short else 30, bold=True)
    hook_font = load_font(92 if is_short else 88, bold=True)
    sub_font = load_font(34 if is_short else 30, bold=False)

    badge_text = "AI #SHORTS" if is_short else "DEEP DIVE EXPLAINER"
    badge_box = [70, 110, 520, 180] if is_short else [70, 55, 500, 120]
    draw.rounded_rectangle(badge_box, radius=14, fill=accent_hex)
    draw.text((badge_box[0] + 24, badge_box[1] + 15), badge_text, fill="#0F172A", font=badge_font)

    card_box = [60, 520, width - 60, 1340] if is_short else [70, 170, width - 70, 560]
    draw.rounded_rectangle(card_box, radius=26, fill=card_bg, outline=accent_hex, width=5)

    hook_lines = wrap_text(draw, sanitize_text(thumb_hook).upper(), hook_font, (card_box[2] - card_box[0]) - 80)
    y = card_box[1] + (120 if is_short else 65)
    for idx, line in enumerate(hook_lines[:3]):
        color = "#FACC15" if idx % 2 == 0 else "#FFFFFF"
        draw.text((card_box[0] + 45, y), line, fill=color, font=hook_font)
        y += 108 if is_short else 98

    draw.text(
        (card_box[0] + 45, card_box[3] - 75),
        f"FUTURETECH AI PULSE  •  {format_name.upper()}",
        fill="#CBD5E1",
        font=sub_font,
    )
    img.save(str(output_path))
    return output_path


def build_beat_base_frame(
    width: int,
    height: int,
    format_name: str,
    headline: str,
    subtext: str,
    accent_hex: str,
    step_num: int,
    total_steps: int,
    disclosure: str,
    fonts: tuple[ImageFont.ImageFont, ImageFont.ImageFont, ImageFont.ImageFont, ImageFont.ImageFont],
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    is_short = height > width
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font, body_font, tag_font, small_font = fonts

    # Header bar
    hdr_top = 130 if is_short else 48
    hdr_bot = 210 if is_short else 124
    margin_x = 80 if is_short else 100
    draw.rounded_rectangle([margin_x, hdr_top, width - margin_x, hdr_bot], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((margin_x + 30, hdr_top + 24), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - margin_x - 30 - (s_bbox[2] - s_bbox[0]), hdr_top + 24), step_label, fill=accent_hex, font=tag_font)

    # Main content card
    card_top = 400 if is_short else 175
    card_bottom = height - (430 if is_short else 175)
    draw.rounded_rectangle([margin_x, card_top, width - margin_x, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([margin_x + 50, card_top + 55, margin_x + 170, card_top + 69], fill=accent_hex)

    text_max_w = width - (margin_x * 2) - 100
    y = card_top + (105 if is_short else 95)
    for line in wrap_text(draw, sanitize_text(headline), title_font, text_max_w):
        draw.text((margin_x + 50, y), line, fill="#FFFFFF", font=title_font)
        y += 72 if is_short else 76

    y += 30
    for line in wrap_text(draw, sanitize_text(subtext), body_font, text_max_w):
        draw.text((margin_x + 50, y), line, fill="#CBD5E1", font=body_font)
        y += 50 if is_short else 54

    bar_x0, bar_x1 = margin_x + 50, width - margin_x - 50
    bar_y = card_bottom - 65
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")

    # Footer disclosure
    d_y = height - (300 if is_short else 115)
    for line in wrap_text(draw, disclosure, small_font, width - (margin_x * 2)):
        draw.text((margin_x, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 30

    return img, (bar_x0, bar_y, bar_x1, bar_y + 14)


def render_silent_video(
    format_name: str,
    accent_hex: str,
    beats: list[dict[str, str]],
    silent_video_path: Path,
    disclosure: str,
    total_duration: float,
    is_short: bool,
) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 12
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / max(1, len(beats))))

    fonts = (
        load_font(56 if is_short else 62, bold=True),
        load_font(36 if is_short else 40, bold=False),
        load_font(25 if is_short else 26, bold=True),
        load_font(22, bold=False),
    )

    writer = imageio.get_writer(
        str(silent_video_path),
        fps=fps,
        codec="libx264",
        quality=8,
        macro_block_size=8,
    )
    try:
        for b_idx, beat in enumerate(beats):
            base_img, (bx0, by0, bx1, by1) = build_beat_base_frame(
                width=width,
                height=height,
                format_name=format_name,
                headline=beat["headline"],
                subtext=beat["subtext"],
                accent_hex=accent_hex,
                step_num=b_idx + 1,
                total_steps=len(beats),
                disclosure=disclosure,
                fonts=fonts,
            )
            for f_idx in range(frames_per_beat):
                frame = base_img.copy()
                draw = ImageDraw.Draw(frame)
                clamped = max(0.05, min(1.0, (f_idx + 1) / frames_per_beat))
                draw.rounded_rectangle(
                    [bx0, by0, bx0 + int((bx1 - bx0) * clamped), by1],
                    radius=7,
                    fill=accent_hex,
                )
                writer.append_data(np.array(frame))
    finally:
        writer.close()


def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg was not found on PATH; cannot merge voiceover audio into MP4.")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(silent_video_path),
        "-i", str(audio_path),
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        str(final_mp4_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def get_youtube_client() -> Any | None:
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if client_id and client_secret and refresh_token and build and Credentials:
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
    if not client_secrets_raw or not token_raw or not build or not Credentials:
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
    is_short: bool,
    thumbnail_path: Path | None = None,
) -> str | None:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    clean_title = sanitize_text(title)[:100]
    clean_desc = sanitize_text(description)[:3500]
    full_description = f"{clean_desc}{affiliate_footer}\n\n🤖 AI CONTENT DISCLOSURE: Synthetic visuals and AI voiceover used for educational explanation."
    tags = ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer"]
    if is_short:
        tags.append("Shorts")
    else:
        tags.append("AI Engineering")

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description[:5000],
            "tags": tags,
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), chunksize=4 * 1024 * 1024, mimetype="video/mp4", resumable=True)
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
            except Exception as thumb_err:
                print(f"   ⚠️ Thumbnail upload note: {thumb_err}")
        return video_id
    except Exception as e:
        if HttpError and isinstance(e, HttpError):
            if "uploadLimitExceeded" in str(e) or "429" in str(e) or "quotaExceeded" in str(e):
                print("⚠️ YouTube daily upload limit reached; remaining videos saved locally.")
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

    skill_block = ""
    if acquire_consolidated_viral_skill and format_skill_prompt_block:
        try:
            skill = acquire_consolidated_viral_skill(
                workflow_name="generate_daily_video.py",
                niche_focus="AI engineering, RAG, embeddings, agents, and tech explainers",
                youtube=youtube_client,
            )
            skill_block = format_skill_prompt_block(skill)
        except Exception as e:
            print(f"   ⚠️ Viral skill acquisition note: {e}")

    max_slots = max(1, min(5, int(os.environ.get("DAILY_SLOTS", "5"))))
    manifest: list[dict[str, Any]] = []

    for idx, fmt in enumerate(CONTENT_FORMATS[:max_slots]):
        if gemini_client is not None:
            try:
                spec = generate_dual_spec_with_gemini(
                    client=gemini_client,
                    slot_index=idx,
                    fmt=fmt,
                    recent_topics=recent_topics,
                    run_id=run_id,
                    skill_block=skill_block,
                )
            except Exception as exc:
                print(f"[Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. Build 16:9 Widescreen Long-Form Video (1920x1080)
        long_audio = slot_dir / "long_voiceover.mp3"
        generate_voiceover_mp3(spec["long_spoken_script"], long_audio, slot_index=idx)
        long_dur = get_audio_duration_seconds(long_audio)
        long_silent = slot_dir / "long_silent.mp4"
        render_silent_video(
            format_name=spec["format_name"],
            accent_hex=spec["accent"],
            beats=spec["long_beats"],
            silent_video_path=long_silent,
            disclosure=disclosure,
            total_duration=long_dur,
            is_short=False,
        )
        long_mp4 = slot_dir / "long_video.mp4"
        mux_voiceover_into_mp4(long_silent, long_audio, long_mp4)
        long_thumb = generate_thumbnail(
            thumb_hook=spec.get("thumb_hook", "AI DEEP DIVE"),
            format_name=spec["format_name"],
            accent_hex=spec["accent"],
            is_short=False,
            output_path=slot_dir / "long_thumb.png",
        )

        # 2. Build 9:16 Vertical Short (1080x1920) derived from the same topic
        short_audio = slot_dir / "short_voiceover.mp3"
        generate_voiceover_mp3(spec["short_spoken_script"], short_audio, slot_index=idx)
        short_dur = get_audio_duration_seconds(short_audio)
        short_silent = slot_dir / "short_silent.mp4"
        render_silent_video(
            format_name=spec["format_name"],
            accent_hex=spec["accent"],
            beats=spec["short_beats"],
            silent_video_path=short_silent,
            disclosure=disclosure,
            total_duration=short_dur,
            is_short=True,
        )
        short_mp4 = slot_dir / "short_video.mp4"
        mux_voiceover_into_mp4(short_silent, short_audio, short_mp4)
        short_thumb = generate_thumbnail(
            thumb_hook=spec.get("thumb_hook", "AI #SHORTS"),
            format_name=spec["format_name"],
            accent_hex=spec["accent"],
            is_short=True,
            output_path=slot_dir / "short_thumb.png",
        )

        long_vid_id = None
        short_vid_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/{max_slots} LONG 16:9] Uploading '{spec['long_title']}'...")
                long_vid_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_mp4,
                    title=spec["long_title"],
                    description=spec["long_description"],
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=long_thumb,
                )
                if long_vid_id:
                    print(f"🎉 [Slot {idx + 1} LONG] Live: https://youtu.be/{long_vid_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1} LONG] YouTube upload failed: {exc}")

            try:
                print(f"🚀 [Slot {idx + 1}/{max_slots} SHORT 9:16] Uploading '{spec['short_title']}'...")
                short_vid_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_mp4,
                    title=spec["short_title"],
                    description=spec["short_description"],
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=short_thumb,
                )
                if short_vid_id:
                    print(f"🎉 [Slot {idx + 1} SHORT] Live: https://youtu.be/{short_vid_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1} SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "title": spec["long_title"],
            "short_title": spec["short_title"],
            "format_key": fmt["key"],
            "long_video_path": str(long_mp4),
            "short_video_path": str(short_mp4),
            "long_youtube_id": long_vid_id,
            "short_youtube_id": short_vid_id,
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
    print(f"\n✅ All {max_slots} dual video pairs (Long 16:9 + Short 9:16) processed! Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
