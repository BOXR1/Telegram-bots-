"""خادم HTTP بسيط لـhealth-check و metrics."""
import logging
from aiohttp import web

from SCR.core import metrics

logger = logging.getLogger(__name__)


async def _health(_request):
    return web.json_response({"status": "ok", **metrics.snapshot()})


async def _metrics(_request):
    snap = metrics.snapshot()
    lines = [f"# uptime_sec {snap['uptime_sec']}"]
    for k, v in snap["counters"].items():
        lines.append(f"bot_counter_{k} {v}")
    for k, v in snap["gauges"].items():
        lines.append(f"bot_gauge_{k} {v}")
    return web.Response(text="\n".join(lines) + "\n", content_type="text/plain")


def build_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/health", _health)
    app.router.add_get("/metrics", _metrics)
    app.router.add_get("/", _health)
    return app


async def start_health_server(port: int = 8000):
    """يشغّل خادم health/metrics في الخلفية."""
    try:
        app = build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", port)
        await site.start()
        logger.info(f"✅ Health server listening on :{port}")
        return runner
    except Exception as e:
        logger.warning(f"⚠️ Health server failed to start: {e}")
        return None
