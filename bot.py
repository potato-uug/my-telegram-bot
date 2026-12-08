import os
import re
import json
import glob
import time
import uuid
import base64
import random
import socket
import subprocess
import requests
import telebot
from telebot.types import InputMediaPhoto, InlineKeyboardMarkup, InlineKeyboardButton
import yt_dlp

# إجبار الاتصال عبر IPv4 وضبط مهلة الشبكة لمنع تجمد البوت
socket.setdefaulttimeout(60)
old_getaddrinfo = socket.getaddrinfo
def new_getaddrinfo(*args, **kwargs):
    responses = old_getaddrinfo(*args, **kwargs)
    return [response for response in responses if response[0] == socket.AF_INET]
socket.getaddrinfo = new_getaddrinfo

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

cached_media_ids = {}
selected_media_name = None
PIN_PREFIX = "📌 الوسيط النشط:"

WEB_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

TRILL_HEADERS = {
    'User-Agent': 'com.ss.android.ugc.trill/2613 (Linux; U; Android 10; en_US; Pixel 4; Build/QQ3A.200805.001; Cronet/58.0.2991.0)',
    'Accept': 'application/json',
}

def get_all_repo_media():
    items = []
    allowed_exts = IMAGE_EXTS + VIDEO_EXTS
    for folder in (".", "images", "media"):
        if os.path.isdir(folder):
            for fname in sorted(os.listdir(folder)):
                if fname.lower().endswith(allowed_exts):
                    full_path = fname if folder == "." else os.path.join(folder, fname)
                    items.append(full_path)
    return items

def load_saved_choice_from_telegram():
    global selected_media_name
    if not ADMIN_ID:
        return
    try:
        chat_info = bot.get_chat(ADMIN_ID)
        pinned = getattr(chat_info, "pinned_message", None)
        if pinned and pinned.text:
            for prefix in (PIN_PREFIX, "📌 الصورة النشطة:"):
                if pinned.text.startswith(prefix):
                    saved = pinned.text.replace(prefix, "", 1).strip()
                    if saved:
                        selected_media_name = saved
                        break
    except Exception:
        pass

def save_choice_in_telegram(choice_name):
    global selected_media_name
    selected_media_name = choice_name
    if not ADMIN_ID:
        return
    try:
        msg = bot.send_message(ADMIN_ID, f"{PIN_PREFIX} {choice_name}", disable_notification=True)
        bot.pin_chat_message(ADMIN_ID, msg.message_id, disable_notification=True)
    except Exception:
        pass

def choose_reply_media():
    items = get_all_repo_media()
    if not items:
        return None

    choice = (selected_media_name or "").strip()
    if choice.lower() in ("random", "عشوائي"):
        return random.choice(items)

    if choice:
        target = choice.lower()
        for path in items:
            base = os.path.basename(path).lower()
            stem = os.path.splitext(base)[0]
            if base == target or stem == target:
                return path

    return items[0]

def send_welcome_media(chat_id, msg_id, caption=None):
    media_path = choose_reply_media()
    if not media_path:
        if caption:
            bot.send_message(chat_id, caption, reply_to_message_id=msg_id)
        return

    is_video = media_path.lower().endswith(VIDEO_EXTS)

    try:
        cached = cached_media_ids.get(media_path)
        if cached:
            m_type, file_id = cached
            if m_type == "video":
                bot.send_video(chat_id, file_id, caption=caption, reply_to_message_id=msg_id, supports_streaming=True)
            elif m_type == "animation":
                bot.send_animation(chat_id, file_id, caption=caption, reply_to_message_id=msg_id)
            else:
                bot.send_photo(chat_id, file_id, caption=caption, reply_to_message_id=msg_id)
            return

        with open(media_path, "rb") as f:
            if is_video:
                sent = bot.send_video(chat_id, f, caption=caption, reply_to_message_id=msg_id, supports_streaming=True)
                if sent:
                    if getattr(sent, "video", None):
                        cached_media_ids[media_path] = ("video", sent.video.file_id)
                    elif getattr(sent, "animation", None):
                        cached_media_ids[media_path] = ("animation", sent.animation.file_id)
            else:
                sent = bot.send_photo(chat_id, f, caption=caption, reply_to_message_id=msg_id)
                if sent and getattr(sent, "photo", None):
                    cached_media_ids[media_path] = ("photo", sent.photo[-1].file_id)
    except Exception:
        cached_media_ids.pop(media_path, None)
        try:
            with open(media_path, "rb") as f:
                if is_video:
                    bot.send_video(chat_id, f, caption=caption, reply_to_message_id=msg_id, supports_streaming=True)
                else:
                    bot.send_photo(chat_id, f, caption=caption, reply_to_message_id=msg_id)
        except Exception:
            if caption:
                bot.send_message(chat_id, caption, reply_to_message_id=msg_id)

def build_media_keyboard(items):
    kb = InlineKeyboardMarkup(row_width=2)
    current = (selected_media_name or (os.path.basename(items[0]) if items else "")).lower()
    buttons = []
    for idx, path in enumerate(items):
        base = os.path.basename(path)
        stem = os.path.splitext(base)[0].lower()
        is_active = (base.lower() == current or stem == current)
        is_vid = base.lower().endswith(VIDEO_EXTS)
        icon = "✅" if is_active else ("🎬" if is_vid else "🖼️")
        label = f"{icon} {idx + 1}. {base[:22]}"
        buttons.append(InlineKeyboardButton(label, callback_data=f"setimg_idx:{idx}"))
    kb.add(*buttons)
    is_rand = current in ("random", "عشوائي")
    kb.add(InlineKeyboardButton(
        f"{'✅' if is_rand else '🎲'} تبديل عشوائي تلقائي (Random)",
        callback_data="setimg_idx:random"
    ))
    return kb

# ================= قسم بنترست (Pinterest) =================

def is_pinterest_url(url):
    u = url.lower()
    return "pinterest." in u or "pin.it/" in u

def resolve_pinterest_url(url):
    session = requests.Session()
    try:
        resp = session.get(url, headers=WEB_HEADERS, timeout=18, allow_redirects=True)
        final_url = resp.url
        m = re.search(r'(https?://[^/]*pinterest\.[^/]+/pin/\d+/?)', final_url)
        if m:
            final_url = m.group(1)
        return final_url, resp.text, session
    except Exception:
        return url, "", session

def find_pinterest_pin_obj(obj, pin_id=None):
    if isinstance(obj, dict):
        if ("images" in obj or "videos" in obj or "story_pin_data" in obj):
            obj_id = str(obj.get("id") or obj.get("entityId") or "")
            if not pin_id or not obj_id or obj_id == pin_id:
                if (
                    isinstance(obj.get("images"), dict)
                    or isinstance(obj.get("videos"), dict)
                    or isinstance(obj.get("story_pin_data"), dict)
                ):
                    return obj
        for val in obj.values():
            res = find_pinterest_pin_obj(val, pin_id=pin_id)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_pinterest_pin_obj(item, pin_id=pin_id)
            if res:
                return res
    return None

def pick_pinterest_video_url(videos_dict):
    if not isinstance(videos_dict, dict):
        return None
    vlist = videos_dict.get("video_list") or videos_dict
    if isinstance(vlist, dict):
        # 1. الأولوية لملفات MP4 المباشرة بأعلى دقة
        for key in ("V_720P", "V_EXP7", "V_480P", "V_360P"):
            item = vlist.get(key)
            if isinstance(item, dict) and isinstance(item.get("url"), str) and ".mp4" in item["url"].lower():
                return item["url"]
        for item in vlist.values():
            if isinstance(item, dict) and isinstance(item.get("url"), str) and ".mp4" in item["url"].lower():
                return item["url"]
        # 2. دعم بث الفيديو بصيغة HLS (.m3u8) وتحويله عبر FFmpeg
        for key in ("V_720P", "V_HLSV4", "V_HLSV3_MOBILE", "V_EXP7", "V_480P"):
            item = vlist.get(key)
            if isinstance(item, dict) and isinstance(item.get("url"), str) and ".m3u8" in item["url"].lower():
                return item["url"]
        for item in vlist.values():
            if isinstance(item, dict) and isinstance(item.get("url"), str) and ".m3u8" in item["url"].lower():
                return item["url"]
    return None

def download_pinterest_video_stream(video_url, out_path, session):
    clean_url = video_url.lower().split("?")[0]
    if clean_url.endswith(".m3u8"):
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-headers", f"User-Agent: {WEB_HEADERS['User-Agent']}\r\nReferer: https://www.pinterest.com/\r\n",
                    "-i", video_url,
                    "-c", "copy",
                    "-bsf:a", "aac_adtstoasc",
                    out_path
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60
            )
            if os.path.exists(out_path) and os.path.getsize(out_path) > 2000:
                return out_path
        except Exception:
            pass
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", video_url,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    "-movflags", "+faststart",
                    out_path
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=90
            )
            if os.path.exists(out_path) and os.path.getsize(out_path) > 2000:
                return out_path
        except Exception:
            pass
        return None
    else:
        try:
            v_headers = dict(WEB_HEADERS)
            v_headers["Referer"] = "https://www.pinterest.com/"
            v_res = session.get(video_url, headers=v_headers, timeout=35)
            if v_res.status_code == 200 and v_res.content and len(v_res.content) > 2000:
                with open(out_path, "wb") as f:
                    f.write(v_res.content)
                return out_path
        except Exception:
            pass
        return None

def pick_pinterest_image_url(images_dict):
    if not isinstance(images_dict, dict):
        return None
    for key in ("orig", "originals", "736x", "564x", "474x"):
        item = images_dict.get(key)
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith("http"):
            return item["url"]
    for item in images_dict.values():
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith("http"):
            return item["url"]
    return None

def fetch_pinterest_media(resolved_url, html_text, session, prefix):
    pin_match = re.search(r'/pin/(\d+)', resolved_url)
    pin_id = pin_match.group(1) if pin_match else None

    if not html_text:
        try:
            r = session.get(resolved_url, headers=WEB_HEADERS, timeout=18)
            html_text = r.text
        except Exception:
            html_text = ""

    pin_obj = None
    if html_text:
        for script_body in re.findall(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', html_text, re.DOTALL):
            try:
                parsed = json.loads(script_body.strip())
                pin_obj = find_pinterest_pin_obj(parsed, pin_id=pin_id)
                if pin_obj:
                    break
            except Exception:
                continue

    # مسار واجهة بنترست المصغرة في حال لم تتوفر البيانات في HTML
    if not pin_obj and pin_id:
        try:
            p_api = session.get(
                f"https://widgets.pinterest.com/v3/pidgets/pins/info/?pin_ids={pin_id}",
                headers=WEB_HEADERS,
                timeout=15
            )
            if p_api.status_code == 200:
                pin_obj = find_pinterest_pin_obj(p_api.json(), pin_id=pin_id)
        except Exception:
            pass

    if pin_obj:
        # 1. منشورات الشرائح المتعددة (Idea Pins / Carousel)
        story = pin_obj.get("story_pin_data")
        if isinstance(story, dict) and story.get("pages"):
            slides = []
            for idx, page in enumerate(story.get("pages") or []):
                blocks = page.get("blocks") or []
                found_block_media = False
                for blk in blocks:
                    v_url = pick_pinterest_video_url(blk.get("video") or {})
                    if v_url:
                        raw_p = f"{prefix}_pin_sraw_{idx}.mp4"
                        saved_v = download_pinterest_video_stream(v_url, raw_p, session)
                        if saved_v:
                            clean_p = f"{prefix}_pin_sclean_{idx}.mp4"
                            slides.append(("live", prepare_live_animation(saved_v, clean_p)))
                            found_block_media = True
                            break
                    i_url = pick_pinterest_image_url(blk.get("image", {}).get("images") if isinstance(blk.get("image"), dict) else {})
                    if i_url:
                        i_res = session.get(i_url, headers=WEB_HEADERS, timeout=20)
                        if i_res.status_code == 200 and i_res.content:
                            slides.append(("photo", i_res.content))
                            found_block_media = True
                            break
                if not found_block_media and isinstance(page.get("image"), dict):
                    i_url = pick_pinterest_image_url(page["image"].get("images") or {})
                    if i_url:
                        i_res = session.get(i_url, headers=WEB_HEADERS, timeout=20)
                        if i_res.status_code == 200 and i_res.content:
                            slides.append(("photo", i_res.content))
            if slides:
                return "slides", slides

        # 2. فيديو مفرد (MP4 أو M3U8)
        vid_url = pick_pinterest_video_url(pin_obj.get("videos") or {})
        if vid_url:
            v_path = f"{prefix}_pinterest.mp4"
            saved_vid = download_pinterest_video_stream(vid_url, v_path, session)
            if saved_vid:
                return "video_file", saved_vid

        # 3. صورة أصلية أو صورة متحركة GIF
        img_url = pick_pinterest_image_url(pin_obj.get("images") or {})
        if img_url:
            i_res = session.get(img_url, headers=WEB_HEADERS, timeout=20)
            if i_res.status_code == 200 and i_res.content:
                if img_url.lower().split("?")[0].endswith(".gif"):
                    g_path = f"{prefix}_pinterest.gif"
                    with open(g_path, "wb") as f:
                        f.write(i_res.content)
                    return "gif_file", g_path
                return "slides", [("photo", i_res.content)]

    # 4. مسار احتياطي مباشر لروابط الفيديوهات والصور داخل الصفحة
    if html_text:
        mp4_matches = re.findall(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.mp4', html_text)
        for m_url in mp4_matches:
            v_path = f"{prefix}_pinterest_fb.mp4"
            saved_vid = download_pinterest_video_stream(m_url, v_path, session)
            if saved_vid:
                return "video_file", saved_vid

        m3u8_matches = re.findall(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.m3u8', html_text)
        for hls_url in m3u8_matches:
            v_path = f"{prefix}_pinterest_hls.mp4"
            saved_vid = download_pinterest_video_stream(hls_url, v_path, session)
            if saved_vid:
                return "video_file", saved_vid

        orig_matches = re.findall(r'https://i\.pinimg\.com/originals/[^"\'\\\s<>]+\.(?:jpg|jpeg|png|webp|gif)', html_text)
        for o_url in orig_matches:
            try:
                i_res = session.get(o_url, headers=WEB_HEADERS, timeout=20)
                if i_res.status_code == 200 and i_res.content and len(i_res.content) > 1000:
                    if o_url.lower().endswith(".gif"):
                        g_path = f"{prefix}_pinterest_fb.gif"
                        with open(g_path, "wb") as f:
                            f.write(i_res.content)
                        return "gif_file", g_path
                    return "slides", [("photo", i_res.content)]
            except Exception:
                continue

        og_img = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html_text)
        if og_img:
            try:
                i_res = session.get(og_img.group(1), headers=WEB_HEADERS, timeout=20)
                if i_res.status_code == 200 and i_res.content:
                    return "slides", [("photo", i_res.content)]
            except Exception:
                pass

    return None, None

# ================= قسم تيك توك (TikTok) =================

def resolve_tiktok_url(url):
    current_url = url
    aweme_id = None
    session = requests.Session()
    for _ in range(6):
        m = re.search(r'/(?:video|photo|v)/(\d{15,22})', current_url)
        if m:
            aweme_id = m.group(1)
            break
        try:
            resp = session.get(current_url, headers=WEB_HEADERS, timeout=15, allow_redirects=False)
            loc = resp.headers.get("Location")
            if loc:
                if loc.startswith("/"):
                    loc = "https://www.tiktok.com" + loc
                current_url = loc
                continue
            m_body = re.search(r'/(?:video|photo|v)/(\d{15,22})', resp.text) or re.search(r'"(?:id|aweme_id|itemId)"\s*:\s*"(\d{15,22})"', resp.text)
            if m_body:
                aweme_id = m_body.group(1)
            break
        except Exception:
            break
    return current_url, aweme_id, session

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
            timeout=40
        )
        if os.path.exists(clean_path) and os.path.getsize(clean_path) > 0:
            return clean_path
    except Exception:
        pass
    return raw_path

def decode_possible_url(val):
    if not isinstance(val, str) or not val:
        return None
    if val.startswith("http"):
        return val
    try:
        decoded = base64.b64decode(val).decode("utf-8", errors="ignore").strip()
        if decoded.startswith("http"):
            return decoded
    except Exception:
        pass
    return None

def extract_from_video_model(vm):
    if isinstance(vm, str):
        direct = decode_possible_url(vm)
        if direct:
            return direct
        try:
            vm = json.loads(vm)
        except Exception:
            return None
    if isinstance(vm, dict):
        vlist = vm.get("video_list") or (vm.get("data") or {}).get("video_list")
        if isinstance(vlist, dict):
            for q_key in sorted(vlist.keys(), reverse=True):
                v_item = vlist[q_key]
                if isinstance(v_item, dict):
                    for url_k in ("main_url", "backup_url", "url"):
                        found = decode_possible_url(v_item.get(url_k))
                        if found:
                            return found
        return extract_media_url(vm, prefer_video=True)
    return None

def extract_media_url(field, prefer_video=False):
    if isinstance(field, str):
        u = decode_possible_url(field)
        if not u:
            return None
        clean = u.lower().split("?")[0]
        if clean.endswith((".mp3", ".m4a", ".aac")):
            return None
        if prefer_video and clean.endswith((".jpg", ".jpeg", ".png", ".webp", ".heic")):
            return None
        return u
    if isinstance(field, list):
        for item in field:
            found = extract_media_url(item, prefer_video=prefer_video)
            if found:
                return found
    if isinstance(field, dict):
        if "video_model" in field:
            found = extract_from_video_model(field["video_model"])
            if found:
                return found
        for key in (
            "url_list", "urlList", "UrlList",
            "play_addr", "playAddr", "PlayAddr", "PlayAddrStruct",
            "download_addr", "downloadAddr", "DownloadAddr", "DownloadAddrStruct",
            "bit_rate", "bitrateInfo", "main_url", "backup_url", "url"
        ):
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

def fetch_tiktok_image_post(aweme_id, session):
    if not aweme_id:
        return None, "no_aweme_id"

    debug_notes = [f"id={aweme_id}"]

    feed_params = {
        "aweme_id": aweme_id,
        "version_name": "26.1.3",
        "version_code": "2613",
        "build_number": "26.1.3",
        "manifest_version_code": "2613",
        "update_version_code": "2613",
        "openudid": uuid.uuid4().hex[:16],
        "uuid": str(random.randint(1000000000000000, 9999999999999999)),
        "_rticket": str(int(time.time() * 1000)),
        "ts": str(int(time.time())),
        "device_brand": "Google",
        "device_type": "Pixel 4",
        "device_platform": "android",
        "resolution": "1080*1920",
        "dpi": "420",
        "os_version": "10",
        "os_api": "29",
        "carrier_region": "US",
        "sys_region": "US",
        "region": "US",
        "app_name": "trill",
        "app_language": "en",
        "language": "en",
        "channel": "googleplay",
        "ac": "wifi",
        "mcc_mnc": "310260",
        "is_my_cn": "0",
        "aid": "1180",
        "ssmix": "a",
        "as": "a1qwert123",
        "cp": "cbfhckdckkde1",
    }

    for host in (
        "api16-normal-c-useast1a.tiktokv.com",
        "api22-normal-c-useast2a.tiktokv.com",
        "api19-normal-c-useast1a.tiktokv.com",
        "api16-core-c-useast1a.tiktokv.com",
    ):
        try:
            api_res = session.get(
                f"https://{host}/aweme/v1/feed/",
                params=feed_params,
                headers=TRILL_HEADERS,
                timeout=18
            )
            if api_res.status_code == 200 and api_res.text:
                api_data = api_res.json()
                image_post = find_image_post_obj(api_data)
                if image_post:
                    debug_notes.append(f"feed_ok:{host}")
                    return image_post, " | ".join(debug_notes)
        except Exception as ex:
            debug_notes.append(f"feed_err:{type(ex).__name__}")

    for web_url in (
        f"https://www.tiktok.com/@_/photo/{aweme_id}",
        f"https://www.tiktok.com/@_/video/{aweme_id}",
    ):
        try:
            w_res = session.get(web_url, headers=WEB_HEADERS, timeout=18)
            script_match = re.search(
                r'<script[^>]*id=["\']__UNIVERSAL_DATA_FOR_REHYDRATION__["\'][^>]*>(.*?)</script>',
                w_res.text,
                re.DOTALL
            )
            if script_match:
                web_data = json.loads(script_match.group(1))
                image_post = find_image_post_obj(web_data)
                if image_post:
                    debug_notes.append("web_json_ok")
                    return image_post, " | ".join(debug_notes)
        except Exception as ex:
            debug_notes.append(f"web_err:{type(ex).__name__}")

    return None, " | ".join(debug_notes)

def download_tiktok_slides(image_post, prefix, session):
    slides = []
    dl_headers = dict(TRILL_HEADERS)
    dl_headers["Referer"] = "https://www.tiktok.com/"

    for idx, item in enumerate(image_post.get("images") or []):
        live_source = (
            item.get("live_photo")
            or item.get("livePhoto")
            or item.get("video")
            or item.get("dynamic_image")
            or item.get("dynamicImage")
        )
        live_url = extract_media_url(live_source, prefer_video=True)
        if live_url:
            try:
                vid_res = session.get(live_url, headers=dl_headers, timeout=25)
                if vid_res.status_code == 200 and vid_res.content and len(vid_res.content) > 1000:
                    raw_path = f"{prefix}_live_raw_{idx:03d}.mp4"
                    clean_path = f"{prefix}_live_clean_{idx:03d}.mp4"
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
    send_welcome_media(message.chat.id, message.message_id, caption="وديلي الرابط ولا تدوخني")

@bot.message_handler(commands=['imgs', 'media'])
def list_owner_media(message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "⚠️ أرسل رابط فيديو أو صور صحيح (تيك توك، بنترست، يوتيوب، انستغرام، فيسبوك...).")
        return
    items = get_all_repo_media()
    if not items:
        bot.reply_to(message, "⚠️ ماكو أي صور أو فيديوهات مرفوعة بالمستودع حالياً.")
        return
    current = selected_media_name or os.path.basename(items[0])
    bot.reply_to(
        message,
        f"📂 **اختر صورة أو فيديو الترحيب الذي يظهر عند /start:**\n(المفعّل حالياً: `{current}`)",
        parse_mode="Markdown",
        reply_markup=build_media_keyboard(items)
    )

@bot.callback_query_handler(func=lambda call: call.data and call.data.startswith("setimg_idx:"))
def on_select_media_button(call):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        bot.answer_callback_query(call.id, "⛔ هذا التحكم خاص بالمدير فقط.", show_alert=True)
        return

    items = get_all_repo_media()
    if not items:
        bot.answer_callback_query(call.id, "⚠️ لا توجد ملفات في المستودع.")
        return

    val = call.data.split(":", 1)[1]
    if val == "random":
        chosen = "random"
    else:
        try:
            idx = int(val)
            chosen = os.path.basename(items[idx])
        except Exception:
            bot.answer_callback_query(call.id, "⚠️ خطأ في الاختيار.")
            return

    save_choice_in_telegram(chosen)
    bot.answer_callback_query(call.id, f"✅ تم تفعيل ({chosen}) للترحيب")
    try:
        bot.edit_message_text(
            f"📂 **اختر صورة أو فيديو الترحيب الذي يظهر عند /start:**\n(المفعّل حالياً: `{chosen}`)",
            call.message.chat.id,
            call.message.message_id,
            parse_mode="Markdown",
            reply_markup=build_media_keyboard(items)
        )
    except Exception:
        pass
    send_welcome_media(call.message.chat.id, call.message.message_id, caption=f"✅ تم اعتماد ({chosen}) للترحيب عند /start")

@bot.message_handler(commands=['setimg'])
def set_owner_media(message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "⚠️ أرسل رابط فيديو أو صور صحيح (تيك توك، بنترست، يوتيوب، انستغرام، فيسبوك...).")
        return
    items = get_all_repo_media()
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.reply_to(message, "أرسل `/imgs` للاختيار من الأزرار مباشرة.", parse_mode="Markdown")
        return
    raw_choice = parts[1].strip()
    if raw_choice.isdigit() and 1 <= int(raw_choice) <= len(items):
        chosen = os.path.basename(items[int(raw_choice) - 1])
    else:
        chosen = raw_choice
    save_choice_in_telegram(chosen)
    send_welcome_media(message.chat.id, message.message_id, caption=f"✅ تم اعتماد ({chosen}) للترحيب عند /start")

@bot.message_handler(commands=['debug'])
def debug_link(message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "⚠️ أرسل رابط فيديو أو صور صحيح (تيك توك، بنترست، يوتيوب، انستغرام، فيسبوك...).")
        return
    url_match = re.search(r'(https?://[^\s]+)', message.text or "")
    if not url_match:
        bot.reply_to(message, "أرسل /debug متبوعاً بالرابط.")
        return
    url = url_match.group(1)
    if is_pinterest_url(url):
        r_url, html_t, _ = resolve_pinterest_url(url)
        has_mp4 = bool(re.search(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.mp4', html_t))
        has_m3u8 = bool(re.search(r'https://v\d*\.pinimg\.com/videos/[^"\'\\\s<>]+\.m3u8', html_t))
        bot.reply_to(
            message,
            f"🔍 فحص بنترست:\n• الرابط بعد الفك: {r_url}\n• حجم الصفحة: {len(html_t)} حرف\n• فيديو MP4: {has_mp4}\n• فيديو M3U8: {has_m3u8}"
        )
        return
    resolved_url, aweme_id, session = resolve_tiktok_url(url)
    image_post, note = fetch_tiktok_image_post(aweme_id, session)
    if image_post:
        imgs = image_post.get("images") or []
        first_keys = list(imgs[0].keys()) if imgs else []
        has_live = bool(imgs and extract_media_url(
            imgs[0].get("live_photo") or imgs[0].get("livePhoto") or imgs[0].get("video"),
            prefer_video=True
        ))
        bot.reply_to(
            message,
            f"🔍 نتيجة الفحص:\n• الحالة: {note}\n• عدد الشرائح: {len(imgs)}\n• مفاتيح الشريحة: {first_keys}\n• رابط حركة مكتشف: {has_live}"
        )
    else:
        bot.reply_to(message, f"🔍 نتيجة الفحص:\n• الرابط بعد الفك: {resolved_url}\n• الحالة: {note}\n• لم يتم العثور على imagePost")

@bot.message_handler(func=lambda message: True, content_types=[
    'text', 'photo', 'video', 'document', 'audio', 'voice', 'sticker', 'animation', 'video_note'
])
def handle_message(message):
    chat_id = message.chat.id
    msg_id = message.message_id

    if not message.text:
        bot.reply_to(message, "
