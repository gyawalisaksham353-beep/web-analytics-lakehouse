#!/usr/bin/env bash
# Create a local .env from .env.example, replacing every value that starts
# with "change-me" by a random 24-character password.
#
# - Never overwrites an existing .env (your passwords and volumes must match).
# - Never prints the generated values.
# - .env is git-ignored; .env.example (dummy values) is committed.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -e .env ]]; then
  echo ".env already exists; leaving it unchanged."
  exit 0
fi

umask 077   # .env readable by you only
while IFS= read -r line; do
  if [[ "$line" =~ ^([A-Z0-9_]+)=change-me ]]; then
    printf '%s=%s\n' "${BASH_REMATCH[1]}" "$(openssl rand -hex 12)"
  else
    printf '%s\n' "$line"
  fi
done < .env.example > .env

echo "Created .env with random local passwords (values not shown)."
