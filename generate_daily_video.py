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
import requests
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
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = None
    Request = None
    build = None
    MediaFileUpload = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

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
    headline: str = Field(description="Short uppercase visual headline badge (2-5 words)")
    subtext: str = Field(description="Detailed spoken narration sentence (30-45 words)")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    
    # Long-Form Video Spec (16:9 Widescreen, 3.5+ mins)
    long_title: str = Field(description="Long YouTube video title ending with ' | FutureTech AI Pulse', under 90 chars")
    long_summary: str = Field(description="3-4 sentence comprehensive educational description of the long video")
    long_script: str = Field(description="Full 3.5-minute spoken narration script (~420-500 words total)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12, description="10 to 12 detailed visual beats for the long video")
    
    # Short Video Spec (9:16 Vertical, ~50s)
    short_title: str = Field(description="Short YouTube video title ending with ' | #Shorts', under 85 chars")
    short_summary: str = Field(description="Quick 1-2 sentence description for Shorts")
    short_script: str = Field(description="Concise 45-60 second spoken narration script (~110-140 words total)")
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6, description="5 to 6 concise visual beats for the short video")


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf" if bold else "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf"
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

def build_viral_tags(topic: str = "AI News", default_tags: list[str] | None = None) -> list[str]:
    if default_tags is None:
        default_tags = ["AI", "TechNews", "ArtificialIntelligence", "FutureTech"]
    base_tags = ["AI", "Artificial Intelligence", "Tech News", "FutureTech", "Machine Learning", "Shorts"]
    raw = [sanitize_text(t) for t in default_tags] + [sanitize_text(topic)[:30]] + base_tags
    unique_tags: list[str] = []
    for tag in raw:
        if tag and tag.lower() not in [ut.lower() for ut in unique_tags]:
            unique_tags.append(tag)
    return unique_tags[:15]

def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current_line: list[str] = []
    for word in words:
        test_line = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current_line.append(word)
        else:
            if current_line:
                lines.append(" ".join(current_line))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))
    return lines

def load_history(history_path: Path) -> list[dict[str, Any]]:
    if not history_path.exists():
        return []
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Systems | FutureTech AI Pulse",
            "How splitting documents mid-sentence degrades retrieval accuracy and how engineering teams fix chunk boundaries.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or technical document mid-sentence strips away critical semantic context before the LLM ever sees it. Test chunk boundaries on real benchmark questions, inspect retrieved passages, and enforce source citations. Follow FutureTech AI Pulse for practical AI engineering masterclasses.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting technical documents mid-sentence drops critical semantic context."),
                ("RETRIEVAL SETS CEILING", "Poor vector chunks limit accuracy regardless of LLM parameter size."),
                ("INSPECT VECTOR PASSAGES", "Always inspect retrieved passages before passing context into prompts."),
                ("ENFORCE GROUNDED ANSWERS", "Require strict citations or model abstention when facts are missing."),
                ("HYBRID DENSE SPARSE SEARCH", "Combine BM25 keyword matching with dense vector embeddings for precision."),
                ("RE-RANKING PASSAGE SCORES", "Apply cross-encoder re-ranking to prioritize high-relevance chunks."),
                ("EVALUATE RETRIEVAL LATENCY", "Balance vector search dimension size against query response speed."),
                ("BENCHMARK QUERY SETS", "Test retrieval pipelines against real user questions continuously."),
                ("METADATA FILTERING KEYS", "Tag chunks with metadata filters to narrow search scope rapidly."),
                ("PRODUCTION MONITORING", "Track retrieval precision and hallucination rates in live systems."),
                ("@FUTURETECHAI PULSE", "Subscribe to FutureTech AI Pulse for daily engineering breakdowns."),
            ],
            "Why Bad Chunking Breaks RAG | #Shorts",
            "Quick breakdown of why mid-sentence chunking breaks RAG vector search. #Shorts #AI #Tech",
            "Retrieval-Augmented Generation breaks when chunks split text mid-sentence. Test chunk boundaries, inspect vector context, and enforce citations. Subscribe to FutureTech AI Pulse!",
            [
                ("CHUNK BOUNDARIES", "Mid-sentence chunking drops critical semantic context."),
                ("INSPECT VECTOR CONTEXT", "Check retrieved passages before prompting the LLM."),
                ("ENFORCE CITATIONS", "Require source citations or model abstention."),
                ("HYBRID SEARCH", "Combine keyword search with dense vector embeddings."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily practical AI engineering Shorts!"),
            ]
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Critical Checks Before Deploying AI Tools | FutureTech AI Pulse",
            "Practical validation steps for reliability, rate limits, and data retention when evaluating AI tools.",
            "New AI releases arrive every week with polished marketing demos. Before relying on a tool in your production workflow, test it on messy real-world edge cases, inspect rate limits and pricing tiers, and review data privacy settings. Systematic evaluation prevents costly production outages. Subscribe to FutureTech AI Pulse.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Evaluate AI tools against messy real-world production inputs."),
                ("1. LATENCY & ACCURACY", "Measure real response speed and accuracy across edge cases."),
                ("2. LIMITS & COST SCALING", "Inspect API rate caps and token pricing tiers early."),
                ("3. DATA PRIVACY CHECK", "Confirm data retention settings and model training policies."),
                ("SANDBOX EXECUTION RUNS", "Run model calls in sandboxed environments to verify safety."),
                ("FALLBACK DEGRADATION", "Build graceful fallbacks when cloud API providers experience latency."),
                ("COST PER TRANSACTION", "Calculate token overhead at enterprise scale before launch."),
                ("HUMAN IN THE LOOP", "Keep human checkpoints on high-stakes automated outputs."),
                ("REGRESSION TEST SUITES", "Maintain continuous test benchmarks across model updates."),
                ("PRODUCTION LOGGING", "Log prompt inputs and completions for continuous auditability."),
                ("@FUTURETECHAI PULSE", "Measured AI engineering adoption for software builders."),
            ],
            "3 Checks Before Deploying AI | #Shorts",
            "Essential evaluation checklist before adopting AI tools. #Shorts #AINews #Tech",
            "Never adopt AI tools based on polished demos alone! Measure latency on edge cases, check rate caps, and verify data privacy settings. Subscribe to FutureTech AI Pulse!",
            [
                ("TEST REAL EDGE CASES", "Polished demos hide critical real-world edge cases."),
                ("MEASURE LATENCY", "Track real API response speed under load."),
                ("CHECK DATA PRIVACY", "Verify data retention and model training settings."),
                ("BUILD FALLBACKS", "Maintain manual fallbacks when APIs drop."),
                ("@FUTURETECHAI PULSE", "Daily grounded AI updates for software builders!"),
            ]
        ),
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power Semantic Search | FutureTech AI Pulse",
            "A technical breakdown of how continuous vector embeddings capture semantic meaning for search.",
            "Embeddings convert text, code, or media into high-dimensional numerical vectors so systems can calculate semantic similarity. Instead of matching exact keywords, vector search connects related concepts across different wording. Pair vector search with relevance filtering for scalable search. Follow FutureTech AI Pulse.",
            [
                ("HIGH DIMENSIONAL VECTORS", "Embeddings project raw tokens into continuous vector spaces."),
                ("CONCEPTS OVER KEYWORDS", "Match semantic meaning rather than exact token strings."),
                ("COSINE SIMILARITY METRIC", "Calculate vector angles to measure semantic closeness."),
                ("DENSE VECTOR INDEXING", "Use HNSW indexing structures for rapid vector retrieval."),
                ("CROSS ENCODER RERANKING", "Rerank top vector results using full attention models."),
                ("REDUCE HALLUCINATIONS", "Ground generative outputs in verified vector search context."),
                ("MULTIMODAL EMBEDDINGS", "Project text, images, and audio into unified vector spaces."),
                ("QUANTIZATION SPEEDUP", "Apply INT8 quantization to accelerate vector index search."),
                ("QUERY REWRITING LOOPS", "Expand user queries into multiple search vectors automatically."),
                ("REAL TIME SYNC LOOPS", "Keep vector databases updated with real-time documentation."),
                ("@FUTURETECHAI PULSE", "Core AI engineering concepts made practical every day."),
            ],
            "How Vector Embeddings Work | #Shorts",
            "How vector space embeddings power semantic search systems. #Shorts #AI #Tech",
            "Vector embeddings convert text into high-dimensional numbers to match concepts rather than exact words. Pair vector search with reranking for accuracy. Subscribe to FutureTech AI Pulse!",
            [
                ("SEMANTIC VECTORS", "Convert text into high-dimensional vector numbers."),
                ("MATCH CONCEPTS", "Connect related ideas across different wording."),
                ("VECTOR INDEXING", "Use HNSW indexing for millisecond similarity search."),
                ("RERANK RESULTS", "Apply cross-encoders for maximum precision."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily AI concept masterclasses!"),
            ]
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes Model Reasoning | FutureTech AI Pulse",
            "Why structured context, explicit instructions, and clean facts outperform prompt tricks.",
            "Consistent model outputs depend heavily on context engineering—shaping the exact instructions, reference documents, and output constraints provided during generation. Vague prompts and cluttered context degrade reasoning. Keep system instructions explicit and feed only relevant context. Subscribe to FutureTech AI Pulse.",
            [
                ("CONTEXT SHAPES OUTPUTS", "The information provided in context dictates model reasoning."),
                ("ELIMINATE CONTEXT NOISE", "Remove irrelevant message history and redundant tokens."),
                ("EXPLICIT SYSTEM RULES", "Define clear structural guidelines and boundary constraints."),
                ("FEW SHOT DEMONSTRATIONS", "Provide structured input-output examples in system prompts."),
                ("STRUCTURED JSON OUTPUT", "Enforce strict schema validation for programmatic parsing."),
                ("IN-CONTEXT REASONING", "Guide multi-step logic before final output generation."),
                ("TOKEN BUDGET EFFICIENCY", "Optimize context window usage to reduce API latency."),
                ("GROUNDED CITATIONS", "Require models to attribute claims directly to source text."),
                ("DYNAMIC CONTEXT SLICING", "Pass only the most relevant passages into prompt context."),
                ("PROMPT VERSION CONTROL", "Track system prompt revisions alongside codebase commits."),
                ("@FUTURETECHAI PULSE", "Practical context engineering workflows for developers."),
            ],
            "Context Engineering Basics | #Shorts",
            "Why context engineering matters more than prompt tricks. #Shorts #AI #Tech",
            "Systematic context engineering beats prompt tricks! Provide structured rules, clear examples, and clean facts while stripping context clutter. Subscribe to FutureTech AI Pulse!",
            [
                ("CONTEXT MATTERS", "Clean context shapes model reasoning accuracy."),
                ("STRIP CONTEXT NOISE", "Remove irrelevant history and redundant text."),
                ("STRUCTURED SCHEMAS", "Enforce JSON schemas for reliable parsing."),
                ("PROVIDE EXAMPLES", "Include few-shot demonstrations for accuracy."),
                ("@FUTURETECHAI PULSE", "Daily practical AI workflows for developers!"),
            ]
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating Workflows with AI | FutureTech AI Pulse",
            "How to standardize processes, define validation criteria, and build fallbacks before AI automation.",
            "Automating workflows with AI agents works best after the underlying process is standardized and predictable. Define explicit validation rules, maintain human checkpoints on high-stakes outputs, and build automatic fallbacks when cloud APIs drop. Start small and measure accuracy continuously. Subscribe to FutureTech AI Pulse.",
            [
                ("STANDARDIZE PROCESSES", "Map and standardize manual steps before adding AI agents."),
                ("DEFINE VALIDATION RULES", "Set explicit schema and quality checks for output validation."),
                ("HUMAN CHECKPOINTS", "Keep human review loops on critical or high-stakes actions."),
                ("AUTOMATIC FALLBACKS", "Maintain local fallbacks when cloud API providers drop."),
                ("MEASURE ERROR RATES", "Track failure modes and edge-case frequency systematically."),
                ("SANDBOXED EXECUTION", "Run agent code in isolated environments for safety."),
                ("RATE LIMIT HANDLING", "Implement exponential backoff on API rate limit responses."),
                ("AUDIT LOGGING TRAILS", "Record all automated agent actions for compliance logging."),
                ("INCREMENTAL ROLLOUT", "Deploy AI automation to small batches before scaling."),
                ("CONTINUOUS EVALUATION", "Update benchmark test suites as agent workflows evolve."),
                ("@FUTURETECHAI PULSE", "Reliable AI automation strategies for software builders."),
            ],
            "4 Steps for AI Automation | #Shorts",
            "Essential steps before automating workflows with AI agents. #Shorts #AI #Tech",
            "Before automating workflows with AI, standardize the manual process, enforce output validation rules, and keep human checkpoints on critical steps. Subscribe to FutureTech AI Pulse!",
            [
                ("STANDARDIZE FIRST", "Map manual workflows before adding AI agents."),
                ("OUTPUT VALIDATION", "Set clear schema rules for output validation."),
                ("HUMAN CHECKPOINTS", "Maintain human review on critical actions."),
                ("LOCAL FALLBACKS", "Build automatic fallbacks when cloud APIs drop."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily AI automation strategies!"),
            ]
        ),
    ]
    t_key, l_title, l_desc, l_script, l_beats, s_title, s_desc, s_script, s_beats = base_topics[slot_index % len(base_topics)]
    unique_key = f"{t_key}_{run_id}_{slot_index + 1}" if t_key in used_keys else t_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": l_title,
        "long_summary": l_desc,
        "long_script": l_script,
        "long_beats": [{"headline": h, "subtext": s} for h, s in l_beats],
        "short_title": s_title,
        "short_summary": s_desc,
        "short_script": s_script,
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
    fmt_name = fmt["name"]
    fmt_focus = fmt["focus"]
    prompt = (
        f"You are creating a comprehensive educational content package for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt_name} ({fmt_focus}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- Long-Form Video Spec: Spoken script MUST be a comprehensive, long-form educational breakdown taking 3.0 to 3.8 minutes to read aloud (~420-500 words total). Provide 10 to 12 detailed visual beats (each beat covering 35-45 words of subtext narration). Title MUST end with ' | FutureTech AI Pulse'.\n"
        "- Short Video Spec: Spoken script MUST be a punchy 45-60 second summary (~110-140 words total). Provide 5 to 6 concise visual beats. Title MUST end with ' | #Shorts'."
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
        r'\bAPIs\b': 'A.P.I.s',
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
        "en-US-GuyNeural",
        "en-US-AriaNeural"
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
        if gTTS:
            tts = gTTS(text=script_text, lang=lang)
            tts.save(str(audio_path))
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    if audio_path.exists() and audio_path.stat().st_size > 100:
        return
    raise RuntimeError("Voice synthesis failed across edge-tts and gTTS providers.")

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
    return 180.0

def generate_procedural_background(width: int, height: int, prompt_seed: str = "cybertech") -> Image.Image:
    img = Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = ImageDraw.Draw(img)
    colors = [(236, 72, 153, 110), (56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 110)]
    for i in range(16):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-250, y0-250, x0+250, y0+250], fill=colors[i % len(colors)])
    try:
        from PIL import ImageFilter
        img = img.filter(ImageFilter.GaussianBlur(25))
    except Exception:
        pass
    draw_grid = ImageDraw.Draw(img)
    for y in range(0, height, 50):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 14))
    for x in range(0, width, 50):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 14))
    return img.convert("RGB")

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None

    # Source 1: Pollinations AI Generation (100% Royalty Free)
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

    # Source 2: Unsplash Tech Photo Fallback (License Free)
    if base_img is None:
        try:
            stock_tech_photos = [
                "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
                "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
                "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
                "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
                "https://images.unsplash.com/photo-1504384308090-c894fdcc538d"
            ]
            photo_url = f"{random.choice(stock_tech_photos)}?auto=format&fit=crop&w={width}&h={height}&q=80"
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    # Source 3: Procedural High-Contrast Canvas
    if base_img is None:
        base_img = generate_procedural_background(width, height, clean_visual).convert("RGBA")

    # Overlay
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

    # Outer Neon Glowing Frame
    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=8)

    badge_font = load_font(38 if is_short else 44, bold=True)
    title_font = load_font(56 if is_short else 68, bold=True)
    cta_font = load_font(34 if is_short else 40, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"HOT: {clean_badge[:25]}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 140), outline=border_color, width=6)
        
        lines = wrap_text(draw, clean_title, title_font, 920)
        y_off = 1140
        for idx, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 88

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 75), f"🔥 {clean_badge[:20]}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 MASTERCLASS LESSON" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 75), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 130), outline=border_color, width=6)

        lines = wrap_text(draw, clean_title, title_font, 1100)
        y_off = 210
        for idx, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 88

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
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
    is_last_beat: bool = False,
    beat_idx: int = 0,
    is_short: bool = False
) -> Image.Image:
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1504384308090-c894fdcc538d",
        "https://images.unsplash.com/photo-1518770660439-4636190af475"
    ]
    seed = random.randint(10000, 99999)
    clean_prompt = sanitize_text(f"{headline} {subtext[:40]} AI technology dark 8k")
    encoded_prompt = urllib.parse.quote(clean_prompt)
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"

    base_img = None
    try:
        res = requests.get(img_url_pollinations, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("beat_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
    except Exception:
        pass

    if base_img is None:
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
        base_img = generate_procedural_background(width, height, headline)

    # Ken Burns Motion
    scale = 1.0 + 0.15 * progress
    w_scaled, h_scaled = int(width * scale), int(height * scale)
    resized = base_img.resize((w_scaled, h_scaled), Image.LANCZOS if hasattr(Image, 'LANCZOS') else Image.BICUBIC)
    crop_x = int(((w_scaled - width) // 2) + (20 * progress))
    crop_y = int(((h_scaled - height) // 2) + (15 * progress))
    cropped = resized.crop((crop_x, crop_y, crop_x + width, crop_y + height)).convert("RGBA")

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Top Pill Badge
    top_badge_y = 120 if is_short else 50
    badge_w = 900 if is_short else 1000
    draw.rounded_rectangle([80 if is_short else 100, top_badge_y, 80 + badge_w if is_short else 100 + badge_w, top_badge_y + 80], radius=16, fill=(15, 23, 42, 230), outline=accent_hex, width=3)
    
    tag_font = load_font(28 if is_short else 32, bold=True)
    fmt_upper = format_name.upper()[:25]
    draw.text((120 if is_short else 130, top_badge_y + 22), f"FUTURETECH AI | {fmt_upper}", fill="#F8FAFC", font=tag_font)
    
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((80 + badge_w - 40 - (s_bbox[2] - s_bbox[0]) if is_short else 100 + badge_w - 40 - (s_bbox[2] - s_bbox[0]), top_badge_y + 22), step_label, fill=accent_hex, font=tag_font)

    # AI Content Disclaimer Badge
    disc_x = 600 if is_short else 1400
    draw.rounded_rectangle([disc_x, top_badge_y, disc_x + 380, top_badge_y + 60], radius=12, fill=(15, 23, 42, 220), outline="#F43F5E", width=2)
    draw.text((disc_x + 20, top_badge_y + 15), "[AI-GENERATED MEDIA]", fill="#F43F5E", font=load_font(22 if is_short else 24, bold=True))

    # Center Caption Box
    card_top = 1100 if is_short else 680
    card_bottom = 1680 if is_short else 960
    draw.rounded_rectangle([60 if is_short else 100, card_top, width - (60 if is_short else 100), card_bottom], radius=24, fill=(10, 15, 30, 220), outline=accent_hex, width=3)

    title_font = load_font(48 if is_short else 56, bold=True)
    body_font = load_font(32 if is_short else 38, bold=False)

    y = card_top + 40
    head_upper = headline.upper()
    for line in wrap_text(draw, head_upper, title_font, width - (200 if is_short else 280)):
        for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2)]:
            draw.text((100 + dx if is_short else 140 + dx, y + dy), line, fill="#000000", font=title_font)
        draw.text((100 if is_short else 140, y), line, fill="#FACC15", font=title_font)
        y += 60 if is_short else 68

    y += 20
    # Active-phrase word highlighting animation
    words = subtext.split()
    total_words = max(len(words), 1)
    active_word_idx = int(progress * total_words)
    
    sub_lines = wrap_text(draw, subtext, body_font, width - (200 if is_short else 280))
    word_counter = 0
    for line_str in sub_lines[:4 if is_short else 3]:
        x_pos = 100 if is_short else 140
        line_words = line_str.split()
        for w_text in line_words:
            w_color = "#FACC15" if word_counter <= active_word_idx else "#E2E8F0"
            draw.text((x_pos, y), w_text + " ", fill=w_color, font=body_font)
            bbox = draw.textbbox((0, 0), w_text + " ", font=body_font)
            x_pos += (bbox[2] - bbox[0])
            word_counter += 1
        y += 42 if is_short else 48

    # Final Slide CTA Sticker
    if is_last_beat:
        cta_y = card_bottom + 30
        draw.rounded_rectangle([60 if is_short else 100, cta_y, width - (60 if is_short else 100), cta_y + 90], radius=16, fill=(56, 189, 248, 245))
        draw.text((100 if is_short else 180, cta_y + 25), "👉 SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY LESSONS!", fill="#0F172A", font=load_font(28 if is_short else 32, bold=True))

    # Bottom Progress Bar
    bar_y = height - 20
    draw.rectangle([0, bar_y, width, bar_y + 14], fill="#1E293B")
    clamped = max(0.05, min(1.0, progress))
    draw.rectangle([0, bar_y, int(width * clamped), bar_y + 14], fill=accent_hex)

    final_frame = Image.alpha_composite(cropped, overlay).convert("RGB")
    return final_frame

def render_silent_video(spec: dict[str, Any], beats: list[dict[str, Any]], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height, fps = (1080, 1920, 24) if is_short else (1920, 1080, 24)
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
                    beat_idx=b_idx,
                    is_short=is_short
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

    if not all([client_id, client_secret, refresh_token]):
        print("⚠️ YouTube OAuth credentials missing in environment. Skipping live upload step.")
        return None

    if not all([Credentials, Request, build]):
        print("⚠️ Google API Client libraries missing. Skipping live upload step.")
        return None

    try:
        clean_token_uri = "https://oauth2.googleapis.com/token".strip("<> ")
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=clean_token_uri,
            client_id=client_id,
            client_secret=client_secret
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)
    except Exception as exc:
        print(f"⚠️ YouTube Client auth error: {exc}")
        return None

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, thumbnail_path: str | None = None) -> str:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education."

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": build_viral_tags(clean_title, ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Shorts"]),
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

        # --------------------------------------------------------------------
        # A. RENDER & UPLOAD LONG-FORM VIDEO (16:9 Widescreen, 3.5+ Mins)
        # --------------------------------------------------------------------
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9, 3.5+ Mins) ---")
        long_audio_path = slot_dir / "long_voiceover.mp3"
        generate_voiceover_mp3(spec["long_script"], long_audio_path, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio_path)

        long_silent_path = slot_dir / "long_silent.mp4"
        render_silent_video(spec, spec["long_beats"], long_silent_path, disclosure, long_duration, is_short=False)

        long_final_mp4 = slot_dir / "long_video.mp4"
        mux_voiceover_into_mp4(long_silent_path, long_audio_path, long_final_mp4)

        long_thumb_path = slot_dir / "long_thumbnail.png"
        generate_thumbnail(
            title_text=spec["long_title"],
            badge_text=fmt["name"],
            visual_prompt=f"{spec['long_title']} AI cybertech 8k",
            is_short=False,
            output_file=str(long_thumb_path)
        )

        long_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 LONG] Uploading '{spec['long_title']}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=spec["long_title"],
                    description=spec["long_summary"],
                    privacy_status=privacy_status,
                    thumbnail_path=str(long_thumb_path)
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # --------------------------------------------------------------------
        # B. RENDER & UPLOAD SHORTS VIDEO (9:16 Vertical, ~50s)
        # --------------------------------------------------------------------
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, ~50s) ---")
        short_audio_path = slot_dir / "short_voiceover.mp3"
        generate_voiceover_mp3(spec["short_script"], short_audio_path, slot_index=idx)
        short_duration = get_audio_duration_seconds(short_audio_path)

        short_silent_path = slot_dir / "short_silent.mp4"
        render_silent_video(spec, spec["short_beats"], short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = slot_dir / "short_video.mp4"
        mux_voiceover_into_mp4(short_silent_path, short_audio_path, short_final_mp4)

        short_thumb_path = slot_dir / "short_thumbnail.png"
        generate_thumbnail(
            title_text=spec["short_title"],
            badge_text=f"{fmt['name']} SHORTS",
            visual_prompt=f"{spec['short_title']} AI cybertech 8k",
            is_short=True,
            output_file=str(short_thumb_path)
        )

        short_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 SHORT] Uploading '{spec['short_title']}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=spec["short_title"],
                    description=spec["short_summary"],
                    privacy_status=privacy_status,
                    thumbnail_path=str(short_thumb_path)
                )
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "format_key": fmt["key"],
            "long_title": spec["long_title"],
            "long_video_path": str(long_final_mp4),
            "long_youtube_id": long_video_id,
            "short_title": spec["short_title"],
            "short_video_path": str(short_final_mp4),
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(spec["long_title"])
        used_keys.add(spec["topic_key"])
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
