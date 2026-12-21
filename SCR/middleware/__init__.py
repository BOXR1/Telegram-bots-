"""حزمة Middlewares للبوت — كل ميدلوير في ملف مستقل."""

from SCR.middleware.subscription import SubscriptionMiddleware
from SCR.middleware.rate_limit import RateLimitMiddleware
from SCR.middleware.blocked import BlockedUserMiddleware, BlockedUserCallbackMiddleware
from SCR.middleware.errors import ErrorHandlerMiddleware
from SCR.middleware.user_sync import UserSyncMiddleware
from SCR.middleware.watchdog import WatchdogMiddleware

__all__ = [
    "SubscriptionMiddleware",
    "RateLimitMiddleware",
    "BlockedUserMiddleware",
    "BlockedUserCallbackMiddleware",
    "ErrorHandlerMiddleware",
    "UserSyncMiddleware",
    "WatchdogMiddleware",
]
