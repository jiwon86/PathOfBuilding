use super::OverlayApiClient;
use crate::build_planner::BuildPlannerExport;
use reqwest::header::ACCEPT;
use reqwest::StatusCode;
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use url::Url;

// Only this projection may cross the WebView boundary, never the raw session.
#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct PassiveGuidePayload {
    game: String,
    build_handle: String,
    build_name: String,
    class_name: String,
    ascendancy_name: Option<String>,
    tree_version: String,
    revision: u64,
    total_allocated: usize,
    weapon_set_counts: WeaponSetCounts,
    bounds: GuideBounds,
    nodes: Vec<GuideNode>,
    edges: Vec<[u64; 2]>,
}

#[derive(Deserialize, Serialize)]
struct WeaponSetCounts {
    main: usize,
    set1: usize,
    set2: usize,
    set3: usize,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct GuideBounds {
    min_x: f64,
    max_x: f64,
    min_y: f64,
    max_y: f64,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct GuideNode {
    id: u64,
    x: f64,
    y: f64,
    name: String,
    name_en: String,
    #[serde(rename = "type")]
    node_type: String,
    ascendancy: Option<String>,
    weapon_set: u8,
    stats: Vec<String>,
    order: usize,
    is_start: bool,
    is_milestone: bool,
    attribute_choice: Option<String>,
    mastery_effect: Option<u64>,
}

impl OverlayApiClient {
    async fn read_passives<T: DeserializeOwned>(&self, token: &str, url: Url) -> Result<T, String> {
        let response = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .bearer_auth(token)
            .send()
            .await
            .map_err(|_| "패시브 정보를 가져오지 못했습니다. 연결을 확인해 주세요.")?;
        let status = response.status();
        if !status.is_success() {
            let error = response.json::<serde_json::Value>().await.ok();
            let code = error
                .as_ref()
                .and_then(|v| v.get("code"))
                .and_then(|s| s.as_str());
            return Err(match (status, code) {
                (StatusCode::FORBIDDEN, Some("passive_consent_required")) =>
                    "passive_consent_required (403) · 패시브 사용 권한을 승인하려면 다시 로그인해 주세요.".into(),
                (StatusCode::UNAUTHORIZED, _) => "기기 연결이 만료되었습니다. 다시 로그인해 주세요.".into(),
                (StatusCode::FORBIDDEN, _) => "계정에 저장된 빌드를 선택해 주세요.".into(),
                (_, Some("game_mismatch")) => "PoE 2 빌드만 게임으로 내보낼 수 있습니다.".into(),
                (StatusCode::CONFLICT, _) => "빌드가 변경되었습니다. 다시 시도해 주세요.".into(),
                _ => format!("패시브 정보를 가져오지 못했습니다 (HTTP {status})"),
            });
        }
        response
            .json::<T>()
            .await
            .map_err(|_| "패시브 응답 형식이 올바르지 않습니다.".into())
    }

    pub(crate) async fn passive_guide(
        &self,
        token: &str,
        lang: &str,
    ) -> Result<PassiveGuidePayload, String> {
        if !matches!(lang, "ko" | "en" | "ja") {
            return Err("지원하지 않는 언어입니다.".into());
        }
        let mut url = self.endpoint("/api/overlay/passive-guide")?;
        url.query_pairs_mut().append_pair("lang", lang);
        self.read_passives(token, url).await
    }

    pub(crate) async fn build_planner(
        &self,
        token: &str,
        lang: &str,
    ) -> Result<BuildPlannerExport, String> {
        if !matches!(lang, "ko" | "en" | "ja") {
            return Err("지원하지 않는 언어입니다.".into());
        }
        let mut url = self.endpoint("/api/overlay/build-planner-export")?;
        url.query_pairs_mut().append_pair("lang", lang);
        self.read_passives(token, url).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use tokio::net::TcpListener;

    #[tokio::test]
    async fn native_reads_use_device_auth_and_expose_only_guide_fields() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let api = OverlayApiClient::new(format!("http://{}", listener.local_addr().unwrap())).unwrap();
        let guide = json!({
            "game": "poe2", "buildHandle": "opaque", "buildName": "Guide",
            "className": "Duelist", "ascendancyName": null, "treeVersion": "1_0",
            "revision": 9, "totalAllocated": 1,
            "weaponSetCounts": {"main": 0, "set1": 0, "set2": 0, "set3": 1},
            "bounds": {"minX": 0., "maxX": 2., "minY": 0., "maxY": 1.},
            "nodes": [{
                "id": 7741, "x": 2., "y": 1., "name": "힘", "nameEn": "Strength",
                "type": "Normal", "ascendancy": null, "weaponSet": 3, "stats": ["힘 +5"],
                "order": 1, "isStart": false, "isMilestone": false,
                "attributeChoice": "Strength", "masteryEffect": null
            }],
            "edges": []
        });
        let mut payload = guide.clone();
        payload["sessionId"] = json!("private");
        let server = tokio::spawn(async move {
            for (path, status, body) in [
                ("passive-guide?lang=ko", "200 OK", payload),
                ("build-planner-export?lang=ko", "403 Forbidden", json!({"code": "passive_consent_required"})),
            ] {
                let (mut socket, _) = listener.accept().await.unwrap();
                let mut lines = BufReader::new(&mut socket).lines();
                let request = lines.next_line().await.unwrap().unwrap();
                assert_eq!(request, format!("GET /api/overlay/{path} HTTP/1.1"));
                let mut authorized = false;
                while let Some(line) = lines.next_line().await.unwrap() {
                    if line.is_empty() {
                        break;
                    }
                    authorized |= line.eq_ignore_ascii_case("authorization: Bearer fixture");
                }
                assert!(authorized);
                let body = body.to_string();
                let reply = format!(
                    "HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{body}",
                    body.len()
                );
                socket.write_all(reply.as_bytes()).await.unwrap();
            }
        });
        assert!(api.passive_guide("fixture", "xx").await.is_err());
        let received = api.passive_guide("fixture", "ko").await.unwrap();
        assert_eq!(serde_json::to_value(received).unwrap(), guide);
        let error = api.build_planner("fixture", "ko").await.unwrap_err();
        assert!(error.contains("passive_consent_required"));
        server.await.unwrap();
    }
}
