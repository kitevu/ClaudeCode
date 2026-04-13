#!/usr/bin/env bash
set -euo pipefail

# Claude Code Installer
# Usage: curl -fsSL https://claude.ai/install.sh | bash

REQUIRED_NODE_MAJOR=18
PACKAGE_NAME="@anthropic-ai/claude-code"

# ── helpers ──────────────────────────────────────────────────────────────────

red()    { printf '\033[0;31m%s\033[0m\n' "$*"; }
green()  { printf '\033[0;32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[0;33m%s\033[0m\n' "$*"; }
bold()   { printf '\033[1m%s\033[0m\n'   "$*"; }

die() { red "error: $*" >&2; exit 1; }

# ── os / arch detection ───────────────────────────────────────────────────────

detect_platform() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"

  case "$os" in
    Linux)  ;;
    Darwin) ;;
    MINGW*|MSYS*|CYGWIN*)
      die "Windows is not supported by this installer. Use: npm install -g ${PACKAGE_NAME}"
      ;;
    *)
      die "Unsupported operating system: $os"
      ;;
  esac

  case "$arch" in
    x86_64|amd64|arm64|aarch64) ;;
    *)
      yellow "Warning: untested architecture '$arch' — proceeding anyway."
      ;;
  esac
}

# ── dependency checks ─────────────────────────────────────────────────────────

check_node() {
  if ! command -v node >/dev/null 2>&1; then
    cat >&2 <<EOF
$(red "Node.js is not installed.")

Claude Code requires Node.js ${REQUIRED_NODE_MAJOR} or later.
Install it from https://nodejs.org or via your system package manager:

  macOS:  brew install node
  Ubuntu: sudo apt install nodejs npm
  Fedora: sudo dnf install nodejs npm

Then re-run this installer.
EOF
    exit 1
  fi

  local node_version node_major
  node_version="$(node --version)"           # e.g. v20.11.0
  node_major="${node_version#v}"             # strip leading 'v'
  node_major="${node_major%%.*}"             # keep major only

  if [ "$node_major" -lt "$REQUIRED_NODE_MAJOR" ]; then
    die "Node.js ${node_version} is too old. Claude Code requires Node.js ${REQUIRED_NODE_MAJOR}+. Please upgrade: https://nodejs.org"
  fi
}

check_npm() {
  if ! command -v npm >/dev/null 2>&1; then
    die "npm is not installed. Please install npm alongside Node.js: https://nodejs.org"
  fi
}

# ── install ───────────────────────────────────────────────────────────────────

install_claude() {
  bold "Installing Claude Code..."
  echo ""

  if npm install -g "${PACKAGE_NAME}"; then
    echo ""
    green "Claude Code installed successfully!"
  else
    echo ""
    # Retry with sudo if the failure looks like a permissions problem
    yellow "Installation failed. Retrying with sudo (you may be prompted for your password)..."
    echo ""
    if sudo npm install -g "${PACKAGE_NAME}"; then
      echo ""
      green "Claude Code installed successfully (via sudo)!"
    else
      echo ""
      die "Installation failed. Please check the error above and try manually: npm install -g ${PACKAGE_NAME}"
    fi
  fi
}

verify_install() {
  if command -v claude >/dev/null 2>&1; then
    local version
    version="$(claude --version 2>/dev/null || true)"
    echo ""
    bold "Version: ${version:-unknown}"
    echo ""
    green "Run 'claude' to get started."
  else
    yellow "Warning: 'claude' command not found in PATH after installation."
    echo ""
    cat <<'EOF'
If you installed into a user-local npm prefix, you may need to add it to PATH:

  export PATH="$(npm config get prefix)/bin:$PATH"

Add that line to your ~/.bashrc or ~/.zshrc to make it permanent.
EOF
  fi
}

# ── main ──────────────────────────────────────────────────────────────────────

main() {
  echo ""
  bold "╔══════════════════════════════════════╗"
  bold "║       Claude Code Installer          ║"
  bold "╚══════════════════════════════════════╝"
  echo ""

  detect_platform
  check_node
  check_npm
  install_claude
  verify_install
}

main "$@"
