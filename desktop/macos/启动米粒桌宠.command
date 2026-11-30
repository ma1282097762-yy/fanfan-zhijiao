#!/bin/bash
set -e
PET_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_PATH="$PET_DIR/米粒桌宠.app"
if ! /usr/bin/curl --silent --fail --max-time 3 http://127.0.0.1:18788/health >/dev/null; then
  echo "饭饭之交本机服务尚未启动，请先启动项目服务，再运行米粒桌宠。"
  read -r -p "按回车关闭窗口..." _
  exit 1
fi
if [ ! -x "$APP_PATH/Contents/MacOS/MiliPet" ] || [ "$PET_DIR/MiliPet.swift" -nt "$APP_PATH/Contents/MacOS/MiliPet" ] || [ "$PET_DIR/Info.plist" -nt "$APP_PATH/Contents/Info.plist" ]; then
  echo "正在为这台 Mac 构建米粒桌宠，请稍候…"
  mkdir -p "$APP_PATH/Contents/MacOS"
  cp "$PET_DIR/Info.plist" "$APP_PATH/Contents/Info.plist"
  /usr/bin/swiftc "$PET_DIR/MiliPet.swift" -o "$APP_PATH/Contents/MacOS/MiliPet" -framework AppKit -framework WebKit
fi
open "$APP_PATH"
