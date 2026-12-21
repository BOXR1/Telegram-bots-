"""Repositories — طبقة وصول قاعدة بيانات موحّدة.

كل repository يجمع SQL الخاص بمجال معين (إحصائيات، اعترافات، حظر…)
بدل أن يكون SQL مبعثراً داخل ملفات الألعاب. الفائدة: سهولة الاختبار،
استبدال قاعدة البيانات لاحقاً، وتقليل الازدواج.
"""

from SCR.repositories.stats_repository import StatsRepository
from SCR.repositories.confession_repository import ConfessionRepository

__all__ = ["StatsRepository", "ConfessionRepository"]
