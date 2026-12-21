"""المحمّل الموحد لجميع المنصات (يوتيوب، تيك توك، انستغرام، فيسبوك، …).

الكلاس الأساسي UniversalSocialDownloader يستعمل yt-dlp مع fallback يدوي
لكل منصة عند الحاجة.
"""

import asyncio
import html
import logging
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import ClassVar

import yt_dlp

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
from SCR.services.download.types import _SilentYtdlpLogger, DownloadedMedia


logger = logging.getLogger(__name__)




class UniversalSocialDownloader:
    URL_RE: ClassVar[re.Pattern[str]] = SUPPORTED_PLATFORM_RE

    @classmethod
    def extract_url(cls, text: str) -> str | None:
        match = cls.URL_RE.search(text or "")
        if not match:
            return None
        url = match.group("url").strip().rstrip(").,،؛؟\n\r\t")
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        url = cls.normalize_url(url)
        return url

    @classmethod
    def normalize_url(cls, url: str) -> str:
        parsed = urllib.parse.urlsplit(url)
        scheme = parsed.scheme or "https"
        netloc = parsed.netloc.lower()
        path = parsed.path
        query = ""

        params = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        if "youtu.be" in netloc:
            query = ""
        elif "youtube.com" in netloc or "music.youtube.com" in netloc:
            if path == "/watch" and params.get("v"):
                query = urllib.parse.urlencode({"v": params["v"][0]})
            else:
                query = ""
        elif "facebook.com" in netloc:
            keep: dict[str, str] = {}
            for key in ("v", "story_fbid", "id"):
                if params.get(key):
                    keep[key] = params[key][0]
            query = urllib.parse.urlencode(keep)
        elif "reddit.com" in netloc and path.startswith("/r/"):
            query = ""

        cleaned = urllib.parse.urlunsplit((scheme, netloc, path, query, ""))
        if "instagram.com/reels/" in cleaned:
            cleaned = cleaned.replace("instagram.com/reels/", "instagram.com/reel/")
        return cleaned

    @classmethod
    def detect_platform(cls, url: str) -> str:
        host = url.lower()
        if "youtu" in host:
            return "يوتيوب"
        if "tiktok" in host:
            return "تيك توك"
        if "instagram" in host or "instagr.am" in host:
            return "انستغرام"
        if "twitter" in host or "x.com" in host:
            return "تويتر/X"
        if "facebook" in host or "fb.watch" in host or "fb.me" in host:
            return "فيسبوك"
        if "reddit" in host or "redd.it" in host:
            return "ريديت"
        if "soundcloud" in host:
            return "ساوند كلاود"
        if "pinterest" in host or "pin.it" in host:
            return "بنترست"
        if "snapchat" in host:
            return "سناب شات"
        if "vimeo" in host:
            return "فيميو"
        if "dailymotion" in host:
            return "ديلي موشن"
        if "twitch" in host:
            return "تويتش"
        if "bilibili" in host:
            return "بيليبيلي"
        if "tumblr" in host:
            return "تمبلر"
        if "threads" in host:
            return "ثريدز"
        if "likee" in host:
            return "لايكي"
        if "kwai" in host:
            return "كواي"
        if "linkedin" in host:
            return "لينكدإن"
        return "منصة اجتماعية"

    @classmethod
    def platform_key(cls, url: str) -> str:
        host = url.lower()
        if "youtu" in host:
            return "youtube_video"
        if "tiktok" in host:
            return "tiktok"
        if "instagram" in host or "instagr.am" in host:
            return "instagram"
        if "twitter" in host or "x.com" in host:
            return "twitter"
        if "facebook" in host or "fb.watch" in host or "fb.me" in host:
            return "facebook"
        if "reddit" in host or "redd.it" in host:
            return "reddit"
        return "other"

    def __init__(self, timeout: int = 180) -> None:
        self.timeout = timeout

    async def download(self, url: str) -> DownloadedMedia:
        temp_dir = tempfile.mkdtemp(prefix="social_dl_")
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._download_sync, url, temp_dir),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise PrivateOrBrokenLink("download timeout") from exc
        except DownloaderError:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
        except yt_dlp.utils.DownloadError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            msg = str(exc).lower()
            if "instagram" in msg and any(token in msg for token in ("login", "rate-limit", "requested content is not available")):
                raise InstagramLoginRequired(str(exc)) from exc
            if "larger than max-filesize" in msg or "file is larger than max-filesize" in msg:
                raise FileTooLarge(str(exc)) from exc
            if any(token in msg for token in ("private", "login", "sign in", "cookies", "rate-limit", "rate limit", "captcha", "blocked")):
                raise PlatformBlocked(str(exc)) from exc
            if any(token in msg for token in ("unavailable", "not available", "404", "403", "unsupported url", "no video")):
                raise PrivateOrBrokenLink(str(exc)) from exc
            raise PrivateOrBrokenLink(str(exc)) from exc
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            logger.exception("universal downloader failed")
            raise PrivateOrBrokenLink(str(exc)) from exc

    def _download_sync(self, url: str, temp_dir: str) -> DownloadedMedia:
        url = self.normalize_url(url)
        outtmpl = os.path.join(temp_dir, "%(extractor)s_%(id)s_%(title).80s.%(ext)s")
        is_instagram = self.platform_key(url) == "instagram"
        is_tiktok = self.platform_key(url) == "tiktok"
        is_reddit = self.platform_key(url) == "reddit"
        is_facebook = self.platform_key(url) == "facebook"
        is_pinterest = "pinterest" in url.lower() or "pin.it" in url.lower()

        # Facebook share URLs — resolve the redirect URL before downloading
        if is_facebook and "/share/" in url:
            resolved = self._resolve_facebook_share_url(url)
            if resolved and resolved != url:
                url = resolved
        # For photo posts (/share/p/ or /photo) skip yt-dlp and go straight to scraper
        _is_fb_photo = is_facebook and (
            "/photo" in url or
            "/share/p/" in url
        )

        opts = {
            "quiet": True,
            "no_warnings": True,
            "logger": _SilentYtdlpLogger(),
            "noplaylist": not is_instagram,
            "playlistend": 10 if is_instagram else 1,
            "outtmpl": outtmpl,
            "format": (
                "best[vcodec!=none][acodec!=none][ext=mp4][filesize<49M]/"
                "best[vcodec!=none][acodec!=none][filesize<49M]/"
                "best[vcodec!=none][acodec!=none][ext=mp4][filesize_approx<49M]/"
                "best[vcodec!=none][acodec!=none][filesize_approx<49M]/"
                "worst[vcodec!=none][acodec!=none][ext=mp4]/"
                "worst[vcodec!=none][acodec!=none]/best[ext=mp4]/best"
            ),
            "format_sort": ["ext:mp4:m4v:webm", "res:720", "+size"],
            "max_filesize": SAFE_DOWNLOAD_LIMIT,
            "socket_timeout": 20,
            "retries": 3,
            "fragment_retries": 3,
            "concurrent_fragment_downloads": 1,
            "buffersize": 16 * 1024,
            "http_headers": YTDLP_HEADERS,
            "extractor_args": {
                "youtube": {"player_client": ["android", "web"]},
                "reddit": {"comments": ["0"]},
            },
        }
        proxy = os.getenv("DOWNLOADER_PROXY", "").strip()
        if proxy.startswith(("http://", "https://", "socks4://", "socks5://")):
            opts["proxy"] = proxy

        # إذا وُجد ملف cookies للفيسبوك استخدمه
        fb_cookies = os.path.join(os.path.dirname(__file__), "..", "cookies", "facebook.txt")
        fb_cookies = os.path.normpath(fb_cookies)
        if is_facebook and os.path.isfile(fb_cookies):
            opts["cookiefile"] = fb_cookies

        # منشورات صور فيسبوك: تخطي yt-dlp مباشرة للـ scraper
        # (yt-dlp لا يدعم صور /share/p/ بدون تسجيل دخول)
        if _is_fb_photo and not os.path.isfile(fb_cookies):
            fallback = self._download_facebook_share_fallback(url, temp_dir)
            if fallback:
                return fallback
            raise FacebookLoginRequired()

        # إذا توفر ملف cookies، اسمح لـ yt-dlp يحاول حتى لصور فيسبوك
        if _is_fb_photo and os.path.isfile(fb_cookies):
            pass  # يمضي لـ yt-dlp بالـ cookies

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as exc:
            if is_tiktok:
                fallback = self._download_tiktok_public_fallback(url, temp_dir)
                if fallback:
                    return fallback
            if is_instagram:
                fallback = self._download_instagram_public_fallback(url, temp_dir)
                if fallback:
                    return fallback
            if is_reddit:
                fallback = self._download_reddit_json_fallback(url, temp_dir)
                if fallback:
                    return fallback
            if is_facebook:
                fallback = self._download_facebook_share_fallback(url, temp_dir)
                if fallback:
                    return fallback
                if _is_fb_photo:
                    raise FacebookLoginRequired()
            if is_pinterest:
                fallback = self._download_pinterest_fallback(url, temp_dir)
                if fallback:
                    return fallback
            fallback = self._download_public_page_fallback(url, temp_dir)
            if fallback:
                return fallback
            raise exc

        if not info:
            if is_reddit:
                fallback = self._download_reddit_json_fallback(url, temp_dir)
                if fallback:
                    return fallback
            raise NoMediaFound()

        title = self._title_from_info(info)
        files = self._collect_media_files(temp_dir)
        if not files:
            if is_reddit:
                fallback = self._download_reddit_json_fallback(url, temp_dir)
                if fallback:
                    return fallback
            if is_facebook:
                fallback = self._download_facebook_share_fallback(url, temp_dir)
                if fallback:
                    return fallback
            raise NoMediaFound()

        too_large = [path for path in files if os.path.getsize(path) >= TELEGRAM_BOT_LIMIT]
        files = [path for path in files if os.path.getsize(path) < TELEGRAM_BOT_LIMIT]
        if not files and too_large:
            raise FileTooLarge()
        if not files:
            if is_instagram:
                fallback = self._download_instagram_public_fallback(url, temp_dir)
                if fallback:
                    return fallback
            if is_pinterest:
                fallback = self._download_pinterest_fallback(url, temp_dir)
                if fallback:
                    return fallback
            raise NoMediaFound()

        return DownloadedMedia(
            title=title,
            source_url=url,
            platform=self.detect_platform(url),
            temp_dir=temp_dir,
            files=files,
        )

    def _download_reddit_json_fallback(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        """يستخدم Reddit JSON API لاستخراج رابط الفيديو مباشرة دون الحاجة لتسجيل دخول"""
        import json
        try:
            clean_url = url.split("?")[0].rstrip("/")
            json_url = clean_url + ".json"
            headers = {
                **YTDLP_HEADERS,
                "Accept": "application/json",
                "Referer": "https://www.reddit.com/",
            }
            req = urllib.request.Request(json_url, headers=headers)
            opener = self._url_opener()
            with opener.open(req, timeout=25) as response:
                raw = response.read(4 * 1024 * 1024)
            data = json.loads(raw.decode("utf-8", errors="ignore"))

            post_data: dict = {}
            if isinstance(data, list) and data:
                children = data[0].get("data", {}).get("children", [])
                if children:
                    post_data = children[0].get("data", {})

            if not post_data:
                return None

            title = post_data.get("title", "ريديت")

            # جرب reddit_video من media و secure_media
            video_url: str = ""
            for key in ("media", "secure_media"):
                rv = post_data.get(key) or {}
                reddit_video = rv.get("reddit_video") or {}
                video_url = (
                    reddit_video.get("fallback_url")
                    or reddit_video.get("hls_url")
                    or ""
                )
                if video_url:
                    break

            # جرب CrossPost
            if not video_url:
                xposts = post_data.get("crosspost_parent_list") or []
                for xp in xposts:
                    for key in ("media", "secure_media"):
                        rv = xp.get(key) or {}
                        reddit_video = rv.get("reddit_video") or {}
                        video_url = (
                            reddit_video.get("fallback_url")
                            or reddit_video.get("hls_url")
                            or ""
                        )
                        if video_url:
                            break
                    if video_url:
                        break

            # جرب الصور إن لم يوجد فيديو
            if not video_url:
                preview = post_data.get("preview") or {}
                images_list = preview.get("images") or []
                files: list[str] = []
                for idx, img in enumerate(images_list[:10]):
                    src = img.get("source") or {}
                    img_url = src.get("url", "").replace("&amp;", "&")
                    if img_url:
                        try:
                            path = self._download_direct_media(
                                img_url, temp_dir, f"reddit_image_{idx}",
                                referer="https://www.reddit.com/"
                            )
                            if path:
                                files.append(path)
                        except Exception:
                            continue
                if files:
                    return DownloadedMedia(
                        title=title,
                        source_url=url,
                        platform="ريديت",
                        temp_dir=temp_dir,
                        files=files,
                    )
                return None

            # إزالة DASH_audio من fallback_url إن وجد
            video_url = video_url.split("?")[0]
            path = self._download_direct_media(
                video_url, temp_dir, "reddit_video",
                referer="https://www.reddit.com/"
            )
            if not path:
                return None

            return DownloadedMedia(
                title=title,
                source_url=url,
                platform="ريديت",
                temp_dir=temp_dir,
                files=[path],
            )
        except Exception as exc:
            logger.debug("reddit json fallback failed: %s", exc)
            return None

    def _resolve_facebook_share_url(self, url: str) -> str:
        """يتبع redirect لروابط Facebook /share/ عبر GET ويعيد الرابط الفعلي"""
        try:
            mobile_ua = (
                "Mozilla/5.0 (Linux; Android 12; Pixel 6) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Mobile Safari/537.36"
            )
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": mobile_ua,
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            opener = urllib.request.build_opener(
                urllib.request.HTTPRedirectHandler()
            )
            with opener.open(req, timeout=15) as resp:
                final_url = resp.geturl()
                if final_url and final_url != url:
                    return final_url
        except Exception as exc:
            logger.debug("resolve facebook share url failed: %s", exc)
        return url

    def _download_facebook_share_fallback(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        """فولباك Facebook: يجرب scraping عبر mobile Facebook لاستخراج الصور/الفيديو"""
        # أولاً: جرب استخراج الصورة/الفيديو عبر mobile Facebook
        result = self._scrape_facebook_mobile(url, temp_dir)
        if result:
            return result

        # ثانياً: جرب yt-dlp بخيارات بسيطة (للفيديو فقط)
        try:
            outtmpl = os.path.join(temp_dir, "fb_%(id)s.%(ext)s")
            opts = {
                "quiet": True,
                "no_warnings": True,
                "logger": _SilentYtdlpLogger(),
                "noplaylist": True,
                "outtmpl": outtmpl,
                "format": "best[ext=mp4]/best[vcodec!=none]/best",
                "max_filesize": SAFE_DOWNLOAD_LIMIT,
                "socket_timeout": 30,
                "retries": 2,
                "http_headers": {
                    **YTDLP_HEADERS,
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                },
            }
            proxy = os.getenv("DOWNLOADER_PROXY", "").strip()
            if proxy.startswith(("http://", "https://", "socks4://", "socks5://")):
                opts["proxy"] = proxy

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)

            if not info:
                return None
            files = self._collect_media_files(temp_dir)
            if not files:
                return None
            title = self._title_from_info(info)
            return DownloadedMedia(
                title=title,
                source_url=url,
                platform="فيسبوك",
                temp_dir=temp_dir,
                files=files,
            )
        except Exception as exc:
            logger.debug("facebook ytdlp fallback failed: %s", exc)
            return None

    def _scrape_facebook_mobile(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        """يجلب صفحة Facebook عبر نسخ مختلفة ويستخرج الصور/الفيديو"""
        try:
            desktop_ua = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
            mobile_ua = (
                "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Mobile Safari/537.36"
            )

            parsed = urllib.parse.urlsplit(url)

            def make_variant(netloc: str, ua: str) -> tuple[str, dict]:
                v_url = urllib.parse.urlunsplit((
                    parsed.scheme, netloc, parsed.path, parsed.query, "",
                ))
                return v_url, {
                    "User-Agent": ua,
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                    "Accept-Language": "ar,en-US;q=0.9",
                    "Referer": "https://www.facebook.com/",
                }

            variants = [
                make_variant("mbasic.facebook.com", mobile_ua),
                make_variant("m.facebook.com",     mobile_ua),
                make_variant("www.facebook.com",   desktop_ua),
            ]

            media_urls: list[str] = []
            _failed_variants: list[str] = []
            for try_url, headers in variants:
                try:
                    req = urllib.request.Request(try_url, headers=headers)
                    opener = self._url_opener()
                    with opener.open(req, timeout=25) as resp:
                        final_url = resp.geturl()
                        raw = resp.read(8 * 1024 * 1024)
                    html_text = raw.decode("utf-8", errors="ignore")
                    logger.debug(
                        "FB scrape | tried: %s → final: %s | html_len=%d",
                        try_url, final_url, len(html_text)
                    )
                    found = self._extract_facebook_media_urls(html_text)
                    logger.debug("FB scrape | found %d media URLs from %s", len(found), try_url)
                    if found:
                        media_urls = found
                        break
                except Exception as _e:
                    # نسجّل فشل كل variant على مستوى debug فقط
                    logger.debug("FB fetch variant failed for %s: %s", try_url, _e)
                    _failed_variants.append(f"{try_url}: {_e}")
                    continue

            if not media_urls:
                # نلخّص الفشل في تحذير واحد بدلاً من ثلاثة
                if _failed_variants:
                    logger.warning(
                        "FB scrape: فشلت جميع variants لـ %s — أول سبب: %s",
                        url[:80], _failed_variants[0]
                    )
                return None

            files: list[str] = []
            for idx, media_url in enumerate(media_urls[:10], 1):
                try:
                    path = self._download_direct_media(
                        media_url, temp_dir, f"fb_{idx}",
                        referer="https://www.facebook.com/"
                    )
                    if path:
                        files.append(path)
                except FileTooLarge:
                    continue
                except Exception as _e:
                    logger.warning("facebook media download failed: %s", _e)

            if not files:
                return None

            return DownloadedMedia(
                title="منشور فيسبوك",
                source_url=url,
                platform="فيسبوك",
                temp_dir=temp_dir,
                files=files,
            )
        except Exception as exc:
            logger.warning("facebook mobile scrape failed: %s", exc)
            return None

    @staticmethod
    def _extract_facebook_media_urls(html_text: str) -> list[str]:
        """يستخرج روابط الصور والفيديو من صفحة Facebook HTML"""
        import html as html_module
        text = html_module.unescape(html_text).replace("\\/", "/")
        patterns = [
            # og:video (أولوية للفيديو)
            r'property=["\']og:video(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:video(?::secure_url)?["\']',
            # Facebook video JSON
            r'"playable_url_quality_hd"\s*:\s*"([^"]+)"',
            r'"playable_url"\s*:\s*"([^"]+)"',
            r'"browser_native_hd_url"\s*:\s*"([^"]+)"',
            r'"browser_native_sd_url"\s*:\s*"([^"]+)"',
            # og:image
            r'property=["\']og:image(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:image(?::secure_url)?["\']',
            # صور فيسبوك CDN عالية الجودة
            r'"uri"\s*:\s*"(https://[^"]*scontent[^"]*\.(?:jpg|jpeg|png|webp)[^"]*)"',
            r'"uri"\s*:\s*"(https://[^"]*\.(?:jpg|jpeg|png|webp)[^"]*)"',
            r'"image"\s*:\s*\{[^}]*?"uri"\s*:\s*"(https://[^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"',
            # img src من صفحة mbasic
            r'<img[^>]+src=["\']( https://[^"\']*scontent[^"\']*\.(?:jpg|jpeg|png|webp)[^"\']*)["\']',
            r'<img[^>]+src=["\']( https://[^"\']*\.(?:jpg|jpeg|png|webp)[^"\']*)["\']',
            # data-store وdata-src
            r'data-store=["\'][^"\']*"src"\s*:\s*"([^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"',
            r'data-src=["\']( https://[^"\']+\.(?:jpg|jpeg|png|webp)[^"\']*)["\']',
        ]
        urls: list[str] = []
        seen: set[str] = set()
        skip_terms = ("emoji", "rsrc.php", "favicon", "sprite", "static.xx", "ads", "pixel")
        for pattern in patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE):
                clean = html_module.unescape(match.strip()).replace("\\u0026", "&").strip()
                if not clean.startswith("http") or clean in seen:
                    continue
                if any(s in clean for s in skip_terms):
                    continue
                seen.add(clean)
                # أعط أولوية لروابط scontent (CDN فيسبوك)
                if "scontent" in clean:
                    urls.insert(0, clean)
                else:
                    urls.append(clean)
        return urls

    def _download_tiktok_public_fallback(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        try:
            api = "https://www.tikwm.com/api/"
            body = urllib.parse.urlencode({"url": url, "hd": "1"}).encode("utf-8")
            req = urllib.request.Request(
                api,
                data=body,
                headers={
                    **YTDLP_HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": "https://www.tikwm.com/",
                },
                method="POST",
            )
            opener = self._url_opener()
            with opener.open(req, timeout=25) as response:
                raw = response.read(2 * 1024 * 1024)
            import json
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
            data = payload.get("data") or {}
            if payload.get("code") != 0 or not data:
                return None

            files: list[str] = []
            title = (data.get("title") or "فيديو تيك توك").strip()
            images = data.get("images") or []
            if images:
                for index, image_url in enumerate(images[:10], 1):
                    try:
                        path = self._download_direct_media(image_url, temp_dir, f"tiktok_image_{index}", referer="https://www.tiktok.com/")
                        if path:
                            files.append(path)
                    except FileTooLarge:
                        continue
                    except Exception as exc:
                        logger.debug("tiktok image fallback failed: %s", exc)
            else:
                media_url = data.get("play") or data.get("wmplay") or data.get("hdplay")
                if media_url:
                    path = self._download_direct_media(media_url, temp_dir, "tiktok_video", referer="https://www.tiktok.com/")
                    if path:
                        files.append(path)

            if not files:
                return None
            return DownloadedMedia(
                title=title,
                source_url=url,
                platform="تيك توك",
                temp_dir=temp_dir,
                files=files,
            )
        except Exception as exc:
            logger.debug("tiktok fallback failed: %s", exc)
            return None

    def _download_public_page_fallback(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        pages = self._public_frontend_urls(url)
        media_urls: list[str] = []
        for page_url in pages:
            try:
                webpage = self._fetch_text(page_url, referer=self._referer_for_url(url))
            except Exception as exc:
                logger.debug("public fallback fetch failed: %s", exc)
                continue
            media_urls.extend(self._extract_page_media_urls(webpage))
            if media_urls:
                break

        unique_urls: list[str] = []
        for media_url in media_urls:
            if media_url.startswith("http") and media_url not in unique_urls:
                unique_urls.append(media_url)

        files: list[str] = []
        for index, media_url in enumerate(unique_urls[:10], 1):
            try:
                path = self._download_direct_media(media_url, temp_dir, f"fallback_{index}", referer=self._referer_for_url(url))
                if path:
                    files.append(path)
            except FileTooLarge:
                continue
            except Exception as exc:
                logger.debug("public fallback media failed: %s", exc)

        if not files:
            return None

        return DownloadedMedia(
            title=self.detect_platform(url),
            source_url=url,
            platform=self.detect_platform(url),
            temp_dir=temp_dir,
            files=files,
        )

    @staticmethod
    def _public_frontend_urls(url: str) -> list[str]:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.netloc.lower()
        path = parsed.path
        original = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
        pages = [original]
        if "twitter.com" in host or host.endswith("x.com"):
            pages.extend([
                f"https://vxtwitter.com{path}",
                f"https://fxtwitter.com{path}",
                f"https://fixupx.com{path}",
            ])
        elif "reddit.com" in host:
            pages.append(f"https://old.reddit.com{path}")
        elif "threads.net" in host:
            pages.append(f"https://www.vxthreads.net{path}")
        return pages

    def _download_instagram_public_fallback(self, url: str, temp_dir: str) -> DownloadedMedia | None:
        pages = [url]
        if not url.rstrip("/").endswith("/embed"):
            pages.append(url.rstrip("/") + "/embed/")
        pages.extend(self._instagram_frontend_urls(url))

        media_urls: list[str] = []
        for page_url in pages:
            try:
                webpage = self._fetch_text(page_url, referer="https://www.instagram.com/")
            except Exception as exc:
                logger.debug("instagram fallback fetch failed: %s", exc)
                continue
            media_urls.extend(self._extract_instagram_media_urls(webpage))
            if media_urls:
                break

        unique_urls: list[str] = []
        for media_url in media_urls:
            if media_url not in unique_urls:
                unique_urls.append(media_url)

        files: list[str] = []
        for index, media_url in enumerate(unique_urls[:10], 1):
            try:
                path = self._download_direct_media(media_url, temp_dir, f"instagram_{index}", referer="https://www.instagram.com/")
                if path:
                    files.append(path)
            except FileTooLarge:
                continue
            except Exception as exc:
                logger.debug("instagram fallback media failed: %s", exc)

        if not files:
            return None

        return DownloadedMedia(
            title="منشور انستغرام",
            source_url=url,
            platform="انستغرام",
            temp_dir=temp_dir,
            files=files,
        )

    @staticmethod
    def _instagram_frontend_urls(url: str) -> list[str]:
        parsed = urllib.parse.urlsplit(url)
        if "instagram.com" not in parsed.netloc and "instagr.am" not in parsed.netloc:
            return []
        path = parsed.path
        return [
            f"https://ddinstagram.com{path}",
            f"https://www.ddinstagram.com{path}",
            f"https://www.vxinstagram.com{path}",
            f"https://vxinstagram.com{path}",
            f"https://imginn.com{path}",
        ]

    def _download_pinterest_fallback(self, url: str, temp_dir: str) -> "DownloadedMedia | None":
        """تحميل صور وفيديوهات بنترست عبر scraping — يجرب الفيديو أولاً ثم الصور"""
        # أولاً: جرب pin.it redirect لاسترداد الرابط الفعلي
        try:
            if "pin.it" in url.lower():
                req = urllib.request.Request(url, headers={**YTDLP_HEADERS, "Accept": "text/html,*/*"})
                opener = self._url_opener()
                with opener.open(req, timeout=15) as resp:
                    resolved = resp.geturl()
                    if resolved and "pinterest.com" in resolved:
                        url = resolved
        except Exception as exc:
            logger.debug("pinterest pin.it resolve failed: %s", exc)

        variants = [
            ("https://www.pinterest.com", YTDLP_HEADERS),
            ("https://pinterest.com", YTDLP_HEADERS),
        ]
        parsed = urllib.parse.urlsplit(url)
        path_qs = urllib.parse.urlunsplit(("", "", parsed.path, parsed.query, ""))

        for base, _ in variants:
            try_url = base + path_qs
            try:
                req = urllib.request.Request(
                    try_url,
                    headers={
                        **YTDLP_HEADERS,
                        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                        "Referer": "https://www.pinterest.com/",
                    },
                )
                opener = self._url_opener()
                with opener.open(req, timeout=25) as resp:
                    raw = resp.read(6 * 1024 * 1024)
                html_text = raw.decode("utf-8", errors="ignore")

                video_urls = self._extract_pinterest_video_urls(html_text)
                image_urls = self._extract_pinterest_image_urls(html_text)

                if not video_urls and not image_urls:
                    continue

                files: list[str] = []

                # جرب الفيديو أولاً
                for idx, vid_url in enumerate(video_urls[:3], 1):
                    try:
                        path = self._download_direct_media(
                            vid_url, temp_dir, f"pinterest_video_{idx}",
                            referer="https://www.pinterest.com/"
                        )
                        if path:
                            files.append(path)
                            break  # يكفي فيديو واحد
                    except FileTooLarge:
                        continue
                    except Exception as exc:
                        logger.debug("pinterest video dl failed: %s", exc)

                # إذا لم يُحمَّل فيديو، جرب الصور
                if not files:
                    for idx, img_url in enumerate(image_urls[:10], 1):
                        try:
                            path = self._download_direct_media(
                                img_url, temp_dir, f"pinterest_{idx}",
                                referer="https://www.pinterest.com/"
                            )
                            if path:
                                files.append(path)
                        except FileTooLarge:
                            continue
                        except Exception as exc:
                            logger.debug("pinterest image dl failed: %s", exc)

                if files:
                    return DownloadedMedia(
                        title="منشور بنترست",
                        source_url=url,
                        platform="بنترست",
                        temp_dir=temp_dir,
                        files=files,
                    )
            except Exception as exc:
                logger.debug("pinterest fallback variant %s failed: %s", try_url, exc)
                continue
        return None

    @staticmethod
    def _extract_pinterest_video_urls(html_text: str) -> list[str]:
        """استخراج روابط الفيديو من صفحة بنترست"""
        import html as html_module
        text = html_module.unescape(html_text).replace("\\/", "/")
        patterns = [
            # بنترست يخزن الفيديو في v.pinimg.com
            r'"video_list"\s*:\s*\{[^}]{0,2000}?"V_720P"[^}]{0,500}?"url"\s*:\s*"(https://v\.pinimg\.com[^"]+)"',
            r'"video_list"\s*:\s*\{[^}]{0,2000}?"V_480P"[^}]{0,500}?"url"\s*:\s*"(https://v\.pinimg\.com[^"]+)"',
            r'"video_list"\s*:\s*\{[^}]{0,2000}?"V_1080P"[^}]{0,500}?"url"\s*:\s*"(https://v\.pinimg\.com[^"]+)"',
            r'"url"\s*:\s*"(https://v\.pinimg\.com/[^"]+\.(?:mp4|m3u8|m4v)[^"]*)"',
            # og:video
            r'property=["\']og:video(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:video(?::secure_url)?["\']',
            # JSON-LD video
            r'"contentUrl"\s*:\s*"(https://[^"]+\.(?:mp4|m4v|webm|m3u8)[^"]*)"',
        ]
        urls: list[str] = []
        seen: set[str] = set()
        for pattern in patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE | re.DOTALL):
                clean = html_module.unescape(match).replace("\\u0026", "&").strip()
                if clean.startswith("http") and clean not in seen:
                    seen.add(clean)
                    urls.append(clean)
        return urls

    @staticmethod
    def _extract_pinterest_image_urls(html_text: str) -> list[str]:
        """استخراج روابط الصور عالية الجودة من صفحة بنترست"""
        import html as html_module
        text = html_module.unescape(html_text).replace("\\/", "/")
        patterns = [
            # روابط CDN بنترست عالية الجودة
            r'"orig"\s*:\s*\{[^}]*?"url"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            r'"736x"\s*:\s*\{[^}]*?"url"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            r'"564x"\s*:\s*\{[^}]*?"url"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            r'"474x"\s*:\s*\{[^}]*?"url"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            # JSON-LD
            r'"contentUrl"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            r'"thumbnailUrl"\s*:\s*"(https://i\.pinimg\.com[^"]+)"',
            # og:image
            r'property=["\']og:image(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:image(?::secure_url)?["\']',
            # روابط i.pinimg.com المباشرة
            r'"url"\s*:\s*"(https://i\.pinimg\.com/[^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"',
            r'(https://i\.pinimg\.com/originals/[^"\'>\s]+\.(?:jpg|jpeg|png|webp))',
        ]
        urls: list[str] = []
        seen: set[str] = set()
        for pattern in patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE | re.DOTALL):
                clean = html_module.unescape(match).replace("\\u0026", "&").strip()
                if not clean.startswith("http"):
                    continue
                # تحويل روابط الـ thumbnails لروابط originals
                if "pinimg.com" in clean:
                    clean = re.sub(r'/\d+x(?:/|$)', '/originals/', clean)
                    clean = re.sub(r'/\d+x\d+(?:/|$)', '/originals/', clean)
                if clean in seen:
                    continue
                if any(s in clean for s in ("favicon", "logo", "sprite", "avatar")):
                    continue
                seen.add(clean)
                if "pinimg.com" in clean:
                    urls.insert(0, clean)
                else:
                    urls.append(clean)
        return urls

    @staticmethod
    def _fetch_text(url: str, referer: str = "https://www.google.com/") -> str:
        headers = {
            **YTDLP_HEADERS,
            "Referer": referer,
        }
        req = urllib.request.Request(url, headers=headers)
        opener = UniversalSocialDownloader._url_opener()
        with opener.open(req, timeout=20) as response:
            raw = response.read(4 * 1024 * 1024)
        return raw.decode("utf-8", errors="ignore")

    @staticmethod
    def _extract_page_media_urls(webpage: str) -> list[str]:
        text = html.unescape(webpage).replace("\\/", "/")
        patterns = [
            r'property=["\']og:video(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:video(?::secure_url)?["\']',
            r'name=["\']twitter:player:stream["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+name=["\']twitter:player:stream["\']',
            r'"video_url"\s*:\s*"([^"]+)"',
            r'"contentUrl"\s*:\s*"([^"]+)"',
            r'property=["\']og:image(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']',
            r'content=["\']([^"\']+)["\']\s+property=["\']og:image(?::secure_url)?["\']',
        ]
        urls: list[str] = []
        for pattern in patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE):
                media_url = html.unescape(match).replace("\\u0026", "&")
                if media_url.startswith("http"):
                    urls.append(media_url)
        return urls

    @staticmethod
    def _extract_instagram_media_urls(webpage: str) -> list[str]:
        urls = UniversalSocialDownloader._extract_page_media_urls(webpage)
        text = html.unescape(webpage).replace("\\/", "/")
        instagram_patterns = [
            r'"video_url"\s*:\s*"([^"]+)"',
            r'"display_url"\s*:\s*"([^"]+)"',
        ]
        for pattern in instagram_patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE):
                media_url = html.unescape(match).replace("\\u0026", "&")
                if media_url.startswith("http"):
                    urls.append(media_url)
        return urls

    @staticmethod
    def _download_direct_media(media_url: str, temp_dir: str, name: str, referer: str = "https://www.google.com/") -> str | None:
        headers = {
            **YTDLP_HEADERS,
            "Referer": referer,
        }
        req = urllib.request.Request(media_url, headers=headers)
        opener = UniversalSocialDownloader._url_opener()
        with opener.open(req, timeout=40) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            # استخراج الامتداد من Content-Type أو من الرابط
            url_lower = media_url.lower().split("?")[0]
            if "video/mp4" in content_type or url_lower.endswith(".mp4"):
                ext = ".mp4"
            elif "video/webm" in content_type or url_lower.endswith(".webm"):
                ext = ".webm"
            elif "video/quicktime" in content_type or url_lower.endswith(".mov"):
                ext = ".mov"
            elif "video/" in content_type:
                ext = ".mp4"
            elif "image/png" in content_type or url_lower.endswith(".png"):
                ext = ".png"
            elif "image/webp" in content_type or url_lower.endswith(".webp"):
                ext = ".webp"
            elif "image/gif" in content_type or url_lower.endswith(".gif"):
                ext = ".gif"
            elif "image/jpeg" in content_type or url_lower.endswith((".jpg", ".jpeg")):
                ext = ".jpg"
            elif "image/" in content_type:
                ext = ".jpg"
            elif "audio/mpeg" in content_type or url_lower.endswith(".mp3"):
                ext = ".mp3"
            elif "audio/" in content_type:
                ext = ".mp3"
            else:
                ext = ".mp4"
            path = os.path.join(temp_dir, f"{name}{ext}")
            total = 0
            with open(path, "wb") as file:
                while True:
                    chunk = response.read(128 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total >= TELEGRAM_BOT_LIMIT:
                        file.close()
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                        raise FileTooLarge()
                    file.write(chunk)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
        return None

    @staticmethod
    def _url_opener() -> urllib.request.OpenerDirector:
        proxy = os.getenv("DOWNLOADER_PROXY", "").strip()
        if proxy.startswith(("http://", "https://", "socks4://", "socks5://")):
            return urllib.request.build_opener(urllib.request.ProxyHandler({
                "http": proxy,
                "https": proxy,
            }))
        return urllib.request.build_opener()

    @staticmethod
    def _referer_for_url(url: str) -> str:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}/"
        return "https://www.google.com/"

    @staticmethod
    def _title_from_info(info: dict) -> str:
        if "entries" in info and info.get("entries"):
            entry = next((item for item in info["entries"] if item), {}) or {}
            return (entry.get("title") or info.get("title") or "فيديو").strip()
        return (info.get("title") or "فيديو").strip()

    @staticmethod
    def _collect_media_files(temp_dir: str) -> list[str]:
        files: list[str] = []
        for root, _, names in os.walk(temp_dir):
            for name in names:
                lower = name.lower()
                if lower.endswith((".part", ".ytdl", ".json", ".description")):
                    continue
                path = os.path.join(root, name)
                if os.path.isfile(path) and lower.endswith(MEDIA_EXTS) and os.path.getsize(path) > 0:
                    files.append(path)
        files.sort(key=lambda item: os.path.getsize(item), reverse=True)
        return files