"""اختبارات مساعد flood-control الموحَّد."""
import asyncio
import unittest
from unittest.mock import MagicMock

from SCR.core.flood_safe import safe_call


class _FakeRetryAfter(Exception):
    def __init__(self, retry_after):
        super().__init__(f"retry_after={retry_after}")
        self.retry_after = retry_after


# نُصلح الاستثناء لمحاكاة TelegramRetryAfter
import SCR.core.flood_safe as fs
fs.TelegramRetryAfter = _FakeRetryAfter
fs.TelegramForbiddenError = type("TelegramForbiddenError", (Exception,), {})
fs.TelegramBadRequest = type("TelegramBadRequest", (Exception,), {})


class TestFloodSafe(unittest.IsolatedAsyncioTestCase):
    async def test_success_no_retry(self):
        async def call():
            return "ok"
        self.assertEqual(await safe_call(call), "ok")

    async def test_retry_then_success(self):
        attempts = {"n": 0}

        async def call():
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise _FakeRetryAfter(0)  # 0 ثانية ⇒ بلا تأخير حقيقي
            return "ok-after-retry"

        result = await safe_call(call, extra_pad=0)
        self.assertEqual(result, "ok-after-retry")
        self.assertEqual(attempts["n"], 2)

    async def test_exhausted_returns_none(self):
        async def call():
            raise _FakeRetryAfter(0)
        result = await safe_call(call, max_retries=1, extra_pad=0)
        self.assertIsNone(result)

    async def test_forbidden_swallowed(self):
        async def call():
            raise fs.TelegramForbiddenError("blocked")
        self.assertIsNone(await safe_call(call))


if __name__ == "__main__":
    unittest.main()
