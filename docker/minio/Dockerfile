# MinIO server built from the last community source release.
#
# Why build it ourselves: the MinIO community repository was archived in
# April 2026 and official community images are no longer published.
# Local development only: this release receives no further security fixes.
#
# Two stages:
#   1. build   - Go toolchain compiles the server from a pinned git tag.
#   2. runtime - slim Debian with only the binary, curl (health check) and CA certs.

# ---------- 1. build ----------
FROM golang:1.24.8-bookworm@sha256:4ed690d6649d63c312b99a6120025ec79ce3b542968a37da53d6236c7c61a848 AS build

ARG MINIO_TAG=RELEASE.2025-10-15T17-29-55Z
# Commit the tag pointed to when we pinned it. The build fails if the tag
# is ever moved, so the same Dockerfile always builds the same code.
ARG MINIO_COMMIT=9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a

WORKDIR /src
RUN git clone --depth 1 --branch "${MINIO_TAG}" https://github.com/minio/minio.git . \
 && test "$(git rev-parse HEAD)" = "${MINIO_COMMIT}"

# Download dependencies as a separate, retried step. The cache mount keeps
# modules that finished downloading across attempts and rebuilds, so a
# dropped connection only costs the missing modules, not the whole set.
RUN --mount=type=cache,target=/go/pkg/mod \
    for attempt in 1 2 3 4 5; do \
      go mod download && exit 0; \
      echo "go mod download failed (attempt ${attempt}/5), retrying in 10s"; sleep 10; \
    done; exit 1

# Same flags as upstream's `make build`: static binary (no C libraries),
# version info stamped in via ldflags.
RUN --mount=type=cache,target=/go/pkg/mod \
    CGO_ENABLED=0 go build -tags kqueue -trimpath \
      --ldflags "$(MINIO_RELEASE=RELEASE go run buildscripts/gen-ldflags.go)" \
      -o /out/minio

# ---------- 2. runtime ----------
FROM debian:bookworm-20251208-slim@sha256:e899040a73d36e2b36fa33216943539d9957cba8172b858097c2cabcdb20a3e2

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 1000 --home-dir /data minio \
 && mkdir -p /data && chown minio /data

COPY --from=build /out/minio /usr/local/bin/minio

USER minio
VOLUME ["/data"]
EXPOSE 9000 9001

HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
  CMD curl -fsS http://localhost:9000/minio/health/live || exit 1

ENTRYPOINT ["minio"]
CMD ["server", "/data", "--console-address", ":9001"]
