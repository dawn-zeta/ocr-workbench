#!/usr/bin/env bash
set -eu
export PYTHONUTF8=1

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

NPM_REGISTRY="https://registry.npmmirror.com"
PYPI_MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
PYPI_DIRECT="https://pypi.org/simple"
NODE_VERSION="24.20.0"
TOOLS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/ocr-workbench/tools"

node_version_ok() {
  command -v node >/dev/null 2>&1 || return 1
  node -e 'const v=process.versions.node.split(".").map(Number);process.exit(((v[0]===20&&v[1]>=19)||(v[0]===22&&v[1]>=12)||v[0]>=23)?0:1)' >/dev/null 2>&1
}

ensure_uv() {
  if command -v uv >/dev/null 2>&1; then
    echo "[环境] 已检测到 uv。"
    return 0
  fi
  if [ -x "$HOME/.local/bin/uv" ]; then
    export PATH="$HOME/.local/bin:$PATH"
    echo "[环境] 已检测到 uv。"
    return 0
  fi
  if [ -x "$HOME/.cargo/bin/uv" ]; then
    export PATH="$HOME/.cargo/bin:$PATH"
    echo "[环境] 已检测到 uv。"
    return 0
  fi
  echo "[环境] 未检测到 uv，正在自动安装..."
  if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    echo "[错误] 未找到 curl 或 wget，无法自动安装 uv，请手动安装 uv 并确保 uv 在 PATH 中：https://docs.astral.sh/uv/"
    return 1
  fi
  tmp_script="$(mktemp "${TMPDIR:-/tmp}/uv-install.XXXXXX")"
  install_ok=0
  if command -v curl >/dev/null 2>&1; then
    if curl -fsSL https://astral.sh/uv/install.sh -o "$tmp_script"; then
      if sh "$tmp_script"; then
        install_ok=1
      fi
    fi
  else
    if wget -qO "$tmp_script" https://astral.sh/uv/install.sh; then
      if sh "$tmp_script"; then
        install_ok=1
      fi
    fi
  fi
  rm -f "$tmp_script"
  export PATH="$HOME/.local/bin:$PATH"
  if [ "$install_ok" -eq 1 ] && command -v uv >/dev/null 2>&1; then
    echo "[环境] uv 安装完成。"
    return 0
  fi
  echo "[错误] uv 自动安装失败，请手动安装 uv 并确保 uv 在 PATH 中：https://docs.astral.sh/uv/"
  return 1
}

ensure_python() {
  if uv python find ">=3.11" >/dev/null 2>&1; then
    echo "[环境] 已检测到 Python 3.11+。"
    return 0
  fi
  echo "[环境] 未检测到 Python 3.11+，正在由 uv 自动下载安装..."
  if ! uv python install 3.12; then
    echo "[错误] Python 自动安装失败，请检查网络后重试。"
    return 1
  fi
  echo "[环境] Python 3.12 安装完成。"
}

ensure_node() {
  if node_version_ok; then
    echo "[环境] 已检测到 Node.js。"
    return 0
  fi
  local os arch node_os node_arch node_dir archive url_mirror url_official downloaded
  os="$(uname -s)"
  arch="$(uname -m)"
  case "$os" in
    Linux) node_os="linux" ;;
    Darwin) node_os="darwin" ;;
    *)
      echo "[错误] 暂不支持自动安装 Node.js 的系统：$os"
      return 1
      ;;
  esac
  case "$arch" in
    x86_64|amd64) node_arch="x64" ;;
    arm64|aarch64) node_arch="arm64" ;;
    *)
      echo "[错误] 暂不支持自动安装 Node.js 的架构：$arch"
      return 1
      ;;
  esac
  node_dir="$TOOLS_DIR/node-v$NODE_VERSION-$node_os-$node_arch"
  if [ ! -x "$node_dir/bin/node" ]; then
    echo "[环境] 未检测到 Node.js，正在从国内镜像下载便携版..."
    if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
      echo "[错误] 未找到 curl 或 wget，无法自动下载 Node.js，请手动安装 Node.js 20.19+ / 22.12+。"
      return 1
    fi
    mkdir -p "$TOOLS_DIR"
    archive="$TOOLS_DIR/node-v$NODE_VERSION-$node_os-$node_arch.tar.gz"
    url_mirror="https://registry.npmmirror.com/-/binary/node/v$NODE_VERSION/node-v$NODE_VERSION-$node_os-$node_arch.tar.gz"
    url_official="https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-$node_os-$node_arch.tar.gz"
    downloaded=0
    if command -v curl >/dev/null 2>&1; then
      if curl -fL --retry 2 --connect-timeout 15 "$url_mirror" -o "$archive"; then
        downloaded=1
      elif curl -fL --retry 2 --connect-timeout 15 "$url_official" -o "$archive"; then
        downloaded=1
      fi
    else
      if wget -q -O "$archive" "$url_mirror"; then
        downloaded=1
      elif wget -q -O "$archive" "$url_official"; then
        downloaded=1
      fi
    fi
    if [ "$downloaded" -ne 1 ]; then
      rm -f "$archive"
      echo "[错误] Node.js 下载失败，请检查网络后重试，或手动安装 Node.js 20.19+ / 22.12+。"
      return 1
    fi
    echo "[环境] 正在解压 Node.js..."
    if ! tar -xzf "$archive" -C "$TOOLS_DIR"; then
      rm -f "$archive"
      echo "[错误] Node.js 解压失败，请检查磁盘空间或重试。"
      return 1
    fi
    rm -f "$archive"
    if [ ! -x "$node_dir/bin/node" ]; then
      echo "[错误] Node.js 安装后未找到 node 可执行文件。"
      return 1
    fi
  fi
  export PATH="$node_dir/bin:$PATH"
  if node_version_ok; then
    echo "[环境] Node.js 便携版已就绪。"
    return 0
  fi
  echo "[错误] Node.js 版本不符合要求。"
  return 1
}

ensure_pnpm() {
  if command -v pnpm >/dev/null 2>&1 && pnpm -v >/dev/null 2>&1; then
    echo "[环境] 已检测到 pnpm。"
    return 0
  fi
  local pnpm_prefix="$TOOLS_DIR/pnpm"
  if [ -x "$pnpm_prefix/bin/pnpm" ]; then
    export PATH="$pnpm_prefix/bin:$PATH"
    if pnpm -v >/dev/null 2>&1; then
      echo "[环境] 已检测到本地便携版 pnpm。"
      return 0
    fi
  fi
  echo "[环境] 未检测到 pnpm，正在通过国内镜像安装..."
  if ! command -v npm >/dev/null 2>&1; then
    echo "[错误] 未找到 npm，无法安装 pnpm，请检查 Node.js 安装。"
    return 1
  fi
  if ! npm install -g pnpm --prefix "$pnpm_prefix" --registry="$NPM_REGISTRY" >/dev/null 2>&1; then
    echo "[提示] 国内镜像安装 pnpm 失败，尝试默认源重试..."
    if ! npm install -g pnpm --prefix "$pnpm_prefix" >/dev/null 2>&1; then
      echo "[错误] pnpm 安装失败，请检查网络后重试。"
      return 1
    fi
  fi
  if [ ! -x "$pnpm_prefix/bin/pnpm" ]; then
    echo "[错误] pnpm 安装完成但未找到可执行文件。"
    return 1
  fi
  export PATH="$pnpm_prefix/bin:$PATH"
  if ! pnpm -v >/dev/null 2>&1; then
    echo "[错误] pnpm 无法执行，请检查 Node.js 环境。"
    return 1
  fi
  echo "[环境] pnpm 安装完成。"
}

check_data_dir() {
  if [ -f "$ROOT_DIR/server/data/ocr.db" ]; then
    echo "[环境] 已检测到本地数据库 server/data/ocr.db。"
  else
    echo "[提示] 未检测到 server/data/ocr.db，首次启动将自动创建空数据库。"
  fi
}

ensure_uv
ensure_python
ensure_node
ensure_pnpm
check_data_dir

echo "[1/3] 同步后端依赖..."
if ! (cd "$ROOT_DIR/server" && UV_DEFAULT_INDEX="$PYPI_MIRROR" uv sync); then
  echo "[提示] 国内镜像同步失败，尝试直连 PyPI 重试..."
  if ! (cd "$ROOT_DIR/server" && UV_DEFAULT_INDEX="$PYPI_DIRECT" uv sync); then
    echo "[错误] 后端依赖同步失败。"
    exit 1
  fi
fi

echo "[2/3] 安装前端依赖并构建页面..."
if [ ! -d "$ROOT_DIR/web/node_modules" ]; then
  if ! (cd "$ROOT_DIR/web" && pnpm install --frozen-lockfile --registry="$NPM_REGISTRY"); then
    echo "[提示] 国内镜像安装依赖失败，尝试默认源重试..."
    if ! (cd "$ROOT_DIR/web" && pnpm install --frozen-lockfile); then
      echo "[错误] 前端依赖安装失败。"
      exit 1
    fi
  fi
fi
if ! (cd "$ROOT_DIR/web" && pnpm build); then
  echo "[错误] 前端构建失败。"
  exit 1
fi

echo "[3/3] 启动 OCR 识别核算工作台..."
if ! (cd "$ROOT_DIR/server" && uv run python -m app.launcher); then
  echo "[错误] 服务异常退出。"
  exit 1
fi
