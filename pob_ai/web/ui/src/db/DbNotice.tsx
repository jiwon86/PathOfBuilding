import { formatApiError } from "../api";
import { useI18n } from "../i18n";
export function ResourceError({cause,retry}:{cause:unknown;retry:()=>void}) {
  const {tKey,isKo}=useI18n();
  return <div className="db-notice" role="alert"><strong>{tKey("db.notice.loadFailed","Could not load this data.")}</strong>
    <p>{formatApiError(cause,isKo)}</p><button onClick={retry}>{tKey("common.retry","Retry")}</button></div>;
}
