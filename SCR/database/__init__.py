"""
وحدة قاعدة البيانات - تُصدّر جميع الدوال للاستخدام المباشر
"""

from SCR.database.pool import (
    DatabasePool,
    get_db_pool,
    get_from_cache,
    set_cache,
    clear_cache,
    db_retry,
    SQL_QUERIES,
)

from SCR.database.schema import init_database
from SCR.database.migrations import run_migrations

from SCR.database.users import (
    save_user,
    get_all_users,
    get_users_count,
    delete_user,
    mark_user_blocked,
    is_user_blocked,
    get_blocked_users_count,
    get_user_info,
    get_user_by_username,
)

from SCR.database.groups import (
    save_group,
    get_all_groups,
    get_groups_count,
    get_active_groups_count,
    delete_group,
    get_group_settings,
    set_group_setting,
    increment_message_count,
    get_daily_activity,
    get_all_report_groups,
    cleanup_old_activity,
)

from SCR.database.stats import (
    update_game_stats,
    get_user_stats,
    award_points,
    get_global_leaderboard,
    get_game_leaderboard,
    get_user_rank,
    reset_monthly_leaderboard,
    get_leaderboard_with_user_rank,
    get_user_seasons_count,
    get_user_season_history,
    get_all_seasons_with_champions,
)

from SCR.database.suggestions import (
    save_suggestion,
    get_suggestion_by_owner_message,
    mark_suggestion_replied,
)

from SCR.database.channels import (
    link_channel,
    get_user_channels,
    get_channels_count,
    get_channel_info,
    get_channel_owner,
    set_kick_leavers,
    unlink_channel,
    get_kick_leavers_channels,
    increment_kicked_count,
    set_forward_confess,
    get_channels_with_forward_confess,
)

__all__ = [
    "DatabasePool", "get_db_pool", "get_from_cache", "set_cache", "clear_cache",
    "db_retry", "SQL_QUERIES",
    "init_database", "run_migrations",
    "save_user", "get_all_users", "get_users_count", "delete_user",
    "mark_user_blocked", "is_user_blocked", "get_blocked_users_count",
    "get_user_info", "get_user_by_username",
    "save_group", "get_all_groups", "get_groups_count", "get_active_groups_count",
    "delete_group", "get_group_settings", "set_group_setting",
    "increment_message_count", "get_daily_activity", "get_all_report_groups",
    "cleanup_old_activity",
    "update_game_stats", "get_user_stats", "award_points",
    "get_global_leaderboard", "get_game_leaderboard", "get_user_rank",
    "reset_monthly_leaderboard", "get_leaderboard_with_user_rank",
    "save_suggestion", "get_suggestion_by_owner_message", "mark_suggestion_replied",
    "link_channel", "get_user_channels", "get_channels_count",
    "get_channel_info", "get_channel_owner",
    "set_kick_leavers", "unlink_channel", "get_kick_leavers_channels",
    "increment_kicked_count", "set_forward_confess", "get_channels_with_forward_confess",
]
