#!/usr/bin/env bash
# OCI 오사카 운영 서버(/srv/pob-agent) Git 기반 무중단 재빌드 · 헬스체크 배포 스크립트
set -euo pipefail

APP_DIR="${POB_APP_DIR:-/srv/pob-agent}"
REMOTE="${POB_DEPLOY_REMOTE:-origin}"
BRANCH="${POB_DEPLOY_BRANCH:-dev}"
HEALTH_URL="${POB_HEALTH_URL:-http://127.0.0.1:8765/api/health}"

cd "$APP_DIR"

if [[ ! -d .git ]]; then
  echo "[ERROR] $APP_DIR 는 Git 저장소가 아닙니다. 먼저 Git 원격을 연결하세요." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  echo "[ERROR] $APP_DIR/.env 파일이 없습니다. 운영 환경 변수를 먼저 설정하세요." >&2
  exit 1
fi

# 추적 중인 파일에 예기치 않은 로컬 수정이 있으면 덮어쓰지 않고 즉시 중단
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "[ERROR] 서버 워킹 트리에 커밋되지 않은 변경 사항이 있습니다:" >&2
  git status -s >&2
  exit 1
fi

echo "[1/4] 원격 저장소 최신 커밋 가져오기 ($REMOTE/$BRANCH)..."
git fetch "$REMOTE" "$BRANCH"

CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$CURRENT_BRANCH" != "$BRANCH" ]]; then
  git checkout "$BRANCH"
fi

echo "[2/4] Fast-forward 동기화..."
git pull --ff-only "$REMOTE" "$BRANCH"
echo "      배포 커밋: $(git log -1 --oneline)"

# docker-compose.yml의 POE2_REVISION을 단일 기준(SSoT)으로 유지:
# .env에 구버전 POE2_REVISION이 남아 있으면 조용히 옛날 PoB2로 빌드되는 사고를 차단한다.
COMPOSE_POE2_SHA="$(sed -nE 's/.*POE2_REVISION:-([0-9a-f]{40}).*/\1/p' docker-compose.yml | head -n 1)"
ENV_POE2_SHA="$(sed -nE 's/^POE2_REVISION=([0-9a-f]{40}).*/\1/p' .env | head -n 1)"
if [[ -n "$ENV_POE2_SHA" && -n "$COMPOSE_POE2_SHA" && "$ENV_POE2_SHA" != "$COMPOSE_POE2_SHA" && "${POB_ALLOW_ENV_POE2_OVERRIDE:-0}" != "1" ]]; then
  echo "[ERROR] .env의 POE2_REVISION($ENV_POE2_SHA)이 docker-compose.yml($COMPOSE_POE2_SHA)과 다릅니다!" >&2
  echo "        .env에서 POE2_REVISION 줄을 제거해 docker-compose.yml을 단일 기준으로 쓰거나, 의도적 롤백이면 POB_ALLOW_ENV_POE2_OVERRIDE=1을 지정하세요." >&2
  exit 1
fi
echo "      PoE 2 대상 SHA: ${ENV_POE2_SHA:-$COMPOSE_POE2_SHA}"

echo "[3/4] Docker 웹 컨테이너 재빌드 및 재기동..."
docker compose up -d --build web

echo "[4/4] 로컬 헬스체크 대기 ($HEALTH_URL)..."
for i in $(seq 1 60); do
  if BODY="$(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)"; then
    echo "[OK] 헬스체크 통과 (${i}회차): $BODY"
    docker compose ps
    exit 0
  fi
  sleep 2
done

echo "[ERROR] 120초 내에 헬스체크를 통과하지 못했습니다. 최근 컨테이너 로그:" >&2
docker compose logs --tail=80 web >&2
exit 1
