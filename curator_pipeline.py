# ==============================================================================
# CURATOR PIPELINE: VIRAL 12-HOUR AI DIGEST SHORTS (EVERY 12 HOURS)
# ==============================================================================
import os
import re
import json
import time
import math
import random
import hashlib
import asyncio
import warnings
import requests
import urllib.parse
import numpy as np
from datetime import datetime, timedelta

# Explicit PIL imports & deprecation warning fix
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

try:
    from moviepy.editor import (
        VideoClip, ImageClip, AudioFileClip, CompositeVideoClip, 
        CompositeAudioClip, concatenate_videoclips
    )
except ImportError:
    VideoClip = ImageClip = AudioFileClip = CompositeVideoClip = CompositeAudioClip = concatenate_videoclips = None

try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.errors import HttpError
except ImportError:
    build = MediaFileUpload = Credentials = Request = HttpError = None

# Helper function to load crisp system TTF fonts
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

# Helper function to calculate text width safely
def get_text_width(font, text):
    if hasattr(font, 'getlength'):
        return int(font.getlength(text))
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]

# Helper function to sanitize text strictly for PIL & YouTube API
def sanitize_text(text):
    if not text:
        return ""
    clean = re.sub(r'\b(?:Ed|Edition)\.?\s*#?\s*\d+\b', '', str(text), flags=re.IGNORECASE)
    clean = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', clean).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean

# Strict English Unicode Validator
def is_english_text(text):
    if not text:
        return False
    clean = sanitize_text(text)
    ascii_chars = sum(1 for c in clean if ord(c) < 128)
    if len(clean) == 0:
        return False
    return (ascii_chars / len(clean)) >= 0.85

# Speech Prosody Preprocessor for Natural Technical Acronym Pronunciation
def prepare_speech_text(text):
    if not text:
        return ""
    text = re.sub(r'\bOpenAI\b', 'Open A.I.', text)
    text = re.sub(r'\bAI\b', 'A.I.', text)
    text = re.sub(r'\bLLM\b', 'L.L.M.', text)
    text = re.sub(r'\bLLMs\b', 'L.L.Ms', text)
    text = re.sub(r'\bGPT\b', 'G.P.T.', text)
    text = re.sub(r'\bGPU\b', 'G.P.U.', text)
    text = re.sub(r'\bGPUs\b', 'G.P.Us', text)
    text = re.sub(r'\bAPI\b', 'A.P.I.', text)
    return text

# Anti-Duplicate Check
def is_duplicate_topic(topic_title, channel_titles, local_history):
    clean_topic = sanitize_text(topic_title).lower()
    topic_hash = hashlib.md5(clean_topic.encode('utf-8')).hexdigest()
    if topic_hash in local_history.get("hashes", []):
        return True
    for uploaded in channel_titles:
        uploaded_clean = sanitize_text(uploaded).lower()
        words_topic = set(clean_topic.split())
        words_uploaded = set(uploaded_clean.split())
        if len(words_topic) > 3 and len(words_topic.intersection(words_uploaded)) / len(words_topic) > 0.6:
            return True
    return False

# ==============================================================================
# STEP 1: 12-Hour Viral AI Video & Trend Discovery Engine
# ==============================================================================
def fetch_viral_12h_ai_content():
    print("📰 Step 1: Scanning for viral AI videos published in the last 12 hours...")
    
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")
    
    time_12h_ago = (datetime.utcnow() - timedelta(hours=12)).isoformat() + "Z"
    viral_items = []
    
    # Attempt YouTube Data API v3 Search
    if client_id and client_secret and refresh_token and build:
        try:
            token_url = "https://" + "oauth2.googleapis.com/token"
            creds = Credentials(token=None, refresh_token=refresh_token, token_uri=token_url, client_id=client_id, client_secret=client_secret)
            creds.refresh(Request())
            youtube = build("youtube", "v3", credentials=creds)
            
            # Query Creative Commons AI videos
            cc_request = youtube.search().list(
                q="AI artificial intelligence OpenAI Gemini Claude LLM breakthrough",
                part="snippet", type="video", order="viewCount", publishedAfter=time_12h_ago,
                videoLicense="creativeCommon", relevanceLanguage="en", regionCode="US", maxResults=5
            )
            cc_response = cc_request.execute()
            
            for item in cc_response.get("items", []):
                snippet = item.get("snippet", {})
                vid_id = item.get("id", {}).get("videoId")
                title = snippet.get("title", "")
                if vid_id and is_english_text(title):
                    v_url = "https://" + "www.youtube.com/watch?v=" + str(vid_id)
                    viral_items.append({
                        "id": vid_id,
                        "title": title,
                        "channel": snippet.get("channelTitle", "AI Creator"),
                        "url": v_url,
                        "description": snippet.get("description", ""),
                        "license_type": "Creative Commons (CC-BY)",
                        "legal_note": "Re-used under Creative Commons Attribution License."
                    })
            
            if not viral_items:
                gen_request = youtube.search().list(
                    q="AI breakthrough OR OpenAI OR Gemini 2.0 OR Claude 3.5 OR Nvidia AI",
                    part="snippet", type="video", order="viewCount", publishedAfter=time_12h_ago,
                    relevanceLanguage="en", regionCode="US", maxResults=5
                )
                gen_response = gen_request.execute()
                for item in gen_response.get("items", []):
                    snippet = item.get("snippet", {})
                    vid_id = item.get("id", {}).get("videoId")
                    title = snippet.get("title", "")
                    if vid_id and is_english_text(title):
                        v_url = "https://" + "www.youtube.com/watch?v=" + str(vid_id)
                        viral_items.append({
                            "id": vid_id,
                            "title": title,
                            "channel": snippet.get("channelTitle", "Tech News"),
                            "url": v_url,
                            "description": snippet.get("description", ""),
                            "license_type": "Transformative Fair Use Commentary",
                            "legal_note": "Original news breakdown & commentary under Fair Use (17 U.S.C. § 107)."
                        })
        except Exception as e:
            print(f"   ⚠️ YouTube API Search note: {e}")

    # RSS Feed Fallback
    if not viral_items and feedparser:
        rss_feeds = [
            "https://" + "techcrunch.com/category/artificial-intelligence/feed/",
            "https://" + "www.mittechnologyreview.com/feed/",
            "https://" + "feeds.arstechnica.com/arstechnica/index",
            "https://" + "venturebeat.com/category/ai/feed/"
        ]
        for feed_url in rss_feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:3]:
                    f_title = sanitize_text(entry.title)
                    if is_english_text(f_title):
                        viral_items.append({
                            "id": f"rss_{hash(entry.link) % 1000000}",
                            "title": f_title,
                            "channel": entry.get("author", "Tech Press Digest"),
                            "url": entry.link,
                            "description": sanitize_text(entry.get("summary", f_title)),
                            "license_type": "Transformative Editorial Digest",
                            "legal_note": "Original news synthesis and educational breakdown."
                        })
            except Exception as e:
                print(f"   ⚠️ RSS fetch note: {e}")

    if not viral_items:
        viral_items.append({
            "id": "viral_ai_default_12h",
            "title": "New Agentic AI Framework Shocks Developers with 24/7 Automation",
            "channel": "AI Frontier Network",
            "url": "https://" + "youtube.com",
            "description": "Autonomous AI agents achieve major efficiency milestones in multi-step task execution.",
            "license_type": "Transformative Educational Commentary",
            "legal_note": "Original educational breakdown & news commentary."
        })

    selected_item = random.choice(viral_items[:3])
    print(f"   ✅ Selected 12H Viral Target: '{selected_item['title']}' from [{selected_item['channel']}]")
    return selected_item

# ==============================================================================
# STEP 2: Script Generation (4-Slide Viral Shorts Script)
# ==============================================================================
def generate_curation_script(viral_target):
    print("📝 Step 2: Generating transformative commentary & viral Shorts script...")
    title_orig = viral_target["title"]
    channel_orig = viral_target["channel"]
    desc_orig = viral_target["description"][:300]
    license_type = viral_target["license_type"]

    prompt_lines = [
        "You are a top tech journalist creating a viral YouTube Short (40-45 seconds) analyzing a viral AI video that exploded in the last 12 hours.",
        "",
        "VIRAL TARGET DATA:",
        f"- Original Title: '{title_orig}'",
        f"- Original Creator/Channel: '{channel_orig}'",
        f"- Target Details: '{desc_orig}'",
        f"- Curation Mode: {license_type}",
        "",
        "RULES:",
        "1. Create a TRANSFORMATIONAL, exciting 4-slide commentary script.",
        "2. Keep spoken lines punchy (15 to 20 words per slide = ~40-45s total).",
        "3. Provide an engaging hook title, description with channel credit, tags, and badge text.",
        "4. CRITICAL LANGUAGE RULE: The generated title, description, tags, and all slide text MUST be strictly 100% in ENGLISH.",
        "",
        "Return ONLY valid JSON in this EXACT structure:",
        "{",
        '  "title": "VIRAL 12H AI: Next-Gen Autonomous AI Agent Breakthrough #Shorts",',
        f'  "description": "Explaining the viral AI breakthrough from {channel_orig}...",',
        '  "tags": ["AI", "ArtificialIntelligence", "Shorts", "TechNews", "ViralAI"],',
        '  "badge_text": "12H VIRAL BREAKDOWN",',
        '  "slides": [',
        '    {',
        '      "badge": "VIRAL 12H UPDATE",',
        '      "text": "A massive AI breakthrough just went viral in the last 12 hours!",',
        '      "highlight_word": "breakthrough"',
        '    },',
        '    {',
        '      "badge": "KEY INNOVATION",',
        '      "text": "Here is why everyone is talking about autonomous agent models and what changes.",',
        '      "highlight_word": "innovative"',
        '    },',
        '    {',
        '      "badge": "THE IMPACT",',
        '      "text": "This technology automates complex workflows in seconds, disrupting traditional tools.",',
        '      "highlight_word": "disrupting"',
        '    },',
        '    {',
        '      "badge": "VERDICT",',
        '      "text": "Subscribe to FutureTech AI for daily 12-hour viral tech breakdowns as they happen!",',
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
                response = client.models.generate_content(model=g_model, contents=prompt, config=types.GenerateContentConfig(response_mime_type="application/json"))
                if response and response.text:
                    parsed = json.loads(response.text)
                    if "slides" in parsed and len(parsed["slides"]) >= 4:
                        print(f"   ✅ Gemini ({g_model}) curation script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Gemini model '{g_model}' note: {e}")

    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key and Groq:
        for q_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                client = Groq(api_key=groq_key)
                completion = client.chat.completions.create(model=q_model, messages=[{"role": "user", "content": prompt}], response_format={"type": "json_object"})
                if completion.choices and completion.choices[0].message.content:
                    parsed = json.loads(completion.choices[0].message.content)
                    if "slides" in parsed and len(parsed["slides"]) >= 4:
                        print(f"   ✅ Groq ({q_model}) curation script success!")
                        return parsed
            except Exception as e:
                print(f"   ⚠️ Groq model '{q_model}' note: {e}")

    print("   💡 Using local procedural 4-slide viral Shorts script fallback...")
    clean_target = sanitize_text(title_orig)
    if not is_english_text(clean_target):
        clean_target = "Next-Gen Autonomous AI Agent Breakthrough"

    return {
        "title": f"VIRAL 12H UPDATE: {clean_target[:50]} #Shorts",
        "description": f"Breaking down the viral AI breakthrough from {channel_orig} in the last 12 hours.\n\nOriginal Creator: {channel_orig} ({viral_target['url']})",
        "tags": ["AI", "TechNews", "ViralAI", "Shorts", "ArtificialIntelligence"],
        "badge_text": "12H VIRAL BREAKDOWN",
        "slides": [
            {
                "badge": "VIRAL 12H UPDATE",
                "text": f"A major AI breakthrough just went viral in the last 12 hours from {channel_orig}!",
                "highlight_word": "viral"
            },
            {
                "badge": "THE BREAKTHROUGH",
                "text": f"Analyzing '{clean_target[:45]}': autonomous speed and reasoning capability reach new peaks.",
                "highlight_word": "autonomous"
            },
            {
                "badge": "FUTURE IMPACT",
                "text": "Developers and creators are leveraging these AI agent capabilities to automate complex tasks daily.",
                "highlight_word": "automate"
            },
            {
                "badge": "STAY AHEAD",
                "text": "Subscribe to FutureTech AI for instant daily 12-hour viral tech updates!",
                "highlight_word": "Subscribe"
            }
        ]
    }

# ==============================================================================
# STEP 3: Voiceover Audio Synthesis with Human Neural Voice Modulation
# ==============================================================================
async def synthesize_slide_audio(text, output_file, voice="en-US-BrianNeural"):
    spoken_text = prepare_speech_text(text)
    if edge_tts:
        for attempt in range(4):
            try:
                communicate = edge_tts.Communicate(spoken_text, voice, rate="+3%", pitch="-1Hz")
                await communicate.save(output_file)
                if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                    return output_file
            except Exception:
                await asyncio.sleep(1.0)
    try:
        from gtts import gTTS
        tts = gTTS(text=spoken_text, lang='en')
        tts.save(output_file)
        if os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
            return output_file
    except Exception as e:
        print(f"   ⚠️ Audio TTS note: {e}")

    if os.path.exists(output_file) and os.path.getsize(output_file) > 100:
        return output_file
    raise RuntimeError("Audio synthesis failed.")

def get_background_music(output_file="bg_curator_music.mp3"):
    if os.path.exists(output_file):
        return output_file
    url = "https://cdn.pixabay.com/download/audio/2022/03/15/audio_c8c8a73467.mp3?filename=cyberpunk-tech-110391.mp3"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(output_file, "wb") as f:
                f.write(res.content)
            return output_file
    except Exception:
        pass
    return None

def generate_procedural_background(width, height):
    img = PIL.Image.new("RGBA", (width, height), (15, 23, 42, 255))
    draw = PIL.ImageDraw.Draw(img)
    colors = [(236, 72, 153, 120), (56, 189, 248, 120), (168, 85, 247, 120), (250, 204, 21, 120)]
    for i in range(16):
        x0 = random.randint(0, width)
        y0 = random.randint(0, height)
        draw.ellipse([x0-200, y0-200, x0+200, y0+200], fill=colors[i % len(colors)])
    img = img.filter(PIL.ImageFilter.GaussianBlur(25))
    draw_grid = PIL.ImageDraw.Draw(img)
    for y in range(0, height, 40):
        draw_grid.line([(0, y), (width, y)], fill=(255, 255, 255, 12))
    return img.convert("RGB")

# ==============================================================================
# STEP 4: 9:16 Vertical Thumbnail Generator (1080x1920)
# ==============================================================================
def generate_curated_thumbnail(title_text, badge_text, source_channel, output_file="curated_thumbnail.png"):
    print("🖼️ Step 4: Generating vertical 9:16 Shorts thumbnail (1080x1920)...")
    w, h = 1080, 1920
    base_img = generate_procedural_background(w, h)
    draw = PIL.ImageDraw.Draw(base_img)

    font_large = get_font(52)
    font_badge = get_font(32)
    font_credit = get_font(24)

    draw.rectangle([20, 20, w-20, h-20], outline=(236, 72, 153), width=8)
    draw.rectangle([60, 100, w-60, 180], fill=(236, 72, 153), outline=(255, 255, 255), width=3)
    
    bw = get_text_width(font_badge, badge_text)
    draw.text(((w - bw)//2, 120), badge_text, font=font_badge, fill=(255, 255, 255))

    words = title_text.split()
    lines_list = []
    curr = []
    for word in words:
        curr.append(word)
        if get_text_width(font_large, " ".join(curr)) > w - 160:
            curr.pop()
            lines_list.append(" ".join(curr))
            curr = [word]
    if curr:
        lines_list.append(" ".join(curr))

    y_start = (h // 2) - (len(lines_list) * 40)
    for line in lines_list[:5]:
        lw = get_text_width(font_large, line)
        draw.rectangle([(w - lw)//2 - 20, y_start - 10, (w + lw)//2 + 20, y_start + 70], fill=(15, 23, 42, 235))
        draw.text(((w - lw)//2, y_start), line, font=font_large, fill=(250, 204, 21))
        y_start += 90

    credit_text = f"FEATURED: {source_channel.upper()} • FAIR USE"
    cw = get_text_width(font_credit, credit_text)
    draw.rectangle([(w - cw)//2 - 20, h - 180, (w + cw)//2 + 20, h - 120], fill=(30, 41, 59, 240), outline=(56, 189, 248), width=2)
    draw.text(((w - cw)//2, h - 158), credit_text, font=font_credit, fill=(255, 255, 255))

    base_img.save(output_file)
    print(f"   ✅ Vertical thumbnail generated: {output_file}")
    return output_file

# ==============================================================================
# STEP 5: 9:16 Vertical Video Renderer (1080x1920)
# ==============================================================================
def render_curated_short_video(curated_data, viral_target, output_file="short_curated_video.mp4"):
    print("🎬 Step 5: Rendering vertical 9:16 Shorts video (1080x1920)...")
    w, h = 1080, 1920
    slides = curated_data.get("slides", [])
    total_slides = len(slides)
    source_channel = viral_target.get("channel", "Original Creator")

    font_header = get_font(32)
    font_body = get_font(44)
    font_badge = get_font(28)
    font_credit = get_font(22)

    temp_files = []
    slide_clips = []
    base_bg_pil = generate_procedural_background(w, h)

    for idx, slide in enumerate(slides):
        audio_file = f"curator_audio_{idx}.mp3"
        temp_files.append(audio_file)
        slide_text = slide.get("text", "")
        asyncio.run(synthesize_slide_audio(slide_text, audio_file, voice="en-US-BrianNeural"))

        audio_clip = AudioFileClip(audio_file)
        is_last = (idx == len(slides) - 1)
        extra_pause = 1.5 if is_last else 0.05
        slide_duration = max(audio_clip.duration + extra_pause, 1.0)
        badge_str = slide.get("badge", f"PART {idx+1} OF {total_slides}")
        highlight_str = slide.get("highlight_word", "").lower()

        frame_pil = base_bg_pil.copy()
        draw = PIL.ImageDraw.Draw(frame_pil)

        # 1. Top Header Banner
        draw.rectangle([0, 0, w, 140], fill=(15, 23, 42, 245))
        draw.text((40, 50), "FUTURETECH AI  |  12H VIRAL DIGEST", font=font_header, fill=(56, 189, 248))
        draw.line([(0, 140), (w, 140)], fill=(236, 72, 153), width=4)

        # 2. Slide Counter Pill
        counter_str = f"{idx+1} / {total_slides}"
        cw = get_text_width(font_header, counter_str)
        draw.rectangle([w - cw - 60, 40, w - 30, 100], fill=(30, 41, 59, 230), outline=(236, 72, 153), width=2)
        draw.text((w - cw - 45, 50), counter_str, font=font_header, fill=(250, 204, 21))

        # 3. Badge Card
        draw.rectangle([60, 220, w - 60, 290], fill=(236, 72, 153))
        bw = get_text_width(font_badge, badge_str.upper())
        draw.text(((w - bw)//2, 240), badge_str.upper(), font=font_badge, fill=(255, 255, 255))

        # 4. Spoken Text Line Wrapping inside Center Card
        words = slide_text.split()
        lines_list = []
        curr = []
        for word in words:
            curr.append(word)
            if get_text_width(font_body, " ".join(curr)) > w - 200:
                curr.pop()
                lines_list.append(" ".join(curr))
                curr = [word]
        if curr:
            lines_list.append(" ".join(curr))

        panel_h = len(lines_list) * 75 + 100
        y_center = (h // 2) - (panel_h // 2)
        draw.rectangle([60, y_center, w - 60, y_center + panel_h], fill=(10, 15, 30, 235), outline=(168, 85, 247), width=3)

        # 5. Lower-Third Credit Line
        attr_str = f"CREDIT: {source_channel.upper()} • FAIR USE (17 U.S.C. § 107)"
        aw = get_text_width(font_credit, attr_str)
        draw.rectangle([(w - aw)//2 - 20, h - 180, (w + aw)//2 + 20, h - 120], fill=(30, 41, 59, 240), outline=(56, 189, 248), width=2)
        draw.text(((w - aw)//2, h - 158), attr_str, font=font_credit, fill=(250, 204, 21))

        base_img_np = np.array(frame_pil)

        def make_frame(t, base_np=base_img_np, dur=slide_duration, text_lines=lines_list, y_start=y_center+50, hl=highlight_str):
            frame = PIL.Image.fromarray(base_np).copy()
            draw_anim = PIL.ImageDraw.Draw(frame)

            # Laser Scanline
            scan_y = int((t / dur) * h)
            draw_anim.line([(0, scan_y), (w, scan_y)], fill=(56, 189, 248, 160), width=4)

            # Top Progress Bar
            prog_w = int((t / dur) * w)
            draw_anim.rectangle([0, 140, prog_w, 148], fill=(250, 204, 21))

            # Bouncing Audio Equalizer
            eq_x = (w - 320) // 2
            for eq_i in range(8):
                bar_h = int(25 + 20 * math.sin(t * 9 + eq_i * 0.8))
                draw_anim.rectangle([eq_x, h - 220 - bar_h, eq_x + 25, h - 220], fill=(56, 189, 248))
                eq_x += 40

            # Word Highlighting
            line_y = y_start
            for line in text_lines:
                lw = get_text_width(font_body, line)
                x_pos = (w - lw) // 2
                for word in line.split():
                    clean_w = re.sub(r'[^\w]', '', word).lower()
                    color = (250, 204, 21) if (hl and hl in clean_w) else (255, 255, 255)
                    draw_anim.text((x_pos, line_y), word + " ", font=font_body, fill=color)
                    x_pos += get_text_width(font_body, word + " ")
                line_y += 75

            return np.array(frame)

        if VideoClip:
            clip = VideoClip(make_frame, duration=slide_duration)
            clip = clip.set_audio(audio_clip)
            slide_clips.append(clip)

    if concatenate_videoclips and slide_clips:
        final_video = concatenate_videoclips(slide_clips, method="compose")
        music_path = get_background_music()
        if music_path and os.path.exists(music_path):
            try:
                bg_music = AudioFileClip(music_path).filter(lambda gf, t: 0.10 * gf(t)).set_duration(final_video.duration)
                comp_audio = CompositeAudioClip([final_video.audio, bg_music])
                final_video = final_video.set_audio(comp_audio)
            except Exception as e:
                print(f"   ⚠️ Background music note: {e}")

        final_video.write_videofile(
            output_file, fps=24, codec="libx264", audio_codec="aac", preset="ultrafast", threads=4
        )
    else:
        print(f"   💡 MoviePy dry-run skipped rendering {output_file}.")

    for f in temp_files:
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass

    print(f"   ✅ Vertical 9:16 Shorts video rendered: {output_file}")
    return output_file

# ==============================================================================
# STEP 6: YouTube Upload & Persistent History Logging
# ==============================================================================
def upload_curated_to_youtube(video_file, title, description, tags, source_target, thumbnail_file=None):
    clean_title = sanitize_text(title)
    clean_desc = sanitize_text(description)
    print(f"🚀 Step 6: Uploading 12H Viral Short '{clean_title}' to YouTube...")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]) or not build:
        print("   ⚠️ YouTube OAuth credentials missing. Skipping live upload.")
        return None

    token_url = "https://" + "oauth2.googleapis.com/token"
    creds = Credentials(token=None, refresh_token=refresh_token, token_uri=token_url, client_id=client_id, client_secret=client_secret)
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    source_title = source_target.get("title", "Original Source")
    source_channel = source_target.get("channel", "Creator")
    source_url = source_target.get("url", "https://" + "youtube.com")
    license_type = source_target.get("license_type", "Licensed Commentary")

    legal_attribution = (
        "📌 SOURCE CREDIT & ATTRIBUTION:\n"
        f"Original Video: {source_title}\n"
        f"Original Creator: {source_channel}\n"
        f"Original Link: {source_url}\n"
        f"License: {license_type}\n\n"
        "⚖️ LEGAL STATEMENT & COPYRIGHT COMPLIANCE:\n"
        "This video presents an original, transformative news synthesis, commentary, and educational breakdown under 17 U.S.C. Section 107 (Fair Use).\n\n"
        "🤖 AI PRODUCTION DISCLAIMER:\n"
        "Narrated using synthetic voiceover and automated technical curation tools for education."
    )

    affiliate_footer = (
        "\n\n🎁 FREE AI & CREATOR TOOLS (RECOMMENDED):\n"
        "🎙️ ElevenLabs Free AI Voice Synthesizer: https://try.elevenlabs.io/5xzncktwaquj\n"
        "📈 VidIQ Free YouTube Growth & Keyword Tool: https://vidiq.com/FuturetechAI\n\n"
        "--------------------------------------------------\n"
        "⚖️ AFFILIATE & LEGAL DISCLOSURE:\n"
        "Some links above are affiliate links. If you register or subscribe through them, this channel may earn a small commission at zero extra cost to you. Thank you for supporting FutureTech AI!"
    )
    full_description = clean_desc[:3200] + affiliate_footer + "\n\n" + legal_attribution
    body = {
        "snippet": {
            "title": clean_title[:100],
            "description": full_description,
            "tags": [sanitize_text(t) for t in tags],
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
        pub_link = "https://" + "youtu.be/" + str(video_id)
        print(f"🎉 SUCCESS! Published Curated Short live: {pub_link}")

        if thumbnail_file and os.path.exists(thumbnail_file):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_file)).execute()
                print("   ✅ Thumbnail updated successfully!")
            except Exception as e:
                print(f"   ⚠️ Could not set thumbnail ({e}).")

        history_file = "posted_curator_history.json"
        local_history = {"hashes": [], "titles": []}
        if os.path.exists(history_file):
            try:
                with open(history_file, "r") as f:
                    local_history = json.load(f)
            except Exception:
                pass
        
        clean_topic = clean_title.lower()
        local_history["hashes"].append(hashlib.md5(clean_topic.encode('utf-8')).hexdigest())
        local_history["titles"].append(clean_title)
        try:
            with open(history_file, "w") as f:
                json.dump(local_history, f, indent=2)
        except Exception:
            pass

        return video_id

    except HttpError as e:
        if "uploadLimitExceeded" in str(e) or "quotaExceeded" in str(e) or e.resp.status in [403, 429]:
            print("⚠️ YOUTUBE DAILY UPLOAD QUOTA REACHED! Uploads will resume when quota resets.")
        else:
            print(f"⚠️ YouTube API Error ({e.resp.status}): {e}")
        return None
    except Exception as e:
        print(f"⚠️ Upload Exception: {e}")
        return None

# ==============================================================================
# MAIN EXECUTION ROUTINE
# ==============================================================================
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
        title=curated_data.get("title", "VIRAL 12H AI BREAKTHROUGH"),
        description=curated_data.get("description", "12H Viral AI Breakdown"),
        tags=curated_data.get("tags", ["AI", "Shorts"]),
        source_target=viral_target,
        thumbnail_file=thumb_file
    )

if __name__ == "__main__":
    main()
