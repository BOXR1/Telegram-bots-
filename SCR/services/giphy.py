from __future__ import annotations
import aiohttp
import logging
import random
from SCR.config import GIPHY_API_KEY

WIN_SEARCH_TERMS = ["win celebration", "victory dance", "happy celebration", "congratulations", "winner", "success"]
LOSE_SEARCH_TERMS = ["sad", "lose game", "try again", "better luck", "disappointed", "game over"]

FALLBACK_WIN_GIFS = [
    "https://media.giphy.com/media/g9582DNuQppxC/giphy.gif",
    "https://media.giphy.com/media/3o6fJ1BM7R2EBRDnxK/giphy.gif",
    "https://media.giphy.com/media/26u4cqiYI30juCOGY/giphy.gif",
    "https://media.giphy.com/media/xT0xezQGU5xCDJuCPe/giphy.gif",
    "https://media.giphy.com/media/3oz8xRF0v9WMAUVLNK/giphy.gif",
    "https://media.giphy.com/media/artj92V8o75VPL7AeQ/giphy.gif",
    "https://media.giphy.com/media/l0MYt5jPR6QX5pnqM/giphy.gif",
    "https://media.giphy.com/media/26BRBKqUiq586bRVm/giphy.gif",
]

FALLBACK_LOSE_GIFS = [
    "https://media.giphy.com/media/d2lcHJTG5Tscg/giphy.gif",
    "https://media.giphy.com/media/OPU6wzx8JrHna/giphy.gif",
    "https://media.giphy.com/media/3o7TKqnN349PBUtGFO/giphy.gif",
    "https://media.giphy.com/media/l2JhtKtDWYNKdRpoA/giphy.gif",
    "https://media.giphy.com/media/3o6wrebnKWmvx4ZBio/giphy.gif",
    "https://media.giphy.com/media/26ybwvTX4DTkwst6U/giphy.gif",
    "https://media.giphy.com/media/BEob5qwFkSJ7G/giphy.gif",
    "https://media.giphy.com/media/3o7btYLAW7doynq3p6/giphy.gif",
]

async def search_gif(query: str, limit: int = 10) -> str | None:
    if not GIPHY_API_KEY:
        return None
        
    url = f"https://api.giphy.com/v1/gifs/search"
    params = {
        "api_key": GIPHY_API_KEY,
        "q": query,
        "limit": limit,
        "rating": "pg"
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=5) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get("data") and len(data["data"]) > 0:
                        gif = random.choice(data["data"])
                        return gif["images"]["original"]["url"]
    except Exception as e:
        logging.getLogger(__name__).debug(f"خطأ في البحث عن GIF: {e}")
    
    return None

async def get_win_gif() -> str | None:
    if GIPHY_API_KEY:
        query = random.choice(WIN_SEARCH_TERMS)
        gif = await search_gif(query)
        if gif:
            return gif
    return random.choice(FALLBACK_WIN_GIFS)

async def get_lose_gif() -> str | None:
    if GIPHY_API_KEY:
        query = random.choice(LOSE_SEARCH_TERMS)
        gif = await search_gif(query)
        if gif:
            return gif
    return random.choice(FALLBACK_LOSE_GIFS)

async def get_result_gif(is_winner: bool) -> str | None:
    if is_winner:
        return await get_win_gif()
    else:
        return await get_lose_gif()
