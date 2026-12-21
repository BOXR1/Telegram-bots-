"""تكوين JSON logging اختياري — يُفعّل عبر LOG_FORMAT=json."""
import json
import logging
import sys
import time


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "lvl": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def maybe_install_json_logging():
    import os
    if os.environ.get("LOG_FORMAT", "").lower() == "json":
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(JsonFormatter())
        root = logging.getLogger()
        # نزيل الـhandlers الأخرى لتفادي الازدواجية
        for hh in list(root.handlers):
            if isinstance(hh, logging.StreamHandler):
                root.removeHandler(hh)
        root.addHandler(h)
