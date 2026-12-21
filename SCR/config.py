import os

# ==========================
# 🔐 إعدادات حساسة - يجب وضعها في متغيرات البيئة
# ==========================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8137129356:AAFEsDooylFTZRaT-UgykESWRmQf7PtWwJE")

BOT_USERNAME = os.environ.get("BOT_USERNAME", "@BOXFORBOT")
OWNER_ID = int(os.environ.get("OWNER_ID", "7110791257"))
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@Cosmetic_Alsinat")
FORCE_CHANNEL = os.environ.get("FORCE_CHANNEL", "@Cosmetic_Alsinat")
GIPHY_API_KEY = os.environ.get("GIPHY_API_KEY", "gKVr7AZqH2Vdnd16NrKQyqdBzzVotNV3")

# ==========================
# 🗄 قاعدة البيانات
# ==========================
_SCR_ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get(
    "DB_PATH",
    os.path.join(_SCR_ROOT, "var", "db", "simple_game_bot.db")
)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

# ==========================
# 🌐 روابط الألعاب
# ==========================
WEB_GAMES_BASE_URL = os.environ.get(
    "WEB_GAMES_BASE_URL",
    "https://25a4477c-d6c4-4424-8ea1-be911ce9e9d7-00-31bp4hb72v0j7.pike.replit.dev"
)
SNAKE_GAME_URL = f"{WEB_GAMES_BASE_URL}/"
MATCHING_GAME_URL = f"{WEB_GAMES_BASE_URL}/matching"

# ==========================
# 🤖 إعدادات البوت
# ==========================
BOT_API_VERSION = "9.3"

# ==========================
# 🔔 الاشتراك الإجباري
# True  = مفعّل  |  False = معطّل مؤقتاً
# ==========================
FORCE_SUB_ENABLED = False

# ==========================
# 🎮 الإيموجي لكل لعبة
# ==========================
GAMES_EMOJI = {
    "quiz": "🧠",
    "scramble": "🔤",
    "memory": "🧩",
    "math": "🔢",
    "translation": "🌍",
    "riddle": "🧩",
    "tictactoe": "⭕",
    "rps": "✂️",
    "speed_typing": "⚡",
    "millionaire": "💰",
    "crossword": "🔡",
    "duel": "⚔️",
    "treasure": "🏴‍☠️",
    "spy": "🕵️",
    "warriors": "⚔️",
    "quickdraw": "🎯",
    "flag": "🏳️",
    "cups": "🥤",
    "proverbs": "🎤",
    "checkers": "🎯",
    "mostlikely": "💬"
}

# ==========================
# 💰 نقاط كل لعبة
# ==========================
GAME_POINTS = {
    "quiz": 10,
    "scramble": 8,
    "memory": 12,
    "math": 9,
    "translation": 11,
    "riddle": 10,
    "tictactoe": 7,
    "rps": 6,
    "speed_typing": 15,
    "millionaire": 20,
    "crossword": 12,
    "duel": 15,
    "treasure": 14,
    "spy": 13,
    "warriors": 10,
    "quickdraw": 9,
    "flag": 10,
    "cups": 8,
    "proverbs": 12,
    "checkers": 15,
    "mostlikely": 5,
    "alchemy": 18,
    "ghayma": 10,
    "hideseek": 15,
    "animaljamad": 11,
    "mahabis": 13,
    "minesweeper": 14,
    "guess_dish": 10,
    "odd_word": 8
}

# ==========================
# ⏱ مهلة كل لعبة (بالثواني)
# ==========================
GAME_TIMEOUTS = {
    "quiz": 30,
    "scramble": 45,
    "memory": 30,
    "math": 20,
    "translation": 30,
    "riddle": 45,
    "speed_typing": 20,
    "millionaire": 60,
    "crossword": 60,
    "duel": 10,
    "treasure": 60,
    "spy": 90,
    "warriors": 15,
    "quickdraw": 15,
    "flag": 30,
    "cups": 20,
    "proverbs": 30,
    "checkers": 60,
    "minesweeper": 180,
    "mostlikely": 105,
    "alchemy": 45,
    "ghayma": 60,
    "hideseek": 45,
    "odd_word": 30,
    "guess_dish": 45
}

import logging as _logging
_logging.getLogger(__name__).debug("إعدادات البوت تم تحميلها بنجاح")