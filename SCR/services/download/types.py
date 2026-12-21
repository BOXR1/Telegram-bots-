"""أنواع البيانات وLogger صامت لـ yt-dlp."""

import os
import shutil
from dataclasses import dataclass, field


class _SilentYtdlpLogger:
    def debug(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


@dataclass
class DownloadedMedia:
    title: str
    source_url: str
    platform: str
    temp_dir: str
    files: list[str] = field(default_factory=list)

    def cleanup(self) -> None:
        if self.temp_dir and os.path.isdir(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    @property
    def first_file(self) -> str | None:
        return self.files[0] if self.files else None
