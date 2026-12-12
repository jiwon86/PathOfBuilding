# POB AGENT (BETA) — Linux Docker 공개 베타 배포 · 운영 런북

> **목적**: 이번 주 PoE 2 정출에 맞춰 `POB AGENT (BETA)`를 **Linux VPS + Docker Compose + Cloudflare**로 안전하게 공개 운영하고, 정출 직후 쏟아지는 패시브 트리·스킬·한국어 사전 핫픽스를 신속하게(5분 목표, 시스템·빌드 캐시에 따라 상이) 무사고로 반영하기 위한 실전 운영 매뉴얼입니다.

---

## 1. 아키텍처 개요

```text
[유저 브라우저]
      │ HTTPS (TLS · DDoS · /assets/* · /api/tree-assets/* 엣지 캐시)
      ▼
[Cloudflare Edge]
      │ Origin HTTPS / Cloudflare Tunnel
      ▼
[로컬 리버스 프록시 (Caddy / Nginx / cloudflared — 127.0.0.1)]
      │ 신뢰 프록시 헤더 (CF-Connecting-IP / X-Forwarded-For)
      ▼
[Docker 컨테이너: web (127.0.0.1:8765 → 8765)]
  ├── Static UI: pob_ai/web/ui/dist/ (Node 22 멀티스테이지 빌드)
  ├── Headless PoE 1 + PoE 2 Engine (Linux LuaJIT + lua-utf8.so + zlib1g)
  ├── Static Korean i18n Bundle: /app/pob_ai/web/data/i18n (GGPK 불필요)
  └── Named Volumes:
        ├── web-state → /var/lib/pob (sessions.sqlite3 · feedback.sqlite3 · analytics.sqlite3)
        └── web-cache → /app/pob_ai/out (스프라이트 · 아이템 아트워크 캐시)
```

### 권장 서버 스펙 (서울/도쿄 Linux VPS — Ubuntu 24.04 LTS)
- **정출 주말 스파이크(토~월 3일간)**: **8 vCPU / 16~32 GB RAM / SSD 40 GB+** (`POB_RECOMMEND_MAX_CONCURRENT=2` 또는 `3`, `POB_RECOMMEND_MAX_QUEUED=16`)
- **평시 1개월 베타 운영**: **4 vCPU / 8~16 GB RAM / SSD 40 GB+** (`POB_RECOMMEND_MAX_CONCURRENT=1` 또는 `2`, `POB_RECOMMEND_MAX_QUEUED=8`)

---

## 2. 최초 서버 배포 절차 (Ubuntu 24.04 VPS)

### 2.1 Docker 설치 & 코드 체크아웃
```bash
# Docker Engine + Compose 플러그인 설치
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"
# 재로그인 후 확인
docker compose version

# 저장소 클론
git clone <YOUR_REPO_URL> /srv/pob-agent
cd /srv/pob-agent
```

### 2.2 환경 변수 파일(`.env`) 작성
저장소 루트(`/srv/pob-agent/.env`)에 운영 값을 지정합니다.

```env
# (기본값은 docker-compose.yml에 Git 추적됨 — 서버 .env에는 긴급 롤백 시에만 임시 재정의)
# POE2_REVISION=7567f615ecad84b2826537bbe2435cc93b764fa3

# 프로세스 전역 PoB 워커 상한 및 컨테이너 메모리 상한 (8 vCPU / 16 GB RAM 기준 4 / 8g 권장)
# 주의: POB_AI_MAX_WORKERS는 반드시 POB_RECOMMEND_MAX_CONCURRENT보다 커야 함 (일반 세션용 여유 슬롯 확보)
POB_AI_MAX_WORKERS=4
POB_MEM_LIMIT=8g

# 동시 추천 워커 수 및 최대 대기열 길이 (8 vCPU 기준 2 / 12 권장)
POB_RECOMMEND_MAX_CONCURRENT=2
POB_RECOMMEND_MAX_QUEUED=12

# SQLite 영속 세션 보존 상한 (Docker 기본 500개, 로컬 기본 20개 · 메모리 활성 엔진 수와는 분리)
POB_SESSION_STORE_LIMIT=500

# 신뢰 리버스 프록시 CIDR (기본 OFF)
# 주의: 호스트의 cloudflared/Caddy가 Docker 127.0.0.1:8765로 접속하면
# 컨테이너 내부에서는 루프백(127.0.0.1)이 아니라 Docker 브리지 게이트웨이 IP로 관측됩니다!
# 먼저 컨테이너를 1회 기동한 뒤 아래 2.3단계 명령으로 실제 게이트웨이 단일 IP(/32 또는 /128)를 확인해 넣으세요.
POB_TRUST_PROXY=

# (선택) 신규 버그 제보·건의 접수 시 운영자 알림 웹훅 URL (기본 꺼짐)
# 설정 시 로컬 SQLite 저장 후 일반 JSON {id, kind, title, game}만 전송 (연락처·본문·공유코드 미포함)
# POB_FEEDBACK_WEBHOOK_URL=https://your-webhook-receiver.example/pob-feedback
```

> [!CAUTION]
> - `POB_TRUST_PROXY` / `--trust-proxy`에는 반드시 **원본 `X-Forwarded-For`/`CF-Connecting-IP` 헤더를 정리하고 직접 연결하는 신뢰 프록시 단일 주소(`/32` 또는 `/128`)만** 등록하세요.
> - Docker 브리지 게이트웨이 IP 대신 `127.0.0.1/32`만 넣으면 모든 외부 사용자가 하나의 프록시 IP로 묶여 Rate Limit을 공유하게 됩니다.
> - 컨테이너는 기본적으로 `127.0.0.1:8765`에만 바인딩되므로 외부에서 8765 포트로 직접 접근할 수 없습니다.

### 2.3 컨테이너 빌드 · 기동 및 Docker 브리지 신뢰 프록시 설정
```bash
docker compose up -d --build web

# 헬스체크 확인 (PoE 1 & PoE 2 모두 true 확인)
curl -fsS http://127.0.0.1:8765/api/health

# 호스트 프록시(cloudflared/Caddy)가 컨테이너에 도달할 때 관측되는 브리지 게이트웨이 IP 조회
docker inspect -f '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}' "$(docker compose ps -q web)"
```

조회된 게이트웨이 주소(예: `172.18.0.1`)를 `.env`에 단일 CIDR로 등록하고 재적용합니다.
```env
POB_TRUST_PROXY=172.18.0.1/32
```
```bash
docker compose up -d web
```

**신뢰 프록시 동작 검증 (배포 직후 필수 — 실제 Rate Limit 경로에서 검증)**:
1. `cloudflared` 또는 Caddy를 경유해 서로 다른 2개의 외부 IP(예: PC + 모바일 LTE)에서 실제 제한 경로(`POST /api/sessions/import`에 의도적 빈 본문 `{}` 전송)를 테스트합니다.
   - IP A에서 10회 초과 시 `429 Too Many Requests` (`Retry-After` + JSON `retryAfter`)가 반환될 때, IP B에서는 여전히 `400 Bad Request`가 반환되어야 IP 격리가 정상 동작하는 것입니다.
2. 호스트 방화벽 및 Caddy가 외부의 임의 `X-Forwarded-For`/`CF-Connecting-IP` 위조 헤더를 무시하고 덮어쓰는지 확인합니다.

- 컨테이너는 비루트(`USER 10001:10001`), 읽기 전용 루트 파일시스템(`read_only: true`), `cap_drop: [ALL]`, `--public` 모드로 자동 기동됩니다.
- **세션 보존 한도 및 장기 보관 안내**: `web-state` 볼륨(`/var/lib/pob/sessions.sqlite3`)은 컨테이너 재시작을 견디며 최근 접근 순으로 최대 `POB_SESSION_STORE_LIMIT`개(Docker 기본 `500`개, 메모리 동시 활성 엔진 수와 분리)를 보관합니다. 상한 초과로 정리된 `/b/{sid}`에 F5 재접속 시 동일 브라우저의 `localStorage` 백업으로 투명 복원 가능하며, 영구 보관·타인 공유에는 반드시 상단 **웹 공유 링크(`#pob=...`) 복사** 또는 **PoB 공유코드 / `.xml` 내보내기**를 사용하도록 안내하세요. *(디스크 사용량은 빌드·Undo 이력 크기에 따라 가변적입니다.)*
- `--public` 모드 보호 정책 (IP당 60초 기준, 초과 시 `429` + `Retry-After` + JSON `retryAfter`):
  - `GET /api/sessions` 전체 목록 `404` 차단 (타인 빌드 목록 열람 방지)
  - 신규 빌드 생성: 10회 / 60초
  - 빌드 가져오기 + 추천안 열기 합산: 10회 / 60초
  - 빌드 추천 접수: 6회 / 60초 (동일 세션 중복 요청 시 진행 중 작업 `202` 재사용, 시세는 업로드 `pricesData` JSON만 허용해 서버 파일 경로 접근 차단)
  - 유효 버그 제보·건의: 5회 / 60초

---

## 3. 앞단 리버스 프록시 & Cloudflare 설정

### 옵션 A: Cloudflare Tunnel (`cloudflared`, 포트 개방 0개 — 가장 간편)
```bash
# VPS에 cloudflared 설치 후 대시보드에서 생성한 터널 토큰으로 등록
sudo cloudflared service install <TUNNEL_TOKEN>
```
Cloudflare Zero Trust → Public Hostname에서 `https://your-domain.com` → `http://127.0.0.1:8765` 연결.
(`cloudflared`가 호스트에서 Docker 8765 포트로 전달하므로, 2.3단계에서 조회한 Docker 브리지 게이트웨이 단일 CIDR을 `POB_TRUST_PROXY`에 등록합니다.)

### 옵션 B: Caddy (80/443 직접 오픈 + Cloudflare Orange Cloud 프록시)
> [!IMPORTANT]
> Caddy 앞단에 Cloudflare를 둘 때는 **방화벽(UFW/Security Group)에서 80/443 인바운드를 공식 Cloudflare IP 대역으로만 제한**하고, Caddy 글로벌 설정의 `trusted_proxies`에도 Cloudflare IP만 등록해 외부 클라이언트가 `X-Forwarded-For`/`CF-Connecting-IP`를 위조하지 못하게 차단해야 합니다.

`/etc/caddy/Caddyfile`:
```caddyfile
{
    servers {
        # Cloudflare 공식 IPv4 + IPv6 대역 (배포 시 https://www.cloudflare.com/ips/ 최신 목록 재확인)
        trusted_proxies static \
            173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 \
            141.101.64.0/18 108.162.192.0/18 190.93.240.0/20 188.114.96.0/20 \
            197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 \
            104.24.0.0/14 172.64.0.0/13 131.0.72.0/22 \
            2400:cb00::/32 2606:4700::/32 2803:f800::/32 2405:b500::/32 \
            2405:8100::/32 2a06:98c0::/29 2c0f:f248::/32
        trusted_proxies_strict
        client_ip_headers CF-Connecting-IP X-Forwarded-For
    }
}

your-domain.com {
    reverse_proxy 127.0.0.1:8765 {
        # 앱은 Docker gateway IP만 신뢰하므로 Caddy가 검증한 최종 클라이언트 IP 1개만 정규화해 전달
        header_up X-Forwarded-For {client_ip}
        # SSE 스트리밍(/api/jobs/{job_id}/stream) 버퍼링 방지
        flush_interval -1
    }
}
```

### Cloudflare 캐시 규칙 (성능·트래픽 절감 핵심)
- **캐시 대상 (서버가 `Cache-Control` 헤더 자동 발급)**:
  - `/assets/*`: `public, max-age=31536000, immutable` (Vite 해시 정적 번들)
  - `/api/tree-assets/*`: `public, max-age=86400` (패시브 트리 스프라이트·매니페스트)
  - `/og-card.png`, `/robots.txt`: 정적 캐시 가능
- **절대 캐시 금지 (Bypass)**:
  - `/api/sessions*`, `/api/jobs*` (SSE 포함), `/api/feedback`, `/api/admin*`, `/api/health`
- **SSE 타임아웃**: Cloudflare 기본 프록시에서 `/api/jobs/*/stream` SSE 연결이 끊기더라도 프론트엔드 `EventSource`가 자동 재연결·스냅샷 재조회를 수행합니다.

---

## 4. 하이브리드 패치 업데이트 절차 (클라이언트 당일 반영 + 업스트림 PoB 동기화)

> 상세 아키텍처·오버레이 자동 승격(`overlayPolicy`)·파일 소유권·장애 대응 기준은 **[HYBRID_DATA_PIPELINE.md](./HYBRID_DATA_PIPELINE.md)** 를 단일 기준(SSoT)으로 참고합니다.

### 트랙 A — GGG 클라이언트 패치 당일 (PoB 업스트림 미출시 시)
로컬 PC의 PoE 1 · PoE 2 클라이언트가 패치되면 PoB 업데이트를 기다리지 않고 통합 마이닝 CLI 1줄로 한국어 번들·플레이버·젬 실측 변경 이력(`client_gems_*.json.gz`)을 즉시 반영합니다.

```powershell
# 1) 클라이언트 아카이브 · 번역 커버리지 · 젬 차이 · PoB 미등록 신규 젬 사전 점검
python pob_ai/scripts/sync_client_data.py check --game poe2 --json

# 2) GGPK 추출 → 한국어 정적 번들/플레이버 갱신 → 젬 실측 오버레이 갱신
python pob_ai/scripts/sync_client_data.py sync --game poe2 --force-extract --json

# 3) 정적 DB 번들 재빌드(콜드 RePoE 아이콘 게이트 포함) 및 누락 아이콘 보강 후 운영 배포
python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --games poe2 --fresh-icon-cache --fail-on-missing-icons
# 아이콘 누락 감지 시 로컬 GGPK에서 WebP 번들 ZIP 갱신 후 재검증:
# python -m pob_ai.scripts.sync_client_icons --game poe2
# python pob_ai/scripts/sync_upstream.py check-icons --games poe2
.\pob_ai\scripts\deploy_prod.ps1
```

### 트랙 B — 공식 PoB 1 · PoB 2 업스트림 릴리즈 당일
업스트림 PoB 패치가 배포되면 **수동으로 `POE2_REVISION`을 편집하지 말고 통합 동기화 툴**로 일괄 반영합니다. 공식 PoB 버전이 `overlayPolicy.retiresAtPobVersion`에 도달하면 기존 클라이언트 젬 오버레이는 DB 빌드 시 자동 승격(비활성화)됩니다.

```powershell
# 1) 업스트림 최신 커밋 · 신규 트리/직업 · POE2_REVISION 정합성 · 오버레이 승격 상태 조회
python pob_ai/scripts/sync_upstream.py check

# 2) PoB 1 머지 + PoB 2 fast-forward + POE2_REVISION 일괄 고정 + i18n 갱신 +
#    DB 스냅샷 보관(--capture-history) + 호환성 게이트(DB 포함) + 커밋 + 오사카 원클릭 배포
python pob_ai/scripts/sync_upstream.py sync --capture-history --deploy
```

- 커밋·배포 전 변경 내역과 `retiredOverlays` 자동 승격 상태를 먼저 확인하려면 `--deploy` 대신 `python pob_ai/scripts/sync_upstream.py sync --capture-history`만 실행한 뒤, 필요 시 임시 프리뷰 스냅샷(`poe2-0.24.0-1_0`) 및 퇴역한 `client_gems_*.json.gz`를 정리하고 `.\pob_ai\scripts\deploy_prod.ps1`로 배포하면 됩니다.
- `docker-compose.yml`의 `POE2_REVISION`이 단일 기준(SSoT)이며, 오사카 `/srv/pob-agent/.env`에 구버전 `POE2_REVISION`이 남아 있으면 `deploy_osaka.sh`가 조용한 구버전 빌드를 막기 위해 즉시 실패(Fail-Loud)합니다.

### PoE 2 1.0 트리 선반영

[PoB2 PR #2699](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2699)는 1.0 패시브 트리를 추가합니다. 이 리비전에서 빠진 성유 조합은 [GGG 1.0.0 트리](https://github.com/grindinggear/poe2-skilltree-export/tree/73854d1d3484e99dac5a4f82f3b6e0ab9ee45c18)에서 가져옵니다. 키타바의 대장장이 노드와 특수 주얼 소켓 속성은 0.5와 1.0의 노드 ID, 이름, 효과가 일치하는 경우에 복구합니다.

`python pob_ai/scripts/export_poe2_1_0_tree_data.py`로 이 데이터를 재생성할 수 있습니다. 서버는 저장소에 포함된 데이터를 사용하며 기동할 때 다운로드하지 않습니다. 업스트림이 해당 속성을 제공하면 엔진은 그 값을 사용합니다. 다음 업스트림 동기화 때는 듀얼리스트·쉐도우의 비무장 피해, 성유 조합, 키타바 방어도 및 Voices 소켓 테스트로 보완 코드의 제거 여부를 확인합니다.

### 수동 단계 참고 (개별 트러블슈팅용)
### 1단계: 로컬 Windows PC(PoE 2 클라이언트 설치 환경)에서 캐시 갱신 후 정적 번들 추출
> **권장 (원커맨드 자동화)**: 개별 추출이나 i18n만 단독 실행해야 할 때도 `sync_client_data.py --targets i18n` 또는 `sync_client_i18n.py`를 사용합니다. 수동 트러블슈팅 시에는 `i18n_bundle export` CLI가 로컬 캐시를 읽어 번들로 묶으므로 **반드시 `--i18n-bundle-dir` 없이 기동한 로컬 개발 서버에서 캐시를 먼저 갱신**한 뒤 내보내세요.

```powershell
# 1) 로컬 PoE 2 클라이언트 패치 완료 확인
# 2) 로컬 개발 서버(번들 옵션 없이 기본 실행)에서 최신 한국어·키워드 캐시 갱신
Invoke-RestMethod "http://127.0.0.1:8765/api/i18n/poe1/ko?refresh=1" | Out-Null
Invoke-RestMethod "http://127.0.0.1:8765/api/i18n/poe2/ko?refresh=1" | Out-Null
Invoke-RestMethod "http://127.0.0.1:8765/api/games/poe2/keywords?refresh=1" | Out-Null

# 3) 갱신된 캐시와 네이티브 전투 설정 번역을 정적 압축 번들로 내보내기
python -m pob_ai.web.i18n_bundle export

# 4) 생성된 번들 확인 및 커밋·푸시 (pob_ai/web/data/i18n/*.json.gz + manifest.json)
git status pob_ai/web/data/i18n
git add pob_ai/web/data/i18n
git commit -m "chore(i18n): PoE 2 launch Korean bundle update"
git push
```

### 2단계: Git 원클릭 운영 배포 (로컬 Windows → GitHub → OCI 오사카)
운영 서버(`/srv/pob-agent`)에 읽기 전용 GitHub Deploy Key(`~/.ssh/github_ai_pob_deploy`)가 연결되어 있다면, 로컬에서 커밋 후 **단 한 줄**로 푸시·서버 풀·Docker 재빌드·헬스체크까지 자동 반영됩니다.

```powershell
# 로컬 Windows (f:\MY\Util\POB_AI)에서 원클릭 푸시 + 오사카 서버 재배포
.\pob_ai\scripts\deploy_prod.ps1
```

또는 오사카 서버에서 직접 실행할 수도 있습니다.
```bash
# VPS에서 최신 커밋 동기화 + 재빌드 + /api/health 자동 검증
# (PoE 2 버전 변경 시 먼저 /srv/pob-agent/.env 의 POE2_REVISION 40자 SHA를 갱신)
bash /srv/pob-agent/pob_ai/scripts/deploy_osaka.sh
```

> [!NOTE]
> `web-state` 볼륨의 `sessions.sqlite3`, `feedback.sqlite3`, `analytics.sqlite3`와 서버 전용 `.env`, `docker-compose.override.yml`은 Git 추적에서 제외되어 재배포 시에도 그대로 보존됩니다.

> [!WARNING]
> **같은 `treeVersion` 번호 안에서 핫픽스가 발생한 경우**: `/api/tree-assets/*`는 24시간(`max-age=86400`) 캐시되므로, 재배포 직후 Cloudflare 대시보드 → **Caching → Purge Cache**에서 `https://your-domain.com/api/tree-assets/*`를 퍼지해 주세요.

---

## 5. 일상 운영 · 관리자 대시보드(`/admin`) · 백업 명령어

### 운영자 대시보드 (`/admin`) — 실시간 방문자·트래픽·서버 상태·제보 관리
- `.env`에 Google OAuth 설정(`POB_GOOGLE_CLIENT_ID`, `POB_GOOGLE_CLIENT_SECRET`, `POB_PUBLIC_ORIGIN`)을 구성한 뒤 기본 최고 관리자 계정(`parkjack185@gmail.com`)으로 Google 로그인하면 `https://pobagent.com/admin`에서 실시간 운영 현황(일일 솔트 해시 UV/PV, 최근 5분 활성, 24시간/14일 차트, 모바일/PC 비율, PoE1/PoE2 비중, 기능 사용량, 429/5xx, 워커/메모리/대기열 상태, 버그 제보·건의 처리, `/admin/users` 회원·관리자 권한 관리)을 바로 이용할 수 있습니다.
- 관리자 권한(`is_admin=1`)이 없는 일반 계정이나 미로그인 상태에서는 `/api/admin/*` 엔드포인트가 자동으로 `401` / `403` 차단되며, 인증은 `HttpOnly; SameSite=Lax` + HTTPS `Secure` Google OAuth 세션 쿠키 및 변조 변경 요청의 동일 출처(CSRF) 검증으로 보호됩니다.

### 사용자 버그 제보 / 건의사항 조회 (운영자 전용 CLI) & 선택 알림 웹훅
공개 HTTP 목록을 열지 않으므로 아래 명령어로 컨테이너 내부 `feedback.sqlite3`를 직접 조회합니다.
- 실시간 알림이 필요하면 `.env`에 `POB_FEEDBACK_WEBHOOK_URL`을 설정하세요. 로컬 SQLite 저장 직후 `{ "id": "...", "kind": "bug"|"suggestion", "title": "...", "game": "poe1"|"poe2"|null }` 일반 JSON 1건만 전송하며, 연락처·본문·진단·공유코드는 외부로 내보내지 않습니다.

```bash
# 최근 접수 20건 요약 (연락처·본문 제외)
docker compose exec -T web python -m pob_ai.web.feedback_admin --session-dir /var/lib/pob list --limit 20

# 특정 접수 번호 상세 원문 및 첨부된 PoB 공유코드·오류 로그 조회
docker compose exec -T web python -m pob_ai.web.feedback_admin --session-dir /var/lib/pob show <접수번호>
```

### SQLite 일일 백업 및 무결성 검증 (cron 등록 권장, Fail-Loud)
```bash
set -euo pipefail
STAMP="$(date +%F-%H%M%S)"
BACKUP_DIR="/srv/pob-backups"
mkdir -p "$BACKUP_DIR"

# 컨테이너 내부에서 두 SQLite DB를 온라인 백업 + PRAGMA quick_check로 검증 (오류 시 즉시 실패)
docker compose exec -T web python -c "
from pathlib import Path
import sqlite3, sys

copied = []
for name in ('sessions.sqlite3', 'feedback.sqlite3', 'analytics.sqlite3'):
    src = Path('/var/lib/pob') / name
    if not src.exists():
        print(f'SKIP_NOT_CREATED:{name}')
        continue
    dst = Path('/tmp') / f'{name}.bak'
    with sqlite3.connect(f'file:{src}?mode=ro', uri=True) as s, sqlite3.connect(dst) as d:
        s.backup(d)
        check = d.execute('PRAGMA quick_check').fetchone()
        if not check or check[0] != 'ok':
            raise RuntimeError(f'quick_check failed for {name}: {check}')
    copied.append(name)
print('BACKED_UP:' + ','.join(copied))
"

for name in sessions.sqlite3 feedback.sqlite3 analytics.sqlite3; do
  if docker compose exec -T web test -f "/tmp/${name}.bak"; then
    docker compose cp "web:/tmp/${name}.bak" "${BACKUP_DIR}/${name%.sqlite3}-${STAMP}.sqlite3"
    docker compose exec -T web rm -f "/tmp/${name}.bak"
  fi
done
ls -lh "${BACKUP_DIR}"/*"${STAMP}.sqlite3"
```

### 장애 시 즉시 점검 체크리스트
1. 컨테이너 상태·로그 확인: `docker compose ps` / `docker compose logs --tail=200 web`
2. 메모리·워커 포화 확인: `docker stats --no-stream` (메모리 85% 초과 시 `POB_RECOMMEND_MAX_CONCURRENT=1`로 축소 후 `docker compose up -d web`)
3. 즉시 롤백: 직전 커밋 또는 직전 `POE2_REVISION`으로 복구 후 `docker compose up -d --build web`
