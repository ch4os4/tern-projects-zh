// Ported from thegeneralist01/tern-projects v0.2.21.
use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::process::Output;
use std::time::Duration;

const GIT_LIMIT: Duration = Duration::from_secs(5);
const GH_LIMIT: Duration = Duration::from_secs(15);
const WORKERS: usize = 4;
const CACHE_TTL_MS: i64 = 120_000;
const CROSS: &str = "_crossRepository";

pub(crate) fn resolve(dirs: &[PathBuf], name: &str) -> Option<PathBuf> {
    dirs.iter()
        .filter(|dir| dir.is_absolute())
        .map(|dir| dir.join(name))
        .find(|path| {
            let Ok(meta) = path.metadata() else {
                return false;
            };
            if !meta.is_file() {
                return false;
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                meta.permissions().mode() & 0o111 != 0
            }
            #[cfg(not(unix))]
            {
                true
            }
        })
}

pub(crate) fn path_dirs() -> Vec<PathBuf> {
    std::env::var_os("PATH")
        .map(|v| {
            std::env::split_paths(&v)
                .filter(|p| p.is_absolute())
                .collect()
        })
        .unwrap_or_default()
}

fn executable(home: &Path) -> Option<PathBuf> {
    #[cfg(windows)]
    {
        let _ = home;
        let dirs = path_dirs();
        resolve(&dirs, "gh.exe").or_else(|| resolve(&dirs, "gh.cmd"))
    }
    #[cfg(not(windows))]
    {
        let mut dirs = path_dirs();
        dirs.extend([home.join(".local/bin"), home.join(".nix-profile/bin")]);
        if let Some(user) = std::env::var_os("USER") {
            dirs.push(Path::new("/etc/profiles/per-user").join(user).join("bin"));
        }
        dirs.extend(
            [
                "/run/current-system/sw/bin",
                "/opt/homebrew/bin",
                "/usr/local/bin",
                "/usr/bin",
            ]
            .map(PathBuf::from),
        );
        resolve(&dirs, "gh")
    }
}

fn github_repo(url: &str) -> Option<String> {
    let path = url
        .trim()
        .strip_prefix("https://github.com/")
        .or_else(|| url.trim().strip_prefix("git@github.com:"))
        .or_else(|| url.trim().strip_prefix("ssh://git@github.com/"))?;
    let path = path
        .trim_end_matches('/')
        .strip_suffix(".git")
        .unwrap_or(path.trim_end_matches('/'));
    let parts: Vec<_> = path.split('/').collect();
    (parts.len() == 2
        && parts
            .iter()
            .all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))))
    .then(|| path.to_owned())
}

fn git(root: &str, args: &[&str]) -> Option<String> {
    let mut argv = vec!["--no-optional-locks", "-c", "core.fsmonitor=false", "-C", root];
    argv.extend_from_slice(args);
    let out = crate::gitstatus::run(Path::new("git"), &argv, GIT_LIMIT).ok()?;
    out.status
        .success()
        .then(|| String::from_utf8_lossy(&out.stdout).trim().to_owned())
}

#[derive(Clone, Deserialize, Serialize)]
struct Cache {
    fetched_ms: i64,
    prs: Vec<Value>,
}

fn checks(value: &Value) -> Option<&'static str> {
    let entries = value.as_array()?;
    if entries.is_empty() {
        return None;
    }
    let has = |key: &str, states: &[&str]| {
        entries
            .iter()
            .any(|e| e[key].as_str().is_some_and(|s| states.contains(&s)))
    };
    if has(
        "conclusion",
        &["FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"],
    ) || has("state", &["FAILURE", "ERROR"])
    {
        Some("failing")
    } else if has(
        "status",
        &["QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED"],
    ) || has("state", &["PENDING", "EXPECTED"])
    {
        Some("pending")
    } else {
        Some("passing")
    }
}

fn last_line(stderr: &[u8], status: &std::process::ExitStatus) -> String {
    String::from_utf8_lossy(stderr)
        .lines()
        .rev()
        .find(|line| !line.trim().is_empty())
        .map(|line| line.trim().to_owned())
        .unwrap_or_else(|| format!("GitHub CLI 未返回错误信息（{status}）"))
}

fn run_gh(gh: &Path, args: &[&str]) -> Result<Output> {
    let mut command = crate::gitstatus::command(gh, args);
    command.env("GH_PROMPT_DISABLED", "1");
    crate::gitstatus::run_command(command, gh, GH_LIMIT)
}

fn public(pr: &Value) -> Value {
    let mut pr = pr.clone();
    if let Some(object) = pr.as_object_mut() {
        object.remove(CROSS);
    }
    pr
}

enum GhFailure {
    Unauthenticated(String),
    Failed(String),
}

fn fetch(gh: &Path, repo: &str) -> std::result::Result<Vec<Value>, GhFailure> {
    let spec = format!("github.com/{repo}");
    let args = [
        "pr",
        "list",
        "-R",
        &spec,
        "--state",
        "all",
        "--limit",
        "60",
        "--json",
        "number,title,state,isDraft,isCrossRepository,headRefName,url,updatedAt,reviewDecision,statusCheckRollup,author",
    ];
    let output = run_gh(gh, &args)
        .context("无法运行 GitHub CLI（gh）")
        .map_err(|e| GhFailure::Failed(format!("{e:#}")))?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let lower = stderr.to_lowercase();
        if lower.contains("gh auth login") || lower.contains("not logged in") {
            return Err(GhFailure::Unauthenticated(stderr.trim().to_owned()));
        }
        return Err(GhFailure::Failed(last_line(&output.stderr, &output.status)));
    }
    let raw: Vec<Value> = serde_json::from_slice(&output.stdout)
        .map_err(|e| GhFailure::Failed(format!("无法解析 GitHub CLI 返回的 PR 数据：{e}")))?;
    Ok(raw
        .into_iter()
        .map(|p| {
            let mut pr = json!({
                "number": p["number"],
                "title": p["title"],
                "state": p["state"],
                "draft": p["isDraft"],
                "url": p["url"],
                "branch": p["headRefName"],
                "updated_ms": p["updatedAt"].as_str().and_then(crate::text::iso_ms).unwrap_or(0),
                "review": p["reviewDecision"].as_str().filter(|s| !s.is_empty()),
                "checks": checks(&p["statusCheckRollup"]),
                "author": p["author"]["login"],
            });
            if p["isCrossRepository"].as_bool() == Some(true) {
                pr[CROSS] = json!(true);
            }
            pr
        })
        .collect())
}

fn write_cache(path: &Path, cache: &BTreeMap<String, Cache>) -> Result<()> {
    let dir = path.parent().unwrap_or(Path::new("."));
    let temp = dir.join(format!("prs-cache.json.tmp.{}", std::process::id()));
    std::fs::write(&temp, serde_json::to_vec(cache)?)?;
    if let Err(error) = std::fs::rename(&temp, path) {
        let _ = std::fs::remove_file(&temp);
        return Err(error).context("无法更新 PR 缓存");
    }
    Ok(())
}

pub fn list(db: &Path, home: &Path, roots: &[String], refresh: bool) -> Result<Value> {
    crate::gitstatus::check_roots(roots)?;
    let settings = crate::library::Library::open(db)?.settings()?;
    if settings["pr_status"].as_bool() != Some(true) {
        return Ok(json!({"gh": "off", "message": null, "repos": []}));
    }
    let gh = executable(home);
    let dir = db.parent().unwrap_or(Path::new("."));
    std::fs::create_dir_all(dir)?;
    let lock = std::fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .open(dir.join("prs-cache.lock"))?;
    fs2::FileExt::lock_exclusive(&lock)?;
    let cache_path = dir.join("prs-cache.json");
    let mut cache: BTreeMap<String, Cache> = std::fs::read(&cache_path)
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default();
    let mut repos = Vec::with_capacity(roots.len());
    for root in roots {
        let top = git(root, &["rev-parse", "--show-toplevel"]);
        let branch = top
            .as_ref()
            .and_then(|_| git(root, &["symbolic-ref", "--short", "-q", "HEAD"]));
        let repo = top
            .as_ref()
            .and_then(|_| git(root, &["remote", "get-url", "origin"]))
            .as_deref()
            .and_then(github_repo);
        repos.push(json!({"root": root, "repo": repo, "branch": branch, "error": null, "current": null, "open": [], "by_branch": {}}));
    }
    let now = crate::library::now_ms();
    let mut todo: Vec<String> = Vec::new();
    if gh.is_some() {
        for repo in repos.iter().filter_map(|r| r["repo"].as_str()) {
            if todo.iter().any(|name| name == repo) {
                continue;
            }
            if !refresh && cache.get(repo).is_some_and(|c| now - c.fetched_ms < CACHE_TTL_MS) {
                continue;
            }
            todo.push(repo.to_owned());
        }
    }
    let mut failures = HashMap::new();
    let mut state = if gh.is_some() { "ok" } else { "missing" };
    let mut message = if gh.is_none() {
        Some("没有安装 GitHub CLI（gh）".to_owned())
    } else {
        None
    };
    let mut dirty = false;
    if let Some(gh) = gh.as_ref() {
        for chunk in todo.chunks(WORKERS) {
            let mut names = Vec::with_capacity(chunk.len());
            let handles: Vec<_> = chunk
                .iter()
                .map(|repo| {
                    names.push(repo.clone());
                    let gh = gh.clone();
                    let repo = repo.clone();
                    std::thread::spawn(move || fetch(&gh, &repo))
                })
                .collect();
            for (repo, handle) in names.into_iter().zip(handles) {
                match handle
                    .join()
                    .unwrap_or_else(|_| Err(GhFailure::Failed("GitHub CLI 查询线程异常结束".to_owned())))
                {
                    Ok(prs) => {
                        cache.insert(
                            repo,
                            Cache {
                                fetched_ms: crate::library::now_ms(),
                                prs,
                            },
                        );
                        dirty = true;
                    }
                    Err(GhFailure::Unauthenticated(error)) => {
                        if state != "unauthenticated" {
                            state = "unauthenticated";
                            message =
                                Some("GitHub CLI 未登录：在终端运行 gh auth login".to_owned());
                        }
                        failures.insert(repo, error);
                    }
                    Err(GhFailure::Failed(error)) => {
                        if state != "unauthenticated" {
                            state = "error";
                            message = Some(error.clone());
                        }
                        failures.insert(repo, error);
                    }
                }
            }
        }
    }
    if dirty {
        write_cache(&cache_path, &cache)?;
    }
    for row in &mut repos {
        let Some(repo) = row["repo"].as_str().map(str::to_owned) else {
            continue;
        };
        row["error"] = json!(failures.get(&repo));
        let Some(cached) = cache.get(&repo) else {
            continue;
        };
        let mut sorted: Vec<_> = cached.prs.iter().collect();
        sorted.sort_by_key(|p| std::cmp::Reverse(p["updated_ms"].as_i64().unwrap_or(0)));
        row["open"] = json!(sorted
            .iter()
            .filter(|p| p["state"] == "OPEN")
            .take(10)
            .map(|p| public(p))
            .collect::<Vec<_>>());
        let mut by = serde_json::Map::new();
        for p in sorted {
            if p[CROSS].as_bool() == Some(true) {
                continue;
            }
            if let Some(branch) = p["branch"].as_str() {
                let replace = by
                    .get(branch)
                    .is_none_or(|old: &Value| old["state"] != "OPEN" && p["state"] == "OPEN");
                if replace {
                    by.insert(branch.to_owned(), public(p));
                }
            }
        }
        row["current"] = row["branch"]
            .as_str()
            .and_then(|b| by.get(b))
            .cloned()
            .unwrap_or(Value::Null);
        row["by_branch"] = Value::Object(by);
    }
    Ok(json!({"gh": state, "message": message, "repos": repos}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolver_uses_only_absolute_executable_candidates() {
        let dir = tempfile::tempdir().unwrap();
        let name = if cfg!(windows) { "gh.exe" } else { "gh" };
        let file = dir.path().join(name);
        std::fs::write(&file, "test").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        assert_eq!(
            resolve(&[PathBuf::from("relative"), dir.path().to_owned()], name),
            Some(file)
        );
    }
}
