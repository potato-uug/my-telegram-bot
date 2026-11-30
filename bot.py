import os
import re
import glob
import time
import socket
import telebot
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

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(
        message,
        "أهلاً بك! 🫡\nالبوت يعمل الآن من السيرفر السحابي 24 ساعة، أرسل أي رابط فيديو للتحميل."
    )

@bot.message_handler(func=lambda message: True)
def handle_message(message):
    if not message.text:
        return

    url_match = re.search(r'(https?://[^\s]+)', message.text)
    if not url_match:
        bot.reply_to(message, "⚠️ أرسل رابط فيديو صحيح (تيك توك، يوتيوب، انستغرام، فيسبوك...).")
        return

    url = url_match.group(1)
    chat_id = message.chat.id
    msg_id = message.message_id
    prefix = f"downloads/{chat_id}_{msg_id}"

    status_msg = bot.reply_to(message, "⏳ جاري سحب الفيديو... انتظر ثواني.")

    ydl_opts = {
        'format': 'bestvideo[ext=mp4][filesize<48M]+bestaudio[ext=m4a]/best[ext=mp4][filesize<48M]/best[ext=mp4]/best',
        'outtmpl': f'{prefix}_%(id)s.%(ext)s',
        'merge_output_format': 'mp4',
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'Video')[:100]

        downloaded_files = [
            f for f in glob.glob(f"{prefix}_*")
            if not f.endswith(('.part', '.ytdl'))
        ]

        if not downloaded_files:
            bot.edit_message_text("❌ تعذر العثور على ملف الفيديو بعد التحميل.", chat_id, status_msg.message_id)
            return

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
                caption=f"✅ {title}",
                reply_to_message_id=msg_id,
                supports_streaming=True
            )
        bot.delete_message(chat_id, status_msg.message_id)

    except Exception as e:
        try:
            bot.edit_message_text(f"❌ فشل تحميل الفيديو.\nتأكد من أن الرابط عام وليس خاصاً.", chat_id, status_msg.message_id)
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
        except Exception as e:
            time.sleep(5)
