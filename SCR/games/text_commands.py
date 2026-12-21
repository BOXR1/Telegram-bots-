import re
from importlib import import_module

from aiogram import F, Router
from aiogram.filters import Command


ARABIC_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")


def normalize_command(text: str | None) -> str:
    value = text or ""
    value = ARABIC_DIACRITICS.sub("", value)
    value = value.replace("ـ", "")
    value = value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    value = value.replace("ؤ", "و").replace("ئ", "ي")
    value = value.replace("ة", "ه")
    value = value.replace("ى", "ي")
    value = value.replace("؟", "").replace("?", "")
    value = re.sub(r"\s+", " ", value.strip().lower())
    return value


GAME_TEXT_COMMANDS = (
    ("millionaire", "millionaire_command", ("مليون", "المليون", "من سيربح المليون")),
    ("speed_typing", "speed_typing_text_command", ("سرعة", "سرعه", "سريع")),
    ("duel", "duel_text_command", ("مبارزه", "مبارزة", "ابرز", "قتال", "دويل")),
    ("truefalse", "truefalse_text_command", ("صح خطأ", "صح ام خطأ", "صح او خطأ", "صح أم خطأ", "صح أو خطأ", "صح خطأ؟", "صح ام خطأ؟", "صح او خطأ؟", "صح أم خطأ؟", "صح أو خطأ؟")),
    ("memory", "memory_command", ("الذاكرة", "ذاكرة")),
    ("scramble", "scramble_command", ("ترتيب كلمات", "ترتيب الكلمات", "كلمات")),
    ("cups", "cups_command", ("اكواب", "أكواب", "كوب", "تخمين", "الاكواب", "الأكواب")),
    ("math", "math_command", ("الرياضيات", "رياضيات")),
    ("rps", "rps_command", ("حجر ورقة مقص", "حجر ورقه مقص", "حجر")),
    ("riddle", "riddle_command", ("الغاز", "ألغاز", "الالغاز")),
    ("mahabis", "mahabis_command", ("المحيبس", "محيبس")),
    ("crossword", "crossword_text_command", ("حروف", "الحروف", "متقاطعة", "حروف متقاطعة", "الحروف المتقاطعة")),
    ("quiz", "quiz_command", ("كويز", "ذكاء", "اختبار")),
    ("flag", "flag_command", ("علم", "خمن العلم", "اعلام", "الأعلام", "العلام")),
    ("confession", "confession_command", ("اعتراف", "اعترافات", "الاعترافات")),
    ("quickdraw", "quickdraw_text_command", ("هدف", "الهدف", "هدف سريع")),
    ("proverbs", "proverb_game_start", ("مثل", "امثال", "أمثال")),
    ("spy", "spy_command", ("برا السالفة", "برا", "السالفة")),
    ("mostlikely", "cmd_mostlikely", ("من منا", "من فينا", "منو منا", "من_منا")),
    ("checkers", "checkers_command", ("الدامة", "دامة")),
    ("minesweeper", "minesweeper_command", ("ماين سويبر", "minesweeper", "mines", "الألغام", "كاشف الألغام", "متفجرات", "ألغام")),
    ("tictactoe", "tictactoe_command", ("اكس او", "إكس أو", "اكس اكس او", "اكس")),
    ("connectfour", "connectfour_command", ("أربعة على التوالي", "اربعة على التوالي", "أربعة", "اربعة")),
    ("wouldrather", "wouldrather_command", ("لو خيروك", "لوخيروك", "اختر", "اختار")),
    ("xo8", "xo8_command", ("اكس او 8", "إكس أو 8", "xo8", "اكس 8", "إكس 8", "اكس او ثمانية", "إكس أو ثمانية")),
    ("translation", "translation_command", ("ترجمة",)),
    ("alchemy", "alchemy_command", ("كيمياء", "الكيمياء", "خلطة", "الخلطة", "كيميائيين", "الكيميائيين", "معركة الكيميائيين", "alchemy")),
    ("ghayma", "ghayma_command", ("غيمة", "غيمه", "غيمة الايموجي", "غيمة الإيموجي", "خمن الايموجي", "خمن الإيموجي")),
    ("hideseek", "hideseek_command", ("الغميضة", "الغميضه", "غميضة", "غميضه", "استغماية", "الاستغماية", "hide seek", "hideseek")),
    ("odd_word", "odd_word_command", ("الكلمة المختلفة", "كلمة مختلفة", "المختلفة", "مختلفة", "odd word")),
    ("guess_dish", "guess_dish_command", ("خمن الطبخة", "خمن الطبخه", "طبخة", "طبخه", "الطبخة", "guess dish", "طبخ")),
)


def _command_filter(commands: tuple[str, ...]):
    normalized = {normalize_command(command) for command in commands}
    return F.text.func(lambda text: normalize_command(text) in normalized)


def register_game_text_commands(dp) -> int:
    router = Router(name="central_game_text_commands")
    registered = 0
    for module_name, handler_name, commands in GAME_TEXT_COMMANDS:
        module = import_module(f"SCR.games.{module_name}.game")
        handler = getattr(module, handler_name)
        router.message.register(handler, _command_filter(commands))
        # سجل أيضاً الأمر النصي بصيغة /<module_name> ليظهر في قائمة Telegram
        router.message.register(handler, Command(commands=[module_name]))
        registered += len(commands)
    dp.include_router(router)
    return registered