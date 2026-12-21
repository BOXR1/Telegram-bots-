"""نواة البوت — مكونات أساسية مشتركة (BaseGame, logging, التهيئة الأساسية).

هذه الحزمة تجمع المكونات الأساسية التي تعتمد عليها كل الألعاب والمعالجات،
بحيث يمكن لكل لعبة جديدة أن ترث من ``BaseGame`` للحصول على معالجة قياسية
لـ: الاشتراك، صلاحيات المشرف، التحقق من الخاص/المجموعة، تنظيف الجلسات…
"""

from SCR.core.logging import get_logger
from SCR.core.base_game import BaseGame

__all__ = ["get_logger", "BaseGame"]
