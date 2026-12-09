# =============================================================================
# DAILY 5-VIDEO AUTOMATION PIPELINE (3+ MINUTE WIDESCREEN MASTERCLASSES)
# =============================================================================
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
import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter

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

from pydantic import BaseModel, Field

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
        "name": "Strategic Workflow & Automation Masterclass",
        "focus": "Contrast a manual software workflow with a structured AI-assisted workflow, noting verification steps and limits.",
        "accent": "#FBBF24",
    },
    {
        "key": "signal_vs_noise",
        "name": "Signal vs. Noise Engineering Deep Dive",
        "focus": "Help builders and learners separate durable engineering practices from short-lived launch hype.",
        "accent": "#A78BFA",
    },
]

def load_font(size: int) -> PIL.ImageFont.FreeTypeFont | PIL.ImageFont.ImageFont:
    font_paths = [
        '/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return PIL.ImageFont.truetype(p, size)
            except Exception:
                pass
    return PIL.ImageFont.load_default()

def get_text_width(font: Any, text: str) -> int:
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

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
    base_tags = ["AI", "Artificial Intelligence", "Tech News", "FutureTech", "Machine Learning", "AI Masterclass"]
    raw = [sanitize_text(t) for t in default_tags] + [sanitize_text(topic)[:30]] + base_tags
    unique_tags = []
    for tag in raw:
        if tag and tag.lower() not in [ut.lower() for ut in unique_tags]:
            unique_tags.append(tag)
    return unique_tags[:15]

def wrap_text(draw: PIL.ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    curr: list[str] = []
    for word in words:
        curr.append(word)
        line_str = " ".join(curr)
        if get_text_width(font, line_str) > max_width:
            if len(curr) == 1:
                lines.append(curr[0])
                curr = []
            else:
                lines.append(" ".join(curr[:-1]))
                curr = [word]
    if curr:
        lines.append(" ".join(curr))
    return lines

class VideoBeat(BaseModel):
    headline: str = Field(description="Short punchy upper badge (2-4 words in ALL CAPS)")
    subtext: str = Field(description="Comprehensive 2-3 sentence educational script line (~35-45 words per beat)")

class GeneratedVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    title: str = Field(description="YouTube video title ending with ' (Full Masterclass) | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="Comprehensive 3-4 sentence educational summary description")
    spoken_script: str = Field(description="Full 3.5 minute spoken narration script (~380-480 words)")
    beats: list[VideoBeat] = Field(min_length=10, max_length=12)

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
            "rag_architecture_masterclass",
            "RAG System Architecture & Vector Indexing (Full Masterclass) | FutureTech AI Pulse",
            "Comprehensive 3.5-minute architectural breakdown of Retrieval-Augmented Generation (RAG), vector embeddings, semantic chunking, and hallucination guardrails in production AI.",
            "Welcome to FutureTech AI Academy. In this comprehensive masterclass, we are breaking down Retrieval-Augmented Generation architecture step-by-step from raw data ingestion to vector query execution. Traditional neural language models rely strictly on parametric memory frozen during training. Retrieval-Augmented Generation connects foundation models with live external vector databases in real-time. At the heart of this system lies an encoder mechanism that transforms raw text tokens into continuous mathematical vector embeddings. These high-dimensional vectors capture complex semantic relationships across thousands of dimensions simultaneously. However, splitting raw documents mid-sentence strips away critical context before the model ever sees it. Modern RAG architectures utilize semantic chunking strategies that respect document boundaries and metadata tags. Next, vector search algorithms perform cosine similarity calculations to retrieve the top matching reference passages. By providing exact source passages directly within the context window, RAG dramatically reduces neural hallucinations. To ensure output accuracy, automated evaluation frameworks continuously score retrieved passages for semantic grounding. Mastering these architectural foundations gives software engineers a massive strategic edge as enterprise AI transforms global software architecture. Thank you for watching! Subscribe to FutureTech AI Pulse right now for daily cutting-edge AI engineering lessons.",
            [
                ("LESSON OVERVIEW", "Welcome to FutureTech AI Academy. Today we break down RAG architecture step-by-step from ingestion to retrieval."),
                ("PARAMETRIC VS RETRIEVAL", "Traditional models rely on frozen training memory. RAG connects foundation models to live vector stores."),
                ("VECTOR EMBEDDINGS", "Encoder mechanisms transform input tokens into continuous multi-dimensional mathematical vector embeddings."),
                ("SEMANTIC MATRIX", "High-dimensional vectors capture deep contextual relationships across thousands of semantic dimensions."),
                ("SMART CHUNKING", "Splitting documents mid-sentence drops context. Semantic chunking preserves structural boundaries."),
                ("VECTOR SEARCH", "Cosine similarity algorithms query high-dimensional vector spaces to fetch top relevant reference nodes."),
                ("REDUCING HALLUCINATIONS", "Injecting verified live documentation directly into context windows eliminates neural hallucinations."),
                ("EVALUATION GUARDRAILS", "Automated evaluation frameworks continuously score retrieved passages for factual grounding and precision."),
                ("ENTERPRISE IMPACT", "Retrieval-augmented architecture powers autonomous enterprise knowledge bases with production reliability."),
                ("STRATEGIC ADVANTAGE", "Understanding these systems gives software creators a massive strategic edge in modern tech engineering."),
                ("SUBSCRIBE & LEVEL UP", "Thank you for watching! Subscribe to FutureTech AI Pulse for daily comprehensive AI masterclass lessons.")
            ]
        ),
        (
            "ai_agentic_workflow_masterclass",
            "How Autonomous AI Agents Reason & Execute Code (Full Masterclass) | FutureTech AI Pulse",
            "In-depth 3.5-minute engineering guide explaining agentic loops, tool calling, memory state management, and autonomous software execution.",
            "Welcome to FutureTech AI Academy. Today we explore the inner mechanics of autonomous AI software agents and multi-step reasoning loops. Traditional language models operate as simple text generators, returning a single response per prompt. Autonomous AI agents extend this core model into an active decision loop consisting of perception, planning, tool execution, and state memory. When assigned a complex task, the agent first decomposes the high-level objective into structured sub-tasks. At each step, the agent evaluates its current environment state and selects appropriate external APIs or local execution tools. For software engineering workflows, agents call code interpreters, execute terminal commands, and inspect diagnostic stack traces. If an execution step fails, the agent reads the error output, refines its internal plan, and automatically retries with corrected parameters. Multi-agent frameworks coordinate specialized digital personas—such as research agents, coder agents, and QA review agents—in parallel. Strict sandboxing and human-in-the-loop approval gates ensure safety and prevent unauthorized system actions. Understanding these agentic patterns empowers software developers to build self-healing automation systems. Subscribe to FutureTech AI Pulse for daily practical AI engineering deep dives.",
            [
                ("AGENTIC OVERVIEW", "Welcome to FutureTech AI Academy. Today we explore autonomous AI agents and decision loops."),
                ("BEYOND TEXT MODELING", "Standard models produce static text. Autonomous agents operate continuous perceive-plan-execute loops."),
                ("TASK DECOMPOSITION", "High-level goals are broken down into structured multi-step execution sub-tasks automatically."),
                ("TOOL SELECTION", "Agents dynamically select external APIs, search tools, and code execution environments based on state."),
                ("CODE INTERPRETATION", "Software agents run terminal commands, execute Python code, and analyze diagnostic trace logs."),
                ("SELF-HEALING RETRIES", "When code fails, the agent inspects the error trace, adjusts strategy, and retries automatically."),
                ("MULTI-AGENT COLLABORATION", "Specialized digital personas collaborate across research, coding, and review steps in parallel."),
                ("SAFETY GUARDRAILS", "Sandboxed execution environments and human review gates prevent unauthorized system changes."),
                ("PRODUCTION UTILITY", "Autonomous workflows automate end-to-end software engineering and enterprise operational tasks."),
                ("STRATEGIC IMPACT", "Mastering agentic architecture gives tech builders a powerful advantage in automated software engineering."),
                ("SUBSCRIBE FOR DAILY LESSONS", "Thank you for watching! Subscribe right now to FutureTech AI Pulse for daily AI engineering guides.")
            ]
        ),
        (
            "transformer_attention_masterclass",
            "Transformer Architecture & Multi-Head Self-Attention (Full Masterclass) | FutureTech AI Pulse",
            "A complete 3.5-minute technical guide explaining transformer neural networks, self-attention mechanisms, tokenization, and GPU scaling.",
            "Welcome to FutureTech AI Academy. In this technical masterclass, we are breaking down the transformer architecture that powers modern generative AI. Before transformers, recurrent neural networks processed text sequentially, creating memory bottlenecks on long inputs. The transformer architecture replaced sequential processing with parallel self-attention mechanisms across entire sequences. Tokenization first splits incoming text into mathematical sub-word units, which are mapped into dense vector space. Next, multi-head self-attention calculates contextual importance weights between every token and all other sequence tokens simultaneously. Query, Key, and Value matrix projections compute dot-product similarity scores, allowing models to connect related words across long distances. By processing all tokens in parallel, modern GPU clusters scale computation across hundreds of billions of parameters seamlessly. Positional encodings preserve sequential word order without requiring slow recurrent loops. Feed-forward neural layers then project transformed representations into final probability distributions over output vocabulary. Mastering transformer fundamentals is essential for AI engineers building next-generation foundation models. Subscribe to FutureTech AI Pulse for daily educational AI lessons.",
            [
                ("TRANSFORMER OVERVIEW", "Welcome to FutureTech AI Academy. Today we examine the core architecture of transformer models."),
                ("SEQUENTIAL BOTTLENECKS", "Legacy recurrent networks processed text sequentially, bottlenecking memory on long sequences."),
                ("PARALLEL ATTENTION", "Transformers process entire text sequences in parallel using multi-head self-attention mechanisms."),
                ("TOKEN VECTOR MAPPING", "Input text is tokenized into sub-word units and mapped into high-dimensional vector space."),
                ("SELF-ATTENTION MATRIX", "Multi-head attention calculates contextual importance weights between every token in sequence."),
                ("QKV PROJECTIONS", "Query, Key, and Value matrix projections compute dot-product similarity scores across dimensions."),
                ("PARALLEL GPU SCALING", "Parallel matrix operations allow massive GPU clusters to scale training across billions of parameters."),
                ("POSITIONAL ENCODING", "Positional vectors preserve sequential word order without requiring slow recurrent feedback loops."),
                ("PROBABILITY OUTPUT", "Feed-forward layers transform hidden states into final probability distributions over vocabulary."),
                ("ENGINEERING FOUNDATION", "Understanding self-attention mechanics gives developers deep strategic mastery over generative models."),
                ("SUBSCRIBE & LEVEL UP", "Thank you for watching! Subscribe to FutureTech AI Pulse for daily AI architecture masterclass lessons.")
            ]
        ),
        (
            "llm_fine_tuning_and_dpo_masterclass",
            "LLM Alignment: RLHF & Direct Preference Optimization (Full Masterclass) | FutureTech AI Pulse",
            "Detailed 3.5-minute guide covering foundation model alignment, supervised fine-tuning, RLHF, and DPO optimization.",
            "Welcome to FutureTech AI Academy. Today we examine foundation model alignment and preference optimization techniques. Pre-trained base models excel at next-token prediction but often generate unhelpful or unsafe text. Alignment transforms raw base models into helpful, safe, and instruction-following AI assistants. Supervised Fine-Tuning trains the base model on thousands of curated instruction-response pairs. Next, Reinforcement Learning from Human Feedback uses a reward model to score competing candidate responses. The model updates parameters using policy gradient algorithms to maximize human quality ratings while staying near the base model. Direct Preference Optimization streamlines this workflow by directly optimizing mathematical implicit reward functions on preference pairs without training a separate reward model. DPO improves training stability, reduces GPU compute overhead, and simplifies alignment pipelines. Quantitative evaluation benchmarks measure helpfulness, factual grounding, and refusal accuracy on edge-case prompts. Mastering model alignment is crucial for enterprise AI deployment. Subscribe to FutureTech AI Pulse for daily AI engineering lessons.",
            [
                ("ALIGNMENT OVERVIEW", "Welcome to FutureTech AI Academy. Today we break down LLM alignment and preference optimization."),
                ("RAW BASE MODELS", "Pre-trained models predict next tokens but require alignment to follow human instructions safely."),
                ("SUPERVISED FINE-TUNING", "Instruction fine-tuning trains models on curated high-quality demonstration datasets."),
                ("RLHF MECHANICS", "RLHF uses reward models to score candidate outputs and guide policy gradient updates."),
                ("DIRECT PREFERENCE OPT", "DPO directly optimizes implicit reward functions on preference data without separate reward models."),
                ("STABILITY & EFFICIENCY", "DPO reduces GPU memory overhead while improving training stability across alignment pipelines."),
                ("BENCHMARK EVALUATION", "Automated benchmarks evaluate helpfulness, factual grounding, and edge-case refusal accuracy."),
                ("ENTERPRISE SAFETY", "Aligned models deliver consistent instruction-following performance in customer production systems."),
                ("PRODUCTION READINESS", "Robust preference optimization ensures safety, reliability, and privacy compliance in enterprise AI."),
                ("STRATEGIC ENGINEERING", "Mastering alignment technique gives software teams full control over foundation model behavior."),
                ("SUBSCRIBE FOR DAILY AI", "Thank you for watching! Subscribe right now to FutureTech AI Pulse for daily AI engineering guides.")
            ]
        ),
        (
            "evaluating_ai_benchmarks_masterclass",
            "How to Benchmark & Evaluate AI Systems Reliably (Full Masterclass) | FutureTech AI Pulse",
            "A complete 3.5-minute engineering guide on LLM evaluation metrics, automated red-teaming, latency profiling, and regression testing.",
            "Welcome to FutureTech AI Academy. In this lesson, we explore how to build reliable evaluation suites for production AI systems. Standard public benchmarks like MMLU or HumanEval offer a general benchmark snapshot, but fail to predict real-world production performance. Custom evaluation suites test models directly against domain-specific datasets, real user queries, and edge-case prompts. Automated LLM-as-a-judge frameworks use strong judge models to evaluate output quality based on strict rubric criteria. To prevent judge bias, evaluation pipelines swap prompt ordering and run statistical consistency checks. Latency profiling measures time-to-first-token and throughput across varying context sizes and concurrent user loads. Automated red-teaming tests prompt injection resilience, safety guardrails, and data leakage vulnerabilities. Continuous regression testing flags quality drops before new model checkpoints deploy to production. Building rigorous evaluation pipelines is the single most important practice for AI teams. Subscribe to FutureTech AI Pulse for daily practical AI engineering masterclass lessons.",
            [
                ("EVALUATION OVERVIEW", "Welcome to FutureTech AI Academy. Today we explore building reliable evaluation pipelines for AI systems."),
                ("PUBLIC BENCHMARK LIMITS", "Public benchmarks provide general snapshots but fail to predict performance on real domain data."),
                ("CUSTOM EVALUATION SUITES", "Production AI teams build custom test suites using real user queries and edge-case prompt sets."),
                ("LLM AS A JUDGE", "Automated judge frameworks evaluate candidate outputs against strict multi-criteria rubrics."),
                ("BIAS MITIGATION", "Evaluation pipelines swap prompt order and run statistical consistency checks to prevent judge bias."),
                ("LATENCY & THROUGHPUT", "Profiling time-to-first-token and token throughput identifies infrastructure latency traps early."),
                ("AUTOMATED RED TEAMING", "Red-teaming tests prompt injection resilience, security guardrails, and privacy leaks continuously."),
                ("REGRESSION TESTING", "Continuous integration runs regression suites before deploying updated model checkpoints to users."),
                ("PRODUCTION RELIABILITY", "Rigorous evaluation ensures high accuracy, factual grounding, and system stability at scale."),
                ("ENGINEERING MASTERY", "Mastering evaluation methodology is the highest leverage skill for AI software architects."),
                ("SUBSCRIBE & LEVEL UP", "Thank you for watching! Subscribe to FutureTech AI Pulse for daily educational AI masterclasses.")
            ]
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
    client: Any,
    slot_index: int,
    fmt: dict[str, str],
    recent_topics: list[str],
    run_id: str,
) -> dict[str, Any]:
    avoid_list = ", ".join(recent_topics[-30:]) if recent_topics else "none"
    prompt = (
        f"You are creating a 3.5-minute widescreen educational masterclass video script for YouTube (@futuretechAIpulse).\n"
        f"Slot #{slot_index + 1} of 5 for daily run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n\n"
        "CRITICAL REQUIREMENTS:\n"
        "- Spoken script MUST be a comprehensive, in-depth educational masterclass (~380-480 words) taking ~3.0 to 3.5 minutes to read aloud at natural human cadence.\n"
        "- Provide 10 to 12 clear, sequential visual beats (each subtext beat containing 35-45 detailed words).\n"
        "- Tone: Accurate, calm, engaging, expert AI engineering & educational tone.\n"
        "- No clickbait minute claims in titles. Format title ending with ' (Full Masterclass) | FutureTech AI Pulse'.\n"
        "- Return ONLY valid JSON matching the schema."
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
        "en-US-GuyNeural",
        "en-US-AriaNeural"
    ]

    if edge_tts:
        for attempt in range(3):
            try:
                voice_to_use = neural_voices[(slot_index + attempt) % len(neural_voices)]
                communicate = edge_tts.Communicate(speech_text, voice_to_use, rate="+2%", pitch="-1Hz")
                asyncio.run(communicate.save(str(audio_path)))
                if audio_path.exists() and audio_path.stat().st_size > 1000:
                    return
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1} note: {e}")
                time.sleep(1.0)

    if gTTS is not None:
        try:
            tts = gTTS(text=script_text, lang=lang)
            tts.save(str(audio_path))
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Audio synthesis fallback note: {e}")

    if audio_path.exists() and audio_path.stat().st_size > 100:
        return
    raise RuntimeError("Voice synthesis failed across all neural TTS providers.")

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
            return max(float(audio_path.stat().st_size) / 4000.0, 180.0)
    except Exception:
        pass
    return 210.0

def generate_procedural_background(width: int, height: int, slot_idx: int = 0) -> PIL.Image.Image:
    img = PIL.Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = PIL.ImageDraw.Draw(img)
    palettes = [
        [(56, 189, 248, 110), (236, 72, 153, 110), (168, 85, 247, 110)],
        [(250, 204, 21, 110), (16, 185, 129, 110), (56, 189, 248, 110)],
        [(168, 85, 247, 110), (244, 63, 94, 110), (250, 204, 21, 110)],
        [(16, 185, 129, 110), (56, 189, 248, 110), (236, 72, 153, 110)]
    ]
    colors = palettes[slot_idx % len(palettes)]
    for i in range(18):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        r = random.randint(180, 350)
        draw.ellipse([x0-r, y0-r, x0+r, y0+r], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(28))
    
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 50):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 14))
    for x in range(0, width, 50):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 14))
    return img.convert("RGB")

def generate_thumbnail(title_text: str, badge_text: str, slot_idx: int = 0, output_file: Path | str = "thumbnail.png") -> str:
    width, height = 1280, 720
    output_file_str = str(output_file)
    print(f"🎨 Generating High-CTR Catchy Thumbnail ({width}x{height}) -> {output_file_str}...")
    
    clean_badge = sanitize_text(badge_text).upper() or "AI MASTERCLASS"
    clean_title = sanitize_text(title_text).upper()
    
    # Extract punchy 3-4 word viral hook
    if ":" in clean_title:
        short_hook = clean_title.split(":")[1].split("|")[0].strip()
    elif "|" in clean_title:
        short_hook = clean_title.split("|")[0].strip()
    else:
        short_hook = clean_title
    
    words_hook = short_hook.split()
    if len(words_hook) > 5:
        short_hook = " ".join(words_hook[:5])

    base_img = None
    seed = random.randint(10000, 999999)

    # Source 1: Pollinations AI Generation (Royalty Free)
    encoded_prompt = urllib.parse.quote(f"{clean_badge} futuristic AI neural network spatial diagram cyan neon 8k render")
    img_url_pollinations = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        res = requests.get(img_url_pollinations, timeout=7)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("thumb_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
    except Exception:
        pass

    # Source 2: Stock Photo Pool Fallback
    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a"
        ]
        photo_url = f"{stock_photos[slot_idx % len(stock_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
            res = requests.get(photo_url, timeout=6)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("thumb_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("thumb_bg_temp.png").convert("RGBA").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = generate_procedural_background(width, height, slot_idx=slot_idx).convert("RGBA")

    # Apply Gradient Overlay
    gradient = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = PIL.ImageDraw.Draw(gradient)
    g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 190))
    g_draw.rectangle([(0, 160), (width, height)], fill=(10, 15, 30, 150))
    base_img = PIL.Image.alpha_composite(base_img, gradient)

    draw = PIL.ImageDraw.Draw(base_img)
    border_color = (250, 204, 21) if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else (56, 189, 248)
    draw.rectangle([(16, 16), (width-16, height-16)], outline=border_color, width=10)

    badge_font = load_font(42)
    
    # Top Badges
    draw.rectangle([(60, 50), (680, 150)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
    draw.text((90, 75), f"🔥 HOT: {clean_badge[:22]}", fill=(255, 255, 255), font=badge_font)

    draw.rectangle([(720, 50), (1220, 150)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
    draw.text((750, 75), "🎓 2026 MASTERCLASS", fill=(255, 255, 255), font=badge_font)

    # Glass Box Container
    draw.rectangle([(60, 180), (1220, 660)], fill=(10, 15, 30, 150), outline=border_color, width=6)

    # Dynamic Font Scaling
    font_size = 76
    title_font = load_font(font_size)
    while font_size > 44 and get_text_width(title_font, short_hook) > 1100:
        font_size -= 4
        title_font = load_font(font_size)

    words = short_hook.split()
    lines, current_line = [], []
    for word in words:
        current_line.append(word)
        if get_text_width(title_font, " ".join(current_line)) > 1050:
            lines.append(" ".join(current_line[:-1]))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))

    y_off = 220
    for idx_l, line in enumerate(lines[:3]):
        safe_line = sanitize_text(line)
        for dx, dy in [(-4,-4), (4,-4), (-4,4), (4,4), (0,5), (0,-5), (5,0), (-5,0)]:
            draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
        text_color = (250, 204, 21) if idx_l % 2 == 0 else (255, 255, 255)
        draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
        y_off += font_size + 28

    base_img = base_img.convert("RGB")
    base_img.save(output_file_str)
    print(f"   ✅ Catchy Widescreen Thumbnail created: {output_file_str}")
    return output_file_str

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
    beat_idx: int = 0
) -> PIL.Image.Image:
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1507146426996-ef05306b995a",
        "https://images.unsplash.com/photo-1518770660439-4636190af475",
        "https://images.unsplash.com/photo-1531297484001-80022131f5a1",
        "https://images.unsplash.com/photo-1485827404703-89b55fcc595e",
        "https://images.unsplash.com/photo-1519389950473-47ba0277781c",
        "https://images.unsplash.com/photo-1526374870839-e155464bb9b2",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1516321318423-f06f85e504b3"
    ]

    base_img = None
    seed = random.randint(10000, 999999)
    encoded_prompt = urllib.parse.quote(f"{headline} AI technology cybernetic neon 8k render")
    img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={seed}"

    try:
        res = requests.get(img_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("beat_bg_temp.png", "wb") as f:
                f.write(res.content)
            base_img = PIL.Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
    except Exception:
        pass

    if base_img is None:
        photo_url = f"{stock_tech_photos[beat_idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
            res = requests.get(photo_url, timeout=5)
            if res.status_code == 200 and len(res.content) > 5000:
                with open("beat_bg_temp.png", "wb") as f:
                    f.write(res.content)
                base_img = PIL.Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
        except Exception:
            pass

    if base_img is None:
        base_img = generate_procedural_background(width, height, slot_idx=beat_idx)

    # Ken Burns Continuous Motion Zoom & Pan
    scale = 1.0 + 0.18 * progress
    w_scaled, h_scaled = int(width * scale), int(height * scale)
    resized = base_img.resize((w_scaled, h_scaled), PIL.Image.LANCZOS)
    
    crop_x = int(((w_scaled - width) // 2) + (30 * progress))
    crop_y = int(((h_scaled - height) // 2) + (20 * progress))
    cropped = resized.crop((crop_x, crop_y, crop_x + width, crop_y + height)).convert("RGBA")

    overlay = PIL.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = PIL.ImageDraw.Draw(overlay)

    # Animated HUD Laser Scanline
    scan_y = int((progress * height * 1.5) % height)
    draw.line([(0, scan_y), (width, scan_y)], fill=(56, 189, 248, 80), width=3)

    # Fonts
    badge_font = load_font(32)
    header_font = load_font(42)
    subtext_font = load_font(52)
    small_font = load_font(24)

    # Top Header Badge
    draw.rectangle([(100, 50), (750, 120)], fill=(30, 41, 59, 235), outline=(56, 189, 248), width=2)
    draw.text((130, 72), f"FUTURETECH AI | {headline[:25].upper()}", fill=(56, 189, 248), font=badge_font)

    # AI Content Disclaimer Badge
    draw.rectangle([(1400, 50), (1820, 110)], fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
    draw.text((1430, 70), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=small_font)

    # Subtitle Container Box
    draw.rectangle([(100, 720), (1820, 980)], fill=(10, 15, 30, 220), outline=(56, 189, 248), width=3)

    # Active Phrase Word-by-Word Highlight Animation
    words = subtext.split()
    chunk_size = 5
    chunks = [words[i:i + chunk_size] for i in range(0, len(words), chunk_size)]
    if not chunks:
        chunks = [["FutureTech", "AI"]]

    total_chunks = len(chunks)
    chunk_idx = min(int(progress * total_chunks), total_chunks - 1)
    current_chunk = chunks[chunk_idx]

    chunk_text = " ".join(current_chunk)
    c_words = len(current_chunk)
    local_prog = (progress * total_chunks) - chunk_idx
    active_word_in_chunk = min(int(local_prog * c_words), c_words - 1)

    phrase_w = get_text_width(subtext_font, chunk_text)
    start_x = (width - phrase_w) // 2
    sub_y = 800

    curr_x = start_x
    for w_idx, w_text in enumerate(current_chunk):
        for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
            draw.text((curr_x + dx, sub_y + dy), w_text + " ", fill=(0, 0, 0), font=subtext_font)
        text_color = (250, 204, 21) if w_idx == active_word_in_chunk else (255, 255, 255)
        draw.text((curr_x, sub_y), w_text + " ", fill=text_color, font=subtext_font)
        curr_x += get_text_width(subtext_font, w_text + " ")

    # End Screen Subscribe CTA Overlay on Last Beat
    if is_last_beat:
        cta_y = height - 180
        draw.rectangle([(120, cta_y), (width - 120, cta_y + 110)], fill=(56, 189, 248, 245), outline=(250, 204, 21), width=4)
        draw.text((180, cta_y + 30), "👉 SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY MASTERCLASSES!", fill=(15, 23, 42), font=load_font(34))

    # Moving Progress Bar
    bar_y = height - 18
    draw.rectangle([(0, bar_y), (int(width * progress), bar_y + 18)], fill=(56, 189, 248))

    final_frame = PIL.Image.alpha_composite(cropped, overlay).convert("RGB")
    return final_frame

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float) -> None:
    width, height, fps = 1920, 1080, 24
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
    if not all([Credentials, Request, build]):
        return None

    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("<>\"' \t\r\n")
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("<>\"' \t\r\n")
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("<>\"' \t\r\n")

    if not all([client_id, client_secret, refresh_token]):
        return None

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

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, thumbnail_path: Path | None = None) -> str:
    clean_t = sanitize_text(title)
    clean_d = sanitize_text(description)
    
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    
    full_description = f"{clean_d[:3800]}{affiliate_footer}\n\n🤖 AI CONTENT DISCLAIMER: This video features AI-synthesized narration, script analysis, and visual graphics generated for automated tech news reporting and education."

    body = {
        "snippet": {
            "title": clean_t[:100],
            "description": full_description,
            "tags": build_viral_tags(clean_t[:30], ["FutureTech AI Pulse", "AI", "Artificial Intelligence", "Tech Explainer", "AI Masterclass"]),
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

    if thumbnail_path and thumbnail_path.exists():
        try:
            print(f"   🖼️ Setting custom thumbnail for Video ID {video_id}...")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png")
            ).execute()
            print("   ✅ Custom thumbnail uploaded successfully!")
        except Exception as e:
            print(f"   ⚠️ Could not set thumbnail ({e}). Ensure channel phone verification is complete.")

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

        silent_path = slot_dir / "silent.mp4"
        render_silent_video(spec, silent_path, disclosure, duration)

        final_mp4_path = slot_dir / "video.mp4"
        mux_voiceover_into_mp4(silent_path, audio_path, final_mp4_path)

        thumb_path = slot_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=spec["title"],
            badge_text=spec["format_name"],
            slot_idx=idx,
            output_file=thumb_path
        )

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
            "thumbnail_path": str(thumb_path),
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
    print(f"\n✅ All 5 daily 3.5-minute masterclass videos processed successfully! Manifest saved to {manifest_path}")

if __name__ == "__main__":
    main()
