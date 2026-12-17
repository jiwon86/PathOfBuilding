// 인게임 화폐 클릭·적용·징조 발동·거부 피드백용 경량 Web Audio 프로시저럴 사운드 합성기.
// 외부 오디오 파일 다운로드 없이 첫 사용자 입력 이후 동작하며 음소거 토글을 지원한다.

const MUTE_STORAGE_KEY = "pob_craft_audio_muted";

let audioCtx: AudioContext | null = null;

export function isCraftAudioMuted(): boolean {
  try {
    return window.localStorage.getItem(MUTE_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setCraftAudioMuted(muted: boolean): void {
  try {
    if (muted) window.localStorage.setItem(MUTE_STORAGE_KEY, "1");
    else window.localStorage.removeItem(MUTE_STORAGE_KEY);
  } catch {
    // 스토리지 접근 제한 환경 무시
  }
}

function getContext(): AudioContext | null {
  if (typeof window === "undefined" || isCraftAudioMuted()) return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  if (!audioCtx) {
    try {
      audioCtx = new Ctor();
    } catch {
      return null;
    }
  }
  if (audioCtx.state === "suspended") {
    void audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

export type CraftSfxKind = "pickup" | "slam" | "high_slam" | "omen" | "reject" | "success";

export function playCraftSfx(kind: CraftSfxKind): void {
  const ctx = getContext();
  if (!ctx) return;

  const now = ctx.currentTime;

  if (kind === "pickup") {
    // 화폐 집기: 짧고 맑은 금속 클릭음
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(920, now);
    osc.frequency.exponentialRampToValueAtTime(1420, now + 0.045);
    gain.gain.setValueAtTime(0.06, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.055);
    osc.connect(gain).connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.06);
    return;
  }

  if (kind === "reject") {
    // 사용 불가 / 징조 소진 안전 정지: 낮고 짧은 둔탁음
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(170, now);
    osc.frequency.exponentialRampToValueAtTime(95, now + 0.08);
    gain.gain.setValueAtTime(0.08, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.09);
    osc.connect(gain).connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.095);
    return;
  }

  if (kind === "omen") {
    // 징조 활성화/발동: 낮은 의식 화음
    for (const freq of [196, 293.66]) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now);
      osc.frequency.exponentialRampToValueAtTime(freq * 0.96, now + 0.18);
      gain.gain.setValueAtTime(0.045, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.2);
      osc.connect(gain).connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.21);
    }
    return;
  }

  if (kind === "success") {
    // 목표 옵션 달성: 간결한 2단 금속 공명
    for (const [idx, freq] of [587.33, 880].entries()) {
      const start = now + idx * 0.06;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, start);
      gain.gain.setValueAtTime(0.07, start);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.18);
      osc.connect(gain).connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.19);
    }
    return;
  }

  // slam / high_slam: 모루 타격 저음 + 금속 고주파 여운
  const isHigh = kind === "high_slam";
  const thud = ctx.createOscillator();
  const thudGain = ctx.createGain();
  thud.type = "sine";
  thud.frequency.setValueAtTime(isHigh ? 195 : 155, now);
  thud.frequency.exponentialRampToValueAtTime(52, now + 0.11);
  thudGain.gain.setValueAtTime(0.11, now);
  thudGain.gain.exponentialRampToValueAtTime(0.001, now + 0.12);
  thud.connect(thudGain).connect(ctx.destination);
  thud.start(now);
  thud.stop(now + 0.13);

  const ring = ctx.createOscillator();
  const ringGain = ctx.createGain();
  ring.type = "triangle";
  ring.frequency.setValueAtTime(isHigh ? 1560 : 1120, now);
  ring.frequency.exponentialRampToValueAtTime(isHigh ? 1040 : 680, now + 0.12);
  ringGain.gain.setValueAtTime(isHigh ? 0.065 : 0.04, now);
  ringGain.gain.exponentialRampToValueAtTime(0.001, now + 0.14);
  ring.connect(ringGain).connect(ctx.destination);
  ring.start(now);
  ring.stop(now + 0.15);
}
