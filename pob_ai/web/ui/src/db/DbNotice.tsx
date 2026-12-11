import { formatApiError } from "../api";
import { useI18n } from "../i18n";
export function ResourceError({cause,retry}:{cause:unknown;retry:()=>void}) {
  const {t,isKo}=useI18n();
  return <div className="db-notice" role="alert"><strong>{t("데이터를 불러오지 못했습니다.","Could not load this data.")}</strong>
    <p>{formatApiError(cause,isKo)}</p><button onClick={retry}>{t("다시 시도","Try again")}</button></div>;
}
