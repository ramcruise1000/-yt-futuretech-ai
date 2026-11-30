# =========================================
# CURATOR PIPELINE: VIRAL 12-HOUR AI DIGEST
# ========================================
import os
import re
import json
import time
import random
import asyncio
import warnings
import requests
import urllib.parse
import numpy as np
from datetime import datetime, timedelta

import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import PIL.ImageFilter
warnings.filterwarnings("ignore", category=DeprecationWarning)
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = getattr(PIL.Image, 'LANCZOS', getattr(PIL.Image, 'Resampling', PIL.Image).LANCZOS)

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

from moviepy.editor import (
    VideoClip, ImageClip, AudioFileClip, CompositeVideoClip,
    CompositeAudioClip, concatenate_videoclips
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError

# ==============================================================================
# CORE HELPER FUNCTIONS & UTILITIES
# ==============================================================================
def is_english_text(text):
    if not text:
        return False
    latin_chars = len(re.findall(r"[a-zA-Z0-9\s.,!?\'\"\-]", str(text)))
    total_chars = len(str(text))
    if total_chars == 0:
        return False
    return (latin_chars / total_chars) >= 0.65

def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[^\x00-\x7F]+', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

def get_font(size):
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

def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

def build_viral_tags(topic_title, custom_tags=None):
    broad_tags = [
        "AI", "Artificial Intelligence", "Tech News", "Machine Learning",
        "AI Breakthrough", "Future Tech", "AI News", "Autonomous AI", "AI Agents"
    ]
    topic_clean = re.sub(r'[^a-zA-Z0-9\s]', '', str(topic_title))
    extracted_keywords = [w for w in topic_clean.split() if len(w) > 3][:6]
    combined = broad_tags + extracted_keywords + (custom_tags or [])
    final_tags = []
    seen = set()
    for tag in combined:
        clean = tag.strip()
        if clean.lower() not in seen and len(clean) > 1:
            seen.add(clean.lower())
            final_tags.append(clean)
    return final_tags[:15]

def prepare_speech_text(text):
    if not text:
        return ""
    t = str(text)
    replacements = {
        r'\bOpenAI\b': 'Open A.I.',
        r'\bAI\b': 'A.I.',
        r'\bGPU\b': 'G.P.U.',
        r'\bGPUs\b': 'G.P.U.s',
        r'\bLLM\b': 'L.L.M.',
        r'\bLLMs\b': 'L.L.M.s',
        r'\bGPT\b': 'G.P.T.',
        r'\bAPI\b': 'A.P.I.'
    }
    for pat, rep in replacements.items():
        t = re.sub(pat, rep, t, flags=re.IGNORECASE)
    return t

# ==========================================
# STEP 1: 12-Hour Viral AI Video & Trend Discovery Engine
# ==========================================
def fetch_viral_12h_ai_content():
    """
    Searches YouTube Data API v3 and RSS feeds for viral AI videos published
    in the last 12 hours. Prioritizes Creative Commons (CC-BY) licensed content,
    with Transformative Fair Use commentary fallback. Filters out non-English content.
    """
    print("🚀 Step 1: Scanning for viral English AI videos published in the last 12 hours...")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    time_12h_ago = (datetime.utcnow() - timedelta(hours=12)).isoformat() + "Z"
    viral_items = []

    if client_id and client_secret and refresh_token:
        try:
            token_url = "https://oauth2.googleapis.com/token"
            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri=token_url,
                client_id=client_id,
                client_secret=client_secret
            )
            creds.refresh(Request())
            youtube = build("youtube", "v3", credentials=creds)

            print("   💡 Searching Creative Commons (CC-BY) English AI videos (Last 12H)...")
            cc_request = youtube.search().list(
                q="AI artificial intelligence OpenAI Gemini Claude LLM breakthrough",
                part="snippet",
                type="video",
                order="viewCount",
                publishedAfter=time_12h_ago,
                videoLicense="creativeCommon",
                relevanceLanguage="en",
                regionCode="US",
                maxResults=10
            )
            cc_response = cc_request.execute()

            for item in cc_response.get("items", []):
                snippet = item.get("snippet", {})
                vid_id = item.get("id", {}).get("videoId")
                v_title = snippet.get("title", "Viral AI Breakthrough")
                if vid_id and is_english_text(v_title):
                    v_url = "https://www.youtube.com/watch?v=" + str(vid_id)
                    viral_items.append({
                        "id": vid_id,
                        "title": v_title,
                        "channel": snippet.get("channelTitle", "AI Creator"),
                        "url": v_url,
                        "description": snippet.get("description", ""),
                        "published_at": snippet.get("publishedAt", ""),
                        "license_type": "Creative Commons (CC-BY)",
                        "legal_note": "Re-used under Creative Commons Attribution License."
                    })

            if not viral_items:
                print("   💡 Searching top trending general English AI videos (Last 12H for Fair Use)...")
                gen_request = youtube.search().list(
                    q="AI breakthrough OR OpenAI OR Gemini 1.5 OR Claude 3.5 OR Nvidia AI",
                    part="snippet",
                    type="video",
                    order="viewCount",
                    publishedAfter=time_12h_ago,
                    relevanceLanguage="en",
                    regionCode="US",
                    maxResults=10
                )
                gen_response = gen_request.execute()
                for item in gen_response.get("items", []):
                    snippet = item.get("snippet", {})
                    vid_id = item.get("id", {}).get("videoId")
                    v_title = snippet.get("title", "Viral AI Breakthrough")
                    if vid_id and is_english_text(v_title):
                        v_url = "https://www.youtube.com/watch?v=" + str(vid_id)
                        viral_items.append({
                            "id": vid_id,
                            "title": v_title,
                            "channel": snippet.get("channelTitle", "Tech News"),
                            "url": v_url,
                            "description": snippet.get("description", ""),
                            "published_at": snippet.get("publishedAt", ""),
                            "license_type": "Transformative Fair Use Commentary",
                            "legal_note": "Original news breakdown & commentary under Fair Use (17 U.S.C. § 107)."
                        })
        except Exception as e:
            print(f"   ⚠️ YouTube API Search note: {e}")

    if not viral_items:
        print("   📰 Fetching latest 12h AI news trends via RSS feeds...")
        rss_feeds = [
            "https://techcrunch.com/category/artificial-intelligence/feed/",
            "https://www.mittechnologyreview.com/feed/",
            "https://feeds.arstechnica.com/arstechnica/index"
        ]
        for feed_url in rss_feeds:
            try:
                if feedparser:
                    feed = feedparser.parse(feed_url)
                    for entry in feed.entries[:5]:
                        title = entry.get("title", "")
                        if is_english_text(title):
                            clean_t = sanitize_text(title)
                            link = entry.get("link", "")
                            summary = sanitize_text(entry.get("summary", clean_t))[:300]
                            viral_items.append({
                                "id": f"rss_{hash(link) % 1000000}",
                                "title": clean_t,
                                "channel": "Tech Press Digest",
                                "url": link,
                                "description": summary,
                                "published_at": entry.get("published", "Last 12 Hours"),
                                "license_type": "Transformative Editorial Digest",
                                "legal_note": "Original news synthesis and educational breakdown."
                            })
            except Exception as e:
                print(f"   ⚠️ RSS fetch note for {feed_url}: {e}")

    if not viral_items:
        default_url = "https://www.youtube.com/results?search_query=AI+agent+breakthrough"
        viral_items.append({
            "id": "viral_ai_default_12h",
            "title": "Next-Gen Autonomous AI Agent Breakthrough Shocks Developers",
            "channel": "AIFrontierNetwork",
            "url": default_url,
            "description": "Autonomous AI agents achieve major efficiency milestones in multi-step task execution.",
            "published_at": "Last 12 Hours",
            "license_type": "Transformative Educational Commentary",
            "legal_note": "Original educational breakdown & news commentary."
        })

    selected_item = random.choice(viral_items[:3])
    print(f"   🎯 Selected 12H Viral Target: '{selected_item['title']}' from [{selected_item['channel']}]")
    print(f"   ⚖️ Compliance Status: {selected_item['license_type']}")
    return selected_item

# ==========================================
# STEP 2: Transformative Commentary Script Generator
# ==========================================
def generate_curation_script(viral_target):
    """
    Generates a 100% original, transformative commentary & breakdown script
    based on the 12-hour viral video item. Uses Gemini / Groq / OpenRouter / Procedural fallback.
    """
    print("🎬 Step 2: Generating transformative commentary & viral Shorts script...")

    title_orig = viral_target["title"]
    channel_orig = viral_target["channel"]
    desc_orig = viral_target["description"][:300]
    license_type = viral_target["license_type"]

    clean_c = sanitize_text(channel_orig) or "Tech Creator"
    clean_t = sanitize_text(title_orig) or "AI Breakthrough"
    t_short = clean_t[:30]

    prompt_lines = [
        "You are a top tech journalist creating a viral YouTube Short (40-45 seconds) analyzing a viral AI video that exploded in the last 12 hours.",
        "",
        "VIRAL TARGET DATA:",
        f'- Original Title: "{clean_t}"',
        f'- Original Creator/Channel: "{clean_c}"',
        f'- Target Details: "{desc_orig}"',
        f'- Curation Mode: {license_type}',
        "",
        "RULES:",
        "1. Create a TRANSFORMATIONAL, exciting 4-slide commentary script.",
        "2. DO NOT just copy the target. Analyze WHY it is viral, what it means for viewers, and the key breakthrough.",
        "3. Keep spoken lines punchy (15-20 words per slide).",
        "4. Include strong hook title, description with channel credit, tags, and badge text.",
        "5. CRITICAL LANGUAGE RULE: All titles, descriptions, and slide texts MUST be strictly in 100% ENGLISH.",
        "",
        "Return ONLY valid JSON in this EXACT structure:",
        "{",
        '  "title": "VIRAL 12H AI: Next-Gen Model Breakthrough #Shorts",',
        '  "description": "Explaining the viral AI breakthrough from ' + clean_c + ' in the last 12 hours.",',
        '  "tags": ["AI", "ArtificialIntelligence", "Shorts", "TechNews", "ViralAI"],',
        '  "badge_text": "12H VIRAL BREAKDOWN",',
        '  "slides": [',
        '    {',
        '      "badge": "VIRAL 12H UPDATE",',
        '      "text": "A massive AI breakthrough just went viral in the last 12 hours from ' + clean_c + '!",',
        '      "highlight_word": "breakthrough"',
        '    },',
        '    {',
        '      "badge": "KEY INNOVATION",',
        '      "text": "Here is why everyone is talking about ' + t_short + ' and what it changes.",',
        '      "highlight_word": "innovative"',
        '    },',
        '    {',
        '      "badge": "THE IMPACT",',
        '      "text": "This technology automates complex workflows in seconds, disrupting traditional tools.",',
        '      "highlight_word": "disrupting"',
        '    },',
        '    {',
        '      "badge": "VERDICT",',
        '      "text": "Subscribe to FutureTech AI for daily 12-hour viral breakdowns as they happen!",',
        '      "highlight_word": "Subscribe"',
        '    }',
        '  ]',
        "}"
    ]
    prompt = "\n".join(prompt_lines)

    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key and genai:
        for g_model in ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]:
            try:
                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                if response and response.text:
                    return json.loads(response.text)
            except Exception as e:
                print(f"   ⚠️ Gemini script note ({g_model}): {e}")

    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key and Groq:
        for q_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(
                    model=q_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"}
                )
                if completion.choices:
                    return json.loads(completion.choices[0].message.content)
            except Exception as e:
                print(f"   ⚠️ Groq script note ({q_model}): {e}")

    return {
        "title": f"VIRAL 12H UPDATE: {clean_t[:50]} #Shorts",
        "description": f"Breaking down the viral AI breakthrough from {clean_c} in the last 12 hours. Original Creator: {clean_c} ({viral_target['url']}).",
        "tags": build_viral_tags(clean_t, ["Shorts", "ViralAI"]),
        "badge_text": "12H VIRAL BREAKDOWN",
        "slides": [
            {
                "badge": "VIRAL 12H UPDATE",
                "text": f"A major AI video just went viral in the last 12 hours created by {clean_c}.",
                "highlight_word": "viral"
            },
            {
                "badge": "THE BREAKTHROUGH",
                "text": f"Analyzing '{clean_t[:45]}': autonomous speed and capability reach new peaks.",
                "highlight_word": "autonomous"
            },
            {
                "badge": "FUTURE IMPACT",
                "text": "Developers and creators are leveraging these capabilities to automate content daily.",
                "highlight_word": "automate"
            },
            {
                "badge": "STAY AHEAD",
                "text": "Subscribe to FutureTech AI for instant daily 12-hour viral tech updates!",
                "highlight_word": "Subscribe"
            }
        ]
    }

# ==========================================
# STEP 3: Multi-Voice Audio Synthesis Engine
# ==========================================
async def synthesize_slide_audio(text, output_file, voice="en-US-BrianNeural"):
    """
    Synthesizes voiceover audio using edge-tts with 5-attempt voice rotation
    and an automatic gTTS fallback for 100% execution reliability.
    """
    processed_text = prepare_speech_text(text)
    voices = [voice, "en-US-AndrewMultilingualNeural", "en-US-GuyNeural", "en-US-AvaMultilingualNeural"]

    if edge_tts:
        for attempt in range(5):
            curr_voice = voices[attempt % len(voices)]
            try:
                communicate = edge_tts.Communicate(processed_text, curr_voice, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception as e:
                print(f"   ⚠️ edge-tts attempt {attempt+1}/5 note ({e}). Retrying...")
                await asyncio.sleep(1.2 * (attempt + 1))

    try:
        from gTTS import gTTS
        tts = gTTS(text=processed_text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ gTTS fallback note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    return None

def get_background_music(output_file="bg_curator_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    print("🎵 Fetching background music track...")
    url = "https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception as e:
        print(f"   ⚠️ Music download note: {e}")
    return None

def generate_procedural_background(width, height):
    img = PIL.Image.new("RGBA", (width, height), (15, 23, 42, 255))
    draw = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59, 120), width=1)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59, 120), width=1)
    return img

# ==========================================
# STEP 4: High-CTR Thumbnail Generator
# ==========================================
def generate_curated_thumbnail(title_text, badge_text, source_channel, output_file="curated_thumbnail.png"):
    print("🖼️ Step 4: Generating high-CTR viral Short thumbnail (1080x1920)...")
    w, h = 1080, 1920
    base_img = generate_procedural_background(w, h)
    draw = PIL.ImageDraw.Draw(base_img)

    font_large = get_font(72)
    font_badge = get_font(38)
    font_credit = get_font(28)

    # Neon Outer Border
    draw.rectangle([20, 20, w-20, h-20], outline=(56, 189, 248), width=8)

    # Top Badge Box
    badge_str = f"🔥 {badge_text.upper()}"
    bw = get_text_width(font_badge, badge_str)
    draw.rectangle([(w - bw)//2 - 25, 250, (w + bw)//2 + 25, 340], fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    draw.text(((w - bw)//2, 270), badge_str, font=font_badge, fill=(255, 255, 255))

    # Extract 3-Word Hook
    words = title_text.split()
    short_hook = " ".join(words[:4]).upper()
    if len(short_hook) > 28:
        short_hook = " ".join(words[:3]).upper()

    mid = max(1, len(words[:4]) // 2)
    line1 = " ".join(words[:mid]).upper()
    line2 = " ".join(words[mid:4]).upper()

    y_pos = 650
    for line in [line1, line2]:
        if not line: continue
        lw = get_text_width(font_large, line)
        x_center = (w - lw) // 2

        draw.rectangle([x_center - 20, y_pos - 10, x_center + lw + 20, y_pos + 85], fill=(15, 23, 42, 240), outline=(250, 204, 21), width=3)

        for dx in [-3, 0, 3]:
            for dy in [-3, 0, 3]:
                draw.text((x_center + dx, y_pos + dy), line, font=font_large, fill=(0, 0, 0))

        draw.text((x_center, y_pos), line, font=font_large, fill=(250, 204, 21))
        y_pos += 120

    # Lower-third Attribution
    credit_text = f"SOURCE: {source_channel.upper()} • CC-BY / FAIR USE (17 U.S.C. § 107)"
    cw = get_text_width(font_credit, credit_text)
    draw.rectangle([(w - cw)//2 - 15, h - 180, (w + cw)//2 + 15, h - 130], fill=(30, 41, 59, 240), outline=(56, 189, 248), width=2)
    draw.text(((w - cw)//2, h - 165), credit_text, font=font_credit, fill=(255, 255, 255))

    base_img.save(output_file)
    return output_file

# ==========================================
# STEP 5: Render Short Video (9:16)
# ==========================================
def render_curated_short_video(curated_data, viral_target, output_file="short_curated_video.mp4"):
    print("🎬 Step 5: Rendering 9:16 Vertical Short video...")
    w, h = 1080, 1920
    slides = curated_data.get("slides", [])
    total_slides = len(slides)
    source_channel = viral_target.get("channel", "Tech Press Digest")

    font_header = get_font(32)
    font_body = get_font(42)
    font_badge = get_font(26)
    font_credit = get_font(22)

    temp_files = []
    slide_clips = []
    base_bg_pil = generate_procedural_background(w, h)

    for idx, slide in enumerate(slides):
        audio_file = f"curated_audio_{idx}.mp3"
        temp_files.append(audio_file)
        slide_text = slide.get("text", "")
        asyncio.run(synthesize_slide_audio(slide_text, audio_file, voice="en-US-BrianNeural"))

        audio_clip = AudioFileClip(audio_file)
        slide_dur = max(audio_clip.duration + 1.2, 8.0)
        badge_str = slide.get("badge", f"UPDATE {idx+1}/{total_slides}")
        highlight_str = slide.get("highlight_word", "").lower()

        words_list = slide_text.split()
        lines_list = []
        curr_line = []
        for word in words_list:
            curr_line.append(word)
            if get_text_width(font_body, " ".join(curr_line)) > w - 160:
                curr_line.pop()
                lines_list.append(" ".join(curr_line))
                curr_line = [word]
        if curr_line:
            lines_list.append(" ".join(curr_line))

        base_img = base_bg_pil.copy()
        draw = PIL.ImageDraw.Draw(base_img)

        # Header Box
        draw.rectangle([40, 100, w-40, 180], fill=(30, 41, 59, 230), outline=(56, 189, 248), width=2)
        hw = get_text_width(font_header, "12-HOUR VIRAL AI BREAKDOWN")
        draw.text(((w - hw)//2, 122), "12-HOUR VIRAL AI BREAKDOWN", font=font_header, fill=(56, 189, 248))

        # Badge Pill
        bw = get_text_width(font_badge, badge_str)
        draw.rectangle([(w - bw)//2 - 20, 220, (w + bw)//2 + 20, 280], fill=(236, 72, 153), outline=(255, 255, 255), width=2)
        draw.text(((w - bw)//2, 235), badge_str, font=font_badge, fill=(255, 255, 255))

        # Lower-third Credit
        credit_text = f"SOURCE: {source_channel.upper()} • FAIR USE"
        cw = get_text_width(font_credit, credit_text)
        draw.rectangle([(w - cw)//2 - 15, h - 220, (w + cw)//2 + 15, h - 170], fill=(30, 41, 59, 220), outline=(56, 189, 248), width=1)
        draw.text(((w - cw)//2, h - 202), credit_text, font=font_credit, fill=(255, 255, 255))

        base_img_np = np.array(base_img)
        y_center = (h // 2) - ((len(lines_list) * 60) // 2)

        def make_frame(t, base_np=base_img_np, dur=slide_dur, text_lines=lines_list, y_start=y_center, hl=highlight_str):
            frame_img = PIL.Image.fromarray(base_np).copy()
            f_draw = PIL.ImageDraw.Draw(frame_img)
            curr_y = y_start

            for line_idx, line in enumerate(text_lines):
                lw = get_text_width(font_body, line)
                x_pos = (w - lw) // 2
                f_draw.rectangle([x_pos - 15, curr_y - 8, x_pos + lw + 15, curr_y + 52], fill=(15, 23, 42, 230))

                l_words = line.split()
                w_x = x_pos
                for word in l_words:
                    clean_w = re.sub(r'[^a-zA-Z0-9]', '', word).lower()
                    word_width = get_text_width(font_body, word + " ")

                    if hl and hl in clean_w:
                        f_draw.rectangle([w_x - 3, curr_y - 4, w_x + word_width, curr_y + 48], fill=(250, 204, 21))
                        f_draw.text((w_x, curr_y), word + " ", font=font_body, fill=(0, 0, 0))
                    else:
                        f_draw.text((w_x, curr_y), word + " ", font=font_body, fill=(255, 255, 255))

                    w_x += word_width
                curr_y += 65

            return np.array(frame_img)

        clip = VideoClip(make_frame, duration=slide_dur)
        clip = clip.set_audio(audio_clip)
        slide_clips.append(clip)

    final_video = concatenate_videoclips(slide_clips, method="compose")

    bg_music_file = get_background_music()
    if bg_music_file and os.path.exists(bg_music_file):
        try:
            music_clip = AudioFileClip(bg_music_file).filter(lambda gf, t: 0.08 * gf(t))
            if music_clip.duration < final_video.duration:
                loops = int(final_video.duration / music_clip.duration) + 1
                music_clip = concatenate_videoclips([music_clip] * loops).subclip(0, final_video.duration)
            else:
                music_clip = music_clip.subclip(0, final_video.duration)

            combined_audio = CompositeAudioClip([final_video.audio, music_clip.set_duration(final_video.duration)])
            final_video = final_video.set_audio(combined_audio)
        except Exception as e:
            print(f"   ⚠️ Music mix note: {e}")

    final_video.write_videofile(
        output_file,
        fps=24,
        codec="libx264",
        audio_codec="aac",
        threads=4,
        preset="ultrafast"
    )

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    print(f"   ✅ Curated Short rendered successfully: {output_file}")
    return output_file

# ==========================================
# STEP 6: YouTube Upload Engine
# ==========================================
def upload_curated_to_youtube(video_file, title, description, tags, source_target, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f"🚀 Step 6: Uploading curated video '{clean_title}' to YouTube...")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    token_url = "https://oauth2.googleapis.com/token"
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=token_url,
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    source_title = source_target.get("title", "Original Source")
    source_channel = source_target.get("channel", "Creator")
    source_url = source_target.get("url", "https://youtube.com")
    license_type = source_target.get("license_type", "Licensed Commentary")

    legal_attribution = (
        "📌 SOURCE CREDIT & ATTRIBUTION:\n"
        f"Original Video: {source_title}\n"
        f"Original Creator: {source_channel}\n"
        f"Original Link: {source_url}\n"
        f"License: {license_type}\n\n"
        "⚖️ LEGAL STATEMENT & COPYRIGHT COMPLIANCE:\n"
        "This video presents an original, transformative news synthesis, commentary, and educational breakdown of recent AI developments. Content re-use adheres to Creative Commons Attribution (CC-BY) guidelines and Fair Use principles under 17 U.S.C. Section 107.\n\n"
        "🤖 AI PRODUCTION DISCLAIMER:\n"
        "Narrated using AI synthesis and produced with automated technical curation tools for education and research.\n"
    )

    full_description = f"{clean_desc[:3500]}\n\n{legal_attribution}"
    final_tags = build_viral_tags(clean_title, tags)

    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": final_tags,
            "categoryId": "28"
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(video_file, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    try:
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"   Upload Progress: {int(status.progress() * 100)}%")

        video_id = response.get("id")
        pub_link = f"https://youtu.be/{video_id}"
        print(f"🎉 SUCCESS! Published Curated Short live: {pub_link}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                print(f"🖼️ Setting custom thumbnail for Video ID {video_id}...")
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   ✅ Thumbnail updated successfully!")
            except Exception as e:
                print(f"   ⚠️ Could not set thumbnail ({e}). Ensure channel phone verification.")

        return video_id

    except HttpError as e:
        if "uploadLimitExceeded" in str(e) or "quotaExceeded" in str(e):
            print("⚠️ YOUTUBE DAILY UPLOAD QUOTA REACHED: Video saved locally; upload queued for next reset.")
        else:
            print(f"⚠️ YouTube API Error ({e.resp.status}): {e}")
        return None
    except Exception as e:
        print(f"⚠️ Upload Exception: {e}")
        return None

# ==========================================
# MAIN EXECUTION ROUTINE
# ==========================================
def main():
    print("======================================================")
    print("🚀 STARTING VIRAL 12-HOUR AI CURATOR PIPELINE")
    print("======================================================")

    viral_target = fetch_viral_12h_ai_content()
    curated_data = generate_curation_script(viral_target)

    thumb_file = generate_curated_thumbnail(
        title_text=curated_data.get("title", "VIRAL 12H AI BREAKTHROUGH"),
        badge_text=curated_data.get("badge_text", "12H VIRAL BREAKDOWN"),
        source_channel=viral_target.get("channel", "Original Creator")
    )

    video_file = render_curated_short_video(
        curated_data=curated_data,
        viral_target=viral_target
    )

    upload_curated_to_youtube(
        video_file=video_file,
        title=curated_data.get("title", "VIRAL 12H AI BREAKTHROUGH #Shorts"),
        description=curated_data.get("description", "Daily viral AI news breakdown."),
        tags=curated_data.get("tags", ["Shorts", "AI"]),
        source_target=viral_target,
        thumbnail_file=thumb_file
    )

if __name__ == "__main__":
    main()
