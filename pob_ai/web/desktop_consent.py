"""데스크톱 웹 로그인과 오버레이 기기 연결을 함께 승인하는 브라우저 화면."""

from html import escape

from starlette.responses import HTMLResponse

_STYLE = """
* { box-sizing: border-box }
body {
  margin: 0; min-height: 100vh; min-height: 100dvh; padding: 24px 16px;
  display: grid; place-items: center; color: #e4dfd3; color-scheme: dark;
  background: radial-gradient(ellipse at top, #27211d, #08080a 70%);
  font: 15px/1.6 system-ui, "Malgun Gothic", sans-serif; word-break: keep-all;
}
main {
  width: min(100%, 480px); min-width: 0; padding: clamp(20px, 5vw, 36px);
  background: #121215; border: 1px solid #51432f; border-radius: 14px;
  box-shadow: 0 18px 60px #0006;
}
header { color: #dabb83; font: bold 15px Georgia, serif; letter-spacing: .13em }
header::before { content: "◆"; margin-right: 10px; font-size: 12px }
h1 { margin: 18px 0 8px; font-size: clamp(21px, 4vw, 26px); line-height: 1.4 }
bdi { display: block; color: #e6cb94; overflow-wrap: anywhere }
dl { margin: 22px 0; padding: 18px 0; border-block: 1px solid #37332c }
dt { font-weight: 700 }
dd { color: #c4c0b8; margin: 3px 0 0 }
dd + dt { margin-top: 16px }
p { margin: 16px 0 0 }
.warning { color: #ffb694; padding-left: 12px; border-left: 2px solid }
form { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 24px }
button {
  flex: 1 0 auto; min-height: 46px; padding: 9px 18px; cursor: pointer;
  border: 1px solid #72695b; border-radius: 7px; background: #201f21;
  color: inherit; font: inherit; font-weight: 700;
}
button[value="approve"] { color: #19150e; background: #e6cb94; border-color: #e6cb94 }
button:hover { filter: brightness(1.15) }
button:focus-visible { outline: 3px solid #fff; outline-offset: 3px }
"""


def desktop_consent_page(
    *,
    email: str,
    is_admin: bool,
    confirmation: str,
    port: int,
    desktop_web: bool,
    passive_access: bool,
) -> HTMLResponse:
    warning = (
        '<p class="warning">관리자 계정입니다. 앱의 웹 창에서도 관리자 권한을 사용할 수 있습니다.</p>'
        if is_admin and desktop_web
        else ""
    )
    web_access = (
        "<dt>앱의 웹 창</dt><dd>저장한 빌드를 열고 수정하거나 삭제하는 등 이 계정의 모든 웹 기능을 사용할 수 있습니다.</dd>"
        if desktop_web
        else ""
    )
    passive = (
        "선택한 빌드의 패시브 트리를 조회하고 PoE 2 빌드를 게임용 파일로 내보낼 수 있습니다."
        if passive_access
        else ""
    )
    html = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>데스크톱 로그인 승인 · POB AGENT</title>
  <style>{_STYLE}</style>
</head>
<body>
  <main>
    <header>POB AGENT</header>
    <h1>데스크톱 앱에 로그인할까요?</h1>
    <bdi>{escape(email)}</bdi>
    {warning}
    <dl>
      {web_access}
      <dt>게임 오버레이(HUD)</dt>
      <dd>빌드 목록을 보고 선택한 빌드의 장비를 비교할 수 있습니다.
      {passive}
      웹에서 로그아웃해도 오버레이 연결은 유지됩니다.</dd>
    </dl>
    <p>이 PC에서 직접 로그인을 요청하지 않았다면 <strong>거절</strong>하세요.</p>
    <form method="post" action="/api/auth/desktop/confirm">
      <input type="hidden" name="confirmation" value="{escape(confirmation)}">
      <button type="submit" name="decision" value="deny">거절</button>
      <button type="submit" name="decision" value="approve">로그인 및 연결 승인</button>
    </form>
  </main>
</body>
</html>"""
    return HTMLResponse(
        html,
        headers={
            "Cache-Control": "no-store",
            # 확인 폼의 POST에서 Origin을 검증하고 콜백 쿼리는 보내지 않는다.
            "Referrer-Policy": "origin",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; "
                "base-uri 'none'; frame-ancestors 'none'; "
                f"form-action 'self' http://127.0.0.1:{port:d}/callback"
            ),
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
        },
    )
