; POB AGENT Windows NSIS 설치 후처리 훅
!macro NSIS_HOOK_POSTINSTALL
  ; 설치·업데이트 직후 바탕화면 및 시작 메뉴 바로가기가 탐색기에 즉시 반영되도록 셸 알림을 보낸다.
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
!macroend
