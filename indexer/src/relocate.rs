use crate::library;
use crate::text;
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::Duration;

const LIMIT: Duration = Duration::from_secs(60);

/// Relink a moved folder: OMP moves its session files to the new location and
/// one library transaction points projects, pins and hidden roots there.
pub fn execute(db_path: &Path, home: &Path, from: &str, to: &str) -> Result<Value> {
    let from_path = library::expand(from, "", home).context("原目录")?;
    let to_path = library::expand(to, "", home).context("新位置")?;
    let from_key = text::index_path(&from_path.to_string_lossy());
    let to_key = text::index_path(&to_path.to_string_lossy());
    let to_dir = library::readable_dir(&to_path)
        .with_context(|| format!("新位置不是可读的目录：{to_key}"))?;
    ensure!(
        !inside(&to_dir, &library::resolved(&from_key)),
        "新位置不能在原目录里面：{to_key}"
    );
    match std::fs::symlink_metadata(&from_path) {
        Ok(_) => bail!("原目录仍然存在，无法重新关联：{from_key}"),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => bail!("无法检查原目录是否存在：{from_key}（{error}）"),
    }

    // A broken library must fail before OMP moves any session files.
    let mut lib = library::Library::open(db_path)?;
    let transcripts = omp_transcripts(db_path, &from_key)?;
    let omp = crate::harnesses::discover(home, "omp")?
        .context("OMP CLI 未安装：安装 OMP 后再重新关联目录")?;
    let help = omp
        .verify_subcommand(&["mv"])
        .context("当前 OMP 不支持 mv：更新 OMP 后再重新关联目录")?;
    ensure!(
        crate::harnesses::help_has_flag(&help, "--virtual"),
        "当前 OMP 的 mv 不支持 --virtual：更新 OMP 后再重新关联目录"
    );
    let output = run_omp(home, &omp.path, &["mv", "--virtual", &from_key, &to_key])?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let last = stderr
            .lines()
            .rev()
            .find(|line| !line.trim().is_empty())
            .map(str::trim);
        match last {
            Some(line) => bail!("OMP 无法重新关联目录：{line}"),
            None => bail!("OMP 无法重新关联目录（{}）", output.status),
        }
    }
    // `omp mv --virtual` exits 0 even when it finds no chat to move, so look at the files.
    let left = transcripts.iter().filter(|path| path.exists()).count();
    ensure!(
        transcripts.is_empty() || left < transcripts.len(),
        "OMP 没有移动这个目录的会话，项目库没有改动"
    );
    lib.relocate(&from_key, &to_key)?;
    Ok(json!({"ok": true, "left": left}))
}

/// Run an OMP command on `home`'s own store, whatever store this process would use.
pub(crate) fn run_omp(home: &Path, omp: &Path, args: &[&str]) -> Result<std::process::Output> {
    crate::gitstatus::run_command(omp_command(home, omp, args), omp, LIMIT)
}

pub(crate) fn omp_command(home: &Path, omp: &Path, args: &[&str]) -> std::process::Command {
    let mut command = crate::gitstatus::command(omp, args);
    command
        .env("HOME", home)
        .env("USERPROFILE", home)
        .env("PI_CODING_AGENT_DIR", home.join(".omp/agent"));
    if home.is_dir() {
        command.current_dir(home);
    }
    command
}

/// Transcripts of the OMP chats indexed under `root`; subagents travel with their chat.
fn omp_transcripts(db_path: &Path, root: &str) -> Result<Vec<PathBuf>> {
    let index = crate::db::open_readonly(db_path)?;
    let mut stmt = index.prepare(
        "SELECT DISTINCT source FROM sessions WHERE agent='omp' AND parent IS NULL AND project_root=?",
    )?;
    let sources = stmt
        .query_map([root], |row| row.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(sources
        .iter()
        .map(|source| PathBuf::from(source.strip_prefix("omp:").unwrap_or(source)))
        .collect())
}

pub(crate) fn inside(path: &Path, dir: &Path) -> bool {
    #[cfg(windows)]
    {
        let lower = |p: &Path| PathBuf::from(p.to_string_lossy().to_lowercase());
        lower(path).starts_with(lower(dir))
    }
    #[cfg(not(windows))]
    {
        path.starts_with(dir)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn destination_inside_source_is_refused() {
        assert!(inside(Path::new("/a/b/c"), Path::new("/a/b")));
        assert!(!inside(Path::new("/a/bc"), Path::new("/a/b")));
        assert!(!inside(Path::new("/a/b"), Path::new("/a/b/c")));
    }
}
