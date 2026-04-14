#!/usr/bin/env bash
# Claude Obsidian v2 Installer
# Cài đặt claude-obsidian v2 như một Claude Code plugin + thiết lập vault
# Usage: bash install-obsidian.sh [vault-path]
# Default vault-path: ~/claude-obsidian-vault

set -euo pipefail

VAULT="${1:-$HOME/claude-obsidian-vault}"
OBSIDIAN_REPO="kitevu/claude-obsidian"
OBSIDIAN_BRANCH="claude/install-obsidian-v2-GrBaY"
VERSION="2.0.0"

# ── helpers ──────────────────────────────────────────────────────────────────
red()    { printf '\033[0;31m%s\033[0m\n' "$*"; }
green()  { printf '\033[0;32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[0;33m%s\033[0m\n' "$*"; }
bold()   { printf '\033[1m%s\033[0m\n' "$*"; }
die()    { red "error: $*" >&2; exit 1; }

# ── check dependencies ────────────────────────────────────────────────────────
check_deps() {
  bold "Kiểm tra dependencies..."

  if ! command -v claude >/dev/null 2>&1; then
    die "Claude Code chưa được cài. Hãy chạy 'bash install.sh' trước."
  fi

  if ! command -v git >/dev/null 2>&1; then
    die "Git chưa được cài. Cài đặt tại https://git-scm.com"
  fi

  if ! command -v bash >/dev/null 2>&1; then
    die "Bash chưa được cài."
  fi

  green "Tất cả dependencies đã sẵn sàng."
}

# ── install claude-obsidian plugin ────────────────────────────────────────────
install_plugin() {
  bold "Bước 1: Thêm marketplace claude-obsidian v${VERSION}..."
  if claude plugin marketplace add "$OBSIDIAN_REPO" 2>/dev/null; then
    green "Marketplace đã thêm thành công."
  else
    yellow "Marketplace đã tồn tại hoặc không cần thêm — tiếp tục."
  fi

  bold "Bước 2: Cài đặt plugin claude-obsidian v${VERSION}..."
  if claude plugin install claude-obsidian@claude-obsidian-marketplace; then
    green "Plugin claude-obsidian v${VERSION} đã cài thành công!"
  else
    die "Không thể cài plugin. Hãy kiểm tra kết nối internet và thử lại."
  fi
}

# ── clone và setup vault ──────────────────────────────────────────────────────
setup_vault() {
  if [ -d "$VAULT" ]; then
    yellow "Vault đã tồn tại tại: $VAULT"
    yellow "Bỏ qua bước clone — dùng vault hiện có."
    return
  fi

  bold "Bước 3: Clone vault claude-obsidian v${VERSION}..."
  git clone \
    --branch "$OBSIDIAN_BRANCH" \
    --depth 1 \
    "https://github.com/${OBSIDIAN_REPO}.git" \
    "$VAULT"

  green "Vault đã clone về: $VAULT"

  bold "Bước 4: Thiết lập vault (graph, snippets, plugins)..."
  bash "$VAULT/bin/setup-vault.sh" "$VAULT"
}

# ── optional MCP setup hint ───────────────────────────────────────────────────
print_mcp_hint() {
  echo ""
  yellow "(Tùy chọn) Cài MCP để Claude đọc/ghi trực tiếp vào vault:"
  echo "  Option A — REST API:"
  echo "    1. Cài plugin 'Local REST API' trong Obsidian"
  echo "    2. Chạy:"
  cat <<'EOF'
    claude mcp add-json obsidian-vault '{
      "type": "stdio",
      "command": "uvx",
      "args": ["mcp-obsidian"],
      "env": {
        "OBSIDIAN_API_KEY": "<your-key>",
        "OBSIDIAN_HOST": "127.0.0.1",
        "OBSIDIAN_PORT": "27124",
        "NODE_TLS_REJECT_UNAUTHORIZED": "0"
      }
    }' --scope user
EOF
  echo ""
  echo "  Option B — Filesystem (không cần plugin):"
  echo "    claude mcp add-json obsidian-vault '{\"type\":\"stdio\",\"command\":\"npx\",\"args\":[\"-y\",\"@bitbonsai/mcpvault@latest\",\"$VAULT\"]}' --scope user"
}

# ── print next steps ──────────────────────────────────────────────────────────
print_next_steps() {
  echo ""
  bold "╔══════════════════════════════════════════════╗"
  bold "║  Claude Obsidian v${VERSION} — Cài đặt hoàn tất!  ║"
  bold "╚══════════════════════════════════════════════╝"
  echo ""
  echo "Bước tiếp theo:"
  echo ""
  echo "  1. Mở Obsidian:"
  echo "       Manage Vaults → Open folder as vault"
  echo "       → Chọn thư mục: $VAULT"
  echo ""
  echo "  2. Bật community plugins:"
  echo "       Đã cài sẵn: Calendar, Thino, Excalidraw, Banners"
  echo "       Cài thêm:   Dataview, Templater, Obsidian Git"
  echo "       (Settings → Community Plugins → Browse)"
  echo ""
  echo "  3. Mở Claude Code trong vault:"
  echo "       cd \"$VAULT\" && claude"
  echo ""
  echo "  4. Gõ /wiki để bắt đầu xây dựng knowledge base"
  echo ""

  print_mcp_hint

  echo ""
  green "Vault: $VAULT"
  green "Plugin: claude-obsidian v${VERSION}"
  echo ""
}

# ── main ──────────────────────────────────────────────────────────────────────
main() {
  echo ""
  bold "╔══════════════════════════════════════════════╗"
  bold "║   Claude Obsidian v${VERSION} — Trình cài đặt     ║"
  bold "╚══════════════════════════════════════════════╝"
  echo ""
  echo "Vault sẽ được tạo tại: $VAULT"
  echo "(Truyền đường dẫn khác: bash install-obsidian.sh /path/to/vault)"
  echo ""

  check_deps
  install_plugin
  setup_vault
  print_next_steps
}

main "$@"
