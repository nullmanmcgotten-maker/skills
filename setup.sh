#!/usr/bin/env bash
# Install the local virtual environment and create missing config templates.
# Existing .env and input files are never overwritten.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

python3 -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install --upgrade pip
"$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.txt"

mkdir -p "$ROOT/skills" "$ROOT/inputs" "$ROOT/runs"
for skill in 01-discovery.md 02-scope.md 03-signal.md 04-disclosure.md; do
  if [ ! -f "$ROOT/skills/$skill" ]; then
    cp "$ROOT/$skill" "$ROOT/skills/$skill"
  fi
done

if [ ! -f "$ROOT/inputs/mandate.md" ]; then
  cat > "$ROOT/inputs/mandate.md" <<'EOF'
# Mandate

Describe the approved sector or pilot list here.
EOF
fi
if [ ! -f "$ROOT/inputs/exclusions.md" ]; then
  cat > "$ROOT/inputs/exclusions.md" <<'EOF'
# Exclusions

List opted-out domains here, one per line.
EOF
fi

if [ ! -f "$ROOT/.env" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
fi
chmod 600 "$ROOT/.env"
chmod 755 "$ROOT/secflow" "$ROOT/bot.py" "$ROOT/setup.sh"

cat <<EOF
Setup complete.
  1. Edit $ROOT/.env with your Telegram token and at least one AI API key.
  2. Review $ROOT/inputs/mandate.md and $ROOT/inputs/exclusions.md.
  3. Start the bot: $ROOT/.venv/bin/python $ROOT/bot.py
  4. In Telegram, send /start to register this chat as admin.
EOF
