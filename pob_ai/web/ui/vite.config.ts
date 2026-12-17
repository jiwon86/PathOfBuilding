import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

/**
 * 프론트엔드 번들의 결정론적 빌드 식별자(8자 소문자 hex)를 생성한다.
 * Docker 빌드(.git 미포함)에서도 로컬과 동일하게 구탭 오류 vs 최신 번들 오류를 구분할 수 있다.
 */
function resolveUiBuildId(): string {
  const envId = (process.env.POB_BUILD_ID ?? "").trim().toLowerCase();
  if (/^(?:dev|[0-9a-f]{7,12})$/.test(envId)) {
    return envId;
  }
  const rootDir = fileURLToPath(new URL(".", import.meta.url));
  const files: string[] = [];
  for (const name of ["index.html", "package.json", "package-lock.json"]) {
    const full = join(rootDir, name);
    try {
      if (statSync(full).isFile()) files.push(full);
    } catch {
      // 선택 파일 누락은 무시
    }
  }
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.isFile()) {
        files.push(full);
      }
    }
  };
  walk(join(rootDir, "src"));
  files.sort((a, b) => relative(rootDir, a).localeCompare(relative(rootDir, b)));
  const hash = createHash("sha256");
  for (const full of files) {
    hash.update(relative(rootDir, full).replace(/\\/g, "/"));
    hash.update("\0");
    hash.update(readFileSync(full));
    hash.update("\0");
  }
  return hash.digest("hex").slice(0, 8);
}

export default defineConfig({
  plugins: [react()],
  define: {
    __POB_BUILD_ID__: JSON.stringify(resolveUiBuildId()),
  },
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
