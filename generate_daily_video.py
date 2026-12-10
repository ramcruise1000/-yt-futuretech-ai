import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import time
import random
import hashlib
import urllib.parse
from pathlib import Path
from typing import Any

import imageio
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter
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
    headline: str = Field(description="3-6 word punchy ALL CAPS beat headline")
    subtext: str = Field(description="Educational narration subtext (38-45 words for long videos, 15-20 words for shorts)")

class SingleVideoSpec(BaseModel):
    title: str = Field(description="YouTube video title ending with ' | FutureTech AI Pulse', under 95 chars")
    summary_description: str = Field(description="2-3 sentence educational description of the video")
    spoken_script: str = Field(description="Full spoken narration script (420-480 words for 3.5-min long-form, 110-130 words for shorts)")
    thumb_prompt: str = Field(description="Visual prompt for background image generation")
    beats: list[VideoBeat] = Field(min_length=5, max_length=12)

class DualVideoSpec(BaseModel):
    topic_key: str = Field(description="Short unique topic identifier in snake_case")
    long_spec: SingleVideoSpec
    short_spec: SingleVideoSpec

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf" if bold else "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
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
    current: list[str] = []
    for word in words:
        trial = " ".join(current + [word])
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current.append(word)
        else:
            if current:
                lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))
    return lines

def load_history(history_path: Path) -> list[dict[str, Any]]:
    try:
        if history_path.exists():
            data = json.loads(history_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
    except Exception:
        pass
    return []

def generate_procedural_background(width: int, height: int, prompt: str = "cybertech") -> Image.Image:
    img = Image.new("RGBA", (width, height), (10, 15, 30, 255))
    draw = ImageDraw.Draw(img)
    colors = [(236, 72, 153, 100), (56, 189, 248, 100), (168, 85, 247, 100), (250, 204, 21, 100)]
    for i in range(16):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-300, y0-300, x0+300, y0+300], fill=colors[i % len(colors)])
    img = img.filter(ImageFilter.GaussianBlur(30))
    draw_grid = ImageDraw.Draw(img)
    for y in range(0, height, 50):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    for x in range(0, width, 50):
        draw_grid.line([(x, 0), (x, height)], fill=(255, 255, 255, 12))
    return img.convert("RGB")

def fallback_spec(slot_index: int, fmt: dict[str, str], run_id: str, used_keys: set[str]) -> dict[str, Any]:
    base_topics = [
        # Slot 1: news_impact_filter
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "How splitting documents mid-rule hurts retrieval accuracy and how teams fix chunk boundaries.",
            "Retrieval-Augmented Generation only works as well as the chunks it retrieves. Splitting a policy or rule mid-sentence strips away critical context before the model ever sees it. Test chunk boundaries on real questions, inspect retrieved passages, and require source citations. Follow FutureTech AI Pulse for practical AI engineering breakdowns.",
            [
                ("CHUNK BOUNDARIES MATTER", "Retrieval-Augmented Generation systems depend entirely on how clean context is split across document boundaries. Splitting a core policy or business rule mid-sentence strips away critical semantic context before the vector search model ever processes it."),
                ("RETRIEVAL SETS THE CEILING", "No matter how advanced or expensive your LLM reasoning engine is, it cannot synthesize facts that were missed during vector retrieval. Bad chunking creates an invisible ceiling that degrades answer accuracy across enterprise workflows."),
                ("INSPECT SOURCE PASSAGES", "Production AI engineering teams never rely on automated chunking defaults. They inspect retrieved source passages directly, evaluate semantic overlap on real user queries, and measure precision metrics on tough edge cases."),
                ("ENFORCE GROUNDED ANSWERS", "Always instruct your language model to cite exact passage chunks or explicitly decline to answer when context is insufficient. Hallucinated answers occur most frequently when models attempt to fill gaps caused by truncated context chunks."),
                ("HIERARCHICAL CHUNKING STRATEGY", "Implement parent-child or hierarchical chunking strategies where small vector embeddings retrieve parent document sections. This approach preserves macro context while maintaining precise vector search granularity for complex queries."),
                ("MEASURE RETRIEVAL RECALL", "Regularly run benchmark evaluation suites comparing fixed-size chunking against semantic header splitting. Tracking retrieval recall on domain-specific datasets ensures continuous accuracy improvements as your knowledge base expands."),
                ("DYNAMIC CONTEXT WINDOWS", "Modern context windows allow injecting complete document sections. However, filtering noise and passing only highly relevant chunks reduces latency, lowers token costs, and improves LLM synthesis quality."),
                ("METADATA FILTERING GUARDS", "Attach rich metadata tags such as document version, security level, and topic category to every chunk. Filtering by metadata before running vector similarity prevents outdated or unauthorized facts from entering prompt context."),
                ("HYBRID DENSE SPARSE SEARCH", "Combine dense vector similarity search with sparse keyword matching like BM25. Hybrid search bridges the gap between semantic context retrieval and exact terminology matching for technical domain documentation."),
                ("CONTINUOUS EVALUATION LOOPS", "Build automated evaluation pipelines that log query latency, retrieved chunk scores, and answer accuracy daily. Systematic monitoring ensures your enterprise RAG pipeline scales reliably without quiet accuracy degradation."),
            ],
            # Short spec
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "Splitting context mid-rule drops facts before your LLM sees them. Here is how to fix chunking.",
            "RAG accuracy depends on clean context. Splitting a policy mid-sentence strips away facts before your model ever sees it. Inspect retrieved chunks, test real queries, and require exact source citations. Follow FutureTech AI Pulse for daily AI engineering tips.",
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence drops critical facts before vector search runs."),
                ("RETRIEVAL SETS THE CEILING", "Strong models cannot answer accurately if source context is missing."),
                ("INSPECT RETRIEVED CHUNKS", "Always review raw passages entering your LLM prompt context."),
                ("ENFORCE GROUNDED ANSWERS", "Require source citations or instruct the model to abstain."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily practical AI engineering breakdowns!"),
            ]
        ),
        # Slot 2: failure_edge_cases
        (
            "ai_latency_traps_and_timeouts",
            "AI Latency Traps & Timeout Failures (Full Masterclass) | FutureTech AI Pulse",
            "How production AI systems handle latency spikes, rate limits, and fallback queues.",
            "Deploying LLMs into production exposes applications to unpredictable latency spikes and API timeouts. Without structured fallback queues, user requests stall or crash completely. Learn how engineering teams implement circuit breakers, streaming responses, and cached fallback outputs.",
            [
                ("THE PRODUCTION LATENCY TRAP", "Real-world API latency varies widely depending on provider load and model context length. Relying on synchronous blocking calls guarantees degraded user experience during traffic spikes or provider outages."),
                ("IMPLEMENT CIRCUIT BREAKERS", "Production AI architectures incorporate circuit breaker pattern guards. When model API latency exceeds defined thresholds, the system automatically redirects requests to lightweight fallback models or pre-computed caches."),
                ("STREAM RESPONSES EARLY", "Server-sent events and token streaming dramatically improve perceived performance. Delivering initial tokens instantly keeps users engaged while complete responses synthesize in the background."),
                ("CACHED FALLBACK ARRAYS", "Cache common query responses in low-latency vector databases. Serving validated cached answers reduces API cost, bypasses model rate limits, and guarantees sub-second response times for frequent queries."),
                ("ASYNC TASK QUEUES", "Offload non-realtime generative tasks to asynchronous worker queues like Celery or BullMQ. Background processing prevents API timeouts and isolates main application servers from generative workload surges."),
                ("PROPER RETRY EXPONENTIAL BACKOFF", "When handling HTTP 429 rate limit responses, implement exponential backoff with jitter. Immediate retry storms overwhelm upstream endpoints and exacerbate service downtime."),
                ("FALLBACK MODEL CASCADING", "Design model routing pipelines that cascade from primary frontier models to fast, distilled open-weights models. Cascading optimizes operational cost while maintaining high service availability."),
                ("PROMPT LENGTH TRUNCATION", "Monitor token counts dynamically before dispatching requests. Exceeding model context windows triggers quiet truncation or payload rejection, leading to application errors."),
                ("REALTIME MONITORING TELEMETRY", "Track time-to-first-token, generation duration, and error rates using specialized observability dashboards. Telemetry alerts teams to performance regressions before users experience service disruptions."),
                ("BUILD RESILIENT AI PIPELINES", "Building durable AI applications requires defensive engineering at every layer. Combine streaming, caching, fallback cascading, and clear user disclaimers to ensure high service uptime."),
            ],
            # Short spec
            "AI Latency Traps & Timeout Failures #Shorts | FutureTech AI Pulse",
            "How production AI applications avoid crashes during latency spikes and API rate limits.",
            "Production LLM calls can stall without warning. Protect your application using response streaming, fallback model cascading, and dynamic token caching. Follow FutureTech AI Pulse for resilient AI engineering.",
            [
                ("PRODUCTION LATENCY TRAPS", "Unpredictable model latency can crash blocking user workflows."),
                ("STREAM INITIAL TOKENS", "Use token streaming to deliver sub-second perceived response times."),
                ("MODEL FALLBACK CASCADES", "Automatically route traffic to fast open models during API spikes."),
                ("EXPONENTIAL BACKOFF RETRIES", "Prevent rate limit retry storms with randomized backoff jitter."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily production AI system strategies!"),
            ]
        ),
        # Slot 3: architecture_bridge
        (
            "transformer_attention_mechanisms",
            "How Transformer Attention Mechanisms Work (Full Masterclass) | FutureTech AI Pulse",
            "A comprehensive breakdown of multi-head self-attention, query-key-value projections, and token weights.",
            "At the core of modern generative artificial intelligence lies the self-attention mechanism. By computing relational weights across token embeddings, transformers process sequential language patterns in parallel. Discover how Query, Key, and Value matrices enable deep contextual understanding.",
            [
                ("THE TRANSFORMER REVOLUTION", "Traditional sequential architectures processed text word-by-word, creating severe memory bottlenecks. Transformers revolutionized machine learning by evaluating token relationships across entire sequences simultaneously."),
                ("QUERY KEY VALUE PROJECTIONS", "Self-attention transforms raw input embeddings into Query, Key, and Value vector matrices. Multiplying Query vectors by Key vectors generates attention scores that quantify semantic relationships between words."),
                ("SOFTMAX WEIGHT SCALING", "Raw attention scores are scaled by the square root of key dimensions and passed through a Softmax function. This produces normalized probability weights highlighting relevant contextual tokens for each word."),
                ("MULTI HEAD PARALLEL ATTENTION", "Multi-head attention executes self-attention across distinct linear projection subspaces in parallel. This allows neural networks to track multiple relationship types, such as grammar, syntax, and long-range coreference."),
                ("POSITIONAL EMBEDDING INJECTION", "Because self-attention operates on token sets without inherent order, positional encodings are added to input vectors. Sinusoidal or Rotary Positional Embeddings inform models of precise word sequence locations."),
                ("GPU PARALLELIZATION ACCELERATION", "Matrix multiplications across attention layers map seamlessly onto modern GPU Tensor Cores. Parallel computation enables training frontier models containing hundreds of billions of parameters."),
                ("ATTENTION LATENCY QUADRATIC COST", "Standard self-attention computational complexity scales quadratically with context length. FlashAttention algorithms optimize memory access patterns to handle expanded context windows efficiently."),
                ("FEED FORWARD DENSE LAYERS", "After self-attention aggregation, token representations pass through dense feed-forward networks. These residual layers store factual knowledge and refine feature representations before output generation."),
                ("LAYER NORMALIZATION RESIDUALS", "Residual skip connections and Layer Normalization stabilize gradient flows during deep network training. Normalized activations prevent exploding or vanishing gradients in massive neural architectures."),
                ("FOUNDATION OF MODERN AI", "Mastering self-attention mechanics provides essential insight into large language models, vision transformers, and multi-modal agents reshaping technological innovation globally."),
            ],
            # Short spec
            "How Transformer Self-Attention Works #Shorts | FutureTech AI Pulse",
            "Visual step-by-step explainer of Query, Key, Value matrices and multi-head self-attention.",
            "Transformers process whole sentences in parallel using self-attention. Query, Key, and Value matrices compute contextual weights across tokens simultaneously. Subscribe to FutureTech AI Pulse for clear AI concept breakdowns.",
            [
                ("TRANSFORMER PARALLEL PROCESSING", "Self-attention evaluates all tokens simultaneously instead of word-by-word."),
                ("QUERY KEY VALUE MATRICES", "Multiplies Query and Key vectors to calculate exact semantic attention scores."),
                ("MULTI HEAD ATTENTION LAYERS", "Multiple attention heads track syntax, grammar, and long-range facts in parallel."),
                ("GPU TENSOR CORE SPEED", "Matrix operations scale natively across modern parallel GPU clusters."),
                ("@FUTURETECHAI PULSE", "Subscribe for step-by-step educational AI masterclasses!"),
            ]
        ),
        # Slot 4: workflow_swap
        (
            "agentic_ai_decision_loops",
            "Agentic AI & Autonomous Decision Loops (Full Masterclass) | FutureTech AI Pulse",
            "How autonomous software agents plan, call external API tools, evaluate outputs, and self-correct.",
            "Autonomous AI agents extend model capabilities beyond passive text generation into active workflow execution. By combining planning algorithms, external tool execution, and reflection loops, agents accomplish complex multi-step technical objectives independently.",
            [
                ("BEYOND PASSIVE CHAT", "Traditional language models generate text in response to isolated prompts. Agentic AI frameworks grant models agency, enabling them to formulate step-by-step plans, execute external code, and verify intermediate results."),
                ("THE REACT FRAMEWORK LOOP", "Reasoning and Acting frameworks operate through structured iterations of Thought, Action, and Observation. The agent analyzes context, selects appropriate tools, executes actions, and evaluates output feedback."),
                ("TOOL USE & API INTEGRATION", "Agents interface with external environments through structured tool definitions. Function calling specs allow models to query databases, execute Python code, browse web documentation, and invoke external APIs."),
                ("MEMORY & STATE PERSISTENCE", "Effective agents maintain persistent memory across execution cycles. Combining short-term scratchpad context with long-term vector database recall ensures context retention across multi-turn workflows."),
                ("REFLECTION & SELF CORRECTION", "When tool execution returns errors or unexpected outputs, self-reflection loops prompt the agent to analyze failure causes, adjust internal assumptions, and re-attempt actions with corrected parameters."),
                ("MULTI AGENT COLLABORATION", "Complex enterprise pipelines deploy multi-agent teams where specialized sub-agents handle specific tasks like code generation, security auditing, and test execution under a coordinator agent."),
                ("SANDBOXED EXECUTION ENVIRONMENTS", "Executing LLM-generated code requires strict air-gapped sandboxes. Containerized execution prevents unauthorized system access, memory leaks, and unintended external network calls."),
                ("HUMAN IN THE LOOP GUARDS", "Critical or destructive actions, such as database writes or financial transactions, trigger human-in-the-loop approval checkpoints. Safety guardrails maintain human oversight on high-stakes tasks."),
                ("MEASURING AGENT EVALUATION", "Evaluate agent reliability using task completion benchmarks, token efficiency metrics, and tool execution error rates. Systematic testing identifies workflow bottlenecks before production deployment."),
                ("THE FUTURE OF SOFTWARE", "Agentic AI architectures represent a fundamental evolution in software engineering, transitioning code from static script execution to goal-driven autonomous systems."),
            ],
            # Short spec
            "Agentic AI & Autonomous Decision Loops #Shorts | FutureTech AI Pulse",
            "How AI agents plan, run API tools, inspect outputs, and self-correct workflow errors.",
            "Agentic AI transforms LLMs from text generators into autonomous problem solvers. Agents plan steps, invoke API tools, and self-correct when errors occur. Follow FutureTech AI Pulse for agentic engineering insights.",
            [
                ("AGENTIC DECISION LOOPS", "Agents move beyond chat by planning, taking action, and evaluating results."),
                ("REASONING & ACTION STEPS", "Iterates through Thought, Tool Action, and Result Observation cycles."),
                ("SELF CORRECTION LOOPS", "Automatically analyzes execution errors and retries corrected actions."),
                ("AIR GAPPED SANDBOX SAFETY", "Executes agent code inside isolated containers with human review guards."),
                ("@FUTURETECHAI PULSE", "Subscribe for daily autonomous AI engineering breakdowns!"),
            ]
        ),
        # Slot 5: signal_vs_noise
        (
            "evaluating_ai_benchmarks_accurately",
            "Evaluating AI Benchmarks Without Hype (Full Masterclass) | FutureTech AI Pulse",
            "How engineering teams inspect test datasets, detect benchmark contamination, and measure real accuracy.",
            "Marketing claims around new AI models frequently highlight record benchmark scores. However, dataset contamination, cherry-picked prompt templates, and unrealistic test conditions can skew public perception. Learn how to evaluate AI models objectively.",
            [
                ("THE BENCHMARK MARKETING HYPE", "Model announcements regularly celebrate breaking state-of-the-art benchmark thresholds. For software engineers and enterprise buyers, raw benchmark scores rarely translate directly into production reliability."),
                ("BENCHMARK DATASET CONTAMINATION", "When evaluation test questions leak into internet pre-training corpora, models memorize correct answers instead of mastering underlying reasoning. Contamination creates inflated test performance scores."),
                ("EVALUATE ON DOMAIN DATASETS", "Never evaluate candidate models exclusively on generic public benchmarks like MMLU or GSM8K. Construct private validation datasets reflecting your exact domain vocabulary, messy inputs, and edge cases."),
                ("PROMPT SENSITIVITY VARIANCE", "Minor wording changes or few-shot example ordering can shift model accuracy significantly. Standardize evaluation prompts across competing models to ensure rigorous, unbiased benchmarking."),
                ("LLM AS A JUDGE METHODOLOGY", "Deploy strong frontier models to grade output quality using structured rubrics. Automated judge evaluations allow rapid, scalable scoring across thousands of candidate test responses."),
                ("HUMAN EXPERT ANNOTATION", "Validate automated judge evaluations by running periodic blind human expert audits. Alignment between human preference scores and automated metrics confirms evaluation rubric accuracy."),
                ("MEASURE LATENCY COST TRADEOFFS", "High accuracy is useless if response generation exceeds latency limits or token budgets. Graph accuracy against inference latency and API cost to identify optimal model choices for your throughput."),
                ("LOG REAL PRODUCTION FAILURES", "Capture real user queries, edge-case failures, and negative feedback in a continuous evaluation dataset. Grounding benchmarks in real production friction ensures continuous system optimization."),
                ("RIGOROUS A B EXPERIMENTATION", "Run shadow deployments or side-by-side A/B tests before switching production model backends. Real user interaction telemetry provides definitive verification of performance upgrades."),
                ("GROUNDED ENGINEERING MINDSET", "Focusing on domain-specific evaluation, cost-latency trade-offs, and continuous monitoring allows engineering teams to cut through launch hype and build durable AI products."),
            ],
            # Short spec
            "Evaluating AI Benchmarks Without Hype #Shorts | FutureTech AI Pulse",
            "How to detect benchmark contamination and evaluate LLM performance on real domain data.",
            "Raw AI benchmark scores rarely match production accuracy. Test models on private domain data, measure prompt sensitivity, and balance accuracy against latency. Subscribe to FutureTech AI Pulse for grounded AI analysis.",
            [
                ("CUT THROUGH BENCHMARK HYPE", "Generic test scores rarely reflect real-world enterprise production performance."),
                ("BENCHMARK DATASET CONTAMINATION", "Pre-training data leaks can cause models to memorize test answers."),
                ("TEST PRIVATE DOMAIN DATA", "Always evaluate competing models on your own messy business inputs."),
                ("BALANCE LATENCY & COST", "Measure response speed and token cost alongside raw task accuracy."),
                ("@FUTURETECHAI PULSE", "Subscribe for objective, hype-free AI engineering analysis!"),
            ]
        ),
    ]

    seed_offset = int(hashlib.md5(run_id.encode()).hexdigest(), 16)
    attempt = 0
    while True:
        idx = (seed_offset + slot_index + attempt) % len(base_topics)
        topic_key, l_title, l_desc, l_script, l_beats, s_title, s_desc, s_script, s_beats = base_topics[idx]
        unique_key = f"{topic_key}_{run_id}_{slot_index + 1}"
        if topic_key not in used_keys and unique_key not in used_keys:
            break
        attempt += 1
        if attempt > 50:
            unique_key = f"{topic_key}_{run_id}_{slot_index + 1}_{attempt}"
            break

    long_single = SingleVideoSpec(
        title=l_title,
        summary_description=l_desc,
        spoken_script=l_script,
        thumb_prompt="cybernetic supercomputer matrix glowing cyan neural network 8k render",
        beats=[VideoBeat(headline=h, subtext=s) for h, s in l_beats]
    )
    short_single = SingleVideoSpec(
        title=s_title,
        summary_description=s_desc,
        spoken_script=s_script,
        thumb_prompt="humanoid robot dark cyber neon tech background 8k render",
        beats=[VideoBeat(headline=h, subtext=s) for h, s in s_beats]
    )

    return {
        "topic_key": unique_key,
        "long_spec": long_single.model_dump(),
        "short_spec": short_single.model_dump(),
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
        f"You are an elite YouTube AI content creator producing two videos for @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n\n"
        "REQUIREMENTS FOR LONG-FORM VIDEO (long_spec):\n"
        "- Widescreen 16:9 masterclass video.\n"
        "- Title ending with ' | FutureTech AI Pulse', accurate, high-CTR, under 95 chars (do NOT make false minute claims).\n"
        "- Spoken script MUST be a comprehensive educational breakdown containing 420 to 500 words total.\n"
        "- Provide 10 to 12 detailed visual beats. Each beat MUST contain 38 to 45 words of detailed educational narration.\n\n"
        "REQUIREMENTS FOR SHORT VIDEO (short_spec):\n"
        "- Vertical 9:16 Short.\n"
        "- Title ending with ' #Shorts | FutureTech AI Pulse', under 90 chars.\n"
        "- Spoken script MUST contain 110 to 130 words (~50 seconds spoken audio).\n"
        "- Provide 5 to 6 concise visual beats (15 to 22 words per beat).\n\n"
        "Return ONLY a valid JSON object matching the requested schema."
    )
    
    gemini_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-1.5-pro"]
    for g_model in gemini_models:
        try:
            response = client.models.generate_content(
                model=g_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DualVideoSpec,
                    temperature=0.7,
                ),
            )
            parsed = DualVideoSpec.model_validate_json(response.text or "{}")
            data = parsed.model_dump()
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
    
    if edge_tts:
        for attempt in range(5):
            try:
                voice_to_use = neural_voices[(slot_index + attempt) % len(neural_voices)]
                communicate = edge_tts.Communicate(speech_text, voice_to_use, rate="+2%", pitch="-1Hz")
                asyncio.run(communicate.save(str(audio_path)))
                if audio_path.exists() and audio_path.stat().st_size > 1000:
                    return
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1}/5 note: {e}")

    # Fallback to gTTS
    try:
        tts = gTTS(text=script_text, lang=lang)
        tts.save(str(audio_path))
        if audio_path.exists() and audio_path.stat().st_size > 1000:
            return
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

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

    # Source 2: Unsplash Tech Photo Fallback
    if base_img is None:
        stock_photos = [
            "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
            "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
            "https://images.unsplash.com/photo-1677442136019-21780efad99a",
            "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5"
        ]
        photo_url = f"{random.choice(stock_photos)}?auto=format&fit=crop&w={width}&h={height}&q=80"
        try:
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

    # Gradient Overlay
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

    # Glowing Outer Frame
    border_color = (250, 204, 21) if "LESSON" in badge_text.upper() or "MASTERCLASS" in badge_text.upper() else (56, 189, 248)
    draw.rectangle([(12, 12), (width-12, height-12)], outline=border_color, width=8)

    badge_font = load_font(38 if is_short else 44, bold=True)
    title_font = load_font(52 if is_short else 64, bold=True)
    cta_font = load_font(32 if is_short else 38, bold=True)

    clean_badge = sanitize_text(badge_text).upper()
    clean_title = sanitize_text(title_text)

    if is_short:
        draw.rectangle([(50, 140), (1030, 260)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 172), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(50, 1100), (1030, 1740)], fill=(10, 15, 30, 150), outline=border_color, width=6)
        
        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 16:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 1140
        for idx, line in enumerate(lines[:6]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (56, 189, 248)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 85

        draw.rectangle([(50, 1760), (1030, 1860)], fill=(16, 185, 129, 245))
        draw.text((120, 1790), "WATCH NOW | 100% EXPLAINED", fill=(255, 255, 255), font=cta_font)

    else:
        draw.rectangle([(60, 45), (680, 145)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=4)
        draw.text((90, 70), f"🔥 {clean_badge}", fill=(255, 255, 255), font=badge_font)

        right_badge_text = "🎓 2026 MASTERCLASS" if "MASTERCLASS" in clean_badge or "LESSON" in clean_badge else "⚡ BREAKING REPORT"
        draw.rectangle([(720, 45), (1220, 145)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((750, 70), right_badge_text, fill=(255, 255, 255), font=badge_font)

        draw.rectangle([(60, 170), (1220, 660)], fill=(10, 15, 30, 140), outline=border_color, width=6)

        words = clean_title.split()
        lines, current_line = [], []
        for word in words:
            current_line.append(word)
            if len(" ".join(current_line)) > 20:
                lines.append(" ".join(current_line[:-1]))
                current_line = [word]
        if current_line:
            lines.append(" ".join(current_line))

        y_off = 200
        for idx, line in enumerate(lines[:5]):
            safe_line = sanitize_text(line)
            for dx, dy in [(-3,-3), (3,-3), (-3,3), (3,3), (0,4), (0,-4), (4,0), (-4,0)]:
                draw.text((90+dx, y_off+dy), safe_line, fill=(0, 0, 0), font=title_font)
            text_color = (250, 204, 21) if idx % 2 == 0 else (255, 255, 255)
            draw.text((90, y_off), safe_line, fill=text_color, font=title_font)
            y_off += 85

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
    beat_idx: int = 0
) -> Image.Image:
    is_short = (height > width)
    
    # Try fetching AI stock photo
    stock_tech_photos = [
        "https://images.unsplash.com/photo-1620712943543-bcc4688e7485",
        "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe",
        "https://images.unsplash.com/photo-1677442136019-21780efad99a",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5",
        "https://images.unsplash.com/photo-1558494949-ef010cbdcc31",
        "https://images.unsplash.com/photo-1518770660439-4636190af475"
    ]
    img = None
    photo_url = f"{stock_tech_photos[beat_idx % len(stock_tech_photos)]}?auto=format&fit=crop&w={width}&h={height}&q=80"
    try:
        res = requests.get(photo_url, timeout=5)
        if res.status_code == 200 and len(res.content) > 5000:
            with open("beat_bg_temp.png", "wb") as f:
                f.write(res.content)
            img = Image.open("beat_bg_temp.png").convert("RGB").resize((width, height))
    except Exception:
        pass

    if img is None:
        img = generate_procedural_background(width, height, headline)

    # Ken Burns Continuous Motion Zoom & Pan Effect
    scale = 1.0 + 0.15 * progress
    w_scaled, h_scaled = int(width * scale), int(height * scale)
    resized = img.resize((w_scaled, h_scaled), Image.LANCZOS)
    crop_x = int(((w_scaled - width) // 2) + (20 * progress))
    crop_y = int(((h_scaled - height) // 2) + (15 * progress))
    cropped = resized.crop((crop_x, crop_y, crop_x + width, crop_y + height)).convert("RGBA")

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Animated HUD Scanline
    scan_y = int((progress * height * 1.5) % height)
    draw.line([(0, scan_y), (width, scan_y)], fill=(56, 189, 248, 80), width=2)

    title_font = load_font(48 if is_short else 56, bold=True)
    body_font = load_font(34 if is_short else 38, bold=False)
    tag_font = load_font(26 if is_short else 30, bold=True)
    small_font = load_font(20 if is_short else 24, bold=False)

    # Top Pill Badge
    top_badge_y = 120 if is_short else 45
    draw.rounded_rectangle([60, top_badge_y, width - 60, top_badge_y + 75], radius=16, fill=(30, 41, 59, 235), outline=accent_hex, width=3)
    draw.text((90, top_badge_y + 22), f"FUTURETECH AI  •  {format_name.upper()}", fill="#F8FAFC", font=tag_font)
    
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 90 - (s_bbox[2] - s_bbox[0]), top_badge_y + 22), step_label, fill=accent_hex, font=tag_font)

    # AI Content Disclaimer Badge
    draw.rounded_rectangle([width - 320 if is_short else width - 360, 40, width - 60, 95], radius=10, fill=(15, 23, 42, 220), outline=(244, 63, 94), width=2)
    draw.text((width - 300 if is_short else width - 340, 56), "[AI-GENERATED CONTENT]", fill=(244, 63, 94), font=load_font(18, bold=True))

    # Center Glass Card
    card_top = 1100 if is_short else 180
    card_bottom = 1720 if is_short else height - 160
    draw.rounded_rectangle([60, card_top, width - 60, card_bottom], radius=24, fill=(10, 15, 30, 220), outline=accent_hex, width=4)

    # Beat Headline
    y = card_top + 45
    for line in wrap_text(draw, headline.upper(), title_font, width - 180):
        for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2), (0,3), (0,-3)]:
            draw.text((100+dx, y+dy), line, fill=(0, 0, 0), font=title_font)
        draw.text((100, y), line, fill="#FACC15", font=title_font)
        y += 62

    y += 20
    # Active Phrase Word Highlighting
    subtext_clean = sanitize_text(subtext)
    words = subtext_clean.split()
    total_words = max(len(words), 1)
    active_idx = int(progress * total_words)

    max_line_w = width - 200
    curr_line_words = []
    line_y = y
    
    for w_idx, word in enumerate(words):
        curr_line_words.append((w_idx, word))
        trial_str = " ".join([w for _, w in curr_line_words])
        bbox = draw.textbbox((0, 0), trial_str, font=body_font)
        if (bbox[2] - bbox[0]) > max_line_w:
            curr_line_words.pop()
            # Draw line
            x_pos = 100
            for i_idx, w_text in curr_line_words:
                color = (250, 204, 21) if i_idx <= active_idx else (255, 255, 255)
                for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2)]:
                    draw.text((x_pos+dx, line_y+dy), w_text + " ", fill=(0, 0, 0), font=body_font)
                draw.text((x_pos, line_y), w_text + " ", fill=color, font=body_font)
                w_bbox = draw.textbbox((0, 0), w_text + " ", font=body_font)
                x_pos += (w_bbox[2] - w_bbox[0])
            line_y += 48
            curr_line_words = [(w_idx, word)]

    if curr_line_words:
        x_pos = 100
        for i_idx, w_text in curr_line_words:
            color = (250, 204, 21) if i_idx <= active_idx else (255, 255, 255)
            for dx, dy in [(-2,-2), (2,-2), (-2,2), (2,2)]:
                draw.text((x_pos+dx, line_y+dy), w_text + " ", fill=(0, 0, 0), font=body_font)
            draw.text((x_pos, line_y), w_text + " ", fill=color, font=body_font)
            w_bbox = draw.textbbox((0, 0), w_text + " ", font=body_font)
            x_pos += (w_bbox[2] - w_bbox[0])

    # End Screen Subscribe CTA Banner (Only on last beat)
    if is_last_beat:
        cta_y = card_bottom - 80
        draw.rounded_rectangle([80, cta_y, width - 80, cta_y + 60], radius=12, fill=(56, 189, 248, 240))
        draw.text((120, cta_y + 15), "SUBSCRIBE TO FUTURETECH AI PULSE FOR DAILY LESSONS", fill=(15, 23, 42), font=load_font(22, bold=True))

    # Bottom Moving Progress Bar
    bar_y = height - 20
    draw.rectangle([(0, bar_y), (int(width * progress), bar_y + 12)], fill=(56, 189, 248))

    final_frame = Image.alpha_composite(cropped, overlay).convert("RGB")
    return final_frame

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height, fps = (1080, 1920, 24) if is_short else (1920, 1080, 24)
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
                    format_name=spec.get("format_name", "AI Masterclass"),
                    headline=beat["headline"],
                    subtext=beat["subtext"],
                    accent_hex=spec.get("accent", "#38BDF8"),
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
        raise RuntimeError("ffmpeg binary was not found on PATH or imageio_ffmpeg package.")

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

    if not build or not Credentials:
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
    print("======================================================================")
    print("🚀 STARTING DAILY 5-SLOT DUAL VIDEO AUTOMATION (5 LONGS + 5 SHORTS)")
    print("======================================================================")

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

        slot_key = spec.get("topic_key", f"slot_{idx+1}_{run_id}")
        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        long_spec = spec["long_spec"]
        short_spec = spec["short_spec"]

        # 1. GENERATE LONG-FORM MASTERCLASS VIDEO (16:9 Widescreen, 3.5+ Mins)
        print(f"\n--- 1. Generating Long-Form Masterclass (16:9, 3.5+ Mins) ---")
        long_dir = slot_dir / "long_video"
        long_dir.mkdir(parents=True, exist_ok=True)

        long_audio_path = long_dir / "voiceover.mp3"
        generate_voiceover_mp3(long_spec["spoken_script"], long_audio_path, slot_index=idx)
        long_duration = get_audio_duration_seconds(long_audio_path)

        long_silent_path = long_dir / "silent.mp4"
        render_silent_video(long_spec, long_silent_path, disclosure, long_duration, is_short=False)

        long_final_mp4 = long_dir / "video.mp4"
        mux_voiceover_into_mp4(long_silent_path, long_audio_path, long_final_mp4)

        long_thumb_path = long_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=long_spec["title"],
            badge_text=fmt["name"],
            visual_prompt=long_spec.get("thumb_prompt", "supercomputer cyber matrix 8k"),
            is_short=False,
            output_file=str(long_thumb_path)
        )

        long_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 LONG] Uploading '{long_spec['title']}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=long_spec["title"],
                    description=long_spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=long_thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # 2. GENERATE YOUTUBE SHORT VIDEO (9:16 Vertical, ~50s)
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, ~50s) ---")
        short_dir = slot_dir / "short_video"
        short_dir.mkdir(parents=True, exist_ok=True)

        short_audio_path = short_dir / "voiceover.mp3"
        generate_voiceover_mp3(short_spec["spoken_script"], short_audio_path, slot_index=idx+1)
        short_duration = get_audio_duration_seconds(short_audio_path)

        short_silent_path = short_dir / "silent.mp4"
        render_silent_video(short_spec, short_silent_path, disclosure, short_duration, is_short=True)

        short_final_mp4 = short_dir / "video.mp4"
        mux_voiceover_into_mp4(short_silent_path, short_audio_path, short_final_mp4)

        short_thumb_path = short_dir / "thumbnail.png"
        generate_thumbnail(
            title_text=short_spec["title"],
            badge_text=fmt["name"],
            visual_prompt=short_spec.get("thumb_prompt", "cybernetic robot head cyan neon 8k"),
            is_short=True,
            output_file=str(short_thumb_path)
        )

        short_video_id = None
        if youtube_client is not None:
            try:
                print(f"🚀 [Slot {idx + 1}/5 SHORT] Uploading '{short_spec['title']}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=short_spec["title"],
                    description=short_spec["summary_description"],
                    privacy_status=privacy_status,
                    thumbnail_path=short_thumb_path
                )
                print(f"🎉 [Slot {idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"⚠️ [Slot {idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": slot_key,
            "long_title": long_spec["title"],
            "short_title": short_spec["title"],
            "format_key": fmt["key"],
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "long_youtube_id": long_video_id,
            "short_youtube_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_spec["title"])
        used_keys.add(slot_key)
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
