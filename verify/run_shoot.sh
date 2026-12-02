#!/usr/bin/env bash
# 四段浏览器截图对拍的一键入口：注入用户态 sysroot 库路径与中文字体配置后运行 shoot_ui.py。
# 前置：bash verify/setup_browser_libs.sh（生成 .sysroot、.chrome-bin、fonts.conf）
set -euo pipefail
V=/workspace/verify
export LD_LIBRARY_PATH="$V/.sysroot/usr/lib/x86_64-linux-gnu:$V/.sysroot/lib/x86_64-linux-gnu:$V/.sysroot/usr/lib:$V/.sysroot/lib:$V/.sysroot/usr/lib/x86_64-linux-gnu/pulseaudio${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export FONTCONFIG_FILE="$V/fonts.conf"
# CHROME_BIN 未显式给出时，shoot_ui.py 会读 $V/.chrome-bin 指针
exec "$V/.venv/bin/python" -u "$V/shoot_ui.py" "$@"
