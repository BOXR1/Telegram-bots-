import html
import logging
import os
from aiogram import types
from aiogram.types import ChatMemberUpdated, InlineKeyboardMarkup, InlineKeyboardButton
from SCR.database import delete_group, save_group, mark_user_blocked, clear_cache
from SCR.database.channels import (
    link_channel, get_kick_leavers_channels, get_channel_info,
    increment_kicked_count, add_kicked_user,
)
from SCR.database.installations import sync_bot_membership
import SCR.config as _cfg
from SCR.config import OWNER_ID
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)

_TUTORIAL_URL = "https://vt.tiktok.com/ZSxp9YgQa/"

_WELCOME_CAPTION = (
    f"{E.WAVE} <b>أهلاً بكم في بوت الألعاب!</b>\n\n"
    "<blockquote>"
    f"{E.GAMEPAD} <b>28 لعبة</b> فردية وجماعية\n"
    f"{E.TROPHY} نافسوا بعضكم وتصدّروا لوحة الترتيب\n"
    f"{E.BRAIN} ألعاب ذكاء، مهارة، ثقافة وتحدي\n"
    f"{E.BOOK2} محتوى ديني وتحفيزي يومي\n"
    f"{E.TOOLS} أدوات مفيدة للمجموعات"
    "</blockquote>\n\n"
    f"{E.LINE}\n"
    f"{E.PIN} <b>لبدء الاستخدام:</b>\n"
    "<blockquote>"
    f"{E.DOT} اكتب <code>العاب</code> لعرض قائمة الألعاب\n"
    f"{E.DOT} اكتب <code>مساعدة</code> لعرض جميع الأوامر\n"
    f"{E.DOT} اكتب <code>لوحة الترتيب</code> لمشاهدة المتصدرين\n"
    f"{E.DOT} اكتب <code>آية</code> أو <code>حديث</code> أو <code>نكتة</code> وغيرها"
    "</blockquote>"
)

_NO_ADMIN_TEXT = (
    f"{E.WARNING} <b>يجب رفع البوت مشرفاً لكي يعمل!</b>\n\n"
    "<blockquote>"
    "بدون صلاحيات المشرف لن يتمكن البوت من:\n"
    f"{E.DOT} إدارة الألعاب الجماعية\n"
    f"{E.DOT} حذف الرسائل والتحكم بالمجموعة\n"
    f"{E.DOT} الرد على الأوامر بشكل صحيح"
    "</blockquote>\n\n"
    f"{E.PIN} <b>طريقة الرفع:</b>\n"
    "<blockquote>"
    "اضغط على اسم البوت في المجموعة\n"
    "← ثم اختر «ترقية للمشرف»\n"
    "← ثم اضغط «تأكيد»"
    "</blockquote>"
)


def _promote_keyboard() -> InlineKeyboardMarkup:
    admin_perms = (
        "change_info+delete_messages+restrict_members"
        "+invite_users+pin_messages+manage_topics"
        "+manage_video_chats"
    )
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="➕ أضف البوت مشرفاً لمجموعتك",
            url=f"https://t.me/{_cfg.BOT_USERNAME}?startgroup=true&admin={admin_perms}"
        )],
    ])


def _welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📹 فيديو شرح البوت", url=_TUTORIAL_URL)],
    ])


_CHANNEL_WELCOME_CAPTION = (
    f"{E.WAVE} <b>أهلاً! بوت الألعاب وصل للقناة</b>\n\n"
    "<blockquote>"
    f"{E.GAMEPAD} <b>34 لعبة إنلاين</b> تشاركها في أي مجموعة\n"
    f"{E.DOT} اضغط الزر لفتح قائمة الألعاب مباشرة"
    "</blockquote>"
)


def _channel_welcome_keyboard() -> InlineKeyboardMarkup:
    # switch_inline_query_current_chat is not valid in channels; use a URL button instead
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎮 ابدأ لعبة إنلاين",
            url=f"https://t.me/{_cfg.BOT_USERNAME}?start=inline",
            style="primary")],
    ])


async def _send_channel_welcome(bot, chat_id: int):
    """يرسل رسالة ترحيب للقناة عند إضافة البوت مشرفاً."""
    photo_id = await _get_bot_photo_file_id(bot)
    try:
        if photo_id:
            await bot.send_photo(
                chat_id,
                photo=photo_id,
                caption=_CHANNEL_WELCOME_CAPTION,
                reply_markup=_channel_welcome_keyboard(),
                parse_mode="HTML",
            )
        else:
            await bot.send_message(
                chat_id,
                _CHANNEL_WELCOME_CAPTION,
                reply_markup=_channel_welcome_keyboard(),
                parse_mode="HTML",
            )
    except Exception as e:
        logger.warning(f"[CHANNEL WELCOME] فشل إرسال رسالة الترحيب في {chat_id}: {e}")


async def _get_bot_photo_file_id(bot) -> str | None:
    """يجلب file_id لصورة البوت الأولى، أو None إن لم توجد."""
    try:
        me = await bot.get_me()
        photos = await bot.get_user_profile_photos(me.id, limit=1)
        if photos and photos.total_count > 0:
            return photos.photos[0][-1].file_id
    except Exception as e:
        logger.warning(f"[BOT PHOTO] فشل جلب صورة البوت: {e}")
    return None


async def _send_group_welcome(bot, chat_id: int):
    """يرسل رسالة الترحيب بالمجموعة مع صورة البوت وزر الفيديو."""
    photo_id = await _get_bot_photo_file_id(bot)
    try:
        if photo_id:
            await bot.send_photo(
                chat_id,
                photo=photo_id,
                caption=_WELCOME_CAPTION,
                reply_markup=_welcome_keyboard(),
                parse_mode="HTML",
            )
        else:
            await bot.send_message(
                chat_id,
                _WELCOME_CAPTION,
                reply_markup=_welcome_keyboard(),
                parse_mode="HTML",
            )
    except Exception as e:
        logger.warning(f"[GROUP WELCOME] فشل إرسال رسالة الترحيب في {chat_id}: {e}")


def _build_user_mention(user: types.User) -> tuple[str, str]:
    """يُعيد (mention_html, id_line) لأي مستخدم."""
    if user.username:
        mention = f'<a href="https://t.me/{user.username}">{user.full_name}</a> (@{user.username})'
    else:
        mention = f'<a href="tg://user?id={user.id}">{user.full_name}</a>'
    return mention, f"\n  🪪 ID: <code>{user.id}</code>"


async def _get_chat_link(bot, chat: types.Chat, has_admin: bool) -> str | None:
    """يُعيد رابط المجموعة/القناة — يوزر أو رابط دعوة إن كان البوت مشرفاً."""
    if chat.username:
        return f"https://t.me/{chat.username}"
    if has_admin:
        try:
            return await bot.export_chat_invite_link(chat.id)
        except Exception:
            pass
    return None


async def _notify_owner_bot_added(
    bot,
    chat: types.Chat,
    added_by: types.User | None,
    chat_kind: str,
    has_admin: bool = True,
    promoted: bool = False,
):
    """يُرسل إشعاراً للمالك عند إضافة البوت أو ترقيته في مجموعة أو قناة."""
    try:
        chat_title = html.escape(chat.title or f"ID: {chat.id}")
        kind_ar = "قناة 📢" if chat_kind == "channel" else "مجموعة 👥"

        if promoted:
            action = f"🔼 <b>تمت ترقية البوت إلى مشرف في {kind_ar}</b>"
        else:
            action = f"➕ <b>تمت إضافة البوت إلى {kind_ar}</b>"

        if added_by:
            adder, adder_id = _build_user_mention(added_by)
        else:
            adder, adder_id = "غير محدد", ""

        chat_link = await _get_chat_link(bot, chat, has_admin)

        username_line = html.escape(f"@{chat.username}") if chat.username else "بدون يوزر"
        role_line = "🛡 مشرف" if has_admin else "👤 عضو (في انتظار ترقية للمشرف للحصول على الرابط)"

        text = (
            f"{action}\n"
            "━━━━━━━━━━━━━━━\n\n"
            f"📌 <b>الاسم:</b> {chat_title}\n"
            f"🪪 <b>ID:</b> <code>{chat.id}</code>\n"
            f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>اليوزر:</b> {username_line}\n'
            f"🤖 <b>دور البوت:</b> {role_line}\n\n"
            f"👤 <b>{'رقّاه' if promoted else 'أضافه'}:</b> {adder}{adder_id}"
        )

        kb = None
        if chat_link:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=f"فتح {kind_ar}", url=chat_link, icon_custom_emoji_id="5271604874419647061")]
            ])

        await bot.send_message(
            OWNER_ID, text, parse_mode="HTML",
            reply_markup=kb, disable_web_page_preview=True,
        )
    except Exception as e:
        logger.warning(f"[BOT ADDED] فشل إرسال إشعار للمالك: {e}")


async def _notify_owner_bot_removed(
    bot,
    chat: types.Chat,
    removed_by: types.User | None,
    chat_kind: str,
):
    """يُرسل إشعاراً للمالك عند إزالة البوت من مجموعة أو قناة."""
    try:
        chat_title = html.escape(chat.title or f"ID: {chat.id}")
        kind_ar = "قناة 📢" if chat_kind == "channel" else "مجموعة 👥"

        if removed_by:
            remover, remover_id = _build_user_mention(removed_by)
        else:
            remover, remover_id = "غير محدد", ""

        username_line = html.escape(f"@{chat.username}") if chat.username else "بدون يوزر"

        text = (
            f"➖ <b>تمت إزالة البوت من {kind_ar}</b>\n"
            "━━━━━━━━━━━━━━━\n\n"
            f"📌 <b>الاسم:</b> {chat_title}\n"
            f"🪪 <b>ID:</b> <code>{chat.id}</code>\n"
            f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>اليوزر:</b> {username_line}\n\n'
            f"👤 <b>أزاله:</b> {remover}{remover_id}"
        )

        await bot.send_message(
            OWNER_ID, text, parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as e:
        logger.warning(f"[BOT REMOVED] فشل إرسال إشعار للمالك: {e}")


_TUTORIAL_URL = "https://vt.tiktok.com/ZSxp9YgQa/"
_tutorial_video_file_id: str | None = None   # يُخزَّن بعد أول رفع

# مسار الفيديو المحمّل مسبقاً بجانب main.py
_TUTORIAL_LOCAL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tutorial.mp4"
)


async def _send_tutorial_to_adder(bot, user_id: int, chat_title: str, chat_kind: str):
    """يُرسل فيديو الشرح لمن أضاف البوت — يُخزّن file_id بعد أول رفع."""
    global _tutorial_video_file_id

    caption = "هذه دليلك الكامل في البوت"

    # ── إذا عندنا file_id مخزّن أرسله مباشرة (الأسرع)
    if _tutorial_video_file_id:
        try:
            await bot.send_video(user_id, _tutorial_video_file_id, caption=caption)
            return
        except Exception:
            _tutorial_video_file_id = None  # file_id انتهى، أعد الرفع

    # ── أرسل الملف المحمّل مسبقاً
    if os.path.isfile(_TUTORIAL_LOCAL) and os.path.getsize(_TUTORIAL_LOCAL) > 0:
        try:
            from aiogram.types import FSInputFile
            msg = await bot.send_video(
                user_id,
                FSInputFile(_TUTORIAL_LOCAL),
                caption=caption,
                supports_streaming=True,
            )
            if msg.video:
                _tutorial_video_file_id = msg.video.file_id
                logger.info("[TUTORIAL] تم رفع الفيديو وتخزين file_id")
            return
        except Exception as e:
            logger.warning(f"[TUTORIAL] فشل إرسال الفيديو للمستخدم {user_id}: {e}")

    # ── احتياطي: أرسل الرابط
    try:
        await bot.send_message(
            user_id,
            f"{caption}\n\n{_TUTORIAL_URL}",
            disable_web_page_preview=False,
        )
    except Exception as e:
        logger.warning(f"[TUTORIAL] فشل الاحتياطي للمستخدم {user_id}: {e}")


def register_chat_member_handlers(dp, bot):

    @dp.my_chat_member()
    async def on_my_chat_member_update(event: ChatMemberUpdated):
        old_status = event.old_chat_member.status if event.old_chat_member else None
        new_status = event.new_chat_member.status if event.new_chat_member else None

        chat_id = event.chat.id
        chat_type = event.chat.type

        if chat_type in ("group", "supergroup", "channel"):
            old_member = event.old_chat_member
            new_member = event.new_chat_member

            def _is_in_chat(member) -> bool:
                member_status = getattr(member, "status", None)
                if member_status in ("member", "administrator", "creator"):
                    return True
                return (
                    member_status == "restricted"
                    and bool(getattr(member, "is_member", False))
                )

            old_is_active = _is_in_chat(old_member)
            new_is_active = _is_in_chat(new_member)
            is_new_installation = new_is_active and not old_is_active
            try:
                await sync_bot_membership(
                    chat_id=chat_id,
                    chat_type=chat_type,
                    title=event.chat.title,
                    username=getattr(event.chat, "username", None),
                    status=str(new_status or "unknown"),
                    is_active=new_is_active,
                    is_new_installation=is_new_installation,
                    added_by_user_id=(
                        event.from_user.id
                        if is_new_installation and event.from_user else None
                    ),
                    added_by_username=(
                        event.from_user.username
                        if is_new_installation and event.from_user else None
                    ),
                )
            except Exception:
                logger.exception(
                    "[BOT INSTALLATION TRACKING] Could not update chat %s",
                    chat_id,
                )

        if chat_type in ['group', 'supergroup']:
            if new_status in ['kicked', 'left', 'restricted']:
                await delete_group(chat_id)
                clear_cache("groups")
                clear_cache("groups_count")
                clear_cache("active_groups_count")
                logger.info(f"[BOT REMOVED] Group {chat_id} - Status: {new_status}")
                await _notify_owner_bot_removed(bot, event.chat, event.from_user, "group")

            elif new_status == 'member' and old_status in ['kicked', 'left', 'restricted', None]:
                # أُضيف عضواً عادياً — يرسل رسالة طلب الترقية ويبقى منتظراً
                logger.info(f"[BOT ADDED AS MEMBER] Group {chat_id} - {event.chat.title}")
                await _notify_owner_bot_added(bot, event.chat, event.from_user, "group", has_admin=False)
                try:
                    await bot.send_message(
                        chat_id,
                        _NO_ADMIN_TEXT,
                        parse_mode="HTML",
                    )
                except Exception as e:
                    _e = str(e).lower()
                    if "not a member" in _e or "forbidden" in _e:
                        logger.debug(f"[NO ADMIN MSG] البوت غير موجود في {chat_id} — تجاهل")
                    elif "topic must be specified" in _e or "channel direct messages" in _e:
                        # Group has Topics/Forum mode enabled — retry on the General topic (thread 1).
                        try:
                            await bot.send_message(
                                chat_id,
                                _NO_ADMIN_TEXT,
                                parse_mode="HTML",
                                message_thread_id=1,
                            )
                        except Exception as e2:
                            logger.debug(f"[NO ADMIN MSG] فشل إرسال رسالة الترقية في الموضوع العام {chat_id}: {e2}")
                    else:
                        logger.warning(f"[NO ADMIN MSG] فشل إرسال رسالة الترقية في {chat_id}: {e}")

            elif new_status == 'administrator':
                if old_status in ['kicked', 'left', 'restricted', None]:
                    # أُضيف مشرفاً مباشرة — يرسل رسالة ترحيب في المجموعة
                    await save_group(chat_id, event.chat.title, chat_type)
                    logger.info(f"[BOT ADDED AS ADMIN] Group {chat_id} - {event.chat.title}")
                    await _notify_owner_bot_added(bot, event.chat, event.from_user, "group", has_admin=True)
                    await _send_group_welcome(bot, chat_id)
                    if event.from_user:
                        await _send_tutorial_to_adder(bot, event.from_user.id, event.chat.title or "المجموعة", "group")
                elif old_status == 'member':
                    # رُفِّع من عضو إلى مشرف — يرسل رسالة ترحيب الآن
                    await save_group(chat_id, event.chat.title, chat_type)
                    logger.info(f"[BOT PROMOTED] Group {chat_id} - {event.chat.title}")
                    await _notify_owner_bot_added(bot, event.chat, event.from_user, "group", has_admin=True, promoted=True)
                    await _send_group_welcome(bot, chat_id)
                    if event.from_user:
                        await _send_tutorial_to_adder(bot, event.from_user.id, event.chat.title or "المجموعة", "group")

        elif chat_type == 'channel':
            if new_status == 'administrator':
                channel_username = event.chat.username
                channel_title = event.chat.title or f"ID: {chat_id}"
                logger.info(f"[BOT ADDED TO CHANNEL] Channel {chat_id} | from_user={event.from_user}")

                # إرسال رسالة الترحيب في القناة (لا تحتاج from_user)
                await _send_channel_welcome(bot, chat_id)

                if event.from_user:
                    user_id = event.from_user.id
                    await link_channel(user_id, chat_id, channel_title, channel_username)
                    await _notify_owner_bot_added(bot, event.chat, event.from_user, "channel", has_admin=True)

                    try:
                        from SCR.handlers.channel_manager import _channel_manage_text, _channel_manage_kb
                        ch = {
                            "user_id": user_id,
                            "channel_id": chat_id,
                            "title": channel_title,
                            "username": channel_username,
                            "kick_leavers": False,
                        }
                        await bot.send_message(
                            user_id,
                            "✅ <b>تم ربط القناة بنجاح!</b>\n\n"
                            + _channel_manage_text(ch),
                            reply_markup=_channel_manage_kb(ch),
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        logger.warning(f"لم يتم إرسال لوحة الإدارة للمستخدم {user_id}: {e}")
                    await _send_tutorial_to_adder(bot, user_id, channel_title, "channel")

            elif new_status in ['kicked', 'left'] and old_status == 'administrator':
                logger.info(f"[BOT REMOVED FROM CHANNEL] Channel {chat_id}")
                await _notify_owner_bot_removed(bot, event.chat, event.from_user, "channel")

        elif chat_type == 'private':
            if event.from_user is None:
                return
            user_id = event.from_user.id

            if new_status in ['kicked', 'left']:
                await mark_user_blocked(user_id, is_blocked=True)
                clear_cache("users")
                clear_cache("blocked_count")
                logger.info(f"[USER BLOCKED BOT] User {user_id} blocked the bot")

            elif new_status == 'member' and old_status in ['kicked', 'left']:
                await mark_user_blocked(user_id, is_blocked=False)
                clear_cache("users")
                clear_cache("blocked_count")
                logger.info(f"[USER UNBLOCKED BOT] User {user_id} unblocked the bot")

    @dp.chat_member()
    async def on_chat_member_update(event: ChatMemberUpdated):
        """مراقبة انضمام ومغادرة الأعضاء للقنوات وتطبيق إعدادات التحكم تلقائياً."""
        if event.chat.type != 'channel':
            return

        old_status = event.old_chat_member.status if event.old_chat_member else None
        new_status = event.new_chat_member.status if event.new_chat_member else None
        channel_id = event.chat.id
        member_user = event.new_chat_member.user if event.new_chat_member else None

        # ── مشترك جديد 👋 ──────────────────────────────────────
        if new_status == 'member' and old_status in ('left', 'kicked', None):
            if member_user and not member_user.is_bot:
                ch = await get_channel_info(channel_id)
                if ch and ch.get("welcome_enabled") and ch.get("welcome_msg"):
                    name = member_user.full_name or "عضو"
                    chan_title = ch.get("title") or "القناة"
                    msg_text = ch["welcome_msg"].replace("{name}", name).replace("{channel_name}", chan_title)
                    mention = f'<a href="tg://user?id={member_user.id}">{html.escape(name)}</a>'
                    try:
                        await bot.send_message(
                            channel_id,
                            f"👋 {mention}\n{msg_text}",
                            parse_mode="HTML",
                        )
                        logger.info(f"[WELCOME] أُرسلت رسالة ترحيب في {channel_id} للعضو {member_user.id}")
                    except Exception as e:
                        logger.warning(f"[WELCOME] فشل إرسال رسالة ترحيب في {channel_id}: {e}")
            return

        # نتجاهل حدث "kicked" الناتج عن ban_chat_member نفسه
        if old_status == 'left' and new_status == 'kicked':
            return

        # نتجاهل رفع الحظر من المشرف (kicked → left) حتى لا يعيد البوت الحظر
        if old_status == 'kicked' and new_status == 'left':
            return

        if new_status not in ('left', 'kicked'):
            return

        # نتأكد أن الشخص كان عضواً فعلاً (وليس مجرد انتقال حالة إدارية)
        if old_status not in ('member', 'administrator', 'creator'):
            return

        if not member_user or member_user.is_bot:
            return

        ch = await get_channel_info(channel_id)
        if not ch:
            return

        name = member_user.full_name or "مجهول"
        mention = f'<a href="tg://user?id={member_user.id}">{html.escape(name)}</a>'

        # ── حظر المغادرين 🚫 ──────────────────────────────────
        if ch.get("kick_leavers"):
            try:
                await bot.ban_chat_member(channel_id, member_user.id)
                await increment_kicked_count(channel_id)
                await add_kicked_user(channel_id, member_user.id,
                                      member_user.username, member_user.first_name)
                logger.info(f"[BAN LEAVER] Banned {member_user.id} from channel {channel_id}")
                try:
                    await bot.send_message(
                        channel_id,
                        f"🚫 غادر {mention} القناة وتم <b>حظره</b> منها تلقائياً.",
                        parse_mode="HTML",
                    )
                except Exception as notify_err:
                    logger.warning(f"[BAN LEAVER] فشل إرسال إشعار {channel_id}: {notify_err}")
            except Exception as e:
                err_str = str(e)
                # إذا البوت ليس مشرفاً — سجّل كـ debug فقط (ليس warning)
                if "not enough rights" in err_str or "not enough rights to restrict" in err_str:
                    logger.debug(f"[BAN LEAVER] البوت غير مشرف في {channel_id} — تجاهل الحظر")
                elif "Forbidden" in err_str or "kicked" in err_str:
                    logger.debug(f"[BAN LEAVER] البوت خارج القناة {channel_id}: {e}")
                else:
                    logger.warning(f"[BAN LEAVER] Failed to ban {member_user.id} from {channel_id}: {e}")

        # ── رسالة الوداع 🚪 ────────────────────────────────────
        elif ch.get("farewell_enabled") and ch.get("farewell_msg"):
            chan_title = ch.get("title") or "القناة"
            farewell = ch["farewell_msg"].replace("{name}", name).replace("{channel_name}", chan_title)
            _farewell_text = f"🚪 {mention}\n{farewell}"
            try:
                await bot.send_message(channel_id, _farewell_text, parse_mode="HTML")
                logger.info(f"[FAREWELL] أُرسلت رسالة وداع في {channel_id}")
            except Exception as e:
                _e = str(e).lower()
                if "topic must be specified" in _e or "channel direct messages" in _e:
                    try:
                        await bot.send_message(channel_id, _farewell_text, parse_mode="HTML", message_thread_id=1)
                        logger.info(f"[FAREWELL] أُرسلت رسالة وداع (الموضوع العام) في {channel_id}")
                    except Exception as e2:
                        logger.debug(f"[FAREWELL] فشل الوداع في الموضوع العام {channel_id}: {e2}")
                elif "need administrator rights" in _e or "forbidden" in _e or "not a member" in _e:
                    logger.debug(f"[FAREWELL] البوت بدون صلاحية إرسال في {channel_id} — تجاهل")
                else:
                    logger.warning(f"[FAREWELL] فشل إرسال رسالة وداع في {channel_id}: {e}")
