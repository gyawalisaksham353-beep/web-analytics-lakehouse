#!/usr/bin/env bash
# Prepare object storage (Silo, compose service `minio`). Safe to re-run.
#
#   1. bucket   LAKEHOUSE_BUCKET
#   2. users, each with one policy (files in docker/silo/policies/):
#        MINIO_INGEST_USER      ingest-staging          s3://lakehouse/staging/
#        MINIO_TRANSFORM_USER   transform-silver-gold   s3://lakehouse/silver/ and gold/
#        MINIO_AGENT_USER       agent-gold-read         s3://lakehouse/gold/ (read only)
#
# Run with the stack up:  make bootstrap   (which loads .env)
# Uses the admin client `mcli` in the compose service `mc`. The root login comes
# from MC_HOST_local (docker-compose.yml), so no secret is typed or printed.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${LAKEHOUSE_BUCKET:?set in .env (run make env)}"
: "${MINIO_INGEST_USER:?set in .env (run make env)}"
: "${MINIO_INGEST_PASSWORD:?set in .env (run make env)}"
: "${MINIO_TRANSFORM_USER:?set in .env (run make env)}"
: "${MINIO_TRANSFORM_PASSWORD:?set in .env (run make env)}"
: "${MINIO_AGENT_USER:?set in .env (run make env)}"
: "${MINIO_AGENT_PASSWORD:?set in .env (run make env)}"

# The quoted script runs inside the container, which receives the variables via -e.
docker compose run --rm --no-deps -T \
  -v "$PWD/docker/silo/policies:/policies:ro" \
  -e LAKEHOUSE_BUCKET \
  -e MINIO_INGEST_USER -e MINIO_INGEST_PASSWORD \
  -e MINIO_TRANSFORM_USER -e MINIO_TRANSFORM_PASSWORD \
  -e MINIO_AGENT_USER -e MINIO_AGENT_PASSWORD \
  --entrypoint sh mc -euc '
    mcli mb --ignore-existing "local/$LAKEHOUSE_BUCKET" >/dev/null
    echo "bucket $LAKEHOUSE_BUCKET: ready"

    # ensure_user USER PASSWORD POLICY
    # Creates or replaces the policy from the repository, creates the user (or
    # resets its password to the value in .env) and attaches the policy once.
    ensure_user() {
      mcli admin policy create local "$3" "/policies/$3.json" >/dev/null
      mcli admin user add local "$1" "$2" >/dev/null
      # Attaching a policy twice is an error, so check first.
      case "$(mcli admin user info local "$1" --json)" in
        *"$3"*) ;;
        *) mcli admin policy attach local "$3" --user "$1" >/dev/null ;;
      esac
      echo "user $1: ready, policy $3 attached"
    }

    ensure_user "$MINIO_INGEST_USER"    "$MINIO_INGEST_PASSWORD"    ingest-staging
    ensure_user "$MINIO_TRANSFORM_USER" "$MINIO_TRANSFORM_PASSWORD" transform-silver-gold
    ensure_user "$MINIO_AGENT_USER"     "$MINIO_AGENT_PASSWORD"     agent-gold-read
  '
