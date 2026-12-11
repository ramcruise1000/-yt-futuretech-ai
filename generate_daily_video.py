import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.parse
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
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from gtts import gTTS

YOUTUBE_UPLOAD_SCOPE = "https://" + "www.googleapis.com/auth/youtube.upload"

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
    long_title: str = Field(description="YouTube video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube Short title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="3-4 sentence educational description of the video topic with keywords")
    long_script: str = Field(description="3.5-minute spoken narration script (~420-500 words) for long video")
    short_script: str = Field(description="50-second spoken narration script (~110-130 words) for short video")
    long_beats: list[VideoBeat] = Field(min_length=8, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=7)

_FONT_CACHE: dict[tuple[int, bool], Any] = {}

def load_font(size: int, bold: bool = False) -> Any:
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
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def wrap_text(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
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

def build_viral_tags(title_text: str, is_short: bool = False) -> list[str]:
    base_tags = [
        "FutureTech AI Pulse",
        "Artificial Intelligence",
        "AI",
        "Machine Learning",
        "Tech Explainer",
        "AI Engineering",
        "Software Development",
    ]
    if is_short:
        base_tags.extend(["Shorts", "AINews", "TechShorts", "ViralTech"])
    else:
        base_tags.extend(["Masterclass", "AITutorial", "DeepDive", "ComputerScience"])
    
    clean_title = re.sub(r'[^a-zA-Z0-9\s]', ' ', title_text)
    keywords = [w for w in clean_title.split() if len(w) > 3 and w.lower() not in {"futuretech", "pulse", "masterclass", "shorts"}]
    for kw in keywords[:5]:
        if kw not in base_tags:
            base_tags.append(kw)
    return base_tags[:15]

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
            "Retrieval-Augmented Generation depends fundamentally on high-quality text chunking. Splitting documents mid-sentence or mid-rule strips away essential context before the LLM ever processes the input. In this masterclass, we explore chunk boundary strategies, overlap tuning, and source-grounded retrieval evaluation.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or rule mid-sentence strips away critical context before the model ever sees it. Test chunk boundaries on real questions, inspect retrieved passages, and require source citations. Follow FutureTech AI Pulse for practical AI engineering breakdowns.",
            "Bad chunking breaks RAG accuracy by splitting rules mid-sentence. Test boundaries on real questions and enforce source citations!",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops critical context."),
                ("RETRIEVAL SETS THE CEILING", "Bad chunks limit even strong models."),
                ("INSPECT SOURCE PASSAGES", "Verify what context enters the prompt."),
                ("ENFORCE GROUNDED ANSWERS", "Cite sources or abstain when missing."),
                ("OVERLAP TUNING STRATEGY", "Add 10-15% sentence overlap across chunks."),
                ("SEMANTIC BOUNDARY SPLITTING", "Parse by paragraphs and heading structures."),
                ("VECTOR SIMILARITY DISTANCE", "Compare cosine similarity scores carefully."),
                ("FILTER LOW CONFIDENCE PASSAGES", "Discard weak matches before LLM generation."),
                ("SYSTEMATIC EVALUATION BENCHMARKS", "Test retrieval recall on real query logs."),
                ("@FUTURETECHAI PULSE", "Practical AI systems without the hype."),
            ],
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-rule drops context."),
                ("RETRIEVAL CEILING", "Bad chunks cap model accuracy."),
                ("INSPECT PASSAGES", "Verify text before sending to LLM."),
                ("GROUNDED ANSWERS", "Enforce strict source citations."),
                ("@FUTURETECHAI PULSE", "Practical AI without hype."),
            ]
        ),
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Tool (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting New AI Tools #Shorts | FutureTech AI Pulse",
            "New AI tools and foundation models launch daily with polished marketing demos. Before integrating a tool into production workflows, engineering teams must evaluate real-world reliability, rate limit economics, and data retention policies. This lesson outlines a bulletproof 3-step evaluation checklist.",
            "New AI releases arrive every week with polished demos. Before relying on a tool in your workflow, test it on messy real inputs, check rate limits and pricing tiers, and review data retention settings. Careful testing prevents costly rework later. Subscribe to FutureTech AI Pulse for grounded updates.",
            "Don't adopt AI tools based on polished demos alone! Test messy inputs, verify rate limits, and inspect data retention settings first.",
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on your real edge cases."),
                ("1. RELIABILITY & LATENCY", "Measure speed and accuracy on tough inputs."),
                ("2. LIMITS & PRICING", "Check rate caps and scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy and training settings first."),
                ("MEASURE EDGE CASE ACCURACY", "Expose models to malformed and tricky inputs."),
                ("EVALUATE REASONING SPEED", "Monitor P95 latency under high concurrency."),
                ("INSPECT RETENTION POLICIES", "Ensure prompt logs are not used for training."),
                ("CALCULATE TOKEN SCALING COSTS", "Project API expenses at 10x volume."),
                ("ESTABLISH FALLBACK ROUTES", "Maintain secondary LLM providers for uptime."),
                ("@FUTURETECHAI PULSE", "Measured AI adoption for builders."),
            ],
            [
                ("BEYOND DEMO HIGHLIGHTS", "Test tools on real edge cases."),
                ("1. RELIABILITY & SPEED", "Measure P95 latency under load."),
                ("2. LIMITS & PRICING", "Check token scaling costs early."),
                ("3. DATA RETENTION", "Confirm privacy settings first."),
                ("@FUTURETECHAI PULSE", "Measured AI for builders."),
            ]
        ),
        (
            "embeddings_semantic_search_basics",
            "How Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "Vector embeddings convert text, code, and images into multi-dimensional numerical vectors. This enables search engines to match concepts by underlying semantic meaning rather than exact keyword strings. In this masterclass, we break down vector space representation and cosine similarity.",
            "Embeddings convert text, code, or media into numerical vectors so systems can compare semantic similarity. Instead of matching only exact keywords, vector search can connect related concepts across different wording. Pair semantic search with relevance checks for dependable results. More explainers on FutureTech AI Pulse.",
            "Embeddings convert text into mathematical vectors so AI can match true meaning instead of exact keywords. Here is how vector search works!",
            [
                ("MEANING AS VECTORS", "Numbers that capture semantic similarity."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing, not exact words."),
                ("DISTANCE = SIMILARITY", "Related items sit nearer in vector space."),
                ("HIGH DIMENSIONAL SPACE", "Models map text across hundreds of dimensions."),
                ("COSINE SIMILARITY MATH", "Calculate vector angles to measure relevance."),
                ("HYBRID SEARCH ARCHITECTURE", "Combine BM25 keyword search with vector search."),
                ("RE-RANKING PASSAGES", "Use cross-encoders to re-score top matches."),
                ("VECTOR DB INDEXING", "HNSW graphs enable millisecond ANN search."),
                ("PAIR WITH RELEVANCE CHECKS", "Filter weak matches before answering."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made practical."),
            ],
            [
                ("MEANING AS VECTORS", "Numbers that capture meaning."),
                ("CONCEPTS OVER KEYWORDS", "Match related phrasing."),
                ("COSINE SIMILARITY", "Angles measure semantic distance."),
                ("HYBRID SEARCH", "Combine keyword & vector search."),
                ("@FUTURETECHAI PULSE", "Core AI concepts made simple."),
            ]
        ),
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Output (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Output #Shorts | FutureTech AI Pulse",
            "High-performing AI systems rely on rigorous context engineering—curating the exact system instructions, reference facts, and output constraints fed into the model prompt window. Learn how cutting context clutter and structuring reference data dramatically reduces hallucinations.",
            "Consistent AI behavior depends heavily on context engineering—shaping the exact instructions, reference facts, and constraints available during generation. Vague prompts and cluttered history degrade accuracy. Keep system instructions explicit and feed only relevant context. Follow FutureTech AI Pulse for practical workflows.",
            "Stop relying on prompt tricks! Context engineering—clean instructions, relevant facts, and strict constraints—is what actually drives AI accuracy.",
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history and noise."),
                ("STATE CLEAR CONSTRAINTS", "Define output rules and boundaries early."),
                ("STRUCTURE REFERENCE DATA", "Format facts in clean markdown tables or JSON."),
                ("EXPLICIT SYSTEM RULES", "Tell models what NOT to do explicitly."),
                ("FEW-SHOT EXAMPLES", "Provide 2-3 golden input-output pairs."),
                ("PROMPT SLIDING WINDOWS", "Truncate old conversation history systematically."),
                ("CITATIONS AND GROUNDING", "Require models to cite provided facts."),
                ("ITERATE WITH TEST SUITES", "Refine prompts using real test evaluation sets."),
                ("@FUTURETECHAI PULSE", "Clearer AI workflows every day."),
            ],
            [
                ("CONTEXT SHAPES OUTPUTS", "What the model sees matters most."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history."),
                ("STATE CONSTRAINTS", "Define clear output boundaries."),
                ("PROVIDE EXAMPLES", "Use 2-3 golden input-output pairs."),
                ("@FUTURETECHAI PULSE", "Practical AI workflows."),
            ]
        ),
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "Automating software tasks with autonomous AI agents requires careful architectural safety. Before handing off production tasks to AI agents, teams must standardize manual processes, establish strict quality criteria, maintain human-in-the-loop review, and build automated fallbacks.",
            "Automating a task with AI works best after the underlying process is clear and predictable. Define what a valid output looks like, keep human checkpoints on high-stakes actions, and maintain a fallback when tools fail. Start small and measure real accuracy. Subscribe to FutureTech AI Pulse.",
            "Before automating workflows with AI agents: standardize manual steps, define valid outputs, keep human checkpoints, and build fallbacks!",
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps before adding AI."),
                ("DEFINE QUALITY CRITERIA", "Set clear standards for valid outputs."),
                ("KEEP HUMAN CHECKPOINTS", "Review high-stakes actions and outputs."),
                ("BUILD A FALLBACK ROUTE", "Plan for tool outages or low confidence."),
                ("MEASURE ACCURACY BASELINES", "Track human vs AI accuracy systematically."),
                ("SANDBOX EXECUTION", "Run agentic code in isolated environments."),
                ("LOG ALL AGENT DECISIONS", "Record tool calls for complete audit trails."),
                ("START WITH ASSISTIVE AI", "Keep AI in copilot mode before full autonomy."),
                ("INCREMENTAL DEPLOYMENT", "Roll out automation to 5% of traffic first."),
                ("@FUTURETECHAI PULSE", "Steady, reliable AI automation."),
            ],
            [
                ("AUTOMATE CLEAR PROCESSES", "Standardize manual steps first."),
                ("DEFINE QUALITY CRITERIA", "Set standards for valid outputs."),
                ("HUMAN CHECKPOINTS", "Review high-stakes actions."),
                ("BUILD A FALLBACK", "Plan for tool outages."),
                ("@FUTURETECHAI PULSE", "Reliable AI automation."),
            ]
        ),
    ]
    
    idx = slot_index % len(base_topics)
    topic_key, long_t, short_t, desc, long_s, short_s, long_b, short_b = base_topics[idx]
    unique_key = f"{topic_key}_{run_id}_{slot_index + 1}" if topic_key in used_keys else topic_key
    
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": long_t,
        "short_title": short_t,
        "summary_description": desc,
        "long_script": long_s,
        "short_script": short_s,
        "long_beats": [{"headline": h, "subtext": s} for h, s in long_b],
        "short_beats": [{"headline": h, "subtext": s} for h, s in short_b],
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
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly catchy and educational.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "- summary_description MUST be a 3-4 sentence educational description rich in AI engineering keywords.\n"
        "- long_script MUST be a 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 6 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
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
                print(f"   [Slot {slot_index + 1}] Gemini model '{g_model}' note (attempt {attempt+1}): {e}")
                time.sleep(2)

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

    words = len(audio_path.stem.split("_"))
    return max(20.0, float(words) * 0.4)

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> str:
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file}...")
    
    bg_color = (15, 23, 42)
    border_color = (250, 204, 21) if is_short else (56, 189, 248) # Yellow or Cyan
    
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)
    
    # Try fetching a Pollinations AI background image
    try:
        clean_visual = sanitize_text(visual_prompt)
        encoded = urllib.parse.quote(f"{clean_visual}, dark cyberpunk aesthetic glowing cyan 8k render")
        img_url = "https://" + f"image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true"
        res = requests.get(img_url, timeout=6)
        if res.status_code == 200:
            from io import BytesIO
            base = Image.open(BytesIO(res.content)).convert("RGB")
            img = base.resize((width, height))
            draw = ImageDraw.Draw(img)
    except Exception:
        pass

    # Draw dark translucent gradient overlay for readability
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    o_draw = ImageDraw.Draw(overlay)
    if is_short:
        o_draw.rectangle([(0, 0), (width, 380)], fill=(10, 15, 30, 200))
        o_draw.rectangle([(0, 1050), (width, height)], fill=(10, 15, 30, 210))
    else:
        o_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 200))
        o_draw.rectangle([(0, 420), (width, height)], fill=(10, 15, 30, 200))
    img.paste(overlay, (0, 0), overlay)

    # Draw glowing outer border
    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=border_color, width=10)

    # Top Pill Badge
    badge_font = load_font(34 if is_short else 38, bold=True)
    clean_badge = sanitize_text(badge_text).upper()
    if is_short:
        draw.rectangle([(60, 60), (width - 60, 150)], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((80, 85), f"🔥 HOT: {clean_badge}", fill="#FFFFFF", font=badge_font)
    else:
        draw.rectangle([(60, 40), (620, 120)], fill=(244, 63, 94), outline=(255, 255, 255), width=3)
        draw.text((80, 60), f"🎓 {clean_badge}", fill="#FFFFFF", font=badge_font)

    # ALL-CAPS Viral Hook Text with drop shadows
    hook_font = load_font(52 if is_short else 60, bold=True)
    clean_title = sanitize_text(title_text).replace("|", "").replace("(Full Masterclass)", "").replace("#Shorts", "").strip().upper()
    hook_words = clean_title.split()[:6]
    hook_text = " ".join(hook_words)

    card_top = 1100 if is_short else 460
    card_height = 580 if is_short else 220
    draw.rectangle([(50, card_top), (width - 50, card_top + card_height)], fill=(15, 23, 42, 230), outline=border_color, width=4)

    y = card_top + 30
    for line in wrap_text(draw, hook_text, hook_font, width - 140):
        # Drop shadow
        draw.text((83, y + 3), line, fill="#000000", font=hook_font)
        draw.text((80, y), line, fill="#FACC15", font=hook_font) # Vibrant Yellow Text
        y += 68

    img.save(output_file, quality=95)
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
    is_short: bool = False,
) -> Image.Image:
    bg_color = (15, 23, 42)
    card_bg = (30, 41, 59)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font = load_font(48 if is_short else 54, bold=True)
    body_font = load_font(32 if is_short else 36, bold=False)
    tag_font = load_font(24 if is_short else 26, bold=True)
    small_font = load_font(20 if is_short else 22, bold=False)

    # Top Header
    draw.rounded_rectangle([60, 80, width - 60, 160], radius=14, fill=card_bg, outline=accent_hex, width=3)
    draw.text((90, 104), f"FUTURETECH AI PULSE  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 90 - (s_bbox[2] - s_bbox[0]), 104), step_label, fill=accent_hex, font=tag_font)

    # Content Card
    card_top = 360 if is_short else 260
    card_bottom = height - 360 if is_short else height - 220
    draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=card_bg, outline=accent_hex, width=4)
    draw.rectangle([110, card_top + 50, 210, card_top + 64], fill=accent_hex)

    y = card_top + 100
    for line in wrap_text(draw, headline, title_font, width - 220):
        draw.text((110, y), line, fill="#FFFFFF", font=title_font)
        y += 64

    y += 30
    for line in wrap_text(draw, subtext, body_font, width - 220):
        draw.text((110, y), line, fill="#CBD5E1", font=body_font)
        y += 46

    # Progress bar
    bar_x0, bar_x1 = 110, width - 110
    bar_y = card_bottom - 60
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 12],
        radius=6,
        fill=accent_hex,
    )

    # Bottom Disclosure
    d_y = height - 240 if is_short else height - 160
    for line in wrap_text(draw, disclosure, small_font, width - 120):
        draw.text((60, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 26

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
    beats_key = "short_beats" if is_short else "long_beats"
    beats = spec.get(beats_key, spec.get("beats", []))
    if not beats:
        beats = [{"headline": "PRACTICAL AI SYSTEMS", "subtext": "Grounded engineering without hype."}]

    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))
    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    
    try:
        for b_idx, beat in enumerate(beats):
            sample_steps = 5
            frames_sub_chunk = max(1, frames_per_beat // sample_steps)
            for s_idx in range(sample_steps):
                prog = (s_idx + 1) / sample_steps
                frame_img = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI PULSE"),
                    headline=beat.get("headline", ""),
                    subtext=beat.get("subtext", ""),
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=prog,
                    is_short=is_short,
                )
                np_frame = np.array(frame_img.convert("RGB"))
                count = frames_sub_chunk if s_idx < sample_steps - 1 else (frames_per_beat - s_idx * frames_sub_chunk)
                for _ in range(count):
                    writer.append_data(np_frame)
    finally:
        writer.close()

def mux_voiceover_into_mp4(silent_video_path: Path, audio_path: Path, final_mp4_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin and imageio_ffmpeg is not None:
        try:
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_bin = None

    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg executable was not found on PATH or via imageio_ffmpeg; cannot merge audio.")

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
            creds.refresh(Request())
            print("   ✅ YouTube OAuth client authenticated successfully via Client ID & Refresh Token!")
            return build("youtube", "v3", credentials=creds)
        except Exception as e:
            print(f"   ⚠️ YouTube OAuth initialization failed ({e})")

    client_secrets_raw = os.environ.get("YT_CLIENT_SECRETS_JSON", "").strip()
    token_raw = os.environ.get("YT_TOKEN_JSON", "").strip()
    if not client_secrets_raw or not token_raw:
        print("   ⚠️ YouTube OAuth credentials missing or invalid in environment. Skipping live upload step.")
        return None

    try:
        client_secrets = json.loads(client_secrets_raw)
        token_data = json.loads(token_raw)
        installed = client_secrets.get("installed") or client_secrets.get("web") or {}

        creds = Credentials(
            token=token_data.get("token"),
            refresh_token=token_data.get("refresh_token"),
            token_uri=token_data.get("token_uri") or installed.get("token_uri") or "https://" + "oauth2.googleapis.com/token",
            client_id=token_data.get("client_id") or installed.get("client_id"),
            client_secret=token_data.get("client_secret") or installed.get("client_secret"),
            scopes=[YOUTUBE_UPLOAD_SCOPE],
        )
        print("   ✅ YouTube OAuth client authenticated successfully via JSON secrets!")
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
) -> str:
    affiliate_footer = (
        "\n\n🎁 RECOMMENDED AI & CREATOR TOOLS:\n"
        "🎙️ ElevenLabs AI Voice Synthesizer\n"
        "📈 VidIQ YouTube Growth Tool\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. Thank you for supporting FutureTech AI!"
    )
    
    clean_desc = sanitize_text(description)
    full_description = f"{clean_desc[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: Synthetic narration and visuals generated for automated tech news reporting and education."
    tags = build_viral_tags(title, is_short=is_short)

    body = {
        "snippet": {
            "title": title[:95],
            "description": full_description,
            "tags": tags,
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

    if thumbnail_path and os.path.exists(thumbnail_path):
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

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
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
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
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
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "long_youtube_id": long_video_id,
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
        used_keys.add(entry["topic_key"])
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
