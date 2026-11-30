from http.server import BaseHTTPRequestHandler, HTTPServer
import os
import threading
import telebot
import yt_dlp

BOT_TOKEN = os.environ.get("BOT_TOKEN")
ALLOWED_USER_ID = int(os.environ.get("ALLOWED_USER_ID", "0"))

bot = telebot.TeleBot(BOT_TOKEN)
DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


class HealthHandler(BaseHTTPRequestHandler):

  def do_GET(self):
    self.send_response(200)
    self.end_headers()
    self.wfile.write(b"Bot is running!")

  def log_message(self, format, *args):
    pass


def run_health_server():
  port = int(os.environ.get("PORT", 8000))
  server = HTTPServer(("0.0.0.0", port), HealthHandler)
  server.serve_forever()


threading.Thread(target=run_health_server, daemon=True).start()


@bot.message_handler(commands=["start"])
def send_welcome(message):
  if message.from_user.id != ALLOWED_USER_ID:
    return
  bot.reply_to(
      message,
      "أهلاً بك القائد العام للقوات المسلحة! 🫡\nالبوت يعمل الآن من السيرفر"
      " السحابي 24 ساعة، أرسل أي رابط للتحميل.",
  )


@bot.message_handler(func=lambda message: True)
def download_media(message):
  if message.from_user.id != ALLOWED_USER_ID:
    return

  url = message.text.strip()
  if not url.startswith("http"):
    bot.reply_to(message, "⚠️ أرسل رابطاً صحيحاً يبدأ بـ http أو https.")
    return

  status_msg = bot.reply_to(
      message, "⏳ جاري سحب الفيديو من السيرفر... انتظر ثواني."
  )
  file_path = None

  try:
    ydl_opts = {
        "format": (
            "bestvideo[ext=mp4][filesize<48M]+bestaudio[ext=m4a]/best[ext=mp4][filesize<48M]/best[ext=mp4]/best"
        ),
        "outtmpl": os.path.join(
            DOWNLOAD_DIR, "%(title).40s_%(id)s.%(ext)s"
        ),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
      info = ydl.extract_info(url, download=True)
      file_path = ydl.prepare_filename(info)

      if not os.path.exists(file_path):
        base, _ = os.path.splitext(file_path)
        if os.path.exists(base + ".mp4"):
          file_path = base + ".mp4"

    file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
    if file_size_mb > 49.5:
      bot.edit_message_text(
          f"⚠️ حجم الفيديو ({file_size_mb:.1f} MB) أكبر من حد التلكرام للبوتات"
          " (50 MB).",
          chat_id=message.chat.id,
          message_id=status_msg.message_id,
      )
      return

    bot.edit_message_text(
        "📤 جاري الرفع للتلكرام...",
        chat_id=message.chat.id,
        message_id=status_msg.message_id,
    )

    with open(file_path, "rb") as video:
      bot.send_video(
          message.chat.id,
          video,
          caption=f"✅ {info.get('title', 'تم التحميل')[:100]}",
          supports_streaming=True,
      )

    bot.delete_message(message.chat.id, status_msg.message_id)

  except Exception as e:
    bot.edit_message_text(
        f"❌ صار خطأ أثناء التحميل:\n`{str(e)[:200]}`",
        chat_id=message.chat.id,
        message_id=status_msg.message_id,
        parse_mode="Markdown",
    )
  finally:
    if file_path and os.path.exists(file_path):
      try:
        os.remove(file_path)
      except Exception:
        pass


print("✅ البوت السحابي شغال الآن...")
bot.infinity_polling()
