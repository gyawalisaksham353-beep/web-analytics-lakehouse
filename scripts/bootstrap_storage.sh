#!/usr/bin/env bash
# Prepare object storage (Silo, compose service `minio`). Safe to re-run.
#
#   1. bucket   LAKEHOUSE_BUCKET
#   2. policy   ingest-staging: read/write/delete under s3://lakehouse/staging/ only
#   3. user     MINIO_INGEST_USER, with that policy attached
#
# Run with the stack up:  make bootstrap   (which loads .env)
# Uses the admin client `mcli` in the compose service `mc`. The root login comes
# from MC_HOST_local (docker-compose.yml), so no secret is typed or printed.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${LAKEHOUSE_BUCKET:?set in .env (run make env)}"
: "${MINIO_INGEST_USER:?set in .env (run make env)}"
: "${MINIO_INGEST_PASSWORD:?set in .env (run make env)}"

# The quoted script runs inside the container, which receives the variables via -e.
docker compose run --rm --no-deps -T \
  -v "$PWD/docker/silo/policies:/policies:ro" \
  -e LAKEHOUSE_BUCKET -e MINIO_INGEST_USER -e MINIO_INGEST_PASSWORD \
  --entrypoint sh mc -euc '
    mcli mb --ignore-existing "local/$LAKEHOUSE_BUCKET" >/dev/null
    echo "bucket $LAKEHOUSE_BUCKET: ready"

    # Creates the policy, or replaces it with the version in the repository.
    mcli admin policy create local ingest-staging /policies/ingest-staging.json >/dev/null

    # Creates the user, or resets its password to the value in .env.
    mcli admin user add local "$MINIO_INGEST_USER" "$MINIO_INGEST_PASSWORD" >/dev/null

    # Attaching a policy twice is an error, so check first.
    case "$(mcli admin user info local "$MINIO_INGEST_USER" --json)" in
      *ingest-staging*) ;;
      *) mcli admin policy attach local ingest-staging --user "$MINIO_INGEST_USER" >/dev/null ;;
    esac
    echo "user $MINIO_INGEST_USER: ready, policy ingest-staging attached"
  '
