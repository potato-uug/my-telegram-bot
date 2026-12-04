import os
import re
import json
import glob
import time
import random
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

WEB_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

MOBILE_HEADERS = {
    'User-Agent': 'com.zhiliaoapp.musically/2023501030 (Linux; U; Android 13; en_US; Pixel 7; Build/TD1A.220804.031; Cronet/58.0.2991.0)',
    'Accept': 'application/json',
}

def extract_media_url(field, prefer_video=False):
    if isinstance(field, str) and field.startswith("http"):
        clean = field.lower().split("?")[0]
        if clean.endswith((".mp3", ".m4a", ".aac")):
            return None
        if prefer_video and clean.endswith((".jpg", ".jpeg", ".png", ".webp", ".heic")):
            return None
        return field
    if isinstance(field, list):
        for item in field:
            found = extract_media_url(item, prefer_video=prefer_video)
            if found:
                return found
    if isinstance(field, dict):
        priority_keys = (
            "url_list", "urlList", "UrlList",
            "play_addr", "playAddr", "PlayAddr", "PlayAddrStruct",
            "download_addr", "downloadAddr", "DownloadAddr", "DownloadAddrStruct",
            "bit_rate", "bitrateInfo", "url"
        )
        for key in priority_keys:
            if key in field:
                found = extract_media_url(field[key], prefer_video=prefer_video)
                if found:
                    return found
        for val in field.values():
            found = extract_media_url(val, prefer_video=prefer_video)
            if found:
                return found
    return None

def find_image_post_obj(obj):
    if isinstance(obj, dict):
        for key in ("image_post_info", "imagePost"):
            if key in obj and isinstance(obj[key], dict) and obj[key].get("images"):
                return obj[key]
        for val in obj.values():
            res = find_image_post_obj(val)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_image_post_obj(item)
            if res:
                return res
    return None

def prepare_live_animation(raw_path, clean_path):
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", raw_path,
                "-an",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", clean_path
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=35
        )
        if os.path.exists(clean_path) and os.path.getsize(clean_path) > 0:
            return clean_path
    except Exception:
        pass
    return raw_path

def fetch_tiktok_mobile_and_web_slides(url, prefix):
    session = requests.Session()
    image_post = None
    aweme_id = None

    # 1. فك الرابط المختصر واستخراج رقم المنشور
    try:
        resp = session.get(url, headers=WEB_HEADERS, timeout=20, allow_redirects=True)
        id_match = (
            re.search(r'/(?:video|photo|v)/(\d{15,22})', resp.url)
            or re.search(r'"(?:id|aweme_id|itemId)"\s*:\s*"(\d{15,22})"', resp.text)
        )
        if id_match:
            aweme_id = id_match.group(1)

        script_match = re.search(
            r'<script[^>]*id=["\']__UNIVERSAL_DATA_FOR_REHYDRATION__["\'][^>]*>(.*?)</script>',
            resp.text,
            re.DOTALL
        )
        if script_match:
            web_data = json.loads(script_match.group(1))
            image_post = find_image_post_obj(web_data)
    except Exception:
        pass

    # 2. الاستعلام من واجهة تطبيق تيك توك المباشرة بمعرفات جهاز عشوائية
    if not image_post and aweme_id:
        api_params = {
            "aweme_ids": f"[{aweme_id}]",
            "iid": str(random.randint(7200000000000000000, 7399999999999999999)),
            "device_id": str(random.randint(7200000000000000000, 7399999999999999999)),
            "channel": "googleplay",
            "app_name": "musical_ly",
            "version_code": "350103",
            "device_platform": "android",
            "os_version": "13",
            "device_type": "Pixel 7",
        }
        for host in ("api16-normal-c-useast1a.tiktokv.com", "api22-normal-c-useast2a.tiktokv.com"):
            try:
                api_res = session.get(
                    f"https://{host}/aweme/v1/multi/aweme/detail/",
                    params=api_params,
                    headers=MOBILE_HEADERS,
                    timeout=20
                )
                if api_res.status_code == 200 and api_res.text:
                    api_data = api_res.json()
                    image_post = find_image_post_obj(api_data)
                    if image_post:
                        break
            except Exception:
                continue

    if not image_post:
        return []

    slides = []
    for idx, item in enumerate(image_post.get("images") or []):
        live_source = (
            item.get("video")
            or item.get("livePhoto")
            or item.get("live_photo")
            or item.get("dynamic_image")
            or item.get("dynamicImage")
        )
        live_url = extract_media_url(live_source, prefer_video=True)
        if live_url:
            try:
                vid_res = session.get(live_url, headers=MOBILE_HEADERS, timeout=25)
                if vid_res.status_code == 200 and vid_res.content and len(vid_res.content) > 1000:
                    raw_path = f"{prefix}_live_raw_{idx}.mp4"
                    clean_path = f"{prefix}_live_clean_{idx}.mp4"
                    with open(raw_path, "wb") as f:
                        f.write(vid_res.content)
                    final_path = prepare_live_animation(raw_path, clean_path)
                    slides.append(("live", final_path))
                    continue
            except Exception:
                pass

        static_source = (
            item.get("display_image")
            or item.get("imageURL")
            or item.get("owner_watermark_image")
        )
        static_url = extract_media_url(static_source, prefer_video=False)
        if static_url:
            try:
                img_res = session.get(static_url, headers=WEB_HEADERS, timeout=20)
                if img_res.status_code == 200 and img_res.content:
                    slides.append(("photo", img_res.content))
            except Exception:
                pass

    return slides

def fetch_ytdlp_multislide(info, prefix):
    entries = list(info.get("entries") or [])
    if not entries:
        return []

    slides = []
    for idx, entry in enumerate(entries):
        if not entry:
            continue
        req_headers = entry.get("http_headers") or WEB_HEADERS
        formats = entry.get("formats") or []
        video_formats = [
            f for f in formats
            if f.get("url") and f.get("vcodec") not in (None, "none")
        ]
        live_url = None
        if video_formats:
            live_url = video_formats[-1].get("url")
        elif entry.get("url") and entry.get("vcodec") not in (None, "none"):
            live_url = entry.get("url")

        if live_url:
            try:
                vid_res = requests.get(live_url, headers=req_headers, timeout=25)
                if vid_res.status_code == 200 and vid_res.content and len(vid_res.content) > 1000:
                    raw_path = f"{prefix}_ytlive_raw_{idx}.mp4"
                    clean_path = f"{prefix}_ytlive_clean_{idx}.mp4"
                    with open(raw_path, "wb") as f:
                        f.write(vid_res.content)
                    final_path = prepare_live_animation(raw_path, clean_path)
                    slides.append(("live", final_path))
                    continue
            except Exception:
                pass

        thumbs = entry.get("thumbnails") or []
        thumb_url = thumbs[-1].get("url") if thumbs else entry.get("thumbnail")
        if thumb_url:
            try:
                img_res = requests.get(thumb_url, headers=req_headers, timeout=20)
                if img_res.status_code == 200 and img_res.content:
                    slides.append(("photo", img_res.content))
            except Exception:
                pass

    return slides

def fetch_tiktok_api_fallback(url):
    try:
        res = requests.get(
            "https://www.tikwm.com/api/",
            params={"url": url, "hd": 1},
            headers=WEB_HEADERS,
            timeout=20
        )
        data = res.json().get("data") or {}
        images = data.get("images") or []
        if images:
            slides = []
            for img_url in images:
                img_res = requests.get(img_url, headers=WEB_HEADERS, timeout=20)
                if img_res.status_code == 200 and img_res.content:
                    slides.append(("photo", img_res.content))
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
            if idx + 1 < len(live_paths):
                time.sleep(0.4)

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

    try:
        # المسار الأول: سحب الصور الحية أو الثابتة من واجهة تيك توك المباشرة
        if "tiktok.com" in url.lower():
            direct_slides = fetch_tiktok_mobile_and_web_slides(url, prefix)
            if direct_slides:
                send_slides_to_chat(direct_slides, chat_id, msg_id, status_msg.message_id)
                return

        # المسار الثاني: فحص الرابط عبر yt-dlp (يدعم الفيديوهات وكذلك منشورات الشرائح الحية)
        probe_opts = {
            'noplaylist': False,
            'quiet': True,
            'no_warnings': True,
            'retries': 3,
            'http_headers': WEB_HEADERS,
        }
        with yt_dlp.YoutubeDL(probe_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if isinstance(info, dict) and info.get("_type") == "playlist" and info.get("entries"):
            yt_slides = fetch_ytdlp_multislide(info, prefix)
            if yt_slides:
                send_slides_to_chat(yt_slides, chat_id, msg_id, status_msg.message_id)
                return

        # تحميل الفيديو العادي المفرد
        ydl_opts = {
            'format': 'best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best',
            'outtmpl': f'{prefix}_%(id)s.%(ext)s',
            'merge_output_format': 'mp4',
            'noplaylist': True,
            'quiet': True,
            'no_warnings': True,
            'retries': 3,
            'http_headers': WEB_HEADERS,
        }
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
        # المسار الثالث الاحتياطي في حال حظر السيرفر
        if "tiktok.com" in url.lower():
            media_type, payload = fetch_tiktok_api_fallback(url)
            if media_type == "slides":
                try:
                    send_slides_to_chat(payload, chat_id, msg_id, status_msg.message_id)
                    return
                except Exception:
                    pass
            elif media_type == "video_url":
                try:
                    vid_res = requests.get(payload, headers=WEB_HEADERS, timeout=30)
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
