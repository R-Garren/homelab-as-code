# Pocket News image (ADR 0010): Calibre for the recipe, ebook-convert,
# calibredb and calibre-server, plus Python libraries for build.py.
# Built by Portainer from this folder when the news stack is deployed.

# Debian 13 slim, pinned by its dated tag and digest (check hub.docker.com/_/debian before bumping)
FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

# Calibre's official Linux build, pinned by version and by the SHA-512 Calibre
# publishes at https://calibre-ebook.com/signatures/calibre-<version>-x86_64.txz.sha512
ARG CALIBRE_VERSION=9.20.0
ARG CALIBRE_SHA512=0768f5651f00e47d5531cbc8d3365194d95a39dbc1d07e319610c9d9ed45d6383b8c179a4e8aec79c03b7b0ed5eff6ca0d456eeecf4faffa9e27e8661224f197

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    TZ=America/New_York \
    PATH=/opt/calibre:$PATH \
    QT_QPA_PLATFORM=offscreen \
    CALIBRE_CONFIG_DIRECTORY=/tmp/calibre-config \
    CALIBRE_TEMP_DIR=/tmp \
    CALIBRE_CACHE_DIRECTORY=/tmp/calibre-cache \
    PYTHONDONTWRITEBYTECODE=1

# Libraries Calibre's Qt needs without a display (calibre-ebook.com/download_linux),
# tini to reap Calibre's worker processes, and Debian's Python packages for build.py.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl xz-utils tini tzdata \
      libegl1 libopengl0 libgl1 libxcb-cursor0 libxkbcommon0 libfontconfig1 libfreetype6 \
      libglib2.0-0t64 libdbus-1-3 libnss3 \
      python3 python3-yaml python3-pil python3-feedparser python3-lxml \
 && curl -fsSL -o /tmp/calibre.txz \
      "https://download.calibre-ebook.com/${CALIBRE_VERSION}/calibre-${CALIBRE_VERSION}-x86_64.txz" \
 && echo "${CALIBRE_SHA512}  /tmp/calibre.txz" | sha512sum -c - \
 && mkdir -p /opt/calibre \
 && tar -xJf /tmp/calibre.txz -C /opt/calibre \
 && rm /tmp/calibre.txz \
 && apt-get purge -y curl xz-utils \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

# An unprivileged user owns the library (Debian already has a "news" user, uid 9); the image's /library seeds the named volume.
RUN useradd --system --uid 10001 --home-dir /library --shell /usr/sbin/nologin pocketnews \
 && mkdir -p /library \
 && chown pocketnews:pocketnews /library

COPY app/ /app/
COPY paper.yaml style.css /app/
COPY fonts/ /app/fonts/
COPY art/ /app/art/

USER pocketnews
WORKDIR /library
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini", "--", "python3", "/app/scheduler.py"]
