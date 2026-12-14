# syntax=docker/dockerfile:1

FROM node:22-bookworm-slim AS frontend
WORKDIR /ui
COPY pob_ai/web/ui/package.json pob_ai/web/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY pob_ai/web/ui/ ./
RUN npm run build

FROM debian:bookworm-slim AS source-tools
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# Fetch the official checkout by full commit ID, then export only runtime inputs.
FROM source-tools AS poe2-source
ARG POE2_REVISION=3d6df1a6600976d50131baa5698e606f31e51db5
RUN set -eu; \
    case "$POE2_REVISION" in *[!0-9a-f]*|'') echo 'POE2_REVISION must be a full lowercase Git SHA' >&2; exit 1;; esac; \
    test "${#POE2_REVISION}" -eq 40; \
    git init -q /tmp/poe2; \
    git -C /tmp/poe2 fetch -q --depth=1 https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git "$POE2_REVISION"; \
    git -C /tmp/poe2 checkout -q --detach FETCH_HEAD; \
    test "$(git -C /tmp/poe2 rev-parse HEAD)" = "$POE2_REVISION"; \
    mkdir /poe2; \
    git -C /tmp/poe2 archive --output=/tmp/poe2.tar HEAD src runtime/lua manifest.xml LICENSE.md; \
    tar -xf /tmp/poe2.tar -C /poe2; \
    rm -rf /tmp/poe2 /tmp/poe2.tar

FROM source-tools AS luajit-build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl unzip \
    && rm -rf /var/lib/apt/lists/*
# PoB uses the LuaJIT syntax backports in this revision. Build both the interpreter
# and the UTF-8 C module against these headers and the same shared library.
RUN set -eu; \
    luajit_revision=2460b3ff93a1c955de3d62cfc825de7d68dc272e; \
    git init -q /tmp/luajit; \
    git -C /tmp/luajit fetch -q --depth=1 https://github.com/LuaJIT/LuaJIT.git "$luajit_revision"; \
    git -C /tmp/luajit checkout -q --detach FETCH_HEAD; \
    test "$(git -C /tmp/luajit rev-parse HEAD)" = "$luajit_revision"; \
    make -C /tmp/luajit -j"$(nproc)" BUILDMODE=dynamic; \
    make -C /tmp/luajit BUILDMODE=dynamic install DESTDIR=/tmp/luajit-install; \
    install -d /native/usr/local/lib/lua/5.1; \
    cp -a /tmp/luajit-install/usr/local/lib/libluajit-5.1.so.* /native/usr/local/lib/; \
    curl -fsSL https://luarocks.org/luautf8-0.1.6-1.src.rock -o /tmp/luautf8.src.rock; \
    printf '%s  %s\n' 37901bc127c4afe9f611bba58af7b12eda6599fc270e1706e2f767807dfacd82 /tmp/luautf8.src.rock | sha256sum -c -; \
    unzip -p /tmp/luautf8.src.rock 0.1.6.tar.gz > /tmp/luautf8.tar.gz; \
    tar -xzf /tmp/luautf8.tar.gz -C /tmp; \
    cc -O2 -fPIC -shared -I/tmp/luajit/src /tmp/luautf8-0.1.6/lutf8lib.c \
        -L/tmp/luajit-install/usr/local/lib -lluajit-5.1 \
        -o /native/usr/local/lib/lua/5.1/lua-utf8.so; \
    install -Dm644 /tmp/luajit/COPYRIGHT /native/usr/local/share/licenses/luajit/COPYRIGHT; \
    install -Dm644 /tmp/luautf8-0.1.6/LICENSE /native/usr/local/share/licenses/luautf8/LICENSE; \
    LD_LIBRARY_PATH=/native/usr/local/lib LUA_CPATH='/native/usr/local/lib/lua/5.1/?.so' \
        /tmp/luajit/src/luajit -e 'local n = 0; n += 1; assert(n == 1); assert(require("lua-utf8").len("abc") == 3)'

FROM python:3.12-slim-bookworm AS runtime
ARG POE2_REVISION=3d6df1a6600976d50131baa5698e606f31e51db5
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    POE2_REVISION=${POE2_REVISION} \
    POB2_REPO_ROOT=/opt/poe2 \
    POB_I18N_BUNDLE_DIR=/app/pob_ai/web/data/i18n \
    POB_DB_BUNDLE_DIR=/app/pob_ai/web/data/db \
    HOME=/var/lib/pob
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates zlib1g \
    && rm -rf /var/lib/apt/lists/*
COPY --from=luajit-build /native/ /
RUN ldconfig \
    && python -c "from ctypes import CDLL; CDLL('libluajit-5.1.so.2'); CDLL('libz.so.1')"
COPY pob_ai/web/requirements.txt /tmp/pob-web-requirements.txt
RUN pip install --no-cache-dir -r /tmp/pob-web-requirements.txt \
    && rm /tmp/pob-web-requirements.txt

COPY manifest.xml LICENSE.md ./
COPY src/ src/
COPY runtime/lua/ runtime/lua/
COPY pob_ai/ pob_ai/
COPY --from=poe2-source /poe2/ /opt/poe2/
COPY --from=frontend /ui/dist/ pob_ai/web/ui/dist/

RUN test -s "$POB_I18N_BUNDLE_DIR/manifest.json" \
    && mkdir -p /var/lib/pob \
    && python -m pob_ai.web.build_db_bundle --out "$POB_DB_BUNDLE_DIR" --i18n-dir "$POB_I18N_BUNDLE_DIR" \
        --history-dir /app/pob_ai/web/data/db_history \
    && test -s "$POB_DB_BUNDLE_DIR/poe1/index.json.gz" \
    && test -s "$POB_DB_BUNDLE_DIR/poe2/index.json.gz" \
    && test -s "$POB_DB_BUNDLE_DIR/poe1/details.sqlite" \
    && test -s "$POB_DB_BUNDLE_DIR/poe2/details.sqlite" \
    && test -s "$POB_DB_BUNDLE_DIR/poe1/history.json.gz" \
    && test -s "$POB_DB_BUNDLE_DIR/poe2/history.json.gz" \
    && test -s "$POB_DB_BUNDLE_DIR/poe1/affixes.json.gz" \
    && test -s "$POB_DB_BUNDLE_DIR/poe2/affixes.json.gz" \
    && chmod -R a+rX "$POB_DB_BUNDLE_DIR" \
    && groupadd --gid 10001 pob \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /var/lib/pob --shell /usr/sbin/nologin pob \
    && install -d -m 0700 -o 10001 -g 10001 /var/lib/pob \
        /app/pob_ai/out/item_assets /app/pob_ai/out/i18n /app/pob_ai/out/web-sprites \
    && chown -R 10001:10001 /var/lib/pob /app/pob_ai/out/item_assets
ENV POB_SESSION_STORE_LIMIT=500
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3).close()"]
CMD ["python", "-m", "pob_ai.web", "--host", "0.0.0.0", "--public", "--session-dir", "/var/lib/pob"]
