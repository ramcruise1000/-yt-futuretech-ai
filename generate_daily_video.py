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

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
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
    title: str = Field(description="YouTube video title ending with ' | FutureTech AI Pulse', under 95 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    spoken_script: str = Field(description="Comprehensive long-form spoken narration script (~420-500 words, ~3.5 minutes runtime), factual and non-hype")
    beats: list[VideoBeat] = Field(min_length=10, max_length=12)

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
            "rag_chunking_and_context_optimization",
            "Why Bad Chunking Breaks RAG Systems (Full Masterclass) | FutureTech AI Pulse",
            "A complete engineering deep dive into document chunking, boundary optimization, and vector search context retention for high-accuracy RAG architectures.",
            "Retrieval-Augmented Generation only works as effectively as the chunks it retrieves. When document parsing splits policies or source code mid-sentence, critical context is destroyed before the language model ever sees it. Test chunk boundaries on messy real-world questions, inspect retrieved vector passages directly, and require source citations. In this 3.5-minute masterclass, we break down chunk overlapping, semantic boundary detection, and vector search filtering. Follow FutureTech AI Pulse for practical AI engineering tutorials.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence strips critical semantic context."),
                ("RETRIEVAL SETS THE CEILING", "Incomplete context limits even the strongest AI models."),
                ("INSPECT SOURCE PASSAGES", "Verify exact retrieved chunks entering prompt context."),
                ("SEMANTIC OVERLAP STRATEGIES", "Maintain token overlapping to preserve continuity."),
                ("METADATA VECTOR FILTERING", "Filter documents by date and tier before ranking."),
                ("EVALUATE RETRIEVAL RECALL", "Measure hit rates on real user edge-case queries."),
                ("ENFORCE GROUNDED ANSWERS", "Instruct models to cite source passages or abstain."),
                ("HYBRID SEARCH ARCHITECTURE", "Combine dense vector search with keyword sparse matching."),
                ("RE-RANKING FOR RELEVANCE", "Pass retrieved candidates through cross-encoder re-rankers."),
                ("PRODUCTION RAG PIPELINES", "Deploy reliable context pipelines for enterprise applications."),
            ],
        ),
        (
            "ai_tool_eval_and_benchmarking",
            "3 Checks Before Deploying AI Tools (Full Masterclass) | FutureTech AI Pulse",
            "Practical evaluation guidelines for latency, rate limits, pricing tiers, and privacy compliance when adopting new artificial intelligence models.",
            "New AI model releases arrive every week with polished marketing demos. Before relying on a new tool in production workflows, evaluate performance on messy real-world inputs, measure peak latency under load, check rate caps and token pricing tiers, and review data retention policies thoroughly. Careful bench testing prevents costly production outages later. Subscribe to FutureTech AI Pulse for grounded AI engineering analysis.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test AI models against messy real-world inputs."),
                ("1. RELIABILITY & LATENCY", "Measure p99 latency and error rates under heavy load."),
                ("2. RATE CAPS & PRICING", "Calculate token scaling costs before architectural commitment."),
                ("3. DATA RETENTION POLICY", "Confirm enterprise privacy and zero data logging settings."),
                ("BENCHMARK EDGE CASES", "Evaluate performance on domain-specific edge-case queries."),
                ("FALLBACK PROVIDER LOOPS", "Build automated failovers across multiple API model vendors."),
                ("COST CONTROLS & QUOTAS", "Enforce strict token usage quotas per application user."),
                ("MONITOR RETRY RATES", "Track API exception rates and socket drops continuously."),
                ("PRODUCTION READY CHECKLIST", "Verify security and guardrails before system launch."),
                ("ENGINEERING OVER PROMOTION", "Build durable AI systems with practical verification."),
            ],
        ),
        (
            "embeddings_semantic_search_guide",
            "How Vector Embeddings Power Search (Full Masterclass) | FutureTech AI Pulse",
            "A step-by-step technical breakdown of vector spaces, high-dimensional similarity, and semantic retrieval for modern AI search engines.",
            "Vector embeddings convert unstructured text, code, or images into mathematical coordinates in high-dimensional vector space. Instead of matching exact keywords, vector distance metrics allow systems to compare underlying semantic meaning across different word choices. Pair semantic vector search with explicit metadata filters for dependable production results. Watch this full 3.5-minute masterclass for a step-by-step guide to vector database indexing.",
            [
                ("MEANING AS VECTORS", "Numerical coordinates capture semantic relationships."),
                ("CONCEPTS OVER KEYWORDS", "Match related intent across varied vocabulary."),
                ("DISTANCE EQUALS SIMILARITY", "Semantically related items sit nearer in vector space."),
                ("COSINE & DOT PRODUCT", "Calculate vector angles to measure semantic relevance."),
                ("HIGH DIMENSIONAL SPACES", "Map complex relationships across thousands of dimensions."),
                ("VECTOR INDEXING ENGINES", "Utilize HNSW indexes for sub-millisecond retrieval."),
                ("PAIR WITH METADATA FILTERS", "Combine vector similarity with exact metadata matches."),
                ("QUANTIZATION ACCELERATION", "Quantize floating point vectors to speed up inference."),
                ("HYBRID RETRIEVAL PIPELINES", "Blend BM25 keyword matching with dense embeddings."),
                ("BUILDING SEARCH ENGINES", "Deploy scalable vector search architectures effortlessly."),
            ],
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why providing explicit instructions, verified facts, and system constraints outperforms prompt engineering tricks in production software.",
            "Consistent AI model behavior depends heavily on context engineering—shaping the exact system instructions, reference facts, and output constraints available during generation. Vague system prompts and cluttered conversation history degrade reasoning accuracy. Keep system prompts explicit, prune stale history, and feed only relevant context. Follow FutureTech AI Pulse for practical AI engineering workflows.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the language model sees dictates accuracy."),
                ("CUT CONTEXT CLUTTER", "Prune stale chat history to prevent reasoning degradation."),
                ("EXPLICIT CONSTRAINTS", "Define strict output rules and negative boundaries early."),
                ("SYSTEM PROMPT STRUCTURE", "Organize instructions into clear modular prompt blocks."),
                ("FEW SHOT DEMONSTRATIONS", "Provide high quality input-output examples in context."),
                ("INPUT DATA SANITIZATION", "Strip unneeded characters to maximize context budget."),
                ("DYNAMIC CONTEXT INJECTION", "Inject live API outputs directly into system context."),
                ("PREVENT MODEL DRIFT", "Test prompt variations across standardized test datasets."),
                ("STRUCTURED OUTPUT SCHEMAS", "Enforce Pydantic JSON schemas for programmatic responses."),
                ("RELIABLE AI WORKFLOWS", "Engineer predictable language model pipelines today."),
            ],
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "How to validate manual processes, establish quality benchmarks, enforce human review, and build resilient failover loops.",
            "Automating business processes with AI works best after the underlying manual workflow is clear, standardized, and verifiable. Define exact criteria for a valid output, maintain human review checkpoints on high-stakes operations, and build automated fallbacks when model APIs fail. Start with small targeted steps and measure real accuracy over time. Subscribe to FutureTech AI Pulse for steady AI engineering.",
            [
                ("STANDARDIZE MANUAL PROCESSES", "Map out exact steps before introducing AI automation."),
                ("DEFINE QUALITY CRITERIA", "Establish clear programmatic benchmarks for valid outputs."),
                ("HUMAN IN THE LOOP", "Maintain human review checkpoints on critical decisions."),
                ("RESILEINT FAILOVER LOOPS", "Implement automatic fallback models when primary APIs drop."),
                ("MEASURE ACCURACY METRICS", "Track success rates and false positives systematically."),
                ("INCREMENTAL DEPLOYMENT", "Automate low risk tasks first before scaling up."),
                ("LOGGING AND AUDIT TRAILS", "Record system inputs and model outputs for continuous auditing."),
                ("GUARD AGAINST CASCADES", "Isolate automated agents to prevent cascading failures."),
                ("SECURE API CREDENTIALS", "Store secrets safely using encrypted cloud stores."),
                ("SUSTAINABLE AUTOMATION", "Build reliable AI workflows that scale smoothly."),
            ],
        ),
    ]
    topic_key, title, desc, script, raw_beats = base_topics[slot_index % len(base_topics)]
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "title": title,
        "summary_description": desc,
        "spoken_script": script,
        "beats": [{"headline": h, "subtext": s} for h, s in raw_beats],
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
        f"You are creating a short educational video for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- Spoken script MUST be a comprehensive, long-form educational breakdown taking 3.0 to 3.8 minutes to read aloud (~420-500 words total across the full script).\n"
        "- Provide 10 to 12 detailed visual beats (each beat covering 35-45 words of subtext narration).\n"
        "- Title MUST end with ' | FutureTech AI Pulse'."
    )
    
    gemini_models = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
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
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font = load_font(52, bold=True)
    body_font = load_font(34, bold=False)
    tag_font = load_font(26, bold=True)
    small_font = load_font(20, bold=False)

    # Top Header Box across widescreen (1920x1080)
    draw.rounded_rectangle([100, 50, width - 100, 120], radius=14, fill=card_bg, outline=accent_hex, width=3)
    draw.text((130, 70), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"STEP {step_num} / {total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 130 - (s_bbox[2] - s_bbox[0]), 70), step_label, fill=accent_hex, font=tag_font)

    # Main Center Glass Card
    card_top = 150
    card_bottom = height - 140
    draw.rounded_rectangle([100, card_top, width - 100, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([140, card_top + 40, 260, card_top + 52], fill=accent_hex)

    # Headline
    y = card_top + 70
    for line in wrap_text(draw, headline, title_font, width - 280)[:3]:
        draw.text((140, y), line, fill="#FFFFFF", font=title_font)
        y += 64

    y += 15
    # Subtext Active Word Highlighting
    words = subtext.split()
    total_words = max(len(words), 1)
    active_idx = int(progress * total_words)

    max_w = width - 280
    lines: list[list[str]] = []
    curr_l: list[str] = []
    for w in words:
        test_l = " ".join(curr_l + [w])
        bbox = draw.textbbox((0, 0), test_l, font=body_font)
        if bbox[2] - bbox[0] <= max_w:
            curr_l.append(w)
        else:
            if curr_l:
                lines.append(curr_l)
            curr_l = [w]
    if curr_l:
        lines.append(curr_l)

    word_counter = 0
    for line_words in lines[:5]:
        x = 140
        for w_text in line_words:
            color = "#FACC15" if word_counter <= active_idx else "#CBD5E1"
            draw.text((x, y), w_text + " ", fill=color, font=body_font)
            w_bbox = draw.textbbox((0, 0), w_text + " ", font=body_font)
            x += w_bbox[2] - w_bbox[0]
            word_counter += 1
        y += 44

    # Bottom Progress Bar inside card
    bar_x0, bar_x1 = 140, width - 140
    bar_y = card_bottom - 45
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    # End Screen Call to Action Banner
    if is_last_beat and progress > 0.6:
        draw.rounded_rectangle([100, height - 120, width - 100, height - 40], radius=12, fill="#10B981")
        draw.text((140, height - 100), "👉 SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY AI MASTERCLASSES!", fill="#FFFFFF", font=tag_font)
    else:
        d_y = height - 90
        for line in wrap_text(draw, disclosure, small_font, width - 200)[:2]:
            draw.text((100, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 24

    return img

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    output_file: Path,
) -> Path:
    width, height = 1280, 720
    print(f"🎨 Generating High-CTR Catchy Widescreen Thumbnail ({width}x{height}) -> {output_file}...")

    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None

    # Source 1: Pollinations AI Generation (Royalty Free)
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            temp_path = output_file.parent / "thumb_bg_temp.png"
            temp_path.write_bytes(res.content)
            base_img = Image.open(temp_path).convert("RGBA").resize((width, height))
            temp_path.unlink(missing_ok=True)
    except Exception as e:
        print(f"   ⚠️ Pollinations thumbnail note: {e}")

    # Source 2: Unsplash Tech Photo Fallback
    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a",
            "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
            "https://images.unsplash.com/photo-1518770660439-4636190af475",
        ]
        photo_url = f"{random.choice(stock_photos)}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                temp_path = output_file.parent / "thumb_bg_temp.png"
                temp_path.write_bytes(res.content)
                base_img = Image.open(temp_path).convert("RGBA").resize((width, height))
                temp_path.unlink(missing_ok=True)
        except Exception:
            pass

    # Source 3: Procedural Canvas Fallback
    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
        draw_proc = ImageDraw.Draw(base_img)
        colors = [(236, 72, 153, 110), (56, 189, 248, 110), (168, 85, 247, 110), (250, 204, 21, 110)]
        for i in range(12):
            x0 = random.randint(0, width)
            y0 = random.randint(0, height)
            draw_proc.ellipse([x0-200, y0-200, x0+200, y0+200], fill=colors[i % len(colors)])
        base_img = base_img.filter(ImageFilter.GaussianBlur(20))

    # Apply Translucent Dark Overlay for Text Readability
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    o_draw = ImageDraw.Draw(overlay)
    o_draw.rectangle([(0, 0), (850, height)], fill=(10, 15, 30, 190))
    o_draw.rectangle([(40, 30), (1240, 690)], outline=(56, 189, 248), width=8)

    base_img = Image.alpha_composite(base_img, overlay)
    draw = ImageDraw.Draw(base_img)

    badge_font = load_font(34, bold=True)
    title_font = load_font(58, bold=True)
    tag_font = load_font(28, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    # Top Left Pill Badge
    draw.rounded_rectangle([(70, 50), (600, 130)], radius=12, fill=(244, 63, 94), outline=(255, 255, 255), width=3)
    draw.text((90, 72), f"🔥 {clean_badge[:25]}", fill=(255, 255, 255), font=badge_font)

    # Top Right Pill Badge
    draw.rounded_rectangle([(630, 50), (1210, 130)], radius=12, fill=(147, 51, 234), outline=(255, 255, 255), width=3)
    draw.text((650, 72), "🎓 2026 MASTERCLASS", fill=(255, 255, 255), font=tag_font)

    # Main Catchy Title (3-4 Word Lines, High Contrast Heavy Outline)
    words = clean_title.split()
    lines, curr = [], []
    for w in words:
        curr.append(w)
        if len(" ".join(curr)) > 18:
            lines.append(" ".join(curr[:-1]))
            curr = [w]
    if curr:
        lines.append(" ".join(curr))

    y_off = 165
    for idx, line in enumerate(lines[:5]):
        safe_l = sanitize_text(line)
        # Heavy 5px black drop shadow outline
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4), (0, 5), (0, -5), (5, 0), (-5, 0)]:
            draw.text((80 + dx, y_off + dy), safe_l, fill=(0, 0, 0), font=title_font)
        color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
        draw.text((80, y_off), safe_l, fill=color, font=title_font)
        y_off += 78

    base_rgb = base_img.convert("RGB")
    base_rgb.save(output_file)
    print(f"   ✅ High-CTR Catchy Widescreen Thumbnail saved: {output_file}")
    return output_file

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float) -> None:
    width, height, fps = 1920, 1080, 24
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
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
                )
                # ✅ FIX 1: Convert PIL Image to NumPy array for imageio
                writer.append_data(np.array(frame.convert("RGB")))
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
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
        str(final_mp4_path),
    ]
    subprocess.run(cmd, check=True)

def get_youtube_client() -> Any | None:
    # Check for direct client credentials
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

    # Fallback to JSON secret strings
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

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, thumbnail_path: Path | None = None) -> str:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    full_description = f"{description[:3800]}{affiliate_footer}"

    body = {
        "snippet": {
            "title": title[:100],
            "description": full_description,
            "tags": ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Shorts"],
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
    # ✅ FIX 2: Correct repo_root resolution (parent directory of the file, not parent.parent)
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

    for idx, fmt in enumerate(CONTENT_FORMATS):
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

        audio_path = slot_dir / "voiceover.mp3"
        generate_voiceover_mp3(spec["spoken_script"], audio_path, slot_index=idx)
        duration = get_audio_duration_seconds(audio_path)

        # Generate Widescreen Thumbnail
        thumb_path = slot_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=spec["title"],
            badge_text=fmt["name"],
            visual_prompt=spec["title"],
            output_file=thumb_path,
        )

        silent_path = slot_dir / "silent.mp4"
        render_silent_video(spec, silent_path, disclosure, duration)

        final_mp4_path = slot_dir / "video.mp4"
        mux_voiceover_into_mp4(silent_path, audio_path, final_mp4_path)

        video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5] Uploading '{spec['title']}' to YouTube ({privacy_status})...")
                video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=final_mp4_path,
                    title=spec["title"],
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5] SUCCESS! Live at https://youtu.be/{video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "title": spec["title"],
            "format_key": fmt["key"],
            "video_path": str(final_mp4_path),
            "youtube_id": video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(spec["title"])
        used_keys.add(spec["topic_key"])
        history.append(entry)

    # Save updated history
    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n✅ All 5 daily videos processed successfully! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()
