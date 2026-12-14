// Tauri 2 빌드 매니페스트: 로컬 오버레이 전용 커맨드만 명시적으로 허용(AppManifest::commands)
fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "overlay_get_state",
                "overlay_set_hotkey",
                "overlay_set_hotkey_recording",
                "overlay_lookup_economy",
                "overlay_get_leagues",
                "overlay_resolve_item_icon",
                "overlay_open_trade_url",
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
        ),
    )
    .expect("failed to build tauri app manifest");
}
