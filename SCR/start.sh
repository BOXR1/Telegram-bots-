#!/bin/bash
set -e

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}🤖 بوت تيليجرام - إعداد وتشغيل${NC}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

# سحب التحديثات (اختياري)
if [[ -d .git ]] && [[ "${AUTO_PULL:-0}" == "1" ]]; then
    echo -e "${YELLOW}📥 جاري سحب التحديثات من Git...${NC}"
    git pull --ff-only 2>/dev/null || git pull
fi

echo -e "${YELLOW}🧹 تنظيف الكاش لتوفير المساحة...${NC}"
rm -rf "${HOME:-/tmp}/.cache" 2>/dev/null || true
rm -rf ~/.cache/pip 2>/dev/null || true

echo -e "${YELLOW}📦 جاري تثبيت المكتبات بدون كاش...${NC}"

pip install --no-cache-dir -U --quiet \
    "aiogram>=3.0.0" \
    "aiohttp>=3.9.0" \
    "aiosqlite>=0.19.0" \
    "apscheduler>=3.10.0" \
    "arabic-reshaper>=3.0.0" \
    "ffmpeg-python>=0.2.0" \
    "pillow>=10.0.0" \
    "python-bidi>=0.4.2" \
    "requests>=2.31.0" \
    "ujson>=5.8.0" \
    "yt-dlp>=2024.1.1"

# تثبيت اختياري (إذا تحتاجهم فقط)
pip install --no-cache-dir -U --quiet tgcrypto || echo "⚠️ تم تخطي tgcrypto"
pip install --no-cache-dir -U --quiet python-chess || echo "⚠️ تم تخطي python-chess"

REQUIREMENTS_FILE="${REQUIREMENTS_FILE:-requirements.txt}"
if [[ -f "${REQUIREMENTS_FILE}" ]]; then
    pip install --no-cache-dir -U --quiet -r "${REQUIREMENTS_FILE}"
fi

echo -e "${YELLOW}✅ التحقق من المكتبات الأساسية...${NC}"

check_lib() {
    python3 -c "import $1" 2>/dev/null && echo -e "  ${GREEN}✓${NC} $2" || echo -e "  ${RED}✗${NC} $2"
}

check_lib "aiogram"         "aiogram"
check_lib "aiohttp"         "aiohttp"
check_lib "aiosqlite"       "aiosqlite"
check_lib "apscheduler"     "apscheduler"
check_lib "arabic_reshaper" "arabic-reshaper"
check_lib "ffmpeg"          "ffmpeg-python"
check_lib "PIL"             "pillow"
check_lib "bidi"            "python-bidi"
check_lib "requests"        "requests"
check_lib "ujson"           "ujson"
check_lib "yt_dlp"          "yt-dlp"

echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}🚀 جاري تشغيل البوت...${NC}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

MAIN_FILE="${MAIN_FILE:-main.py}"

if [[ -f "${MAIN_FILE}" ]]; then
    exec python3 "${MAIN_FILE}"
else
    echo -e "${RED}❌ لم يتم العثور على ${MAIN_FILE}${NC}"
    exit 1
fi