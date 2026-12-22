//! Junk folders: shape rules, safety checks, content token, and the one guarded
//! way to move a folder to the system recycle bin.

use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

const MAX_ENTRIES: usize = 2000;
// 200 MB decimal; a little stricter than MiB covers either reading of the limit.
const MAX_BYTES: u64 = 200_000_000;

/// Classify a folder by its shape. Missing folders are handled before this.
pub fn kind(root: &Path, home: &Path) -> Option<&'static str> {
    if let Some(name) = root.file_name() {
        let name = name.to_string_lossy().to_lowercase();
        if name == "tmp"
            || name == "temp"
            || ["tmp-", "tmp_", "temp-", "temp_"]
                .iter()
                .any(|prefix| name.starts_with(prefix))
            || ["-smoke", "_smoke", "-scratch", "_scratch"]
                .iter()
                .any(|suffix| name.ends_with(suffix))
            || name.contains("quarantine")
        {
            return Some("name");
        }
    }
    if is_codex_scratch(root, home) {
        return Some("scratch");
    }
    // An unreadable folder is not empty.
    if let Ok(mut entries) = std::fs::read_dir(root) {
        if entries.next().is_none() {
            return Some("empty");
        }
    }
    None
}

fn is_codex_scratch(root: &Path, home: &Path) -> bool {
    let Some(date) = root.parent() else {
        return false;
    };
    let Some(date_name) = date.file_name().and_then(|name| name.to_str()) else {
        return false;
    };
    if !is_date(date_name) {
        return false;
    }
    let Some(codex) = date.parent() else {
        return false;
    };
    same_path(codex, &home.join("Documents").join("Codex"))
}

fn is_date(name: &str) -> bool {
    let bytes = name.as_bytes();
    if bytes.len() != 10 || bytes[4] != b'-' || bytes[7] != b'-' {
        return false;
    }
    if !bytes
        .iter()
        .enumerate()
        .all(|(i, byte)| i == 4 || i == 7 || byte.is_ascii_digit())
    {
        return false;
    }
    let month: u32 = name[5..7].parse().unwrap_or(0);
    let day: u32 = name[8..10].parse().unwrap_or(0);
    (1..=12).contains(&month) && (1..=31).contains(&day)
}

fn same_path(left: &Path, right: &Path) -> bool {
    let left = crate::library::resolved(&left.to_string_lossy());
    let right = crate::library::resolved(&right.to_string_lossy());
    crate::relocate::inside(&left, &right) && crate::relocate::inside(&right, &left)
}

fn is_reparse(meta: &std::fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        meta.file_attributes() & 0x400 != 0
    }
    #[cfg(not(windows))]
    {
        meta.file_type().is_symlink()
    }
}

struct Checked {
    root: String,
    kind: Option<&'static str>,
    files: usize,
    bytes: u64,
    token: String,
    blocked: Option<String>,
}

/// Check a discovered group's folder and summarize what recycling would remove.
pub fn check(db_path: &Path, home: &Path, root: &str) -> Result<Value> {
    let checked = inspect(db_path, home, root)?;
    Ok(json!({
        "root": checked.root,
        "kind": checked.kind,
        "files": checked.files,
        "bytes": checked.bytes,
        "token": checked.token,
        "blocked_reason": checked.blocked,
    }))
}

/// Repeat the whole check, require the confirmed token, then recycle the folder.
pub fn delete(db_path: &Path, home: &Path, root: &str, token: &str) -> Result<Value> {
    let checked = inspect(db_path, home, root)?;
    if let Some(reason) = checked.blocked {
        bail!("{reason}");
    }
    ensure!(checked.token == token, "目录内容已变化，请重新确认。");
    recycle(Path::new(&checked.root))?;
    ensure!(
        std::fs::symlink_metadata(&checked.root).is_err(),
        "目录仍在原位置，没有移到回收站：{}",
        checked.root
    );
    Ok(json!({"ok": true}))
}

fn inspect(db_path: &Path, home: &Path, root: &str) -> Result<Checked> {
    let root_key = crate::text::index_path(root);
    let home_text = home.to_string_lossy().into_owned();
    let mut out = Checked {
        root: root_key.clone(),
        kind: None,
        files: 0,
        bytes: 0,
        token: String::new(),
        blocked: None,
    };
    // Only a root that the discovered snapshot already lists may be handled.
    let discovered = crate::sessions::snapshot(db_path, &home_text, "discovered", 0, 0, None)?;
    let groups: Vec<(String, bool)> = discovered["projects"]
        .as_array()
        .map(|groups| {
            groups
                .iter()
                .filter_map(|group| {
                    let root = group["root"].as_str()?;
                    Some((
                        crate::text::index_path(root),
                        group["missing"].as_bool().unwrap_or(false),
                    ))
                })
                .collect()
        })
        .unwrap_or_default();
    if !groups.iter().any(|(listed, _)| listed == &root_key) {
        out.blocked = Some("这个目录不在项目列表里".into());
        return Ok(out);
    }
    let path = Path::new(&root_key);
    if !path.is_dir() {
        out.blocked = Some("这个目录已不存在".into());
        return Ok(out);
    }
    let Some(kind) = kind(path, home) else {
        out.blocked = Some("这个目录不符合可清理的规则".into());
        return Ok(out);
    };
    out.kind = Some(kind);
    let meta = match std::fs::symlink_metadata(path) {
        Ok(meta) => meta,
        Err(_) => {
            out.blocked = Some("这个目录已不存在".into());
            return Ok(out);
        }
    };
    if is_reparse(&meta) {
        out.blocked = Some("这个目录是链接，不能移到回收站".into());
        return Ok(out);
    }
    let root_resolved = crate::library::resolved(&root_key);
    let home_resolved = crate::library::resolved(&home_text);
    if is_root_path(&root_resolved) || crate::relocate::inside(&home_resolved, &root_resolved) {
        out.blocked = Some("这是主目录、主目录的上级或磁盘根目录，不能移到回收站".into());
        return Ok(out);
    }
    let library = crate::library::Library::open(db_path)?;
    let mut protected = false;
    for project in library.projects()? {
        for folder in &project.folders {
            let resolved = crate::library::resolved(folder);
            if crate::relocate::inside(&resolved, &root_resolved)
                || crate::relocate::inside(Path::new(folder), path)
            {
                protected = true;
                break;
            }
        }
        if protected {
            break;
        }
    }
    if !protected {
        let mut roots: Vec<String> = Vec::new();
        {
            let index = crate::db::open_readonly(db_path)?;
            let mut stmt = index.prepare(
                "SELECT DISTINCT project_root,worktree_root FROM sessions WHERE project_root<>'' OR worktree_root<>''",
            )?;
            let mut rows = stmt.query([])?;
            while let Some(row) = rows.next()? {
                for column in 0..2 {
                    if let Some(root) = row.get::<_, Option<String>>(column)? {
                        if !root.is_empty() {
                            roots.push(root);
                        }
                    }
                }
            }
        }
        roots.extend(library.hidden_roots()?);
        for rule in library.ignored_sources()?.as_array().into_iter().flatten() {
            if let Some(path) = rule["path"].as_str() {
                roots.push(path.to_owned());
            }
        }
        for other in roots {
            let other_key = crate::text::index_path(&other);
            if other_key.is_empty() || other_key == root_key {
                continue;
            }
            let other_path = Path::new(&other_key);
            match classify_other_root(std::fs::metadata(other_path)) {
                OtherRootCheck::Skip => continue,
                // A root that cannot be evaluated must refuse, not look absent.
                OtherRootCheck::Unreadable(error) => {
                    out.blocked = Some(format!("无法检查另一个项目目录：{other_key}（{error}）"));
                    return Ok(out);
                }
                OtherRootCheck::Directory => {}
            }
            let other_resolved = crate::library::resolved(&other_key);
            let inside_root = crate::relocate::inside(&other_resolved, &root_resolved)
                || crate::relocate::inside(other_path, path);
            if !inside_root || same_path(other_path, path) {
                // The folder itself is not another root; neither is a root outside it.
                continue;
            }
            protected = true;
            break;
        }
    }
    if protected {
        out.blocked = Some("这个目录是项目目录或包含其他项目，不能移到回收站".into());
        return Ok(out);
    }
    #[cfg(windows)]
    if root_key.encode_utf16().count() >= 260 {
        out.blocked = Some("路径太长，不能移到 Windows 回收站".into());
        return Ok(out);
    }
    if !path.is_absolute() {
        out.blocked = Some("这个目录不是绝对路径，不能移到回收站".into());
        return Ok(out);
    }
    match walk(path) {
        Ok(walked) => {
            out.files = walked.files;
            out.bytes = walked.bytes;
            out.token = walked.token;
        }
        Err(WalkBlock::Git) => out.blocked = Some("目录里有 .git，不能移到回收站".into()),
        Err(WalkBlock::TooMany) => out.blocked = Some("内容超过 2000 项，不能移到回收站".into()),
        Err(WalkBlock::TooBig) => out.blocked = Some("内容超过 200 MB，不能移到回收站".into()),
        Err(WalkBlock::Unreadable(path)) => {
            out.blocked = Some(format!("无法读取目录内容：{path}"));
        }
    }
    Ok(out)
}

fn is_root_path(path: &Path) -> bool {
    path.parent().is_none() || path.file_name().is_none()
}

enum OtherRootCheck {
    Directory,
    Skip,
    Unreadable(String),
}

/// A missing or non-directory root is not another folder; any other metadata failure refuses.
fn classify_other_root(result: std::io::Result<std::fs::Metadata>) -> OtherRootCheck {
    match result {
        Ok(meta) if meta.is_dir() => OtherRootCheck::Directory,
        Ok(_) => OtherRootCheck::Skip,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => OtherRootCheck::Skip,
        Err(error) => OtherRootCheck::Unreadable(error.to_string()),
    }
}

struct Walked {
    files: usize,
    bytes: u64,
    token: String,
}

enum WalkBlock {
    Git,
    TooMany,
    TooBig,
    Unreadable(String),
}

fn walk(root: &Path) -> std::result::Result<Walked, WalkBlock> {
    let mut entries: Vec<(String, u64, u128)> = Vec::new();
    let mut files = 0usize;
    let mut bytes = 0u64;
    // An explicit folder list keeps very deep trees off the call stack.
    let mut pending: Vec<(PathBuf, String)> = vec![(root.to_path_buf(), String::new())];
    while let Some((dir, rel)) = pending.pop() {
        let unreadable =
            || WalkBlock::Unreadable(if rel.is_empty() { ".".into() } else { rel.clone() });
        let listing = std::fs::read_dir(&dir).map_err(|_| unreadable())?;
        for entry in listing {
            let entry = entry.map_err(|_| unreadable())?;
            let name = entry.file_name();
            if name
                .to_str()
                .is_some_and(|name| name.eq_ignore_ascii_case(".git"))
            {
                return Err(WalkBlock::Git);
            }
            let child_rel = if rel.is_empty() {
                name.to_string_lossy().into_owned()
            } else {
                format!("{rel}/{}", name.to_string_lossy())
            };
            let meta = std::fs::symlink_metadata(entry.path())
                .map_err(|_| WalkBlock::Unreadable(child_rel.clone()))?;
            let modified = meta
                .modified()
                .map_err(|_| WalkBlock::Unreadable(child_rel.clone()))?;
            let nanos = modified
                .duration_since(UNIX_EPOCH)
                .map(|elapsed| elapsed.as_nanos())
                .unwrap_or(0);
            entries.push((child_rel.clone(), meta.len(), nanos));
            if entries.len() > MAX_ENTRIES {
                return Err(WalkBlock::TooMany);
            }
            if !is_reparse(&meta) && meta.is_dir() {
                pending.push((entry.path(), child_rel));
                continue;
            }
            files += 1;
            bytes = bytes.saturating_add(meta.len());
            if bytes > MAX_BYTES {
                return Err(WalkBlock::TooBig);
            }
        }
    }
    entries.sort_by(|left, right| left.0.as_bytes().cmp(right.0.as_bytes()));
    let mut hasher = Sha256::new();
    for (path, len, modified) in &entries {
        hasher.update((path.len() as u64).to_le_bytes());
        hasher.update(path.as_bytes());
        hasher.update(len.to_le_bytes());
        hasher.update(modified.to_le_bytes());
    }
    Ok(Walked {
        files,
        bytes,
        token: format!("{:x}", hasher.finalize()),
    })
}

fn recycle(path: &Path) -> Result<()> {
    if let Some(dir) = std::env::var_os("TERN_PROJECTS_TRASH") {
        if !dir.is_empty() {
            let trash = PathBuf::from(dir);
            std::fs::create_dir_all(&trash)
                .with_context(|| format!("无法创建回收站目录：{}", trash.display()))?;
            ensure!(trash.is_dir(), "回收站路径不是目录：{}", trash.display());
            let name = path.file_name().context("目录没有名字")?;
            let mut destination = trash.join(name);
            let mut suffix = 1u32;
            while std::fs::symlink_metadata(&destination).is_ok() {
                let mut alternative = name.to_os_string();
                alternative.push(format!("-{suffix}"));
                destination = trash.join(alternative);
                suffix += 1;
            }
            std::fs::rename(path, &destination)
                .with_context(|| format!("无法移到回收站：{}", path.display()))?;
            return Ok(());
        }
    }
    #[cfg(windows)]
    {
        windows_recycle(path)?;
    }
    #[cfg(target_os = "macos")]
    {
        macos_recycle(path)?;
    }
    #[cfg(target_os = "linux")]
    {
        linux_recycle(path)?;
    }
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    {
        bail!("此系统没有可用的回收站");
    }
    Ok(())
}

#[cfg(any(target_os = "macos", target_os = "linux"))]
const LIMIT: std::time::Duration = std::time::Duration::from_secs(60);

#[cfg(windows)]
mod win {
    use std::ffi::c_void;

    pub const FO_DELETE: u32 = 3;
    pub const FOF_ALLOWUNDO: u16 = 0x0040;
    pub const FOF_NOCONFIRMATION: u16 = 0x0010;
    pub const FOF_SILENT: u16 = 0x0004;
    pub const FOF_NOERRORUI: u16 = 0x0400;
    pub const FOF_WANTNUKEWARNING: u16 = 0x4000;
    // Deliberately beyond the brief's flags: without it SHFileOperationW moves connected files (e.g. temp.htm beside temp_files) too.
    pub const FOF_NO_CONNECTED_ELEMENTS: u16 = 0x2000;
    pub const FOF_FLAGS: u16 = FOF_ALLOWUNDO
        | FOF_NOCONFIRMATION
        | FOF_SILENT
        | FOF_NOERRORUI
        | FOF_WANTNUKEWARNING
        | FOF_NO_CONNECTED_ELEMENTS;

    #[cfg_attr(target_arch = "x86", repr(C, packed))]
    #[cfg_attr(not(target_arch = "x86"), repr(C))]
    pub struct ShFileOpStructW {
        pub hwnd: *mut c_void,
        pub w_func: u32,
        pub p_from: *const u16,
        pub p_to: *const u16,
        pub f_flags: u16,
        pub f_any_operations_aborted: i32,
        pub h_name_mappings: *mut c_void,
        pub lpsz_progress_title: *const u16,
    }

    #[link(name = "kernel32")]
    extern "system" {
        pub fn GetDriveTypeW(root: *const u16) -> u32;
    }

    #[link(name = "shell32")]
    extern "system" {
        pub fn SHFileOperationW(op: *mut ShFileOpStructW) -> i32;
    }
}

#[cfg(windows)]
fn windows_recycle(path: &Path) -> Result<()> {
    use std::os::windows::ffi::OsStrExt;
    let root = path.ancestors().last().context("无法确定磁盘根目录")?;
    let mut root_wide: Vec<u16> = root.as_os_str().encode_wide().collect();
    root_wide.push(0);
    let drive = unsafe { win::GetDriveTypeW(root_wide.as_ptr()) };
    ensure!(drive == 3, "这个目录不在固定磁盘上，不能移到回收站");
    let mut from: Vec<u16> = path.as_os_str().encode_wide().collect();
    from.extend([0, 0]);
    let mut op = win::ShFileOpStructW {
        hwnd: std::ptr::null_mut(),
        w_func: win::FO_DELETE,
        p_from: from.as_ptr(),
        p_to: std::ptr::null(),
        f_flags: win::FOF_FLAGS,
        f_any_operations_aborted: 0,
        h_name_mappings: std::ptr::null_mut(),
        lpsz_progress_title: std::ptr::null(),
    };
    let result = unsafe { win::SHFileOperationW(&mut op) };
    ensure!(result == 0, "移到回收站失败（错误码 {result}）");
    ensure!(op.f_any_operations_aborted == 0, "移到回收站被中止");
    Ok(())
}

#[cfg(target_os = "macos")]
fn macos_recycle(path: &Path) -> Result<()> {
    let osascript = Path::new("/usr/bin/osascript");
    let script = "on run argv\ntell application \"Finder\" to delete POSIX file (item 1 of argv)\nend run";
    let path_text = path.to_string_lossy().into_owned();
    let args = ["-e", script, path_text.as_str()];
    let output =
        crate::gitstatus::run_command(crate::gitstatus::command(osascript, &args), osascript, LIMIT)?;
    ensure!(
        output.status.success(),
        "Finder 无法移到回收站：{}",
        last_line(&output.stderr, &output.status)
    );
    Ok(())
}

#[cfg(target_os = "linux")]
fn linux_recycle(path: &Path) -> Result<()> {
    let gio = Path::new("gio");
    let path_text = path.to_string_lossy().into_owned();
    let args = ["trash", "--", path_text.as_str()];
    let output =
        crate::gitstatus::run_command(crate::gitstatus::command(gio, &args), gio, LIMIT)?;
    ensure!(
        output.status.success(),
        "gio 无法移到回收站：{}",
        last_line(&output.stderr, &output.status)
    );
    Ok(())
}

#[cfg(any(target_os = "macos", target_os = "linux"))]
fn last_line(stderr: &[u8], status: &std::process::ExitStatus) -> String {
    String::from_utf8_lossy(stderr)
        .lines()
        .rev()
        .find(|line| !line.trim().is_empty())
        .map(|line| line.trim().to_owned())
        .unwrap_or_else(|| status.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn drive_root_is_a_root_path() {
        #[cfg(windows)]
        let root = Path::new("C:\\");
        #[cfg(not(windows))]
        let root = Path::new("/");
        assert!(is_root_path(root), "{} should be a root", root.display());
        assert!(
            !is_root_path(&root.join("folder")),
            "a folder below the root is not a root"
        );
    }

    #[cfg(windows)]
    #[test]
    fn recycle_flags_avoid_connected_elements() {
        assert_ne!(win::FOF_FLAGS & win::FOF_ALLOWUNDO, 0);
        assert_ne!(win::FOF_FLAGS & win::FOF_NOCONFIRMATION, 0);
        assert_ne!(win::FOF_FLAGS & win::FOF_SILENT, 0);
        assert_ne!(win::FOF_FLAGS & win::FOF_NOERRORUI, 0);
        assert_ne!(win::FOF_FLAGS & win::FOF_WANTNUKEWARNING, 0);
        assert_ne!(win::FOF_FLAGS & win::FOF_NO_CONNECTED_ELEMENTS, 0);
    }

    #[test]
    fn other_root_metadata_failures_other_than_not_found_refuse() {
        assert!(matches!(
            classify_other_root(Err(std::io::Error::from(
                std::io::ErrorKind::NotFound
            ))),
            OtherRootCheck::Skip
        ));
        assert!(matches!(
            classify_other_root(Err(std::io::Error::from(
                std::io::ErrorKind::PermissionDenied
            ))),
            OtherRootCheck::Unreadable(_)
        ));
        let exe = std::env::current_exe().unwrap();
        let exe_meta = std::fs::metadata(&exe).unwrap();
        assert!(matches!(
            classify_other_root(Ok(exe_meta)),
            OtherRootCheck::Skip
        ));
        let dir = std::fs::metadata(exe.parent().unwrap()).unwrap();
        assert!(matches!(
            classify_other_root(Ok(dir)),
            OtherRootCheck::Directory
        ));
    }
}
