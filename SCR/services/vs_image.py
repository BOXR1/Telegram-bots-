"""
توليد صورة VS ديناميكية للألعاب الجماعية
"""
from __future__ import annotations

import asyncio
import io
import logging

import aiohttp
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

W, H = 800, 420

RED_TOP    = (180, 25,  25)
RED_BOT    = (100, 10,  10)
BLUE_TOP   = (30,  60,  170)
BLUE_BOT   = (10,  25,  100)
GREY_TOP   = (50,  50,  70)
GREY_BOT   = (25,  25,  40)
GOLD       = (255, 200, 0)
GOLD_DARK  = (180, 130, 0)
WHITE      = (255, 255, 255)
BLACK      = (0,   0,   0)
AVATAR_SIZE = 170
BORDER      = 7
AV_CY       = H // 2 - 10


def _font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_BOLD, size)
    except Exception:
        return ImageFont.load_default()


def _draw_gradient(draw: ImageDraw.Draw, x0: int, y0: int, x1: int, y1: int,
                   top: tuple, bot: tuple):
    h = y1 - y0
    for y in range(h):
        t = y / max(h - 1, 1)
        r = int(top[0] + (bot[0] - top[0]) * t)
        g = int(top[1] + (bot[1] - top[1]) * t)
        b = int(top[2] + (bot[2] - top[2]) * t)
        draw.line([(x0, y0 + y), (x1, y0 + y)], fill=(r, g, b))


def _circle_avatar(src: Image.Image, size: int) -> Image.Image:
    src = src.resize((size, size), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(src, (0, 0), mask)
    return out


def _default_avatar(size: int, color: tuple) -> Image.Image:
    """أفاتار افتراضي لمن ليس لديه صورة"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, size - 1, size - 1), fill=color + (255,))
    cx, cy = size // 2, size // 2
    hr = size // 5
    d.ellipse((cx - hr, cy - hr * 2, cx + hr, cy - hr // 2), fill=(220, 220, 220, 230))
    bw = int(size * 0.33)
    bh = int(size * 0.22)
    d.ellipse((cx - bw, cy + hr // 3, cx + bw, cy + hr // 3 + bh), fill=(220, 220, 220, 230))
    return img


def _waiting_avatar(size: int) -> Image.Image:
    """دائرة علامة استفهام للانتظار"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, size - 1, size - 1), fill=(60, 60, 90, 220))
    font = _font(int(size * 0.55))
    text = "?"
    bbox = d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text((size // 2 - tw // 2, size // 2 - th // 2), text, font=font,
           fill=(180, 180, 220, 255))
    return img


def _paste_avatar(canvas: Image.Image, avatar: Image.Image, cx: int, cy: int, border: int):
    """لصق الأفاتار مع حافة بيضاء دائرية"""
    av_size = avatar.size[0]
    total = av_size + border * 2
    ring = Image.new("RGBA", (total, total), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((0, 0, total - 1, total - 1), fill=WHITE + (255,))
    ring.paste(avatar, (border, border), avatar)
    canvas.paste(ring, (cx - total // 2, cy - total // 2), ring)


def _draw_bolt(draw: ImageDraw.Draw, cx: int, y_top: int, y_bot: int):
    span = y_bot - y_top
    w = int(span * 0.22)
    pts = [
        (cx + w,       y_top),
        (cx,           y_top + int(span * 0.44)),
        (cx + w * 0.5, y_top + int(span * 0.44)),
        (cx - w,       y_bot),
        (cx,           y_top + int(span * 0.58)),
        (cx - w * 0.5, y_top + int(span * 0.58)),
    ]
    pts = [(int(x), int(y)) for x, y in pts]
    for dx in (4, 2):
        draw.polygon([(x + dx, y + dx) for x, y in pts], fill=GOLD_DARK)
    draw.polygon(pts, fill=GOLD)


def _draw_vs(draw: ImageDraw.Draw, cx: int, y: int):
    font = _font(64)
    text = "VS"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    for dx, dy in [(-3, -3), (3, 3), (-3, 3), (3, -3)]:
        draw.text((cx - tw // 2 + dx, y - th // 2 + dy), text, font=font, fill=GOLD_DARK)
    draw.text((cx - tw // 2, y - th // 2), text, font=font, fill=GOLD)


def _draw_waiting_text(draw: ImageDraw.Draw, cx: int, y: int):
    font = _font(22)
    text = "ينتظر..."
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text((cx - tw // 2, y), text, font=font, fill=(160, 160, 200, 255))


async def _fetch_photo(bot, user_id: int) -> Image.Image | None:
    """
    جلب أحدث صورة ملف المستخدم (Telegram يُرجعها بترتيب الأحدث أولاً)
    - في حال لا توجد صور → None
    - في حال يوجد أكثر من صورة → يأخذ الأولى (الأحدث)
    - يأخذ أكبر حجم متاح من الصورة ([-1])
    """
    try:
        photos = await bot.get_user_profile_photos(user_id, limit=1)
        if not photos or not photos.photos:
            return None
        sizes = photos.photos[0]
        file = await bot.get_file(sizes[-1].file_id)
        url = f"https://api.telegram.org/file/bot{bot.token}/{file.file_path}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                if resp.status == 200:
                    return Image.open(io.BytesIO(await resp.read())).convert("RGBA")
    except Exception as e:
        logger.debug(f"لم يتم جلب صورة {user_id}: {e}")
    return None


def _build_base(left_top: tuple, left_bot: tuple,
                right_top: tuple, right_bot: tuple) -> tuple[Image.Image, ImageDraw.Draw]:
    canvas = Image.new("RGBA", (W, H), BLACK + (255,))
    draw = ImageDraw.Draw(canvas)
    _draw_gradient(draw, 0,      0, W // 2, H, left_top,  left_bot)
    _draw_gradient(draw, W // 2, 0, W,      H, right_top, right_bot)
    return canvas, draw


async def generate_vs_image(
    bot,
    player1_id: int,
    player1_name: str,
    player2_id: int,
    player2_name: str,
) -> io.BytesIO | None:
    """صورة VS كاملة بين لاعبين (بدون أسماء)"""
    try:
        raw1, raw2 = await asyncio.gather(
            _fetch_photo(bot, player1_id),
            _fetch_photo(bot, player2_id),
        )

        canvas, draw = _build_base(RED_TOP, RED_BOT, BLUE_TOP, BLUE_BOT)

        av1 = _circle_avatar(raw1, AVATAR_SIZE) if raw1 else _default_avatar(AVATAR_SIZE, (160, 30, 30))
        av2 = _circle_avatar(raw2, AVATAR_SIZE) if raw2 else _default_avatar(AVATAR_SIZE, (30, 60, 150))

        _paste_avatar(canvas, av1, W // 4,     AV_CY, BORDER)
        _paste_avatar(canvas, av2, W * 3 // 4, AV_CY, BORDER)

        draw = ImageDraw.Draw(canvas)
        _draw_bolt(draw, W // 2, 55, 320)
        _draw_vs(draw, W // 2, 360)

        buf = io.BytesIO()
        canvas.convert("RGB").save(buf, format="JPEG", quality=92)
        buf.seek(0)
        return buf
    except Exception as e:
        logger.error(f"خطأ في توليد صورة VS: {e}")
        return None


async def generate_lobby_image(
    bot,
    player1_id: int,
    player1_name: str,
) -> io.BytesIO | None:
    """
    صورة اللوبي: اللاعب الأول على اليسار + علامة '؟' على اليمين
    تُرسل عند إنشاء الغرفة قبل انضمام الثاني
    """
    try:
        raw1 = await _fetch_photo(bot, player1_id)

        canvas, draw = _build_base(RED_TOP, RED_BOT, GREY_TOP, GREY_BOT)

        av1 = _circle_avatar(raw1, AVATAR_SIZE) if raw1 else _default_avatar(AVATAR_SIZE, (160, 30, 30))
        av_wait = _waiting_avatar(AVATAR_SIZE)

        _paste_avatar(canvas, av1,    W // 4,     AV_CY, BORDER)
        _paste_avatar(canvas, av_wait, W * 3 // 4, AV_CY, BORDER)

        draw = ImageDraw.Draw(canvas)
        _draw_bolt(draw, W // 2, 55, 320)
        _draw_vs(draw, W // 2, 360)

        name_y = AV_CY + AVATAR_SIZE // 2 + BORDER + 14
        _draw_waiting_text(draw, W * 3 // 4, name_y)

        buf = io.BytesIO()
        canvas.convert("RGB").save(buf, format="JPEG", quality=92)
        buf.seek(0)
        return buf
    except Exception as e:
        logger.error(f"خطأ في توليد صورة اللوبي: {e}")
        return None


async def send_vs_image(
    bot,
    chat_id: int,
    player1_id: int,
    player1_name: str,
    player2_id: int,
    player2_name: str,
    caption: str = "",
    reply_to_message_id: int = None,
    reply_markup=None,
):
    """إرسال صورة VS الكاملة — ترجع كائن الرسالة أو None عند الفشل"""
    try:
        buf = await generate_vs_image(bot, player1_id, player1_name, player2_id, player2_name)
        if not buf:
            return None
        from aiogram.types import BufferedInputFile
        msg = await bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(buf.read(), filename="vs.jpg"),
            caption=caption,
            parse_mode="HTML",
            reply_to_message_id=reply_to_message_id,
            reply_markup=reply_markup,
        )
        return msg
    except Exception as e:
        logger.error(f"خطأ في إرسال صورة VS: {e}")
        return None


async def send_lobby_image(
    bot,
    chat_id: int,
    player1_id: int,
    player1_name: str,
    caption: str = "",
    reply_to_message_id: int = None,
    reply_markup=None,
):
    """إرسال صورة اللوبي (لاعب 1 فقط) مع كيبورد اختياري — يُرجع كائن الرسالة أو None"""
    try:
        buf = await generate_lobby_image(bot, player1_id, player1_name)
        if not buf:
            return None
        from aiogram.types import BufferedInputFile
        msg = await bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(buf.read(), filename="lobby.jpg"),
            caption=caption,
            parse_mode="HTML",
            reply_to_message_id=reply_to_message_id,
            reply_markup=reply_markup,
        )
        return msg
    except Exception as e:
        # هذا الخطأ متوقع (مثلاً: البوت ليس مشرفاً في القناة أو انقطاع الشبكة)
        logger.warning(f"خطأ في إرسال صورة اللوبي: {e}")
        return None
