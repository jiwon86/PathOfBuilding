/// <reference types="vite/client" />

// 빌드 시 vite.config.ts define으로 주입되는 프론트엔드 번들 식별자(오류 텔레메트리 구탭 구분용)
declare const __POB_BUILD_ID__: string | undefined;
