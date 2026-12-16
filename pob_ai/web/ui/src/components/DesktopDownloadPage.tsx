// Windows 앱 · 인게임 시세 오버레이 전용 다운로드 쇼케이스 페이지 (/download)
// 실제 앱과 동일한 ItemDecisionCard · SlotImpactGrid 컴포넌트를 마운트해 브라우저에서 바로 체험할 수 있게 한다.

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  Clock,
  Copy,
  Download,
  Eye,
  Keyboard,
  Layers,
  Loader2,
  Monitor,
  RefreshCw,
  Search,
  ShieldCheck,
  Swords,
} from "lucide-react";
import { ApiError, api } from "../api";
import {
  abbreviateSha256,
  DESKTOP_DOWNLOAD_ENDPOINT,
  formatInstallerBytes,
  isRunningInDesktopApp,
  isSafeRelativeDownloadUrl,
  parseDesktopAppVersion,
  resolveLocalizedReleaseNotes,
} from "../desktopApp";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import { parseItemClipboard } from "../overlay/itemClipboardParser";
import { evaluateItemDecision } from "../overlay/itemDecisionRules";
import {
  ItemDecisionCard,
  SlotImpactGrid,
} from "../overlay/ItemDecisionCard";
import type {
  DesktopReleaseInfo,
  FeedbackKind,
  ItemCompareStats,
} from "../types";
import { GggDisclaimer } from "./BrandPrimitives";
import { LocaleFlag } from "./LanguageDropdown";
import {
  buildDemoSlotEntries,
  DEMO_ART_RESOLVE_URL,
  DEMO_ITEM_RAW_EN,
  DEMO_ITEM_RAW_KO,
  DEMO_LEAGUE,
  runDemoCraftCandidates,
  runDemoCraftCompare,
  runDemoLiveTradeSearch,
} from "./desktopDownloadPreviewData";
import downloadNebulaUrl from "../assets/brand/download-nebula.webp";
import "./DesktopDownloadPage.css";

interface Props {
  onGoHome: () => void;
  onNavigate: (path: string, replace?: boolean) => void;
  onOpenFeedback: (kind?: FeedbackKind) => void;
}

type PreviewTab = "price" | "compare";

const COMPARE_STAT_CARDS: Array<{
  key: keyof ItemCompareStats;
  ko: string;
  en: string;
  ja: string;
  kind: "big" | "int" | "res";
  pct?: "dpsPct" | "ehpPct";
}> = [
  { key: "dps", ko: "총 DPS", en: "Total DPS", ja: "総合 DPS", kind: "big", pct: "dpsPct" },
  { key: "ehp", ko: "유효 체력 (EHP)", en: "Effective HP", ja: "実効耐久 EHP", kind: "big", pct: "ehpPct" },
  { key: "life", ko: "생명력", en: "Life", ja: "ライフ", kind: "int" },
  { key: "es", ko: "에너지 보호막", en: "Energy Shield", ja: "エナジーシールド", kind: "int" },
  { key: "fireRes", ko: "화염 저항", en: "Fire Res", ja: "火耐性", kind: "res" },
  { key: "coldRes", ko: "냉기 저항", en: "Cold Res", ja: "冷気耐性", kind: "res" },
  { key: "lightningRes", ko: "번개 저항", en: "Lightning Res", ja: "雷耐性", kind: "res" },
  { key: "chaosRes", ko: "카오스 저항", en: "Chaos Res", ja: "混沌耐性", kind: "res" },
];

function fmtStatValue(value: number, kind: "big" | "int" | "res"): string {
  if (!Number.isFinite(value)) return "-";
  if (kind === "res") return `${Math.round(value)}%`;
  if (kind === "big") {
    if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
    if (Math.abs(value) < 100) return value.toFixed(1);
  }
  return Math.round(value).toLocaleString();
}

interface LocalizedCopy {
  eyebrow: string;
  runningBadge: (ver: string) => string;
  heroTitleTop: string;
  heroTitleAccent: string;
  heroSubtitle: string;
  heroHighlights: string[];
  downloadBtn: string;
  downloadBtnSubSuffix: string;
  downloadBtnLoading: string;
  downloadBtnPreparing: string;
  downloadBtnError: string;
  retryBtn: string;
  webStartBtn: string;
  devicesBtn: string;
  metaVersion: string;
  metaSize: string;
  metaPublished: string;
  metaLangs: string;
  metaLangsValue: string;
  trustVerified: string;
  trustSmartScreenLink: string;
  unavailableNotice: string;
  serviceErrorNotice: string;
  previewBadge: string;
  previewTitle: string;
  previewHint: string;
  previewTabPrice: string;
  previewTabCompare: string;
  previewCompareTarget: string;
  previewCompareLabel: string;
  previewFooter: string;
  featuresTitle: string;
  featuresSub: string;
  features: Array<{
    badge: string;
    title: string;
    desc: string;
  }>;
  stepsTitle: string;
  steps: Array<{
    num: string;
    title: string;
    desc: string;
  }>;
  smartScreenTitle: string;
  smartScreenTag: string;
  smartScreenBody: string;
  smartScreenSteps: string[];
  advancedCheckSummary: string;
  advancedShaLabel: string;
  shaCopy: string;
  shaCopied: string;
  compatTitle: string;
  compatTag: string;
  compatItems: Array<{ label: string; desc: string }>;
  notesTitle: string;
  footerFeedback: string;
  footerPrivacy: string;
  footerTerms: string;
}

function getCopy(lang: string): LocalizedCopy {
  if (lang === "ja") {
    return {
      eyebrow: "WINDOWS 10 / 11 (64-BIT) · POE 1 & 2",
      runningBadge: (ver) => `POB AGENT Windowsアプリ v${ver} を実行中`,
      heroTitleTop: "ゲーム内でそのまま完結する",
      heroTitleAccent: "リアルタイム相場 & ビルド比較",
      heroSubtitle:
        "アイテムにカーソルを合わせて Ctrl+D を押すだけで公式トレード相場とクラフト期待値を確認。Ctrl+Shift+P でいつでもビルド編集ウィンドウを呼び出せます。",
      heroHighlights: [
        "アイテム自動読み取り & 公式トレード即時相場",
        "PoE 2 ゲーム内 Build Planner ワンクリック適用 & パッシブ HUD (Ctrl+Shift+T)",
        "保存済みビルドとの DPS・耐久力 比較 & クラフト大当たりチェック",
      ],
      downloadBtn: "Windows インストーラーをダウンロード",
      downloadBtnSubSuffix: "Windows 64bit",
      downloadBtnLoading: "最新バージョンを確認中…",
      downloadBtnPreparing: "初回インストールファイルを準備中",
      downloadBtnError: "バージョン情報を読み込めませんでした",
      retryBtn: "再試行",
      webStartBtn: "ブラウザ版を開く",
      devicesBtn: "連携PC管理",
      metaVersion: "バージョン",
      metaSize: "容量",
      metaPublished: "公開日",
      metaLangs: "対応言語",
      metaLangsValue: "日本語 · 한국어 · English",
      trustVerified: "公式検証済みの自動アップデート対応",
      trustSmartScreenLink: "初回インストール時の保護画面について ↓",
      unavailableNotice:
        "初回インストールファイルを公開準備中です。準備が完了するとこのボタンからすぐダウンロードできます。",
      serviceErrorNotice:
        "最新バージョン情報の取得中に一時的なエラーが発生しました。少し待ってから再試行してください。",
      previewBadge: "実機 UI 体験",
      previewTitle: "実際のアプリ画面をそのまま試してみる",
      previewHint:
        "オプションのチェック切り替えや「Feeling Lucky? Slam Check」「ビルド比較」タブをそのままクリックして体験できます。",
      previewTabPrice: "相場チェック",
      previewTabCompare: "ビルド比較",
      previewCompareLabel: "比較対象ビルド:",
      previewCompareTarget: "[POE2] インヴォーカー テンペストフラリー · Lv 94",
      previewFooter: "Ctrl+D 相場チェック · Ctrl+Shift+P アプリ開閉 · Esc 閉じる",
      featuresTitle: "狩りのテンポを止めない 4 つの機能",
      featuresSub: "PoE 1 & 2 の正確な計算とリアルタイム相場を、軽快な Windows 専用アプリにまとめました。",
      features: [
        {
          badge: "Ctrl+D",
          title: "リアルタイム相場 & クラフト大当たり確認",
          desc: "アイテム上でショートカットを押すだけで公式トレードの相場やロール位置、空きオプションのクラフト期待利益を一目で確認できます。",
        },
        {
          badge: "ビルド比較",
          title: "自分のビルドとの DPS・耐久力 即時比較",
          desc: "Google ログインで保存済みビルドと連携すると、装備を替えたときの火力・耐久・耐性の変化をその場で計算します。",
        },
        {
          badge: "Ctrl+Shift+T",
          title: "ゲーム内パッシブ適用 (.build) & 半透明パッシブ HUD",
          desc: "PoE 2 はボタン 1 回で公式 Build Planner にそのまま適用し、PoE 1・2 共通で画面端に半透明クリックスルーのパッシブ HUD を表示して Alt+Tab なしで振れます。",
        },
        {
          badge: "自動更新",
          title: "常に最新バージョン・安心のアカウント保護",
          desc: "新しいバージョンが出ると公式検証を経てワンクリックで更新されます。普段はクリップボードを読み取らず、ショートカット実行時だけ 1 回取得します。",
        },
      ],
      stepsTitle: "3 ステップですぐ開始",
      steps: [
        {
          num: "01",
          title: "インストールファイルを実行",
          desc: "日本語・한국어・English に対応したインストーラーで、追加ソフト不要ですぐセットアップが完了します。",
        },
        {
          num: "02",
          title: "ゲーム内で Ctrl+D / Ctrl+Shift+P",
          desc: "アイテムにカーソルを合わせて Ctrl+D で相場を確認し、Ctrl+Shift+P で POB AGENT 画面を開閉できます。",
        },
        {
          num: "03",
          title: "トレイ設定 & Google ログイン（任意）",
          desc: "画面右下のトレイアイコン右クリック →「設定 (Settings)」で言語やショートカットを調整。Google ログインでビルド比較も使えます。",
        },
      ],
      smartScreenTitle: "初回インストール時に保護警告が表示されたら？",
      smartScreenTag: "初回インストール案内",
      smartScreenBody:
        "アプリの自動アップデートは pobagent.com の公式検証を経て安全に適用されます。ただし初期ベータ期間中は Windows の正式認証登録前のため、初回インストール時に「Windows によって PC が保護されました」と表示されることがあります。",
      smartScreenSteps: [
        "表示された警告画面の「詳細情報 (More info)」をクリック",
        "下に現れる「実行 (Run anyway)」を押してインストールを続行",
      ],
      advancedCheckSummary: "詳細: インストールファイルの確認値 (SHA-256)",
      advancedShaLabel: "SHA-256 チェックサム",
      shaCopy: "コピー",
      shaCopied: "コピー完了",
      compatTitle: "動作環境 & 管理者権限の案内",
      compatTag: "ご利用案内",
      compatItems: [
        {
          label: "対応環境",
          desc: "Windows 10 / 11 (64bit) — 追加のランタイム導入なしでそのまま動作します。",
        },
        {
          label: "ゲームを管理者権限で起動している場合",
          desc: "Windows のセキュリティ仕様により自動コピーが制限されることがあります。アプリ上部の「管理者として再起動」ボタンを 1 回承認するだけで通常通り利用できます。",
        },
        {
          label: "安心のクリップボード設計",
          desc: "裏でクリップボードを監視し続けることはありません。ショートカットを押した瞬間だけアイテム情報を 1 回読み取り、設定で元の内容を自動復元できます。",
        },
      ],
      notesTitle: "アップデート内容",
      footerFeedback: "不具合報告・ご要望",
      footerPrivacy: "プライバシーポリシー",
      footerTerms: "利用規約",
    };
  }

  if (lang === "en") {
    return {
      eyebrow: "WINDOWS 10 / 11 (64-BIT) · POE 1 & 2",
      runningBadge: (ver) => `Running POB AGENT Windows App v${ver}`,
      heroTitleTop: "In-Game Price Check",
      heroTitleAccent: "& Live PoB Build Compare",
      heroSubtitle:
        "Hover any item and press Ctrl+D for instant official trade prices and open-affix slam upside, or press Ctrl+Shift+P anytime to open your full POB AGENT build planner.",
      heroHighlights: [
        "Instant hovered-item price check & roll tiers",
        "1-click PoE 2 in-game Build Planner sync & click-through Passive HUD (Ctrl+Shift+T)",
        "Live DPS, EHP compare & 'Feeling Lucky?' slam upside check",
      ],
      downloadBtn: "Download for Windows",
      downloadBtnSubSuffix: "Windows 64-bit",
      downloadBtnLoading: "Checking latest version…",
      downloadBtnPreparing: "First Official Installer Coming Soon",
      downloadBtnError: "Could Not Load Version Info",
      retryBtn: "Retry",
      webStartBtn: "Open Web Planner",
      devicesBtn: "Manage Linked PCs",
      metaVersion: "Version",
      metaSize: "Size",
      metaPublished: "Updated",
      metaLangs: "Languages",
      metaLangsValue: "English · 한국어 · 日本語",
      trustVerified: "Verified automatic updates included",
      trustSmartScreenLink: "First-time Windows warning note ↓",
      unavailableNotice:
        "The first official Windows installer is being prepared. Once ready, this button will download the latest version automatically.",
      serviceErrorNotice:
        "Could not reach the release info right now. Please try again in a moment.",
      previewBadge: "LIVE APP UI",
      previewTitle: "Try the Actual Overlay Interface Right Here",
      previewHint:
        "Toggle stat checkboxes, click 'Feeling Lucky? Slam Check', or switch to the 'Build Compare' tab to try the real app UI.",
      previewTabPrice: "Price Check",
      previewTabCompare: "Build Compare",
      previewCompareLabel: "Target Build:",
      previewCompareTarget: "[POE2] Invoker Tempest Flurry · Lv 94",
      previewFooter: "Ctrl+D Price Check · Ctrl+Shift+P Open / Hide App · Esc Close",
      featuresTitle: "Four Essentials Built for Active Mapping",
      featuresSub: "Real Path of Building 1 & 2 math and live trade prices in one lightweight Windows app.",
      features: [
        {
          badge: "Ctrl+D",
          title: "Live Prices & 'Feeling Lucky?' Slam Check",
          desc: "Press your shortcut over any item to see live trade listings, roll tiers, and how much value an empty affix slam could add.",
        },
        {
          badge: "BUILD COMPARE",
          title: "Instant DPS & Survivability Comparison",
          desc: "Sign in with Google once to compare hovered gear directly against your saved build for exact DPS, EHP, and resistance changes.",
        },
        {
          badge: "Ctrl+Shift+T",
          title: "In-Game Passive Guide (.build) & Click-Through HUD",
          desc: "Send PoE 2 builds straight to the official in-game Build Planner in one click, or float a translucent click-through passive guide HUD for both PoE 1 & 2 without alt-tabbing.",
        },
        {
          badge: "AUTO UPDATE",
          title: "Always Up to Date & Private by Default",
          desc: "Future patches install in one click after official verification. Your login stays in Windows secure storage and your clipboard is never watched in the background.",
        },
      ],
      stepsTitle: "Start in 3 Simple Steps",
      steps: [
        {
          num: "01",
          title: "Run the Windows Installer",
          desc: "Quick setup in English, Korean, or Japanese — no extra software required.",
        },
        {
          num: "02",
          title: "Use Ctrl+D or Ctrl+Shift+P In-Game",
          desc: "Press Ctrl+D over an item to check prices instantly, or Ctrl+Shift+P to show and hide the POB AGENT window.",
        },
        {
          num: "03",
          title: "Tray Settings & Optional Google Sign-In",
          desc: "Right-click the tray icon and select Settings to customize hotkeys or language. Sign in with Google whenever you want live build comparisons.",
        },
      ],
      smartScreenTitle: "Seeing a 'Windows protected your PC' Prompt?",
      smartScreenTag: "First-Install Note",
      smartScreenBody:
        "App updates are officially verified by pobagent.com before installing. During early beta before full Windows store publisher certification is registered, Windows may show a standard caution popup on your very first install.",
      smartScreenSteps: [
        "Click 'More info' on the Windows protection popup",
        "Click 'Run anyway' to continue installation",
      ],
      advancedCheckSummary: "Advanced: File Integrity Check (SHA-256)",
      advancedShaLabel: "SHA-256 Checksum",
      shaCopy: "Copy",
      shaCopied: "Copied",
      compatTitle: "Requirements & Admin Mode Tip",
      compatTag: "Good to Know",
      compatItems: [
        {
          label: "Supported Systems",
          desc: "Windows 10 / 11 (64-bit) — runs right away with no separate runtime setup.",
        },
        {
          label: "If Your Game Runs as Administrator",
          desc: "Windows blocks normal apps from auto-copying from elevated games. Click the in-app 'Restart as Admin' button once to enable instant Ctrl+D checks.",
        },
        {
          label: "Respectful Clipboard Handling",
          desc: "Never monitors your clipboard in the background — reads an item only once when you press your shortcut, with optional automatic restore.",
        },
      ],
      notesTitle: "What's New",
      footerFeedback: "Report Bug & Feedback",
      footerPrivacy: "Privacy Policy",
      footerTerms: "Terms",
    };
  }

  return {
    eyebrow: "WINDOWS 10 / 11 (64비트) · POE 1 & 2",
    runningBadge: (ver) => `현재 POB AGENT Windows 앱 v${ver} 실행 중`,
    heroTitleTop: "게임 안에서 바로 끝내는",
    heroTitleAccent: "실시간 시세 & 내 빌드 비교",
    heroSubtitle:
      "아이템 위에 마우스를 올리고 Ctrl+D만 누르면 실시간 거래소 시세와 엑잘 크래프팅 이득까지 한 번에 확인하고, Ctrl+Shift+P로 언제든 POB AGENT 빌드 창을 불러올 수 있습니다.",
    heroHighlights: [
      "아이템 자동 읽기 · 실시간 거래소 시세 & 티어 판정",
      "PoE 2 인게임 패시브 1클릭 적용(.build) & 투명 패시브 HUD (Ctrl+Shift+T)",
      "내 빌드와 즉시 DPS · 유효 체력(EHP) 비교 & 엑잘 기대 수익 체크",
    ],
    downloadBtn: "Windows 설치 파일 다운로드",
    downloadBtnSubSuffix: "Windows 64비트",
    downloadBtnLoading: "최신 버전 확인 중…",
    downloadBtnPreparing: "첫 공식 설치 파일 준비 중",
    downloadBtnError: "버전 정보를 불러오지 못했습니다",
    retryBtn: "다시 시도",
    webStartBtn: "웹에서 바로 시작",
    devicesBtn: "연결된 PC 관리",
    metaVersion: "최신 버전",
    metaSize: "파일 크기",
    metaPublished: "업데이트 날짜",
    metaLangs: "지원 언어",
    metaLangsValue: "한국어 · English · 日本語",
    trustVerified: "공식 검증 자동 업데이트 지원",
    trustSmartScreenLink: "첫 설치 시 Windows 보호 창이 뜬다면? ↓",
    unavailableNotice:
      "첫 공식 Windows 설치 파일을 준비 중입니다. 게시가 끝나면 이 버튼에서 최신 버전을 바로 내려받을 수 있습니다.",
    serviceErrorNotice:
      "최신 버전 정보를 확인하는 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
    previewBadge: "실제 앱 화면 체험",
    previewTitle: "설치 전, 실제 인게임 시세창을 직접 눌러보세요",
    previewHint:
      "아래 화면은 실제 앱과 동일한 화면입니다. 옵션을 체크해 보거나 '엑잘 한 번 질러볼까?'와 상단 '내 빌드 비교' 탭을 직접 클릭해 보세요.",
    previewTabPrice: "시세 판단",
    previewTabCompare: "내 빌드 비교",
    previewCompareLabel: "비교 기준 빌드:",
    previewCompareTarget: "[POE2] 인보커 템페스트 플러뤼 · Lv 94",
    previewFooter: "Ctrl+D 시세 확인 · Ctrl+Shift+P 앱 열기/닫기 · Esc 닫기",
    featuresTitle: "사냥 흐름을 끊지 않는 4가지 핵심 기능",
    featuresSub: "실제 Path of Building 1·2 계산과 공식 거래소 실시간 매물을 가벼운 Windows 전용 앱에 담았습니다.",
    features: [
      {
        badge: "Ctrl+D",
        title: "실시간 시세 & 엑잘 한 번 질러볼까?",
        desc: "아이템 위에서 단축키만 누르면 실시간 거래소 매물, 옵션 티어·롤 위치, 빈 옵션에 엑잘을 발랐을 때의 기대 호가 차이까지 바로 보여줍니다.",
      },
      {
        badge: "빌드 비교",
        title: "내 빌드와 즉시 DPS · 생존 비교",
        desc: "Google 로그인 한 번이면 저장해 둔 내 빌드에 장착했을 때 DPS, 유효 체력(EHP), 저항이 얼마나 달라지는지 바로 계산합니다.",
      },
      {
        badge: "Ctrl+Shift+T",
        title: "인게임 패시브 1클릭 적용(.build) & 투명 패시브 HUD",
        desc: "PoE 2는 클릭 한 번으로 게임 공식 Build Planner에 패시브를 바로 강조하고, PoE 1·2 모두 화면 구석에 반투명 클릭 통과 패시브 HUD를 띄워 알트탭 없이 찍을 수 있습니다.",
      },
      {
        badge: "자동 업데이트",
        title: "항상 최신 버전 유지 · 안전한 계정 보호",
        desc: "새 버전이 나오면 공식 검증을 거쳐 클릭 한 번으로 업데이트됩니다. 로그인 정보는 Windows 보안 영역에 안전하게 보관되며 평소에 클립보드를 엿보지 않습니다.",
      },
    ],
    stepsTitle: "3단계로 바로 시작하기",
    steps: [
      {
        num: "01",
        title: "설치 파일 실행",
        desc: "한국어·영어·일본어를 지원하는 공식 설치 파일로 별도 프로그램 없이 몇 초 만에 설치가 끝납니다.",
      },
      {
        num: "02",
        title: "인게임에서 Ctrl+D · Ctrl+Shift+P",
        desc: "아이템 위에서 Ctrl+D로 실시간 시세를 확인하고, Ctrl+Shift+P로 패시브 트리·빌드 창을 바로 열고 닫으세요.",
      },
      {
        num: "03",
        title: "트레이 설정 & Google 로그인 (선택)",
        desc: "우측 하단 트레이 아이콘 우클릭 → 설정(Settings)에서 단축키와 언어를 바꿀 수 있고, Google 로그인으로 내 빌드 비교를 켤 수 있습니다.",
      },
    ],
    smartScreenTitle: "첫 설치 시 'Windows의 PC 보호' 창이 뜬다면?",
    smartScreenTag: "첫 설치 안내",
    smartScreenBody:
      "POB AGENT는 pobagent.com의 공식 검증을 거친 안전한 자동 업데이트를 제공합니다. 다만 초기 베타 기간에는 Windows 정식 게시자 인증 등록 전이라, 첫 설치 시 Windows 보호 안내 창이 한 번 표시될 수 있습니다.",
    smartScreenSteps: [
      "보호 창 왼쪽에 있는 '추가 정보(More info)' 클릭",
      "아래에 나타나는 '실행(Run anyway)' 버튼을 눌러 설치 진행",
    ],
    advancedCheckSummary: "고급: 설치 파일 무결성 확인 (SHA-256)",
    advancedShaLabel: "SHA-256 확인값",
    shaCopy: "복사",
    shaCopied: "복사됨",
    compatTitle: "실행 환경 & 카카오 PoE 안내",
    compatTag: "이용 안내",
    compatItems: [
      {
        label: "지원 운영체제",
        desc: "Windows 10 / 11 (64비트) — 별도 추가 프로그램 설치 없이 바로 실행됩니다.",
      },
      {
        label: "카카오 PoE 등 관리자 권한으로 실행되는 게임",
        desc: "게임이 관리자 권한으로 켜져 있으면 Windows 보안 설정 때문에 자동 복사가 막힐 수 있습니다. 앱 상단의 [관리자 권한으로 다시 실행] 버튼을 한 번만 승인하면 바로 정상 동작합니다.",
      },
      {
        label: "안심하고 쓰는 클립보드",
        desc: "평소에는 클립보드를 읽지 않으며, 단축키를 눌렀을 때만 아이템 정보를 1회 읽어옵니다. 설정에서 스캔 후 원래 클립보드 내용을 자동 복원할 수도 있습니다.",
      },
    ],
    notesTitle: "업데이트 내역",
    footerFeedback: "버그 제보 · 기능 건의",
    footerPrivacy: "개인정보처리방침",
    footerTerms: "이용약관",
  };
}

function formatPubDate(iso: string | null, lang: string): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const locale = lang === "ko" ? "ko-KR" : lang === "ja" ? "ja-JP" : "en-US";
  return d.toLocaleDateString(locale, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

export const DesktopDownloadPage: React.FC<Props> = ({
  onGoHome,
  onNavigate,
  onOpenFeedback,
}) => {
  const { lang } = useI18n();
  const copy = getCopy(lang);
  const cardLang: "ko" | "en" = lang === "ko" ? "ko" : "en";
  const runningDesktop = isRunningInDesktopApp();
  const runningVersion = parseDesktopAppVersion();

  const [release, setRelease] = useState<DesktopReleaseInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [previewTab, setPreviewTab] = useState<PreviewTab>("price");
  const [activeSlot, setActiveSlot] = useState<string>("Ring 1");
  const [demoArtUrl, setDemoArtUrl] = useState<string | null>(null);
  const [copiedSha, setCopiedSha] = useState(false);

  const loadRelease = useCallback(async () => {
    setLoading(true);
    setFetchError(null);
    try {
      const info = await api.getDesktopRelease();
      setRelease(info);
    } catch (err) {
      setRelease(null);
      if (err instanceof ApiError) {
        setFetchError(err.message);
      } else {
        setFetchError(String(err));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRelease();
  }, [loadRelease]);

  // 실제 인게임 반지 아트워크 1회 조회 (실패해도 툴팁은 정상 렌더)
  useEffect(() => {
    let cancelled = false;
    void fetch(DEMO_ART_RESOLVE_URL)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { iconUrl?: string | null } | null) => {
        if (!cancelled && data?.iconUrl) setDemoArtUrl(data.iconUrl);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  // 실제 앱의 파서·판정 규칙으로 데모 아이템 생성
  const demoRaw = cardLang === "ko" ? DEMO_ITEM_RAW_KO : DEMO_ITEM_RAW_EN;
  const demoParsed = useMemo(() => parseItemClipboard(demoRaw), [demoRaw]);
  const demoDecision = useMemo(() => evaluateItemDecision(demoParsed), [demoParsed]);
  const demoSlotEntries = useMemo(() => buildDemoSlotEntries(lang), [lang]);
  const activeSlotEntry = useMemo(
    () => demoSlotEntries.find((e) => e.slot === activeSlot) ?? demoSlotEntries[0],
    [demoSlotEntries, activeSlot],
  );
  const slotLabel = useCallback((slot: string) => equipmentSlotLabel(slot, lang), [lang]);

  const localizedNotes = useMemo(
    () => resolveLocalizedReleaseNotes(release, lang),
    [release, lang],
  );

  const canDownload = Boolean(
    !loading &&
      !fetchError &&
      release?.available &&
      isSafeRelativeDownloadUrl(release.downloadUrl),
  );
  const downloadHref = canDownload
    ? (release?.downloadUrl ?? DESKTOP_DOWNLOAD_ENDPOINT)
    : undefined;
  const sizeLabel = formatInstallerBytes(release?.sizeBytes);

  const handleCopySha = async () => {
    if (!release?.sha256 || !navigator.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(release.sha256);
      setCopiedSha(true);
      window.setTimeout(() => setCopiedSha(false), 2000);
    } catch {
      // 클립보드 권한 거부 시 조용히 무시
    }
  };

  const scrollToSmartScreen = () => {
    document.getElementById("smartscreen-guide")?.scrollIntoView({
      behavior: "smooth",
      block: "start",
    });
  };

  const featureIcons = [Search, Swords, Keyboard, ShieldCheck] as const;

  return (
    <div className="dl-page">
      <div className="dl-bg-aura" aria-hidden="true">
        <img
          src={downloadNebulaUrl}
          alt=""
          className="dl-bg-nebula"
          decoding="async"
        />
      </div>

      <main className="dl-container">
        {/* 1. 상단 히어로 (좌: 가치 제안 · 우: 다운로드 카드) */}
        <section className="dl-hero" aria-labelledby="dl-hero-heading">
          <div className="dl-hero-copy">
            <div className="dl-eyebrow-row">
              <span className="dl-eyebrow">
                <Monitor size={12} aria-hidden="true" />
                {copy.eyebrow}
              </span>
              {runningDesktop && runningVersion && (
                <span className="dl-running-pill">
                  <Check size={12} aria-hidden="true" />
                  {copy.runningBadge(runningVersion)}
                </span>
              )}
            </div>

            <h1 className="dl-title" id="dl-hero-heading">
              <span>{copy.heroTitleTop}</span>
              <span className="dl-title-accent">{copy.heroTitleAccent}</span>
            </h1>

            <p className="dl-subtitle">{copy.heroSubtitle}</p>

            <ul className="dl-hero-highlights">
              {copy.heroHighlights.map((point) => (
                <li key={point}>
                  <Check size={13} aria-hidden="true" />
                  <span>{point}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="dl-cta-panel">
            <div className="dl-cta-row">
              {canDownload && downloadHref ? (
                <a
                  href={downloadHref}
                  download={release?.filename ?? undefined}
                  className="dl-btn-primary"
                >
                  <Download size={17} aria-hidden="true" />
                  <span className="dl-btn-primary-text">
                    <strong>{copy.downloadBtn}</strong>
                    <small>
                      v{release?.version}
                      {sizeLabel ? ` · ${sizeLabel}` : ""} · {copy.downloadBtnSubSuffix}
                    </small>
                  </span>
                </a>
              ) : (
                <button
                  type="button"
                  className={`dl-btn-primary ${loading ? "is-loading" : "is-disabled"}`}
                  disabled={!fetchError}
                  onClick={fetchError ? () => void loadRelease() : undefined}
                >
                  {loading ? (
                    <Loader2 size={17} className="spin" aria-hidden="true" />
                  ) : fetchError ? (
                    <RefreshCw size={17} aria-hidden="true" />
                  ) : (
                    <Download size={17} aria-hidden="true" />
                  )}
                  <span className="dl-btn-primary-text">
                    <strong>
                      {loading
                        ? copy.downloadBtnLoading
                        : fetchError
                          ? copy.downloadBtnError
                          : copy.downloadBtnPreparing}
                    </strong>
                    {fetchError && <small>{copy.retryBtn}</small>}
                  </span>
                </button>
              )}

              <div className="dl-cta-secondary-group">
                <button type="button" className="dl-btn-secondary" onClick={onGoHome}>
                  <span>{copy.webStartBtn}</span>
                  <ArrowRight size={13} aria-hidden="true" />
                </button>
                <a
                  href="/overlay/pair"
                  className="dl-btn-ghost"
                  onClick={(e) => {
                    if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
                    e.preventDefault();
                    onNavigate("/overlay/pair");
                  }}
                >
                  <Layers size={13} aria-hidden="true" />
                  <span>{copy.devicesBtn}</span>
                </a>
              </div>
            </div>

            {!loading && fetchError && (
              <div className="dl-status-banner is-warn" role="alert">
                <AlertTriangle size={14} aria-hidden="true" />
                <span>{copy.serviceErrorNotice}</span>
              </div>
            )}

            {!loading && !fetchError && release && !release.available && (
              <div className="dl-status-banner" role="status">
                <Clock size={14} aria-hidden="true" />
                <span>{copy.unavailableNotice}</span>
              </div>
            )}

            <div className="dl-meta-grid">
              <div className="dl-meta-item">
                <span>{copy.metaVersion}</span>
                <strong>{release?.version ? `v${release.version}` : "v0.1.0"}</strong>
              </div>
              <div className="dl-meta-item">
                <span>{copy.metaSize}</span>
                <strong>{sizeLabel || "—"}</strong>
              </div>
              <div className="dl-meta-item">
                <span>{copy.metaPublished}</span>
                <strong>{formatPubDate(release?.pubDate ?? null, lang)}</strong>
              </div>
              <div className="dl-meta-item">
                <span>{copy.metaLangs}</span>
                <strong>{copy.metaLangsValue}</strong>
              </div>
            </div>

            <div className="dl-trust-bar">
              <span className="dl-trust-chip is-verified">
                <ShieldCheck size={13} aria-hidden="true" />
                {copy.trustVerified}
              </span>
              <button
                type="button"
                className="dl-trust-link"
                onClick={scrollToSmartScreen}
              >
                {copy.trustSmartScreenLink}
              </button>
            </div>
          </div>
        </section>

        {/* 2. 실제 오버레이 앱 UI/UX 인터랙티브 체험 스테이지 */}
        <section className="dl-showcase-section" aria-labelledby="dl-showcase-heading">
          <div className="dl-section-head dl-showcase-head">
            <span className="dl-showcase-badge">
              <Eye size={12} aria-hidden="true" />
              {copy.previewBadge}
            </span>
            <h2 id="dl-showcase-heading">{copy.previewTitle}</h2>
            <p>{copy.previewHint}</p>
          </div>

          <div className="dl-live-hud-frame">
            <div className="dl-preview-titlebar">
              <div className="dl-preview-brand">
                <span className="dl-preview-wordmark">POB AGENT</span>
                <span className="dl-preview-pill">OVERLAY</span>
              </div>

              <div className="dl-preview-tabs" role="tablist" aria-label={copy.previewBadge}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={previewTab === "price"}
                  className={`dl-preview-tab ${previewTab === "price" ? "is-active" : ""}`}
                  onClick={() => setPreviewTab("price")}
                >
                  {copy.previewTabPrice}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={previewTab === "compare"}
                  className={`dl-preview-tab ${previewTab === "compare" ? "is-active" : ""}`}
                  onClick={() => setPreviewTab("compare")}
                >
                  <span>{copy.previewTabCompare}</span>
                  <span className="dl-preview-delta-badge">+13.2%</span>
                </button>
              </div>

              <span className="dl-preview-lang">
                <LocaleFlag code={lang} />
                <span>{lang === "ko" ? "한국어" : lang === "ja" ? "日本語" : "English"}</span>
              </span>
            </div>

            <div className="dl-live-hud-body">
              {previewTab === "price" ? (
                <ItemDecisionCard
                  key={cardLang}
                  game="poe2"
                  lang={cardLang}
                  parsed={demoParsed}
                  decision={demoDecision}
                  artUrl={demoArtUrl}
                  activeLeague={DEMO_LEAGUE}
                  slotLabel={slotLabel}
                  hideSlotGrid
                  onLiveTradeSearch={runDemoLiveTradeSearch}
                  onLoadCraftCandidates={runDemoCraftCandidates}
                  onCompareCraftCandidate={runDemoCraftCompare}
                />
              ) : (
                <div className="dl-compare-stage">
                  <div className="dl-compare-stage-head">
                    <span className="dl-compare-stage-sub">
                      {copy.previewCompareLabel} <strong>{copy.previewCompareTarget}</strong>
                    </span>
                  </div>
                  <SlotImpactGrid
                    lang={cardLang}
                    entries={demoSlotEntries}
                    activeSlot={activeSlotEntry?.slot ?? null}
                    onSelectSlot={setActiveSlot}
                    slotLabel={slotLabel}
                  />
                  {activeSlotEntry?.ok &&
                    activeSlotEntry.before &&
                    activeSlotEntry.after &&
                    activeSlotEntry.delta && (
                      <div className="dl-compare-stat-grid">
                        {COMPARE_STAT_CARDS.map((card) => {
                          const beforeVal = activeSlotEntry.before![card.key];
                          const afterVal = activeSlotEntry.after![card.key];
                          const deltaVal = activeSlotEntry.delta![card.key];
                          const pctVal = card.pct ? activeSlotEntry.delta![card.pct] : null;
                          const step = card.kind === "big" && Math.abs(deltaVal) < 100 ? 0.1 : 1;
                          const shown = Math.round(deltaVal / step) * step;
                          const tone = shown > 0 ? "is-pos" : shown < 0 ? "is-neg" : "is-zero";
                          const deltaText =
                            shown === 0
                              ? "0"
                              : `${shown > 0 ? "+" : "-"}${fmtStatValue(Math.abs(shown), card.kind)}`;
                          return (
                            <div key={card.key} className="dl-compare-stat-card">
                              <span className="dl-compare-stat-label">
                                {lang === "ko" ? card.ko : lang === "ja" ? card.ja : card.en}
                              </span>
                              <span className={`dl-compare-stat-delta ${tone}`}>
                                {deltaText}
                                {typeof pctVal === "number" && Number.isFinite(pctVal) && shown !== 0 && (
                                  <small>
                                    {" "}
                                    ({pctVal >= 0 ? "+" : ""}
                                    {pctVal.toFixed(1)}%)
                                  </small>
                                )}
                              </span>
                              <span className="dl-compare-stat-range">
                                {fmtStatValue(beforeVal, card.kind)} → {fmtStatValue(afterVal, card.kind)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                </div>
              )}
            </div>

            <div className="dl-preview-foot">
              <span>{copy.previewFooter}</span>
              <span>pobagent.com</span>
            </div>
          </div>
        </section>

        {/* 3. 핵심 기능 4카드 */}
        <section className="dl-section" aria-labelledby="dl-features-heading">
          <div className="dl-section-head">
            <h2 id="dl-features-heading">{copy.featuresTitle}</h2>
            <p>{copy.featuresSub}</p>
          </div>
          <div className="dl-features-grid">
            {copy.features.map((feat, idx) => {
              const Icon = featureIcons[idx] ?? Search;
              return (
                <article key={feat.badge} className="dl-feature-card">
                  <div className="dl-feature-top">
                    <span className="dl-feature-icon">
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <span className="dl-feature-badge">{feat.badge}</span>
                  </div>
                  <h3>{feat.title}</h3>
                  <p>{feat.desc}</p>
                </article>
              );
            })}
          </div>
        </section>

        {/* 4. 3단계 시작 가이드 */}
        <section className="dl-section" aria-labelledby="dl-steps-heading">
          <div className="dl-section-head">
            <h2 id="dl-steps-heading">{copy.stepsTitle}</h2>
          </div>
          <div className="dl-steps-grid">
            {copy.steps.map((step) => (
              <div key={step.num} className="dl-step-card">
                <span className="dl-step-num">{step.num}</span>
                <div className="dl-step-copy">
                  <h3>{step.title}</h3>
                  <p>{step.desc}</p>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* 5. 첫 설치 안내 & 실행 환경 · 다국어 업데이트 내역 */}
        <section
          className="dl-section dl-trust-section"
          id="smartscreen-guide"
          aria-labelledby="dl-smartscreen-heading"
        >
          <div className="dl-trust-grid">
            <article className="dl-info-card is-highlight">
              <div className="dl-info-head">
                <span className="dl-info-tag">{copy.smartScreenTag}</span>
                <h2 id="dl-smartscreen-heading">{copy.smartScreenTitle}</h2>
              </div>
              <p className="dl-info-body">{copy.smartScreenBody}</p>
              <ol className="dl-check-steps">
                {copy.smartScreenSteps.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ol>

              {release?.sha256 && (
                <details className="dl-advanced-check">
                  <summary>
                    <span>{copy.advancedCheckSummary}</span>
                    <ChevronDown size={13} aria-hidden="true" />
                  </summary>
                  <div className="dl-advanced-body">
                    <div className="dl-cmd-label">{copy.advancedShaLabel}</div>
                    <div className="dl-cmd-row">
                      <code title={release.sha256}>{abbreviateSha256(release.sha256)}</code>
                      <button
                        type="button"
                        className="dl-sha-copy-btn"
                        onClick={() => void handleCopySha()}
                      >
                        {copiedSha ? <Check size={12} /> : <Copy size={12} />}
                        <span>{copiedSha ? copy.shaCopied : copy.shaCopy}</span>
                      </button>
                    </div>
                  </div>
                </details>
              )}
            </article>

            <article className="dl-info-card">
              <div className="dl-info-head">
                <span className="dl-info-tag">{copy.compatTag}</span>
                <h2>{copy.compatTitle}</h2>
              </div>
              <dl className="dl-compat-list">
                {copy.compatItems.map((item) => (
                  <div key={item.label} className="dl-compat-row">
                    <dt>{item.label}</dt>
                    <dd>{item.desc}</dd>
                  </div>
                ))}
              </dl>

              {localizedNotes && (
                <div className="dl-notes-box">
                  <div className="dl-notes-head">
                    <span>{copy.notesTitle}</span>
                    {release?.version && <code>v{release.version}</code>}
                  </div>
                  <p>{localizedNotes}</p>
                </div>
              )}
            </article>
          </div>
        </section>

        {/* 6. 하단 푸터 */}
        <footer className="dl-footer">
          <div className="dl-footer-links">
            <button
              type="button"
              className="dl-footer-link"
              onClick={() => onOpenFeedback("bug")}
            >
              {copy.footerFeedback}
            </button>
            <span aria-hidden="true">·</span>
            <a className="dl-footer-link" href="/privacy">
              {copy.footerPrivacy}
            </a>
            <span aria-hidden="true">·</span>
            <a className="dl-footer-link" href="/terms">
              {copy.footerTerms}
            </a>
          </div>
          <GggDisclaimer className="dl-ggg-disclaimer" />
        </footer>
      </main>
    </div>
  );
};

export default DesktopDownloadPage;
