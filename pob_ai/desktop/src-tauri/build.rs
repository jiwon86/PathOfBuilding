// Tauri 2 빌드 매니페스트: 로컬 오버레이 전용 커맨드만 명시적으로 허용(AppManifest::commands)
// 릴리즈 Windows 바이너리에는 카카오 PoE(관리자 권한) 호환을 위해 표준 UAC `requireAdministrator` 매니페스트를 포함한다.

#[cfg(windows)]
const WINDOWS_ADMIN_MANIFEST: &str = r#"
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <dependency>
    <dependentAssembly>
      <assemblyIdentity
        type="win32"
        name="Microsoft.Windows.Common-Controls"
        version="6.0.0.0"
        processorArchitecture="*"
        publicKeyToken="6595b64144ccf1df"
        language="*"
      />
    </dependentAssembly>
  </dependency>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="requireAdministrator" uiAccess="false" />
      </requestedPrivileges>
    </security>
  </trustInfo>
</assembly>
"#;

fn main() {
    let mut attrs = tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "overlay_get_state",
            "overlay_set_hotkey",
            "overlay_set_hotkey_recording",
            "overlay_lookup_economy",
            "overlay_get_leagues",
            "overlay_get_db_affixes",
            "overlay_resolve_item_icon",
            "overlay_open_trade_url",
            "overlay_trade_search",
            "overlay_get_craft_candidates",
            "overlay_search_trade_craft_upside",
            "overlay_compare_slots",
            "overlay_start_google_login",
            "overlay_cancel_google_login",
            "overlay_start_pairing",
            "overlay_poll_pairing",
            "overlay_switch_build",
            "overlay_revoke_pairing",
            "overlay_hide",
            "overlay_restart_as_admin",
        ]),
    );

    // 릴리즈 빌드(pob-agent-desktop.exe / 설치 파일)만 실행 즉시 Windows UAC 관리자 권한을 요청하고,
    // debug / cargo test 빌드는 일반 권한을 유지해 로컬 테스트 실행(os error 740)을 막지 않는다.
    #[cfg(windows)]
    if std::env::var("PROFILE").as_deref() == Ok("release") {
        attrs = attrs.windows_attributes(
            tauri_build::WindowsAttributes::new().app_manifest(WINDOWS_ADMIN_MANIFEST),
        );
    }

    tauri_build::try_build(attrs).expect("failed to build tauri app manifest");
}
