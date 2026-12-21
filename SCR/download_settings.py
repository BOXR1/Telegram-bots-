"""
إعدادات التحميل — تُخزَّن في ملف JSON لتبقى بعد إعادة التشغيل
"""
import json
import os
import logging

logger = logging.getLogger(__name__)

_SETTINGS_FILE = os.path.join(os.path.dirname(__file__), "download_cfg.json")

_DEFAULTS: dict[str, bool] = {
    "all":              True,
    # يوتيوب
    "youtube":          True,
    "youtube_video":    True,
    "youtube_audio":    True,
    # تيك توك
    "tiktok":           True,
    "tiktok_video":     True,
    "tiktok_album":     True,
    # انستغرام
    "instagram":        True,
    # تويتر / X
    "twitter":          True,
    # فيسبوك
    "facebook":         True,
    # ريديت
    "reddit":           True,
    # منصات أخرى يدعمها yt-dlp مثل SoundCloud/Reddit/Pinterest/Vimeo...
    "other":            True,
}

_cache: dict[str, bool] = {}


def _load() -> None:
    global _cache
    try:
        if os.path.exists(_SETTINGS_FILE):
            with open(_SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            _cache = {**_DEFAULTS, **data}
        else:
            _cache = dict(_DEFAULTS)
    except Exception as e:
        logger.warning(f"download_settings load: {e}")
        _cache = dict(_DEFAULTS)


def _save() -> None:
    try:
        with open(_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(_cache, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"download_settings save: {e}")


def get(key: str) -> bool:
    if not _cache:
        _load()
    return _cache.get(key, _DEFAULTS.get(key, True))


def set_val(key: str, val: bool) -> None:
    if not _cache:
        _load()
    _cache[key] = val
    _save()


def toggle(key: str) -> bool:
    new_val = not get(key)
    set_val(key, new_val)
    return new_val


def enable_all() -> None:
    if not _cache:
        _load()
    for k in _DEFAULTS:
        _cache[k] = True
    _save()


def disable_all() -> None:
    if not _cache:
        _load()
    for k in _DEFAULTS:
        _cache[k] = False
    _save()


def all_settings() -> dict[str, bool]:
    if not _cache:
        _load()
    return dict(_cache)


def is_allowed(platform: str) -> bool:
    """
    يفحص هل يسمح بالتحميل لمنصة معينة.
    platform: 'youtube_audio' | 'youtube_video' | 'tiktok_video' | 'tiktok_album'
              'instagram' | 'twitter' | 'facebook' | 'other'
    """
    if not get("all"):
        return False
    if platform.startswith("youtube") and not get("youtube"):
        return False
    if platform.startswith("tiktok") and not get("tiktok"):
        return False
    if platform in ("instagram", "twitter", "facebook", "reddit", "other"):
        return get(platform)
    return get(platform)


# تحميل الإعدادات عند الاستيراد
_load()
