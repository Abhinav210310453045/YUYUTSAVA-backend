#!/bin/sh
# Installs YUYUTSAVA on macOS and Linux, or updates it if it is already here:
#   curl -LsSf https://raw.githubusercontent.com/Abhinav210310453045/YUYUTSAVA-backend/main/install.sh | sh
#
# It installs uv (https://docs.astral.sh/uv/) if you don't have it, and then the
# `yuyutsava` command. uv brings a suitable Python by itself. Nothing needs sudo.
set -eu

main() {
  if ! command -v uv >/dev/null 2>&1; then
    # Where uv's own installer puts it, for a shell that was open before it ran.
    PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"
    export PATH
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv, which installs and updates YUYUTSAVA..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi

  # Named, because uv would take the newest Python here, which may be too new.
  echo "Installing YUYUTSAVA..."
  if [ -n "${YUYUTSAVA_VERSION:-}" ]; then
    uv tool install --python 3.12 --force "yuyutsava==$YUYUTSAVA_VERSION"
  elif uv tool list 2>/dev/null | grep -q '^yuyutsava '; then
    uv tool upgrade --python 3.12 yuyutsava
  else
    uv tool install --python 3.12 yuyutsava
  fi

  bin="$(uv tool dir --bin)"
  echo
  "$bin/yuyutsava" --version
  case ":$PATH:" in
    *":$bin:"*) found="$(command -v yuyutsava || true)" ;;
    *) found="" ;;
  esac
  uv tool update-shell >/dev/null 2>&1 || true
  echo
  if [ -n "$found" ]; then
    echo "Ready. Type:  yuyutsava"
  else
    echo "Ready. Open a new terminal and type:  yuyutsava"
  fi
  echo "The first run asks which AI model to use. Everything else has a default."
}

# Called on the last line, so a download that is cut short runs nothing.
main "$@"
