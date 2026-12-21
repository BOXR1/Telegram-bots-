"""حزمة التحميل من المنصات الاجتماعية.

تُصدّر API موحدة: المحمّل، الأنواع، الاستثناءات، والثوابت.
"""

from SCR.services.download.constants import (
    TELEGRAM_BOT_LIMIT,
    SAFE_DOWNLOAD_LIMIT,
    VIDEO_EXTS,
    IMAGE_EXTS,
    MEDIA_EXTS,
    SUPPORTED_PLATFORM_RE,
    YTDLP_HEADERS,
)
from SCR.services.download.exceptions import (
    DownloaderError,
    PrivateOrBrokenLink,
    FileTooLarge,
    NoMediaFound,
    InstagramLoginRequired,
    PlatformBlocked,
    FacebookLoginRequired,
)
from SCR.services.download.types import DownloadedMedia
from SCR.services.download.downloader import UniversalSocialDownloader

__all__ = [
    "UniversalSocialDownloader",
    "DownloadedMedia",
    "DownloaderError",
    "PrivateOrBrokenLink",
    "FileTooLarge",
    "NoMediaFound",
    "InstagramLoginRequired",
    "PlatformBlocked",
    "FacebookLoginRequired",
    "TELEGRAM_BOT_LIMIT",
    "SAFE_DOWNLOAD_LIMIT",
    "VIDEO_EXTS",
    "IMAGE_EXTS",
    "MEDIA_EXTS",
    "SUPPORTED_PLATFORM_RE",
    "YTDLP_HEADERS",
]
