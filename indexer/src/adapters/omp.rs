use std::path::Path;
use crate::model::{Candidate, Parsed, Resume};
use crate::text::{clean_user, one_line, cap_body, title_from_request};
use super::{Adapter, classify_title, strip_persona_prefix};

pub struct OmpAdapter;

impl Adapter for OmpAdapter {
    fn agent(&self) -> &'static str { "omp" }

    fn candidates(&mut self, home: &Path) -> anyhow::Result<Vec<Candidate>> {
        candidates_at(home, ".omp/agent/sessions", "omp")
    }

    fn parse(&mut self, _home: &Path, c: &Candidate) -> anyhow::Result<Option<Parsed>> {
        parse_omp_file(c, "omp", |path| {
            let mut resume = Resume::tab(
                String::new(),
                vec!["omp".to_string(), "--resume".to_string(), path.to_string()],
            );
            resume.restore_command = Some(crate::text::shell_join(&[
                "omp".to_string(),
                "--restore".to_string(),
                path.to_string(),
            ]));
            resume.fork_command = Some(crate::text::shell_join(&[
                "omp".to_string(),
                "--fork".to_string(),
                path.to_string(),
            ]));
            resume
        })
    }
}

/// Parser revision folded into the candidate version: bump when the parse
/// output changes so unchanged transcripts are re-read once on next index.
const PARSE_REV: u32 = 6;

fn candidate(p: &Path, agent: &str) -> anyhow::Result<Candidate> {
    let meta = p.metadata()?;
    let mtime = meta.modified().ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_millis()).unwrap_or(0);
    let version = format!("{PARSE_REV}:{}:{}", mtime, meta.len());
    let source = format!("{}:{}", agent, p.to_string_lossy());
    Ok(Candidate { source, version })
}

fn push_file(out: &mut Vec<Candidate>, p: &Path, agent: &str) -> anyhow::Result<()> {
    if p.extension().map(|e| e != "jsonl").unwrap_or(true) { return Ok(()); }
    out.push(candidate(p, agent)?);
    Ok(())
}

/// Shared depth-2 candidate listing for OMP and Pi. OMP also nests subagent
/// transcripts one level deeper (<session-stem>/<Agent>.jsonl) next to the
/// session's `local` attachments folder; those are sources of their own so a
/// transcript survives indexing, search and deletion bookkeeping. Parse marks
/// them through the `parentSession` record; a depth-3 file without one is not
/// a session and stays unrecorded.
pub fn candidates_at(home: &Path, rel: &str, agent: &str) -> anyhow::Result<Vec<Candidate>> {
    let base = home.join(rel);
    if !base.exists() {
        return Ok(vec![]);
    }
    let mut out = Vec::new();
    for entry1 in std::fs::read_dir(&base)? {
        let entry1 = entry1?;
        if entry1.file_name().to_string_lossy().starts_with('.') { continue; }
        let p1 = entry1.path();
        if !p1.is_dir() { continue; }
        for entry2 in std::fs::read_dir(&p1)? {
            let entry2 = entry2?;
            let name = entry2.file_name();
            let name_str = name.to_string_lossy();
            if name_str.starts_with('.') { continue; }
            let p2 = entry2.path();
            if p2.is_file() {
                push_file(&mut out, &p2, agent)?;
                continue;
            }
            if !p2.is_dir() || name_str == "local" { continue; }
            // Depth 3: subagent transcripts inside the parent session's folder.
            if let Ok(entries3) = std::fs::read_dir(&p2) {
                for entry3 in entries3.flatten() {
                    if entry3.file_name().to_string_lossy().starts_with('.') { continue; }
                    let p3 = entry3.path();
                    if p3.is_file() { push_file(&mut out, &p3, agent)?; }
                }
            }
        }
    }
    Ok(out)
}


/// Shared JSONL parser for OMP-style files.
pub fn parse_omp_file<F>(c: &Candidate, agent: &str, make_resume: F) -> anyhow::Result<Option<Parsed>>
where
    F: FnOnce(&str) -> Resume,
{
    let path_str = c.source.strip_prefix(&format!("{agent}:")).unwrap_or(&c.source);
    let path = Path::new(path_str);
    let content = std::fs::read_to_string(path)?;

    let mut id = String::new();
    let mut cwd = String::new();
    let mut session_title: Option<String> = None;
    let mut first_title: Option<String> = None;
    let mut last_title_change: Option<String> = None;
    let mut model: Option<String> = None;
    let mut created_ms: Option<i64> = None;
    let mut updated_ms: Option<i64> = None;
    let mut first_user: Option<String> = None;
    let mut first_assistant: Option<String> = None;
    let mut last_assistant = String::new();
    let mut body_parts: Vec<String> = Vec::new();
    let mut messages: i64 = 0;
    let mut parent_session: Option<String> = None;
    let mut last_role = String::new();
    let mut last_stop_reason: Option<String> = None;
    let mut tokens: i64 = 0;
    let mut cost: f64 = 0.0;

    for line in content.lines() {
        if line.trim().is_empty() { continue; }
        let v: serde_json::Value = match serde_json::from_str(line) {
            Ok(v) => v,
            Err(_) => continue,
        };

        // Timestamp tracking.
        let ts_ms = get_ts(&v);
        if let Some(ms) = ts_ms {
            if created_ms.map(|c| ms < c).unwrap_or(true) { created_ms = Some(ms); }
            if updated_ms.map(|u| ms > u).unwrap_or(true) { updated_ms = Some(ms); }
        }

        let rec_type = v.get("type").and_then(|t| t.as_str()).unwrap_or("");
        if rec_type == "session" {
            id = v.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            cwd = v.get("cwd").and_then(|v| v.as_str()).unwrap_or("").to_string();
            if let Some(p) = v.get("parentSession").and_then(|v| v.as_str()) {
                if !p.is_empty() { parent_session = Some(p.to_string()); }
            }
            if let Some(t) = v.get("title").and_then(|v| v.as_str()) {
                if !t.is_empty() { session_title = Some(t.to_string()); }
            }
        } else if rec_type == "title" {
            // First `title` record wins.
            if first_title.is_none() {
                if let Some(t) = v.get("title").and_then(|v| v.as_str()) {
                    if !t.is_empty() { first_title = Some(t.to_string()); }
                }
            }
        } else if rec_type == "title_change" {
            if let Some(t) = v.get("title").and_then(|v| v.as_str()) {
                if !t.is_empty() { last_title_change = Some(t.to_string()); }
            }
        } else if rec_type == "model_change" {
            if let Some(m) = v.get("model").and_then(|v| v.as_str()) {
                if !m.is_empty() { model = Some(m.to_string()); }
            }
        } else if rec_type == "message" {
            // OMP nests role+content under a "message" sub-object.
            let msg = v.get("message").unwrap_or(&v);
            let role = msg.get("role").and_then(|v| v.as_str()).unwrap_or("");
            last_role = role.to_string();
            last_stop_reason = msg.get("stopReason").and_then(|v| v.as_str()).map(str::to_string);
            add_usage(msg.get("usage"), &mut tokens, &mut cost);
            if role == "user" {
                let text = extract_content_text(msg);
                if let Some(t) = text.and_then(|t| clean_user(&t)) {
                    if first_user.is_none() { first_user = Some(t.clone()); }
                    body_parts.push(t);
                    messages += 1;
                }
            } else if role == "assistant" {
                let text = extract_assistant_parts(msg);
                if !text.is_empty() {
                    if first_assistant.is_none() { first_assistant = Some(text.clone()); }
                    last_assistant = one_line(&text, 300);
                    body_parts.push(text);
                    messages += 1;
                }
            }
        } else if rec_type == "model_usage" {
            add_usage(v.get("usage"), &mut tokens, &mut cost);
        }
    }
    // Depth-3 files live inside the parent session's companion directory; they
    // are transcripts only when their session record declares `parentSession`.
    // Anything else nested there is not listable.
    let nested = path.parent()
        .map(|dir| dir.is_dir() && dir.parent().map(|grand| {
            grand.join(format!("{}.jsonl", dir.file_name().unwrap_or_default().to_string_lossy())).is_file()
        }).unwrap_or(false))
        .unwrap_or(false);
    if parent_session.is_none() && nested { return Ok(None); }
    // OMP also writes `parentSession` on top-level sessions when a chat is
    // forked or continued. Those are independent root conversations. Only a
    // transcript nested in its parent's companion folder is a subagent.
    // The nested record carries the parent transcript's path; the file stem is
    // "<timestamp>_<id>" and the parent row keys on the id part.
    let parent_id = if nested {
        parent_session.as_deref().map(|raw| {
            let stem = Path::new(raw).file_stem()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_else(|| raw.to_string());
            stem.rsplit_once('_').map(|(_, id)| id.to_string()).unwrap_or(stem)
        })
    } else {
        None
    };

    if first_user.is_none() { return Ok(None); }
    let first_user = first_user.unwrap();

    // Title priority: last title_change > first title record > session_title >
    // task text for subagents > fallback. title_change records omp's own
    // generated titles and user renames, so they outrank the initial title
    // record — the initial record is often just a copy of the first user
    // message written at session creation.
    let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let content_title = if parent_id.is_some() { Some(title_from_request(&first_user)) } else { None };
    let stem_title = if parent_id.is_some() && !stem.is_empty() { Some(stem) } else { None };
    let harness_title = last_title_change.or(first_title).or(session_title);
    let raw_title = content_title
        .or(harness_title.clone())
        .or(stem_title)
        .unwrap_or_else(|| title_from_request(&first_user));
    let title = one_line(&raw_title, 120);
    let first_assistant = strip_persona_prefix(&first_assistant.unwrap_or_default()).to_string();
    let title_kind = classify_title(&title, &first_user, &first_assistant, harness_title.is_some());

    let now_ms = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis() as i64;

    // updated_ms fallback: file mtime (already in the source version string).
    let upd = updated_ms.unwrap_or_else(|| {
        path.metadata().ok()
            .and_then(|m| m.modified().ok())
            .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
            .map(|d| d.as_millis() as i64)
            .unwrap_or(now_ms)
    });

    let mut body = format!("{}\n{}", title, body_parts.join("\n"));
    cap_body(&mut body, 1_000_000);

    let resume = make_resume(path_str);

    if id.is_empty() {
        id = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    }

    let interrupted = parent_id.is_none() && match last_role.as_str() {
        "assistant" => matches!(last_stop_reason.as_deref(), Some("error") | Some("aborted")),
        "toolResult" => true,
        _ => false,
    };

    Ok(Some(Parsed {
        id,
        title,
        cwd,
        branch: None,
        model,
        created_ms: created_ms.unwrap_or(now_ms),
        updated_ms: upd,
        messages,
        first_user,
        first_assistant,
        title_kind,
        last_assistant,
        body,
        resume,
        parent: parent_id,
        interrupted,
        tokens,
        cost,
    }))
}

fn add_usage(usage: Option<&serde_json::Value>, tokens: &mut i64, cost: &mut f64) {
    let Some(usage) = usage else { return; };
    *tokens += usage.get("totalTokens").and_then(|v| v.as_i64()).unwrap_or(0);
    *cost += usage.get("cost")
        .and_then(|c| c.get("total"))
        .and_then(|v| v.as_f64())
        .unwrap_or(0.0);
}

fn get_ts(v: &serde_json::Value) -> Option<i64> {
    // Try numeric ms first, then ISO string.
    if let Some(n) = v.get("timestamp").and_then(|t| t.as_i64()) {
        return Some(n);
    }
    if let Some(s) = v.get("timestamp").and_then(|t| t.as_str()) {
        return crate::text::iso_ms(s);
    }
    None
}

fn extract_content_text(v: &serde_json::Value) -> Option<String> {
    let content = v.get("content")?;
    if let Some(s) = content.as_str() {
        return Some(s.to_string());
    }
    if let Some(arr) = content.as_array() {
        let parts: Vec<&str> = arr.iter()
            .filter(|i| i.get("type").and_then(|t| t.as_str()) == Some("text"))
            .filter_map(|i| i.get("text").and_then(|t| t.as_str()))
            .collect();
        if !parts.is_empty() {
            return Some(parts.join("\n"));
        }
    }
    None
}

fn extract_assistant_parts(v: &serde_json::Value) -> String {
    let content = match v.get("content") { Some(c) => c, None => return String::new() };
    if let Some(arr) = content.as_array() {
        let parts: Vec<&str> = arr.iter()
            .filter(|i| i.get("type").and_then(|t| t.as_str()) == Some("text"))
            .filter_map(|i| i.get("text").and_then(|t| t.as_str()))
            .collect();
        return parts.join("\n");
    }
    if let Some(s) = content.as_str() {
        return s.to_string();
    }
    String::new()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(path: &std::path::Path) -> Parsed {
        let candidate = Candidate {
            source: format!("omp:{}", path.display()),
            version: "test".to_string(),
        };
        parse_omp_file(&candidate, "omp", |p| {
            Resume::tab(String::new(), vec!["omp".to_string(), "--resume".to_string(), p.to_string()])
        }).unwrap().expect("fixture must parse as a session")
    }

    #[test]
    fn top_level_parent_session_is_not_a_subagent() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("20260101_000Z_current.jsonl");
        std::fs::write(&path, concat!(
            r#"{"type":"session","id":"current","cwd":"/tmp/proj","parentSession":"previous","timestamp":1717236000000}"#, "\n",
            r#"{"type":"message","timestamp":1717236001000,"message":{"role":"user","content":[{"type":"text","text":"continue the chat"}]}}"#, "\n",
        )).unwrap();
        let parsed = parse(&path);
        assert_eq!(parsed.parent, None, "top-level continuation must stay a root chat");
    }

    #[test]
    fn nested_agent_transcript_keeps_parent() {
        let dir = tempfile::tempdir().unwrap();
        let parent = dir.path().join("20260101_000Z_parent.jsonl");
        let nested_dir = dir.path().join("20260101_000Z_parent");
        std::fs::create_dir_all(&nested_dir).unwrap();
        let child = nested_dir.join("WorkerAgent.jsonl");
        std::fs::write(&parent, concat!(
            r#"{"type":"session","id":"parent","cwd":"/tmp/proj","timestamp":1717236000000}"#, "\n",
            r#"{"type":"message","timestamp":1717236001000,"message":{"role":"user","content":[{"type":"text","text":"original task"}]}}"#, "\n",
        )).unwrap();
        let session = serde_json::json!({
            "type": "session",
            "id": "worker",
            "cwd": "/tmp/proj",
            "parentSession": parent.to_string_lossy(),
            "timestamp": 1717236002000i64,
        });
        let message = serde_json::json!({
            "type": "message",
            "timestamp": 1717236003000i64,
            "message": {"role": "user", "content": [{"type": "text", "text": "do the subtask"}]},
        });
        std::fs::write(&child, format!("{session}\n{message}\n")).unwrap();
        let parsed = parse(&child);
        assert_eq!(parsed.parent.as_deref(), Some("parent"), "nested agent belongs to the spawning session");
    }
}
