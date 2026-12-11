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
    topic_key: str = Field(description="Unique snake_case topic identifier")
    long_title: str = Field(description="YouTube title for long video ending with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars")
    short_title: str = Field(description="YouTube title for short video ending with ' #Shorts | FutureTech AI Pulse', under 90 chars")
    summary_description: str = Field(description="2-3 sentence educational description")
    long_script: str = Field(description="Full 3.5-minute spoken script (~420-500 words)")
    short_script: str = Field(description="Snappy 50-second spoken script (~110-130 words)")
    long_beats: list[VideoBeat] = Field(min_length=10, max_length=12)
    short_beats: list[VideoBeat] = Field(min_length=5, max_length=6)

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

def build_viral_tags(topic_text: str, is_short: bool = False) -> list[str]:
    base_tags = [
        "FutureTech AI Pulse", "Artificial Intelligence", "AI News", "Machine Learning", 
        "Tech Explainer", "Software Engineering", "AI Tools", "Tech Innovation"
    ]
    if is_short:
        base_tags.extend(["Shorts", "Tech Shorts", "AI Shorts", "Viral Tech"])
    else:
        base_tags.extend(["Full Masterclass", "AI Masterclass", "Deep Dive", "Tech Tutorial", "AI Architecture"])
    
    words = re.findall(r'[A-Za-z]{3,}', topic_text)
    for w in words:
        w_cap = w.capitalize()
        if w_cap not in base_tags and len(base_tags) < 15:
            base_tags.append(w_cap)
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
        # Topic 1
        (
            "why_rag_chunking_matters",
            "Why Bad Chunking Breaks RAG Answers (Full Masterclass) | FutureTech AI Pulse",
            "Why Bad Chunking Breaks RAG Answers #Shorts | FutureTech AI Pulse",
            "Deep dive into retrieval-augmented generation chunking boundaries, vector overlap, and document indexing best practices.",
            ("Welcome to FutureTech AI Pulse. Today we are conducting a complete masterclass breakdown on Retrieval-Augmented Generation, specifically focusing on why document chunking is the single most critical factor in system accuracy. "
             "When teams build RAG applications using large language models, they often spend weeks tuning prompts, comparing vector database providers, or upgrading embedding models. However, benchmark evaluations show that poor document chunking creates a hard ceiling on retrieval precision that no model upgrade can fix. "
             "When a source document is sliced mid-sentence or mid-rule, vital qualifying context is permanently severed. If a safety policy states that action A is prohibited unless condition B is met, splitting that sentence across two separate chunks means the retriever may fetch the prohibition without the exception clause. "
             "To solve this engineering challenge, leading AI architecture teams use semantic chunking rather than fixed character counts. Semantic chunking respects paragraph headers, markdown section boundaries, and syntax trees. "
             "Furthermore, incorporating overlapping sliding windows of 15 to 20 percent ensures that boundary keywords are represented in adjacent vectors. "
             "When building production AI systems, always inspect retrieved passages before passing them to the generator. Require strict source citation markers in prompt instructions so the model abstains when retrieved context is ambiguous. "
             "Subscribe to FutureTech AI Pulse for daily, grounded AI engineering masterclasses without the hype."),
            ("Why do RAG applications hallucinate even with expensive vector databases? The answer is bad document chunking! "
             "When you split documents by fixed character counts, crucial context gets cut mid-sentence. "
             "If a legal policy says 'action is allowed only under condition X', a bad chunk split leaves out condition X entirely! "
             "To fix this, implement semantic header chunking with 15% sliding overlaps and enforce strict source citations in your prompt instructions. "
             "Subscribe to FutureTech AI Pulse for practical AI engineering breakdowns!"),
            [
                ("CHUNK BOUNDARIES MATTER", "Splitting mid-sentence destroys vital rules."),
                ("RETRIEVAL SETS THE CEILING", "No prompt fix compensates for broken chunks."),
                ("THE MID-SENTENCE TRAP", "Cutting context strips critical qualifiers."),
                ("SEMANTIC HEADER CHUNKING", "Group vectors by logical document sections."),
                ("SLIDING OVERLAP WINDOWS", "Maintain 15% overlap across chunk edges."),
                ("INSPECT RETRIEVED CONTEXT", "Log exact passages before generator calls."),
                ("ENFORCE SOURCE CITATIONS", "Require models to point to exact chunks."),
                ("EVALUATE RETRIEVAL RECALL", "Test chunk boundaries against edge cases."),
                ("REDUCE HALLUCINATIONS", "Clean context yields grounded responses."),
                ("@FUTURETECHAI PULSE", "Subscribe for practical AI masterclasses.")
            ],
            [
                ("BAD CHUNKING BREAKS RAG", "Cutting text mid-sentence ruins accuracy."),
                ("CONTEXT GETS SEVERED", "Rules lose crucial qualifiers across splits."),
                ("USE SEMANTIC OVERLAPS", "Maintain 15% sliding windows on edges."),
                ("REQUIRE CITATIONS", "Force models to prove facts from chunks."),
                ("@FUTURETECHAI PULSE", "Subscribe for practical AI engineering!")
            ]
        ),
        # Topic 2
        (
            "ai_launch_evaluation_checklist",
            "3 Checks Before Adopting a New AI Model (Full Masterclass) | FutureTech AI Pulse",
            "3 Checks Before Adopting a New AI Model #Shorts | FutureTech AI Pulse",
            "A structured engineering guide to evaluating new AI releases for reliability, latency traps, rate limits, and data retention.",
            ("Welcome to FutureTech AI Pulse. In this masterclass guide, we examine the three essential verification checks every developer and enterprise team must execute before integrating a newly announced AI tool or model release into production. "
             "Every week brings polished launch demos and impressive benchmark charts. However, marketing claims rarely reflect real-world performance under noisy, unstructured inputs. "
             "Step one is reliability and latency testing under real load. Test the model against your messiest production edge cases, non-English phrasing, and malformed inputs rather than curated evaluation prompts. Measure p99 latency spikes and token processing throughput. "
             "Step two is inspecting rate limits, token quotas, and scaling pricing tiers. A model that performs well during small prototype runs may become cost-prohibitive or hit API concurrency throttles when deployed to thousands of daily active users. "
             "Step three is auditing data retention and privacy policies. Verify whether user inputs are logged for model retraining, where server infrastructure is hosted, and whether enterprise zero-retention guarantees are available. "
             "Systematic evaluation prevents costly infrastructure rewrites and security vulnerabilities down the line. Subscribe to FutureTech AI Pulse for rigorous, grounded AI technology updates."),
            ("New AI releases arrive every week with incredible demos, but will they work in your production system? "
             "Here are three essential checks before adopting any new AI tool! "
             "First, test reliability on messy real inputs and measure p99 latency spikes. "
             "Second, calculate API costs at scale and review rate limit concurrency caps. "
             "Third, audit data retention policies to ensure user data isn't logged for retraining! "
             "Subscribe to FutureTech AI Pulse for daily practical AI adoption guides!"),
            [
                ("EVALUATE BEFORE ADOPTING", "Look past marketing demos to real performance."),
                ("1. REAL-WORLD LATENCY", "Measure p99 latency on noisy production data."),
                ("TEST UNSTRUCTURED INPUTS", "Expose edge cases early in testing."),
                ("2. COST & RATE CAPS", "Calculate token pricing at full user scale."),
                ("CHECK API THROTTLING", "Avoid concurrency bottlenecks in production."),
                ("3. DATA PRIVACY AUDIT", "Confirm zero-retention rules for user data."),
                ("VERIFY RETRAINING RULES", "Ensure proprietary code stays private."),
                ("BUILD HARD FALLBACKS", "Maintain secondary model routes for downtime."),
                ("MEASURE ACCURACY GOALS", "Track factual accuracy against ground truth."),
                ("@FUTURETECHAI PULSE", "Subscribe for steady AI technology guides.")
            ],
            [
                ("3 CHECKS BEFORE AI ADOPTION", "Verify reliability before deploying."),
                ("1. TEST REAL EDGE CASES", "Measure p99 latency on messy data."),
                ("2. CHECK SCALING COSTS", "Calculate API token pricing at full scale."),
                ("3. PRIVACY & RETENTION", "Confirm user data is not used for retraining."),
                ("@FUTURETECHAI PULSE", "Subscribe for grounded AI engineering!")
            ]
        ),
        # Topic 3
        (
            "embeddings_semantic_search_basics",
            "How Vector Embeddings Power Semantic Search (Full Masterclass) | FutureTech AI Pulse",
            "How Vector Embeddings Power Semantic Search #Shorts | FutureTech AI Pulse",
            "Master the core mathematical and conceptual foundations of vector embeddings, high-dimensional spaces, and semantic search.",
            ("Welcome to FutureTech AI Pulse. In this educational lesson, we break down the foundational engineering principles of high-dimensional vector embeddings and semantic search systems. "
             "Traditional keyword search relies on matching exact text tokens. While effective for specific part numbers or code identifiers, keyword matching fails when users search using synonyms, natural language questions, or different languages. "
             "Vector embeddings resolve this limitation by converting text, audio, or images into mathematical dense vectors in a high-dimensional space. "
             "When two sentences share similar semantic meaning—even if they use completely different vocabulary—their vector representations lie close together in vector space. "
             "Distance metrics like cosine similarity or dot product allow vector search engines to quickly retrieve conceptually related items from millions of indexed records in milliseconds. "
             "However, pure vector search can produce false positive semantic matches. Combining dense vector retrieval with keyword sparse search—known as hybrid search—produces the highest retrieval accuracy for real-world software applications. "
             "Subscribe to FutureTech AI Pulse for step-by-step masterclasses on core artificial intelligence concepts."),
            ("How does semantic search understand meaning without matching exact keywords? "
             "The secret is high-dimensional vector embeddings! "
             "Embeddings transform text into mathematical vectors where conceptually similar ideas sit close together in vector space. "
             "By calculating distance metrics like cosine similarity, vector databases find related answers in milliseconds even if different words are used! "
             "Combine vector search with keyword matching for optimal hybrid search. "
             "Subscribe to FutureTech AI Pulse for core AI concepts made simple!"),
            [
                ("BEYOND KEYWORD SEARCH", "Match concepts and meaning, not just words."),
                ("TEXT TO DENSE VECTORS", "Numerical coordinates in high-dimensional space."),
                ("COSINE SIMILARITY", "Measure distance between semantic meanings."),
                ("CONCEPTUAL NEIGHBORS", "Synonyms locate near each other in vector space."),
                ("SUB-SECOND RETRIEVAL", "Query millions of vectors in milliseconds."),
                ("THE HYBRID SEARCH EDGE", "Combine sparse keywords with dense vectors."),
                ("REDUCE FALSE MATCHES", "Rerank vector results using cross-encoders."),
                ("INDEXING SCALABILITY", "Use ANN algorithms like HNSW for scale."),
                ("SEMANTIC REASONING", "Power modern AI search and recommendation."),
                ("@FUTURETECHAI PULSE", "Subscribe for step-by-step AI lessons.")
            ],
            [
                ("HOW EMBEDDINGS WORK", "Vectors capture semantic meaning."),
                ("DISTANCE = SIMILARITY", "Related concepts cluster close together."),
                ("COSINE SIMILARITY SEARCH", "Sub-second retrieval across millions of items."),
                ("HYBRID SEARCH IS BEST", "Combine keywords with vector similarity."),
                ("@FUTURETECHAI PULSE", "Subscribe for core AI breakdowns!")
            ]
        ),
        # Topic 4
        (
            "context_engineering_fundamentals",
            "Why Context Engineering Shapes AI Accuracy (Full Masterclass) | FutureTech AI Pulse",
            "Why Context Engineering Shapes AI Accuracy #Shorts | FutureTech AI Pulse",
            "Learn how structuring context, instructions, facts, and output schemas dramatically improves LLM consistency.",
            ("Welcome to FutureTech AI Pulse. Today we explore context engineering—the discipline of designing clean, structured, and constrained prompt contexts for enterprise AI workflows. "
             "Many developers assume that model performance depends entirely on complex prompt phrasing tricks or raw parameter count. In practice, production reliability is driven by how effectively you structure the context window. "
             "A cluttered context window containing irrelevant conversational history, competing instructions, or vague guidelines increases token latency and triggers model confusion. "
             "Effective context engineering organizes input data into distinct, labeled blocks: explicit system directives, verified reference facts, negative constraints, and structured output formatting rules. "
             "By declaring exact JSON output schemas and providing concrete few-shot examples, you guide the model to generate deterministic, parseable outputs consistently. "
             "Prune unnecessary tokens from context history after every task step to keep processing fast and reliable. "
             "Subscribe to FutureTech AI Pulse for practical AI engineering techniques every day."),
            ("Why does prompt engineering fail in production? Because you need Context Engineering instead! "
             "Cluttered context history and vague instructions cause models to hallucinate and fail. "
             "Structure your context window into explicit direct rules, verified reference facts, negative constraints, and JSON schemas! "
             "Providing concrete few-shot examples and pruning old history keeps generation fast and accurate. "
             "Subscribe to FutureTech AI Pulse for practical AI engineering tips!"),
            [
                ("CONTEXT SHAPES OUTPUT", "Clean context windows drive reliable AI."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant chat history and tokens."),
                ("LABEL DATA SECTIONS", "Separate instructions, facts, and rules."),
                ("DECLARE CONSTRAINTS EARLY", "State negative rules and output format."),
                ("USE JSON SCHEMAS", "Enforce strict parseable output structures."),
                ("ADD FEW-SHOT EXAMPLES", "Show clear input-output pairs in prompt."),
                ("REDUCE PROMPT DRIFT", "Keep system instructions explicit and short."),
                ("LOWER TOKEN LATENCY", "Smaller context windows process significantly faster."),
                ("DETERMINISTIC BEHAVIOR", "Ensure repeatable outputs for software pipelines."),
                ("@FUTURETECHAI PULSE", "Subscribe for practical AI engineering.")
            ],
            [
                ("CONTEXT ENGINEERING 101", "Structure context for higher accuracy."),
                ("CUT CONTEXT CLUTTER", "Remove irrelevant history to reduce latency."),
                ("USE STRICT SCHEMAS", "Enforce JSON output for reliable parsing."),
                ("FEW-SHOT EXAMPLES WORK", "Guide models with clear demonstration pairs."),
                ("@FUTURETECHAI PULSE", "Subscribe for practical AI workflows!")
            ]
        ),
        # Topic 5
        (
            "safe_task_automation_steps",
            "4 Steps Before Automating AI Workflows (Full Masterclass) | FutureTech AI Pulse",
            "4 Steps Before Automating AI Workflows #Shorts | FutureTech AI Pulse",
            "A practical framework for validating manual processes, quality criteria, human review gates, and automated fallbacks.",
            ("Welcome to FutureTech AI Pulse. In this lesson, we break down the four mandatory steps every engineering team must follow before automating critical workflows using autonomous AI agents. "
             "Attempting to automate an unclear or poorly defined manual process with AI leads to chaotic failures and unmonitored errors. "
             "Step one is standardizing manual steps. Map out every input requirement, edge case decision tree, and expected output format before introducing automated LLM calls. "
             "Step two is defining objective quality criteria. Establish clear validation checks—such as schema compliance, factual grounding verification, and toxicity filters—to test outputs automatically. "
             "Step three is implementing human-in-the-loop review gates for high-stakes actions, such as sending external emails, updating database records, or initiating financial transactions. "
             "Step four is building hard fallback routes. When an AI tool fails, times out, or produces low-confidence results, your pipeline should smoothly failover to a static default or alert a human operator. "
             "Subscribe to FutureTech AI Pulse for dependable, grounded AI automation strategies."),
            ("Thinking of automating your business workflows with AI? Follow these 4 mandatory steps first! "
             "First, standardize manual steps and map out decision trees clearly. "
             "Second, define automated quality checks for schema validation and fact grounding. "
             "Third, keep human-in-the-loop review gates for critical database or external actions! "
             "Fourth, build automatic fallback routes for when API calls time out. "
             "Subscribe to FutureTech AI Pulse for reliable AI automation!"),
            [
                ("AUTOMATE WITH CONFIDENCE", "Build structured, safe AI pipelines."),
                ("1. STANDARDIZE PROCESS", "Map manual decision steps before automation."),
                ("2. OBJECTIVE QUALITY CHECKS", "Validate factual grounding and schemas."),
                ("3. HUMAN REVIEW GATES", "Keep human approval on high-stakes actions."),
                ("4. HARD FALLBACK ROUTES", "Route failures to safe static defaults."),
                ("MONITOR ACCURACY METRICS", "Track error rates and latency continuously."),
                ("PREVENT UNMONITORED DRIFT", "Audit autonomous agent actions regularly."),
                ("START WITH SMALL SCOPE", "Automate low-risk subtasks first."),
                ("SCALABLE AI PIPELINES", "Combine automation with strong guardrails."),
                ("@FUTURETECHAI PULSE", "Subscribe for dependable AI automation.")
            ],
            [
                ("4 STEPS TO SAFE AI AUTOMATION", "Build safe autonomous agent pipelines."),
                ("1. MAP MANUAL PROCESSES", "Define clear decision logic first."),
                ("2. AUTOMATE QUALITY CHECKS", "Validate factual grounding and schemas."),
                ("3. HUMAN REVIEW GATES", "Require human approval for high-risk tasks."),
                ("@FUTURETECHAI PULSE", "Subscribe for reliable AI automation!")
            ]
        )
    ]
    
    import hashlib
    seed_offset = int(hashlib.md5(run_id.encode('utf-8')).hexdigest(), 16)
    topic_tuple = base_topics[(seed_offset + slot_index) % len(base_topics)]
    
    topic_key, long_t, short_t, desc, long_script, short_script, long_beats, short_beats = topic_tuple
    
    unique_key = f"{topic_key}_{slot_index + 1}"
    return {
        "topic_key": unique_key,
        "format_key": fmt["key"],
        "format_name": fmt["name"],
        "accent": fmt["accent"],
        "long_title": long_t,
        "short_title": short_t,
        "summary_description": desc,
        "long_script": long_script,
        "short_script": short_script,
        "long_beats": [{"headline": h, "subtext": s} for h, s in long_beats],
        "short_beats": [{"headline": h, "subtext": s} for h, s in short_beats],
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
        f"You are creating a comprehensive dual video content package for @futuretechAIpulse.\n"
        f"Slot #{slot_index + 1} of 5 for run {run_id}.\n"
        f"Content format category: {fmt['name']} ({fmt['focus']}).\n"
        f"Avoid repeating these previously covered topics or angles: {avoid_list}.\n"
        "CRITICAL REQUIREMENTS:\n"
        "- long_title MUST end with ' (Full Masterclass) | FutureTech AI Pulse', under 95 chars, highly engaging and educational.\n"
        "- short_title MUST end with ' #Shorts | FutureTech AI Pulse', under 90 chars, punchy viral hook.\n"
        "- long_script MUST be a detailed 3.5-minute spoken narration script (~420-500 words total).\n"
        "- short_script MUST be a snappy 50-second spoken narration script (~110-130 words total).\n"
        "- long_beats MUST contain 10 to 12 detailed visual beats.\n"
        "- short_beats MUST contain 5 to 6 concise visual beats.\n"
        "- Tone: Accurate, calm, non-hype, practical AI engineering and educational tone."
    )
    
    gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
    for g_model in gemini_models:
        try:
            print(f"   [Slot #{slot_index + 1}] Trying Gemini API model '{g_model}'...")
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
            print(f"   ✅ Gemini ({g_model}) successfully generated dual video spec!")
            return data
        except Exception as e:
            print(f"   ⚠️ Gemini model '{g_model}' note: {e}")
            time.sleep(1)

    raise RuntimeError("All Gemini API candidate models failed or unavailable.")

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

def generate_thumbnail(
    title_text: str,
    badge_text: str,
    visual_prompt: str,
    is_short: bool = False,
    output_file: str = "thumbnail.png"
) -> str:
    import requests, urllib.parse, random
    width, height = (1080, 1920) if is_short else (1280, 720)
    print(f"Generating Catchy Thumbnail ({width}x{height}) -> {output_file}...")

    clean_visual = sanitize_text(visual_prompt)
    encoded_prompt = urllib.parse.quote(f"{clean_visual}, dark cyber aesthetic, glowing cyan neon, 8k render")
    img_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true&seed={random.randint(10000, 999999)}"

    base_img = None
    try:
        res = requests.get(img_url, timeout=8)
        if res.status_code == 200:
            temp_path = f"thumb_temp_{random.randint(100, 999)}.png"
            with open(temp_path, "wb") as f:
                f.write(res.content)
            base_img = Image.open(temp_path).convert("RGBA").resize((width, height))
            os.remove(temp_path)
    except Exception:
        base_img = None

    if base_img is None:
        base_img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
        draw_b = ImageDraw.Draw(base_img)
        for y in range(0, height, 40):
            draw_b.line([(0, y), (width, y)], fill=(56, 189, 248, 25), width=1)
        for x in range(0, width, 40):
            draw_b.line([(x, 0), (x, height)], fill=(56, 189, 248, 25), width=1)

    gradient = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(gradient)
    if is_short:
        g_draw.rectangle([(0, 0), (width, 380)], fill=(10, 15, 30, 210))
        g_draw.rectangle([(0, 1000), (width, height)], fill=(10, 15, 30, 210))
    else:
        g_draw.rectangle([(0, 0), (width, 180)], fill=(10, 15, 30, 210))
        g_draw.rectangle([(0, 480), (width, height)], fill=(10, 15, 30, 210))

    img = Image.alpha_composite(base_img, gradient).convert("RGB")
    draw = ImageDraw.Draw(img)

    border_color = (56, 189, 248) if not is_short else (244, 63, 94)
    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=border_color, width=8)

    badge_font = load_font(34 if is_short else 38, bold=True)
    title_font = load_font(52 if is_short else 60, bold=True)
    cta_font = load_font(30 if is_short else 34, bold=True)

    if is_short:
        draw.rectangle([(50, 120), (1030, 230)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
        draw.text((70, 150), f"HOT: {badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        draw.rectangle([(50, 1050), (1030, 1720)], fill=(10, 15, 30, 220), outline=border_color, width=5)
        clean_title = sanitize_text(title_text).replace(" | FutureTech AI Pulse", "").replace(" #Shorts", "")
        y = 1080
        for line in wrap_text(draw, clean_title.upper(), title_font, 920)[:5]:
            for offset_x, offset_y in [(-3, -3), (3, -3), (-3, 3), (3, 3)]:
                draw.text((80 + offset_x, y + offset_y), line, fill="#000000", font=title_font)
            draw.text((80, y), line, fill="#FACC15", font=title_font)
            y += 68

        draw.text((80, 1640), "WATCH FULL BREAKDOWN @FUTURETECHAI", fill="#38BDF8", font=cta_font)
    else:
        draw.rectangle([(60, 45), (680, 145)], fill=(244, 63, 94, 245), outline=(255, 255, 255), width=3)
        draw.text((80, 70), f"{badge_text.upper()}", fill="#FFFFFF", font=badge_font)

        draw.rectangle([(700, 45), (1220, 145)], fill=(147, 51, 234, 245), outline=(255, 255, 255), width=3)
        draw.text((720, 70), "2026 AI MASTERCLASS", fill="#FFFFFF", font=badge_font)

        draw.rectangle([(60, 480), (1220, 680)], fill=(10, 15, 30, 220), outline=border_color, width=5)
        clean_title = sanitize_text(title_text).replace(" | FutureTech AI Pulse", "").replace(" (Full Masterclass)", "")
        y = 500
        for line in wrap_text(draw, clean_title.upper(), title_font, 1120)[:2]:
            for offset_x, offset_y in [(-4, -4), (4, -4), (-4, 4), (4, 4)]:
                draw.text((80 + offset_x, y + offset_y), line, fill="#000000", font=title_font)
            draw.text((80, y), line, fill="#FFFFFF", font=title_font)
            y += 75

    img.save(output_file, "PNG")
    print(f"   High-CTR Catchy Thumbnail created: {output_file}")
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

    title_font = load_font(56, bold=True)
    body_font = load_font(36, bold=False)
    tag_font = load_font(25, bold=True)
    small_font = load_font(22, bold=False)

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
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    d_y = height - 320
    for line in wrap_text(draw, disclosure, small_font, width - 160):
        draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 30

    return img

def render_silent_video(spec: dict[str, Any], silent_video_path: Path, disclosure: str, total_duration: float, is_short: bool = False) -> None:
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 15
    beats = spec["beats"]
    frames_per_beat = max(fps * 2, math.ceil((total_duration * fps) / len(beats)))

    writer = imageio.get_writer(str(silent_video_path), fps=fps, codec="libx264", quality=8)
    try:
        for b_idx, beat in enumerate(beats):
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    format_name=spec.get("format_name", "AI MASTERCLASS"),
                    headline=beat.get("headline", ""),
                    subtext=beat.get("subtext", ""),
                    accent_hex=spec.get("accent", "#38BDF8"),
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=disclosure,
                    progress=(f_idx + 1) / frames_per_beat,
                    is_short=is_short,
                )
                # ✅ FIX 1: Convert PIL Image to NumPy array for imageio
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
        raise RuntimeError("ffmpeg binary not found. Please install imageio-ffmpeg or ffmpeg.")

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

def upload_to_youtube(youtube: Any, video_path: Path, title: str, description: str, privacy_status: str, is_short: bool = False, thumbnail_path: Path | None = None) -> str:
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
            "tags": build_viral_tags(title, is_short=is_short),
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
    print("STARTING DAILY 5-SLOT DUAL VIDEO AUTOMATION (5 LONGS + 5 SHORTS)")
    print("======================================================================")

    for idx, fmt in enumerate(CONTENT_FORMATS):
        print(f"\n----------------------------------------------------------------------")
        print(f"SLOT #{idx + 1}/5: {fmt['name']} ({fmt['focus']})")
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
                print(f"   [Slot #{idx + 1}] Gemini generation fallback ({exc})")
                spec = fallback_spec(idx, fmt, run_id, used_keys)
        else:
            spec = fallback_spec(idx, fmt, run_id, used_keys)

        slot_dir = batch_dir / f"0{idx + 1}_{fmt['key']}"
        slot_dir.mkdir(parents=True, exist_ok=True)

        # 1. RENDER & UPLOAD LONG-FORM MASTERCLASS VIDEO (16:9 WIDESCREEN)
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
                print(f"[Slot #{idx + 1}/5 LONG] Uploading '{long_title_text}' to YouTube ({privacy_status})...")
                long_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=long_final_mp4,
                    title=long_title_text,
                    description=spec["summary_description"],
                    privacy_status=privacy_status,
                    is_short=False,
                    thumbnail_path=thumb_long_path
                )
                print(f"[Slot #{idx + 1}/5 LONG] SUCCESS! Live at https://youtu.be/{long_video_id}")
            except Exception as exc:
                print(f"[Slot #{idx + 1}/5 LONG] YouTube upload failed: {exc}")

        # 2. RENDER & UPLOAD YOUTUBE SHORT (9:16 VERTICAL, <= 58s)
        print(f"\n--- 2. Generating YouTube Short (9:16 Vertical, <= 58s) ---")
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
                print(f"[Slot #{idx + 1}/5 SHORT] Uploading '{short_title_text}' to YouTube ({privacy_status})...")
                short_video_id = upload_to_youtube(
                    youtube=youtube_client,
                    video_path=short_final_mp4,
                    title=short_title_text,
                    description=f"{spec['summary_description']}\n\n#Shorts #AINews #Tech #FutureTech",
                    privacy_status=privacy_status,
                    is_short=True,
                    thumbnail_path=thumb_short_path
                )
                print(f"[Slot #{idx + 1}/5 SHORT] SUCCESS! Live at https://youtu.be/{short_video_id}")
            except Exception as exc:
                print(f"[Slot #{idx + 1}/5 SHORT] YouTube upload failed: {exc}")

        entry = {
            "slot": idx + 1,
            "topic_key": spec.get("topic_key", f"topic_{idx}"),
            "long_title": long_title_text,
            "short_title": short_title_text,
            "format_key": fmt["key"],
            "long_video_path": str(long_final_mp4),
            "short_video_path": str(short_final_mp4),
            "youtube_long_id": long_video_id,
            "youtube_short_id": short_video_id,
            "created_at": now_utc.isoformat(),
        }
        manifest.append(entry)

        recent_topics.append(long_title_text)
        used_keys.add(spec.get("topic_key", ""))
        history.append(entry)

    try:
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"Could not save video history: {exc}")

    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nALL 10 DAILY VIDEOS (5 LONGS + 5 SHORTS) PROCESSED SUCCESSFULLY! Manifest saved to {manifest_path}")


if __name__ == "__main__":
    main()
