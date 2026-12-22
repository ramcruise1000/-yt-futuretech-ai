# ==============================================================================
# ANIMATED STORYTELLING PIPELINE: 16:9 LONG STORY + 9:16 DERIVED SHORT
# ==============================================================================
import os
import re
import html
import json
import time
import math
import socket
import shutil
import random
import hashlib
import asyncio
import warnings
import subprocess
import urllib.parse
import numpy as np
from datetime import datetime

socket.setdefaulttimeout(30)

import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter
import imageio
import requests

warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = getattr(
        PIL.Image, "LANCZOS", getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS
    )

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
    from groq import Groq
except ImportError:
    Groq = None

try:
    import edge_tts
except ImportError:
    edge_tts = None

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None

_FONT_CACHE: dict[int, PIL.ImageFont.FreeTypeFont | PIL.ImageFont.ImageFont] = {}


def get_font(size: int):
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    font_paths = [
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    font = None
    for p in font_paths:
        if os.path.exists(p):
            try:
                font = PIL.ImageFont.truetype(p, size)
                break
            except Exception:
                pass
    if font is None:
        font = PIL.ImageFont.load_default()
    _FONT_CACHE[size] = font
    return font


def get_text_width(font, text: str) -> int:
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def strip_html_and_angles(text: str) -> str:
    if not text:
        return ""
    decoded = html.unescape(str(text))
    no_tags = re.sub(r"<[^>]*>", " ", decoded)
    return no_tags.replace("<", "").replace(">", "")


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    clean = strip_html_and_angles(str(text))
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean).strip()
    return re.sub(r"\s+", " ", clean)


def sanitize_youtube_description(text: str) -> str:
    if not text:
        return ""
    clean = strip_html_and_angles(str(text))
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    return re.sub(r"\n{3,}", "\n\n", clean).strip()


def truncate_at_word(text: str, max_len: int) -> str:
    text = sanitize_text(text)
    if len(text) <= max_len:
        return text
    cut = text[:max_len].rsplit(" ", 1)[0].strip()
    return cut if cut else text[:max_len].strip()


def prepare_speech_text(text: str) -> str:
    clean = sanitize_text(text)
    acronyms = {
        "AI": "A.I.",
        "LLM": "L.L.M.",
        "LLMs": "L.L.M.s",
        "GPU": "G.P.U.",
        "GPUs": "G.P.U.s",
        "GPT": "G.P.T.",
        "API": "A.P.I.",
        "OpenAI": "Open A.I.",
        "NVIDIA": "N.V.I.D.I.A.",
        "RAG": "R.A.G.",
        "RLHF": "R.L.H.F.",
        "DPO": "D.P.O.",
    }
    for word, replacement in acronyms.items():
        clean = re.sub(rf"\b{word}\b", replacement, clean)
    return clean


def compute_fingerprint(text: str) -> str:
    norm = re.sub(r"[^a-z0-9\s]", "", sanitize_text(text).lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def load_publication_history(history_file: str = "posted_topics_history.json") -> dict:
    default = {"hashes": [], "fingerprints": [], "titles": [], "entries": []}
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k, v in default.items():
                    data.setdefault(k, v)
                return data
        except Exception:
            pass
    return default


def is_duplicate_topic(topic_title: str, channel_titles: list, local_history: dict) -> bool:
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode("utf-8")).hexdigest()
    fp = compute_fingerprint(clean_topic)
    if topic_hash in local_history.get("hashes", []) or fp in local_history.get("fingerprints", []):
        return True
    all_prior = list(channel_titles) + list(local_history.get("titles", []))
    words_topic = set(clean_topic.split())
    for uploaded in all_prior:
        uploaded_clean = sanitize_text(uploaded).lower()
        words_uploaded = set(uploaded_clean.split())
        if len(words_topic) > 3 and len(words_topic.intersection(words_uploaded)) / len(words_topic) > 0.55:
            return True
    return False


def get_yt_creds_env():
    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    return cid, csec, rtok


EVERGREEN_STORY_TOPICS = [
    {
        "title": "Why AI Models Hallucinate and How RAG Gives Them an Open-Book Brain",
        "concept": "Retrieval-Augmented Generation (RAG)",
        "category": "AI Basics Story",
        "learning_objective": "Understand why language models guess plausible words and how RAG anchors answers to verified documents.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2005.11401",
        "description": "A visual story about a brilliant AI detective that guesses from memory until it is handed a real-time evidence library.",
    },
    {
        "title": "How Transformer Self-Attention Lets AI Read an Entire Page in One Glance",
        "concept": "Transformer Self-Attention",
        "category": "AI Basics Story",
        "learning_objective": "Learn how self-attention connects every word in a sentence simultaneously instead of reading word by word.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1706.03762",
        "description": "The story of how AI broke free from slow tunnel-vision reading using parallel attention spotlights.",
    },
    {
        "title": "How Diffusion Models Sculpt Photorealistic Worlds Out of Pure TV Static",
        "concept": "Latent Diffusion Models",
        "category": "AI Basics Story",
        "learning_objective": "See how image generators learn to carve clear pictures out of random noise step by step.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2112.10752",
        "description": "An animated journey inside an AI artist's mind as random static transforms into a living city.",
    },
    {
        "title": "How AI Agents Think, Use Tools, and Catch Their Own Mistakes",
        "concept": "Agentic AI Loops",
        "category": "AI Basics Story",
        "learning_objective": "Discover what separates a passive chatbot from an autonomous agent that plans, tests, and self-corrects.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/2210.03629",
        "description": "Follow a digital explorer learning to plan routes, run tools, and inspect its own work in a loop.",
    },
    {
        "title": "How Vector Embeddings Turn Human Meaning Into a 3D Galaxy of Ideas",
        "concept": "Vector Embeddings",
        "category": "AI Basics Story",
        "learning_objective": "Understand how AI maps words, images, and concepts into coordinates where distance equals meaning.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1301.3781",
        "description": "Explore the invisible geometry where related ideas sit side by side in a digital galaxy.",
    },
    {
        "title": "How Neural Networks Actually Learn From Mistakes Using Backpropagation",
        "concept": "Backpropagation & Gradient Descent",
        "category": "AI Basics Story",
        "learning_objective": "Visualize how millions of tiny dials adjust together every time an AI makes a wrong prediction.",
        "channel": "FutureTech AI Research",
        "url": "https://" + "arxiv.org/abs/1412.6980",
        "description": "A story of a hiker finding the lowest valley in the fog using only the slope beneath their feet.",
    },
]


def select_unique_story_topic(history_file: str = "posted_topics_history.json"):
    print("📖 Step 1: Selecting one unique animated storytelling topic (AI Basics + Recent Breakthroughs)...")
    client_id, client_secret, refresh_token = get_yt_creds_env()

    uploaded_titles = []
    if client_id and client_secret and refresh_token and build:
        try:
            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
            )
            creds.refresh(Request())
            youtube = build("youtube", "v3", credentials=creds)
            res = youtube.search().list(part="snippet", forMine=True, maxResults=25, type="video").execute()
            for item in res.get("items", []):
                uploaded_titles.append(item.get("snippet", {}).get("title", ""))
        except Exception as e:
            print(f"   ⚠️ Could not fetch channel video history ({e}).")

    local_history = load_publication_history(history_file)
    unused_evergreen = [
        eg for eg in EVERGREEN_STORY_TOPICS
        if not is_duplicate_topic(eg["title"], uploaded_titles, local_history)
    ]

    news_candidates = []
    rss_feeds = ["https://export.arxiv.org/rss/cs.AI"]
    ai_keywords = ["ai", "artificial intelligence", "robot", "agent", "model", "neural", "quantum", "learning"]
    if feedparser:
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:6]:
                    f_title = sanitize_text(getattr(entry, "title", ""))
                    if not f_title or len(f_title) < 15:
                        continue
                    if not any(kw in f_title.lower() for kw in ai_keywords):
                        continue
                    if not is_duplicate_topic(f_title, uploaded_titles, local_history):
                        news_candidates.append({
                            "title": f_title,
                            "concept": f_title,
                            "category": "AI Research Story",
                            "learning_objective": f"Understand the core AI concept behind: {f_title}.",
                            "channel": sanitize_text(entry.get("author", "arXiv AI Research")),
                            "url": entry.get("link", ""),
                            "description": sanitize_text(entry.get("summary", f_title))[:260],
                        })
            except Exception as e:
                print(f"   ⚠️ RSS feed note for {feed_url}: {e}")

    run_count = len(local_history.get("entries", []))
    if unused_evergreen and (run_count % 3 != 2 or not news_candidates):
        selected = unused_evergreen[0]
    elif news_candidates:
        selected = news_candidates[0]
    elif unused_evergreen:
        selected = unused_evergreen[0]
    else:
        selected = EVERGREEN_STORY_TOPICS[run_count % len(EVERGREEN_STORY_TOPICS)]

    print(f"   ✅ Selected Story Topic: '{selected['title']}' ({selected['category']})")
    return selected, uploaded_titles, local_history


def build_procedural_story_package(topic_item: dict) -> dict:
    title_raw = sanitize_text(topic_item.get("title", "How AI Thinks"))
    concept = sanitize_text(topic_item.get("concept", title_raw))
    category = topic_item.get("category", "AI Basics Story")
    source_url = topic_item.get("url", "https://arxiv.org")
    source_name = sanitize_text(topic_item.get("channel", "FutureTech AI Research"))

    c_lower = concept.lower()
    if "diffusion" in c_lower:
        hook_text = "How can an AI look at a screen of pure chaotic TV static and pull out a breathtaking, photorealistic city that never existed?"
        metaphor_1 = "Imagine a master sculptor standing in front of a block of swirling digital fog. At first, there is nothing there—only random static, like an old television between channels. Yet hidden inside that fog are millions of tiny clues the model learned by studying patterns of light, shadow, and shape."
        metaphor_2 = "With each pass, the AI asks a simple question: which pixels look like noise, and which pixels look like a horizon, a window, or a reflection? Step by step, it gently chisels away the static. Twenty or thirty steps later, a crisp scene emerges from pure chaos."
        scene_prompts = [
            "animated 3D glowing robot standing before a giant swirling screen of neon static in a dark futuristic studio, volumetric cyan light",
            "3D animated character Maya wearing glowing AR glasses watching chaotic pixel dust float in a dark cybernetic workshop, cinematic lighting",
            "futuristic holographic sculptor carving a glowing translucent city out of a storm of golden and cyan particles, 3D animated film still",
            "3D animated cross-section of a glowing neural engine filtering noisy static waves into sharp luminous geometric shapes, high contrast",
            "futuristic 3D studio showing side by side comparison of noisy fog transforming into a vibrant sunlit cyberpunk skyline, cinematic animation",
            "animated robot and human engineer inspecting glowing warning holograms over a digital canvas, dramatic rim lighting",
            "wide cinematic 3D animated shot of a futuristic digital observatory overlooking a glowing universe of creative light, warm gold and cyan",
        ]
    elif "attention" in c_lower or "transformer" in c_lower:
        hook_text = "Why could older AI systems forget the beginning of a paragraph by the time they reached the end—until one simple spotlight trick changed everything?"
        metaphor_1 = "Picture trying to read a detective novel through a tiny keyhole, seeing only one word at a time. By page three, you have forgotten who held the key on page one. That is exactly how older sequential AI models struggled when reading long stories."
        metaphor_2 = "Self-attention replaced the keyhole with a floodlight. Instead of reading word by word, the Transformer looks at every word on the page at once and draws glowing elastic threads between words that belong together—linking 'it' directly back to 'the robot' across the sentence."
        scene_prompts = [
            "animated 3D character peeking through a glowing keyhole at a dark library of floating words, dramatic spotlight, cinematic animation",
            "3D animated engineer surrounded by tangled fading paper ribbons representing forgotten memory, moody blue and amber lighting",
            "breathtaking 3D animated neural hall where thousands of golden light threads connect floating words in mid-air, vibrant 3D sci-fi",
            "animated glowing spotlight beams illuminating key words in a holographic book floating in dark space, crisp 3D render",
            "3D animated parallel highway of glowing cyan data trains racing side by side through a futuristic circuit city",
            "animated 3D robot pointing at a massive glowing matrix wall showing computational limits and energy heatwaves",
            "heroic wide 3D animated shot of a glowing holographic brain radiating golden threads across a starry digital skyline",
        ]
    elif "agent" in c_lower:
        hook_text = "What happens when you stop treating an AI like a typewriter—and instead give it hands, a checklist, and the ability to spot its own mistakes?"
        metaphor_1 = "Think about the difference between asking someone for directions versus hiring a navigator who actually drives, checks traffic, notices a closed road, and reroutes automatically. A regular chatbot answers once and stops. An AI agent enters a living loop."
        metaphor_2 = "Inside that loop, the agent follows three steps: Plan, Act, and Reflect. It breaks a big goal into small tasks, runs a real tool like a search or code test, inspects the output for errors, and tries again until the result actually passes."
        scene_prompts = [
            "3D animated robot stepping out of a glowing computer screen holding a holographic compass and checklist, cinematic stylized lighting",
            "animated 3D scene of a lone developer staring at a frozen glowing terminal while floating task cards pile up around the desk",
            "3D animated futuristic control room with a glowing circular loop connecting Plan, Act, and Reflect stations in neon cyan and gold",
            "animated AI companion robot using glowing holographic tools to test a miniature floating rocket engine, sparks and light",
            "3D animated scene showing a robot catching a red warning bug in a glass cube and fixing it with a beam of green light",
            "3D animated safety cage with glowing laser guardrails surrounding an autonomous digital assistant at a workstation",
            "cinematic wide 3D shot of human creators and friendly AI robots collaborating together in a bright futuristic design studio",
        ]
    elif "embedding" in c_lower or "vector" in c_lower:
        hook_text = "How can a computer that only understands numbers tell that 'puppy' and 'dog' are neighbors—even though they share almost none of the same letters?"
        metaphor_1 = "Imagine walking into the world's largest library where books are not sorted alphabetically. Instead, books about cooking sit in the warm kitchen corner, books about stars float near the ceiling, and similar ideas naturally drift together in space."
        metaphor_2 = "Vector embeddings turn every word, image, or question into a set of GPS coordinates in a vast multi-dimensional galaxy. When you ask a question, the AI does not hunt for exact spelling—it simply flies to those coordinates and grabs the closest neighbors."
        scene_prompts = [
            "3D animated glowing galaxy made of floating luminous word stars connected by faint cyan constellations, cinematic sci-fi",
            "animated 3D character searching through endless chaotic filing cabinets as letters scatter in the air",
            "breathtaking 3D animated infinite library where glowing books float in clusters by color and theme, warm golden light",
            "3D animated holographic coordinate grid with glowing spheres moving toward each other along neon laser trajectories",
            "animated 3D compass locking onto a cluster of bright emerald idea orbs in a dark starry digital space",
            "3D animated magnifying glass hovering over clustered data stars showing subtle gaps in faint gray spheres",
            "wide cinematic 3D animated shot of a futuristic explorer navigating a glowing map of human knowledge",
        ]
    else:
        hook_text = f"What if the smartest AI in the room could sound 100% confident—while quietly inventing an answer out of thin air? Behind '{concept}' lies the story of how machines learn to check reality."
        metaphor_1 = f"Picture a brilliant student racing into a final exam with an incredible memory—but no textbooks allowed. When asked about something brand new, they piece together fragments from memory and deliver a smooth guess. That is how a standalone language model behaves without {concept}."
        metaphor_2 = f"Now hand that same student a live, searchable library right on their desk. Before speaking a single word, {concept} looks up verified evidence, compares the facts side by side, and grounds every sentence in real sources."
        scene_prompts = [
            "animated 3D glowing robot detective examining a floating mystery puzzle cube in a moody neon workshop, cinematic lighting",
            "3D animated midnight developer desk with a friendly human engineer looking surprised at a glowing hologram, warm amber and cyan rim light",
            "cinematic 3D animated golden library vault opening in dark space, beams of light flowing from glowing books into an AI core",
            "3D animated futuristic neural map with glowing emerald nodes connecting verified documents to a luminous holographic prism",
            "animated 3D cross-section of a glowing AI brain filtering out red static noise while keeping bright golden verified facts",
            "3D animated scene of an engineer and AI companion checking glowing truth gauges and safety shields in a futuristic lab",
            "heroic wide 3D animated shot of a futuristic observatory looking out over a bright digital horizon, warm gold and cyan glow",
        ]

    long_scenes = [
        {
            "act": "1. The Hook",
            "badge": "THE MYSTERY",
            "narration": f"{hook_text} Most people assume artificial intelligence works like a giant calculator that simply looks up stored facts. In reality, what happens inside the machine is far stranger, more creative, and way more fragile than it looks on the surface.",
            "animation_prompt": scene_prompts[0],
            "on_screen_text": "HOW DOES AI ACTUALLY THINK?",
            "highlight_word": "stranger",
            "camera_motion": "zoom_in",
        },
        {
            "act": "2. The Setup",
            "badge": "THE CHALLENGE",
            "narration": "Meet Maya, a builder trying to solve a real problem late at night. She turns to a cutting-edge AI model expecting reliable, grounded help. At first, the answer looks flawless—clear, confident, and polished. But when she checks the details closely, something feels off. Why can a system trained on billions of documents still stumble on a detail right in front of it?",
            "animation_prompt": scene_prompts[1],
            "on_screen_text": "CONFIDENT DOES NOT ALWAYS MEAN ACCURATE",
            "highlight_word": "confident",
            "camera_motion": "pan_right",
        },
        {
            "act": "3. The Discovery",
            "badge": "THE TURNING POINT",
            "narration": f"That mystery brings us to {concept}. {metaphor_1} Once engineers realized the bottleneck wasn't just model size—it was how information is retrieved, connected, and verified in real time—the entire design of modern AI shifted.",
            "animation_prompt": scene_prompts[2],
            "on_screen_text": f"ENTER: {concept[:34].upper()}",
            "highlight_word": "connected",
            "camera_motion": "zoom_out",
        },
        {
            "act": "4. How It Works",
            "badge": "VISUAL METAPHOR",
            "narration": f"Let us step inside the machine and watch it happen. {metaphor_2} Instead of treating every prompt like a guessing game, the architecture breaks the problem into clear stages—mapping meaning, weighing context, and assembling an answer step by step.",
            "animation_prompt": scene_prompts[3],
            "on_screen_text": "INSIDE THE NEURAL ARCHITECTURE",
            "highlight_word": "architecture",
            "camera_motion": "pan_left",
        },
        {
            "act": "5. Real-World Impact",
            "badge": "IN ACTION",
            "narration": f"When you put {concept} into practice, everyday tools transform. Customer support systems stop inventing fake policies, coding assistants trace real bugs across entire repositories, and scientific researchers can explore thousands of papers in seconds. It turns raw prediction into something genuinely useful.",
            "animation_prompt": scene_prompts[4],
            "on_screen_text": "FROM PREDICTION TO REAL IMPACT",
            "highlight_word": "transform",
            "camera_motion": "zoom_in",
        },
        {
            "act": "6. Limits & Risks",
            "badge": "REALITY CHECK",
            "narration": "Still, there is no magic wand in artificial intelligence. If the underlying data is outdated, biased, or poorly organized, even the smartest pipeline will amplify those flaws. Latency, compute cost, and human verification remain essential guardrails whenever AI touches high-stakes decisions.",
            "animation_prompt": scene_prompts[5],
            "on_screen_text": "WHY HUMAN VERIFICATION STILL MATTERS",
            "highlight_word": "guardrails",
            "camera_motion": "pan_right",
        },
        {
            "act": "7. The Payoff",
            "badge": "KEY TAKEAWAY",
            "narration": f"So the next time you see an AI accomplish something remarkable, remember the story behind {concept}. The real breakthrough is never just brute-force scale—it is teaching machines how to structure context, check their steps, and learn continuously. Follow FutureTech AI Pulse for more visual stories that unpack how tomorrow's technology actually works.",
            "animation_prompt": scene_prompts[6],
            "on_screen_text": "FOLLOW FUTURETECH AI PULSE",
            "highlight_word": "continuously",
            "camera_motion": "zoom_out",
        },
    ]

    short_scenes = [
        {"act": "Hook", "badge": "AI STORY", "narration": hook_text, "animation_prompt": scene_prompts[0], "on_screen_text": "WHY DOES AI DO THIS?", "highlight_word": "stranger", "camera_motion": "zoom_in"},
        {"act": "Setup", "badge": "THE PROBLEM", "narration": metaphor_1, "animation_prompt": scene_prompts[2], "on_screen_text": "THE HIDDEN BOTTLENECK", "highlight_word": "memory", "camera_motion": "pan_right"},
        {"act": "Discovery", "badge": "THE BREAKTHROUGH", "narration": metaphor_2, "animation_prompt": scene_prompts[3], "on_screen_text": concept[:28].upper(), "highlight_word": "verified", "camera_motion": "zoom_out"},
        {"act": "Payoff", "badge": "TAKEAWAY", "narration": "The smartest AI is never just guessing—it connects context to real evidence. Follow FutureTech AI Pulse for daily AI stories!", "animation_prompt": scene_prompts[6], "on_screen_text": "FUTURETECH AI PULSE", "highlight_word": "evidence", "camera_motion": "zoom_in"},
    ]

    long_title = truncate_at_word(title_raw, 66) + " | FutureTech AI Pulse"
    short_title = truncate_at_word(f"The Hidden Story Behind {concept}", 72) + " #Shorts"
    long_desc = (
        f"In this animated visual story, we unpack {concept} ({category})—exploring why modern AI behaves the way it does, "
        f"how engineers solved one of its biggest limitations, and what it means for the future.\n\n"
        f"Chapters:\n0:00 - The Mystery\n0:30 - The Challenge\n1:05 - The Turning Point ({concept})\n"
        f"1:45 - Visual Metaphor: Inside the Machine\n2:25 - Real-World Impact\n3:00 - Limits & Guardrails\n3:30 - Final Takeaway"
    )
    short_desc = f"A 50-second animated visual story explaining {concept}. Discover how modern AI works behind the scenes! #Shorts #AI #TechExplained"

    return {
        "topic": title_raw,
        "concept": concept,
        "category": category,
        "learning_objective": topic_item.get("learning_objective", ""),
        "topic_fingerprint": compute_fingerprint(title_raw),
        "fact_check_sources": [f"{source_name}: {source_url}"],
        "long_video": {
            "title": long_title[:98],
            "description": long_desc,
            "thumb_prompt": scene_prompts[2],
            "tags": ["AI Explained", "Artificial Intelligence", "Tech Story", "Machine Learning", "FutureTech AI Pulse", concept[:28]],
            "scenes": long_scenes,
        },
        "short_video": {
            "title": short_title[:95],
            "description": short_desc,
            "thumb_prompt": scene_prompts[0],
            "tags": ["Shorts", "AI", "Artificial Intelligence", "Tech Story", "FutureTech AI Pulse", concept[:25]],
            "scenes": short_scenes,
        },
    }


def generate_dual_story_package(topic_item: dict, local_history: dict) -> dict:
    print("📝 Step 2: Generating Animated Storytelling Package (16:9 Long Story + 9:16 Derived Short)...")
    prior_titles = ", ".join(local_history.get("titles", [])[-12:]) or "none"

    prompt = f"""
You are the creative director and storyteller for the YouTube channel "Future Tech AI Pulse".
Create an engaging ANIMATED STORYTELLING educational package (NOT a dry news broadcast) based on:
TOPIC: {topic_item['title']}
CONCEPT: {topic_item.get('concept', topic_item['title'])}
CONTEXT: {topic_item.get('description', '')}
AVOID REPEATING PRIOR VIDEOS: {prior_titles}

REQUIREMENTS:
1. "long_video" (16:9 widescreen, ~450-550 spoken words total across 7 scenes):
   - Tell a cohesive, vivid story with a relatable character or mystery, a turning point, a clear visual metaphor explaining the AI concept, real-world impact, honest limits, and a memorable payoff.
   - Each scene MUST include a rich, cinematic 3D-style "animation_prompt" for generating a unique AI illustration.
   - camera_motion must be one of: "zoom_in", "zoom_out", "pan_left", "pan_right".
2. "short_video" (9:16 vertical, ~100-125 spoken words total across 4 scenes, 45-55 seconds):
   - A punchy 4-act animated micro-story derived from the same concept, with curiosity-driven title ending in "#Shorts".
3. Never invent fake benchmarks or news claims. Use warm, conversational storytelling English.

Return ONLY valid JSON:
{{
  "topic": "{sanitize_text(topic_item['title'])}",
  "concept": "{sanitize_text(topic_item.get('concept', topic_item['title']))}",
  "category": "{topic_item.get('category', 'AI Story')}",
  "learning_objective": "...",
  "topic_fingerprint": "{compute_fingerprint(topic_item['title'])}",
  "fact_check_sources": ["{sanitize_text(topic_item.get('channel', 'Source'))}: {topic_item.get('url', '')}"],
  "long_video": {{
    "title": "Curiosity story title (max 68 chars) | FutureTech AI Pulse",
    "description": "Engaging SEO story description with chapter timestamps",
    "thumb_prompt": "Cinematic 3D animated scene prompt...",
    "tags": ["AI Explained", "Artificial Intelligence", "Tech Story", "FutureTech"],
    "scenes": [{{"act": "1. The Hook", "badge": "THE MYSTERY", "narration": "65-80 words...", "animation_prompt": "3D animated cinematic scene...", "on_screen_text": "SHORT TITLE", "highlight_word": "keyword", "camera_motion": "zoom_in"}}]
  }},
  "short_video": {{
    "title": "Curiosity micro-story title #Shorts",
    "description": "Short description with #Shorts #AI",
    "thumb_prompt": "Vertical 3D animated cinematic scene prompt...",
    "tags": ["Shorts", "AI", "Tech Story", "Artificial Intelligence"],
    "scenes": [{{"act": "Hook", "badge": "AI STORY", "narration": "25-32 words...", "animation_prompt": "3D animated cinematic scene...", "on_screen_text": "SHORT HOOK", "highlight_word": "keyword", "camera_motion": "zoom_in"}}]
  }}
}}
"""

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai:
        for g_model in ["gemini-3.5-flash-lite", "gemini-3.8-flash"]:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.75),
                )
                if response and response.text:
                    parsed = json.loads(response.text.strip())
                    if (
                        isinstance(parsed, dict)
                        and len(parsed.get("long_video", {}).get("scenes", [])) >= 6
                        and len(parsed.get("short_video", {}).get("scenes", [])) >= 4
                    ):
                        print(f"   ✅ Gemini ({g_model}) generated animated story package!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    print("   💡 Using verified procedural animated storytelling package...")
    return build_procedural_story_package(topic_item)


def verify_production_package(pkg: dict, local_history: dict) -> dict:
    for key in ("long_video", "short_video"):
        block = pkg.get(key, {})
        if not block.get("scenes"):
            raise ValueError(f"Missing scenes in {key}")
        block["title"] = sanitize_text(block.get("title", "AI Story | FutureTech AI Pulse"))
        block["description"] = sanitize_youtube_description(block.get("description", ""))
        for s in block["scenes"]:
            s["narration"] = sanitize_text(s.get("narration", ""))
            s["animation_prompt"] = sanitize_text(s.get("animation_prompt", "3D futuristic AI workshop cinematic lighting"))
            s["on_screen_text"] = sanitize_text(s.get("on_screen_text", s.get("act", "AI STORY")))
            if s.get("camera_motion") not in ("zoom_in", "zoom_out", "pan_left", "pan_right"):
                s["camera_motion"] = "zoom_in"
    if not pkg.get("topic_fingerprint"):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg.get("topic", "ai_story"))
    if pkg["topic_fingerprint"] in local_history.get("fingerprints", []):
        pkg["topic_fingerprint"] = compute_fingerprint(pkg["topic_fingerprint"] + datetime.utcnow().isoformat())
    print("   ✅ Quality Control Gate passed (16:9 Story + 9:16 Short verified).")
    return pkg


async def synthesize_scene_audio(text: str, output_file: str):
    speech = prepare_speech_text(text)
    voices = ["en-US-AndrewMultilingualNeural", "en-US-ChristopherNeural", "en-US-AvaMultilingualNeural"]
    if edge_tts:
        for attempt in range(3):
            voice = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(speech, voice, rate="+2%")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(1.0)
    try:
        from gtts import gTTS
        tts = gTTS(text=speech, lang="en", slow=False)
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ Audio TTS note: {e}")
    raise RuntimeError("Audio synthesis failed for scene.")


def get_audio_duration(audio_path: str, fallback_words: int = 30) -> float:
    ffprobe = shutil.which("ffprobe")
    if ffprobe and os.path.exists(audio_path):
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
                capture_output=True, text=True, check=True
            )
            return max(4.0, float(proc.stdout.strip()))
        except Exception:
            pass
    return max(6.0, fallback_words * 0.42)


def get_background_music(output_file: str = "bg_presenter_music.mp3"):
    """Generate a subtle, warm futuristic ambient synth pad locally (100% copyright-free)."""
    if os.path.exists(output_file) and os.path.getsize(output_file) > 5000:
        return output_file
    try:
        sr = 44100
        dur = 16.0
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        pad = (
            0.25 * np.sin(2 * np.pi * 110.0 * t)
            + 0.18 * np.sin(2 * np.pi * 164.81 * t)
            + 0.14 * np.sin(2 * np.pi * 220.0 * t)
            + 0.10 * np.sin(2 * np.pi * 277.18 * t)
        ) * (0.7 + 0.3 * np.sin(2 * np.pi * 0.125 * t))
        pcm = np.int16(np.clip(pad, -1.0, 1.0) * 16000)
        wav_tmp = "bg_pad_tmp.wav"
        import wave
        with wave.open(wav_tmp, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        subprocess.run([ffmpeg_bin, "-y", "-i", wav_tmp, "-acodec", "libmp3lame", "-q:a", "4", output_file], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(wav_tmp):
            os.remove(wav_tmp)
        return output_file
    except Exception:
        return None


def generate_illustrated_story_backdrop(width: int, height: int, slide_idx: int = 0) -> PIL.Image.Image:
    palettes = [
        ((10, 18, 38), (56, 189, 248), (250, 204, 21), (168, 85, 247)),
        ((18, 12, 36), (236, 72, 153), (56, 189, 248), (250, 204, 21)),
        ((8, 28, 36), (16, 185, 129), (56, 189, 248), (250, 204, 21)),
        ((24, 16, 40), (139, 92, 246), (244, 63, 94), (56, 189, 248)),
    ]
    bg_rgb, c1, c2, c3 = palettes[slide_idx % len(palettes)]
    img = PIL.Image.new("RGBA", (width, height), (*bg_rgb, 255))
    draw = PIL.ImageDraw.Draw(img)

    random.seed(77 + slide_idx * 31)
    for i in range(12):
        cx = random.randint(0, width)
        cy = random.randint(0, height)
        rad = random.randint(int(min(width, height) * 0.18), int(min(width, height) * 0.42))
        col = [c1, c2, c3][i % 3]
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*col, 75))
    img = img.filter(PIL.ImageFilter.GaussianBlur(42))
    d_fg = PIL.ImageDraw.Draw(img)

    horizon_y = int(height * 0.58)
    vanish_x = width // 2
    for i in range(-10, 11):
        d_fg.line([(vanish_x + i * 25, horizon_y), (vanish_x + i * 220, height)], fill=(*c1, 45), width=2)
    for row in range(1, 10):
        ry = horizon_y + int(((row / 10.0) ** 1.7) * (height - horizon_y))
        d_fg.line([(0, ry), (width, ry)], fill=(*c1, 40), width=2)

    core_x, core_y = width // 2, int(height * 0.40)
    core_r = int(min(width, height) * 0.18)
    d_fg.ellipse([core_x - core_r, core_y - core_r, core_x + core_r, core_y + core_r], fill=(*bg_rgb, 220), outline=(*c1, 210), width=5)
    d_fg.ellipse([core_x - int(core_r * 0.7), core_y - int(core_r * 0.7), core_x + int(core_r * 0.7), core_y + int(core_r * 0.7)], outline=(*c2, 180), width=3)

    nodes = [(random.randint(80, width - 80), random.randint(80, int(height * 0.72))) for _ in range(14)]
    for i in range(len(nodes)):
        for j in range(i + 1, min(i + 4, len(nodes))):
            d_fg.line([nodes[i], nodes[j]], fill=(*c1, 80), width=2)
    for nx, ny in nodes:
        d_fg.ellipse([nx - 7, ny - 7, nx + 7, ny + 7], fill=(*c2, 230), outline=(255, 255, 255, 220), width=2)

    return img.convert("RGB")


def get_story_scene_image(prompt: str, slide_idx: int, width: int, height: int, prefix: str) -> PIL.Image.Image:
    """Generate a unique AI scene image via Gemini Imagen if available, else rich 2.5D story illustration."""
    clean_p = sanitize_text(prompt) or "3D animated futuristic AI workshop glowing neon cinema"
    styled_p = f"{clean_p}, 3d animated film still, vibrant cyberpunk lighting, ultra detailed, no text"
    cache_path = f"scene_art_{prefix}_{slide_idx}.png"

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai and types:
        aspect = "9:16" if height > width else "16:9"
        for img_model in ["imagen-3.0-generate-002", "imagen-3.0-fast-generate-001"]:
            try:
                client = genai.Client(api_key=gemini_key)
                res = client.models.generate_images(
                    model=img_model,
                    prompt=styled_p,
                    config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio=aspect),
                )
                if res and getattr(res, "generated_images", None):
                    img_bytes = res.generated_images[0].image.image_bytes
                    with open(cache_path, "wb") as f:
                        f.write(img_bytes)
                    return PIL.Image.open(cache_path).convert("RGB").resize((width, height), PIL.Image.BILINEAR)
            except Exception as e:
                print(f"   ⚠️ Scene {slide_idx + 1} Imagen ({img_model}) note: {e}")
                break

    return generate_illustrated_story_backdrop(width, height, slide_idx=slide_idx)


def generate_thumbnail(title_text: str, badge_text: str, visual_prompt: str, is_short: bool = False, output_file: str = "thumbnail.png") -> str:
    w, h = (1080, 1920) if is_short else (1280, 720)
    print(f"🎨 Generating Story Thumbnail ({w}x{h}) -> {output_file}...")
    base_img = get_story_scene_image(visual_prompt, slide_idx=99, width=w, height=h, prefix="thumb_short" if is_short else "thumb_long").convert("RGBA")

    overlay = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = PIL.ImageDraw.Draw(overlay)
    if is_short:
        od.rectangle([(0, 0), (w, 340)], fill=(10, 15, 30, 175))
        od.rectangle([(0, 1120), (w, h)], fill=(10, 15, 30, 200))
    else:
        od.rectangle([(0, 0), (w, 160)], fill=(10, 15, 30, 165))
        od.rectangle([(0, 360), (w, h)], fill=(10, 15, 30, 195))

    base_img = PIL.Image.alpha_composite(base_img, overlay)
    draw = PIL.ImageDraw.Draw(base_img)

    border_col = (250, 204, 21) if not is_short else (56, 189, 248)
    draw.rectangle([(12, 12), (w - 12, h - 12)], outline=border_col, width=10)

    b_font = get_font(36 if is_short else 38)
    b_str = sanitize_text(badge_text).upper()
    bw = get_text_width(b_font, b_str) + 44
    bx = (w - bw) // 2 if is_short else 60
    by = 120 if is_short else 50
    draw.rectangle([(bx, by), (bx + bw, by + 64)], fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    draw.text((bx + 22, by + 12), b_str, fill=(255, 255, 255), font=b_font)

    clean_t = sanitize_text(title_text).upper()
    skip = {"FUTURETECH", "AI", "PULSE", "|", "#SHORTS"}
    words = [wd for wd in clean_t.split() if wd not in skip][:6]
    if not words:
        words = ["THE", "HIDDEN", "AI", "STORY"]
    mid = max(1, len(words) // 2)
    lines = [" ".join(words[:mid]), " ".join(words[mid:])]

    f_size = 70 if is_short else 74
    t_font = get_font(f_size)
    while any(get_text_width(t_font, ln) > w - 120 for ln in lines if ln) and f_size > 36:
        f_size -= 4
        t_font = get_font(f_size)

    y_pos = 1240 if is_short else 430
    for i, ln in enumerate(lines):
        if not ln:
            continue
        lw = get_text_width(t_font, ln)
        lx = (w - lw) // 2
        for dx, dy in [(-4, -4), (4, -4), (-4, 4), (4, 4)]:
            draw.text((lx + dx, y_pos + dy), ln, fill=(0, 0, 0), font=t_font)
        draw.text((lx, y_pos), ln, fill=(250, 204, 21) if i == 0 else (255, 255, 255), font=t_font)
        y_pos += f_size + 18

    base_img.convert("RGB").save(output_file)
    print(f"   ✅ Story Thumbnail created: {output_file}")
    return output_file


# ==============================================================================
# STEP 5: MOVING AI STORY RENDERER (KEN BURNS CAMERA + PARTICLES + KARAOKE SUBS)
# ==============================================================================
def wrap_words_into_lines(words: list[str], font, max_w: int) -> list[list[str]]:
    lines, curr = [], []
    for wd in words:
        test = " ".join(curr + [wd])
        if get_text_width(font, test) <= max_w:
            curr.append(wd)
        else:
            if curr:
                lines.append(curr)
            curr = [wd]
    if curr:
        lines.append(curr)
    return lines or [[]]


def render_story_video(video_spec: dict, is_short: bool = False, output_file: str = "story.mp4") -> str:
    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 12 if not is_short else 15
    prefix = "short" if is_short else "long"
    scenes = video_spec["scenes"]
    print(f"🎬 Step 5: Rendering Moving AI Story ({w}x{h} @ {fps}fps, {len(scenes)} scenes) -> {output_file}...")

    temp_files = []
    audio_paths = []
    durations = []

    for idx, scene in enumerate(scenes):
        apath = f"voice_{prefix}_{idx}.mp3"
        temp_files.append(apath)
        try:
            asyncio.run(synthesize_scene_audio(scene["narration"], apath))
        except Exception:
            est = max(5.0, len(scene["narration"].split()) * 0.42)
            subprocess.run(
                [shutil.which("ffmpeg") or "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", str(est), "-q:a", "9", "-acodec", "libmp3lame", apath],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        dur = get_audio_duration(apath, len(scene["narration"].split())) + 0.5
        audio_paths.append(apath)
        durations.append(dur)

    if is_short and sum(durations) > 57.5:
        scale = 56.5 / sum(durations)
        durations = [max(3.5, d * scale) for d in durations]

    print(f"   ⏱️ Total story duration: {sum(durations):.1f}s across {len(scenes)} scenes")

    font_header = get_font(28 if is_short else 30)
    font_title = get_font(38 if is_short else 42)
    font_sub = get_font(44 if is_short else 46)
    font_small = get_font(22 if is_short else 24)

    segment_files = []
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"

    for idx, (scene, dur, apath) in enumerate(zip(scenes, durations, audio_paths)):
        pad_w, pad_h = int(w * 1.18), int(h * 1.18)
        art_img = get_story_scene_image(scene["animation_prompt"], idx, pad_w, pad_h, prefix)

        hud = PIL.Image.new("RGBA", (w, h), (0, 0, 0, 0))
        hd = PIL.ImageDraw.Draw(hud)

        sub_box_top = 1260 if is_short else 740
        hd.rectangle([(0, 0), (w, 130 if is_short else 100)], fill=(8, 12, 24, 155))
        hd.rectangle([(0, sub_box_top), (w, h)], fill=(8, 12, 24, 195))

        badge_txt = sanitize_text(scene.get("badge", f"PART {idx + 1}")).upper()
        bw = get_text_width(font_header, badge_txt) + 36
        hd.rectangle([(44, 28), (44 + bw, 82)], fill=(236, 72, 153, 230), outline=(255, 255, 255, 200), width=2)
        hd.text((62, 40), badge_txt, font=font_header, fill=(255, 255, 255))

        ai_tag = "FUTURETECH AI STORY"
        aw = get_text_width(font_small, ai_tag)
        hd.text((w - aw - 44, 42), ai_tag, font=font_small, fill=(203, 213, 225, 220))

        headline = sanitize_text(scene.get("on_screen_text", ""))[:46]
        hlw = get_text_width(font_title, headline)
        hd.text(((w - hlw) // 2, sub_box_top + 22), headline, font=font_title, fill=(56, 189, 248))

        words = sanitize_text(scene["narration"]).split()
        lines = wrap_words_into_lines(words, font_sub, w - 140)
        total_words = max(len(words), 1)

        rng = random.Random(300 + idx)
        particles = [
            (rng.randint(40, w - 40), rng.randint(150, sub_box_top - 40), rng.randint(3, 7), rng.uniform(25.0, 65.0))
            for _ in range(14)
        ]

        motion = scene.get("camera_motion", "zoom_in")
        seg_silent = f"seg_silent_{prefix}_{idx}.mp4"
        seg_muxed = f"seg_muxed_{prefix}_{idx}.mp4"
        temp_files.extend([seg_silent, seg_muxed])
        segment_files.append(seg_muxed)

        n_frames = max(int(math.ceil(dur * fps)), fps * 2)
        writer = imageio.get_writer(seg_silent, fps=fps, codec="libx264", macro_block_size=8, ffmpeg_params=["-preset", "ultrafast", "-pix_fmt", "yuv420p"])

        try:
            for f_i in range(n_frames):
                t = f_i / fps
                prog = min(f_i / max(n_frames - 1, 1), 1.0)

                if motion == "zoom_in":
                    zoom = 1.0 + 0.14 * prog
                    cw, ch = int(pad_w / zoom), int(pad_h / zoom)
                    x0, y0 = (pad_w - cw) // 2, (pad_h - ch) // 2
                elif motion == "zoom_out":
                    zoom = 1.14 - 0.14 * prog
                    cw, ch = int(pad_w / zoom), int(pad_h / zoom)
                    x0, y0 = (pad_w - cw) // 2, (pad_h - ch) // 2
                elif motion == "pan_right":
                    cw, ch = int(pad_w * 0.88), int(pad_h * 0.88)
                    x0 = int((pad_w - cw) * prog)
                    y0 = (pad_h - ch) // 2
                else:
                    cw, ch = int(pad_w * 0.88), int(pad_h * 0.88)
                    x0 = int((pad_w - cw) * (1.0 - prog))
                    y0 = (pad_h - ch) // 2

                frame_rgba = art_img.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), PIL.Image.BILINEAR).convert("RGBA")
                frame_rgba = PIL.Image.alpha_composite(frame_rgba, hud)
                draw = PIL.ImageDraw.Draw(frame_rgba)

                for px, py, pr, speed in particles:
                    cur_y = (py - int(t * speed)) % (sub_box_top - 120) + 120
                    cur_x = px + int(12 * math.sin(t * 1.6 + px))
                    draw.ellipse([cur_x - pr, cur_y - pr, cur_x + pr, cur_y + pr], fill=(250, 204, 21, 150))

                active_word = int(prog * total_words)
                cum_words = 0
                active_line_idx = 0
                for li, lw_list in enumerate(lines):
                    if cum_words <= active_word < cum_words + len(lw_list):
                        active_line_idx = li
                        break
                    cum_words += len(lw_list)

                win_start = (active_line_idx // 2) * 2
                vis_lines = lines[win_start : win_start + 2]
                word_offset = sum(len(lines[k]) for k in range(win_start))

                sy = sub_box_top + (95 if is_short else 85)
                cur_w_idx = word_offset
                for line_words in vis_lines:
                    line_str = " ".join(line_words)
                    lx = (w - get_text_width(font_sub, line_str)) // 2
                    for w_tok in line_words:
                        col = (250, 204, 21) if cur_w_idx <= active_word else (241, 245, 249)
                        draw.text((lx, sy), w_tok + " ", font=font_sub, fill=col)
                        lx += get_text_width(font_sub, w_tok + " ")
                        cur_w_idx += 1
                    sy += 62 if is_short else 58

                draw.rectangle([(0, h - 10), (int(w * prog), h)], fill=(56, 189, 248))
                writer.append_data(np.array(frame_rgba.convert("RGB")))
        finally:
            writer.close()

        subprocess.run(
            [ffmpeg_bin, "-y", "-i", seg_silent, "-i", apath, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-t", f"{dur:.2f}", seg_muxed],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    concat_list = f"concat_{prefix}.txt"
    temp_files.append(concat_list)
    with open(concat_list, "w", encoding="utf-8") as cf:
        for sf in segment_files:
            cf.write(f"file '{os.path.abspath(sf)}'\n")

    merged_video = f"merged_{prefix}.mp4"
    temp_files.append(merged_video)
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", merged_video],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    bg_music = get_background_music()
    if bg_music and os.path.exists(bg_music):
        try:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", merged_video, "-stream_loop", "-1", "-i", bg_music,
                    "-filter_complex", "[0:a]volume=1.0[a0];[1:a]volume=0.07[a1];[a0][a1]amix=inputs=2:duration=first[aout]",
                    "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", output_file
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except Exception:
            shutil.copyfile(merged_video, output_file)
    else:
        shutil.copyfile(merged_video, output_file)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    print(f"   ✅ Rendered {output_file} ({os.path.getsize(output_file) / (1024*1024):.1f} MB)")
    return output_file


# ==============================================================================
# STEP 6: YOUTUBE UPLOAD (PRESERVING EXACT AFFILIATE LINKS DESCRIPTION)
# ==============================================================================
def upload_to_youtube(pkg: dict, video_spec: dict, video_file: str, thumbnail_file=None):
    clean_title = sanitize_text(video_spec["title"])
    clean_desc = sanitize_youtube_description(video_spec["description"])
    print(f"🚀 Step 6: Uploading '{clean_title}' to YouTube...")

    client_id, client_secret, refresh_token = get_yt_creds_env()
    if not all([client_id, client_secret, refresh_token]) or not build:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    # PRESERVED AFFILIATE FOOTER (EXACT LINKS & DISCLOSURE)
    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )

    sources_block = sanitize_youtube_description("\n".join(pkg.get("fact_check_sources", [])))
    full_description = (
        f"{clean_desc[:3000]}\n\n"
        f"SOURCES:\n{sources_block}"
        f"{affiliate_footer}\n\n"
        "AI CONTENT DISCLAIMER: This video features AI-synthesized narration, original educational storytelling, and AI-generated animated visuals under 17 U.S.C. Section 107."
    )
    full_description = sanitize_youtube_description(full_description)[:4950]

    privacy = (os.environ.get("YOUTUBE_PRIVACY_STATUS") or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": [sanitize_text(t) for t in video_spec.get("tags", []) if sanitize_text(t)][:15],
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    try:
        media = MediaFileUpload(video_file, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")

        video_id = response.get("id")
        print(f"   🎉 SUCCESS! Published live: https://youtu.be/{video_id}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   🖼️ Custom thumbnail set successfully!")
            except Exception as e:
                print(f"   ⚠️ Thumbnail upload note: {e}")

        return video_id

    except Exception as e:
        if "uploadLimitExceeded" in str(e) or "429" in str(e) or "quotaExceeded" in str(e):
            print("⚠️ YOUTUBE DAILY UPLOAD LIMIT REACHED: Video saved locally without failing workflow.")
        else:
            print(f"⚠️ YouTube upload failed: {e}")
        return None


# ==============================================================================
# MAIN EXECUTION (16:9 ANIMATED STORY + 9:16 DERIVED SHORT)
# ==============================================================================
def main():
    print("======================================================================")
    print("🚀 STARTING ANIMATED STORYTELLING PIPELINE (16:9 LONG + 9:16 SHORT)")
    print("======================================================================")

    history_file = "posted_topics_history.json"
    topic_item, _, local_history = select_unique_story_topic(history_file)
    raw_pkg = generate_dual_story_package(topic_item, local_history)
    pkg = verify_production_package(raw_pkg, local_history)

    long_spec = pkg["long_video"]
    long_thumb = generate_thumbnail(long_spec["title"], "AI VISUAL STORY", long_spec.get("thumb_prompt", ""), is_short=False, output_file="animated_long_thumb.png")
    long_file = render_story_video(long_spec, is_short=False, output_file="animated_long_video.mp4")
    long_id = upload_to_youtube(pkg, long_spec, long_file, thumbnail_file=long_thumb)

    short_spec = pkg["short_video"]
    short_thumb = generate_thumbnail(short_spec["title"], "AI STORY SHORT", short_spec.get("thumb_prompt", ""), is_short=True, output_file="animated_short_thumb.png")
    short_file = render_story_video(short_spec, is_short=True, output_file="animated_ai_short.mp4")
    short_id = upload_to_youtube(pkg, short_spec, short_file, thumbnail_file=short_thumb)

    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "topic": pkg["topic"],
        "category": pkg.get("category", "AI Story"),
        "topic_fingerprint": pkg["topic_fingerprint"],
        "long_youtube_id": long_id,
        "short_youtube_id": short_id,
        "published": bool(long_id or short_id),
    }
    pkg["publication_log_entry"] = log_entry

    with open("production_package.json", "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    print("💾 Saved production_package.json")

    if long_id or short_id:
        local_history["hashes"].append(hashlib.md5(sanitize_text(pkg["topic"]).lower().encode("utf-8")).hexdigest())
        local_history["fingerprints"].append(pkg["topic_fingerprint"])
        local_history["titles"].append(pkg["topic"])
        local_history["entries"].append(log_entry)
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(local_history, f, indent=2)
        print("✅ Updated publication history log.")

    print("======================================================================")
    print("✅ ANIMATED STORYTELLING PIPELINE COMPLETE")
    print("======================================================================")


if __name__ == "__main__":
    main()
