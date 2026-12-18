"""POB AGENT 개인정보처리방침(/privacy) 및 이용약관(/terms) 정적 한·영 HTML 응답."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.routing import Route

CONTACT_EMAIL = "pobagent@gmail.com"

_BASE_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans KR", Roboto, sans-serif;
  background: #0e0d12;
  color: #e4ded3;
  line-height: 1.65;
}
.wrap {
  max-width: 820px;
  margin: 0 auto;
  padding: 36px 20px 64px;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 18px;
  border-bottom: 1px solid rgba(200, 165, 103, 0.25);
  margin-bottom: 28px;
}
.brand {
  font-weight: 800;
  letter-spacing: 0.08em;
  color: #e5c37a;
  text-decoration: none;
  font-size: 16px;
}
nav { display: flex; gap: 14px; font-size: 13px; }
nav a { color: #b9b1a3; text-decoration: none; }
nav a:hover, nav a.active { color: #e5c37a; }
h1 { font-size: 26px; margin: 0 0 6px; color: #f4e6c6; }
.updated { font-size: 13px; color: #9c9487; margin-bottom: 26px; }
section {
  background: #15141b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 8px;
  padding: 20px 22px;
  margin-bottom: 18px;
}
h2 { font-size: 17px; margin: 0 0 10px; color: #e5c37a; }
p { margin: 0 0 10px; font-size: 14px; color: #d7d0c4; }
ul { margin: 6px 0 10px 20px; padding: 0; font-size: 14px; color: #d7d0c4; }
li { margin-bottom: 5px; }
code {
  background: rgba(255, 255, 255, 0.07);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12.5px;
  color: #f0d8a0;
}
a { color: #e5c37a; }
footer {
  margin-top: 32px;
  padding-top: 16px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  font-size: 12px;
  color: #8b8479;
}
"""


def _render_page(*, title: str, active: str, body_html: str) -> HTMLResponse:
    privacy_cls = ' class="active"' if active == "privacy" else ""
    terms_cls = ' class="active"' if active == "terms" else ""
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} — POB AGENT</title>
  <meta name="description" content="{title} for POB AGENT (https://pobagent.com)" />
  <link rel="canonical" href="https://pobagent.com/{active}" />
  <style>{_BASE_STYLE}</style>
</head>
<body>
  <div class="wrap">
    <header>
      <a class="brand" href="/">POB AGENT</a>
      <nav>
        <a href="/">Home</a>
        <a href="/privacy"{privacy_cls}>개인정보처리방침 / Privacy</a>
        <a href="/terms"{terms_cls}>이용약관 / Terms</a>
      </nav>
    </header>
    {body_html}
    <footer>
      POB AGENT (<a href="https://pobagent.com">https://pobagent.com</a>) · Contact:
      <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a><br />
      This product isn't affiliated with or endorsed by Grinding Gear Games in any way.
    </footer>
  </div>
</body>
</html>"""
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=3600"})


_PRIVACY_BODY = f"""
<h1>개인정보처리방침 · Privacy Policy</h1>
<div class="updated">시행일 / Effective Date: 2026-12-12 · 서비스 / Service: POB AGENT (https://pobagent.com)</div>

<section>
  <h2>1. 수집하는 정보 (Information We Collect)</h2>
  <p>POB AGENT는 Path of Exile 1 &amp; 2 웹 빌드 계산기 및 DB 서비스 제공을 위해 최소한의 정보만 수집합니다.</p>
  <ul>
    <li><strong>Google 로그인(선택 사항)</strong>: Google OAuth 2.0 기본 프로필 범위(<code>openid</code>, <code>email</code>, <code>profile</code>)를 통해 고유 식별자(<code>sub</code>), 이메일 주소, 표시 이름, 프로필 이미지 URL만 수집합니다. Gmail, Google Drive 등 다른 Google 서비스 데이터에는 일절 접근하지 않습니다.</li>
    <li><strong>빌드 저장 데이터</strong>: 사용자가 직접 작성하거나 가져온 Path of Building 빌드 데이터(XML 및 요약 수치).</li>
    <li><strong>필수 쿠키</strong>: 로그인 상태 유지(<code>pob_user_session</code>) 및 비로그인 세션 소유권 보호(<code>pob_session_owner</code>)를 위한 HttpOnly 보안 쿠키.</li>
    <li><strong>이용 통계</strong>는 매일 바뀌는 익명 방문자 키를 이용해 페이지 조회, 기능 사용, 빌드·가이드 탭 조회와 활성 이용 시간을 집계합니다. 활성 시간은 화면이 보이고 창에 포커스가 있을 때 마지막 조작 후 최대 30초까지 추정합니다. 탭·시간 통계에는 입력 내용, 포인터 좌표, 빌드 ID나 페이지 주소를 보내지 않습니다.</li>
    <li><strong>아이템 파싱 오류 진단 원문</strong>: 공식 게임 아이템 헤더가 확인된 붙여넣기가 오류로 실패한 경우에만 <code>Unique ID</code>·거래 메모·식별 정보를 제거한 정제 원문을 오류 해결 목적으로 기록합니다(비-아이템 클립보드는 저장하지 않습니다).</li>
  </ul>
  <p><em>English Summary:</em> When you optionally sign in with Google, POB AGENT requests only basic OpenID scopes (<code>openid</code>, <code>email</code>, <code>profile</code>) to receive your Google subject ID, email address, display name, and avatar URL. We do not access any other Google user data. We also store the PoB builds you create or save, use strictly necessary HttpOnly cookies for authentication and session ownership, and retain sanitized official game-item text (stripped of Unique IDs and notes) for up to 7 days solely when an item paste fails to parse.</p>
</section>

<section>
  <h2>2. 정보의 이용 목적 (How We Use Your Information)</h2>
  <ul>
    <li>Google 계정 인증 및 PC·모바일 기기 간 <strong>내 빌드(My Builds)</strong> 영구 저장·이어서 편집·삭제 기능 제공</li>
    <li>공유된 빌드 링크(<code>/b/...</code>)의 원본 소유자 보호 및 무단 수정 방지</li>
    <li>서비스 장애 대응, 악성 트래픽 차단 및 계산 품질 개선</li>
    <li>화면과 기능의 사용 빈도 및 활성 이용 시간을 분석해 사용성 개선</li>
  </ul>
  <p>We use daily rotating visitor keys to measure page and tab views, feature usage and estimated active time. Tab and time reports contain counts and durations only, without input contents, pointer coordinates, build IDs or URLs.</p>
  <p>수집한 개인정보는 제3자에게 판매, 대여하거나 광고 타겟팅 목적으로 제공하지 않습니다.</p>
  <p><em>English Summary:</em> Your Google account details are used solely to authenticate you, associate your saved builds with your account so you can edit them across devices, and protect your builds from unauthorized edits. We never sell or share your personal data with third parties for advertising or profiling.</p>
</section>

<section>
  <h2>3. 보관 기간 및 삭제 (Data Retention &amp; Deletion)</h2>
  <ul>
    <li>로그인 세션 쿠키는 최대 30일간 유지되며, <strong>로그아웃</strong> 시 서버 세션이 즉시 삭제됩니다.</li>
    <li>계정에 저장된 빌드는 사용자가 <strong>내 빌드</strong> 메뉴에서 언제든지 직접 삭제할 수 있습니다.</li>
    <li>아이템 파싱 오류 진단을 위해 기록된 정제 원문은 생성 후 <strong>7일이 지나면 자동으로 영구 파기</strong>됩니다.</li>
    <li>계정 및 연결된 모든 데이터의 완전 삭제를 원하시면 <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>으로 요청해 주시면 지체 없이 파기합니다.</li>
  </ul>
  <p><em>English Summary:</em> Login sessions expire after 30 days or immediately upon sign-out. Sanitized item failure snapshots are automatically purged after 7 days. You may delete any saved build at any time from "My Builds", or request full account deletion by emailing <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
</section>

<section>
  <h2>4. 보안 조치 (Security)</h2>
  <p>모든 통신은 HTTPS(TLS)로 암호화되며, 인증 세션 토큰은 SHA-256 해시 형태로만 저장하고 <code>HttpOnly</code>·<code>SameSite=Lax</code>·<code>Secure</code> 쿠키 정책과 PKCE(<code>S256</code>) OAuth 검증을 적용합니다.</p>
  <p><em>English Summary:</em> All traffic is encrypted over HTTPS, session tokens are stored only as SHA-256 hashes, cookies use <code>HttpOnly</code>/<code>SameSite=Lax</code>/<code>Secure</code> flags, and Google sign-in uses OAuth 2.0 Authorization Code flow with PKCE (<code>S256</code>).</p>
</section>

<section>
  <h2>5. 문의처 (Contact)</h2>
  <p>개인정보 보호 관련 문의 또는 삭제 요청: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a></p>
</section>
"""

_TERMS_BODY = f"""
<h1>이용약관 · Terms of Service</h1>
<div class="updated">시행일 / Effective Date: 2026-12-12 · 서비스 / Service: POB AGENT (https://pobagent.com)</div>

<section>
  <h2>1. 서비스 소개 (Service Overview)</h2>
  <p>POB AGENT는 Path of Exile 1 및 Path of Exile 2 이용자를 위한 무료 웹 기반 Path of Building 빌드 편집기, 빌드 분석·추천 도구 및 게임 DB 조회 서비스입니다.</p>
  <p><em>English Summary:</em> POB AGENT provides a free web-based Path of Building editor, build analyzer/recommender, and item/gem/passive database for Path of Exile 1 and Path of Exile 2.</p>
</section>

<section>
  <h2>2. 계정 및 빌드 데이터 (Accounts &amp; User Builds)</h2>
  <ul>
    <li>비로그인 상태에서도 기본 기능을 이용할 수 있으며, Google 로그인을 통해 계정에 빌드를 영구 저장하고 여러 기기에서 이어서 수정할 수 있습니다.</li>
    <li>공유 URL(<code>/b/...</code>)을 외부에 공개할 경우 링크를 보유한 누구나 해당 빌드를 열람하거나 사본으로 복제할 수 있습니다.</li>
  </ul>
</section>

<section>
  <h2>3. 허용되지 않는 이용 (Acceptable Use)</h2>
  <p>과도한 자동화 요청, 스크래핑, 서비스 장애 유발, 타인의 세션/계정 무단 접근 시도는 금지되며 접근이 제한될 수 있습니다.</p>
  <p><em>English Summary:</em> Automated abuse, excessive scraping, denial-of-service attempts, or unauthorized access to other users' sessions or accounts are prohibited.</p>
</section>

<section>
  <h2>4. 면책 조항 (Disclaimer)</h2>
  <p>본 서비스는 베타(BETA) 상태로 있는 그대로(AS-IS) 제공됩니다. POB AGENT는 Grinding Gear Games 또는 Path of Building 공식 팀과 제휴·후원 관계가 없는 비공식 커뮤니티 도구입니다.</p>
  <p><em>English Summary:</em> The service is provided "as-is" during beta without warranties. POB AGENT is an independent fan tool and is not affiliated with or endorsed by Grinding Gear Games.</p>
</section>

<section>
  <h2>5. 문의처 (Contact)</h2>
  <p>서비스 관련 문의: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a></p>
</section>
"""


async def privacy_ep(_request: Request) -> HTMLResponse:
    return _render_page(
        title="개인정보처리방침 / Privacy Policy",
        active="privacy",
        body_html=_PRIVACY_BODY,
    )


async def terms_ep(_request: Request) -> HTMLResponse:
    return _render_page(
        title="이용약관 / Terms of Service",
        active="terms",
        body_html=_TERMS_BODY,
    )


def legal_routes() -> list[Route]:
    return [
        Route("/privacy", privacy_ep, methods=["GET"]),
        Route("/terms", terms_ep, methods=["GET"]),
    ]
