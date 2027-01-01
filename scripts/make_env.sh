#!/usr/bin/env bash
# Create or extend the local .env from .env.example.
#
# Every value in .env.example that starts with "change-me" is replaced by a
# random 24-character hex password ("change-me-fernet..." by a Fernet key);
# other values are copied as they are.
#
# - First run: creates .env.
# - Later runs: appends only the keys that .env does not have yet (new
#   services add new keys). Existing lines are never changed, because the
#   passwords are already stored inside the data volumes.
# - Never prints any value. .env is git-ignored; .env.example is committed.
set -euo pipefail

cd "$(dirname "$0")/.."
umask 077   # .env readable by you only

# Print KEY=value for one template line, generating a password if needed.
render_line() {
  local line=$1
  if [[ "$line" =~ ^([A-Z0-9_]+)=change-me-fernet ]]; then
    # Fernet keys (Airflow) must be 32 random bytes, url-safe base64.
    printf '%s=%s\n' "${BASH_REMATCH[1]}" "$(openssl rand -base64 32 | tr '+/' '-_')"
  elif [[ "$line" =~ ^([A-Z0-9_]+)=change-me ]]; then
    printf '%s=%s\n' "${BASH_REMATCH[1]}" "$(openssl rand -hex 12)"
  else
    printf '%s\n' "$line"
  fi
}

if [[ ! -e .env ]]; then
  while IFS= read -r line; do render_line "$line"; done < .env.example > .env
  echo "Created .env with random local passwords (values not shown)."
  exit 0
fi

# .env exists: append template keys that are missing, keep everything else.
# A last line without a newline (e.g. typed in an editor) would get the next key glued onto it.
[[ -s .env && -n "$(tail -c1 .env)" ]] && echo >> .env
added=0
while IFS= read -r line; do
  [[ "$line" =~ ^([A-Z0-9_]+)= ]] || continue          # skip comments/blank lines
  key=${BASH_REMATCH[1]}
  if ! grep -q "^${key}=" .env; then
    render_line "$line" >> .env
    added=$((added + 1))
  fi
done < .env.example
echo ".env exists; added ${added} missing key(s) (values not shown)."
