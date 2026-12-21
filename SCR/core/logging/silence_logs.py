import logging

# Disable logs from third-party libraries that still print INFO
logging.getLogger("aiogram").setLevel(logging.ERROR)
logging.getLogger("apscheduler").setLevel(logging.ERROR)
logging.getLogger("asyncio").setLevel(logging.ERROR)
