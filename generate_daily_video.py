import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import time
import random
import urllib.parse
import hashlib
from pathlib import Path
from typing import Any

import imageio
import requests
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
    asyncio = None

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = None
    Request = None
    build = None
    MediaFileUpload = None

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
    headline: str = Field(description="ALL CAPS 2-5 word visual hook")
    subtext: str = Field(description="35-45 word thorough educational narrative explanation")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_title: str = Field(description="Widescreen video title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Vertical Short video title ending with '| #Shorts', under 60 chars")
    summary_description: str = Field(description="Educational breakdown summary for description")
    long_spoken_script: str = Field(description="3.0 to 3.8 minute spoken masterclass narration script (~420-500 words)")
    short_spoken_script: str = Field(description="40 to 55 second spoken Short narration script (~100-130 words)")
    beats: list[VideoBeat] = Field(min_length=10, max_length=12)

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf" if bold else "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in font_paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current_line = [words[0]]
    for word in words[1:]:
        test_line = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))
    return lines

def load_history(history_path: Path) -> list[dict[str, Any]]:
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            pass
    return []

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "rag_chunk_boundaries_masterclass",
            "Why Bad Chunking Breaks RAG Systems (Full Masterclass) | FutureTech AI Pulse",
            "WHY BAD CHUNKING BREAKS RAG | #Shorts",
            "How document splitting strategies impact vector search recall, citation precision, and LLM hallucination rates.",
            "Retrieval-Augmented Generation systems depend fundamentally on how documents are split into chunks. When you split a policy document or technical specification mid-sentence, critical context is severed. Semantic chunking techniques inspect sentence structures and paragraph boundaries to preserve complete logical thoughts before generating vector embeddings.",
            "Retrieval-Augmented Generation depends on document chunking. Splitting policies mid-sentence severs context. Semantic chunking preserves logical thoughts before vector embeddings are generated.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence severs critical semantic context before embedding."),
                ("RETRIEVAL SETS THE CEILING", "Poor context retrieval limits even the most advanced LLMs."),
                ("INSPECT SOURCE PASSAGES", "Always inspect retrieved passages to verify input context completeness."),
                ("ENFORCE GROUNDED ANSWERS", "Require explicit source citations or force models to abstain."),
                ("HIERARCHICAL RE-RANKING", "Combine dense vector search with BM25 keyword re-ranking models."),
                ("EVALUATE RECALL METRICS", "Measure chunk recall across real production query benchmarks."),
                ("OPTIMIZE WINDOW OVERLAP", "Use overlapping sliding windows to preserve sentence continuity."),
                ("METADATA FILTERING TRICKS", "Attach metadata tags to filter vector search spaces dynamically."),
                ("HYBRID DENSE SPARSE SEARCH", "Blend sparse keyword search with dense semantic embeddings."),
                ("REDUCE HALLUCINATION RATES", "Clean context vectors directly eliminate factual hallucinations."),
            ]
        ),
        (
            "evaluating_llm_production_reliability",
            "3 Battle-Tested Rules for LLM Production Evaluation (Full Masterclass) | FutureTech AI Pulse",
            "3 RULES FOR LLM PRODUCTION EVALUATION | #Shorts",
            "Engineering guide for testing LLM latency, deterministic output validation, and cost scaling before production launch.",
            "Deploying LLMs into production requires moving beyond subjective prompt checks. You need automated evaluation suites that measure exact latency bounds, token cost budgets, and schema adherence on noisy real-world inputs. Synthetic test suites alone fail to capture long-tail user edge cases.",
            "Deploying LLMs requires automated evaluation suites that measure latency bounds, token cost budgets, and schema adherence on noisy real-world inputs.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Subjective prompt checks fail on production long-tail inputs."),
                ("MEASURE LATENCY BOUNDS", "Track time-to-first-token and total generation latency metrics."),
                ("STRICT SCHEMA ENFORCEMENT", "Use structured JSON schemas or Pydantic to guarantee formats."),
                ("COST PER SUCCESSFUL CALL", "Calculate true cost per verified task completion, not raw tokens."),
                ("AUTOMATED EVALUATION SUITES", "Run regression benchmarks on every prompt and model update."),
                ("HANDLING TIMEOUT TRAPS", "Implement exponential backoffs and fast secondary model fallbacks."),
                ("GUARDING AGAINST DRIFT", "Monitor LLM outputs continuously for silent behavioral drift."),
                ("SANDBOXED TOOL CALLS", "Isolate autonomous function execution in secure sandboxed environments."),
                ("RED-TEAMING PROMPT INJECTION", "Test system prompts against adversarial jailbreak attempts."),
                ("PRODUCTION LAUNCH CHECKLIST", "Enforce human checkpoints on high-stakes automated outputs."),
            ]
        ),
        (
            "embeddings_vector_database_deep_dive",
            "How Vector Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "HOW VECTOR EMBEDDINGS WORK | #Shorts",
            "An architectural breakdown of high-dimensional vector spaces, distance metrics, and vector index scaling.",
            "Vector embeddings transform unstructured text, code, and images into dense numerical vectors in high-dimensional space. Distance metrics like cosine similarity and Euclidean distance calculate semantic relationships, enabling search engines to match conceptual meaning rather than exact keywords.",
            "Vector embeddings convert unstructured data into high-dimensional numerical vectors. Distance metrics calculate semantic similarity to match conceptual meaning.",
            [
                ("MEANING AS NUMERICAL VECTORS", "High-dimensional vectors capture deep conceptual relationships."),
                ("DISTANCE SIMILARITY METRICS", "Cosine similarity measures angular alignment in vector space."),
                ("CONCEPTS OVER KEYWORDS", "Semantic search matches intent across different phrasing."),
                ("INDEX SCALING WITH HNSW", "Hierarchical Navigable Small World graphs accelerate vector search."),
                ("DIMENSIONALITY REDUCTION", "Optimize vector storage with scalar and product quantization."),
                ("HYBRID RETRIEVAL PIPELINES", "Combine vector search with traditional sparse keyword inverted indexes."),
                ("DYNAMIC DENSE RE-RANKING", "Pass top vector matches through cross-encoder re-rankers."),
                ("FILTERING BEFORE SEARCH", "Pre-filter metadata tags to accelerate query execution times."),
                ("EMBEDDING MODEL SELECTION", "Match domain-specific embedding models to your specific text data."),
                ("BUILDING RELIABLE SEARCH", "Validate search relevance using precision and recall metrics."),
            ]
        ),
        (
            "context_window_engineering_mastery",
            "Why Context Engineering Outperforms Prompt Hacks (Full Masterclass) | FutureTech AI Pulse",
            "CONTEXT ENGINEERING MASTERCLASS | #Shorts",
            "How context window curation, noise reduction, and explicit systemic constraints shape LLM reliability.",
            "Consistent behavior in AI systems is driven primarily by context engineering—the deliberate curation of instructions, retrieved background facts, and system constraints provided during generation. Removing context clutter prevents attention dilution across long context windows.",
            "Consistent AI behavior is driven by context engineering. Curation of instructions, facts, and system constraints prevents attention dilution.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What enters the context window dictates LLM accuracy."),
                ("ATTENTION DILUTION RISKS", "Irrelevant context degrades model focus and reasoning quality."),
                ("EXPLICIT SYSTEM CONSTRAINTS", "Define exact negative constraints and output boundaries early."),
                ("STRUCTURED FEW-SHOT EXAMPLES", "Provide clear input-output pairs to guide format compliance."),
                ("DYNAMIC CONTEXT PRUNING", "Strip historical chat clutter before making API requests."),
                ("SYSTEM INSTRUCTION CLARITY", "Separate core instructions from retrieved reference facts."),
                ("PREVENTING LOST IN MIDDLE", "Place key retrieval facts at the beginning or end of context."),
                ("VERIFYING GENERATED CONSTRAINTS", "Validate that outputs conform strictly to system rules."),
                ("ITERATIVE PROMPT REGRESSION", "Test prompt changes against standardized evaluation benchmarks."),
                ("BUILDING RELIABLE WORKFLOWS", "Clean context engineering delivers predictable enterprise outputs."),
            ]
        ),
        (
            "safe_agentic_workflow_automation",
            "4 Guardrails Before Automating Agentic Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 GUARDRAILS FOR AI AGENTS | #Shorts",
            "Step-by-step framework for automating complex agent loops with human review gates and execution fallbacks.",
            "Automating workflows with AI agents requires establishing deterministic boundaries. Before allowing an autonomous agent to execute tools or API actions, define strict validation criteria, implement human approval checkpoints for irreversible actions, and build fallback routines.",
            "Automating agent workflows requires strict deterministic boundaries, human approval checkpoints for high-stakes actions, and reliable fallbacks.",
            [
                ("STANDARDIZE MANUAL STEPS", "Map out clear deterministic processes before introducing AI."),
                ("DEFINE OUTPUT VALIDATION", "Establish strict schemas and criteria for acceptable results."),
                ("HUMAN-IN-THE-LOOP GATES", "Require human authorization before executing high-impact actions."),
                ("DETERMINISTIC TOOL SANDBOXING", "Restrict agent API access to isolated, rate-limited sandboxes."),
                ("LOOP PREVENTION TIMEOUTS", "Set max execution steps to stop infinite reasoning loops."),
                ("STATEFUL EXECUTION TRACKING", "Log every agent decision step and tool payload for auditing."),
                ("AUTOMATED FALLBACK ROUTINES", "Trigger human intervention or simple scripts if agents fail."),
                ("COST & TOKEN CAPPING", "Set strict per-run token limits to prevent runaway API billing."),
                ("MONITORING AGENT HEALTH", "Track tool success rates and step counts across executions."),
                ("BUILDING TRUSTED AUTOMATION", "Layered guardrails transform experimental AI into enterprise tools."),
            ]
        ),
    ]
    
    seed_offset = int(hashlib.md5(run_id.encode('utf-8')).hexdigest(), 16)
    for attempt in range(len(base_topics)):
        idx = (seed_offset + slot_index + attempt) % len(base_topics)
        t_key, l_title, s_title, desc, l_script, s_script, raw_beats = base_topics[idx]
        u_key = f"{t_key}_{run_id}_{slot_index + 1}" if t_key in used_keys else t_key
        if u_key not in used_keys:
            return {
                "topic_key": u_key,
                "format_key": fmt["key"],
                "format_name": fmt["name"],
                "accent": fmt["accent"],
                "long_title": l_title,
                "short_title": s_title,
                "summary_description": desc,
                "long_spoken_script": l_script,
                "short_spoken_script": s_script,
                "beats": [{"headline": h, "subtext": s} for h, s in raw_beats],
            }
            
    t_key, l_title, s_title, desc, l_script, s_script, raw_beats = base_topics[slot_index % len(base_topics)]
    return {
        "topic_key": f"{t_key}_{run_id}_{slot_index + 1}",
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": l_title,
        "short_title": s_title,
        "summary_description": desc,
        "long_spoken_script": l_script,
        "short_spoken_script": s_script,
        "beats": [{"headline": h, "subtext": s} for h, s in raw_beats],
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
        f"You are creating a dual video package (Long Masterclass + Short) for YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, practical AI engineering/education tone.\n"
        "- Long video title MUST end with '(Full Masterclass) | FutureTech AI Pulse' (under 95 chars).\n"
        "- Short video title MUST end with '| #Shorts' (under 60 chars).\n"
        "- long_spoken_script MUST be ~3.5 to 4.0 minutes (~420-500 words).\n"
        "- short_spoken_script MUST be ~40-55 seconds (~100-130 words).\n"
        "- Provide 10 to 12 detailed visual beats for the long video."
    )
    
    gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-1.5-pro"]
    for g_model in gemini_models:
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
            print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' note: {e}")

    raise RuntimeError("All Gemini model API attempts failed.")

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
    
    neural_voices = [
        "en-US-AndrewMultilingualNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianNeural",
        "en-US-EmmaNeural",
        "en-US-GuyNeural"
    ]
    
    if edge_tts and asyncio:
        for attempt in range(5):
            try:
                voice_to_use = neural_voices[(slot_index + attempt) % len(neural_voices)]
                communicate = edge_tts.Communicate(speech_text, voice_to_use, rate="+2%", pitch="-1Hz")
                asyncio.run(communicate.save(str(audio_path)))
                if audio_path.exists() and audio_path.stat().st_size > 1000:
                    return
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1}/5 note: {e}")
                
    try:
        from gtts import gTTS
        tts = gTTS(text=script_text, lang=lang)
        tts.save(str(audio_path))
        if audio_path.exists() and audio_path.stat().st_size > 1000:
            return
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

def get_audio_duration_seconds(audio_path: Path) -> float:
    try:
        from moviepy.editor import AudioFileClip
        clip = AudioFileClip(str(audio_path))
        dur = clip.duration
        clip.close()
        return float(dur)
    except Exception:
        pass
    try:
        if audio_path.exists():
            return max(float(audio_path.stat().st_size) / 4000.0, 45.0)
    except Exception:
        pass
    return 210.0

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: Path | str = "thumbnail.png") -> Path:
    width, height = (1080, 1920) if is_short else (1280, 720)
    output_path = Path(output_file)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_path}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None

    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        ]
        try:
            photo_url = f"{stock_photos[seed % len(stock_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))

    gradient = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 360)], fill=(10, 15, 30, 180))
        g_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 190))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
        g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))

    base_img = Image.alpha_composite(base_img, gradient)
    draw = ImageDraw.Draw(base_img)

    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(12, 12), (width-12, height-12)], outline=border_color, width=8)

    badge_font = load_font(34 if is_short else 38, bold=True)
    title_font = load_font(52 if is_short else 64, bold=True)
    cta_font = load_font(30 if is_short else 36, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        draw.rectangle([(50, 120), (1030, 230)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
        draw.text((80, 150), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1720)], fill=(10, 15, 30, 160), outline=border_color, width=5)
        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 16:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 1130
        for idx_l, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((80+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((80, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 80

        draw.rectangle([(50, 1750), (1030, 1850)], fill=(16, 185, 129, 245))
        draw.text((100, 1780), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)
    else:
        draw.rectangle([(60, 45), (680, 135)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
        draw.text((85, 68), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 MASTERCLASS LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(710, 45), (1220, 135)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((735, 68), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 160), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=5)

        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 20:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 190
        for idx_l, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((85+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
            draw.text((85, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 85

    base_img = base_img.convert("RGB")
    base_img.save(str(output_path))
    print(f"   ✅ High-CTR Catchy Thumbnail created: {output_path}")
    return output_path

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
    is_last_beat: bool = False,
    beat_idx: int = 0,
) -> Image.Image:
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
    ]
    
    base_img = None
    try:
        photo_url = f"{stock_tech_photos[beat_idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
        res = requests.get(photo_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("beat_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        bg_color = (15, 23, 42)
        base_img = Image.new("RGB", (width, height), bg_color)

    scale = 1.0 + 0.15 * min(progress, 1.0)
    w_s, h_s = int(width * scale), int(height * scale)
    base_img = base_img.resize((w_s, h_s), Image.LANCZOS)
    c_x, c_y = int((w_s - width) // 2), int((h_s - height) // 2)
    cropped = base_img.crop((c_x, c_y, c_x + width, c_y + height)).convert("RGBA")

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    is_short = (width < height)
    card_bg = (15, 23, 42, 220)

    title_font = load_font(48 if is_short else 56, bold=True)
    body_font = load_font(32 if is_short else 36, bold=False)
    tag_font = load_font(24 if is_short else 26, bold=True)
    small_font = load_font(20 if is_short else 22, bold=False)

    top_badge_y = 120 if is_short else 50
    draw.rounded_rectangle([80, top_badge_y, width - 80, top_badge_y + 70], radius=14, fill=card_bg, outline=accent_hex, width=2)
    draw.text((120 if is_short else 130, top_badge_y + 20), f"FUTURETECH AI | {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 120 - (s_bbox[2] - s_bbox[0]), top_badge_y + 20), step_label, fill=accent_hex, font=tag_font)

    card_top = 1100 if is_short else 680
    card_bottom = height - 220 if is_short else 960
    draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=3)

    y = card_top + 40
    for line in wrap_text(draw, headline, title_font, width - 160):
        draw.text((100, y), line, fill="#FACC15", font=title_font)
        y += 62 if is_short else 68

    y += 20
    for line in wrap_text(draw, subtext, body_font, width - 160):
        draw.text((100, y), line, fill="#FFFFFF", font=body_font)
        y += 44 if is_short else 48

    if is_last_beat:
        cta_y = height - 160 if is_short else 980
        draw.rounded_rectangle([60, cta_y, width - 60, cta_y + 60], radius=12, fill=accent_hex)
        draw.text((120, cta_y + 15), "SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY MASTERCLASSES", fill="#0F172A", font=tag_font)

    bar_x0, bar_x1 = 80, width - 80
    bar_y = height - 30 if is_short else height - 20
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 10], radius=5, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 10], radius=5, fill=accent_hex)

    final_frame = Image.alpha_composite(cropped, overlay).convert("RGB")
    return final_frame

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 24
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8, macro_block_size=None)
    try:
        for b_idx, beat in enumerate(beats):
            is_last = (b_idx == len(beats) - 1)
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec["format_name"],
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec["accent"],
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=(f_idx + 1) / frames_per_beat,
                    is_last_beat=is_last,
                    beat_idx=b_idx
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
        raise RuntimeError("ffmpeg binary not found on system PATH or imageio_ffmpeg package.")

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
    subprocess.run(cmd, check=True)

def get_youtube_client() -> Any | None:
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if not all([client_id, client_secret, refresh_token]):
        print("⚠️ YouTube OAuth credentials missing in environment. Skipping live upload step.")
        return None

    if not build or not Credentials:
        print("⚠️ Google API Client libraries missing. Skipping live upload step.")
        return None

    try:
        token_url = "https://oauth2.googleapis.com/token".strip("<> ")
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=token_url,
            client_id=client_id,
            client_secret=client_secret
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)
    except Exception as exc:
        print(f"⚠️ YouTube Client auth error: {exc}")
        return None

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, thumbnail_path: Path | None = None) -> str:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    full_description = f"{description[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education."

    body = {
        "snippet": {
            "title": title[:100],
            "description": full_description,
            "tags": ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Shorts"],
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
    while response is None:
        _, response = request.next_chunk()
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
            print("   ✅ Custom thumbnail uploaded successfully!")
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
                print(f"[Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. LONG VIDEO (16:9, 3.5+ Mins)
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9, 3.5+ Mins) ---")
        long_audio_path = slot_dir / "long_voiceover.mp3"
        generate_voiceover_mp3(spec["long_spoken_script"], long_audio_path, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio_path)

        long_silent_path = slot_dir / "long_silent.mp4"
        render_silent_video(spec, long_silent_path, disclosure, long_duration, is_short=False)

        long_final_mp4 = slot_dir / "long_video.mp4"
        mux_voiceover_into_mp4(long_silent_path, long_audio_path, long_final_mp4)

        long_thumb_path = generate_thumbnail(
            title_text=spec["long_title"],
            badge_text=fmt["name"],
            visual_prompt=f"futuristic AI {fmt['key']} cybernetic dark neon",
            is_short=False,
            output_file=slot_dir / "long_thumbnail.png"
        )

        long_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 LONG] Uploading '{spec['long_title']}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=spec["long_title"],
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=long_thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # 2. SHORT VIDEO (9:16 Vertical, ~50s)
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, ~50s) ---")
        short_audio_path = slot_dir / "short_voiceover.mp3"
        generate_voiceover_mp3(spec["short_spoken_script"], short_audio_path, slot_index=idx)
        short_duration = get_audio_duration_seconds(short_audio_path)

        short_silent_path = slot_dir / "short_silent.mp4"
        render_silent_video(spec, short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = slot_dir / "short_video.mp4"
        mux_voiceover_into_mp4(short_silent_path, short_audio_path, short_final_mp4)

        short_thumb_path = generate_thumbnail(
            title_text=spec["short_title"],
            badge_text=f"HOT: {fmt['name']}",
            visual_prompt=f"cybernetic AI robot {fmt['key']} vertical neon",
            is_short=True,
            output_file=slot_dir / "short_thumbnail.png"
        )

        short_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 SHORT] Uploading '{spec['short_title']}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=spec["short_title"],
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=short_thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "long_title": spec["long_title"],
            "short_title": spec["short_title"],
            "format_key": fmt["key"],
            "long_video_id": long_video_id,
            "short_video_id": short_video_id,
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
    print(f"\n🎉 ALL 10 DAILY VIDEOS (5 LONGS + 5 SHORTS) PROCESSED SUCCESSFULLY! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()
