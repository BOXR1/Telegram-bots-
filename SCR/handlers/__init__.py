from SCR.handlers.start import register_start_handlers
from SCR.handlers.admin import register_admin_handlers
from SCR.handlers.help import register_help_handlers
from SCR.handlers.leaderboard import register_leaderboard_handlers
from SCR.handlers.online_games import register_online_games_handlers
from SCR.handlers.rematch import register_rematch_handlers
from SCR.handlers.chat_member import register_chat_member_handlers
from SCR.handlers.inline_games import register_inline_games_handlers
from SCR.handlers.download import register_download_handlers
from SCR.handlers.decoration import register_decoration_handlers
from SCR.handlers.group_tools import register_group_tools_handlers
from SCR.handlers.kat import register_kat_handlers
from SCR.handlers.me import register_me_handlers
from SCR.handlers.whisper_stats import register_whisper_stats_handlers
from SCR.handlers.channel_manager import register_channel_manager_handlers
from SCR.handlers.channel_roulette import register_channel_roulette_handlers
from SCR.handlers.donate import register_donate_handlers
from SCR.handlers.games_keywords import register_games_keywords_handlers
from SCR.handlers.profile import register_profile_handlers
from SCR.handlers.developer import register_developer_handlers


def register_all_handlers(dp, bot):
    register_donate_handlers(dp, bot)   # أولوية — pre_checkout يجب أن يُسجَّل أولاً
    register_chat_member_handlers(dp, bot)
    register_start_handlers(dp, bot)
    register_admin_handlers(dp, bot)
    register_help_handlers(dp, bot)
    register_leaderboard_handlers(dp, bot)
    register_online_games_handlers(dp, bot)
    register_rematch_handlers(dp, bot)
    register_inline_games_handlers(dp, bot)
    register_download_handlers(dp, bot)
    register_decoration_handlers(dp, bot)
    register_kat_handlers(dp, bot)
    register_me_handlers(dp, bot)
    register_whisper_stats_handlers(dp, bot)
    register_channel_manager_handlers(dp, bot)
    register_channel_roulette_handlers(dp, bot)
    register_profile_handlers(dp, bot)
    register_games_keywords_handlers(dp, bot)
    register_developer_handlers(dp, bot)


def register_late_handlers(dp, bot):
    register_group_tools_handlers(dp, bot)
