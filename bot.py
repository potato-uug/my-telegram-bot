import os
import re
import json
import glob
import time
import base64
import random
import socket
import subprocess
import requests
import telebot
from telebot.types import InputMediaPhoto, InlineKeyboardMarkup, InlineKeyboardButton
import yt_dlp

socket.setdefaulttimeout(60)
_orig_getaddrinfo = socket.getaddrinfo
def _ipv4_getaddrinfo(*args, **kwargs):
    return [r for r in _orig_getaddrinfo(*args, **kwargs) if r[0] == socket.AF_INET]
socket.getaddrinfo = _ipv4_getaddrinfo

BOT_TOKEN = os.environ.get("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN is missing!")

try:
    ADMIN_ID = int(os.environ.get("ALLOWED_USER_ID", "0") or "0")
except ValueError:
    ADMIN_ID = 0

bot = telebot.TeleBot(BOT_TOKEN)
os.makedirs("downloads", exist_ok=True)

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".gif")
PIN_PREFIX = "📌 الوسيط النشط:"
cached_media_ids = {}
selected_media_name = None

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
TRILL_HEADERS = {
    "User-Agent": "com.ss.android.ugc.trill/2613 (Linux; U; Android 10; en_US; Pixel 4; Build/QQ3A.200805.001; Cronet/58.0.2991.0)",
    "Accept": "application/json",
}

def get_all_repo_media():
    items = []
    for folder in (".", "images", "media"):
        if os.path.isdir(folder):
            for fname in sorted(os.listdir(folder)):
                if fname.lower().endswith(IMAGE_EXTS + VIDEO_EXTS):
                    items.append(fname if folder == "." else os.path.join(folder, fname))
    return items

def load_saved_choice():
    global selected_media_name
    if not ADMIN_ID:
        return
    try:
        pinned = getattr(bot.get_chat(ADMIN_ID), "pinned_message", None)
        if pinned and pinned.text:
            for pfx in (PIN_PREFIX, "📌 الصورة النشطة:"):
                if pinned.text.startswith(pfx):
                    selected_media_name = pinned.text.replace(pfx, "", 1).strip()
                    break
    except Exception:
        pass

def save_choice(name):
    global selected_media_name
    selected_media_name = name
    if not ADMIN_ID:
        return
    try:
        msg = bot.send_message(ADMIN_ID, f"{PIN_PREFIX} {name}", disable_notification=True)
        bot.pin_chat_message(ADMIN_ID, msg.message_id, disable_notification=True)
    except Exception:
        pass

def choose_welcome_media():
    items = get_all_repo_media()
    if not items:
        return None
    choice = (selected_media_name or "").strip().lower()
    if choice in ("random", "عشوائي"):
        return random.choice(items)
    for path in items:
        base = os.path.basename(path).lower()
        if base == choice or os.path.splitext(base)[0] == choice:
            return path
    return items[0]

def send_welcome_media(chat_id, msg_id, caption=None):
    path = choose_welcome_media()
    if not path:
        if caption:
            bot.send_message(chat_id, caption, reply_to_message_id=msg_id)
        return
    is_vid = path.lower().endswith(VIDEO_EXTS)
    try:
        if path in cached_media_ids:
            kind, fid = cached_media_ids[path]
            if kind == "video":
                bot.send_video(chat_id, fid, caption=caption, reply_to_message_id=msg_id, supports_streaming=True)
            elif kind == "animation":
                bot.send_animation(chat_id, fid, caption=caption, reply_to_message_id=msg_id)
            else:
                bot.send_photo(chat_id, fid, caption=caption, reply_to_message_id=msg_id)
            return
        with open(path, "rb") as f:
            if is_vid:
                sent = bot.send_video(chat_id, f, caption=caption, reply_to_message_id=msg_id, supports_streaming=True)
                if getattr(sent, "video", None):
                    cached_media_ids[path] = ("video", sent.video.file_id)
                elif getattr(sent, "animation", None):
                    cached_media_ids[path] = ("animation", sent.animation.file_id)
            else:
                sent = bot.send_photo(chat_id, f, caption=caption, reply_to_message_id=msg_id)
                if getattr(sent, "photo", None):
                    cached_media_ids[path] = ("photo", sent.photo[-1].file_id)
    except Exception:
        cached_media_ids.pop(path, None)
        if caption:
            bot.send_message(chat_id, caption, reply_to_message_id=msg_id)

def build_media_keyboard(items):
    kb = InlineKeyboardMarkup(row_width=2)
    cur = (selected_media_name or (os.path.basename(items[0]) if items else "")).lower()
    btns = []
    for idx, p in enumerate(items):
        base = os.path.basename(p)
        active = base.lower() == cur or os.path.splitext(base)[0].lower() == cur
        icon = "✅" if active else ("🎬" if base.lower().endswith(VIDEO_EXTS) else "🖼️")
        btns.append(InlineKeyboardButton(f"{icon} {idx + 1}. {base[:20]}", callback_data=f"setimg:{idx}"))
    kb.add(*btns)
    kb.add(InlineKeyboardButton(f"{'✅' if cur in ('random', 'عشوائي') else '🎲'} عشوائي (Random)", callback_data="setimg:random"))
    return kb

def to_silent_mp4(raw_p, clean_p):
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", raw_p, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", clean_p],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40
        )
        if os.path.exists(clean_p) and os.path.getsize(clean_p) > 0:
            return clean_p
    except Exception:
        pass
    return raw_p

def send_slides(slides, chat_id, msg_id, status_id):
    lives = [v for k, v in slides if k == "live"]
    photos = [v for k, v in slides if k == "photo"]
    if lives:
        bot.edit_message_text(f"📤 جاري إرسال {len(lives)} صورة حية...", chat_id, status_id)
        for i, p in enumerate(lives):
            with open(p, "rb") as f:
                bot.send_animation(chat_id, f, caption="هاك الصور الحية مالتك" if i == 0 else None, reply_to_message_id=msg_id if i == 0 else None)
    if photos:
        if not lives:
            bot.edit_message_text(f"📤 جاري إرسال {len(photos)} صورة...", chat_id, status_id)
        for i in range(0, len(photos), 10):
            chunk = photos[i:i+10]
            cap = "هاك الصور مالتك" if (i == 0 and not lives) else None
            rep = msg_id if (i == 0 and not lives) else None
            if len(chunk) == 1:
                bot.send_photo(chat_id, chunk[0], caption=cap, reply_to_message_id=rep)
            else:
                grp = [InputMediaPhoto(b, caption=cap if j == 0 else None) for j, b in enumerate(chunk)]
                bot.send_media_group(chat_id, grp, reply_to_message_id=rep)
    bot.delete_message(chat_id, status_id)

def is_pinterest(url):
    u = url.lower()
    return "pinterest." in u or "pin.it/" in u

def fetch_pinterest(url, prefix):
    s = requests.Session()
    try:
        html = s.get(url, headers=WEB_HEADERS, timeout=18, allow_redirects=True).text
    except Exception:
        return None, None

    for m_url in re.findall(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.mp4', html):
        vr = s.get(m_url, headers=WEB_HEADERS, timeout=30)
        if vr.status_code == 200 and len(vr.content) > 2000:
            vp = f"{prefix}_pin.mp4"
            with open(vp, "wb") as f:
                f.write(vr.content)
            return "video", vp

    for hls in re.findall(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.m3u8', html):
        vp = f"{prefix}_pin_hls.mp4"
        subprocess.run(["ffmpeg", "-y", "-i", hls, "-c", "copy", "-bsf:a", "aac_adtstoasc", vp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        if os.path.exists(vp) and os.path.getsize(vp) > 2000:
            return "video", vp

    origs = list(dict.fromkeys(re.findall(r'https://i\.pinimg\.com/originals/[^"\'\\\s<>]+\.(?:jpg|jpeg|png|webp|gif)', html)))
    if origs:
        if origs[0].lower().endswith(".gif"):
            gr = s.get(origs[0], headers=WEB_HEADERS, timeout=20)
            if gr.status_code == 200 and gr.content:
                gp = f"{prefix}_pin.gif"
                with open(gp, "wb") as f:
                    f.write(gr.content)
                return "gif", gp
        imgs = []
        for u in origs[:10]:
            ir = s.get(u, headers=WEB_HEADERS, timeout=20)
            if ir.status_code == 200 and len(ir.content) > 1000:
                imgs.append(("photo", ir.content))
        if imgs:
            return "slides", imgs

    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html)
    if og:
        ir = s.get(og.group(1), headers=WEB_HEADERS, timeout=20)
        if ir.status_code == 200 and ir.content:
            return "slides", [("photo", ir.content)]
    return None, None

def decode_url(val):
    if not isinstance(val, str) or not val:
        return None
    if val.startswith("http"):
        return val
    try:
        d = base64.b64decode(val).decode("utf-8", errors="ignore").strip()
        return d if d.startswith("http") else None
    except Exception:
        return None

def extract_url(field, video_only=False):
    if isinstance(field, str):
        u = decode_url(field)
        if not u:
            return None
        c = u.lower().split("?")[0]
        if c.endswith((".mp3", ".m4a", ".aac")) or (video_only and c.endswith((".jpg", ".jpeg", ".png", ".webp", ".heic"))):
            return None
        return u
    if isinstance(field, list):
        for i in field:
            f = extract_url(i, video_only)
            if f:
                return f
    if isinstance(field, dict):
        if "video_model" in field:
            vm = field["video_model"]
            if isinstance(vm, str):
                try:
                    vm = json.loads(vm)
                except Exception:
                    vm = decode_url(vm)
            f = extract_url(vm, True)
            if f:
                return f
        for k in ("url_list", "urlList", "play_addr", "playAddr", "download_addr", "downloadAddr", "bit_rate", "main_url", "backup_url", "url"):
            if k in field:
                f = extract_url(field[k], video_only)
                if f:
                    return f
        for v in field.values():
            f = extract_url(v, video_only)
            if f:
                return f
    return None

def find_image_post(obj):
    if isinstance(obj, dict):
        for k in ("image_post_info", "imagePost"):
            if isinstance(obj.get(k), dict) and obj[k].get("images"):
                return obj[k]
        for v in obj.values():
            r = find_image_post(v)
            if r:
                return r
    elif isinstance(obj, list):
        for i in obj:
            r = find_image_post(i)
            if r:
                return r
    return None

def fetch_tiktok_slides(url, prefix):
    s = requests.Session()
    cur, aweme_id = url, None
    for _ in range(6):
        m = re.search(r'/(?:video|photo|v)/(\d{15,22})', cur)
        if m:
            aweme_id = m.group(1)
            break
        try:
            r = s.get(cur, headers=WEB_HEADERS, timeout=15, allow_redirects=False)
            loc = r.headers.get("Location")
            if loc:
                cur = ("https://www.tiktok.com" + loc) if loc.startswith("/") else loc
                continue
            mb = re.search(r'/(?:video|photo|v)/(\d{15,22})', r.text) or re.search(r'"(?:id|aweme_id)"\s*:\s*"(\d{15,22})"', r.text)
            if mb:
                aweme_id = mb.group(1)
            break
        except Exception:
            break
    if not aweme_id:
        return []

    img_post = None
    for host in ("api16-normal-c-useast1a.tiktokv.com", "api22-normal-c-useast2a.tiktokv.com"):
        try:
            ar = s.get(f"https://{host}/aweme/v1/feed/", params={"aweme_id": aweme_id, "aid": "1180", "app_name": "trill", "version_code": "2613"}, headers=TRILL_HEADERS, timeout=15)
            if ar.status_code == 200:
                img_post = find_image_post(ar.json())
                if img_post:
                    break
        except Exception:
            pass
    if not img_post:
        return []

    slides = []
    dl_h = {**TRILL_HEADERS, "Referer": "https://www.tiktok.com/"}
    for idx, item in enumerate(img_post.get("images") or []):
        l_url = extract_url(item.get("live_photo") or item.get("livePhoto") or item.get("video"), True)
        if l_url:
            vr = s.get(l_url, headers=dl_h, timeout=25)
            if vr.status_code == 200 and len(vr.content) > 1000:
                rp, cp = f"{prefix}_lr_{idx}.mp4", f"{prefix}_lc_{idx}.mp4"
                with open(rp, "wb") as f:
                    f.write(vr.content)
                slides.append(("live", to_silent_mp4(rp, cp)))
                continue
        s_url = extract_url(item.get("display_image") or item.get("imageURL"), False)
        if s_url:
            ir = s.get(s_url, headers=WEB_HEADERS, timeout=20)
            if ir.status_code == 200 and ir.content:
                slides.append(("photo", ir.content))
    return slides

def fetch_tiktok_fallback(url):
    try:
        data = requests.get("https://www.tikwm.com/api/", params={"url": url, "hd": 1}, headers=WEB_HEADERS, timeout=20).json().get("data") or {}
        if data.get("images"):
            imgs = [("photo", requests.get(u, headers=WEB_HEADERS, timeout=20).content) for u in data["images"]]
            imgs = [x for x in imgs if x[1]]
            if imgs:
                return "slides", imgs
        v = data.get("hdplay") or data.get("play")
        if v and not v.lower().split("?")[0].endswith(".mp3"):
            return "video", v
    except Exception:
        pass
    return None, None

@bot.message_handler(commands=["start", "help"])
def cmd_start(m):
    send_welcome_media(m.chat.id, m.message_id, caption="وديلي الرابط ولا تدوخني")

@bot.message_handler(commands=["imgs", "media"])
def cmd_imgs(m):
    if not ADMIN_ID or m.from_user.id != ADMIN_ID:
        bot.reply_to(m, "⚠️ أرسل رابط فيديو أو صور صحيح.")
        return
    items = get_all_repo_media()
    if not items:
        bot.reply_to(m, "⚠️ ماكو أي صور أو فيديوهات مرفوعة بالمستودع حالياً.")
        return
    cur = selected_media_name or os.path.basename(items[0])
    bot.reply_to(m, f"📂 **اختر صورة أو فيديو الترحيب:**\n(الحالي: `{cur}`)", parse_mode="Markdown", reply_markup=build_media_keyboard(items))

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("setimg:"))
def cb_setimg(c):
    if not ADMIN_ID or c.from_user.id != ADMIN_ID:
        bot.answer_callback_query(c.id, "⛔ للمدير فقط.", show_alert=True)
        return
    items = get_all_repo_media()
    val = c.data.split(":", 1)[1]
    chosen = "random" if val == "random" else os.path.basename(items[int(val)])
    save_choice(chosen)
    bot.answer_callback_query(c.id, f"✅ تم التفعيل: {chosen}")
    try:
        bot.edit_message_text(f"📂 **اختر صورة أو فيديو الترحيب:**\n(الحالي: `{chosen}`)", c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=build_media_keyboard(items))
    except Exception:
        pass
    send_welcome_media(c.message.chat.id, c.message.message_id, caption=f"✅ تم اعتماد ({chosen}) للترحيب")

@bot.message_handler(func=lambda m: True, content_types=["text", "photo", "video", "document", "audio", "voice", "sticker", "animation", "video_note"])
def on_message(m):
    chat_id, msg_id = m.chat.id, m.message_id
    match = re.search(r'(https?://[^\s]+)', m.text or "")
    if not match:
        bot.reply_to(m, "⚠️ أرسل رابط فيديو أو صور صحيح (تيك توك، بنترست، يوتيوب، انستغرام، فيسبوك...).")
        return

    url = match.group(1)
    prefix = f"downloads/{chat_id}_{msg_id}"
    st = bot.reply_to(m, "⏳ جاري سحب المقطع... انتظر ثواني.")

    try:
        if "tiktok.com" in url.lower():
            slides = fetch_tiktok_slides(url, prefix)
            if slides:
                send_slides(slides, chat_id, msg_id, st.message_id)
                return

        if is_pinterest(url):
            ptype, ppayload = fetch_pinterest(url, prefix)
            if ptype == "slides":
                send_slides(ppayload, chat_id, msg_id, st.message_id)
                return
            elif ptype == "gif":
                with open(ppayload, "rb") as gf:
                    bot.send_animation(chat_id, gf, caption="هاك الصورة المتحركة مالتك", reply_to_message_id=msg_id)
                bot.delete_message(chat_id, st.message_id)
                return
            elif ptype == "video":
                with open(ppayload, "rb") as vf:
                    bot.send_video(chat_id, vf, caption="هاك هذا الفيديو مالتك", reply_to_message_id=msg_id, supports_streaming=True)
                bot.delete_message(chat_id, st.message_id)
                return

        ydl_opts = {
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": f"{prefix}_%(autonumber)03d_%(id)s.%(ext)s",
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "retries": 3,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        vids = sorted([f for f in glob.glob(f"{prefix}_*") if f.lower().endswith((".mp4", ".mov", ".webm", ".mkv"))])
        if not vids:
            raise Exception("no_video")

        if os.path.getsize(vids[0]) / (1024 * 1024) > 49.5:
            bot.edit_message_text("⚠️ حجم الفيديو أكبر من 50 MB.", chat_id, st.message_id)
            return

        bot.edit_message_text("📤 جاري رفع الفيديو إليك...", chat_id, st.message_id)
        with open(vids[0], "rb") as vf:
            bot.send_video(chat_id, vf, caption="هاك هذا الفيديو مالتك", reply_to_message_id=msg_id, supports_streaming=True)
        bot.delete_message(chat_id, st.message_id)

    except Exception:
        if "tiktok.com" in url.lower():
            mtype, payload = fetch_tiktok_fallback(url)
            if mtype == "slides":
                send_slides(payload, chat_id, msg_id, st.message_id)
                return
            elif mtype == "video":
                vr = requests.get(payload, headers=WEB_HEADERS, timeout=30)
                if vr.status_code == 200 and "video" in vr.headers.get("Content-Type", "").lower():
                    bot.send_video(chat_id, vr.content, caption="هاك هذا الفيديو مالتك", reply_to_message_id=msg_id, supports_streaming=True)
                    bot.delete_message(chat_id, st.message_id)
                    return
        try:
            bot.edit_message_text("❌ تعذر سحب المقطع من المصدر حالياً، جرب رابطاً آخر.", chat_id, st.message_id)
        except Exception:
            pass
    finally:
        for f in glob.glob(f"{prefix}_*"):
            try:
                os.remove(f)
            except Exception:
                pass

if __name__ == "__main__":
    try:
        bot.remove_webhook()
    except Exception:
        pass
    load_saved_choice()
    print("Bot is running...")
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60)
        except Exception:
            time.sleep(5)
