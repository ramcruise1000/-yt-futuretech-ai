# ==============================================================================
# VIRAL SKILL ACQUISITION ENGINE (SHARED ACROSS ALL 6 YOUTUBE WORKFLOWS)
# ==============================================================================
from __future__ import annotations

import json
import math
import os
import re
import socket
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

socket.setdefaulttimeout(30)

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


DEFAULT_GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.8-flash").split(",")
    if m.strip()
]
DEFAULT_GROQ_MODELS = [
    m.strip()
    for m in os.environ.get("GROQ_MODELS", "llama-3.3-70b-versatile,llama-3.1-8b-instant").split(",")
    if m.strip()
]

DEFAULT_NICHE_QUERIES = [
    "AI breakthrough OR OpenAI OR Gemini OR Claude OR AI agents",
    "artificial intelligence explained OR how AI works OR robotics",
]


def _clean_text(text: str) -> str:
    if not text:
        return ""
    s = re.sub(r"<[^>]+>", " ", str(text))
    s = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_iso8601_duration(duration_str: str) -> int:
    if not duration_str:
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration_str.strip())
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def _get_own_channel_id(youtube: Any) -> str:
    if not youtube:
        return ""
    try:
        resp = youtube.channels().list(part="id", mine=True).execute()
        items = resp.get("items", [])
        if items:
            return items[0].get("id", "")
    except Exception:
        pass
    return ""

def discover_viral_competitor_videos(
    youtube: Any = None,
    niche_queries: list[str] | None = None,
    lookback_hours: int = 72,
    max_results: int = 12,
) -> list[dict[str, Any]]:
    """
    Identifies successful, high-demand, viral, engaging videos from other YouTube channels.
    Scores candidates by views/hour and (likes + 2*comments)/views engagement velocity.
    """
    queries = niche_queries or DEFAULT_NICHE_QUERIES
    own_channel_id = _get_own_channel_id(youtube)
    now_utc = datetime.now(timezone.utc)
    published_after = (now_utc - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")

    candidates: dict[str, dict[str, Any]] = {}

    if youtube:
        for q in queries[:2]:
            try:
                search_resp = youtube.search().list(
                    q=q,
                    part="snippet",
                    type="video",
                    order="viewCount",
                    relevanceLanguage="en",
                    publishedAfter=published_after,
                    maxResults=min(15, max_results),
                ).execute()
                vid_ids = []
                for item in search_resp.get("items", []):
                    vid_id = item.get("id", {}).get("videoId")
                    ch_id = item.get("snippet", {}).get("channelId", "")
                    if vid_id and (not own_channel_id or ch_id != own_channel_id):
                        vid_ids.append(vid_id)

                if vid_ids:
                    stats_resp = youtube.videos().list(
                        part="snippet,statistics,contentDetails",
                        id=",".join(vid_ids[:15]),
                    ).execute()
                    for v in stats_resp.get("items", []):
                        vid_id = v.get("id", "")
                        snippet = v.get("snippet", {})
                        stats = v.get("statistics", {})
                        ch_id = snippet.get("channelId", "")
                        if own_channel_id and ch_id == own_channel_id:
                            continue

                        views = int(stats.get("viewCount", 0) or 0)
                        likes = int(stats.get("likeCount", 0) or 0)
                        comments = int(stats.get("commentCount", 0) or 0)
                        pub_str = snippet.get("publishedAt", "")
                        age_hours = 24.0
                        if pub_str:
                            try:
                                pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                                age_hours = max(1.0, (now_utc - pub_dt).total_seconds() / 3600.0)
                            except Exception:
                                pass

                        views_per_hr = views / age_hours
                        engagement_rate = (likes + comments * 2.0) / max(1.0, float(views))
                        viral_score = round(
                            math.log1p(views_per_hr) * (1.0 + min(0.6, engagement_rate * 12.0)),
                            3,
                        )
                        dur_sec = parse_iso8601_duration(
                            v.get("contentDetails", {}).get("duration", "")
                        )

                        candidates[vid_id] = {
                            "video_id": vid_id,
                            "title": _clean_text(snippet.get("title", "")),
                            "channel": _clean_text(snippet.get("channelTitle", "Creator")),
                            "tags": [t for t in snippet.get("tags", [])[:10]],
                            "duration_sec": dur_sec,
                            "views": views,
                            "likes": likes,
                            "comments": comments,
                            "views_per_hour": round(views_per_hr, 1),
                            "engagement_rate": round(engagement_rate, 4),
                            "viral_score": viral_score,
                            "source": "youtube_competitor",
                        }
            except Exception as e:
                print(f"   ⚠️ Viral competitor scan note ({q[:30]}): {e}")

    ranked = sorted(candidates.values(), key=lambda x: x["viral_score"], reverse=True)
    if ranked:
        return ranked[:max_results]

    rss_items: list[dict[str, Any]] = []
    if feedparser:
        s_http = "https://"
        feeds = [
            s_http + "techcrunch" + ".com/category/artificial-intelligence/feed/",
            s_http + "venturebeat" + ".com/category/ai/feed/",
            s_http + "www.mittechnologyreview" + ".com/feed/",
        ]
        for url in feeds:
            try:
                parsed = feedparser.parse(url)
                for entry in parsed.entries[:4]:
                    t = _clean_text(getattr(entry, "title", ""))
                    if len(t) >= 15:
                        rss_items.append({
                            "video_id": "",
                            "title": t,
                            "channel": _clean_text(entry.get("author", "Tech Press")),
                            "tags": ["AI", "Artificial Intelligence", "Tech"],
                            "duration_sec": 180,
                            "views": 0,
                            "likes": 0,
                            "comments": 0,
                            "views_per_hour": 0.0,
                            "engagement_rate": 0.0,
                            "viral_score": 1.0,
                            "source": "rss_demand_signal",
                        })
            except Exception:
                pass

    return rss_items[:max_results]

def _build_statistical_skill(
    viral_videos: list[dict[str, Any]],
    workflow_name: str,
    niche_focus: str,
) -> dict[str, Any]:
    """Deterministic pattern extraction fallback when LLM APIs are unavailable."""
    stop_words = {
        "the", "and", "for", "with", "that", "this", "from", "into", "about",
        "your", "what", "how", "why", "will", "just", "over", "after", "more",
    }
    word_counts: Counter[str] = Counter()
    channels: list[str] = []
    durations: list[int] = []

    for v in viral_videos:
        if v.get("channel") and v["channel"] not in channels:
            channels.append(v["channel"])
        if v.get("duration_sec", 0) > 0:
            durations.append(v["duration_sec"])
        for tok in re.findall(r"[A-Za-z0-9\-]{3,}", v.get("title", "").lower()):
            if tok not in stop_words:
                word_counts[tok] += 1

    top_keywords = [w for w, _ in word_counts.most_common(8)] or [
        "ai", "agents", "reasoning", "breakthrough", "automation"
    ]
    avg_dur = int(sum(durations) / len(durations)) if durations else 180

    return {
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "workflow_name": workflow_name,
        "niche_focus": niche_focus,
        "analyzed_video_count": len(viral_videos),
        "top_reference_channels": channels[:5],
        "hook_formula": "Open in the first 3 seconds with a concrete tension, surprising contrast, or specific capability shift—never a generic greeting.",
        "narrative_arc": [
            "1. Immediate Tension Hook (0-5s)",
            "2. Real-World Problem or Stakes",
            "3. Core Mechanism / Breakthrough Discovery",
            "4. Visual Metaphor & Step-by-Step Breakdown",
            "5. Practical Limit / Honest Caveat",
            "6. Memorable Takeaway + CTA",
        ],
        "pacing_profile": {
            "target_wpm": 150,
            "scene_duration_sec": 10 if avg_dur <= 150 else 18,
            "pattern_interrupt_every_sec": 8,
            "observed_avg_competitor_duration_sec": avg_dur,
        },
        "title_patterns": [
            "Why [Mechanism] Changes [Outcome] (Without Hype)",
            "How [AI Concept] Actually Works Under the Hood",
            "[Entity] Just Solved [Specific Bottleneck] — Here Is How",
        ],
        "power_words": top_keywords[:6],
        "thumbnail_blueprint": {
            "word_count_target": "2-4 bold words",
            "contrast_rule": "High-contrast yellow/white text with dark outline over single clear focal character/visual",
            "focal_subject": "Expressive character + visual metaphor icon",
        },
        "retention_triggers": [
            "Open a curiosity loop in scene 1 and resolve it in scene 4",
            "Show animated information flow or state transition every scene",
            "Highlight active spoken keywords for mobile/desktop readability",
        ],
        "high_demand_subtopics": top_keywords,
        "compliance_rule": "100% original synthesis, zero reused third-party clips, zero misleading income/clickbait claims.",
    }


def consolidate_viral_skill(
    viral_videos: list[dict[str, Any]],
    workflow_name: str,
    niche_focus: str,
    skill_output_path: str = ".github/state/consolidated_viral_skill.json",
) -> dict[str, Any]:
    """
    Distills a consolidated production skill from viral competitor videos using
    Gemini or Groq (with statistical pattern extraction fallback) and saves it locally.
    """
    compact_samples = [
        {
            "title": v.get("title", ""),
            "channel": v.get("channel", ""),
            "views": v.get("views", 0),
            "likes": v.get("likes", 0),
            "comments": v.get("comments", 0),
            "duration_sec": v.get("duration_sec", 0),
            "viral_score": v.get("viral_score", 0),
            "tags": v.get("tags", [])[:6],
        }
        for v in viral_videos[:8]
    ]

    skill: dict[str, Any] | None = None

    if compact_samples:
        prompt = (
            f"You are a YouTube growth & production strategist for FutureTech AI Pulse.\n"
            f"Analyze these high-performing viral AI videos from other channels and consolidate ONE reusable production skill JSON "
            f"for workflow '{workflow_name}' (niche focus: '{niche_focus}').\n"
            f"Do NOT copy their content; extract only the structural craft, hook formulas, pacing, thumbnail rules, and high-demand keywords.\n\n"
            f"VIRAL COMPETITOR VIDEOS:\n{json.dumps(compact_samples, indent=2)}\n\n"
            f"Return ONLY valid JSON with these exact keys:\n"
            f'{{"hook_formula": "...", "narrative_arc": ["..."], '
            f'"pacing_profile": {{"target_wpm": 150, "scene_duration_sec": 12, "pattern_interrupt_every_sec": 8}}, '
            f'"title_patterns": ["..."], "power_words": ["..."], '
            f'"thumbnail_blueprint": {{"word_count_target": "2-4 words", "contrast_rule": "...", "focal_subject": "..."}}, '
            f'"retention_triggers": ["..."], "high_demand_subtopics": ["..."]}}'
        )

        gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if gemini_key and genai and types:
            for g_model in DEFAULT_GEMINI_MODELS:
                try:
                    client = genai.Client(api_key=gemini_key)
                    resp = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.4,
                        ),
                    )
                    if resp and resp.text:
                        parsed = json.loads(resp.text.strip())
                        if isinstance(parsed, dict) and parsed.get("hook_formula"):
                            skill = parsed
                            break
                except Exception:
                    pass

        if skill is None:
            groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
            if groq_key and Groq:
                for q_model in DEFAULT_GROQ_MODELS:
                    try:
                        client = Groq(api_key=groq_key)
                        comp = client.chat.completions.create(
                            model=q_model,
                            messages=[{"role": "user", "content": prompt}],
                            response_format={"type": "json_object"},
                        )
                        if comp.choices and comp.choices[0].message.content:
                            parsed = json.loads(comp.choices[0].message.content)
                            if isinstance(parsed, dict) and parsed.get("hook_formula"):
                                skill = parsed
                                break
                    except Exception:
                        pass

    base_skill = _build_statistical_skill(viral_videos, workflow_name, niche_focus)
    if skill:
        base_skill.update(skill)

    out_path = Path(skill_output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(base_skill, indent=2), encoding="utf-8")
    return base_skill


def acquire_consolidated_viral_skill(
    workflow_name: str,
    niche_focus: str,
    youtube: Any = None,
    niche_queries: list[str] | None = None,
    skill_output_path: str = ".github/state/consolidated_viral_skill.json",
) -> dict[str, Any]:
    """
    Main entry point called BEFORE content creation in every workflow.
    1) Discovers viral, engaging competitor videos.
    2) Downloads/consolidates the production skill into JSON.
    3) Returns the skill dict for immediate use in script, pacing, and thumbnail generation.
    """
    print(f"🧠 [Viral Skill Engine] Scanning viral competitor videos for '{workflow_name}'...")
    viral_videos = discover_viral_competitor_videos(
        youtube=youtube,
        niche_queries=niche_queries,
    )
    skill = consolidate_viral_skill(
        viral_videos=viral_videos,
        workflow_name=workflow_name,
        niche_focus=niche_focus,
        skill_output_path=skill_output_path,
    )
    print(
        f"   ✅ Consolidated viral skill saved ({skill['analyzed_video_count']} references -> {skill_output_path})"
    )
    return skill


def format_skill_prompt_block(skill: dict[str, Any]) -> str:
    """Formats the newly acquired skill into a compact directive block for LLM script prompts."""
    if not skill:
        return ""
    arc = " -> ".join(skill.get("narrative_arc", [])[:6])
    triggers = "; ".join(skill.get("retention_triggers", [])[:3])
    patterns = " | ".join(skill.get("title_patterns", [])[:3])
    thumb = skill.get("thumbnail_blueprint", {})
    return (
        "ACQUIRED VIRAL PRODUCTION SKILL (APPLY THIS STRUCTURE TO OUR DECIDED TOPIC):\n"
        f"- Hook Formula: {skill.get('hook_formula', '')}\n"
        f"- Narrative Arc: {arc}\n"
        f"- Retention Triggers: {triggers}\n"
        f"- Proven Title Patterns: {patterns}\n"
        f"- Thumbnail Rule: {thumb.get('word_count_target', '2-4 words')} | {thumb.get('contrast_rule', '')}\n"
        f"- Compliance: {skill.get('compliance_rule', '100% original synthesis')}\n"
    )
