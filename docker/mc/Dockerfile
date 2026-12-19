# MinIO client (mc) built from the last community source release.
#
# Same pattern as docker/minio/Dockerfile: the mc repository is archived
# with MinIO's, so we build it ourselves from a pinned tag and verified
# commit. mc is the admin tool for users, policies and buckets.
# Local development only.

# ---------- 1. build ----------
# mc's go.mod asks for Go 1.23; Go 1.24.8 builds it (newer toolchains build
# older modules), so we reuse the toolchain image already pinned for MinIO.
FROM golang:1.24.8-bookworm@sha256:4ed690d6649d63c312b99a6120025ec79ce3b542968a37da53d6236c7c61a848 AS build

ARG MC_TAG=RELEASE.2025-08-13T08-35-41Z
# Commit the (annotated) tag points to when we pinned it. The build fails
# if the tag is ever moved.
ARG MC_COMMIT=7394ce0dd2a80935aded936b09fa12cbb3cb8096

WORKDIR /src
RUN git clone --depth 1 --branch "${MC_TAG}" https://github.com/minio/mc.git . \
 && test "$(git rev-parse HEAD)" = "${MC_COMMIT}"

# Download dependencies as a separate, retried step; the cache mount keeps
# finished modules across attempts so a dropped connection costs little.
RUN --mount=type=cache,target=/go/pkg/mod \
    for attempt in 1 2 3 4 5; do \
      go mod download && exit 0; \
      echo "go mod download failed (attempt ${attempt}/5), retrying in 10s"; sleep 10; \
    done; exit 1

# Same flags as upstream's release build: static binary, version stamped in.
RUN --mount=type=cache,target=/go/pkg/mod \
    CGO_ENABLED=0 go build -tags kqueue -trimpath \
      --ldflags "$(MC_RELEASE=RELEASE go run buildscripts/gen-ldflags.go)" \
      -o /out/mc

# ---------- 2. runtime ----------
FROM debian:bookworm-20251208-slim@sha256:e899040a73d36e2b36fa33216943539d9957cba8172b858097c2cabcdb20a3e2

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 1000 --create-home mc

COPY --from=build /out/mc /usr/local/bin/mc

USER mc
ENTRYPOINT ["mc"]
CMD ["--help"]
