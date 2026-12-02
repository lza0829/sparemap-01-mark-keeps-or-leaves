#!/usr/bin/env bash
# 无 root 环境：从 tuna 的 Debian bookworm 源逐包下载 .deb，解压到 verify/.sysroot，
# 得到可运行的 Debian 官方 Chromium 156 + 全部共享库 + 中文字体；
# 并生成独立 fontconfig 配置。不触碰系统目录、不需要 root。
set -uo pipefail
V=/workspace/verify
APT="$V/apt"
SYS="$V/.sysroot"
DEBS="$V/debs"
mkdir -p "$APT/lists/partial" "$APT/cache/archives/partial" "$APT/sources.list.d" "$DEBS" "$SYS" "$V/.fontconfig-cache"

# 列表已由 setup_browser_libs.sh 第一次运行时 update 好；这里再确保一次（失败不致命）
apt-get -c "$APT/local.conf" update -o Acquire::Retries=2 > "$V/evidence/apt-update2.log" 2>&1 || true

# Chromium 156 的 Depends 闭包（直接依赖）+ GTK3/音频/GL 传递闭包 + 字体 + 浏览器本体
PKGS="chromium chromium-common \
libatomic1 libgcc-s1 libstdc++6 libc6 zlib1g libzstd1 libudev1 libsystemd0 \
libexpat1 libffi8 libpcre2-8-0 libglib2.0-0 libdbus-1-3 libgcrypt20 libgpg-error0 \
libfontconfig1 fontconfig libfreetype6 libpng16-16 libjpeg62-turbo libtiff6 \
libwebp7 libwebpdemux2 libwebpmux3 \
libcairo2 libpixman-1-0 libharfbuzz0b libharfbuzz-subset0 \
libpango-1.0-0 libpangocairo-1.0-0 libpangoft2-1.0-0 \
libgdk-pixbuf-2.0-0 libgdk-pixbuf2.0-common \
libatk1.0-0 libatk-bridge2.0-0 libatspi2.0-0 \
libgtk-3-0 libgtk-3-common libcloudproviders0 \
libx11-6 libx11-data libx11-xcb1 libxcb1 libxcb-render0 libxcb-shm0 libxcb-randr0 \
libxcb-xfixes0 libxcb-damage0 libxcb-composite0 libxcb-dri3-0 libxcb-present0 \
libxcb-sync1 \
libxcomposite1 libxdamage1 libxfixes3 libxext6 libxrandr2 libxrender1 libxcursor1 \
libxinerama1 libxi6 libxkbcommon0 libxshmfence1 \
libgbm1 libdrm2 libdrm-common \
libgl1 libglx-mesa0 libegl1 libegl-mesa0 libgl1-mesa-dri libglapi-mesa \
libwayland-client0 libwayland-server0 libwayland-cursor0 libwayland-egl1 libepoxy0 \
libnss3 libnspr4 \
libcups2 libgnutls30 libnettle8 libhogweed6 libgmp10 libtasn1-6 libunistring2 libidn2-0 \
libasound2 libpulse0 libasyncns0 libsndfile1 libjson-c5 libvorbis0a libvorbisenc2 \
libogg0 libmp3lame0 \
libdav1d6 libdouble-conversion3 libflac12 liblcms2-2 libminizip1 libopenh264-7 \
libopenjp2-7 libopus0 libxnvctrl0 \
libxau6 libxdmcp6 libavahi-client3 libavahi-common3 libfribidi0 libgraphite2-3 \
libthai0 libdatrie1 libmpg123-0 libout123-0 \
fonts-wqy-zenhei fonts-dejavu-core fonts-liberation"

echo "=== 逐包下载（单包失败不影响其余）==="
cd "$DEBS" || exit 1
rm -f ./*.deb
: > "$V/evidence/apt-download-failures.log"
ok=0; fail=0
for p in $PKGS; do
  if apt-get -c "$APT/local.conf" download "$p" >/dev/null 2>>"$V/evidence/apt-download-failures.log"; then
    ok=$((ok+1))
  else
    echo "DOWNLOAD_FAIL $p" | tee -a "$V/evidence/apt-download-failures.log"
    fail=$((fail+1))
  fi
done
echo "下载成功包数=$ok 失败=$fail；debs 目录 .deb 数=$(ls "$DEBS"/*.deb 2>/dev/null | wc -l)"

echo "=== 解压全部 deb 到 .sysroot ==="
for d in "$DEBS"/*.deb; do dpkg-deb -x "$d" "$SYS" || echo "EXTRACT_FAIL $d"; done
echo "sysroot .so 数量=$(find "$SYS" -name '*.so*' | wc -l)"

export LD_LIBRARY_PATH="$SYS/usr/lib/x86_64-linux-gnu:$SYS/lib/x86_64-linux-gnu:$SYS/usr/lib:$SYS/lib:$SYS/usr/lib/x86_64-linux-gnu/pulseaudio"

echo "=== Playwright driver node 自检 ==="
NODE="/workspace/verify/.venv/lib/python3.11/site-packages/playwright/driver/node"
ldd "$NODE" 2>&1 | grep -i 'not found' || echo "node: 无缺失库"
"$NODE" --version && echo "node OK"

echo "=== 定位 chromium 可执行文件 ==="
ls -la "$SYS/usr/bin/" 2>/dev/null | grep -i chrom || true
CHROME_REAL="$(find "$SYS/usr/lib/chromium" -maxdepth 1 -type f -name 'chromium' 2>/dev/null | head -1)"
[ -z "$CHROME_REAL" ] && CHROME_REAL="$SYS/usr/bin/chromium"
echo "CHROME_REAL=$CHROME_REAL"
echo "$CHROME_REAL" > "$V/.chrome-bin"

echo "=== chromium ldd 缺失检查 ==="
ldd "$CHROME_REAL" 2>&1 | grep -i 'not found' || echo "chromium 主二进制: 无缺失库"
# 也检查 chromium 目录下的 .so（swiftshader/angle 等）
find "$SYS/usr/lib/chromium" -name '*.so' -o -name '*.so.*' 2>/dev/null | while read -r lib; do
  miss=$(ldd "$lib" 2>&1 | grep -i 'not found' || true)
  [ -n "$miss" ] && echo "MISSING for $lib: $miss"
done | sort -u | head -40

echo "=== 生成本地 fontconfig ==="
cat > "$V/fonts.conf" <<EOF
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>$SYS/usr/share/fonts</dir>
  <dir>/usr/share/fonts</dir>
  <dir>/home/node/.local/share/fonts</dir>
  <cachedir>$V/.fontconfig-cache</cachedir>
  <cachedir>/home/node/.cache/fontconfig</cachedir>
  <include ignore_missing="yes">$SYS/etc/fonts/conf.d</include>
  <config></config>
</fontconfig>
EOF
FC_CACHE="$SYS/usr/bin/fc-cache"
if [ -x "$FC_CACHE" ]; then
  FONTCONFIG_FILE="$V/fonts.conf" "$FC_CACHE" -f 2>&1 | tail -3 || true
  FONTCONFIG_FILE="$V/fonts.conf" "$SYS/usr/bin/fc-list" : family 2>/dev/null | grep -i -E 'wqy|zenhei|dejavu|liberation' | head -8
fi

echo "=== chromium --version 冒烟（--no-sandbox）==="
FONTCONFIG_FILE="$V/fonts.conf" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" \
  "$CHROME_REAL" --no-sandbox --version 2>&1 | head -5 || echo "chromium 冒烟失败"
echo "BROWSER_SETUP_V2_DONE"
