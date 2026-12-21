"""ثوابت طبقة التحميل: حدود تيليجرام، صيغ الميديا، تعابير المنصات، رؤوس HTTP."""

import re

TELEGRAM_BOT_LIMIT = 50 * 1024 * 1024
SAFE_DOWNLOAD_LIMIT = 49 * 1024 * 1024

VIDEO_EXTS = (".mp4", ".m4v", ".mov", ".webm", ".mkv")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
MEDIA_EXTS = VIDEO_EXTS + IMAGE_EXTS

SUPPORTED_PLATFORM_RE = re.compile(
    r"(?P<url>(?:https?://)?(?:www\.|m\.|mobile\.|vm\.|vt\.)?"
    r"(?:youtube\.com|youtu\.be|music\.youtube\.com|tiktok\.com|instagram\.com|instagr\.am|"
    r"twitter\.com|x\.com|facebook\.com|fb\.watch|fb\.me|reddit\.com|redd\.it|"
    r"soundcloud\.com|pinterest\.com|pin\.it|snapchat\.com|vimeo\.com|dailymotion\.com|"
    r"twitch\.tv|clips\.twitch\.tv|bilibili\.com|tumblr\.com|threads\.net|likee\.video|"
    r"kwai\.com|linkedin\.com)"
    r"/[^\s<>'\"]+)",
    re.IGNORECASE,
)

YTDLP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}
