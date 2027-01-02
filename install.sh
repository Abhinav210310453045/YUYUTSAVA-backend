#!/bin/sh
# Installs YUYUTSAVA on macOS and Linux, or updates it if it is already here:
#   curl -LsSf https://raw.githubusercontent.com/Abhinav210310453045/YUYUTSAVA-backend/main/install.sh | sh
#
# It installs uv (https://docs.astral.sh/uv/) if you don't have it, and then the
# `yuyutsava` command. uv brings a suitable Python by itself. Nothing needs sudo.
set -eu

#: The Pythons every library is ready for; the same range as in pyproject.toml.
PYTHONS=">=3.11,<3.15"

main() {
  if [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = x86_64 ] &&
    [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" != 1 ]; then
    echo "YUYUTSAVA doesn't run on Macs with an Intel chip: a library it needs for secure"
    echo "connections no longer supports them. It runs on Macs with an Apple chip, on Linux"
    echo "and on Windows."
    exit 1
  fi
  if ! command -v uv >/dev/null 2>&1; then
    # Where uv's own installer puts it, for a shell that was open before it ran.
    PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"
    export PATH
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv, which installs and updates YUYUTSAVA..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi

  # Theirs if it fits; if not, uv brings one for YUYUTSAVA alone.
  if ! uv python find "$PYTHONS" >/dev/null 2>&1; then
    theirs="$(python3 --version 2>/dev/null || true)"
    [ -z "$theirs" ] || echo "You have $theirs. YUYUTSAVA needs 3.11 to 3.14, so it gets its own. Yours stays as it is."
  fi
  echo "Installing YUYUTSAVA..."
  if [ -n "${YUYUTSAVA_VERSION:-}" ]; then
    uv tool install --python "$PYTHONS" --force "yuyutsava==$YUYUTSAVA_VERSION"
  elif uv tool list 2>/dev/null | grep -q '^yuyutsava '; then
    uv tool upgrade yuyutsava
  else
    uv tool install --python "$PYTHONS" yuyutsava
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
