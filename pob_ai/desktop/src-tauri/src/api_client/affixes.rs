use super::OverlayApiClient;
use crate::security::DEFAULT_PROD_ORIGIN;
use flate2::read::GzDecoder;
use reqwest::header::{ACCEPT, ACCEPT_ENCODING, CONTENT_ENCODING};
use serde_json::Value;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};
use tempfile::NamedTempFile;
use tokio::sync::Mutex;

const TTL: Duration = Duration::from_secs(24 * 60 * 60);
const MAX_BYTES: usize = 2 * 1024 * 1024;

struct CachedAffixes {
    fetched_at: SystemTime,
    data: Value,
}

pub(super) struct AffixCache {
    directory: Option<PathBuf>,
    poe1: Mutex<Option<CachedAffixes>>,
    poe2: Mutex<Option<CachedAffixes>>,
}

impl AffixCache {
    pub(super) fn new(origin: &str) -> Self {
        // 로컬 개발 서버 응답을 운영 앱의 사전으로 재사용하지 않는다.
        let directory = std::env::var_os("LOCALAPPDATA").map(|base| {
            let dir = PathBuf::from(base).join("POB AGENT Overlay");
            if origin == DEFAULT_PROD_ORIGIN {
                dir
            } else {
                dir.join("dev")
            }
        });
        Self {
            directory,
            poe1: Mutex::default(),
            poe2: Mutex::default(),
        }
    }
}

fn fresh(timestamp: SystemTime) -> bool {
    timestamp.elapsed().is_ok_and(|age| age < TTL)
}

fn read_bounded(reader: impl Read) -> Result<Vec<u8>, String> {
    let mut bytes = Vec::new();
    reader
        .take(MAX_BYTES as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| format!("접사 사전 읽기 실패: {e}"))?;
    if bytes.len() > MAX_BYTES {
        return Err("접사 사전 크기 제한을 초과했습니다.".into());
    }
    Ok(bytes)
}

fn valid_tier(tier: &Value) -> bool {
    tier["id"].is_string()
        && tier["level"].is_number()
        && tier["stats"]
            .as_array()
            .is_some_and(|stats| !stats.is_empty() && stats.iter().all(Value::is_string))
}

fn valid_family(family: &Value) -> bool {
    family["pool"].is_string()
        && matches!(family["type"].as_str(), Some("Prefix" | "Suffix"))
        && family["group"].is_string()
        && family["weights"].is_object()
        && family["tiers"]
            .as_array()
            .is_some_and(|tiers| !tiers.is_empty() && tiers.iter().all(valid_tier))
}

fn parse_affixes(bytes: &[u8], game: &str) -> Result<Value, String> {
    let data: Value =
        serde_json::from_slice(bytes).map_err(|e| format!("접사 사전 파싱 실패: {e}"))?;
    let valid = data["schemaVersion"] == 1
        && data["game"] == game
        && data["families"]
            .as_array()
            .is_some_and(|families| !families.is_empty() && families.iter().all(valid_family));
    if !valid {
        return Err("접사 사전의 게임 또는 데이터 형식이 올바르지 않습니다.".into());
    }
    Ok(data)
}

fn read_cache(path: &Path, game: &str) -> Option<CachedAffixes> {
    let file = File::open(path).ok()?;
    let fetched_at = file.metadata().ok()?.modified().ok()?;
    if !fresh(fetched_at) {
        return None;
    }
    let data = parse_affixes(&read_bounded(file).ok()?, game).ok()?;
    Some(CachedAffixes { fetched_at, data })
}

fn write_cache(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let dir = path.parent().expect("cache path includes its directory");
    fs::create_dir_all(dir)?;
    let mut file = NamedTempFile::new_in(dir)?;
    file.write_all(bytes)?;
    file.persist(path)?;
    Ok(())
}

impl OverlayApiClient {
    pub async fn get_db_affixes(&self, game: &str) -> Result<Value, String> {
        // 같은 게임의 동시 요청만 하나로 합치고 두 게임은 독립적으로 조회한다.
        let (game, slot) = match game {
            "poe1" => ("poe1", &self.affixes.poe1),
            "poe2" => ("poe2", &self.affixes.poe2),
            _ => return Err("허용되지 않은 게임 식별자입니다.".into()),
        };
        let mut cached = slot.lock().await;
        if let Some(entry) = cached.as_ref().filter(|entry| fresh(entry.fetched_at)) {
            return Ok(entry.data.clone());
        }
        let path = self
            .affixes
            .directory
            .as_ref()
            .map(|dir| dir.join(format!("db-affixes-{game}.json")));
        if let Some(file) = path.clone() {
            let disk = tokio::task::spawn_blocking(move || read_cache(&file, game))
                .await
                .map_err(|e| format!("접사 사전 캐시 조회 실패: {e}"))?;
            if let Some(entry) = disk {
                return Ok(cached.insert(entry).data.clone());
            }
        }

        let entry = self.download_affixes(game, path).await?;
        Ok(cached.insert(entry).data.clone())
    }

    async fn download_affixes(
        &self,
        game: &'static str,
        path: Option<PathBuf>,
    ) -> Result<CachedAffixes, String> {
        let url = self.endpoint(&format!("/api/db/{game}/affixes"))?;
        let mut response = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .header(ACCEPT_ENCODING, "gzip")
            .send()
            .await
            .map_err(|e| format!("접사 사전 조회 실패: {e}"))?;
        if !response.status().is_success() {
            return Err(format!("접사 사전 조회 실패 (HTTP {})", response.status()));
        }
        let gzip = match response.headers().get(CONTENT_ENCODING) {
            None => false,
            Some(v) if v.as_bytes().eq_ignore_ascii_case(b"identity") => false,
            Some(v) if v.as_bytes().eq_ignore_ascii_case(b"gzip") => true,
            _ => return Err("지원하지 않는 접사 사전 압축 형식입니다.".into()),
        };
        let mut bytes = Vec::new();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|e| format!("접사 사전 수신 실패: {e}"))?
        {
            if bytes.len() + chunk.len() > MAX_BYTES {
                return Err("접사 사전 크기 제한을 초과했습니다.".into());
            }
            bytes.extend_from_slice(&chunk);
        }

        tokio::task::spawn_blocking(move || {
            if gzip {
                bytes = read_bounded(GzDecoder::new(bytes.as_slice()))?;
            }
            let data = parse_affixes(&bytes, game)?;
            if let Some(file) = path {
                if let Err(err) = write_cache(&file, &bytes) {
                    eprintln!("접사 사전 디스크 저장 실패, 메모리 캐시만 사용합니다: {err}");
                }
            }
            Ok(CachedAffixes {
                fetched_at: SystemTime::now(),
                data,
            })
        })
        .await
        .map_err(|e| format!("접사 사전 처리 실패: {e}"))?
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::{write::GzEncoder, Compression};
    use serde_json::json;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use tokio::net::TcpListener;

    fn affixes(game: &str) -> Value {
        json!({
            "schemaVersion": 1,
            "game": game,
            "families": [{
                "pool": "item", "type": "Prefix", "group": "IncreasedLife",
                "weights": {"Ring": 1},
                "tiers": [{"id": "IncreasedLife1", "level": 1, "stats": ["+(3-9) to maximum Life"]}]
            }]
        })
    }

    #[tokio::test]
    async fn fetches_public_dictionary_once_per_game_and_reuses_both_caches() {
        let root = tempfile::tempdir().unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let mut api = OverlayApiClient::new(origin.clone()).unwrap();
        api.affixes.directory = Some(root.path().into());
        assert!(api.get_db_affixes("../poe1").await.is_err());

        let server = tokio::spawn(async move {
            for game in ["poe1", "poe2"] {
                let (mut socket, _) = listener.accept().await.unwrap();
                let mut lines = BufReader::new(&mut socket).lines();
                let path = format!("GET /api/db/{game}/affixes HTTP/1.1");
                assert_eq!(lines.next_line().await.unwrap().unwrap(), path);
                let mut user_agents = Vec::new();
                while let Some(line) = lines.next_line().await.unwrap() {
                    if line.is_empty() {
                        break;
                    }
                    assert!(!line.to_ascii_lowercase().starts_with("authorization:"));
                    if let Some((name, value)) = line.split_once(':') {
                        if name.eq_ignore_ascii_case("user-agent") {
                            user_agents.push(value.trim().to_owned());
                        }
                    }
                }
                assert_eq!(
                    user_agents,
                    [format!(
                        "POB-AGENT-Desktop/{} (Overlay)",
                        env!("CARGO_PKG_VERSION")
                    )]
                );
                let mut body = serde_json::to_vec(&affixes(game)).unwrap();
                let mut headers = String::from("HTTP/1.1 200 OK\r\nConnection: close\r\n");
                if game == "poe2" {
                    let mut gzip = GzEncoder::new(Vec::new(), Compression::fast());
                    gzip.write_all(&body).unwrap();
                    body = gzip.finish().unwrap();
                    headers.push_str("Content-Encoding: gzip\r\n");
                }
                headers.push_str(&format!("Content-Length: {}\r\n\r\n", body.len()));
                socket.write_all(headers.as_bytes()).await.unwrap();
                socket.write_all(&body).await.unwrap();
            }
        });
        let file = root.path().join("db-affixes-poe1.json");
        fs::write(&file, b"{").unwrap();
        let (first, concurrent) = tokio::join!(api.get_db_affixes("poe1"), api.get_db_affixes("poe1"));
        assert_eq!(first.unwrap(), affixes("poe1"));
        assert_eq!(concurrent.unwrap(), affixes("poe1"));
        assert_eq!(api.get_db_affixes("poe2").await.unwrap(), affixes("poe2"));
        server.await.unwrap();

        let mut reopened = OverlayApiClient::new(origin).unwrap();
        reopened.affixes.directory = Some(root.path().into());
        assert_eq!(reopened.get_db_affixes("poe1").await.unwrap(), affixes("poe1"));
        fs::remove_file(file).unwrap();
        assert_eq!(api.get_db_affixes("poe1").await.unwrap(), affixes("poe1"));
    }

    #[test]
    fn stale_wrong_game_or_malformed_cache_is_never_used() {
        let root = tempfile::tempdir().unwrap();
        let file = root.path().join("db-affixes-poe2.json");
        let mut data = affixes("poe2");
        write_cache(&file, &serde_json::to_vec(&data).unwrap()).unwrap();
        assert!(read_cache(&file, "poe1").is_none());

        let stamp = SystemTime::now() - TTL + Duration::from_secs(300);
        let handle = File::options().write(true).open(&file).unwrap();
        handle.set_modified(stamp).unwrap();
        let entry = read_cache(&file, "poe2").unwrap();
        assert_eq!(entry.fetched_at, handle.metadata().unwrap().modified().unwrap());
        handle.set_modified(SystemTime::now() - TTL).unwrap();
        assert!(read_cache(&file, "poe2").is_none());

        data["families"][0]["tiers"][0]["stats"] = json!([null]);
        assert!(parse_affixes(&serde_json::to_vec(&data).unwrap(), "poe2").is_err());
    }

    #[test]
    fn limits_decoded_size_and_rejects_corrupt_gzip() {
        let mut gzip = GzEncoder::new(Vec::new(), Compression::fast());
        gzip.write_all(&vec![0; MAX_BYTES + 1]).unwrap();
        let compressed = gzip.finish().unwrap();
        assert!(read_bounded(GzDecoder::new(compressed.as_slice())).is_err());
        assert!(read_bounded(GzDecoder::new(&b"bad"[..])).is_err());
    }
}
