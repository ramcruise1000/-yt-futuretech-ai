# ==========================================
# PIPELINE.PY - FUTURE TECH AI PULSE AUTOMATION
# ==========================================
import os
import sys
import re
import json
import time
import random
import asyncio
import warnings
import urllib.parse
import numpy as np
from pathlib import Path
from datetime import datetime

import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont

warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = getattr(PIL.Image, "LANCZOS", getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS)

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
except ImportError:
    edge_tts = None

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

import requests
from moviepy.editor import (
    VideoClip, AudioFileClip, CompositeAudioClip, concatenate_videoclips
)

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = None
    MediaFileUpload = None
    Credentials = None
    Request = None
    HttpError = Exception

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

ANTI_REPETITION_STYLES = [
    {"key": "A", "name": "Mystery Investigation", "desc": "Uncover hidden facts, technical puzzles, and unexpected mechanics behind the technology."},
    {"key": "B", "name": "Future Prediction", "desc": "Project 5-10 years ahead, detailing how this breakthrough redefines daily life and global industry."},
    {"key": "C", "name": "Problem -> Solution", "desc": "Frame a critical global bottleneck or hardware limitation, followed by the breakthrough fixing it."},
    {"key": "D", "name": "Rise of a Technology", "desc": "Track the origin story, critical tipping point, and exponential momentum of the new tech."},
    {"key": "E", "name": "Technology Battle", "desc": "Compare competing architectures, tech titans, or engineering paradigms clashing for dominance."},
    {"key": "F", "name": "Hidden Impact", "desc": "Expose overlooked economic, societal, and hardware consequences hiding underneath headline updates."},
    {"key": "G", "name": "Beginner Explainer", "desc": "Use vivid analogies and simple step-by-step logic to make advanced tech instantly clear."},
    {"key": "H", "name": "Industry Transformation", "desc": "Analyze how massive legacy industries (automation, medicine, energy, software) are restructured overnight."}
]

def get_font(size, bold=True):
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf"
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return PIL.ImageFont.truetype(p, size)
            except Exception:
                pass
    return PIL.ImageFont.load_default()

def get_text_width(font, text):
    if hasattr(font, "getlength"):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r"\b(?:Ed|Edition)\.?\s*#?\s*\d+\b", "", str(text), flags=re.IGNORECASE)
    clean = re.sub(r"[^\x00-\x7F]+", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean

def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "Future Tech AI Pulse", "Artificial Intelligence", "AI News", "Tech Explainer", 
        "Robotics", "Future Technology", "AI Breakthrough", "Machine Learning", "Quantum Computing"
    ]
    topic_clean = re.sub(r"[^a-zA-Z0-9\s]", "", str(topic_title))
    extracted = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = sanitize_text(tag)
        if clean and clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:30]

def fetch_top_tech_news():
    print("📰 Ingesting latest AI & Tech Breakthroughs...")
    rss_feeds = [
        "https://news.google.com/rss/search?q=artificial+intelligence",
        "https://news.google.com/rss/search?q=quantum+computing"
    ]
    ai_keywords = ["ai", "quantum", "llm", "neural", "deep learning", "chip", "model", "breakthrough", "autonomous", "supercomputer", "agent"]
    news_items = []
    for url in rss_feeds:
        try:
            if feedparser:
                feed = feedparser.parse(url)
                for entry in feed.entries[:8]:
                    title = entry.get("title", "")
                    summary = entry.get("summary", "")[:300]
                    full_text = f"{title} {summary}".lower()
                    if any(kw in full_text for kw in ai_keywords):
                        clean_title = sanitize_text(title)
                        clean_summary = sanitize_text(summary)
                        news_items.append({"title": clean_title, "summary": clean_summary})
        except Exception as e:
            print(f"   ⚠️ RSS feed issue ({url}): {e}")
    if not news_items:
        news_items = [
            {
                "title": "Quantum Neural Computing Reaches 100x Reasoning Efficiency Threshold",
                "summary": "Next-generation hybrid quantum-silicon processors demonstrate zero-shot complex mathematical problem solving."
            }
        ]
    return news_items
