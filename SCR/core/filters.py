from aiogram import types
from aiogram.filters import BaseFilter


class HasDownloadLink(BaseFilter):
    async def __call__(self, message: types.Message) -> bool:
        if not message.text:
            return False
        text = message.text.strip()
        if text.startswith('/'):
            return False
        if text.isdigit():
            return False
        return False
