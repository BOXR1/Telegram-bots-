import os
import re
import time
import asyncio
import logging
import tempfile
import aiohttp
import yt_dlp
from aiogram import Router, F
from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest
from aiogram.filters import StateFilter
from SCR.games.confession.game import ConfessionStates
from aiogram.types import (
    Message, FSInputFile,
    InputMediaPhoto,
)
from SCR.services.file_compressor import (
    compress_image,
    format_file_size,
    TELEGRAM_MAX_SIZE,
)
import SCR.download_settings as dl_cfg
from SCR.services.download import (
    DownloaderError,
    UniversalSocialDownloader,
)
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)
router = Router(name="download")
_universal_downloader = UniversalSocialDownloader()

# منع التكرار عند تشغيل نسختين من البوت
_seen: dict[int, float] = {}
_SEEN_TTL = 30  # ثانية

_youtube_slots = asyncio.Semaphore(1)
_youtube_queue_lock = asyncio.Lock()
_youtube_pending = 0
_youtube_last_request: dict[int, float] = {}

def _already_seen(msg_id: int) -> bool:
    now = time.time()
    # تنظيف القديم
    for k in list(_seen.keys()):
        if now - _seen[k] > _SEEN_TTL:
            del _seen[k]
    if msg_id in _seen:
        return True
    _seen[msg_id] = now
    return False


def _download_user_key(msg: Message) -> int:
    if msg.from_user:
        return msg.from_user.id
    return msg.chat.id


async def _enter_youtube_queue(msg: Message, label: str = "يوتيوب") -> bool:
    return True


async def _leave_youtube_queue() -> None:
    return None

# ── Regex ────────────────────────────────────────────────────
YOUTUBE_RE = re.compile(
    r'(https?://)?(www\.)?(youtube\.com|youtu\.be|music\.youtube\.com)'
    r'(/watch\?v=|/shorts/|/embed/|/)[\w\-]+'
)
TIKTOK_RE = re.compile(
    r'(https?://)?(www\.|vm\.|vt\.)?(tiktok\.com)/[^\s<>"\']+',
    re.IGNORECASE,
)
INSTAGRAM_RE = re.compile(
    r'(https?://)?(www\.)?(instagram\.com|instagr\.am)/[^\s<>"\']+',
    re.IGNORECASE,
)
TWITTER_RE = re.compile(
    r'(https?://)?(www\.|mobile\.)?(twitter\.com|x\.com)/[^\s<>"\']+',
    re.IGNORECASE,
)
FACEBOOK_RE = re.compile(
    r'(https?://)?(www\.|m\.|web\.)?(facebook\.com|fb\.watch|fb\.me)/[^\s<>"\']+',
    re.IGNORECASE,
)
URL_RE = re.compile(
    r'(https?://[^\s<>"\']+|(?:www\.)?[a-z0-9][a-z0-9.-]+\.[a-z]{2,}/[^\s<>"\']*)',
    re.IGNORECASE,
)
GENERIC_PLATFORM_RE = re.compile(
    r'(https?://)?(www\.|m\.)?'
    r'(soundcloud\.com|reddit\.com|redd\.it|pinterest\.com|pin\.it|snapchat\.com|'
    r'vimeo\.com|dailymotion\.com|twitch\.tv|clips\.twitch\.tv|bilibili\.com|'
    r'tumblr\.com|threads\.net|likee\.video|kwai\.com|linkedin\.com)/[^\s<>"\']+',
    re.IGNORECASE,
)
SEARCH_RE = re.compile(r'^يوت\s+(.+)', re.IGNORECASE)

MAX_CHUNK   = 10          # حجم chunk ألبوم تيليغرام
AUDIO_EXTS = (".m4a", ".mp3", ".opus", ".ogg", ".webm")
VIDEO_EXTS = (".mp4", ".m4v", ".mov", ".webm", ".mkv")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
MEDIA_EXTS = AUDIO_EXTS + VIDEO_EXTS + IMAGE_EXTS

TIKWM_API   = "https://www.tikwm.com/api/"
YTDLP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}


# ── أدوات عامة ───────────────────────────────────────────────

def is_youtube(t: str) -> bool:
    return bool(YOUTUBE_RE.search(t))

def is_tiktok(t: str) -> bool:
    return bool(TIKTOK_RE.search(t))

def is_instagram(t: str) -> bool:
    return bool(INSTAGRAM_RE.search(t))

def is_twitter(t: str) -> bool:
    return bool(TWITTER_RE.search(t))

def is_facebook(t: str) -> bool:
    return bool(FACEBOOK_RE.search(t))

def is_generic_supported(t: str) -> bool:
    return bool(GENERIC_PLATFORM_RE.search(t))

def extract_url(text: str) -> str:
    for pat in [
        YOUTUBE_RE,
        TIKTOK_RE,
        INSTAGRAM_RE,
        TWITTER_RE,
        FACEBOOK_RE,
        GENERIC_PLATFORM_RE,
        URL_RE,
    ]:
        m = pat.search(text)
        if m:
            raw = m.group(0).strip().rstrip(").,،؛؟\n\r\t")
            return raw if raw.startswith("http") else "https://" + raw
    return text.strip()


def detect_platform(text: str) -> tuple[str, str] | None:
    if is_youtube(text):
        return "youtube_audio", "يوتيوب"
    if is_tiktok(text):
        return "tiktok", "تيك توك"
    if is_instagram(text):
        return "instagram", "انستغرام"
    if is_twitter(text):
        return "twitter", "تويتر/X"
    if is_facebook(text):
        return "facebook", "فيسبوك"
    if is_generic_supported(text):
        return "other", "منصة مدعومة"
    return None

def fmt_size(path: str) -> str:
    return format_file_size(os.path.getsize(path))


async def run_ytdlp(args: list, timeout: int = 300) -> tuple[bool, str, str]:
    p = None
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(p.communicate(), timeout=timeout)
        return (
            p.returncode == 0,
            out.decode("utf-8", errors="ignore"),
            err.decode("utf-8", errors="ignore"),
        )
    except asyncio.TimeoutError:
        if p is not None:
            try:
                p.kill()
                await p.wait()
            except Exception:
                pass
        return False, "", "انتهت مهلة التحميل"
    except Exception as e:
        return False, "", str(e)


# ── yt-dlp Python API (أسرع من subprocess) ───────────────────

_YTDLP_COMMON_OPTS = {
    "quiet":          True,
    "no_warnings":    True,
    "noplaylist":     True,
    "socket_timeout": 15,
    "retries":        2,
    "http_headers":   YTDLP_HEADERS,
    # Android client أسرع وأقل تقييداً من Web
    "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
}

# خيارات التحميل المشتركة
_YTDLP_AUDIO_OPTS = {
    **_YTDLP_COMMON_OPTS,
    # نفضّل m4a الجاهز حتى لا نحتاج تحويل ffmpeg عالي الاستهلاك للمعالج
    "format": "bestaudio[ext=m4a][abr<=96]/bestaudio[ext=m4a]/bestaudio[abr<=128]/bestaudio/best",
    "concurrent_fragment_downloads": 1,
    "buffersize": 1024 * 16,
}

_YTDLP_MEDIA_OPTS = {
    **_YTDLP_COMMON_OPTS,
    # نختار ملفاً جاهزاً واحداً يحتوي صوت + فيديو، ونمنع الدمج/التحويل الثقيل
    "format": (
        "best[ext=mp4][vcodec!=none][acodec!=none][filesize<=48M]/"
        "best[ext=mp4][vcodec!=none][acodec!=none][filesize_approx<=48M]/"
        "best[ext=mp4][vcodec!=none][acodec!=none]/"
        "best[vcodec!=none][acodec!=none]/best"
    ),
    "max_filesize": TELEGRAM_MAX_SIZE,
    "playlistend": MAX_CHUNK,
    "concurrent_fragment_downloads": 1,
    "buffersize": 1024 * 16,
}


def _ytdlp_one_step(query_or_url: str, out_tmpl: str) -> str:
    """
    بحث + تحميل في جلسة واحدة (أسرع من خطوتين منفصلتين).
    يعيد عنوان الأغنية أو string فارغ عند الفشل.
    """
    info_holder = {}

    class _Logger:
        def debug(self, msg):   pass
        def warning(self, msg): pass
        def error(self, msg):   pass

    opts = {
        **_YTDLP_AUDIO_OPTS,
        "outtmpl":  out_tmpl,
        "logger":   _Logger(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(query_or_url, download=True)
        if info:
            entry = info.get("entries", [info])[0] if "entries" in info else info
            info_holder["title"] = entry.get("title", "")
    return info_holder.get("title", "")


def _ytdlp_media_download(url: str, out_tmpl: str) -> str:
    info_holder = {}

    class _Logger:
        def debug(self, msg):   pass
        def warning(self, msg): pass
        def error(self, msg):   pass

    opts = {
        **_YTDLP_MEDIA_OPTS,
        "outtmpl": out_tmpl,
        "logger": _Logger(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info:
            entry = info.get("entries", [info])[0] if "entries" in info else info
            if entry:
                info_holder["title"] = entry.get("title", "")
    return info_holder.get("title", "")


def _find_audio_file(tmpdir: str) -> str | None:
    # نبحث أولاً عن ملفات صوت خالصة (m4a/mp3/opus/…)
    # ثم نقبل mp4 احتياطياً لأن YouTube يُنزّل أحياناً صيغة 18 (mp4 مع صوت)
    _SEARCH_EXTS = AUDIO_EXTS + (".mp4",)
    files = [
        f for f in os.listdir(tmpdir)
        if f.lower().endswith(_SEARCH_EXTS) and not f.endswith(".part")
    ]
    if not files:
        return None
    # نُفضّل الصوت الخالص على mp4 إذا وُجد
    pure_audio = [f for f in files if not f.lower().endswith(".mp4")]
    chosen = pure_audio if pure_audio else files
    chosen.sort(key=lambda name: os.path.getsize(os.path.join(tmpdir, name)), reverse=True)
    return os.path.join(tmpdir, chosen[0])


def _find_media_files(tmpdir: str) -> list[str]:
    files: list[str] = []
    for root, _, names in os.walk(tmpdir):
        for name in names:
            lower = name.lower()
            if lower.endswith(".part") or lower.endswith(".ytdl"):
                continue
            if lower.endswith(MEDIA_EXTS):
                files.append(os.path.join(root, name))
    files.sort(key=lambda path: os.path.getsize(path), reverse=True)
    return files[:MAX_CHUNK]


async def send_youtube_audio_msg(msg: Message, status: Message, path: str, title: str):
    size = os.path.getsize(path)
    if size > TELEGRAM_MAX_SIZE:
        try:
            await status.edit_text(
                f"{E.CROSS} <b>الصوت كبير جداً للإرسال:</b> {format_file_size(size)}\n"
                "<blockquote>تم إيقاف الضغط والتحويل لتجنب تعطيل السيرفر.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    try:
        await status.edit_text(f"{E.BROADCAST} <b>جاري الإرسال...</b>", parse_mode="HTML")
    except Exception:
        pass
    await msg.answer_audio(
        FSInputFile(path),
        title=title[:64],
        caption=f"{E.MUSIC} <b>{title[:60]}</b>",
        parse_mode="HTML",
    )
    await status.delete()


async def send_downloaded_media(msg: Message, status: Message, files: list[str], title: str, label: str):
    valid_files = [
        path for path in files
        if os.path.exists(path) and os.path.getsize(path) > 0
    ]
    if not valid_files:
        try:
            await status.edit_text(
                f"{E.CROSS} <b>لم أجد ملفاً قابلاً للإرسال</b>\n"
                "<blockquote>قد يكون المحتوى خاصاً أو محذوفاً أو غير مدعوم.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    oversize = [
        path for path in valid_files
        if os.path.getsize(path) > TELEGRAM_MAX_SIZE
    ]
    valid_files = [
        path for path in valid_files
        if os.path.getsize(path) <= TELEGRAM_MAX_SIZE
    ]

    if not valid_files:
        biggest = os.path.getsize(oversize[0]) if oversize else 0
        try:
            await status.edit_text(
                f"{E.CROSS} <b>الملف كبير جداً للإرسال:</b> {format_file_size(biggest)}\n"
                "<blockquote>تم إيقاف الضغط والتحويل لحماية السيرفر من ارتفاع المعالج.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    try:
        await status.edit_text(f"{E.BROADCAST} <b>جاري الإرسال...</b>", parse_mode="HTML")
    except Exception:
        pass
    caption = f"{E.DOWN_ARROW} <b>{label}</b>"
    if title:
        caption += f"\n<blockquote>{title[:120]}</blockquote>"

    sent = 0
    for path in valid_files:
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext in IMAGE_EXTS:
                await msg.answer_photo(
                    FSInputFile(path),
                    caption=caption if sent == 0 else None,
                    parse_mode="HTML",
                )
            elif ext in AUDIO_EXTS:
                await msg.answer_audio(
                    FSInputFile(path),
                    title=(title or os.path.splitext(os.path.basename(path))[0])[:64],
                    caption=caption if sent == 0 else None,
                    parse_mode="HTML",
                )
            elif ext in (".mp4", ".m4v", ".mov"):
                await msg.answer_video(
                    FSInputFile(path),
                    caption=caption if sent == 0 else None,
                    parse_mode="HTML",
                    supports_streaming=True,
                )
            else:
                await msg.answer_document(
                    FSInputFile(path),
                    caption=caption if sent == 0 else None,
                    parse_mode="HTML",
                )
            sent += 1
        except Exception as e:
            logger.warning(f"send_downloaded_media: {e}")

    if sent == 0:
        try:
            await status.edit_text(f"{E.CROSS} <b>فشل إرسال الملف</b>", parse_mode="HTML")
        except Exception:
            pass
        return

    await status.delete()
    if oversize:
        await msg.answer(
            f"{E.WARNING} <b>تم تخطي {len(oversize)} ملف كبير لحماية السيرفر.</b>",
            parse_mode="HTML",
        )


async def download_bytes(session: aiohttp.ClientSession, url: str, max_size: int = 80 * 1024 * 1024) -> bytes | None:
    """تحميل البايتات من URL مع معالجة كاملة للأخطاء والاستجابات الجزئية."""
    try:
        async with session.get(
            url,
            headers=YTDLP_HEADERS,
            timeout=aiohttp.ClientTimeout(total=90, sock_read=60),
        ) as r:
            if r.status != 200:
                logger.warning(f"download_bytes: HTTP {r.status} من {url[:80]}")
                return None
            # فحص الحجم مسبقاً
            content_length = r.headers.get("Content-Length")
            if content_length and int(content_length) > max_size:
                logger.warning(f"download_bytes: الملف أكبر من {max_size // (1024*1024)}MB — تخطّي")
                return None
            try:
                return await r.read()
            except aiohttp.ClientPayloadError as cpe:
                # استجابة جزئية — نحاول قراءة ما وصل
                logger.warning(f"download_bytes: استجابة ناقصة من {url[:80]}: {cpe}")
                return None
    except asyncio.TimeoutError:
        logger.warning(f"download_bytes: انتهى الوقت للرابط {url[:80]}")
        return None
    except Exception as e:
        logger.warning(f"download_bytes: {e}")
    return None


def compress_and_save_image(src: str, tmpdir: str) -> str:
    try:
        if os.path.getsize(src) <= TELEGRAM_MAX_SIZE:
            return src
        with open(src, "rb") as f:
            raw = f.read()
        comp = compress_image(raw)
        if not comp:
            return src
        dst = os.path.join(tmpdir, f"_ci_{os.path.basename(src)}.jpg")
        with open(dst, "wb") as f:
            f.write(comp)
        return dst
    except Exception as e:
        logger.warning(f"compress_image: {e}")
        return src


async def send_audio_msg(msg: Message, path: str, tmpdir: str, title: str = "الصوت"):
    try:
        if os.path.getsize(path) > TELEGRAM_MAX_SIZE:
            await msg.answer(
                f"{E.CROSS} <b>الصوت كبير جداً للإرسال:</b> {fmt_size(path)}\n"
                "<blockquote>تم إيقاف الضغط والتحويل لحماية السيرفر.</blockquote>",
                parse_mode="HTML",
            )
            return
        caption = f"{E.MUSIC} <b>الصوت</b>"
        await msg.answer_audio(
            FSInputFile(path),
            title=title[:64],
            caption=caption,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"send_audio_msg: {e}")


# ── تيك توك عبر tikwm API ────────────────────────────────────

async def tikwm_info(url: str) -> dict | None:
    """يجيب بيانات تيك توك من tikwm — يدعم فيديو وسلايدشو"""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                TIKWM_API,
                data={"url": url, "hd": "1"},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as r:
                j = await r.json(content_type=None)
                if j.get("code") == 0 and j.get("data"):
                    return j["data"]
    except Exception as e:
        logger.warning(f"tikwm_info: {e}")
    return None


async def handle_tiktok(msg: Message, url: str, status: Message):
    """النقطة الرئيسية لكل روابط تيك توك"""
    with tempfile.TemporaryDirectory() as tmp:
        # ── جلب المعلومات ──
        try:
            await status.edit_text(
                "🔍 <b>جاري قراءة الرابط...</b>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        info = await tikwm_info(url)

        if not info:
            try:
                await status.edit_text(
                    f"{E.CROSS} <b>فشل قراءة الرابط</b>\n"
                    "<blockquote>قد يكون المحتوى خاصاً أو محذوفاً</blockquote>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            return

        title    = (info.get("title") or "")[:60]
        images   = info.get("images") or []
        play_url = (
            info.get("hdplay") or
            info.get("play") or
            info.get("wmplay") or
            ""
        )
        music_info = info.get("music_info") or {}
        music_url  = (
            info.get("music") or
            music_info.get("play") or
            music_info.get("url") or
            ""
        )

        # ── سلايدشو (ألبوم صور) ──
        if images and not dl_cfg.is_allowed("tiktok_album"):
            try:
                await status.edit_text(
                    "⛔ <b>ألبوم تيك توك معطّل حالياً</b>", parse_mode="HTML"
                )
            except Exception:
                pass
            return

        if images:
            try:
                await status.edit_text(
                    f"{E.DOWN_ARROW} <b>جاري تحميل {len(images)} صورة...</b>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            img_paths = []
            async with aiohttp.ClientSession() as s:
                for i, iurl in enumerate(images):
                    data = await download_bytes(s, iurl)
                    if data:
                        p = os.path.join(tmp, f"img_{i:04d}.jpg")
                        with open(p, "wb") as _f: _f.write(data)
                        img_paths.append(p)

            if not img_paths:
                try:
                    await status.edit_text(f"{E.CROSS} <b>فشل تحميل الصور</b>", parse_mode="HTML")
                except Exception:
                    pass
                return

            # إرسال الألبوم
            try:
                await status.edit_text(
                    f"{E.BROADCAST} <b>جاري إرسال {len(img_paths)} صورة...</b>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            chunks = [img_paths[i:i+MAX_CHUNK] for i in range(0, len(img_paths), MAX_CHUNK)]
            for idx, chunk in enumerate(chunks, 1):
                media = []
                for ci, fpath in enumerate(chunk):
                    fpath = compress_and_save_image(fpath, tmp)
                    cap = None
                    if ci == 0:
                        cap = (
                            f"{E.PHOTO} <b>{title}</b>" if title else f"{E.PHOTO} <b>ألبوم تيك توك</b>"
                        ) + (f"\n({idx}/{len(chunks)})" if len(chunks) > 1 else "")
                    media.append(InputMediaPhoto(
                        media=FSInputFile(fpath),
                        caption=cap,
                        parse_mode="HTML",
                    ))
                # إرسال مع retry تلقائي عند Flood Control
                for attempt in range(4):
                    try:
                        await msg.answer_media_group(media=media)
                        break
                    except TelegramRetryAfter as e:
                        wait_sec = e.retry_after + 1
                        logger.warning(f"Flood control: ننتظر {wait_sec}s قبل إرسال المجموعة {idx}")
                        await asyncio.sleep(wait_sec)
                    except Exception as e:
                        logger.warning(f"send media group {idx}: {e}")
                        break
                # تأخير بين المجموعات لتجنب الـ flood
                if idx < len(chunks):
                    await asyncio.sleep(1.5)
            await status.delete()

            # إرسال الصوت إن وُجد
            if music_url:
                try:
                    tiktok_headers = {
                        **YTDLP_HEADERS,
                        "Referer": "https://www.tiktok.com/",
                        "Accept": "audio/mpeg,audio/*;q=0.9,*/*;q=0.8",
                    }
                    async with aiohttp.ClientSession(headers=tiktok_headers) as s:
                        async with s.get(
                            music_url,
                            timeout=aiohttp.ClientTimeout(total=60),
                            allow_redirects=True,
                        ) as r:
                            if r.status == 200:
                                mdata = await r.read()
                                if mdata and len(mdata) > 1024:
                                    mp = os.path.join(tmp, "_music.mp3")
                                    with open(mp, "wb") as _f: _f.write(mdata)
                                    await send_audio_msg(msg, mp, tmp, title or "صوت الألبوم")
                except Exception as _e:
                    logger.debug(f"tiktok slideshow music failed: {_e}")
            return

        # ── فيديو عادي ──
        if not play_url:
            try:
                await status.edit_text(f"{E.CROSS} <b>لا يوجد محتوى قابل للتحميل</b>", parse_mode="HTML")
            except Exception:
                pass
            return

        try:
            await status.edit_text(f"{E.DOWN_ARROW} <b>جاري تحميل الفيديو...</b>", parse_mode="HTML")
        except Exception:
            pass
        async with aiohttp.ClientSession() as s:
            vdata = await download_bytes(s, play_url)

        if not vdata:
            try:
                await status.edit_text(f"{E.CROSS} <b>فشل تحميل الفيديو</b>", parse_mode="HTML")
            except Exception:
                pass
            return

        vpath = os.path.join(tmp, "video.mp4")
        with open(vpath, "wb") as _f:
            _f.write(vdata)
        size  = os.path.getsize(vpath)

        if size > TELEGRAM_MAX_SIZE:
            try:
                await status.edit_text(
                    f"{E.CROSS} <b>الفيديو كبير جداً للإرسال:</b> {format_file_size(size)}\n"
                    "<blockquote>تم إيقاف ضغط الفيديو لحماية السيرفر من ارتفاع المعالج.</blockquote>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            return

        cap = f"{E.CLAPPER} <b>" + (title or "فيديو تيك توك") + "</b>"
        try:
            await status.edit_text(f"{E.BROADCAST} <b>جاري الإرسال...</b>", parse_mode="HTML")
        except Exception:
            pass
        await msg.answer_video(
            FSInputFile(vpath),
            caption=cap,
            parse_mode="HTML",
            supports_streaming=True,
        )
        await status.delete()

        # إرسال الصوت منفصلاً
        if music_url:
            try:
                tiktok_headers = {
                    **YTDLP_HEADERS,
                    "Referer": "https://www.tiktok.com/",
                    "Accept": "audio/mpeg,audio/*;q=0.9,*/*;q=0.8",
                }
                async with aiohttp.ClientSession(headers=tiktok_headers) as s:
                    async with s.get(
                        music_url,
                        timeout=aiohttp.ClientTimeout(total=60),
                        allow_redirects=True,
                    ) as r:
                        if r.status == 200:
                            md = await r.read()
                            if md and len(md) > 1024:
                                apath = os.path.join(tmp, "_music.mp3")
                                with open(apath, "wb") as _f: _f.write(md)
                                await send_audio_msg(msg, apath, tmp, title or "صوت الفيديو")
            except Exception as _e:
                logger.debug(f"tiktok music download failed: {_e}")


# ── يوتيوب صوت فقط ──────────────────────────────────────────

async def handle_youtube_audio(msg: Message, url: str, status: Message, title: str = ""):
    try:
        await status.edit_text(f"{E.DOWN_ARROW} <b>جاري التحميل...</b>", parse_mode="HTML")
        with tempfile.TemporaryDirectory() as tmp:
            out_tmpl = os.path.join(tmp, "%(title).60s.%(ext)s")

            fetched_title = await asyncio.to_thread(_ytdlp_one_step, url, out_tmpl)

            src = _find_audio_file(tmp)
            if not src:
                await status.edit_text(f"{E.CROSS} <b>فشل تحميل الصوت</b>", parse_mode="HTML")
                return

            name = title or fetched_title or os.path.splitext(os.path.basename(src))[0]
            await send_youtube_audio_msg(msg, status, src, name)

    except Exception as e:
        logger.error(f"yt_audio: {e}")
        try:
            await status.edit_text(
                f"{E.CROSS} <b>تعذر تحميل الصوت</b>\n"
                "<blockquote>قد يكون الرابط خاصاً، محذوفاً، يحتاج تسجيل دخول، أو حجمه غير مناسب.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass


# ── تحميل عام للمنصات المدعومة عبر yt-dlp بدون تحويل ───────────

async def handle_generic_media(msg: Message, url: str, status: Message, label: str):
    try:
        await status.edit_text(
            f"{E.DOWN_ARROW} <b>جاري تحميل محتوى {label}...</b>\n"
            "<blockquote>بدون تحويل أو ضغط ثقيل لحماية السيرفر.</blockquote>",
            parse_mode="HTML",
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_tmpl = os.path.join(tmp, "%(title).60s_%(id)s.%(ext)s")
            title = await asyncio.to_thread(_ytdlp_media_download, url, out_tmpl)
            files = _find_media_files(tmp)
            await send_downloaded_media(msg, status, files, title, label)
    except yt_dlp.utils.DownloadError as e:
        logger.warning(f"generic_download: {e}")
        await status.edit_text(
            f"{E.CROSS} <b>فشل تحميل الرابط</b>\n"
            "<blockquote>قد يكون المحتوى خاصاً، يحتاج تسجيل دخول، أو حجمه أكبر من حد تيليجرام.</blockquote>",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"generic_download: {e}")
        try:
            await status.edit_text(
                f"{E.CROSS} <b>تعذر تحميل الرابط</b>\n"
                "<blockquote>قد يكون المحتوى خاصاً، محذوفاً، يحتاج تسجيل دخول، أو أكبر من 50MB.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass


async def handle_universal_social_media(msg: Message, url: str, status: Message):
    result = None
    try:
        label = UniversalSocialDownloader.detect_platform(url)
        await status.edit_text(
            f"{E.DOWN_ARROW} <b>جاري تحميل فيديو من {label}...</b>\n"
            "<blockquote>سيتم اختيار أفضل جودة أقل من 50MB تلقائياً.</blockquote>",
            parse_mode="HTML",
        )
        result = await _universal_downloader.download(url)
        await send_downloaded_media(msg, status, result.files, result.title, result.platform)
    except DownloaderError as e:
        await status.edit_text(
            f"{E.CROSS} <b>تعذر تحميل الفيديو</b>\n"
            f"<blockquote>{e.user_message}</blockquote>",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.exception("universal handler failed")
        try:
            await status.edit_text(
                f"{E.CROSS} <b>حدث خطأ غير متوقع أثناء التحميل</b>\n"
                "<blockquote>حاول لاحقاً أو جرّب رابطاً آخر.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass
    finally:
        if result:
            result.cleanup()


# ── بحث يوتيوب ──────────────────────────────────────────────

async def search_youtube_audio(msg: Message, query: str):
    status = await msg.answer(
        f"{E.SEARCH} <b>جاري البحث والتحميل...</b>\n<blockquote>{query}</blockquote>",
        parse_mode="HTML",
    )
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out_tmpl = os.path.join(tmp, "%(title).60s.%(ext)s")

            # بحث + تحميل في خطوة واحدة
            title = await asyncio.to_thread(
                _ytdlp_one_step,
                f"ytsearch1:{query}",
                out_tmpl,
            )

            src = _find_audio_file(tmp)
            if not src:
                await status.edit_text(
                    f"{E.CROSS} <b>لا توجد نتائج لـ:</b>\n<blockquote>{query}</blockquote>",
                    parse_mode="HTML",
                )
                return

            name = title or os.path.splitext(os.path.basename(src))[0]
            await send_youtube_audio_msg(msg, status, src, name)

    except Exception as e:
        logger.error(f"search: {e}")
        try:
            await status.edit_text(
                f"{E.CROSS} <b>تعذر تحميل نتيجة البحث</b>\n"
                "<blockquote>جرّب كلمات مختلفة أو رابط يوتيوب مباشر.</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass


# ── فلاتر مخصصة للتحميل فقط ──────────────────────────────────

def _is_download_text(text: str | None) -> bool:
    """يعيد True إذا كان النص بحث يوتيوب أو رابط منصة مدعومة"""
    if not text:
        return False
    text = text.strip()
    return bool(SEARCH_RE.match(text)) or UniversalSocialDownloader.extract_url(text) is not None


# ── Handlers ─────────────────────────────────────────────────

@router.message(
    F.text.func(_is_download_text),
    ~StateFilter(
        ConfessionStates.waiting_for_confession,
        ConfessionStates.preview_confession,
    ),
)
async def on_text(msg: Message):
    text = (msg.text or "").strip()
    if _already_seen(msg.message_id):
        return

    _BLOCKED = (
        "⛔ <b>خدمة التحميل معطّلة حالياً</b>\n"
        "<blockquote>تواصل مع المالك لمزيد من المعلومات</blockquote>"
    )
    # في المجموعات: لا نُظهر إشعار التعطيل (يبقى صامتاً) — يظهر فقط في خاص البوت
    is_private = msg.chat.type == "private"

    # بحث يوتيوب
    m = SEARCH_RE.match(text)
    if m:
        query = m.group(1).strip()
        if query:
            if not dl_cfg.is_allowed("youtube_audio"):
                if is_private:
                    await msg.answer(_BLOCKED, parse_mode="HTML")
                return
            if not await _enter_youtube_queue(msg):
                return
            try:
                await search_youtube_audio(msg, query)
            finally:
                await _leave_youtube_queue()
        return

    url = UniversalSocialDownloader.extract_url(text)
    if url:
        platform_key = UniversalSocialDownloader.platform_key(url)
        label = UniversalSocialDownloader.detect_platform(url)
        if not dl_cfg.is_allowed(platform_key):
            if is_private:
                await msg.answer(_BLOCKED, parse_mode="HTML")
            return
        if not await _enter_youtube_queue(msg, label):
            return
        try:
            status = await msg.answer(f"{E.CLOCK} <b>جاري المعالجة...</b>", parse_mode="HTML")
        except TelegramBadRequest as e:
            if "TOPIC_ID_REQUIRED" in str(e):
                await _leave_youtube_queue()
                return
            raise
        try:
            # تيك توك يعالَج بدالة خاصة ترسل الصوت مع الفيديو
            if platform_key == "tiktok":
                await handle_tiktok(msg, url, status)
            else:
                await handle_universal_social_media(msg, url, status)
        finally:
            await _leave_youtube_queue()
        return


def register_download_handlers(dp, bot):
    dp.include_router(router)
