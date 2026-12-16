// 진입 의도(호버·포커스·유휴 시간)에 지연 청크를 미리 받아 두는 프리로드 유틸리티.
// 프리로드는 최적화일 뿐이라 실패해도 화면을 깨지 않는다. 실제 렌더 경로(lazyWithRecovery)가
// 같은 청크를 다시 받으며 실패를 오류 경계로 드러낸다.

export interface ChunkPreloader {
  /** 아직 받기 시작하지 않았으면 시작한다. 결과 Promise는 거부되지 않는다. */
  start(): Promise<void>;
  /** 받기 시작했고 실패하지 않았는지. 실패하면 다시 false가 되어 다음 진입 의도에서 재시도한다. */
  started(): boolean;
}

/** 한 번만 시작하되 실패하면 처리되지 않은 거부를 남기지 않고 시작 표시를 되돌리는 프리로드. */
export function createChunkPreloader(load: () => Promise<unknown>): ChunkPreloader {
  let running = false;
  return {
    start() {
      if (running) return Promise.resolve();
      running = true;
      return load().then(
        () => undefined,
        () => {
          running = false;
        },
      );
    },
    started: () => running,
  };
}

/** 여러 번 불러도 되는 프리로드(브라우저가 받은 모듈을 캐시한다)의 거부만 삼킨다. */
export function preloadChunk(load: () => Promise<unknown>): Promise<void> {
  return load().then(
    () => undefined,
    () => undefined,
  );
}
