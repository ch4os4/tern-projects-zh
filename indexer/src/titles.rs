//! Plugin-side session title generation.
//!
//! Harnesses are unreliable title producers: omp's generator rarely fires and
//! pollutes titles with persona prefixes when it does, codex-acp hardcodes a
//! model many gateways do not serve, and claude/pi/opencode/cursor mostly
//! never generate at all. Rather than depending on each client, the indexer
//! generates titles itself for sessions whose stored title is a fallback copy
//! of the first user message (or missing entirely). Results are stored in the
//! library database — never written back into harness data — and take effect
//! at query time as an overlay.
//!
//! Configuration lives in `titles.json` next to the index database and is
//! created with localhost-gateway defaults on first run. Plain HTTP only:
//! the gateway is a local sidecar, and adding a TLS stack for loopback would
//! cost more than it protects.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::Path;
use std::sync::mpsc;
use std::time::Duration;

use anyhow::{Context, Result};
use rusqlite::params;
use serde::Deserialize;
use serde_json::json;

use crate::adapters::strip_persona_prefix;

const CONFIG_FILE: &str = "titles.json";
const FAIL_COOLDOWN_MS: i64 = 6 * 3600 * 1000;
/// Regenerate when the session gained substance after the title was written.
const REGEN_DELAY_MS: i64 = 3600 * 1000;
const WORKERS: usize = 4;
const PER_RUN_CAP: usize = 24;
const PROMPT_CHARS: usize = 600;
const MAX_TITLE_CHARS: usize = 24;

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TitlesConfig {
    pub enabled: bool,
    pub gateway_url: String,
    #[serde(default)]
    pub api_key: String,
    pub model: String,
    #[serde(default = "default_timeout")]
    pub timeout_ms: u64,
    #[serde(default = "default_max_sessions")]
    pub max_sessions_per_index: usize,
}

fn default_timeout() -> u64 {
    20_000
}
fn default_max_sessions() -> usize {
    PER_RUN_CAP
}

impl Default for TitlesConfig {
    fn default() -> Self {
        TitlesConfig {
            enabled: true,
            gateway_url: "http://127.0.0.1:3425/v1".to_string(),
            api_key: String::new(),
            model: "opencode-go/deepseek-v4.1-flash".to_string(),
            timeout_ms: default_timeout(),
            max_sessions_per_index: default_max_sessions(),
        }
    }
}

/// Load `titles.json` next to the index database, writing defaults on first
/// run. A malformed file disables generation for the run rather than failing
/// indexing: titles are an enhancement, never a blocker.
pub fn load_config(db_path: &Path) -> Option<TitlesConfig> {
    let path = db_path.with_file_name(CONFIG_FILE);
    if !path.exists() {
        let cfg = TitlesConfig::default();
        if let Ok(text) = serde_json::to_string_pretty(&json!({
            "enabled": cfg.enabled,
            "gateway_url": cfg.gateway_url,
            "api_key": cfg.api_key,
            "model": cfg.model,
            "timeout_ms": cfg.timeout_ms,
            "max_sessions_per_index": cfg.max_sessions_per_index,
        })) {
            let _ = std::fs::write(&path, text);
        }
        return Some(cfg);
    }
    let text = std::fs::read_to_string(&path).ok()?;
    serde_json::from_str(&text).ok()
}

struct Job {
    uid: String,
    first_user: String,
}

struct Outcome {
    uid: String,
    title: Option<String>,
    error: Option<String>,
}

/// Run the generation pass against the current index contents. Returns the
/// number of titles written. Failures are recorded with a cooldown timestamp
/// so a dead gateway does not cost one request per session per index.
pub fn generate(conn: &rusqlite::Connection, db_path: &Path) -> Result<usize> {
    // Debug builds skip generation: test suites must not depend on a live
    // gateway, and debug indexing is for development, not production data.
    if cfg!(debug_assertions) {
        return Ok(0);
    }
    let Some(cfg) = load_config(db_path) else { return Ok(0) };
    if !cfg.enabled {
        return Ok(0);
    }

    let lib_path = crate::library::path(db_path);
    conn.execute("ATTACH DATABASE ?1 AS libtitles", [lib_path.to_string_lossy().as_ref()])?;
    // The index command is a valid first process on a fresh data directory:
    // create the overlay table if no library client has opened the file yet.
    // Matches the library migration DDL — validate_schema accepts either path.
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS libtitles.chat_titles(
            uid TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            generated_ms INTEGER,
            fail_ms INTEGER,
            last_error TEXT
        );",
    )?;

    let result = generate_inner(conn, &cfg);
    let _ = conn.execute_batch("DETACH DATABASE libtitles");
    result
}

fn generate_inner(conn: &rusqlite::Connection, cfg: &TitlesConfig) -> Result<usize> {
    // Clean overlays whose session disappeared from the index (deleted chats).
    conn.execute_batch(
        "DELETE FROM libtitles.chat_titles WHERE uid NOT IN (SELECT uid FROM sessions);",
    )?;

    let now = crate::library::now_ms();
    let mut stmt = conn.prepare(
        "SELECT s.uid, s.first_user, s.updated_ms, ct.generated_ms, ct.fail_ms
         FROM sessions s
         LEFT JOIN libtitles.chat_titles ct ON ct.uid = s.uid
         WHERE s.title_kind IN ('fallback','none')
           AND s.messages >= 1
           AND s.first_user != ''
         ORDER BY s.updated_ms DESC
         LIMIT 2000",
    )?;
    let candidates: Vec<(String, String, i64, Option<i64>, Option<i64>)> = stmt
        .query_map([], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;

    let mut jobs: Vec<Job> = Vec::new();
    for (uid, first_user, updated_ms, generated_ms, fail_ms) in candidates {
        if jobs.len() >= cfg.max_sessions_per_index {
            break;
        }
        // Failure cooldown: retry only after the backoff window.
        if let Some(f) = fail_ms {
            if now - f < FAIL_COOLDOWN_MS {
                continue;
            }
        }
        // Fresh title: regenerate only when the session kept growing for a
        // while after the title was written — early titles describe a stub.
        if let Some(g) = generated_ms {
            let grew = updated_ms - g > REGEN_DELAY_MS;
            if !grew {
                continue;
            }
        }
        jobs.push(Job { uid, first_user });
    }
    if jobs.is_empty() {
        return Ok(0);
    }

    let (job_tx, job_rx) = mpsc::channel::<Job>();
    let (out_tx, out_rx) = mpsc::channel::<Outcome>();
    let total = jobs.len();
    for job in jobs {
        let _ = job_tx.send(job);
    }
    drop(job_tx);

    let cfg = std::sync::Arc::new(cfg.clone());
    std::thread::scope(|scope| {
        let job_rx = std::sync::Arc::new(std::sync::Mutex::new(job_rx));
        for _ in 0..WORKERS.min(total) {
            let job_rx = job_rx.clone();
            let out_tx = out_tx.clone();
            let cfg = cfg.clone();
            scope.spawn(move || loop {
                let job = {
                    let guard = job_rx.lock().unwrap();
                    guard.recv()
                };
                let Ok(job) = job else { break };
                let outcome = match request_title(&cfg, &job.first_user) {
                    Ok(title) => Outcome { uid: job.uid, title: Some(title), error: None },
                    Err(e) => Outcome { uid: job.uid, title: None, error: Some(e.to_string()) },
                };
                let _ = out_tx.send(outcome);
            });
        }
        drop(out_tx);

        let mut written = 0usize;
        let mut first_error: Option<String> = None;
        for outcome in out_rx.iter().take(total) {
            let now = crate::library::now_ms();
            match outcome.title {
                Some(title) => {
                    let res = conn.execute(
                        "INSERT INTO libtitles.chat_titles(uid,title,generated_ms,fail_ms,last_error)
                         VALUES(?1,?2,?3,NULL,NULL)
                         ON CONFLICT(uid) DO UPDATE SET
                            title=excluded.title, generated_ms=excluded.generated_ms,
                            fail_ms=NULL, last_error=NULL",
                        params![outcome.uid, title, now],
                    );
                    // Keep the FTS title column in sync so search hits the
                    // displayed (generated) title, not the fallback copy.
                    // Re-indexing rewrites FTS from the source title and the
                    // overlay re-applies on the next regeneration decision.
                    if res.is_ok() {
                        let rowid: Option<i64> = conn.query_row(
                            "SELECT rowid FROM sessions WHERE uid=?1",
                            params![outcome.uid],
                            |r| r.get(0),
                        ).ok();
                        if let Some(rowid) = rowid {
                            let _ = conn.execute(
                                "UPDATE sessions_fts SET title=?1 WHERE rowid=?2",
                                params![crate::text::cjk_split(&title), rowid],
                            );
                        }
                    }
                    match res {
                        Ok(_) => written += 1,
                        Err(e) => {
                            if first_error.is_none() {
                                first_error = Some(format!("overlay write failed: {e}"));
                            }
                        }
                    }
                }
                None => {
                    let _ = conn.execute(
                        "INSERT INTO libtitles.chat_titles(uid,title,generated_ms,fail_ms,last_error)
                         VALUES(?1,'',NULL,?2,?3)
                         ON CONFLICT(uid) DO UPDATE SET
                            fail_ms=excluded.fail_ms, last_error=excluded.last_error",
                        params![outcome.uid, now, outcome.error.unwrap_or_default()],
                    );
                }
            }
        }
        if let Some(e) = first_error {
            Err(anyhow::anyhow!(e))
        } else {
            Ok(written)
        }
    })
}

/// One generation request against an OpenAI-responses-compatible gateway.
fn request_title(cfg: &TitlesConfig, first_user: &str) -> Result<String> {
    let cleaned = strip_persona_prefix(first_user);
    let excerpt: String = cleaned.chars().take(PROMPT_CHARS).collect();
    let prompt = format!(
        "为下面的编程会话首条消息生成一个简短标题。\
         要求：不超过{MAX_TITLE_CHARS}个字符，概括任务主题，\
         使用与用户相同的语言，不带引号、书名号和结尾标点，\
         不要复述原文。只输出 JSON。\n\n用户消息：\n{excerpt}"
    );
    let payload = json!({
        "model": cfg.model,
        "input": [{
            "type": "message",
            "role": "user",
            "content": [{ "type": "input_text", "text": prompt }],
        }],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "session_title",
                "strict": true,
                "schema": {
                    "type": "object",
                    "properties": { "title": { "type": "string" } },
                    "required": ["title"],
                    "additionalProperties": false,
                },
            }
        },
    });
    let body = post_json(cfg, "/responses", &payload)?;
    let text = extract_output_text(&body).context("response had no output text")?;
    let parsed: serde_json::Value = serde_json::from_str(text.trim())
        .with_context(|| format!("title response was not JSON: {}", &text[..text.len().min(120)]))?;
    let title = parsed
        .get("title")
        .and_then(|t| t.as_str())
        .map(str::trim)
        .filter(|t| !t.is_empty())
        .context("title field empty")?;
    Ok(sanitize_title(title))
}

/// Drop surrounding quotes, trailing punctuation and persona prefixes; cap
/// length so a chatty model cannot blow up the sidebar layout.
fn sanitize_title(title: &str) -> String {
    let stripped = strip_persona_prefix(title);
    let trimmed = stripped
        .trim_matches(|c: char| matches!(c, '"' | '\'' | '“' | '”' | '‘' | '’' | '《' | '》' | '`'))
        .trim_end_matches(|c: char| matches!(c, '.' | '。' | '!' | '！' | '?' | '？' | ',' | '，' | ':' | '：' | ';' | '；' | '…'))
        .trim();
    let capped: String = trimmed.chars().take(MAX_TITLE_CHARS * 2).collect();
    crate::text::one_line(&capped, MAX_TITLE_CHARS * 2)
}

/// Pull the concatenated output text from a responses-api payload. Gateways
/// differ: some mirror a top-level `output_text`, others only carry the
/// nested message parts, so both shapes are checked.
fn extract_output_text(body: &serde_json::Value) -> Option<String> {
    if let Some(s) = body.get("output_text").and_then(|t| t.as_str()) {
        if !s.is_empty() {
            return Some(s.to_string());
        }
    }
    let output = body.get("output")?.as_array()?;
    let mut joined = String::new();
    for item in output {
        if item.get("type").and_then(|t| t.as_str()) != Some("message") {
            continue;
        }
        if let Some(parts) = item.get("content").and_then(|c| c.as_array()) {
            for part in parts {
                if part.get("type").and_then(|t| t.as_str()) == Some("output_text") {
                    if let Some(t) = part.get("text").and_then(|t| t.as_str()) {
                        joined.push_str(t);
                    }
                }
            }
        }
    }
    if joined.is_empty() {
        None
    } else {
        Some(joined)
    }
}

/// Minimal HTTP/1.1 POST over plaintext TCP. Loopback gateways only: chunked
/// responses and redirects are treated as errors rather than implemented.
fn post_json(cfg: &TitlesConfig, path: &str, payload: &serde_json::Value) -> Result<serde_json::Value> {
    let base = cfg.gateway_url.trim_end_matches('/');
    let rest = base
        .strip_prefix("http://")
        .with_context(|| format!("gateway_url must be plain http:// (loopback sidecar): {base}"))?;
    let (hostport, basepath) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, ""),
    };
    let body = serde_json::to_vec(payload)?;
    let addr: Vec<std::net::SocketAddr> = std::net::ToSocketAddrs::to_socket_addrs(&hostport)
        .with_context(|| format!("resolving {hostport}"))?
        .collect();
    let addr = addr.first().copied().with_context(|| format!("no address for {hostport}"))?;
    let timeout = Duration::from_millis(cfg.timeout_ms.max(1000));
    let mut stream = TcpStream::connect_timeout(&addr, timeout)
        .with_context(|| format!("connecting {hostport}"))?;
    stream.set_read_timeout(Some(timeout))?;
    stream.set_write_timeout(Some(timeout))?;

    let mut request = format!(
        "POST {basepath}{path} HTTP/1.1\r\nHost: {hostport}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n",
        body.len()
    );
    if !cfg.api_key.is_empty() {
        request.push_str(&format!("Authorization: Bearer {}\r\n", cfg.api_key));
    }
    request.push_str("\r\n");
    stream.write_all(request.as_bytes())?;
    stream.write_all(&body)?;
    stream.flush()?;

    let mut raw = Vec::new();
    stream.read_to_end(&mut raw)?;
    let raw = String::from_utf8_lossy(&raw);
    let (head, response_body) = raw
        .split_once("\r\n\r\n")
        .context("malformed HTTP response")?;
    let status: u16 = head
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .context("missing HTTP status")?;
    let head_lower = head.to_ascii_lowercase();
    let decoded = if head_lower.contains("transfer-encoding: chunked") {
        decode_chunked(response_body.as_bytes())?
    } else {
        response_body.as_bytes().to_vec()
    };
    let text = String::from_utf8_lossy(&decoded).into_owned();
    if !(200..300).contains(&status) {
        anyhow::bail!("gateway returned HTTP {status}: {}", &text[..text.len().min(200)]);
    }
    let parsed: serde_json::Value = serde_json::from_str(&text)
        .with_context(|| format!("gateway response was not JSON: {}", &text[..text.len().min(200)]))?;
    Ok(parsed)
}

fn decode_chunked(data: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut pos = 0usize;
    loop {
        let end = data[pos..]
            .windows(2)
            .position(|w| w == b"\r\n")
            .map(|i| pos + i)
            .context("bad chunk header")?;
        let size_str = std::str::from_utf8(&data[pos..end])?;
        let size = usize::from_str_radix(size_str.trim(), 16).context("bad chunk size")?;
        pos = end + 2;
        if size == 0 {
            break;
        }
        anyhow::ensure!(pos + size <= data.len(), "truncated chunk");
        out.extend_from_slice(&data[pos..pos + size]);
        pos += size + 2; // trailing CRLF
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitize_strips_quotes_punctuation_and_persona() {
        assert_eq!(sanitize_title("“修复索引器标题生成。”"), "修复索引器标题生成");
        assert_eq!(sanitize_title("[主人] 统一标题管线"), "统一标题管线");
        assert_eq!(sanitize_title("\"plain title\""), "plain title");
    }

    #[test]
    fn chunked_decoding_reassembles_body() {
        let data = b"4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\n";
        assert_eq!(decode_chunked(data).unwrap(), b"Wikipedia");
    }
}
