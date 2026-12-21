"""استثناءات طبقة التحميل، كل منها يحمل user_message ودود."""


class DownloaderError(Exception):
    user_message = "تعذر تحميل الرابط حالياً."


class PrivateOrBrokenLink(DownloaderError):
    user_message = "الرابط خاص أو محذوف أو غير صحيح."


class FileTooLarge(DownloaderError):
    user_message = "الفيديو أكبر من حد تيليجرام 50MB ولا توجد جودة أصغر متاحة."


class NoMediaFound(DownloaderError):
    user_message = "لم أجد فيديو قابل للتحميل في هذا الرابط."


class InstagramLoginRequired(DownloaderError):
    user_message = "انستغرام رفض الرابط لأنه خاص أو يحتاج تسجيل دخول أو عليه حد مؤقت. جرّب رابطاً عاماً آخر."


class PlatformBlocked(DownloaderError):
    user_message = "المنصة رفضت الرابط مؤقتاً أو تحتاج تسجيل دخول. جرّب رابطاً عاماً آخر أو أعد المحاولة لاحقاً."


class FacebookLoginRequired(DownloaderError):
    user_message = (
        "منشورات الصور على فيسبوك (share/p) تتطلب تسجيل دخول.\n"
        "📌 الحلول:\n"
        "• افتح الرابط وحفظ الصورة يدوياً من فيسبوك\n"
        "• أو شارك الصورة مباشرة (لا رابط المشاركة)"
    )
