import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8765",
        // 관리자 POST/PATCH 동일 출처(Origin == Host) 검증을 통과하도록 원본 Host 헤더 보존
        changeOrigin: false,
      },
      "/desktop": {
        target: "http://127.0.0.1:8765",
        // 로컬 시안에서도 /desktop/download · /desktop/releases/* 실파일 다운로드를 그대로 검증한다.
        changeOrigin: false,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/three")) {
            return "three";
          }
          // lucide-react 아이콘이 수십 개 초소형 청크로 쪼개져 배포·재기동 시 프리로드 실패 확률을 키우는 현상을 방지
          if (id.includes("node_modules/lucide-react")) {
            return "icons";
          }
        },
      },
    },
  },
});
