# archive_path: generate_daily_video.py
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

# Set global socket timeout to prevent indefinite hangs in CI/CD runners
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
    asyncio = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from googleapiclient.errors import HttpError
except ImportError:
    Credentials = None
    Request = None
    build = None
    MediaFileUpload = None
    HttpError = Exception

try:
    from googleapiclient.errors import ResumableUploadError
except ImportError:
    ResumableUploadError = Exception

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
    long_title: str = Field(description="Catchy long YouTube title ending with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="Catchy short YouTube title ending with '#Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="3-4 sentence comprehensive educational video description")
    long_script: str = Field(description="3.5 to 4.0 minute spoken narration script (~420-500 words), highly detailed and practical")
    short_script: str = Field(description="45-58 second spoken narration script (~110-130 words), snappy viral hook")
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
    font = None
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size=size)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font

def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", str(text), flags=re.IGNORECASE)
    clean = "".join(c for c in clean if 32 <= ord(c) <= 126 or c in "\n\t")
    clean = re.sub(r"\s+", " ", clean).strip()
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

def build_viral_tags(title: str, is_short: bool = False) -> list[str]:
    base_tags = [
        "FutureTech AI Pulse",
        "Artificial Intelligence",
        "AI News",
        "Machine Learning",
        "Tech Explainer",
        "AI Architecture",
        "Software Engineering",
        "AI Tools",
        "LLM",
    ]
    if is_short:
        base_tags.extend(["Shorts", "YouTube Shorts", "AIShorts", "TechShorts"])
    else:
        base_tags.extend(["Masterclass", "AI Tutorial", "Deep Dive", "Tech News"])
    
    words = re.findall(r"\b[A-Z][a-z0-9]+\b", title)
    for w in words:
        if len(w) > 3 and w not in base_tags and len(base_tags) < 20:
            base_tags.append(w)
    return base_tags[:20]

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
            "Retrieval-Augmented Generation relies heavily on clean text chunking. When documents are split mid-sentence or mid-rule, critical context is stripped before the LLM processes the query. In this breakdown, we examine chunk boundary strategies, semantic overlap, and citation verification for production RAG systems.",
            "Welcome to FutureTech AI Pulse. Today we analyze Retrieval-Augmented Generation systems and why document chunking is the single most critical factor determining output accuracy. When building RAG pipelines, developers often default to fixed-size character splitting. However, splitting a legal clause, policy document, or code block mid-sentence destroys semantic continuity. When the vector retriever fetches a fragment missing its governing clause, the downstream model hallucinates or fails to abstain. To build resilient RAG systems, engineering teams must implement sentence-aware chunking, structural boundary detection, and mandatory source citations. Subscribe to FutureTech AI Pulse for practical AI engineering masterclasses.",
            "Bad chunking is the number one reason RAG systems fail. Splitting documents mid-rule strips context before the LLM ever sees it. Always inspect retrieved chunks, use semantic boundaries, and require source citations. Subscribe to FutureTech AI Pulse for daily AI takeaways.",
            [
                ("RETRIEVAL SETS THE CEILING", "LLMs cannot answer what retrieval misses."),
                ("DONT SPLIT MID-RULE", "Fixed character cuts strip critical context."),
                ("SENTENCE-AWARE BOUNDARIES", "Preserve clauses and complete thoughts."),
                ("SEMANTIC OVERLAP STRATEGY", "Add 10-15% overlap between adjacent chunks."),
                ("VECTOR DISTANCE METRICS", "Cosine and Euclidean metrics rank relevance."),
                ("INSPECT PROMPT INPUTS", "Log the exact retrieved passages entering LLMs."),
                ("ENFORCE CITATION RULES", "Require model to cite exact chunk IDs."),
                ("EVALUATE RETRIEVAL RECALL", "Benchmark hit rate on domain queries."),
                ("FILTER LOW-SCORE MATCHES", "Abstain when similarity score drops."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
            [
                ("BAD CHUNKING BREAKS RAG", "Context is stripped mid-sentence."),
                ("FIXED CUTS DESTROY MEANING", "Use sentence-aware boundaries."),
                ("INSPECT RETRIEVED CONTEXT", "Verify what enters the prompt."),
                ("ENFORCE CITATIONS", "Cite sources or abstain."),
                ("@FUTURETECHAI PULSE", "Daily practical AI updates."),
            ],
        ),
        (
            "ai_evaluations_and_benchmarks",
            "3 Verification Checks Before Deploying AI (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Deploying AI #Shorts | FutureTech AI Pulse",
            "Evaluating AI tools requires rigorous verification beyond polished vendor marketing. Learn how engineering teams benchmark latency, rate limits, edge-case failure modes, and data retention policies before pushing AI agents to production workflows.",
            "Evaluating new AI models and developer tools requires a structured verification process. Standard benchmark scores rarely reflect real-world performance on messy enterprise data. Before deploying any AI pipeline, engineering teams must test models against real edge cases, measure latency under concurrent load, and inspect data privacy terms. Unverified AI integrations lead to unexpected API costs and silent failure traps. Follow FutureTech AI Pulse for battle-tested AI evaluation frameworks.",
            "Never deploy AI tools based on demo hype alone. Always run 3 checks: latency under load, real edge-case accuracy, and data retention settings. Careful testing prevents costly production traps. Subscribe to FutureTech AI Pulse for more.",
            [
                ("BEYOND DEMO MARKETING", "Benchmark tools on messy domain inputs."),
                ("CHECK 1: LATENCY UNDER LOAD", "Measure p95 latency under real traffic."),
                ("CHECK 2: EDGE-CASE ACCURACY", "Test noisy, malformed, and out-of-distribution inputs."),
                ("CHECK 3: DATA PRIVACY TERMS", "Verify whether API inputs train public models."),
                ("COST & RATE LIMIT SCALING", "Calculate token pricing at peak usage."),
                ("FALLBACK & TIMEOUT GUARDS", "Implement retry circuits when APIs fail."),
                ("HUMAN-IN-THE-LOOP CHECKS", "Keep human oversight on high-stakes actions."),
                ("LOG & AUDIT ALL PROMPTS", "Store inputs and outputs for error tracing."),
                ("CONTINUOUS EVALUATION", "Re-test accuracy after model updates."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
            [
                ("BEYOND DEMO HYPE", "Test tools on real edge cases."),
                ("1. LATENCY & LOAD", "Measure p95 speed under traffic."),
                ("2. EDGE-CASE TESTS", "Evaluate noisy real-world inputs."),
                ("3. DATA PRIVACY", "Check retention and training rules."),
                ("@FUTURETECHAI PULSE", "Practical AI frameworks daily."),
            ],
        ),
    ]
    t = base_topics[slot_index % len(base_topics)]
    topic_key, long_t, short_t, desc, long_sc, short_sc, raw_long_b, raw_short_b = t
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": long_t,
        "short_title": short_t,
        "summary_description": desc,
        "long_script": long_sc,
        "short_script": short_sc,
        "long_beats": [{"headline": h, "subtext": s} for h, s in raw_long_b],
        "short_beats": [{"headline": h, "subtext": s} for h, s in raw_short_b],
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
        f"You are creating a comprehensive dual video package for YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- long_title MUST end with '(Full Masterclass) | FutureTech AI Pulse', under 95 chars.\n"
        "- short_title MUST end with '#Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- long_script MUST be a 3.5 to 4.0 minute detailed narration script (~420-500 words).\n"
        "- short_script MUST be a 45-58 second snappy narration script (~110-130 words).\n"
        "- long_beats MUST contain 8 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 7 concise visual beats.\n"
        "- Tone: Calm, accurate, non-hype, practical AI engineering focus."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
    for g_model in gemini_models:
        for attempt in range(2):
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
                print(f"   [Slot {slot_index + 1}] Gemini '{g_model}' attempt {attempt + 1} note: {e}")
                time.sleep(2)

    raise RuntimeError("All Gemini model API candidate attempts failed.")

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

    if edge_tts and asyncio:
        try:
            async def run_edge():
                communicate = edge_tts.Communicate(speech_text, voice, rate="+2%", pitch="-1Hz")
                await communicate.save(str(audio_path))
            asyncio.run(run_edge())
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Edge TTS note ({voice}): {e}. Trying gTTS fallback...")

    if gTTS is not None:
        try:
            tts = gTTS(text=script_text.strip(), lang=lang, slow=False)
            tts.save(str(audio_path))
            if audio_path.exists() and audio_path.stat().st_size > 500:
                return
        except Exception as e:
            print(f"   ⚠️ gTTS note: {e}")

    print(f"   ⚠️ Creating synthetic audio track at {audio_path}")
    words_count = len(script_text.split())
    approx_duration = max(15.0, float(words_count) * 0.45)
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        cmd = [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-t", str(approx_duration), "-q:a", "9", "-acodec", "libmp3lame", str(audio_path)
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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

    return 45.0

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool,
    output_file: str,
) -> None:
    width, height = (1080, 1920) if is_short else (1280, 720)
    bg_color = (11, 15, 25)
    card_bg = (23, 32, 51)
    accent = "#FACC15" if is_short else "#38BDF8"
    
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)
    
    border_w = 12 if is_short else 10
    draw.rectangle([0, 0, width, height], outline=accent, width=border_w)
    
    title_font = load_font(48 if is_short else 44, bold=True)
    badge_font = load_font(24 if is_short else 22, bold=True)
    sub_font = load_font(22 if is_short else 20, bold=False)
    
    draw.rounded_rectangle([40, 50, width - 40, 110], radius=12, fill=card_bg, outline=accent, width=2)
    draw.text((60, 68), badge_text.upper(), fill=accent, font=badge_font)
    
    y = 160 if is_short else 150
    clean_title = sanitize_text(title_text).upper()
    lines = wrap_text(draw, clean_title, title_font, width - 100)
    for line in lines[:5]:
        draw.text((52, y + 2), line, fill="#000000", font=title_font)
        draw.text((50, y), line, fill="#FFFFFF", font=title_font)
        y += 62 if is_short else 54
        
    y += 20
    draw.text((50, y), "FUTURETECH AI PULSE", fill="#94A3B8", font=sub_font)
    img.save(output_file, quality=90)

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

    title_font = load_font(52 if is_short else 44, bold=True)
    body_font = load_font(34 if is_short else 28, bold=False)
    tag_font = load_font(24 if is_short else 20, bold=True)
    small_font = load_font(20 if is_short else 16, bold=False)

    margin = 60 if is_short else 80
    draw.rounded_rectangle([margin, 60, width - margin, 130], radius=16, fill=card_bg, outline=accent_hex, width=3)
    header_title = f"FUTURETECH AI PULSE  •  {format_name.upper()}"
    draw.text((margin + 30, 80), header_title, fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - margin - 30 - (s_bbox[2] - s_bbox[0]), 80), step_label, fill=accent_hex, font=tag_font)

    card_top = 220 if is_short else 180
    card_bottom = height - (300 if is_short else 140)
    draw.rounded_rectangle([margin, card_top, width - margin, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=3)
    draw.rectangle([margin + 40, card_top + 40, margin + 140, card_top + 52], fill=accent_hex)

    y = card_top + 80
    for line in wrap_text(draw, headline, title_font, width - (margin * 2 + 80)):
        draw.text((margin + 40, y), line, fill="#FFFFFF", font=title_font)
        y += 64 if is_short else 54

    y += 25
    for line in wrap_text(draw, subtext, body_font, width - (margin * 2 + 80)):
        draw.text((margin + 40, y), line, fill="#CBD5E1", font=body_font)
        y += 42 if is_short else 36

    bar_x0, bar_x1 = margin + 40, width - margin - 40
    bar_y = card_bottom - 50
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    d_y = height - (200 if is_short else 90)
    for line in wrap_text(draw, disclosure, small_font, width - margin * 2):
        draw.text((margin, d_y), line, fill="#94A3B8", font=small_font)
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
    
    beats_key = "short_beats" if is_short else "long_beats"
    beats = spec.get(beats_key) or spec.get("beats") or []
    if not beats:
        beats = [{"headline": "AI ENGINEERING DISCOVERY", "subtext": "Practical frameworks for builders."}]
        
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=7)
    try:
        for b_idx, beat in enumerate(beats):
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI PULSE"),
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
        print(f"⚠️ FFmpeg missing; copying silent video to {final_mp4_path}")
        shutil.copy(silent_video_path, final_mp4_path)
        return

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
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def get_youtube_client() -> Any | None:
    if Credentials is None or build is None:
        print("⚠️ Google API client libraries not installed.")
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
    privacy_status: str,
    is_short: bool = False,
    thumbnail_path: Path | None = None,
) -> str:
    affiliate_footer = (
        "\n\n🎁 RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ YouTube Growth Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE DISCLOSURE:\n"
        "Some links above are affiliate links. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 Synthetic narration and visual graphics used for educational explanation."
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
    
    if MediaFileUpload is None:
        raise RuntimeError("MediaFileUpload is not available.")
        
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")

    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"   🖼️ Uploading custom thumbnail for video {video_id}...")
            thumb_media = MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
        except Exception as t_err:
            print(f"   ⚠️ Thumbnail upload note: {t_err}")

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
                print(f"   [Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN, 3.5+ MINS)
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
                    description=spec.get("summary_description", ""),
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except (ResumableUploadError, HttpError) as exc:
                if "429" in str(exc) or "quotaExceeded" in str(exc):
                    print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube Daily Upload Quota Exceeded (429). Preserving video file.")
                else:
                    print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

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
                    description=f"{spec.get('summary_description', '')}\n\n#Shorts #AINews #Tech #FutureTech",
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except (ResumableUploadError, HttpError) as exc:
                if "429" in str(exc) or "quotaExceeded" in str(exc):
                    print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube Daily Upload Quota Exceeded (429). Preserving video file.")
                else:
                    print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")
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