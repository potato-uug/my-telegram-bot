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

# إجبار الاتصال عبر IPv4 لضمان استقرار الاتصال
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
                    elif getattr(sent, "
