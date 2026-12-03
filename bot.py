import os
import re
import json
import glob
import time
import socket
import subprocess
import requests
import telebot
from telebot.types import InputMediaPhoto
import yt_dlp

# إجبار الاتصال عبر IPv4 لضمان استقرار الاتصال
old_getaddrinfo = socket.getaddrinfo
def new_getaddrinfo(*args, **kwargs):
    responses = old_getaddrinfo(*args, **kwargs)
    return [response for response in responses if response[0] == socket.AF_INET]
socket.getaddrinfo = new_getaddrinfo

BOT_TOKEN = os.environ.get("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN is missing!")

bot = telebot.TeleBot(BOT_TOKEN)
os.makedirs("downloads", exist_ok=True)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

def extract_url_from_field(field):
    if isinstance(field, str) and field.startswith("http"):
        return field
    if isinstance(field, list):
        for item in field:
            found = extract_url_from_field(item)
            if found:
                return found
    if isinstance(field, dict):
        for key in ("urlList", "UrlList", "playAddr", "downloadAddr", "PlayAddrStruct", "DownloadAddrStruct", "url"):
            if key in field:
                found = extract_url_from_field(field[key])
                if found:
                    return found
    return None

def find_image_post(obj):
    if isinstance(obj, dict):
        if "imagePost" in obj and isinstance(obj["imagePost"], dict):
            return obj["imagePost"]
        for v in obj.values():
            res = find_image_post(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_image_post(item)
            if res:
                return res
    return None

def convert_to_h264(raw_path, clean_path):
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", raw_path,
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", clean_path
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30
        )
        if os.path.exists(clean_path) and os.path.getsize(clean_path) > 0:
            return clean_path
    except Exception:
        pass
    return raw_path

def fetch_tiktok_direct_slides(url, prefix):
    try:
        session = requests.Session()
        resp = session.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
        match = re.search(
            r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>',
            resp.text,
            re.DOTALL
        )
        if not match:
            return []

        data = json.loads(match.group(1))
        image_post = find_image_post(data)
        if not image_post:
            return []

        slides = []
        for idx, item in enumerate(image_post.get("images") or []):
            live_vid_url = extract_url_from_field(item.get("video") or item.get("livePhoto"))
            if live_vid_url:
                vid_res = session.get(live_vid_url, headers=HEADERS, timeout=25)
                if vid_res.status_code == 200 and vid_res.content:
                    raw_path = f"{prefix}_live_raw_{idx}.mp4"
                    clean_path = f"{prefix}_live_clean_{idx}.mp4"
                    with open(raw_path, "wb") as f:
                        f.write(vid_res.content)
                    final_path = convert_to_h264(raw_path, clean_path)
                    slides.append(("live", final_path))
                    continue

            static_img_url = extract_url_from_field(item.get("imageURL"))
            if static_img_url:
                img_res = session.get(static_img_url, headers=HEADERS, timeout=20)
                if img_res.status_code == 200 and img_res.content:
                    slides.append(("photo", img_res.content))

        return slides
    except Exception:
        return []

def fetch_tiktok_api_fallback(url, prefix):
    try:
        res = requests.get(
            "https://www.tikwm.com/api/",
            params={"url": url, "hd": 1},
            headers=HEADERS,
            timeout=20
        )
        data = res.json().get("data") or {}
        images = data.get("images") or []
        if images:
            slides = []
            for idx, img_url in enumerate(images):
                item_res = requests.get(img_url, headers=HEADERS, timeout=20)
                if item_res.status_code != 200 or not item_res.content:
                    continue
                ctype = item_res.headers.get("Content-Type", "").lower()
                is_video = (
                    "video" in ctype
                    or img_url.lower().split("?")[0].endswith(".mp4")
                    or b"ftyp" in item_res.content[:32]
                )
                if is_video:
                    raw_path = f"{prefix}_api_raw_{idx}.mp4"
                    clean_path = f"{prefix}_api_clean_{idx}.mp4"
                    with open(raw_path, "wb") as f:
                        f.write(item_res.content)
                    final_path = convert_to_h264(raw_path, clean_path)
                    slides.append(("live", final_path))
                else:
                    slides.append(("photo", item_res.content))
            if slides:
                return "slides", slides

        video_url = data.get("hdplay") or data.get("play")
        if video_url and not video_url.lower().split("?")[0].endswith(".mp3"):
            return "video_url", video_url
    except Exception:
        pass
    return None, None

def send_slides_to_chat(slides, chat_id, msg_id, status_msg_id):
    live_paths = [val for kind, val in slides if kind == "live"]
    photo_bytes = [val for kind, val in slides if kind == "photo"]

    if live_paths:
        bot.edit_message_text(f"📤 جاري إرسال {len(live_paths)} صورة حية متحركة...", chat_id, status_msg_id)
        for idx, path in enumerate(live_paths):
            with open(path, "rb") as anim_file:
                bot.send_animation(
                    chat_id,
                    anim_file,
                    caption="هاك الصور الحية مالتك" if idx == 0 else None,
                    reply_to_message_id=msg_id if idx == 0 else None
                )

    if photo_bytes:
        if not live_paths:
            bot.edit_message_text(f"📤 جاري إرسال {len(photo_bytes)} صورة...", chat_id, status_msg_id)
        for i in range(0, len(photo_bytes), 10):
            chunk = photo_bytes[i:i+10]
            first_caption = "هاك الصور مالتك" if (i == 0 and not live_paths) else None
            reply_id = msg_id if (i == 0 and not live_paths) else None
            if len(chunk) == 1:
                bot.send_photo(chat_id, chunk[0], caption=first_caption, reply_to_message_id=reply_id)
            else:
                media_group = []
                for idx, img_data in enumerate(chunk):
                    if idx == 0 and first_caption:
                        media_group.append(InputMediaPhoto(img_data, caption=first_caption))
                    else:
                        media_group.append(InputMediaPhoto(img_data))
                bot.send_media_group(chat_id, media_group, reply_to_message_id=reply_id)

    bot.delete_message(chat_id, status_msg_id)

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "وديلي الرابط ولا تدوخني")

@bot.message_handler(func=lambda message: True)
def handle_message(message):
    if not message.text:
        return

    url_match = re.search(r'(https?://[^\s]+)', message.text)
    if not url_match:
        bot.reply_to(message, "⚠️ أرسل رابط فيديو أو صور صحيح (تيك توك، يوتيوب، انستغرام، فيسبوك...).")
        return

    url = url_match.group(1)
    chat_id = message.chat.id
    msg_id = message.message_id
    prefix = f"downloads/{chat_id}_{msg_id}"

    status_msg = bot.reply_to(message, "⏳ جاري سحب المقطع... انتظر ثواني.")

    ydl_opts = {
        'format': 'best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best',
        'outtmpl': f'{prefix}_%(id)s.%(ext)s',
        'merge_output_format': 'mp4',
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'retries': 3,
        'http_headers': HEADERS,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        downloaded_files = [
            f for f in glob.glob(f"{prefix}_*")
            if not f.endswith(('.part', '.ytdl'))
        ]

        if not downloaded_files:
            raise Exception("no_files")

        file_path = downloaded_files[0]
        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)

        if file_size_mb > 49.5:
            bot.edit_message_text(
                f"⚠️ حجم الفيديو ({file_size_mb:.1f} MB) أكبر من الحد المسموح به في تيليجرام (50 MB).",
                chat_id,
                status_msg.message_id
            )
            return

        bot.edit_message_text("📤 جاري رفع الفيديو إليك...", chat_id, status_msg.message_id)
        with open(file_path, 'rb') as video_file:
            bot.send_video(
                chat_id,
                video_file,
                caption="هاك هذا الفيديو مالتك",
                reply_to_message_id=msg_id,
                supports_streaming=True
            )
        bot.delete_message(chat_id, status_msg.message_id)

    except Exception as e:
        if "tiktok.com" in url.lower():
            # 1. محاولة سحب الصور الحية المتحركة أو الثابتة مباشرة من تيك توك
            direct_slides = fetch_tiktok_direct_slides(url, prefix)
            if direct_slides:
                try:
                    send_slides_to_chat(direct_slides, chat_id, msg_id, status_msg.message_id)
                    return
                except Exception:
                    pass

            # 2. مسار بديل في حال حظر التصفح المباشر
            media_type, payload = fetch_tiktok_api_fallback(url, prefix)
            if media_type == "slides":
                try:
                    send_slides_to_chat(payload, chat_id, msg_id, status_msg.message_id)
                    return
                except Exception:
                    pass
            elif media_type == "video_url":
                try:
                    vid_res = requests.get(payload, headers=HEADERS, timeout=30)
                    ctype = vid_res.headers.get("Content-Type", "").lower()
                    if vid_res.status_code == 200 and "video" in ctype and vid_res.content:
                        size_mb = len(vid_res.content) / (1024 * 1024)
                        if size_mb <= 49.5:
                            bot.edit_message_text("📤 جاري رفع الفيديو إليك...", chat_id, status_msg.message_id)
                            bot.send_video(
                                chat_id,
                                vid_res.content,
                                caption="هاك هذا الفيديو مالتك",
                                reply_to_message_id=msg_id,
                                supports_streaming=True
                            )
                            bot.delete_message(chat_id, status_msg.message_id)
                            return
                except Exception:
                    pass

        err_text = str(e).lower()
        if "403" in err_text or "blocked" in err_text or "login" in err_text or "private" in err_text:
            reason = "المنصة حظرت تحميل هذا المقطع من السيرفر (قد يكون خاصاً أو مقيداً بالعمر)."
        else:
            reason = "تعذر سحب المقطع من المصدر حالياً، جرب رابطاً آخر."

        try:
            bot.edit_message_text(f"❌ فشل التحميل:\n{reason}", chat_id, status_msg.message_id)
        except Exception:
            pass
    finally:
        for f in glob.glob(f"{prefix}_*"):
            try:
                os.remove(f)
            except Exception:
                pass

if __name__ == "__main__":
    print("Bot is running...")
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60)
        except Exception:
            time.sleep(5)
