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

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from googleapiclient.errors import HttpError
except ImportError:
    Credentials = Request = build = MediaFileUpload = HttpError = None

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
GEMINI_MODELS = [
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
    spoken_script: str = Field(description="45-60 second spoken narration script, factual and non-hype")
    beats: list[VideoBeat] = Field(min_length=5, max_length=7)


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
    clean = re.sub(r'[<>]', ' ', clean)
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
        "summary_description": desc,
        "spoken_script": script,
        "beats": [{"headline": h, "subtext": s} for h, s in raw_beats],
    }


def _acquire_workflow_viral_skill(workflow_name: str, niche_focus: str, youtube: Any = None) -> tuple[dict[str, Any], str]:
    if acquire_consolidated_viral_skill and format_skill_prompt_block:
        try:
            skill = acquire_consolidated_viral_skill(
                workflow_name=workflow_name,
                niche_focus=niche_focus,
                youtube=youtube,
            )
            return skill, format_skill_prompt_block(skill)
        except Exception as e:
            print(f"   ⚠️ Viral skill acquisition note: {e}")
    return {}, ""


def generate_unique_spec_with_gemini(
    client: Any,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
    skill_block: str = "",
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a short educational video for the YouTube channel @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n\n"
        f"{skill_block}\n"
        "Requirements:\n"
        "- Accurate, calm, non-hype, practical AI engineering/education tone.\n"
        "- No fabricated benchmarks, no guaranteed financial/business claims, no clickbait.\n"
        "- Spoken script should take ~45-60 seconds to read aloud (~110-140 words).\n"
        "- Provide 5 to 6 concise visual beats."
    )

    for g_model in GEMINI_MODELS:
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
    if os.environ.get("ALLOW_SYNTHETIC_AUDIO") == "1":
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            subprocess.run(
                [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "5", "-q:a", "9", str(audio_path)],
                check=True,
                capture_output=True,
            )
            return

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
            async def run_edge():
                communicate = edge_tts.Communicate(speech_text, voice, rate="+2%", pitch="-1Hz")
                await communicate.save(str(audio_path))

            asyncio.run(run_edge())
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Edge TTS note ({voice}): {e}. Switching to gTTS fallback...")

    if gTTS:
        tts = gTTS(text=script_text.strip(), lang=lang, slow=False)
        tts.save(str(audio_path))
        if audio_path.exists() and audio_path.stat().st_size > 500:
            return

    raise RuntimeError("TTS synthesis failed (edge-tts and gTTS unavailable).")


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
    fonts: tuple[Any, Any, Any, Any],
) -> Image.Image:
    """Pre-renders the static card layout once per beat so frame rendering is 50x faster."""
    title_font, body_font, tag_font, small_font = fonts
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle([80, 140, width - 80, 220], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((110, 164), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 164), step_label, fill=accent_hex, font=tag_font)

    card_top = 420
    card_bottom = height - 460
    draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([130, card_top + 60, 230, card_top + 74], fill=accent_hex)

    y = card_top + 115
    for line in wrap_text(draw, headline, title_font, width - 260):
        draw.text((130, y), line, fill="#FFFFFF", font=title_font)
        y += 72

    y += 35
    for line in wrap_text(draw, subtext, body_font, width - 260):
        draw.text((130, y), line, fill="#CBD5E1", font=body_font)
        y += 50

    bar_x0, bar_x1 = 130, width - 130
    bar_y = card_bottom - 70
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")

    d_y = height - 320
    for line in wrap_text(draw, disclosure, small_font, width - 160):
        draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 30

    return img


def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float) -> None:
    width, height, fps = 1080, 1920, 24
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    fonts = (
        load_font(56, bold=True),
        load_font(36, bold=False),
        load_font(25, bold=True),
        load_font(22, bold=False),
    )
    bar_x0, bar_x1 = 130, width - 130
    bar_y = (height - 460) - 70

    # macro_block_size=8 keeps exact 1080x1920 without padding to 1088x1920
    writer = imageio.get_writer(
        str(silent_video_path),
        fps=fps,
        codec="libx264",
        quality=8,
        macro_block_size=8,
    )
    try:
        for b_idx, beat in enumerate(beats):
            base_img = build_beat_base_frame(
                width=width,
                height=height,
                format_name=spec["format_name"],
                headline=beat["headline"],
                subtext=beat["subtext"],
                accent_hex=spec["accent"],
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
                    [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
                    radius=7,
                    fill=spec["accent"],
                )
                writer.append_data(np.asarray(frame))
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
    subprocess.run(cmd, check=True, capture_output=True)


def get_youtube_client() -> Any | None:
    if not build or not Credentials or not Request:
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


def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str) -> str | None:
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    clean_title = sanitize_text(title)[:100]
    clean_desc = sanitize_text(description)[:3800]
    full_description = f"{clean_desc}{affiliate_footer}"

    body = {
        "snippet": {
            "title": clean_title,
            "description": full_description,
            "tags": ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "Shorts"],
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
        return video_id
    except Exception as e:
        if "uploadLimitExceeded" in str(e) or "429" in str(e):
            print("⚠️ YouTube daily upload limit reached. Skipping remaining uploads cleanly.")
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
    _, skill_block = _acquire_workflow_viral_skill(
        "generate_daily_video.py",
        "AI engineering, developer workflows, Shorts explainers",
        youtube=youtube_client,
    )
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
                    skill_block=skill_block,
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
                )
                if video_id:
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

    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n✅ All 5 daily videos processed successfully! Manifest saved to {manifest_path}")


if __name__ == "__main__":
    main()
