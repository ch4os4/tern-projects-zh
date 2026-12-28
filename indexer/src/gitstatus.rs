use anyhow::{bail, Context, Result};
use serde_json::{json, Map, Value};
use std::collections::HashSet;
use std::io::{Read, Write};
use std::path::Path;
use std::process::{Command, Output, Stdio};
use std::sync::{mpsc, Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const LIMIT: Duration = Duration::from_secs(5);
const WORKERS: usize = 8;
const MAX_ROOTS: usize = 200;

/// Build the runner's command: no stdin, captured pipes, no console window, and
/// Git variables that could redirect a Git invocation removed.
pub(crate) fn command(program: &Path, args: &[&str]) -> Command {
    let mut command = Command::new(program);
    command
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env_remove("GIT_DIR")
        .env_remove("GIT_WORK_TREE")
        .env_remove("GIT_INDEX_FILE")
        .env("GIT_TERMINAL_PROMPT", "0");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000);
    }
    command
}

/// Run a program with no stdin and no console window, draining both pipes while it runs.
/// The child is killed at `limit`; Git variables that could redirect it are removed.
pub(crate) fn run(program: &Path, args: &[&str], limit: Duration) -> Result<Output> {
    run_command(command(program, args), program, limit)
}

/// Run a prepared command until it exits or `limit` expires. Once the child
/// has exited, each pipe's readers get their own one second to drain; a descendant
/// holding the pipes open never blocks the result, which keeps the exit status
/// when known (worst case about two seconds after the exit).
pub(crate) fn run_command(command: Command, program: &Path, limit: Duration) -> Result<Output> {
    run_input(command, program, Vec::new(), limit)
}

/// Like `run_command`, with `input` on the child's stdin when there is any.
pub(crate) fn run_input(mut command: Command, program: &Path, input: Vec<u8>, limit: Duration) -> Result<Output> {
    if !input.is_empty() {
        command.stdin(Stdio::piped());
    }
    let mut child = command
        .spawn()
        .with_context(|| format!("cannot run {}", program.display()))?;
    if let Some(mut stdin) = child.stdin.take() {
        // A child that stops early closes the pipe; its exit status tells why.
        thread::spawn(move || stdin.write_all(&input));
    }
    let stdout_chunks = chunks(child.stdout.take());
    let stderr_chunks = chunks(child.stderr.take());
    let deadline = Instant::now() + limit;
    let status = loop {
        if let Some(status) = child.try_wait().context("cannot wait for child process")? {
            break status;
        }
        if Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            bail!(
                "{} timed out after {} seconds",
                program.display(),
                limit.as_secs()
            );
        }
        thread::sleep(Duration::from_millis(10));
    };
    let stdout = collect(&stdout_chunks, Instant::now() + Duration::from_secs(1));
    let stderr = collect(&stderr_chunks, Instant::now() + Duration::from_secs(1));
    Ok(Output {
        status,
        stdout,
        stderr,
    })
}

fn chunks(pipe: Option<impl Read + Send + 'static>) -> mpsc::Receiver<Vec<u8>> {
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let Some(mut pipe) = pipe else { return };
        let mut buffer = [0u8; 8192];
        loop {
            match pipe.read(&mut buffer) {
                Ok(0) | Err(_) => break,
                Ok(read) => {
                    if sender.send(buffer[..read].to_vec()).is_err() {
                        break;
                    }
                }
            }
        }
    });
    receiver
}

fn collect(receiver: &mpsc::Receiver<Vec<u8>>, deadline: Instant) -> Vec<u8> {
    let mut bytes = Vec::new();
    while Instant::now() < deadline {
        let left = deadline.saturating_duration_since(Instant::now());
        match receiver.recv_timeout(left) {
            Ok(chunk) => bytes.extend_from_slice(&chunk),
            Err(_) => break,
        }
    }
    bytes
}

/// The folders one request may ask about.
pub(crate) fn check_roots(roots: &[String]) -> Result<()> {
    if roots.is_empty() || roots.len() > MAX_ROOTS {
        bail!("1 to {MAX_ROOTS} absolute root paths are needed");
    }
    for root in roots {
        if !Path::new(root).is_absolute() {
            bail!("root path must be absolute: {root}");
        }
    }
    Ok(())
}

pub fn status(roots: &[String]) -> Result<Value> {
    check_roots(roots)?;
    let mut seen = HashSet::new();
    let unique: Vec<String> = roots
        .iter()
        .filter(|root| seen.insert((*root).clone()))
        .cloned()
        .collect();
    let total = unique.len();
    let queue = Arc::new(Mutex::new(unique.into_iter()));
    let (tx, rx) = mpsc::channel::<(String, Option<Value>)>();
    // Workers are detached: a folder check or spawn on a dead drive must not hold up the answer.
    for _ in 0..total.min(WORKERS) {
        let queue = Arc::clone(&queue);
        let tx = tx.clone();
        thread::spawn(move || loop {
            let root = {
                let mut queue = queue.lock().unwrap_or_else(|error| error.into_inner());
                queue.next()
            };
            let Some(root) = root else { break };
            let repo = repo_status(&root, LIMIT).unwrap_or_default();
            if tx.send((root, repo)).is_err() {
                break;
            }
        });
    }
    drop(tx);
    let deadline = Instant::now() + LIMIT;
    let mut repos = Map::new();
    let mut answered = 0;
    while answered < total {
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() {
            break;
        }
        match rx.recv_timeout(left) {
            Ok((root, repo)) => {
                answered += 1;
                if let Some(repo) = repo {
                    repos.insert(root, repo);
                }
            }
            Err(_) => break,
        }
    }
    Ok(json!({ "repos": repos }))
}

fn repo_status(root: &str, limit: Duration) -> Result<Option<Value>> {
    // A disconnected drive can block on a folder check, so it runs inside the worker too.
    if !Path::new(root).is_dir() {
        return Ok(None);
    }
    let out = run(
        Path::new("git"),
        &[
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-C",
            root,
            "status",
            "--porcelain=v2",
            "--branch",
            "--untracked-files=normal",
        ],
        limit,
    )?;
    if !out.status.success() {
        return Ok(None);
    }
    Ok(Some(parse_status(&out.stdout)))
}

fn parse_status(stdout: &[u8]) -> Value {
    let mut branch: Option<String> = None;
    let mut dirty = 0i64;
    let mut ahead = 0i64;
    let mut behind = 0i64;
    for raw in stdout.split(|&byte| byte == b'\n') {
        let line = raw.strip_suffix(b"\r").unwrap_or(raw);
        if line.starts_with(b"1 ")
            || line.starts_with(b"2 ")
            || line.starts_with(b"u ")
            || line.starts_with(b"? ")
        {
            dirty += 1;
        } else if let Some(rest) = line.strip_prefix(b"# branch.head ") {
            let name = String::from_utf8_lossy(rest);
            let name = name.trim();
            branch = if name.is_empty() || name == "(detached)" {
                None
            } else {
                Some(name.to_owned())
            };
        } else if let Some(rest) = line.strip_prefix(b"# branch.ab ") {
            for token in String::from_utf8_lossy(rest).split_whitespace() {
                if let Some(count) = token.strip_prefix('+') {
                    ahead = count.parse().unwrap_or(0);
                } else if let Some(count) = token.strip_prefix('-') {
                    behind = count.parse().unwrap_or(0);
                }
            }
        }
    }
    json!({"branch": branch, "dirty": dirty, "ahead": ahead, "behind": behind})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_porcelain_headers_and_counts() {
        let detached = b"# branch.oid abc\n# branch.head (detached)\n# branch.ab +2 -1\n1 .M N... a b c d e one\n2 R. N... a b c d e R100 n m\n? two\n! ignored\nu UU N... a b c d e three\n";
        let repo = parse_status(detached);
        assert!(repo["branch"].is_null());
        assert_eq!(repo["dirty"], 4);
        assert_eq!(repo["ahead"], 2);
        assert_eq!(repo["behind"], 1);

        let clean = parse_status(b"# branch.head main\n");
        assert_eq!(clean["branch"], "main");
        assert_eq!(clean["dirty"], 0);
        assert_eq!(clean["ahead"], 0);
        assert_eq!(clean["behind"], 0);
    }

    #[test]
    fn reader_wait_ends_when_a_grandchild_holds_the_pipes() {
        let limit = Duration::from_millis(500);
        let (program, args): (&str, Vec<&str>) = if cfg!(windows) {
            ("cmd", vec!["/c", "start", "/b", "ping", "-n", "20", "127.0.0.1"])
        } else {
            ("sh", vec!["-c", "sleep 20 &"])
        };
        let started = Instant::now();
        let output = run(Path::new(program), &args, limit).unwrap();
        assert!(output.status.success());
        assert!(
            started.elapsed() < limit + Duration::from_secs(2),
            "waited {:?}",
            started.elapsed()
        );

        // A grandchild that keeps writing must not hold the readers past their deadline.
        let (program, args): (&str, Vec<&str>) = if cfg!(windows) {
            (
                "cmd",
                vec![
                    "/c",
                    "start",
                    "/b",
                    "cmd",
                    "/c",
                    "for /l %i in (1,1,20000) do @echo xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
                ],
            )
        } else {
            (
                "sh",
                vec![
                    "-c",
                    "(i=0; while [ $i -lt 20000 ]; do echo xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; i=$((i+1)); done; sleep 3) &",
                ],
            )
        };
        let started = Instant::now();
        let output = run(Path::new(program), &args, Duration::from_secs(60)).unwrap();
        assert!(output.status.success());
        assert!(
            started.elapsed() < Duration::from_secs(4),
            "waited {:?} with a 60 s limit",
            started.elapsed()
        );
    }

    #[test]
    fn stderr_survives_a_grandchild_holding_stdout() {
        let (program, args): (&str, Vec<&str>) = if cfg!(windows) {
            (
                "cmd",
                vec![
                    "/c",
                    "start /b ping -n 20 127.0.0.1 & echo boom 1>&2 & exit /b 3",
                ],
            )
        } else {
            ("sh", vec!["-c", "sleep 20 2>/dev/null & echo boom >&2; exit 3"])
        };
        let output = run(Path::new(program), &args, Duration::from_secs(60)).unwrap();
        assert!(!output.status.success());
        assert!(
            String::from_utf8_lossy(&output.stderr).contains("boom"),
            "lost stderr: {:?}",
            String::from_utf8_lossy(&output.stderr)
        );
    }

    #[test]
    fn collect_stops_at_a_reached_deadline_with_queued_chunks() {
        let (sender, receiver) = mpsc::channel();
        for _ in 0..10_000 {
            sender.send(vec![b'x']).unwrap();
        }
        let started = Instant::now();
        let bytes = collect(&receiver, started);
        assert!(
            bytes.is_empty(),
            "collected {} bytes after the deadline",
            bytes.len()
        );
        assert!(started.elapsed() < Duration::from_secs(1));
    }
}
