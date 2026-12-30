#!/usr/bin/env bash
set -u

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
RUNTIME_FILE="$ROOT_DIR/server/data/runtime.json"
STOP_FLAG="$ROOT_DIR/server/data/shutdown.request"

if [ ! -f "$RUNTIME_FILE" ]; then
  echo "[提示] OCR 识别核算工作台当前未在运行。"
  exit 0
fi

cleanup_stale() {
  rm -f "$RUNTIME_FILE" "$STOP_FLAG"
  echo "$1"
  exit 0
}

pid="$(sed -n 's/^[[:space:]]*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$RUNTIME_FILE" | head -n 1)"
case "$pid" in
  ''|*[!0-9]*)
    echo "[错误] 运行状态文件无效，请手动终止运行中的应用。"
    exit 1
    ;;
esac

if [ "$pid" -le 0 ]; then
  echo "[错误] 运行状态文件无效，请手动终止运行中的应用。"
  exit 1
fi

if ! kill -0 "$pid" 2>/dev/null; then
  cleanup_stale "[提示] 应用未在运行，已清理过期的运行状态。"
fi

command_line="$(ps -ww -p "$pid" -o args= 2>/dev/null || true)"
case "$command_line" in
  *app.launcher*) ;;
  *)
    cleanup_stale "[提示] 未找到运行中的应用进程，已清理过期的运行状态。"
    ;;
esac

: > "$STOP_FLAG"

attempt=0
while kill -0 "$pid" 2>/dev/null && [ "$attempt" -lt 50 ]; do
  sleep 0.1
  attempt=$((attempt + 1))
done

if kill -0 "$pid" 2>/dev/null; then
  rm -f "$STOP_FLAG"
  kill -KILL "$pid" 2>/dev/null || true
  attempt=0
  while kill -0 "$pid" 2>/dev/null && [ "$attempt" -lt 10 ]; do
    sleep 0.1
    attempt=$((attempt + 1))
  done
  if kill -0 "$pid" 2>/dev/null; then
    echo "[错误] 关闭应用失败，请手动终止进程 $pid。"
    exit 1
  fi
fi

rm -f "$RUNTIME_FILE" "$STOP_FLAG"
echo "[完成] OCR 识别核算工作台已关闭。"
