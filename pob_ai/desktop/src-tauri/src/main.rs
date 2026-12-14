// Windows 릴리스 빌드에서 불필요한 콘솔 창을 숨긴다.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    pob_agent_desktop_lib::run();
}
