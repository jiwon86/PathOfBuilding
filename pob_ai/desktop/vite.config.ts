import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Tauri 2 로컬 전용 오버레이 창 번들 설정 (Three.js·패시브트리·DB 모듈 미포함)
export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    fs: {
      // 공용 오버레이 파서·판정 카드(pob_ai/web/ui/src/overlay)만 읽기 허용
      allow: [path.resolve(__dirname), path.resolve(__dirname, "../web/ui/src")],
    },
  },
  build: {
    outDir: "dist",
    target: "es2022",
    sourcemap: false,
    rollupOptions: {
      input: {
        main: path.resolve(__dirname, "index.html"),
        splash: path.resolve(__dirname, "splash.html"),
        passiveHud: path.resolve(__dirname, "passive-hud.html"),
      },
    },
  },
});
