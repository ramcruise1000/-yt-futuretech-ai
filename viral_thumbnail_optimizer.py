# ==============================================================================
# VIRAL THUMBNAIL SKILL LEARNER & AUTO-UPDATER WORKFLOW
# 1) Studies viral AI thumbnails from top-performing competitor channels + own channel
# 2) Consolidates visual & CTR rules into .github/state/viral_thumbnail_skill.json
# 3) Generates & applies high-contrast 1280x720 thumbnails to new YouTube videos
# ==============================================================================
from __future__ import annotations

import argparse
import html
import io
import json
import math
import os
import re
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

socket.setdefaulttimeout(30)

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
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Request = Credentials = build = HttpError = MediaFileUpload = None


YOUTUBE_MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube"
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

PALETTES: dict[str, dict[str, tuple[int, int, int]]] = {
    "crimson_gold": {
        "bg_dark": (14, 12, 28),
        "bg_mid": (48, 16, 38),
        "glow_a": (239, 68, 68),
        "glow_b": (250, 204, 21),
        "accent": (250, 204, 21),
        "badge_bg": (220, 38, 38),
        "robot_body": (51, 65, 85),
        "robot_rim": (250, 204, 21),
    },
    "cyber_cyan": {
        "bg_dark": (8, 16, 36),
        "bg_mid": (15, 36, 68),
        "glow_a": (56, 189, 248),
        "glow_b": (168, 85, 247),
        "accent": (56, 189, 248),
        "badge_bg": (14, 165, 233),
        "robot_body": (30, 41, 59),
        "robot_rim": (56, 189, 248),
    },
    "emerald_volt": {
        "bg_dark": (8, 24, 26),
        "bg_mid": (14, 48, 44),
        "glow_a": (16, 185, 129),
        "glow_b": (250, 204, 21),
        "accent": (52, 211, 153),
        "badge_bg": (5, 150, 105),
        "robot_body": (30, 41, 59),
        "robot_rim": (52, 211, 153),
    },
    "amber_alert": {
        "bg_dark": (18, 14, 26),
        "bg_mid": (52, 28, 16),
        "glow_a": (249, 115, 22),
        "glow_b": (250, 204, 21),
        "accent": (251, 191, 36),
        "badge_bg": (234, 88, 12),
        "robot_body": (41, 37, 36),
        "robot_rim": (251, 191, 36),
    },
}

_FONT_CACHE: dict[int, ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
    ]
    font_obj: ImageFont.FreeTypeFont | ImageFont.ImageFont = ImageFont.load_default()
    for path in candidates:
        if os.path.exists(path):
            try:
                font_obj = ImageFont.truetype(path, size=size)
                break
            except Exception:
                pass
    _FONT_CACHE[size] = font_obj
    return font_obj


def clean_text(text: str) -> str:
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_iso8601_duration_seconds(duration_str: str) -> int:
    if not duration_str:
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration_str.strip())
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def get_youtube_client():
    if not all([Credentials, Request, build]):
        raise RuntimeError(
            "Missing Google API packages. Install: pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        )

    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip("\"' \t\r\n")
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip("\"' \t\r\n")
    rtok = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip("\"' \t\r\n")
    if cid and csec and rtok:
        creds = Credentials(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=csec,
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)

    cs_raw = (os.environ.get("YT_CLIENT_SECRETS_JSON") or "").strip()
    tk_raw = (os.environ.get("YT_TOKEN_JSON") or "").strip()
    if cs_raw and tk_raw:
        cs = json.loads(cs_raw)
        td = json.loads(tk_raw)
        inst = cs.get("installed") or cs.get("web") or {}
        creds = Credentials(
            token=td.get("token"),
            refresh_token=td.get("refresh_token"),
            token_uri=td.get("token_uri") or inst.get("token_uri") or "https://oauth2.googleapis.com/token",
            client_id=td.get("client_id") or inst.get("client_id"),
            client_secret=td.get("client_secret") or inst.get("client_secret"),
            scopes=[YOUTUBE_MANAGE_SCOPE],
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)

    raise RuntimeError(
        "Missing YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, or YOUTUBE_REFRESH_TOKEN environment variables."
    )


def analyze_competitor_thumbnail_image(thumb_url: str) -> dict[str, Any]:
    """Download a viral competitor thumbnail and measure brightness, contrast, saturation, and dominant hue."""
    if not thumb_url:
        return {}
    try:
        resp = requests.get(thumb_url, timeout=10)
        if resp.status_code != 200:
            return {}
        img = Image.open(io.BytesIO(resp.content)).convert("RGB").resize((160, 90))
        arr = np.asarray(img, dtype=np.float32) / 255.0
        lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        contrast = float(np.percentile(lum, 95) - np.percentile(lum, 5))
        cmax = np.max(arr, axis=2)
        cmin = np.min(arr, axis=2)
        sat = np.where(cmax > 1e-4, (cmax - cmin) / np.maximum(cmax, 1e-4), 0.0)
        mean_sat = float(np.mean(sat))

        # Check warm (red/yellow/orange) vs cool (cyan/blue/purple) energy in saturated pixels
        vivid_mask = sat > 0.35
        warm_ratio = 0.5
        if np.any(vivid_mask):
            vivid_rgb = arr[vivid_mask]
            warm_score = np.mean(vivid_rgb[:, 0] - vivid_rgb[:, 2])
            warm_ratio = float(np.clip(0.5 + warm_score * 0.5, 0.0, 1.0))

        return {
            "contrast": round(contrast, 3),
            "saturation": round(mean_sat, 3),
            "warm_ratio": round(warm_ratio, 3),
            "mean_luminance": round(float(np.mean(lum)), 3),
        }
    except Exception:
        return {}


def learn_viral_thumbnail_skill(
    youtube: Any | None,
    own_channel_id: str,
    own_top_videos: list[dict[str, Any]],
    skill_path: Path,
    consolidated_skill_path: Path,
) -> dict[str, Any]:
    """
    Studies viral AI videos from other YouTube channels (plus own channel's top performers)
    and distills an actionable thumbnail design skill into JSON.
    """
    print("🧠 Step 1: Learning viral thumbnail skill from high-demand AI videos...")
    now_utc = datetime.now(timezone.utc)
    published_after = (now_utc - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")

    competitors: list[dict[str, Any]] = []
    if youtube is not None:
        queries = [
            "AI breakthrough OR OpenAI OR Gemini OR Claude OR AI agents",
            "how AI works OR neural network OR robotics explained",
        ]
        seen_ids: set[str] = set()
        for q in queries:
            try:
                s_resp = youtube.search().list(
                    q=q,
                    part="snippet",
                    type="video",
                    order="viewCount",
                    relevanceLanguage="en",
                    publishedAfter=published_after,
                    maxResults=10,
                ).execute()
                vid_ids = [
                    it.get("id", {}).get("videoId")
                    for it in s_resp.get("items", [])
                    if it.get("id", {}).get("videoId")
                    and it.get("snippet", {}).get("channelId") != own_channel_id
                    and it.get("id", {}).get("videoId") not in seen_ids
                ]
                if not vid_ids:
                    continue
                v_resp = youtube.videos().list(
                    part="snippet,statistics,contentDetails",
                    id=",".join(vid_ids[:10]),
                ).execute()
                for v in v_resp.get("items", []):
                    vid = v.get("id", "")
                    if not vid or vid in seen_ids:
                        continue
                    seen_ids.add(vid)
                    snip = v.get("snippet", {})
                    stats = v.get("statistics", {})
                    dur = parse_iso8601_duration_seconds(v.get("contentDetails", {}).get("duration", ""))
                    if 0 < dur <= 62:
                        continue  # Focus thumbnail learning on 16:9 long-form thumbnails
                    views = int(stats.get("viewCount", 0) or 0)
                    likes = int(stats.get("likeCount", 0) or 0)
                    comments = int(stats.get("commentCount", 0) or 0)
                    thumbs = snip.get("thumbnails", {})
                    thumb_url = (
                        thumbs.get("maxres", {}).get("url")
                        or thumbs.get("high", {}).get("url")
                        or thumbs.get("medium", {}).get("url")
                        or ""
                    )
                    visual_metrics = analyze_competitor_thumbnail_image(thumb_url)
                    competitors.append(
                        {
                            "video_id": vid,
                            "title": clean_text(snip.get("title", "")),
                            "channel": clean_text(snip.get("channelTitle", "")),
                            "views": views,
                            "engagement_rate": round((likes + comments * 2.0) / max(1.0, float(views)), 4),
                            "visual_metrics": visual_metrics,
                        }
                    )
            except Exception as e:
                print(f"   ⚠️ Competitor thumbnail scan note: {e}")

    competitors.sort(key=lambda x: (x["views"], x["engagement_rate"]), reverse=True)
    top_refs = competitors[:8]

    warm_scores = [c["visual_metrics"]["warm_ratio"] for c in top_refs if c.get("visual_metrics")]
    avg_warm = sum(warm_scores) / len(warm_scores) if warm_scores else 0.55
    learned_palette = "crimson_gold" if avg_warm >= 0.58 else ("amber_alert" if avg_warm >= 0.50 else "cyber_cyan")

    skill: dict[str, Any] = {
        "updated_at_utc": now_utc.isoformat(),
        "analyzed_competitor_count": len(top_refs),
        "reference_titles": [c["title"] for c in top_refs[:5]],
        "own_top_titles": [v["title"] for v in own_top_videos[:3]],
        "max_words": 4,
        "recommended_palette": learned_palette,
        "preferred_layout": "left_subject_right_text",
        "hook_formulas": [
            "THE HIDDEN FLAW",
            "WHY IT CHANGED",
            "STOP DOING THIS",
            "HOW IT WORKS",
            "NEXT BIG SHIFT",
        ],
        "visual_rules": [
            "Use 2-4 massive bold words instead of the full video title.",
            "Place an expressive 3D-shaded AI focal character or core on one side with rim lighting.",
            "Maintain >= 0.65 luminance contrast between dark studio backdrop and electric yellow/white text.",
            "Add one directional visual cue (arrow or glowing badge) without fake YouTube UI overlays.",
        ],
        "compliance_rule": "100% original procedural artwork; zero copyrighted faces/logos; zero misleading clickbait.",
    }

    if top_refs:
        prompt = (
            "You are a YouTube CTR & thumbnail strategist for the tech education channel 'FutureTech AI Pulse'.\n"
            "Analyze these viral competitor 16:9 AI videos (and their measured thumbnail contrast/warmth) plus our channel's top titles.\n"
            f"COMPETITOR VIRAL VIDEOS:\n{json.dumps(top_refs, indent=2)}\n\n"
            f"OUR TOP PERFORMERS:\n{json.dumps(own_top_videos[:5], indent=2)}\n\n"
            "Consolidate a practical viral thumbnail skill JSON with these exact keys:\n"
            '{"recommended_palette": "crimson_gold|cyber_cyan|emerald_volt|amber_alert", '
            '"preferred_layout": "left_subject_right_text|right_subject_left_text", '
            '"hook_formulas": ["2-4 WORD HOOK", ...], '
            '"visual_rules": ["...", "..."], '
            '"power_words": ["HIDDEN", "SHIFT", "AGENTS", "PROOF"]}'
        )

        llm_parsed = None
        gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if gemini_key and genai and types:
            for g_model in DEFAULT_GEMINI_MODELS:
                try:
                    client = genai.Client(api_key=gemini_key)
                    resp = client.models.generate_content(
                        model=g_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.4),
                    )
                    if resp and resp.text:
                        cand = json.loads(resp.text.strip())
                        if isinstance(cand, dict) and cand.get("hook_formulas"):
                            llm_parsed = cand
                            break
                except Exception:
                    pass

        if llm_parsed is None:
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
                            cand = json.loads(comp.choices[0].message.content)
                            if isinstance(cand, dict) and cand.get("hook_formulas"):
                                llm_parsed = cand
                                break
                    except Exception:
                        pass

        if llm_parsed:
            if llm_parsed.get("recommended_palette") in PALETTES:
                skill["recommended_palette"] = llm_parsed["recommended_palette"]
            if llm_parsed.get("preferred_layout") in {"left_subject_right_text", "right_subject_left_text"}:
                skill["preferred_layout"] = llm_parsed["preferred_layout"]
            if isinstance(llm_parsed.get("hook_formulas"), list) and llm_parsed["hook_formulas"]:
                skill["hook_formulas"] = [clean_text(h).upper()[:24] for h in llm_parsed["hook_formulas"][:6]]
            if isinstance(llm_parsed.get("visual_rules"), list) and llm_parsed["visual_rules"]:
                skill["visual_rules"] = [clean_text(r) for r in llm_parsed["visual_rules"][:4]]
            if isinstance(llm_parsed.get("power_words"), list):
                skill["power_words"] = [clean_text(w).upper() for w in llm_parsed["power_words"][:6]]

    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(json.dumps(skill, indent=2), encoding="utf-8")

    # Also keep consolidated_viral_skill.json's thumbnail_blueprint in sync if present
    if consolidated_skill_path.exists():
        try:
            c_data = json.loads(consolidated_skill_path.read_text(encoding="utf-8"))
            if isinstance(c_data, dict):
                c_data["thumbnail_blueprint"] = {
                    "word_count_target": "2-4 bold words",
                    "recommended_palette": skill["recommended_palette"],
                    "hook_formulas": skill["hook_formulas"][:4],
                    "contrast_rule": skill["visual_rules"][2] if len(skill["visual_rules"]) > 2 else "High-contrast yellow/white text",
                }
                consolidated_skill_path.write_text(json.dumps(c_data, indent=2), encoding="utf-8")
        except Exception:
            pass

    print(
        f"   ✅ Learned viral thumbnail skill ({skill['analyzed_competitor_count']} competitor refs) | "
        f"Palette: {skill['recommended_palette']} | Layout: {skill['preferred_layout']}"
    )
    return skill


def generate_viral_thumb_hook(
    title: str,
    description: str,
    skill: dict[str, Any],
) -> dict[str, Any]:
    """Produces a 2-4 word high-CTR hook, badge, focal archetype, and palette for a specific video."""
    clean_t = clean_text(title)
    clean_d = clean_text(description)[:260]
    formulas = ", ".join(skill.get("hook_formulas", [])[:4])
    palette_default = skill.get("recommended_palette", "crimson_gold")

    prompt = (
        "Create a high-CTR YouTube thumbnail hook for this AI education video.\n"
        f"VIDEO TITLE: {clean_t}\n"
        f"SUMMARY: {clean_d}\n"
        f"LEARNED HOOK FORMULAS: {formulas}\n"
        "RULES:\n"
        "- line1 + line2 MUST total 2 to 4 short punchy uppercase words (max 11 chars per line).\n"
        "- Accurate to the video topic; no fake money promises or misleading clickbait.\n"
        "- badge: 1-2 short uppercase words (e.g. 'AI AGENTS', 'DEEP DIVE', 'NEW MODEL', 'EXPLAINED').\n"
        "- focal_type: one of 'robot_amazed', 'robot_warning', 'neural_core', 'versus_split'.\n"
        'Return ONLY JSON: {"line1": "...", "line2": "...", "highlight_line": 2, "badge": "...", "focal_type": "..."}'
    )

    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key and genai and types:
        for g_model in DEFAULT_GEMINI_MODELS:
            try:
                client = genai.Client(api_key=gemini_key)
                resp = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.5),
                )
                if resp and resp.text:
                    data = json.loads(resp.text.strip())
                    if data.get("line1") and data.get("line2"):
                        return {
                            "line1": clean_text(data["line1"]).upper()[:14],
                            "line2": clean_text(data["line2"]).upper()[:14],
                            "highlight_line": 1 if data.get("highlight_line") == 1 else 2,
                            "badge": clean_text(data.get("badge", "AI DEEP DIVE")).upper()[:16],
                            "focal_type": data.get("focal_type", "robot_amazed"),
                            "palette": palette_default,
                        }
            except Exception:
                pass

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
                    data = json.loads(comp.choices[0].message.content)
                    if data.get("line1") and data.get("line2"):
                        return {
                            "line1": clean_text(data["line1"]).upper()[:14],
                            "line2": clean_text(data["line2"]).upper()[:14],
                            "highlight_line": 1 if data.get("highlight_line") == 1 else 2,
                            "badge": clean_text(data.get("badge", "AI DEEP DIVE")).upper()[:16],
                            "focal_type": data.get("focal_type", "robot_amazed"),
                            "palette": palette_default,
                        }
            except Exception:
                pass

    # Deterministic topic-aware 2-4 word fallback
    lower = clean_t.lower()
    if any(w in lower for w in ["fail", "flaw", "break", "wrong", "trap", "error", "hallucinat"]):
        return {
            "line1": "THE HIDDEN",
            "line2": "AI FLAW!",
            "highlight_line": 2,
            "badge": "REALITY CHECK",
            "focal_type": "robot_warning",
            "palette": "crimson_gold",
        }
    if any(w in lower for w in ["agent", "robot", "autonomous", "humanoid"]):
        return {
            "line1": "AI AGENTS",
            "line2": "EXPLAINED",
            "highlight_line": 1,
            "badge": "NEXT SHIFT",
            "focal_type": "robot_amazed",
            "palette": "cyber_cyan",
        }
    if any(w in lower for w in ["rag", "chunk", "embedding", "vector", "context", "workflow"]):
        return {
            "line1": "HOW IT",
            "line2": "REALLY WORKS",
            "highlight_line": 2,
            "badge": "ARCHITECTURE",
            "focal_type": "neural_core",
            "palette": "emerald_volt",
        }
    if any(w in lower for w in ["openai", "gemini", "claude", "mistral", "nvidia", "deepseek", "launch", "model"]):
        return {
            "line1": "THIS CHANGES",
            "line2": "AI FAST",
            "highlight_line": 2,
            "badge": "BREAKTHROUGH",
            "focal_type": "versus_split",
            "palette": palette_default,
        }

    tokens = [w for w in re.findall(r"[A-Za-z0-9]+", clean_t.upper()) if len(w) > 2][:3]
    l1 = " ".join(tokens[:2]) if len(tokens) >= 2 else "HOW AI"
    l2 = tokens[2] + "!" if len(tokens) >= 3 else "WORKS NOW"
    return {
        "line1": l1[:13],
        "line2": l2[:13],
        "highlight_line": 2,
        "badge": "AI EXPLAINED",
        "focal_type": "robot_amazed",
        "palette": palette_default,
    }


def _draw_radial_glow(
    canvas: Image.Image,
    center: tuple[int, int],
    radius: int,
    color: tuple[int, int, int],
    intensity: float = 0.85,
) -> None:
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    steps = 12
    for i in range(steps, 0, -1):
        r = int(radius * (i / steps))
        alpha = int(255 * intensity * ((1.0 - i / (steps + 1)) ** 1.8) * 0.28)
        odraw.ellipse(
            [center[0] - r, center[1] - r, center[0] + r, center[1] + r],
            fill=(*color, max(4, min(200, alpha))),
        )
    overlay = overlay.filter(ImageFilter.GaussianBlur(18))
    canvas.alpha_composite(overlay)


def _draw_focal_subject(
    canvas: Image.Image,
    cx: int,
    cy: int,
    focal_type: str,
    pal: dict[str, tuple[int, int, int]],
) -> None:
    draw = ImageDraw.Draw(canvas)

    if focal_type == "neural_core":
        # Glowing holographic multi-node AI core
        nodes = [
            (cx - 150, cy - 110),
            (cx + 150, cy - 110),
            (cx - 165, cy + 95),
            (cx + 165, cy + 95),
            (cx, cy - 180),
        ]
        for nx, ny in nodes:
            draw.line([(cx, cy), (nx, ny)], fill=(*pal["accent"], 220), width=6)
            draw.ellipse([nx - 26, ny - 26, nx + 26, ny + 26], fill=pal["bg_mid"], outline=pal["accent"], width=5)
            draw.ellipse([nx - 10, ny - 10, nx + 10, ny + 10], fill=(255, 255, 255))
        draw.ellipse([cx - 110, cy - 110, cx + 110, cy + 110], fill=pal["robot_body"], outline=pal["accent"], width=8)
        draw.ellipse([cx - 65, cy - 65, cx + 65, cy + 65], fill=pal["glow_a"], outline=(255, 255, 255), width=4)
        draw.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=(255, 255, 255))
        return

    if focal_type == "versus_split":
        # Dramatic Old vs New AI power ring + lightning emblem
        draw.ellipse([cx - 175, cy - 175, cx + 175, cy + 175], fill=(22, 30, 52), outline=pal["accent"], width=7)
        draw.arc([cx - 198, cy - 198, cx + 198, cy + 198], start=20, end=160, fill=pal["glow_a"], width=10)
        draw.arc([cx - 198, cy - 198, cx + 198, cy + 198], start=200, end=340, fill=pal["glow_b"], width=10)
        bolt = [
            (cx + 24, cy - 115),
            (cx - 58, cy + 8),
            (cx + 4, cy + 8),
            (cx - 26, cy + 118),
            (cx + 66, cy - 10),
            (cx + 4, cy - 10),
        ]
        draw.polygon(bolt, fill=pal["accent"], outline=(255, 255, 255), width=4)
        return

    # Expressive 3D-shaded AI robot presenter close-up (amazed or warning)
    # Shoulders / torso
    draw.rounded_rectangle(
        [cx - 155, cy + 115, cx + 155, cy + 290],
        radius=48,
        fill=pal["robot_body"],
        outline=pal["robot_rim"],
        width=6,
    )
    # Chest energy core
    draw.ellipse([cx - 38, cy + 155, cx + 38, cy + 231], fill=pal["glow_a"], outline=(255, 255, 255), width=4)

    # Antenna
    draw.line([(cx, cy - 150), (cx, cy - 215)], fill=pal["robot_rim"], width=8)
    draw.ellipse([cx - 18, cy - 235, cx + 18, cy - 199], fill=pal["accent"], outline=(255, 255, 255), width=3)

    # Head shell with rim light
    draw.rounded_rectangle(
        [cx - 150, cy - 150, cx + 150, cy + 120],
        radius=68,
        fill=(38, 50, 74),
        outline=pal["robot_rim"],
        width=7,
    )
    # Dark glossy visor
    draw.rounded_rectangle(
        [cx - 122, cy - 105, cx + 122, cy + 68],
        radius=42,
        fill=(10, 15, 30),
        outline=(148, 163, 184),
        width=3,
    )

    eye_color = (250, 204, 21) if focal_type == "robot_warning" else (56, 189, 248)
    if focal_type == "robot_warning":
        # Intense angled eyes + alert symbol
        draw.ellipse([cx - 86, cy - 68, cx - 22, cy - 4], fill=eye_color)
        draw.ellipse([cx + 22, cy - 68, cx + 86, cy - 4], fill=eye_color)
        draw.ellipse([cx - 64, cy - 46, cx - 40, cy - 22], fill=(15, 23, 42))
        draw.ellipse([cx + 40, cy - 46, cx + 64, cy - 22], fill=(15, 23, 42))
        draw.line([(cx - 95, cy - 82), (cx - 18, cy - 62)], fill=(239, 68, 68), width=8)
        draw.line([(cx + 18, cy - 62), (cx + 95, cy - 82)], fill=(239, 68, 68), width=8)
        draw.rounded_rectangle([cx - 48, cy + 20, cx + 48, cy + 44], radius=10, fill=(239, 68, 68))
    else:
        # Wide amazed glowing eyes + surprised mouth
        draw.ellipse([cx - 90, cy - 76, cx - 18, cy - 4], fill=eye_color)
        draw.ellipse([cx + 18, cy - 76, cx + 90, cy - 4], fill=eye_color)
        draw.ellipse([cx - 66, cy - 58, cx - 44, cy - 36], fill=(255, 255, 255))
        draw.ellipse([cx + 42, cy - 58, cx + 64, cy - 36], fill=(255, 255, 255))
        draw.ellipse([cx - 28, cy + 12, cx + 28, cy + 50], fill=(255, 255, 255), outline=eye_color, width=4)


def render_viral_thumbnail(
    hook_spec: dict[str, Any],
    layout: str,
    output_path: Path,
) -> Path:
    """Renders a high-contrast, mobile-readable 1280x720 YouTube thumbnail."""
    w, h = 1280, 720
    pal = PALETTES.get(hook_spec.get("palette", "crimson_gold"), PALETTES["crimson_gold"])

    # Gradient studio background
    y_idx = np.linspace(0.0, 1.0, h)[:, None]
    x_idx = np.linspace(0.0, 1.0, w)[None, :]
    blend = np.clip(0.65 * x_idx + 0.35 * y_idx, 0.0, 1.0)
    bg_arr = np.zeros((h, w, 3), dtype=np.uint8)
    for c in range(3):
        bg_arr[:, :, c] = np.clip(
            pal["bg_dark"][c] * (1.0 - blend) + pal["bg_mid"][c] * blend, 0, 255
        ).astype(np.uint8)

    canvas = Image.fromarray(bg_arr, mode="RGB").convert("RGBA")

    left_subject = layout == "left_subject_right_text"
    subj_x = 300 if left_subject else 980
    subj_y = 395
    text_area_x = 560 if left_subject else 70

    _draw_radial_glow(canvas, (subj_x, subj_y - 20), 340, pal["glow_a"], intensity=0.95)
    _draw_radial_glow(canvas, (text_area_x + 310, 360), 320, pal["glow_b"], intensity=0.45)

    # Subtle perspective tech grid
    grid_overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid_overlay)
    for gx in range(0, w, 64):
        gdraw.line([(gx, 0), (gx, h)], fill=(255, 255, 255, 16), width=1)
    for gy in range(0, h, 64):
        gdraw.line([(0, gy), (w, gy)], fill=(255, 255, 255, 16), width=1)
    canvas.alpha_composite(grid_overlay)

    # Focal character / core
    _draw_focal_subject(canvas, subj_x, subj_y, hook_spec.get("focal_type", "robot_amazed"), pal)

    draw = ImageDraw.Draw(canvas)

    # High-contrast directional arrow in the clean gap between hook and subject
    if left_subject:
        arrow_pts = [(458, 178), (535, 198), (508, 216), (528, 246), (498, 262), (478, 232), (454, 248)]
    else:
        arrow_pts = [(822, 178), (745, 198), (772, 216), (752, 246), (782, 262), (802, 232), (826, 248)]
    draw.polygon(arrow_pts, fill=pal["glow_a"], outline=(255, 255, 255), width=4)

    # Top pill badge
    badge_text = hook_spec.get("badge", "AI EXPLAINED")
    badge_font = get_font(34)
    b_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw = (b_bbox[2] - b_bbox[0]) + 46
    bx = text_area_x if left_subject else 70
    by = 110
    draw.rounded_rectangle([bx, by, bx + bw, by + 62], radius=14, fill=pal["badge_bg"], outline=(255, 255, 255), width=3)
    draw.text((bx + 23, by + 12), badge_text, font=badge_font, fill=(255, 255, 255))

    # Massive 2-line impact typography (auto-fit width <= 650px)
    lines = [hook_spec.get("line1", "HOW AI"), hook_spec.get("line2", "REALLY WORKS")]
    hl_idx = 0 if hook_spec.get("highlight_line") == 1 else 1
    y_cursor = 215

    for idx, line in enumerate(lines):
        font_size = 122
        font = get_font(font_size)
        while font_size > 62:
            font = get_font(font_size)
            bbox = draw.textbbox((0, 0), line, font=font, stroke_width=8)
            if (bbox[2] - bbox[0]) <= 645:
                break
            font_size -= 6

        fill_col = pal["accent"] if idx == hl_idx else (255, 255, 255)
        # Drop shadow
        draw.text((text_area_x + 7, y_cursor + 8), line, font=font, fill=(0, 0, 0), stroke_width=10, stroke_fill=(0, 0, 0))
        # Crisp foreground with thick dark stroke
        draw.text((text_area_x, y_cursor), line, font=font, fill=fill_col, stroke_width=8, stroke_fill=(8, 12, 24))
        y_cursor += font_size + 28

    # Bold outer frame border
    draw.rectangle([10, 10, w - 10, h - 10], outline=pal["accent"], width=8)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(output_path), format="JPEG", quality=95, optimize=True)
    return output_path


def fetch_channel_videos_with_stats(youtube: Any, max_videos: int = 30) -> tuple[str, list[dict[str, Any]]]:
    ch_resp = youtube.channels().list(part="id,contentDetails", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found for authenticated account.")
    own_channel_id = items[0]["id"]
    uploads_pid = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    video_ids: list[str] = []
    page_token = None
    while True:
        pl_resp = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_pid,
            maxResults=50,
            pageToken=page_token,
        ).execute()
        for it in pl_resp.get("items", []):
            vid = it.get("contentDetails", {}).get("videoId")
            if vid:
                video_ids.append(vid)
                if max_videos > 0 and len(video_ids) >= max_videos:
                    break
        if max_videos > 0 and len(video_ids) >= max_videos:
            break
        page_token = pl_resp.get("nextPageToken")
        if not page_token:
            break

    videos: list[dict[str, Any]] = []
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        v_resp = youtube.videos().list(part="snippet,statistics,contentDetails", id=",".join(batch)).execute()
        for v in v_resp.get("items", []):
            snip = v.get("snippet", {})
            stats = v.get("statistics", {})
            dur = parse_iso8601_duration_seconds(v.get("contentDetails", {}).get("duration", ""))
            title = clean_text(snip.get("title", ""))
            is_short = "#shorts" in title.lower() or "#short" in title.lower() or (0 < dur <= 62)
            videos.append(
                {
                    "id": v["id"],
                    "title": title,
                    "description": clean_text(snip.get("description", "")),
                    "published_at": snip.get("publishedAt", ""),
                    "duration_sec": dur,
                    "is_short": is_short,
                    "views": int(stats.get("viewCount", 0) or 0),
                }
            )
    return own_channel_id, videos


def load_json_state(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return dict(default)


def save_json_state(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Learn viral thumbnail skills and update new YouTube videos.")
    parser.add_argument("--backfill", action="store_true", help="Scan all channel videos instead of latest 30.")
    parser.add_argument("--dry-run", action="store_true", help="Preview and render thumbnails without uploading.")
    parser.add_argument("--include-shorts", action="store_true", help="Also attempt thumbnail updates on Shorts.")
    args = parser.parse_args()

    backfill = args.backfill or (os.environ.get("BACKFILL_EXISTING", "false").strip().lower() == "true")
    dry_run = args.dry_run or (os.environ.get("DRY_RUN", "false").strip().lower() == "true")
    include_shorts = args.include_shorts or (os.environ.get("INCLUDE_SHORTS", "false").strip().lower() == "true")
    max_updates = int(os.environ.get("MAX_THUMBNAIL_UPDATES", "10"))

    repo_root = Path(__file__).resolve().parent
    state_dir = repo_root / ".github" / "state"
    skill_path = state_dir / "viral_thumbnail_skill.json"
    consolidated_path = state_dir / "consolidated_viral_skill.json"
    history_path = state_dir / "thumbnail_sync_history.json"
    preview_dir = repo_root / "outputs" / "thumbnails"

    history = load_json_state(history_path, {"updated_videos": {}})
    updated_map: dict[str, Any] = history.setdefault("updated_videos", {})

    print("======================================================================")
    print("🎨 VIRAL THUMBNAIL SKILL LEARNER & AUTO-UPDATER")
    print(f"   Mode: {'BACKFILL' if backfill else 'NEW / RECENT (latest 30)'} | Dry-Run: {dry_run}")
    print("======================================================================")

    try:
        youtube = get_youtube_client()
        own_channel_id, channel_videos = fetch_channel_videos_with_stats(
            youtube, max_videos=(0 if backfill else 30)
        )
        own_top = sorted(channel_videos, key=lambda v: v["views"], reverse=True)[:5]

        skill = learn_viral_thumbnail_skill(
            youtube=youtube,
            own_channel_id=own_channel_id,
            own_top_videos=own_top,
            skill_path=skill_path,
            consolidated_skill_path=consolidated_path,
        )

        print(f"🎬 Step 2: Checking {len(channel_videos)} channel video(s) for thumbnail upgrades...")
        updated_count = 0
        skipped_count = 0

        for vid in channel_videos:
            vid_id = vid["id"]
            if vid["is_short"] and not include_shorts:
                skipped_count += 1
                continue
            if vid_id in updated_map:
                skipped_count += 1
                continue
            if updated_count >= max_updates:
                print(f"   ⏸️ Reached MAX_THUMBNAIL_UPDATES={max_updates} for this run.")
                break

            hook_spec = generate_viral_thumb_hook(vid["title"], vid["description"], skill)
            thumb_file = preview_dir / f"{vid_id}_viral_thumb.jpg"
            render_viral_thumbnail(hook_spec, skill.get("preferred_layout", "left_subject_right_text"), thumb_file)

            if dry_run:
                print(
                    f"   🧪 [Dry-Run] '{vid['title'][:52]}' -> [{hook_spec['line1']} / {hook_spec['line2']}] ({thumb_file.name})"
                )
                updated_count += 1
                continue

            try:
                youtube.thumbnails().set(
                    videoId=vid_id,
                    media_body=MediaFileUpload(str(thumb_file), mimetype="image/jpeg"),
                ).execute()
                updated_map[vid_id] = {
                    "title": vid["title"],
                    "hook": f"{hook_spec['line1']} {hook_spec['line2']}",
                    "palette": hook_spec["palette"],
                    "focal_type": hook_spec["focal_type"],
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                updated_count += 1
                print(
                    f"   ✅ Updated thumbnail on '{vid['title'][:52]}' -> [{hook_spec['line1']} / {hook_spec['line2']}]"
                )
            except HttpError as e:
                err_str = str(e)
                if "quotaExceeded" in err_str or "429" in err_str:
                    print("⚠️ YouTube API quota reached. Stopping cleanly; remaining videos will update next run.")
                    break
                print(f"   ⚠️ Thumbnail update note for {vid_id}: {e}")

        if not dry_run:
            save_json_state(history_path, history)

        print("----------------------------------------------------------------------")
        print(f"✅ Complete! Thumbnails updated: {updated_count} | Skipped/Already upgraded: {skipped_count}")
        print("======================================================================")

    except HttpError as e:
        if "insufficientPermissions" in str(e) or "403" in str(e):
            print("\n❌ YOUTUBE OAUTH SCOPE ERROR (403 insufficientPermissions):")
            print(f"   Regenerate YOUTUBE_REFRESH_TOKEN with scope: {YOUTUBE_MANAGE_SCOPE}")
            sys.exit(1)
        raise


if __name__ == "__main__":
    main()
