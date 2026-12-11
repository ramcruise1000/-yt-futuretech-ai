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
from pathlib import Path
from typing import Any

import imageio
import numpy as np
import requests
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

URL_PREFIX = "https://" + "www.googleapis.com" + "/auth/youtube.upload"
YOUTUBE_UPLOAD_SCOPE = URL_PREFIX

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
    subtext: str = Field(description="Concise supporting takeaway narration, 30-40 words")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    title: str = Field(description="YouTube video title ending with ' | FutureTech AI Pulse', under 95 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    spoken_script: str = Field(description="Comprehensive 3.5-minute spoken narration script (~420-480 words)")
    beats: list[VideoBeat] = Field(min_length=10, max_length=12)

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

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
                f = ImageFont.truetype(path, size=size)
                _FONT_CACHE[key] = f
                return f
            except Exception:
                pass
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f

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
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers | FutureTech AI Pulse",
            "How splitting documents mid-rule hurts retrieval accuracy and how teams fix chunk boundaries.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or rule mid-sentence strips away critical context before the model ever sees it. Test chunk boundaries on real questions, inspect retrieved passages, and require source citations. Follow FutureTech AI Pulse for practical AI engineering breakdowns.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool | FutureTech AI Pulse",
            "Practical checks for reliability, usage limits, and data handling when evaluating new AI tools.",
            "New AI releases arrive every week with polished demos. Before relying on a tool in your workflow, test it on messy real inputs, check rate limits and pricing tiers, and review data retention settings. Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse for grounded updates.",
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
            "How Embeddings Power Semantic Search | FutureTech AI Pulse",
            "A clear breakdown of how vector embeddings represent meaning for search and retrieval.",
            "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic similarity. Instead of matching only exact keywords, vector search can connect related concepts across different wording. Pair semantic search with relevance checks for dependable results. More explainers on FutureTech AI Pulse.",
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
            "Why Context Engineering Shapes AI Output | FutureTech AI Pulse",
            "Why providing clean instructions, relevant facts, and clear constraints outperforms prompt tricks.",
            "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, reference facts, and constraints available during generation. Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed only relevant context. Follow FutureTech AI Pulse for practical workflows.",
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
            "4 Steps Before Automating AI Workflows | FutureTech AI Pulse",
            "How to validate manual steps, quality criteria, human review, and fallbacks before automating with AI.",
            "Automating a task with AI works best after the underlying process is clear and predictable. Define what a valid output looks like, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. Start small and measure real accuracy. Subscribe to FutureTech AI Pulse.",
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set clear standards for valid outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes actions and outputs."),
                ("BUILD A FALLBACK", "Plan for outages or low-confidence results."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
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
        "long_title": title,
        "short_title": f"{title[:55]} #Shorts | FutureTech AI Pulse",
        "summary_description": desc,
        "spoken_script": script,
        "long_script": script,
        "short_script": script[:180],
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
        f"You are creating a comprehensive 3.5-minute long-form educational video and a paired Short for YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- Spoken script MUST be a comprehensive, long-form educational breakdown taking 3.0 to 3.8 minutes to read aloud (~420-480 words total).\n"
        "- Provide 10 to 12 detailed visual beats (each beat covering 35-45 words of subtext narration).\n"
        "- Title MUST end with ' | FutureTech AI Pulse'."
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
                    temperature=0.7,
                ),
            )
            parsed = GeneratedVideoSpec.model_validate_json(response.text or "{}")
            data = parsed.model_dump()
            data["format_key"] = fmt["key"]
            data["format_name"] = fmt["name"]
            data["accent"] = fmt["accent"]
            data["long_title"] = data.get("title", "")
            data["short_title"] = f"{data.get('title', '')[:55]} #Shorts | FutureTech AI Pulse"
            data["long_script"] = data.get("spoken_script", "")
            data["short_script"] = data.get("spoken_script", "")[:200]
            return data
        except Exception:
            pass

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
        except Exception:
            pass

    # Fallback to gTTS
    try:
        tts = gTTS(text=script_text.strip(), lang=lang, slow=False)
        tts.save(str(audio_path))
    except Exception:
        pass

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
        if audio_path.exists():
            return max(5.0, float(audio_path.stat().st_size) / 4000.0)
    except Exception:
        pass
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
    is_short: bool = False,
) -> Image.Image:
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    if is_short:
        title_font = load_font(48, bold=True)
        body_font = load_font(32, bold=False)
        tag_font = load_font(24, bold=True)
        small_font = load_font(20, bold=False)

        draw.rounded_rectangle([50, 100, width - 50, 180], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((70, 124), f"FUTURETECH AI  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 70 - (s_bbox[2] - s_bbox[0]), 124), step_label, fill=accent_hex, font=tag_font)

        card_top = 320
        card_bottom = height - 380
        draw.rounded_rectangle([50, card_top, width - 50, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([90, card_top + 50, 180, card_top + 62], fill=accent_hex)

        y = card_top + 90
        for line in wrap_text(draw, headline, title_font, width - 180):
            draw.text((90, y), line, fill="#FFFFFF", font=title_font)
            y += 60

        y += 25
        for line in wrap_text(draw, subtext, body_font, width - 180):
            draw.text((90, y), line, fill="#CBD5E1", font=body_font)
            y += 42

        bar_x0, bar_x1 = 90, width - 90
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
            draw.text((50, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 26
    else:
        title_font = load_font(52, bold=True)
        body_font = load_font(34, bold=False)
        tag_font = load_font(24, bold=True)
        small_font = load_font(20, bold=False)

        draw.rounded_rectangle([100, 80, width - 100, 150], radius=16, fill=card_bg, outline=accent_hex, width=3)
        draw.text((130, 102), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
        step_label = f"{step_num}/{total_steps}"
        s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
        draw.text((width - 130 - (s_bbox[2] - s_bbox[0]), 102), step_label, fill=accent_hex, font=tag_font)

        card_top = 220
        card_bottom = height - 200
        draw.rounded_rectangle([100, card_top, width - 100, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
        draw.rectangle([150, card_top + 45, 250, card_top + 57], fill=accent_hex)

        y = card_top + 80
        for line in wrap_text(draw, headline, title_font, width - 300):
            draw.text((150, y), line, fill="#FFFFFF", font=title_font)
            y += 62

        y += 25
        for line in wrap_text(draw, subtext, body_font, width - 300):
            draw.text((150, y), line, fill="#CBD5E1", font=body_font)
            y += 44

        bar_x0, bar_x1 = 150, width - 150
        bar_y = card_bottom - 50
        draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
        clamped = max(0.05, min(1.0, progress))
        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
            radius=6,
            fill=accent_hex,
        )

        d_y = height - 140
        for line in wrap_text(draw, disclosure, small_font, width - 200):
            draw.text((100, d_y), line, fill="#94A3B8", font=small_font)
            d_y += 24

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8, macro_block_size=None)
    try:
        for b_idx, beat in enumerate(beats):
            sampled_frames = []
            steps = 5
            for s in range(steps):
                prog = (s + 1) / steps
                f_img = render_frame(
                    width=width,
                    height=height,
                    format_name=spec["format_name"],
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec["accent"],
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short,
                )
                sampled_frames.append(np.array(f_img.convert("RGB")))

            for f_idx in range(frames_per_beat):
                s_idx = min(steps - 1, int((f_idx / frames_per_beat) * steps))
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

def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    clean_visual = sanitize_text(visual_prompt) or "futuristic AI brain cybernetic neon dark 8k"
    seed = random.randint(10000, 999999)

    base_img = None
    try:
        encoded_prompt = urllib.parse.quote(f"{clean_visual}, vibrant cyberpunk lighting 3d render cinematic quality 8k")
        img_url = f"https://" + "image.pollinations.ai/prompt/" + f"{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
        res = requests.get(img_url, timeout=6)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))

    draw = ImageDraw.Draw(base_img)
    badge_font = load_font(36 if is_short else 40, bold=True)
    title_font = load_font(52 if is_short else 60, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    draw.rectangle([(40, 40), (width - 40, 130)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
    draw.text((70, 62), f"HOT: {clean_badge}", fill=(255, 255, 255), font=badge_font)

    words = clean_title.split()
    lines, current_line = [], []
    for word in words:
        current_line.append(word)
        if len(" ".join(current_line)) > 18:
            lines.append(" ".join(current_line[:-1]))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))

    y_off = 180
    for idx, line in enumerate(lines[:5]):
        safe_line = sanitize_text(line)
        for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
            draw.text((70+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
        text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
        draw.text((70, y_off), safe_line, fill=text_color, font=title_font)
        y_off += 75

    base_img = base_img.convert("RGB")
    base_img.save(output_file)
    return output_file

def get_youtube_client() -> Any | None:
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")
    
    if client_id and client_secret and refresh_token:
        try:
            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://" + "oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=[YOUTUBE_UPLOAD_SCOPE],
            )
            return build("youtube", "v3", credentials=creds)
        except Exception:
            return None
    return None

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, is_short: bool = False, thumbnail_path: Path | None = None) -> str:
    eleven_url = "https://" + "try.elevenlabs.io" + "/5xzncktwaquj"
    vidiq_url = "https://" + "vidiq.com" + "/FuturetechAI"
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        f"🎙️ ElevenLabs Free AI Voice Synthesizer: {eleven_url}\n"
        f"📈 VidIQ Free YouTube Growth & Keyword Tool: {vidiq_url}\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."

    tags = ["FutureTech AI Pulse", "AI", "Shorts", "Tech", "Artificial Intelligence"] if is_short else ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Masterclass", "Machine Learning"]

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
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            ).execute()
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
                print(f"   [Slot {idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------
        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
        # -------------------------------------------------------------
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9 Widescreen, 3.5+ Mins) ---")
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
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://" + f"youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # -------------------------------------------------------------
        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        # -------------------------------------------------------------
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, ~50s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_script_text = spec.get("short_script", spec.get("spoken_script", ""))[:220]
        short_title_text = spec.get("short_title", f"{long_title_text[:55]} #Shorts | FutureTech AI Pulse")
        short_audio_path = short_dir / "voiceover.mp3"
        generate_voiceover_mp3(short_script_text, short_audio_path, slot_index=idx)
        raw_short_duration = get_audio_duration_seconds(short_audio_path)
        short_duration = min(58.0, raw_short_duration)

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
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://" + f"youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec["topic_key"],
            "long_title": long_title_text,
            "short_title": short_title_text,
            "format_key": fmt["key"],
            "long_youtube_id": long_video_id,
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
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
