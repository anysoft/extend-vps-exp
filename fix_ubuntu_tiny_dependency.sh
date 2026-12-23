#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 027

export DEBIAN_FRONTEND=noninteractive
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
readonly VENV_DIR="${VENV_DIR:-${SCRIPT_DIR}/.venv}"
readonly USE_VENV="${USE_VENV:-1}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
SUDO=()

log() {
  printf '[%s] INFO %s\n' "$(date '+%F %T')" "$*"
}

die() {
  printf '[%s] ERROR %s\n' "$(date '+%F %T')" "$*" >&2
  exit 1
}

preflight() {
  [[ -r "$SCRIPT_DIR/requirements.txt" ]] || die "Missing requirements.txt in $SCRIPT_DIR"
  [[ "$USE_VENV" == 0 || "$USE_VENV" == 1 ]] || die "USE_VENV must be 0 or 1."
  [[ "$(uname -s)" == Linux ]] || die "This installer requires Linux."
  case "$(uname -m)" in
    x86_64|aarch64|arm64) ;;
    *) die "Use a 64-bit x86 or ARM host." ;;
  esac
  command -v flock >/dev/null || die "Install util-linux for flock."
  # Lock this checkout without creating a persistent lock file.
  exec 9<"$SCRIPT_DIR"
  flock -n 9 || die "Another installer is running in $SCRIPT_DIR."
  if [[ "$1" == full ]]; then
    grep -Eiq '^(ID|ID_LIKE)=.*(debian|ubuntu)' /etc/os-release ||
      die "The full install requires Debian/Ubuntu Linux."
    command -v apt-get >/dev/null || die "The full install requires apt-get."
    if (( EUID != 0 )); then
      command -v sudo >/dev/null || die "The full install requires sudo or root."
      SUDO=(sudo)
    fi
  fi
}

apt_update() {
  log "Updating apt package index..."
  "${SUDO[@]}" apt-get update
}

apt_install() {
  local IFS=' '
  log "Installing: $*"
  "${SUDO[@]}" apt-get install -y --no-install-recommends "$@"
}

apt_install_first_available() {
  local installed=0
  local pkg

  for pkg in "$@"; do
    if apt-cache show "$pkg" >/dev/null 2>&1; then
      apt_install "$pkg"
      installed=1
      break
    fi
  done

  if [ "$installed" -eq 0 ]; then
    die "None of these packages are available: $*"
  fi
}

ensure_base_tools() {
  apt_install \
    ca-certificates \
    curl \
    wget \
    xz-utils \
    bzip2 \
    unzip \
    python3 \
    python3-pip \
    python3-venv

  if ! command -v python >/dev/null 2>&1; then
    apt_install_first_available python-is-python3
  fi
}

ensure_browser_libs() {
  apt_install_first_available libgtk-3-0t64 libgtk-3-0
  apt_install_first_available libasound2t64 libasound2
  apt_install_first_available libatk-bridge2.0-0t64 libatk-bridge2.0-0
  apt_install_first_available libatk1.0-0t64 libatk1.0-0
  apt_install_first_available libcups2t64 libcups2
  apt_install_first_available libatspi2.0-0t64 libatspi2.0-0

  apt_install \
    dbus \
    xvfb \
    ffmpeg \
    fonts-liberation \
    fonts-noto-cjk \
    libdbus-glib-1-2 \
    libxt6 \
    libx11-xcb1 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libcairo2 \
    libdrm2 \
    libxkbcommon0 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libnss3 \
    libnspr4 \
    libxss1 \
    libxshmfence1
}

resolve_python() {
  if [[ "$USE_VENV" == 1 && -x "$VENV_DIR/bin/python" ]]; then
    [[ -f "$VENV_DIR/pyvenv.cfg" ]] || die "Expected a virtual environment at $VENV_DIR."
    log "Reusing virtual environment $VENV_DIR"
    PYTHON_BIN="${VENV_DIR}/bin/python"
  else
    command -v "$PYTHON_BIN" >/dev/null || die "Python not found. Set PYTHON_BIN to your Python 3.11+ executable."
  fi

  "$PYTHON_BIN" -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    die "Camoucat requires Python 3.11+. Select a newer PYTHON_BIN and a new VENV_DIR."
  if [[ "$USE_VENV" == 1 && ! -x "$VENV_DIR/bin/python" ]]; then
    if [[ -e "$VENV_DIR" ]]; then
      [[ -d "$VENV_DIR" && -z "$(find "$VENV_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]] ||
        die "No working Python at $VENV_DIR. Select an empty directory with VENV_DIR."
    fi
    log "Creating virtual environment $VENV_DIR"
    "$PYTHON_BIN" -m venv "$VENV_DIR"
    PYTHON_BIN="$VENV_DIR/bin/python"
    "$PYTHON_BIN" -m pip install --upgrade pip
  fi
  "$PYTHON_BIN" -c 'import sys; print("Python", sys.version.split()[0], sys.executable)'
}

install_python_deps() {
  log "Installing the project requirements..."
  "$PYTHON_BIN" -m pip install -r "$SCRIPT_DIR/requirements.txt"
  "$PYTHON_BIN" -m pip check
}

install_playwright_deps() {
  log "Installing Playwright Firefox OS dependencies..."
  "$PYTHON_BIN" -m playwright install-deps firefox
}

prepare_browser_cache() {
  # Keep Camoucat from falling back to the legacy Camoufox directory.
  local cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/camoucat"
  local entry
  [[ ! -L "$cache_dir" ]] || die "Use a separate Camoucat cache directory at $cache_dir."
  mkdir -p -- "$cache_dir"
  # The launcher clears unmarked caches. An interrupted fetch can leave empty directories.
  if [[ ! -f "$cache_dir/.0.5_FLAG" ]]; then
    entry="$(find "$cache_dir" -mindepth 1 ! -type d -print -quit)"
    [[ -z "$entry" ]] || die "Move the incompatible cache at $cache_dir to a backup before retrying."
  fi
}

fetch_camoucat() {
  log "Fetching the matching Camoucat browser..."
  "$PYTHON_BIN" -m camoucat fetch
}

verify_installation() {
  log "Checking Camoucat startup without logging in..."
  "$PYTHON_BIN" - <<'PY'
import asyncio
from importlib.metadata import version
from camoucat.async_api import AsyncCamoucat

async def main():
    async with AsyncCamoucat(headless=True) as browser:
        page = await browser.new_page(offline=True)
        await page.set_content("<title>Camoucat OK</title>")
        if await page.title() != "Camoucat OK":
            raise RuntimeError("Browser page check failed")
        print("Camoucat", version("camoucat"), "browser", browser.version)

asyncio.run(main())
PY
}

main() {
  local mode=full
  if (( $# == 1 )) && [[ "$1" == --python-only ]]; then
    mode=python-only
  elif (( $# != 0 )); then
    die "Usage: $0 [--python-only]"
  fi
  preflight "$mode"
  if [[ "$mode" == full ]]; then
    apt_update
    ensure_base_tools
    ensure_browser_libs
  fi
  resolve_python
  prepare_browser_cache
  install_python_deps
  if [[ "$mode" == full ]]; then
    install_playwright_deps
  fi
  fetch_camoucat
  verify_installation
  log "Done. Use this Python for the bot: ${PYTHON_BIN}"
}

trap 'die "Installation failed at line $LINENO. Check the preceding output before retrying."' ERR
trap 'exit 130' INT
trap 'exit 143' TERM
main "$@"
