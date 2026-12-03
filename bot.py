import os
import re
import glob
import time
import socket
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
    'Accept-Language': 'en-US,en;q=0.9',
}

def fetch_tiktok_fallback(url):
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
            img_files = []
            for img_url in images:
                img_res = requests.get(img_url, headers=HEADERS, timeout=15)
                if img_res.status_code == 200 and img_res.content:
                    img_files.append(img_res.content)
            if img_files:
                return "images", img_files

        video_url = data.get("hdplay") or data.get("play")
        if video_url:
            return "video_url", video_url
    except Exception:
        pass
    return None, None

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
        # مسار بديل لسحب صور تيك توك (Slideshow) أو الفيديوهات المقيدة
        if "tiktok.com" in url.lower():
            media_type, payload = fetch_tiktok_fallback(url)
            if media_type == "images":
                try:
                    bot.edit_message_text(f"📤 جاري إرسال {len(payload)} صورة...", chat_id, status_msg.message_id)
                    for i in range(0, len(payload), 10):
                        chunk = payload[i:i+10]
                        if len(chunk) == 1:
                            bot.send_photo(
                                chat_id,
                                chunk[0],
                                caption="هاك الصور مالتك" if i == 0 else None,
                                reply_to_message_id=msg_id if i == 0 else None
                            )
                        else:
                            media_group = []
                            for idx, img_bytes in enumerate(chunk):
                                if i == 0 and idx == 0:
                                    media_group.append(InputMediaPhoto(img_bytes, caption="هاك الصور مالتك"))
                                else:
                                    media_group.append(InputMediaPhoto(img_bytes))
                            bot.send_media_group(
                                chat_id,
                                media_group,
                                reply_to_message_id=msg_id if i == 0 else None
                            )
                    bot.delete_message(chat_id, status_msg.message_id)
                    return
                except Exception:
                    pass

            elif media_type == "video_url":
                try:
                    vid_res = requests.get(payload, headers=HEADERS, timeout=30)
                    if vid_res.status_code == 200 and vid_res.content:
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
