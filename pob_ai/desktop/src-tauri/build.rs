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
            "overlay_save_poe2_build_planner",
            "overlay_open_build_planner_dir",
            "overlay_get_passive_guide",
            "overlay_toggle_passive_hud",
            "overlay_hide_passive_hud",
            "overlay_set_passive_hud_click_through",
            "overlay_set_passive_hud_hotkey",
            "overlay_set_craft_hotkey",
            "overlay_open_craft_item",
            "overlay_get_update_status",
            "overlay_check_update",
            "overlay_install_update",
            "overlay_set_hotkey",
            "overlay_set_toggle_app_hotkey",
            "overlay_set_hotkey_recording",
            "overlay_update_settings",
            "overlay_set_settings_open",
            "overlay_open_main_app",
            "overlay_open_logs_dir",
            "overlay_get_diagnostics_summary",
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
    } else if std::env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc") {
        // tauri-build attaches the manifest to binaries only. The library test
        // harness also imports TaskDialogIndirect when using Tauri's mock app.
        // Have MSVC embed Common Controls v6 once in all non-release targets.
        attrs = attrs.windows_attributes(tauri_build::WindowsAttributes::new_without_app_manifest());
        println!("cargo:rustc-link-arg=/MANIFEST:EMBED");
        println!(
            "cargo:rustc-link-arg=/MANIFESTDEPENDENCY:type='win32' \
             name='Microsoft.Windows.Common-Controls' version='6.0.0.0' \
             processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'"
        );
    }

    tauri_build::try_build(attrs).expect("failed to build tauri app manifest");
}
