import asyncio
import logging
import zipfile
from io import BytesIO
from typing import Optional, Tuple, Union
from PIL import Image

logger = logging.getLogger(__name__)

TELEGRAM_MAX_SIZE = 50 * 1024 * 1024


def format_file_size(size_bytes: Union[int, float]) -> str:
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.2f} {unit}"
        size_bytes = size_bytes / 1024.0
    return f"{size_bytes:.2f} TB"


async def compress_video(input_data: bytes, target_size_mb: int = 48) -> Optional[bytes]:
    """ضغط الفيديو باستخدام FFmpeg (async)"""
    try:
        logger.info(f"🎬 بدء ضغط الفيديو: {format_file_size(len(input_data))}")

        process = await asyncio.create_subprocess_exec(
            'ffmpeg',
            '-hide_banner',
            '-loglevel', 'error',
            '-i', 'pipe:0',
            '-c:v', 'libx264',
            '-preset', 'ultrafast',
            '-crf', '28',
            '-c:a', 'aac',
            '-b:a', '64k',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-f', 'mp4',
            '-y',
            'pipe:1',
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout_data, stderr_data = await asyncio.wait_for(
                process.communicate(input_data), timeout=600
            )
        except asyncio.TimeoutError:
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            logger.error("❌ انقطع الاتصال أثناء ضغط الفيديو")
            return None

        if process.returncode != 0:
            logger.error(f"❌ خطأ في ضغط الفيديو: {stderr_data.decode('utf-8', errors='ignore')[:200]}")
            return None

        logger.info(f"✅ تم ضغط الفيديو: {format_file_size(len(input_data))} → {format_file_size(len(stdout_data))}")
        return stdout_data

    except Exception as e:
        logger.error(f"❌ خطأ في ضغط الفيديو: {e}")
        return None


async def compress_audio(input_data: bytes, target_bitrate: str = '64k') -> Optional[bytes]:
    """ضغط الصوت باستخدام FFmpeg - إخراج MP3 (async)"""
    try:
        logger.info(f"🎵 بدء ضغط الصوت: {format_file_size(len(input_data))}")

        process = await asyncio.create_subprocess_exec(
            'ffmpeg',
            '-hide_banner',
            '-loglevel', 'error',
            '-i', 'pipe:0',
            '-c:a', 'libmp3lame',
            '-b:a', target_bitrate,
            '-ar', '44100',
            '-f', 'mp3',
            '-y',
            'pipe:1',
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout_data, stderr_data = await asyncio.wait_for(
                process.communicate(input_data), timeout=300
            )
        except asyncio.TimeoutError:
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            logger.error("❌ انقطع الاتصال أثناء ضغط الصوت")
            return None

        if process.returncode != 0:
            logger.error(f"❌ خطأ في ضغط الصوت: {stderr_data.decode('utf-8', errors='ignore')[:200]}")
            return None

        logger.info(f"✅ تم ضغط الصوت: {format_file_size(len(input_data))} → {format_file_size(len(stdout_data))}")
        return stdout_data

    except Exception as e:
        logger.error(f"❌ خطأ في ضغط الصوت: {e}")
        return None


def compress_image(input_data: bytes, quality: int = 75, max_size: int = 1024) -> Optional[bytes]:
    """ضغط الصورة باستخدام PIL (sync — لا تحتاج subprocess)"""
    try:
        logger.info(f"🖼️  بدء ضغط الصورة: {format_file_size(len(input_data))}")

        img = Image.open(BytesIO(input_data))
        img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

        output = BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
        compressed_data = output.getvalue()

        logger.info(f"✅ تم ضغط الصورة: {format_file_size(len(input_data))} → {format_file_size(len(compressed_data))}")
        return compressed_data

    except Exception as e:
        logger.error(f"❌ خطأ في ضغط الصورة: {e}")
        return None


def compress_files_to_zip(files: dict) -> Optional[bytes]:
    """ضغط عدة ملفات إلى ملف ZIP"""
    try:
        logger.info(f"📦 بدء ضغط {len(files)} ملفات إلى ZIP")
        total_size = sum(len(data) for data in files.values())
        logger.info(f"الحجم الإجمالي قبل الضغط: {format_file_size(total_size)}")

        zip_buffer = BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for filename, file_data in files.items():
                zip_file.writestr(filename, file_data)

        compressed_data = zip_buffer.getvalue()
        logger.info(f"✅ تم ضغط الملفات: {format_file_size(total_size)} → {format_file_size(len(compressed_data))}")
        return compressed_data

    except Exception as e:
        logger.error(f"❌ خطأ في ضغط ملفات ZIP: {e}")
        return None


async def auto_compress_file(file_data: bytes, filename: str = "", file_type: Optional[str] = None) -> Tuple[bytes, str]:
    """ضغط الملف تلقائياً حسب نوعه (async)"""
    if file_type is None and filename:
        ext = filename.split('.')[-1].lower()
        file_type = ext

    if not file_type or len(file_data) < 4:
        return file_data, "unknown"

    file_type = file_type.lower()

    if file_type in ['mp4', 'avi', 'mov', 'mkv', 'flv', 'wmv', 'webm', 'm4v']:
        logger.info(f"🎬 اكتشف ملف فيديو: {filename}")
        compressed = await compress_video(file_data)
        if compressed and len(compressed) < len(file_data):
            return compressed, file_type

    elif file_type in ['mp3', 'wav', 'aac', 'flac', 'ogg', 'm4a', 'wma']:
        logger.info(f"🎵 اكتشف ملف صوت: {filename}")
        compressed = await compress_audio(file_data)
        if compressed and len(compressed) < len(file_data):
            return compressed, 'mp3'

    elif file_type in ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'tiff']:
        logger.info(f"🖼️  اكتشف ملف صورة: {filename}")
        compressed = compress_image(file_data)
        if compressed and len(compressed) < len(file_data):
            return compressed, 'jpg'

    logger.info(f"📝 ملف {file_type} لا يحتاج ضغط")
    return file_data, file_type


def check_file_needs_compression(file_size: int, file_type: Optional[str] = None) -> bool:
    if file_size > TELEGRAM_MAX_SIZE:
        return True
    if file_type:
        file_type = file_type.lower()
        compressible_types = [
            'mp4', 'avi', 'mov', 'mkv', 'flv', 'wmv', 'webm', 'm4v',
            'mp3', 'wav', 'aac', 'flac', 'ogg', 'm4a', 'wma',
            'jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'tiff'
        ]
        return file_type in compressible_types
    return False


def get_compression_info(original_size: int, compressed_size: int) -> str:
    if compressed_size == 0:
        return "❌ فشل الضغط"
    ratio = (1 - compressed_size / original_size) * 100
    return f"تم توفير {ratio:.1f}% ({format_file_size(original_size)} → {format_file_size(compressed_size)})"
