// Path of Exile 다크 고딕 · 각인 브론즈 스타일 커스텀 SVG 아이콘 세트
// (범용 SaaS 아이콘 대신 패시브 별자리, 스킬 젬 소켓, 문장 방패, 교차 대검, 연금 천칭, 아틀라스 나침성 등으로 통일)

import React from "react";

export interface PoeIconProps extends React.SVGProps<SVGSVGElement> {
  size?: number;
}

const baseProps = (size: number, className?: string): React.SVGProps<SVGSVGElement> => ({
  width: size,
  height: size,
  viewBox: "0 0 20 20",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  className: className ? `poe-icon ${className}` : "poe-icon",
  "aria-hidden": true,
});

// 브랜드 엠블럼: 아틀라스 별자리 링 + 중앙 키스톤 다이아몬드
export const PoeBrandEmblem: React.FC<PoeIconProps> = ({ size = 18, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <circle cx="10" cy="10" r="7.5" strokeOpacity="0.55" />
    <path d="M10 1.8L12.1 7.9L18.2 10L12.1 12.1L10 18.2L7.9 12.1L1.8 10L7.9 7.9Z" fill="currentColor" fillOpacity="0.14" />
    <path d="M10 6.5L13.5 10L10 13.5L6.5 10Z" fill="currentColor" fillOpacity="0.32" />
    <circle cx="10" cy="10" r="1.2" fill="currentColor" stroke="none" />
  </svg>
);

// 패시브 트리: 중앙 키스톤 마름모와 3방향 별자리 연결 노드
export const PoePassiveTreeIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 7.1V4.7M7.4 11.4L4.9 13.1M12.6 11.4L15.1 13.1" />
    <path d="M10 6.8L13.2 10L10 13.2L6.8 10Z" fill="currentColor" fillOpacity="0.2" />
    <circle cx="10" cy="10" r="1.1" fill="currentColor" stroke="none" />
    <circle cx="10" cy="3.1" r="1.7" />
    <circle cx="3.6" cy="14.2" r="1.7" />
    <circle cx="16.4" cy="14.2" r="1.7" />
  </svg>
);

// 스킬 · 젬: 원형 소켓 칼라 안에 세팅된 팔각 컷팅 스킬 젬
export const PoeSkillGemIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <circle cx="10" cy="10" r="7.6" strokeOpacity="0.55" />
    <path d="M10 4.2L14.4 7.5L13.1 14.3L10 15.8L6.9 14.3L5.6 7.5Z" fill="currentColor" fillOpacity="0.2" />
    <path d="M10 4.2V10M5.6 7.5L10 10L14.4 7.5M10 10L10 15.8" strokeOpacity="0.72" strokeWidth="1.2" />
  </svg>
);

// 장비 · 룬: 고딕 문장 카이트 방패 + 중앙 룬 소켓 마름모
export const PoeGearShieldIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 2.4L16.2 4.7V9.7C16.2 13.8 13.4 16.4 10 17.8C6.6 16.4 3.8 13.8 3.8 9.7V4.7L10 2.4Z" fill="currentColor" fillOpacity="0.14" />
    <path d="M10 6.2L12.6 9.6L10 13L7.4 9.6Z" fill="currentColor" fillOpacity="0.28" />
    <path d="M10 2.4V6.2M10 13V17.6" strokeOpacity="0.6" strokeWidth="1.2" />
  </svg>
);

// 전투 설정: 교차된 양손 대검 (PoE 보스·전투 조우 상징)
export const PoeCombatSwordsIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M4.2 3.2L6.6 3.5L14.4 11.3L12.3 13.4L4.5 5.6Z" fill="currentColor" fillOpacity="0.16" />
    <path d="M15.8 3.2L13.4 3.5L5.6 11.3L7.7 13.4L15.5 5.6Z" fill="currentColor" fillOpacity="0.16" />
    <path d="M11.6 14.4L15.2 10.8M13.5 12.7L16.4 15.6" />
    <path d="M8.4 14.4L4.8 10.8M6.5 12.7L3.6 15.6" />
    <circle cx="16.8" cy="16" r="0.9" fill="currentColor" stroke="none" />
    <circle cx="3.2" cy="16" r="0.9" fill="currentColor" stroke="none" />
  </svg>
);

// 빌드 가이드: 봉인 리본이 감긴 고딕 양피지 두루마리 (패시브 트리·스킬·장비 탭 아이콘과 동일 선폭)
export const PoeGuideScrollIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M5.2 3.2H14.8C15.8 3.2 16.5 3.9 16.5 4.9V15.1C16.5 16.1 15.8 16.8 14.8 16.8H6.8C5.9 16.8 5.2 16.1 5.2 15.2V3.2Z" fill="currentColor" fillOpacity="0.14" />
    <path d="M5.2 3.2C4.2 3.2 3.5 3.9 3.5 4.9V6.8H5.2" />
    <path d="M7.8 7.2H13.6M7.8 10.2H13.6M7.8 13.2H11.4" strokeOpacity="0.82" />
  </svg>
);

// 계산 · 진단: 고딕 연금 천칭(정밀 계측·검증 균형)
export const PoeCalcsScaleIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 3.2V16.6M6.6 16.6H13.4" />
    <path d="M3.5 6.4H16.5" />
    <path d="M5 6.4L3 11.2H7L5 6.4Z" fill="currentColor" fillOpacity="0.16" />
    <path d="M15 6.4L13 11.2H17L15 6.4Z" fill="currentColor" fillOpacity="0.16" />
    <path d="M10 2.2L11.4 3.6L10 5L8.6 3.6Z" fill="currentColor" stroke="none" />
  </svg>
);

// 빌드 추천(어드바이저): 아틀라스 지도 장치 4방위 나침성
export const PoeAtlasOracleIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <circle cx="10" cy="10" r="6.8" strokeOpacity="0.6" />
    <path d="M10 2.2L11.7 8.3L17.8 10L11.7 11.7L10 17.8L8.3 11.7L2.2 10L8.3 8.3Z" fill="currentColor" fillOpacity="0.24" />
    <circle cx="10" cy="10" r="1.2" fill="currentColor" stroke="none" />
  </svg>
);

// 실행 취소(Undo): 각진 고딕 되돌림 아크 + 마름모 기점
export const PoeUndoRuneIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M7.2 4.5L3.4 8.2L7.2 11.9" />
    <path d="M4 8.2H12.2C14.7 8.2 16.6 10 16.6 12.2C16.6 14.3 14.8 15.8 12.4 15.8H9.2" />
    <path d="M7.2 15.8L8.6 14.4L10 15.8L8.6 17.2Z" fill="currentColor" stroke="none" />
  </svg>
);

// 다시 실행(Redo): 실행 취소의 좌우 대칭 고딕 아크
export const PoeRedoRuneIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M12.8 4.5L16.6 8.2L12.8 11.9" />
    <path d="M16 8.2H7.8C5.3 8.2 3.4 10 3.4 12.2C3.4 14.3 5.2 15.8 7.6 15.8H10.8" />
    <path d="M12.8 15.8L11.4 14.4L10 15.8L11.4 17.2Z" fill="currentColor" stroke="none" />
  </svg>
);

// 웹 공유 링크(#pob=): 맞물린 각진 룬 마름모 고리(웨이포인트 결속 인장)
export const PoeWaystoneLinkIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M8.9 7.2L6.2 4.8L2.2 10L6.2 15.2L8.9 12.8" fill="currentColor" fillOpacity="0.12" />
    <path d="M11.1 7.2L13.8 4.8L17.8 10L13.8 15.2L11.1 12.8" fill="currentColor" fillOpacity="0.12" />
    <path d="M6.4 10H13.6" />
    <path d="M10 8.5L11.5 10L10 11.5L8.5 10Z" fill="currentColor" stroke="none" />
  </svg>
);

// 가져오기(Import): 각인 석판 프레임 안으로 진입하는 고딕 창끝 화살표
export const PoeScrollImportIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 2.6V11.8" />
    <path d="M6.7 8.7L10 12.2L13.3 8.7" />
    <path d="M3.2 10.6L5 16.4H15L16.8 10.6" />
    <path d="M6.6 16.4H13.4" strokeOpacity="0.7" />
    <circle cx="10" cy="2.6" r="1.1" fill="currentColor" stroke="none" />
  </svg>
);

// 내보내기(Export): 각인 석판 프레임에서 솟아오르는 고딕 창끝 화살표
export const PoeScrollExportIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 12.4V3.2" />
    <path d="M6.7 6.5L10 3L13.3 6.5" />
    <path d="M3.2 10.6L5 16.4H15L16.8 10.6" />
    <path d="M10 12.2L11.2 13.4L10 14.6L8.8 13.4Z" fill="currentColor" stroke="none" />
  </svg>
);

// 공식 한국어 사전 재동기화: 대칭 각인 룬 순환 호 (.spin 회전 호환)
export const PoeSyncRuneIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M4.3 9.4A5.8 5.8 0 0 1 14.3 5.7" />
    <path d="M14.7 3.2L14.9 6.3L11.8 6.1" />
    <path d="M15.7 10.6A5.8 5.8 0 0 1 5.7 14.3" />
    <path d="M5.3 16.8L5.1 13.7L8.2 13.9" />
    <path d="M10 8.5L11.5 10L10 11.5L8.5 10Z" fill="currentColor" stroke="none" />
  </svg>
);

// 언어 토글(ENG / KOR): 고딕 룬 석판(로제타 비문) 인장
export const PoeAstrolabeLangIcon: React.FC<PoeIconProps> = ({ size = 13, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M6.2 2.4H13.8L16.2 4.8V15.2L13.8 17.6H6.2L3.8 15.2V4.8Z" fill="currentColor" fillOpacity="0.14" />
    <path d="M10 4.6L11.6 6.2L10 7.8L8.4 6.2Z" fill="currentColor" stroke="none" />
    <path d="M6.8 10.5H13.2M7.6 13.5H12.4" strokeWidth="1.4" />
  </svg>
);

// 버그 제보 · 건의사항: 왁스 인장이 찍힌 고딕 봉인 서신(전령 두루마리)
export const PoeFeedbackScrollIcon: React.FC<PoeIconProps> = ({ size = 14, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M3.2 5.4L5 3.8H15L16.8 5.4V14.6L15 16.2H5L3.2 14.6Z" fill="currentColor" fillOpacity="0.13" />
    <path d="M3.6 5.6L10 10.4L16.4 5.6" />
    <path d="M10 8.8L11.6 10.4L10 12L8.4 10.4Z" fill="currentColor" stroke="none" />
  </svg>
);

// 버그 제보 탭 전용: Path of Exile 갑충석(Scarab) 실루엣
export const PoeScarabBugIcon: React.FC<PoeIconProps> = ({ size = 15, className, ...rest }) => (
  <svg {...baseProps(size, className)} {...rest}>
    <path d="M10 4.6C12.7 4.6 14.4 7.1 14.4 10.4C14.4 13.7 12.6 16.2 10 16.8C7.4 16.2 5.6 13.7 5.6 10.4C5.6 7.1 7.3 4.6 10 4.6Z" fill="currentColor" fillOpacity="0.18" />
    <path d="M10 4.6V16.6M6.4 8.2H13.6" strokeWidth="1.3" />
    <path d="M8.1 4.8L6.8 2.8M11.9 4.8L13.2 2.8" />
    <path d="M5.6 8.2L3.2 7.2M5.5 11.4L3 11.8M6.4 14.4L4.2 15.8" strokeWidth="1.3" />
    <path d="M14.4 8.2L16.8 7.2M14.5 11.4L17 11.8M13.6 14.4L15.8 15.8" strokeWidth="1.3" />
  </svg>
);
