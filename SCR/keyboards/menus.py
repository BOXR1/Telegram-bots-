from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
import SCR.config as cfg


def btn(text: str, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    """اختصار لإنشاء زر مع دعم الألوان عبر معامل style."""
    if style is not None:
        kwargs["style"] = style
    return InlineKeyboardButton(text=text, **kwargs)


def create_add_to_group_button():
    admin_permissions = "change_info+delete_messages+restrict_members+invite_users+pin_messages+manage_topics+promote_members+manage_video_chats"
    url = f"https://t.me/{cfg.BOT_USERNAME}?startgroup=true&admin={admin_permissions}"
    return btn("أضفني لمجموعتك", style="danger", url=url,
               icon_custom_emoji_id="5397916757333654639")


def create_add_to_channel_button():
    admin_permissions = "change_info+post_messages+edit_messages+delete_messages+invite_users"
    url = f"https://t.me/{cfg.BOT_USERNAME}?startchannel=true&admin={admin_permissions}"
    return btn("أضفني لقناتك", style="danger", url=url,
               icon_custom_emoji_id="5397916757333654639")


def create_subscription_keyboard():
    from SCR.utils.subscription import _last_resolved_channel
    active = _last_resolved_channel or cfg.FORCE_CHANNEL
    username = active.lstrip('@')
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [btn("📢 اشترك في القناة", style="primary", url=f"https://t.me/{username}")],
        [btn("تحقق من الاشتراك", style="success", callback_data="check_sub",
             icon_custom_emoji_id="5298780919207844086")]
    ])
    return keyboard


def create_private_games_menu():
    """قائمة الألعاب الفرعية في الخاص — تظهر عند الضغط على زر الألعاب."""
    return InlineKeyboardMarkup(inline_keyboard=[
        # زخرفة — أحمر
        [btn("زخرفة النصوص", style="danger", callback_data="decoration_menu",
             icon_custom_emoji_id="5260271172985065919")],
        # ألعاب — أزرق
        [
            btn("المبارزة", style="primary", callback_data="play_vs_bot_duel",
                icon_custom_emoji_id="5454014806950429357"),
            btn("إكس أو", style="primary", callback_data="play_vs_bot_tictactoe"),
            btn("حجر ورقة مقص", style="primary", callback_data="play_vs_bot_rps",
                icon_custom_emoji_id="5237808360882977239"),
        ],
        [
            btn("❎ إكس أو 8×8", style="primary", callback_data="game_xo8"),
            btn("المحيبس", style="primary", callback_data="play_vs_bot_mahabis",
                icon_custom_emoji_id="5472404692975753822"),
        ],
        [
            btn("🎯 أربعة على التوالي", style="primary", callback_data="game_connectfour"),
        ],
            [
                btn("🤔 لو خيروك", style="primary", callback_data="game_wouldrather"),
            ],
        [
            btn("الدامة", style="primary", callback_data="game_checkers",
                icon_custom_emoji_id="6017355121359327046"),
            btn("برا السالفة؟", style="primary", callback_data="game_spy"),
        ],
        [
            btn("من منا؟", style="primary", callback_data="game_mostlikely",
                icon_custom_emoji_id="5443038326535759644"),
            btn("الغميضة", style="primary", callback_data="game_hideseek",
                icon_custom_emoji_id="5210956306952758910"),
        ],
        [
            btn("أكمل المثل", style="primary", callback_data="game_proverbs",
                icon_custom_emoji_id="5382360961313152917"),
            btn("غيمة الإيموجي", style="primary", callback_data="game_ghayma"),
        ],
        [
            btn("لعبة الذاكرة", style="primary", callback_data="game_memory",
                icon_custom_emoji_id="5116380246626534280"),
            btn("ترتيب الكلمات", style="primary", callback_data="game_scramble"),
            btn("اختبار الذكاء", style="primary", callback_data="game_quiz",
                icon_custom_emoji_id="5226639745106330551"),
        ],
        [
            btn("الألغاز", style="primary", callback_data="game_riddle",
                icon_custom_emoji_id="5215329773366025981"),
            btn("ترجمة الكلمات", style="primary", callback_data="game_translation",
                icon_custom_emoji_id="5229059314932528805"),
            btn("تحدي الرياضيات", style="primary", callback_data="game_math",
                icon_custom_emoji_id="5229064374403998351"),
        ],
        [
            btn("الحروف المتقاطعة", style="primary", callback_data="game_crossword",
                icon_custom_emoji_id="5334882760735598374"),
            btn("من سيربح المليون", style="primary", callback_data="game_millionaire",
                icon_custom_emoji_id="4965219701572503640"),
            btn("الأسرع", style="primary", callback_data="game_speed_typing",
                icon_custom_emoji_id="5456140674028019486"),
        ],
        [
            btn("الهدف السريع", style="primary", callback_data="game_quickdraw",
                icon_custom_emoji_id="5350460637182993292"),
            btn("تخمين الأكواب", style="primary", callback_data="game_cups",
                icon_custom_emoji_id="5370775909802449577"),
            btn("خمن العلم", style="primary", callback_data="game_flag",
                icon_custom_emoji_id="5411285332668720752"),
        ],
        [
            btn("كاشف الألغام", style="primary", callback_data="game_minesweeper",
                icon_custom_emoji_id="5226813248900187912"),
            btn("حيوان جماد", style="primary", callback_data="game_animaljamad",
                icon_custom_emoji_id="5257987903945986017"),
            btn("الكلمة المختلفة", style="primary", callback_data="game_odd_word",
                icon_custom_emoji_id="5188217332748527444"),
        ],
        [
            btn("خمّن الطبخة", style="primary", callback_data="game_guess_dish",
                icon_custom_emoji_id="5452069934089641166"),
        ],
        # ملفي أحمر + رجوع أحمر
        [
            btn("ملفي", style="danger", callback_data="my_profile",
                icon_custom_emoji_id="5974038293120027938"),
            btn("🔙 رجوع", style="danger", callback_data="main_menu"),
        ],
    ])


def create_main_menu(is_private_chat=False, has_channel=False):
    if is_private_chat:
        rows = [
            [btn("الألعاب والزخرفة", style="primary", callback_data="private_games_menu",
                 icon_custom_emoji_id="5350737782832644198")],
            [
                create_add_to_group_button(),
                create_add_to_channel_button(),
            ],
        ]
        if has_channel:
            rows.append([
                btn("إدارة قناتي", style="primary", callback_data="chm_panel",
                    icon_custom_emoji_id="5424818078833715060"),
            ])
        rows.append([
            btn("الترتيب", style="primary", callback_data="leaderboard_menu",
                icon_custom_emoji_id="6046315703584168563"),
            btn("تبرع للبوت", style="primary", callback_data="donate_menu",
                icon_custom_emoji_id="5819098898400026112"),
        ])
        rows.append([
            btn("ألعاب خاصة بالقنوات", style="danger",
                callback_data="channel_inline_games_menu",
                icon_custom_emoji_id="5424818078833715060"),
        ])
        rows.append([
            btn("المساعدة", style="danger", callback_data="help_menu",
                icon_custom_emoji_id="5436113877181941026"),
        ])
        keyboard = InlineKeyboardMarkup(inline_keyboard=rows)
    else:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [btn("─────── ألعاب جماعية 👥 ───────", style="danger", callback_data="noop")],
            [
                btn("المبارزة", style="primary", callback_data="game_duel",
                    icon_custom_emoji_id="5454014806950429357"),
                btn("إكس أو", style="primary", callback_data="game_tictactoe"),
                btn("حجر ورقة مقص", style="primary", callback_data="game_rps",
                    icon_custom_emoji_id="5237808360882977239"),
            ],
            [
                btn("إكس أو 8×8", style="primary", callback_data="game_xo8"),
                btn("المحيبس", style="primary", callback_data="game_mahabis",
                    icon_custom_emoji_id="5472404692975753822"),
            ],
            [
                btn("🎯 أربعة على التوالي", style="primary",
                    callback_data="game_connectfour"),
            ],
            [
                btn("🤔 لو خيروك", style="primary",
                    callback_data="game_wouldrather"),
            ],
            [
                btn("الدامة", style="primary", callback_data="game_checkers",
                    icon_custom_emoji_id="6017355121359327046"),
                btn("برا السالفة؟", style="primary", callback_data="game_spy"),
            ],
            [
                btn("من منا؟", style="primary", callback_data="game_mostlikely",
                    icon_custom_emoji_id="5443038326535759644"),
                btn("الغميضة", style="primary", callback_data="game_hideseek",
                    icon_custom_emoji_id="5210956306952758910"),
            ],
            [
                btn("أكمل المثل", style="primary", callback_data="game_proverbs",
                    icon_custom_emoji_id="5382360961313152917"),
                btn("غيمة الإيموجي", style="primary", callback_data="game_ghayma"),
            ],
            [btn("─────── ألعاب فردية 🎮 ───────", style="danger", callback_data="noop")],
            [
                btn("لعبة الذاكرة", style="primary", callback_data="game_memory",
                    icon_custom_emoji_id="5116380246626534280"),
                btn("ترتيب الكلمات", style="primary", callback_data="game_scramble"),
                btn("اختبار الذكاء", style="primary", callback_data="game_quiz",
                    icon_custom_emoji_id="5226639745106330551"),
            ],
            [
                btn("الألغاز", style="primary", callback_data="game_riddle",
                    icon_custom_emoji_id="5215329773366025981"),
                btn("ترجمة الكلمات", style="primary", callback_data="game_translation",
                    icon_custom_emoji_id="5229059314932528805"),
                btn("تحدي الرياضيات", style="primary", callback_data="game_math",
                    icon_custom_emoji_id="5229064374403998351"),
            ],
            [
                btn("الحروف المتقاطعة", style="primary", callback_data="game_crossword",
                    icon_custom_emoji_id="5334882760735598374"),
                btn("من سيربح المليون", style="primary", callback_data="game_millionaire",
                    icon_custom_emoji_id="4965219701572503640"),
                btn("الأسرع", style="primary", callback_data="game_speed_typing",
                    icon_custom_emoji_id="5456140674028019486"),
            ],
            [
                btn("الهدف السريع", style="primary", callback_data="game_quickdraw",
                    icon_custom_emoji_id="5350460637182993292"),
                btn("تخمين الأكواب", style="primary", callback_data="game_cups",
                    icon_custom_emoji_id="5370775909802449577"),
                btn("خمن العلم", style="primary", callback_data="game_flag",
                    icon_custom_emoji_id="5411285332668720752"),
            ],
            [
                btn("كاشف الألغام", style="primary", callback_data="game_minesweeper",
                    icon_custom_emoji_id="5226813248900187912"),
                btn("حيوان جماد", style="primary", callback_data="game_animaljamad",
                    icon_custom_emoji_id="5257987903945986017"),
                btn("الكلمة المختلفة", style="primary", callback_data="game_odd_word",
                    icon_custom_emoji_id="5188217332748527444"),
            ],
            [
                btn("خمّن الطبخة", style="primary", callback_data="game_guess_dish",
                    icon_custom_emoji_id="5452069934089641166"),
            ],
            [
                btn("لوحة الترتيب", style="primary", callback_data="leaderboard_menu",
                    icon_custom_emoji_id="6046315703584168563"),
                btn("ملفي", style="primary", callback_data="my_profile",
                    icon_custom_emoji_id="5974038293120027938"),
            ],
            [
                btn("ألعاب خاصة بالقنوات", style="danger",
                    callback_data="channel_inline_games_menu",
                    icon_custom_emoji_id="5424818078833715060"),
            ],
            [
                btn("المساعدة", style="danger", callback_data="help_menu",
                    icon_custom_emoji_id="5436113877181941026"),
            ],
        ])
    return keyboard


def create_help_menu():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [btn("📹 فيديو شرح البوت", style="danger", callback_data="send_tutorial_video")],
        [btn("الأوامر والتحكم", style="success", callback_data="help_commands",
             icon_custom_emoji_id="5334882760735598374")],
        [btn("العودة للقائمة", style="danger", callback_data="main_menu",
             icon_custom_emoji_id="5253997076169115797")]
    ])
    return keyboard


def create_admin_panel():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            btn("الإحصائيات", style="primary", callback_data="admin_stats",
                icon_custom_emoji_id="5431577498364158238")
        ],
        [
            btn("الألعاب الأكثر لعباً", style="primary", callback_data="admin_games_stats",
                icon_custom_emoji_id="5384285540453476355")
        ],
        [
            btn("🗓️ سجل المواسم", style="primary", callback_data="admin_seasons_log")
        ],
        [
            btn("🩺 الصحة التقنية", style="primary", callback_data="admin_health")
        ],
        [
            btn("🔍 البحث عن مستخدم بالـ ID", style="primary",
                callback_data="admin_user_lookup")
        ],
        [
            btn("إعدادات التحميل", style="primary", callback_data="dl_settings",
                icon_custom_emoji_id="5253997076169115797")
        ],
        [
            btn("بث للمستخدمين", style="primary", callback_data="admin_broadcast_users",
                icon_custom_emoji_id="5433614747381538714"),
            btn("بث للمجموعات", style="primary", callback_data="admin_broadcast_groups",
                icon_custom_emoji_id="5433614747381538714")
        ],
        [
            btn("بث + تثبيت للمجموعات", style="primary", callback_data="admin_broadcast_groups_pin",
                icon_custom_emoji_id="5433614747381538714")
        ],
        [
            btn("بث للجميع", style="primary", callback_data="admin_broadcast_all",
                icon_custom_emoji_id="5433614747381538714"),
            btn("بث + تثبيت للجميع", style="primary", callback_data="admin_broadcast_all_pin",
                icon_custom_emoji_id="5433614747381538714")
        ],
        [
            btn("بث استطلاع رأي", style="primary", callback_data="admin_broadcast_poll",
                icon_custom_emoji_id="5431577498364158238")
        ],
        [
            btn("⏸️ إلغاء البث", style="danger", callback_data="admin_cancel_broadcast")
        ],
        [
            btn("📢 الاشتراك الإجباري", style="primary", callback_data="admin_force_sub")
        ],
        [
            btn("تخصيص رابط صارحني", style="primary", callback_data="admin_custom_link",
                icon_custom_emoji_id="5449380056201697322")
        ],
        [
            btn("استخراج ID إيموجي/ملصق", style="primary", callback_data="admin_emoji_extractor",
                icon_custom_emoji_id="5431456208487716895")
        ],
        [
            btn("المساعدة", style="primary", callback_data="admin_help",
                icon_custom_emoji_id="5436113877181941026")
        ]
    ])
    return keyboard


def create_play_with_bot_menu():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [btn("المبارزة", style="primary", callback_data="play_vs_bot_duel",
             icon_custom_emoji_id="5454014806950429357")],
        [
            btn("إكس أو", style="primary", callback_data="play_vs_bot_tictactoe"),
            btn("حجر ورقة مقص", style="primary", callback_data="play_vs_bot_rps",
                icon_custom_emoji_id="5237808360882977239")
        ],
        [btn("المحيبس", style="primary", callback_data="play_vs_bot_mahabis",
             icon_custom_emoji_id="5472404692975753822")],
        [btn("🔙 القائمة", style="danger", callback_data="main_menu")]
    ])
    return keyboard


def create_online_games_menu():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [btn("المبارزة", style="primary", callback_data="select_mode_duel",
             icon_custom_emoji_id="5454014806950429357")],
        [
            btn("إكس أو", style="primary", callback_data="select_mode_tictactoe"),
            btn("حجر ورقة مقص", style="primary", callback_data="select_mode_rps",
                icon_custom_emoji_id="5237808360882977239")
        ],
        [
            btn("المحيبس", style="primary", callback_data="select_mode_mahabis",
                icon_custom_emoji_id="5472404692975753822")
        ],
        [btn("الهدف السريع", style="primary", callback_data="select_mode_quickdraw",
             icon_custom_emoji_id="5350460637182993292")],
        [btn("الدامة", style="primary", callback_data="select_mode_checkers",
             icon_custom_emoji_id="5411520005386806155")],
        [btn("🔙 العودة", style="danger", callback_data="main_menu",
             icon_custom_emoji_id="5253997076169115797")]
    ])
    return keyboard


def create_game_mode_menu(game_type: str):
    from SCR.utils.helpers import AI_SUPPORTED_GAMES

    if game_type in AI_SUPPORTED_GAMES:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [btn("العب ضد البوت", style="primary", callback_data=f"play_vs_bot_{game_type}",
                 icon_custom_emoji_id="5372981976804366741")],
            [btn("العب مع لاعبين آخرين", style="primary", callback_data=f"play_vs_players_{game_type}",
                 icon_custom_emoji_id="5453957997418004470")],
            [btn("🔙 العودة", style="danger", callback_data="online_games_menu",
                 icon_custom_emoji_id="5253997076169115797")]
        ])
    else:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [btn("العب مع لاعبين آخرين", style="primary", callback_data=f"play_vs_players_{game_type}",
                 icon_custom_emoji_id="5453957997418004470")],
            [btn("🔙 العودة", style="danger", callback_data="online_games_menu",
                 icon_custom_emoji_id="5253997076169115797")]
        ])
    return keyboard


def create_waiting_keyboard(game_type: str):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [btn("إلغاء البحث", style="danger", callback_data=f"cancel_queue_{game_type}",
             icon_custom_emoji_id="5454350746407419714")]
    ])
    return keyboard
