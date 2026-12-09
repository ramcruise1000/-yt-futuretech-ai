import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
import imageio


VIDEOS: list[dict[str, Any]] = [
    {
        "slug": "why-rag-still-fails",
        "title": "Why RAG Still Fails (And How Teams Fix Hallucinations) | FutureTech AI Pulse",
        "disclosure": "Synthetic visuals and AI-assisted script/narration used; educational explainer only.",
        "description": (
            "Why Retrieval-Augmented Generation (RAG) still produces hallucinations in production—"
            "covering bad chunking, noisy retrieval, and missing source grounding, plus how teams fix them.\n\n"
            "Disclosure: Generated visuals and AI-assisted narration are used for educational explanation. "
            "No guaranteed business or technical outcomes are implied."
        ),
        "script": (
            "Retrieval-Augmented Generation—or RAG—was supposed to solve AI hallucinations by letting "
            "models look up your actual documents before answering. Yet teams still see confident, wrong "
            "answers in production. Why? Three common bottlenecks. First, bad chunking: if you split "
            "documents mid-sentence or without context, the model misses the key rule. Second, noisy "
            "retrieval: pulling five loosely related paragraphs can confuse the model more than helping it. "
            "Third, no source grounding: if you don't force the model to cite exact passages and say "
            "'I don't know' when evidence is missing, it will guess. When you fix chunk size, test "
            "retrieval relevance, and enforce strict citations, reliability jumps dramatically. Follow "
            "FutureTech AI Pulse for practical breakdowns of how AI systems actually work."
        ),
        "beats": [
            ("RAG != ZERO HALLUCINATIONS", "Query -> Vector DB -> Docs -> LLM", "#38BDF8"),
            ("CONFIDENT + CITED != TRUE", "A cited answer can still miss context or hallucinate.", "#F87171"),
            ("1. BAD CHUNKING", "Splitting mid-rule breaks key policy context.", "#F87171"),
            ("2. NOISY RETRIEVAL", "Extra irrelevant chunks crowd out the real answer.", "#F87171"),
            ("3. NO SOURCE GROUNDING", "Missing evidence -> force citations or 'I don't know'.", "#F87171"),
            ("HOW TEAMS FIX IT", "Smart chunking + reranking + strict grounding.", "#34D399"),
            ("@FUTURETECHAI PULSE", "Practical breakdowns of how AI systems work.", "#38BDF8"),
        ],
    },
    {
        "slug": "3-red-flags-ai-tool-launches",
        "title": "3 Red Flags in AI Tool Launches You Shouldn't Ignore | FutureTech AI Pulse",
        "disclosure": "Synthetic visuals and AI-assisted script/narration used; informational commentary only.",
        "description": (
            "Before adopting a shiny new AI tool from your news feed, check these 3 red flags: "
            "cherry-picked demos, hidden costs/rate limits, and default data retention settings.\n\n"
            "Disclosure: Generated visuals and AI-assisted narration are used for educational explanation."
        ),
        "script": (
            "Every week brings dozens of flashy AI demos that look like magic in a two-minute clip. "
            "Before you build a workflow around a new tool, check three red flags. Red flag one: "
            "unedited edge cases. A curated demo hides retries, slow response times, and complex setup. "
            "Red flag two: pricing and rate limits. A free tier today can become expensive or throttled "
            "once your usage grows. Red flag three: default data retention. Always check whether inputs "
            "are used for training before pasting sensitive work. Testing carefully saves hours of "
            "rework later. Subscribe to FutureTech AI Pulse for grounded tech updates."
        ),
        "beats": [
            ("3 AI LAUNCH RED FLAGS", "Look past the 2-minute highlight reel.", "#38BDF8"),
            ("RED FLAG 1: DEMO POLISH", "Curated clips hide retries, latency, and edge cases.", "#F87171"),
            ("RED FLAG 2: USAGE LIMITS", "Intro pricing and rate caps can shift as volume scales.", "#F87171"),
            ("RED FLAG 3: DATA DEFAULTS", "Verify retention and training policies before uploading data.", "#F87171"),
            ("TEST BEFORE ADOPTING", "Run your own real tasks and measure reliability first.", "#34D399"),
            ("@FUTURETECHAI PULSE", "Grounded updates without the launch-day hype.", "#38BDF8"),
        ],
    },
    {
        "slug": "embeddings-explained-grocery-aisle",
        "title": "Embeddings Explained Simply: How AI Finds Meaning | FutureTech AI Pulse",
        "disclosure": "Synthetic visuals and AI-assisted script/narration used; educational explainer only.",
        "description": (
            "How embeddings turn text, images, and audio into vectors so AI can group related concepts "
            "together—explained with a simple grocery aisle analogy.\n\n"
            "Disclosure: Generated visuals and AI-assisted narration are used for educational explanation."
        ),
        "script": (
            "Computers don't read words the way humans do—they work with numbers. Embeddings turn text, "
            "images, or audio into lists of numbers called vectors so AI can measure how similar two "
            "things are. Think of a grocery store. Bananas and plantains sit near each other because "
            "they share traits, while a wrench is in a completely different aisle. In vector space, "
            "concepts with similar meaning sit closer together. That's how semantic search can find a "
            "document about 'quarterly revenue drop' even when your search says 'sales fell last "
            "quarter.' Understanding embeddings makes every modern search and AI assistant easier to "
            "use. More clear explainers on FutureTech AI Pulse."
        ),
        "beats": [
            ("EMBEDDINGS IN 45 SECONDS", "How AI turns meaning into numbers (vectors).", "#38BDF8"),
            ("THE GROCERY AISLE ANALOGY", "Bananas & plantains sit close; wrenches sit elsewhere.", "#34D399"),
            ("SIMILARITY BY DISTANCE", "Related ideas cluster closer in vector space.", "#38BDF8"),
            ("BEYOND EXACT KEYWORDS", "'Sales fell last quarter' matches 'revenue drop'.", "#34D399"),
            ("@FUTURETECHAI PULSE", "Core AI building blocks made practical.", "#38BDF8"),
        ],
    },
    {
        "slug": "prompting-vs-context-engineering",
        "title": "Why Context Engineering Matters More Than Clever Prompts | FutureTech AI Pulse",
        "disclosure": "Synthetic visuals and AI-assisted script/narration used; educational explainer only.",
        "description": (
            "Why reliable AI outputs come from context engineering—supplying clean instructions, "
            "relevant facts, and constraints—rather than relying on clever one-line prompts.\n\n"
            "Disclosure: Generated visuals and AI-assisted narration are used for educational explanation."
        ),
        "script": (
            "For a long time, AI tips focused on 'magic prompt tricks.' Today, getting consistent "
            "results depends much more on context engineering—giving the model the right information, "
            "instructions, and constraints at the exact moment it generates an answer. A clever one-line "
            "prompt can't fix missing facts, conflicting instructions, or bloated chat history. When you "
            "keep system rules clear, pass only relevant context, and test on real examples, outputs "
            "become far more predictable. Keep your prompts simple, and focus on the context around "
            "them. Subscribe to FutureTech AI Pulse for practical AI insights."
        ),
        "beats": [
            ("CONTEXT > PROMPT TRICKS", "Consistency comes from what the model sees at runtime.", "#38BDF8"),
            ("WHAT ONE-LINERS MISS", "Missing facts, conflicting rules, or noisy chat history.", "#F87171"),
            ("CONTEXT ENGINEERING", "Clear system rules + focused docs + clean constraints.", "#34D399"),
            ("TEST ON REAL EXAMPLES", "Iterate on inputs and edge cases, not guesswork.", "#38BDF8"),
            ("@FUTURETECHAI PULSE", "Practical AI systems and workflows.", "#38BDF8"),
        ],
    },
    {
        "slug": "4-step-checklist-before-automating",
        "title": "Before You Automate a Task With AI: 4-Step Check | FutureTech AI Pulse",
        "disclosure": "Synthetic visuals and AI-assisted script/narration used; informational guide only.",
        "description": (
            "Run through this 4-step checklist before automating a workflow with AI: repeatable manual "
            "process, clear quality criteria, human review checkpoint, and a fallback plan.\n\n"
            "Disclosure: Generated visuals and AI-assisted narration are used for educational explanation."
        ),
        "script": (
            "Not every repetitive task should be automated with AI right away. Run through this "
            "four-step check first. Step one: make sure the process is already clear when done "
            "manually. Automating a messy workflow just creates faster mess. Step two: define what a "
            "'good' output looks like so you can spot errors quickly. Step three: keep a human review "
            "step on anything high-stakes, like external messages, numbers, or code. Step four: have a "
            "simple fallback if the tool goes down or gives a weak answer. Start small, measure "
            "accuracy, and scale what works. Follow FutureTech AI Pulse for more."
        ),
        "beats": [
            ("4-STEP AI AUTOMATION CHECK", "Validate reliability before scaling automation.", "#38BDF8"),
            ("1. REPEATABLE PROCESS", "Fix messy manual steps before adding AI.", "#34D399"),
            ("2. CLEAR 'DONE' CRITERIA", "Know what a valid output looks like up front.", "#34D399"),
            ("3. HUMAN CHECKPOINT", "Review high-stakes outputs: numbers, external copy, code.", "#F87171"),
            ("4. FALLBACK PLAN", "Keep a backup path when tools fail or stall.", "#38BDF8"),
            ("@FUTURETECHAI PULSE", "Start small, measure results, scale safely.", "#38BDF8"),
        ],
    },
]


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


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


def render_frame(
    width: int,
    height: int,
    headline: str,
    subtext: str,
    accent_hex: str,
    step_num: int,
    total_steps: int,
    disclosure: str,
    progress: float,
) -> Image.Image:
    bg_color = (15, 23, 42)  # #0F172A
    card_bg = (30, 41, 59)  # #1E293B
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    title_font = load_font(58, bold=True)
    body_font = load_font(36, bold=False)
    tag_font = load_font(26, bold=True)
    small_font = load_font(22, bold=False)

    # Top brand & step badge
    draw.rounded_rectangle([80, 140, width - 80, 215], radius=16, fill=card_bg, outline=accent_hex, width=3)
    draw.text((110, 162), "FUTURETECH AI PULSE", fill="#F8FAFC", font=tag_font)
    step_label = f"{step_num}/{total_steps}"
    s_bbox = draw.textbbox((0, 0), step_label, font=tag_font)
    draw.text((width - 110 - (s_bbox[2] - s_bbox[0]), 162), step_label, fill=accent_hex, font=tag_font)

    # Center card
    card_top = 420
    card_bottom = height - 460
    draw.rounded_rectangle([80, card_top, width - 80, card_bottom], radius=28, fill=card_bg, outline=accent_hex, width=4)

    # Accent bar inside card
    draw.rectangle([130, card_top + 60, 230, card_top + 74], fill=accent_hex)

    # Headline lines
    y = card_top + 115
    for line in wrap_text(draw, headline, title_font, width - 260):
        draw.text((130, y), line, fill="#FFFFFF", font=title_font)
        y += 74

    # Subtext lines
    y += 35
    for line in wrap_text(draw, subtext, body_font, width - 260):
        draw.text((130, y), line, fill="#CBD5E1", font=body_font)
        y += 50

    # Progress bar at bottom of card
    bar_x0, bar_x1 = 130, width - 130
    bar_y = card_bottom - 70
    draw.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 14], radius=7, fill="#334155")
    clamped = max(0.05, min(1.0, progress))
    draw.rounded_rectangle(
        [bar_x0, bar_y, bar_x0 + int((bar_x1 - bar_x0) * clamped), bar_y + 14],
        radius=7,
        fill=accent_hex,
    )

    # Compliance / disclosure footer
    d_y = height - 320
    for line in wrap_text(draw, disclosure, small_font, width - 160):
        draw.text((80, d_y), line, fill="#94A3B8", font=small_font)
        d_y += 30

    return img


def get_next_index(state_path: Path, total_videos: int) -> int:
    if state_path.exists():
        data = json.loads(state_path.read_text(encoding="utf-8"))
        last_idx = int(data.get("last_index", -1))
        return (last_idx + 1) % total_videos
    return 0


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    state_path = repo_root / ".github" / "state" / "video_rotation.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)

    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    idx = get_next_index(state_path, len(VIDEOS))
    video_spec = VIDEOS[idx]

    out_dir = repo_root / "outputs" / f"{today_str}_{video_spec['slug']}"
    out_dir.mkdir(parents=True, exist_ok=True)

    width, height, fps = 1080, 1920, 24
    seconds_per_beat = 5
    frames_per_beat = fps * seconds_per_beat

    video_path = out_dir / f"{video_spec['slug']}.mp4"
    writer = imageio.get_writer(str(video_path), fps=fps, codec="libx264", quality=8)

    beats = video_spec["beats"]
    try:
        for b_idx, (headline, subtext, accent) in enumerate(beats):
            for f_idx in range(frames_per_beat):
                frame = render_frame(
                    width=width,
                    height=height,
                    headline=headline,
                    subtext=subtext,
                    accent_hex=accent,
                    step_num=b_idx + 1,
                    total_steps=len(beats),
                    disclosure=video_spec["disclosure"],
                    progress=(f_idx + 1) / frames_per_beat,
                )
                writer.append_data(frame)
    finally:
        writer.close()

    (out_dir / "script.txt").write_text(video_spec["script"].strip() + "\n", encoding="utf-8")

    metadata = {
        "date_utc": today_str,
        "rotation_index": idx,
        "channel": "@futuretechAIpulse",
        "title": video_spec["title"],
        "description": video_spec["description"],
        "youtube_synthetic_media_disclosure": video_spec["disclosure"],
        "video_file": video_path.name,
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    state_path.write_text(
        json.dumps(
            {
                "last_index": idx,
                "last_run_utc": today_str,
                "last_slug": video_spec["slug"],
                "last_output_dir": str(out_dir.relative_to(repo_root)),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Generated {video_path.relative_to(repo_root)} (index {idx})")


if __name__ == "__main__":
    main()