"""
نظام Cache موحّد — يُستخدم في كل أنحاء المشروع
بديل لأنظمة الـ cache المتفرقة في common.py و database.py
"""

import time
from typing import Any, Callable, Dict, Optional, Tuple


class SimpleCache:
    """
    Cache بسيط بـ TTL قابل للتخصيص.
    آمن للقراءة المتزامنة (asyncio single-threaded).
    """

    def __init__(self, default_ttl: int = 180, max_size: int = 500):
        self._default_ttl = default_ttl
        self._max_size = max_size
        self._data: Dict[str, Tuple[Any, float]] = {}

    def get(self, key: str) -> Optional[Any]:
        entry = self._data.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.time() > expires_at:
            del self._data[key]
            return None
        return value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        if len(self._data) >= self._max_size:
            self._evict()
        ttl = ttl if ttl is not None else self._default_ttl
        self._data[key] = (value, time.time() + ttl)

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def clear(self, prefix: Optional[str] = None) -> None:
        if prefix:
            keys = [k for k in list(self._data.keys()) if k.startswith(prefix)]
            for k in keys:
                del self._data[k]
        else:
            self._data.clear()

    def _evict(self) -> None:
        now = time.time()
        expired = [k for k, (_, exp) in self._data.items() if now > exp]
        for k in expired:
            del self._data[k]
        if len(self._data) >= self._max_size:
            oldest_key = min(self._data, key=lambda k: self._data[k][1])
            del self._data[oldest_key]

    def cleanup_expired(self) -> int:
        now = time.time()
        expired = [k for k, (_, exp) in self._data.items() if now > exp]
        for k in expired:
            del self._data[k]
        return len(expired)

    def __len__(self) -> int:
        return len(self._data)


subscription_cache = SimpleCache(default_ttl=180, max_size=1000)
admin_cache = SimpleCache(default_ttl=120, max_size=500)
private_access_cache = SimpleCache(default_ttl=120, max_size=1000)


def cleanup_all_caches() -> Dict[str, int]:
    return {
        "subscription": subscription_cache.cleanup_expired(),
        "admin": admin_cache.cleanup_expired(),
        "private_access": private_access_cache.cleanup_expired(),
    }
