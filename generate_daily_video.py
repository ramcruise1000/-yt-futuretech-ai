import asyncio
import datetime as dt
import hashlib
import json
import math
import os
import random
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
import requests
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
except ImportError:
    edge_tts = None

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from gtts import gTTS

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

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
    subtext: str = Field(description="Concise supporting takeaway, max 16 words")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="High-CTR long video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Catchy short video title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="3-4 sentence comprehensive educational description of the video")
    long_script: str = Field(description="Comprehensive 3.5-minute spoken narration script (~420-500 words)")
    short_script: str = Field(description="Snappy 50-second spoken narration script (~110-130 words)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6)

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
    clean = re.sub(r'(?:Ed|Edition)\.?\s*#?\s*\d+', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^-]+', '', clean).strip()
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

def build_viral_tags(topic_text: str, is_short: bool = False) -> list[str]:
    base_tags = [
        "FutureTech AI Pulse",
        "Artificial Intelligence",
        "AI News",
        "Machine Learning",
        "Tech Explainer",
    ]
    if is_short:
        base_tags.extend(["Shorts", "AITrends", "TechShorts", "ViralAI"])
    else:
        base_tags.extend(["Full Masterclass", "AI Education", "Neural Networks", "Deep Learning", "Software Engineering"])

    topic_words = re.findall(r'[A-Za-z]{3,}', topic_text)
    for word in topic_words[:6]:
        if word.lower() not in [t.lower() for t in base_tags]:
            base_tags.append(word.capitalize())
    return base_tags[:15]

def generate_procedural_background(width: int, height: int, prompt_text: str) -> Image.Image:
    base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
    draw = ImageDraw.Draw(base_img)
    grid_color = (56, 189, 248, 20)
    for y in range(0, height, 50):
        draw.line([(0, y), (width, y)], fill=grid_color, width=1)
    for x in range(0, width, 50):
        draw.line([(x, 0), (x, height)], fill=grid_color, width=1)

    seed_val = sum(ord(c) for c in prompt_text)
    rng = random.Random(seed_val)
    for _ in range(8):
        cx, cy = rng.randint(100, width - 100), rng.randint(100, height - 100)
        radius = rng.randint(80, 260)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=(56, 189, 248, 40), width=2)
    return base_img

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")

    clean_visual = sanitize_text(visual_prompt) or "futuristic AI cybernetic neon dark high tech 8k"
    seed = random.randint(10000, 999999)
    base_img = None

    try:
        encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
        domain = "pollinations.ai"
        img_url = f"https://image.{domain}/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        res = requests.get(img_url, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            temp_path = Path("thumb_bg_temp.png")
            temp_path.write_bytes(res.content)
            base_img = Image.open(str(temp_path)).convert("RGBA").resize((width, height))
    except Exception as e:
        print(f"   ⚠️ Pollinations thumbnail note: {e}")

    if base_img is None:
        try:
            domain_u = "unsplash.com"
            unsplash_url = f"https://images.{domain_u}/photo-1618005182384-a83a8bd57fbe?auto=format&fit=crop&w={width}&h={height}&q=80"
            res = requests.get(unsplash_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                temp_path = Path("thumb_bg_temp.png")
                temp_path.write_bytes(res.content)
                base_img = Image.open(str(temp_path)).convert("RGBA").resize((width, height))
        except Exception as e:
            print(f"   ⚠️ Unsplash thumbnail note: {e}")

    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(overlay)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 210))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 200))
        g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 160))

    base_img = Image.alpha_composite(base_img, overlay)
    draw = ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(16, 16), (width - 16, height - 16)], outline=border_color, width=10 if is_short else 8)

    badge_font = load_font(38 if is_short else 42, bold=True)
    title_font = load_font(54 if is_short else 64, bold=True)
    cta_font = load_font(32 if is_short else 38, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((80, 172), f"HOT: {clean_badge[:28]}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 180), outline=border_color, width=6)
        words = clean_title.split()
        lines, cur = [], []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) > 16:
                lines.append(" ".join(cur[:-1]))
                cur = [w]
        if cur:
            lines.append(" ".join(cur))

        y_off = 1140
        for idx_l, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3, -3), (3, -3), (-3, 3), (3, 3), (0, 4), (0, -4), (4, 0), (-4, 0)]:
                draw.text((90 + dx, y_off + dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)
    else:
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"HOT: {clean_badge[:22]}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "2026 MASTERCLASS"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 170), outline=border_color, width=6)
        words = clean_title.split()
        lines, cur = [], []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) > 22:
                lines.append(" ".join(cur[:-1]))
                cur = [w]
        if cur:
            lines.append(" ".join(cur))

        y_off = 210
        for idx_l, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3, -3), (3, -3), (-3, 3), (3, 3), (0, 4), (0, -4), (4, 0), (-4, 0)]:
                draw.text((90 + dx, y_off + dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 90

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_file}")
    return output_file

import hashlib

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG #Shorts | FutureTech AI Pulse",
            "How splitting documents mid-rule hurts retrieval accuracy and how teams fix chunk boundaries in production systems.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or rule mid-sentence strips away critical context before the model ever sees it. Test chunk boundaries on real questions, inspect retrieved passages, and require source citations. In this masterclass breakdown, we analyze multi-stage chunking, overlapping strategies, and vector distance evaluation.",
            "Bad chunking destroys RAG accuracy! Learn how splitting mid-sentence strips context and how top AI teams fix chunk boundaries.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context before retrieval."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even the strongest neural models."),
                ("INSPECT SOURCE PASSAGES", "Verify exact context entering your model's prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Require source citations or instruct model to abstain."),
                ("DOCUMENT STRUCTURE MAPS", "Maintain paragraph, section, and table metadata."),
                ("DYNAMIC OVERLAP CHUNKING", "Use overlapping tokens to preserve context across splits."),
                ("HYBRID DENSE-SPARSE SEARCH", "Combine BM25 keyword matching with vector distance."),
                ("CONTEXT RE-RANKING", "Filter retrieved passages using precision cross-encoders."),
                ("EVALUATE RETRIEVAL ACCURACY", "Benchmark precision-at-K against real user questions."),
                ("PRODUCTION AGENT CHECKPOINTS", "Implement verification gates before final response generation."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops context."),
                ("RETRIEVAL SETS CEILING", "Bad chunks limit strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify context entering the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Tool #Shorts | FutureTech AI Pulse",
            "Practical engineering checks for reliability, usage limits, and data handling when evaluating new AI releases.",
            "New AI releases arrive every week with polished demos. Before relying on a tool in your production workflow, test it on messy real inputs, check rate limits and scaling tiers, and review data retention settings. Careful testing prevents costly rework later. Follow FutureTech AI Pulse for measured AI adoption strategy.",
            "Never adopt a new AI tool based on marketing demos alone! Here are 3 mandatory production checks every builder must run.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on messy, unstructured real-world edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure generation speed and accuracy under heavy load."),
                ("2. LIMITS & PRICING", "Calculate rate caps and API scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy settings and zero-data-retention compliance."),
                ("STRESS-TEST EDGE CASES", "Input ambiguous, noisy, or adversarial prompts."),
                ("EVALUATE FALLBACK PATHS", "Plan automated retries when API endpoints time out."),
                ("BENCHMARK TASK QUALITY", "Compare output against human verification standards."),
                ("REVIEW API SLA TIMELINES", "Confirm server uptime, status pages, and support tiers."),
                ("MONITOR LATENCY SPIKES", "Track response time percentiles under concurrent usage."),
                ("STRUCTURED VENDOR AUDIT", "Maintain a systematic scoring matrix for all AI tools."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on messy edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy and zero-training settings."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Vector Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "A clear breakdown of how vector embeddings represent meaning for high-accuracy search and retrieval.",
            "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic similarity in high-dimensional space. Instead of matching only exact keywords, vector search connects related concepts across different wording. Pair semantic search with precision relevance checks for dependable results.",
            "Keywords fail when users rephrase questions! See how vector embeddings convert meaning into numbers for semantic search.",
            [
                ("MEANING AS VECTORS", "Numbers that capture deep semantic similarity across space."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing and synonyms, not exact words."),
                ("DISTANCE = SIMILARITY", "Related concepts sit nearer in high-dimensional vector space."),
                ("PAIR WITH RELEVANCE CHECKS", "Filter weak matches using distance score thresholds."),
                ("HIGH-DIMENSIONAL SPACES", "Models map concepts across hundreds of dense dimensions."),
                ("COSINE VS EUCLIDEAN", "Select optimal mathematical distance metrics for vectors."),
                ("INDEXING FOR SPEED", "Use HNSW index graphs for fast approximate search."),
                ("FINE-TUNED EMBEDDINGS", "Adapt vector representations for domain-specific jargon."),
                ("HYBRID RETRIEVAL PIPELINES", "Combine vector similarity with exact keyword filters."),
                ("EVALUATE RETRIEVAL QUALITY", "Measure mean reciprocal rank across search queries."),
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
            "Why providing clean instructions, relevant facts, and clear constraints outperforms prompt tricks.",
            "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, reference facts, and constraints available during generation. Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed only relevant context. Follow FutureTech AI Pulse for practical workflows.",
            "Prompt engineering tricks fail! Context engineering—clean facts, clear constraints, and structured history—is what drives real accuracy.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the neural model sees in context matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history, duplicate text, and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define explicit output rules, boundaries, and formats early."),
                ("ITERATE WITH EXAMPLES", "Refine prompt context using realistic test cases."),
                ("SYSTEM INSTRUCTION CLARITY", "Establish baseline role, tone, and guardrails."),
                ("STRUCTURED INPUT SCHEMAS", "Pass data in JSON or XML for precise parsing."),
                ("TRUNCATION & SUMMARIZATION", "Compress long conversation turns automatically."),
                ("GROUNDING SOURCE FACTS", "Feed verified reference passages into system prompts."),
                ("NEGATIVE CONSTRAINTS", "Explicitly declare forbidden actions or outputs."),
                ("BENCHMARK PROMPT VARIANTS", "Test context modifications against test suites."),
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
            "How to validate manual steps, quality criteria, human review, and fallbacks before automating with AI.",
            "Automating a task with AI works best after the underlying process is clear and predictable. Define what a valid output looks like, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. Start small and measure real accuracy. Subscribe to FutureTech AI Pulse.",
            "Thinking about automating your workflow with AI? Run these 4 validation steps first to prevent broken pipelines.",
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before introducing AI tools."),
                ("DEFINE QUALITY CRITERIA", "Establish explicit validation rules for valid outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes decisions and external actions."),
                ("BUILD ROBUST FALLBACKS", "Plan automated retries for tool or server outages."),
                ("MAP INPUT-OUTPUT FLOWS", "Document every data transformation step clearly."),
                ("LOG EXECUTION METRICS", "Track accuracy, error rates, and response latency."),
                ("SANDBOXED EXECUTION", "Test automated agents in safe environment first."),
                ("CONFIDENCE THRESHOLDS", "Trigger human review when AI confidence drops."),
                ("ROLLBACK CAPABILITIES", "Maintain ability to revert automated actions quickly."),
                ("CONTINUOUS SYSTEM AUDITS", "Periodically review automated decisions against standards."),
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

    seed_offset = int(hashlib.md5(run_id.encode()).hexdigest(), 16)
    for attempt in range(len(base_topics)):
        idx = (seed_offset + slot_index + attempt) % len(base_topics)
        topic_key, long_t, short_t, desc, long_script, short_script, raw_long_beats, raw_short_beats = base_topics[idx]
        if topic_key not in used_keys or attempt == len(base_topics) - 1:
            return {
                "topic_key": f"{topic_key}_{run_id}_{slot_index + 1}",
                "format_key": fmt["key"],
                "format_name": fmt["name"],
                "accent": fmt["accent"],
                "long_title": long_t,
                "short_title": short_t,
                "summary_description": desc,
                "long_script": long_script,
                "short_script": short_script,
                "long_beats": [{"headline": h, "subtext": s} for h, s in raw_long_beats],
                "short_beats": [{"headline": h, "subtext": s} for h, s in raw_short_beats],
            }

    return {
        "topic_key": f"topic_{slot_index}_{run_id}",
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": f"AI Masterclass Breakdown #{slot_index + 1} (Full Masterclass) | FutureTech AI Pulse",
        "short_title": f"AI Engineering Breakdown #{slot_index + 1} #Shorts | FutureTech AI Pulse",
        "summary_description": "Practical educational breakdown of AI systems, architecture, and engineering workflows.",
        "long_script": "Welcome to FutureTech AI Pulse. In this masterclass breakdown, we analyze practical AI systems, architecture, and engineering workflows step-by-step.",
        "short_script": "Welcome to FutureTech AI Pulse. Here is a quick breakdown of practical AI engineering concepts and workflows.",
        "long_beats": [{"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without the hype."}],
        "short_beats": [{"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without hype."}],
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
        "- Long title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- Short title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "- long_script MUST be a 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 6 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        try:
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
            print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' note: {e}")

    raise RuntimeError("All Gemini model API attempts failed.")

def prepare_speech_text(text: str) -> str:
    if not text:
        return ""
    clean = str(text)
    replacements = {
        r'AI': 'A.I.',
        r'OpenAI': 'Open A.I.',
        r'API': 'A.P.I.',
        r'GPUs': 'G.P.U.s',
        r'GPU': 'G.P.U.',
        r'LLMs': 'L.L.M.s',
        r'LLM': 'L.L.M.',
        r'GPT': 'G.P.T.',
        r'RAG': 'R.A.G.',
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

    if audio_path.exists():
        return max(15.0, float(audio_path.stat().st_size) / 4000.0)
    return 180.0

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
    is_short: bool = False
) -> Image.Image:
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font = load_font(48 if is_short else 56, bold=True)
    body_font = load_font(32 if is_short else 36, bold=False)
    tag_font = load_font(22 if is_short else 25, bold=True)
    small_font = load_font(18 if is_short else 22, bold=False)

    if is_short:
        draw.rounded_rectangle([60, 120, width - 60, 200], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((90, 144), f"FUTURETECH AI PULSE  •  {format_name.upper()[:22]}", fill="#F8FAFC", font=tag_font)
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
            y += 64

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 200):
            draw.text((100, y), line, fill="#CBD5E1", font=body_font)
            y += 46

        bar_x0, bar_x1 = 100, width - 100
        bar_y = card_bottom - 60
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12], radius=6, fill=accent_hex)

        d_y = height - 280
        for line in wrap_text(draw, disclosure, small_font, width - 120):
            draw.text((60, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 26
    else:
        draw.rounded_rectangle([80, 80, width - 80, 160], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((110, 104), f"FUTURETECH AI PULSE  •  {format_name.upper()} MASTERCLASS", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 104), step_label, fill=accent_hex, font=tag_font)

        card_top = 220
        card_bottom = height - 200
        draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([130, card_top + 50, 250, card_top + 64], fill=accent_hex)

        y = card_top + 95
        for line in wrap_text(draw, headline, title_font, width - 260):
            draw.text((130, y), line, fill="#FFFFFF", font=title_font)
            y += 72

        y += 30
        for line in wrap_text(draw, subtext, body_font, width - 260):
            draw.text((130, y), line, fill="#CBD5E1", font=body_font)
            y += 50

        bar_x0, bar_x1 = 130, width - 130
        bar_y = card_bottom - 60
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14], radius=7, fill=accent_hex)

        d_y = height - 150
        for line in wrap_text(draw, disclosure, small_font, width - 160):
            draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 28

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

    beats = spec.get("short_beats" if is_short else "long_beats", spec.get("beats", []))
    if not beats:
        beats = [{"headline": spec.get("title", "AI BREAKDOWN"), "subtext": "Educational breakdown"}]

    effective_duration = min(58.0, total_duration) if is_short else max(210.0, total_duration)
    frames_per_beat = max(fps * 2, math.ceil((effective_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            samples = []
            for s_step in range(5):
                prog = (s_step + 1) / 5.0
                frame_img = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI EXPLAINED"),
                    headline=beat.get("headline", ""),
                    subtext=beat.get("subtext", ""),
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short
                )
                samples.append(np.array(frame_img.convert("RGB")))

            for f_idx in range(frames_per_beat):
                s_idx = min(4, int((f_idx / frames_per_beat) * 5))
                writer.append_data(samples[s_idx])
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
        raise RuntimeError("ffmpeg was not found on PATH or via imageio_ffmpeg; cannot merge voiceover audio into MP4.")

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
    client_id = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    client_secret = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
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
    thumbnail_path: Path | None = None
) -> str:
    affiliate_footer = "\n\n🎁 RECOMMENDED AI TOOLS:\n🎙️ ElevenLabs AI Voice Synthesizer\n📈 VidIQ YouTube Growth Tool\n\n--------------------------------------------------\n⚖️ DISCLOSURE:\nThis channel features affiliate links. Thank you for supporting FutureTech AI!"
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}\n\n{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."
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

    if thumbnail_path and Path(thumbnail_path).exists():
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
        print("----------------------------------------------------------------------")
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
                print(f"   [Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
        print("--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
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

        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        print("--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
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
    print("🎉 ALL 10 DAILY VIDEOS (5 LONGS + 5 SHORTS) PROCESSED SUCCESSFULLY! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()