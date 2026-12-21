"""خدمات البوت — مكونات تكاملية مع طبقات خارجية (بث، تحميل، GIPHY…).

هذه الحزمة تجمع الخدمات المساعدة التي ليست جزءاً من نواة البوت ولا الألعاب.
"""

from SCR.services import broadcast, file_compressor, giphy, decorations  # noqa: F401

__all__ = ["broadcast", "file_compressor", "giphy", "decorations"]
