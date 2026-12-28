use crate::model::Assignment;
use crate::text::plain_path;
use anyhow::{bail, Context, Result};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::path::{Component, Path, PathBuf};

#[derive(Debug, Deserialize)]
#[serde(tag = "op", rename_all = "kebab-case", deny_unknown_fields)]
pub enum Request {
    Snapshot {
        view: String,
        per: i64,
        recent: i64,
        /// Scopes `recent` like Search's Worktree scope; absent keeps the global list.
        #[serde(default)]
        recent_cwd: Option<String>,
    },
    ProjectSave {
        id: Option<String>,
        name: String,
        icon: String,
        folders: Vec<String>,
        #[serde(default)]
        cwd: String,
        default_harness: Option<Value>,
        default_model: Option<String>,
    },
    ProjectRemove {
        id: String,
    },
    ChatUpdate {
        uid: String,
        pinned: Option<bool>,
        archived: Option<bool>,
        assignment: Option<Assignment>,
        title: Option<String>,
    },
    /// One change to 1–200 chats, applied to all of them or to none.
    ChatsUpdate {
        uids: Vec<String>,
        archived: Option<bool>,
        assignment: Option<Assignment>,
        unread: Option<bool>,
        #[serde(default)]
        snooze_until_ms: Patch<Option<i64>>,
    },
    /// Lists one hidden folder again.
    RootUnhide {
        root: String,
    },
    Archived {
        limit: i64,
        offset: i64,
    },
    SettingsUpdate {
        #[serde(default)]
        default_harness: Patch<Value>,
        icon_style: Option<String>,
        #[serde(default)]
        pr_status: Option<bool>,
        #[serde(default)]
        project_sort: Option<String>,
    },
    RootHide {
        root: String,
    },
    RootsUnhide,
    /// `key` is the panel's row identity: `project:<id>` or `discovered:<root>`.
    ProjectPin {
        key: String,
        pinned: bool,
    },
    /// One section's rows in the order they were dragged into. Empty `keys` clears the manual order.
    ProjectOrder {
        keys: Vec<String>,
        pinned: bool,
    },
    Folders {
        path: String,
        cwd: String,
        offset: i64,
        limit: i64,
    },
    FolderPick {
        path: String,
        cwd: String,
    },
    Harnesses,
    LaunchPlan {
        harness: String,
        project_id: Option<String>,
        cwd: Option<String>,
    },
    DeletePreview {
        uid: String,
    },
    Delete {
        uid: String,
        expected_source: String,
        expected_version: String,
    },
    SourceIgnore {
        path: String,
        #[serde(default)]
        cwd: String,
    },
    SourceUnignore {
        path: String,
    },
    SourceIgnores,
    Transcript {
        uid: String,
    },
    Workspaces {
        request: crate::workspaces::Request,
    },
    /// Read-only Git status for project roots; one to 200 absolute paths.
    GitStatus {
        roots: Vec<String>,
    },
    /// Pull request status for project roots, cached per repository.
    Prs {
        roots: Vec<String>,
        #[serde(default)]
        refresh: bool,
    },
    /// Relink a moved folder through `omp mv --virtual` and rewrite library paths.
    Relocate {
        from: String,
        to: String,
    },
    /// Preview a junk folder and the token that pins its contents.
    JunkCheck {
        root: String,
    },
    /// Recycle a junk folder whose contents still match `token`.
    JunkDelete {
        root: String,
        token: String,
    },
    /// Write a commit plan for a repository's uncommitted changes with OMP's commit role; read-only.
    CommitPlan {
        root: String,
    },
    /// Make the confirmed commits while the changes still match `token`.
    CommitApply {
        root: String,
        token: String,
        commits: Vec<crate::commits::Commit>,
    },
}

// Option<Value> cannot distinguish an absent field from an explicit JSON null.
#[derive(Debug, Default)]
pub enum Patch<T> {
    #[default]
    Missing,
    Present(T),
}
impl<'de, T: Deserialize<'de>> Deserialize<'de> for Patch<T> {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        T::deserialize(d).map(Self::Present)
    }
}

#[derive(Debug, Serialize)]
pub struct Project {
    pub id: String,
    pub name: String,
    pub icon: String,
    pub folders: Vec<String>,
    pub created_ms: i64,
    pub default_harness: Option<String>,
    pub default_model: Option<String>,
}
pub struct Library {
    pub conn: Connection,
}

pub fn path(db: &Path) -> PathBuf {
    db.parent().unwrap_or(Path::new(".")).join("library.sqlite")
}
pub fn now_ms() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
        .min(i64::MAX as u128) as i64
}
pub fn id(s: &str) -> Result<i64> {
    let n = s.parse::<i64>().context("invalid project ID")?;
    anyhow::ensure!(n > 0 && n.to_string() == s, "invalid project ID");
    Ok(n)
}
impl Library {
    pub fn open(db: &Path) -> Result<Self> {
        let p = path(db);
        if let Some(parent) = p.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let _initialization = crate::db::initialization_lock(&p)?;
        let mut conn = Connection::open(&p).context("opening project library")?;
        conn.busy_timeout(std::time::Duration::from_millis(5000))?;
        conn.pragma_update(None, "foreign_keys", true)?;
        let version: i64 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        if version < 6 {
            // Recheck under the write lock before initializing or migrating.
            let tx = conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
            let version: i64 = tx.query_row("PRAGMA user_version", [], |r| r.get(0))?;
            if version == 0 {
                let tables: i64 = tx.query_row(
                    "SELECT count(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'",
                    [],
                    |r| r.get(0),
                )?;
                // The indexer creates `chat_titles` alone on first run
                // (title generation precedes any library client); treat that
                // single-table database as a valid partial bootstrap.
                let has_only_titles: bool = tables == 1 && tx.query_row(
                    "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='chat_titles'",
                    [],
                    |r| r.get::<_, i64>(0),
                )? == 1;
                anyhow::ensure!(
                    tables == 0 || has_only_titles,
                    "unsupported library schema: unversioned nonempty database"
                );
                tx.execute_batch("
                    CREATE TABLE projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,icon TEXT NOT NULL,created_ms INTEGER NOT NULL);
                    CREATE TABLE project_folders(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,position INTEGER NOT NULL,path TEXT NOT NULL,PRIMARY KEY(project_id,position),UNIQUE(project_id,path));
                    CREATE TABLE chat_state(uid TEXT PRIMARY KEY,assignment TEXT NOT NULL DEFAULT 'automatic',project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,pinned_ms INTEGER,archived_ms INTEGER);
                    CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS chat_titles(
                        uid TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        generated_ms INTEGER,
                        fail_ms INTEGER,
                        last_error TEXT
                    );
                    PRAGMA user_version=1;")?;
            } else {
                anyhow::ensure!(
                    (1..=6).contains(&version),
                    "unsupported library schema version {version}; library was not overwritten"
                );
            }
            if version < 2 {
                validate_library(&tx)?;
                tx.execute_batch(
                    "CREATE TABLE project_chats(
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        uid TEXT NOT NULL,
                        PRIMARY KEY(project_id,uid)
                    );
                    PRAGMA user_version=2;",
                )?;
            }
            if version < 3 {
                validate_library(&tx)?;
                // `path` is the exact supplied rule identity; `resolved` keeps the
                // alias target seen when the rule was added.
                tx.execute_batch(
                    "CREATE TABLE ignored_sources(path TEXT PRIMARY KEY,resolved TEXT NOT NULL);
                    PRAGMA user_version=3;",
                )?;
            }
            if version < 4 {
                validate_library(&tx)?;
                // Plugin-generated title overlays. `title` empty with `fail_ms`
                // set records a failed attempt (cooled down), never displayed.
                tx.execute_batch(
                    "CREATE TABLE IF NOT EXISTS chat_titles(
                        uid TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        generated_ms INTEGER,
                        fail_ms INTEGER,
                        last_error TEXT
                    );
                    PRAGMA user_version=4;",
                )?;
            }
            if version < 5 {
                validate_library(&tx)?;
                tx.execute_batch(
                    "ALTER TABLE chat_state ADD COLUMN title TEXT;
                    ALTER TABLE projects ADD COLUMN default_harness TEXT;
                    ALTER TABLE projects ADD COLUMN default_model TEXT;
                    PRAGMA user_version=5;",
                )?;
            }
            if version < 6 {
                validate_library(&tx)?;
                tx.execute_batch(
                    "ALTER TABLE chat_state ADD COLUMN unread_ms INTEGER;
                    ALTER TABLE chat_state ADD COLUMN snooze_until_ms INTEGER;
                    PRAGMA user_version=6;",
                )?;
            }
            validate_library(&tx)?;
            tx.commit()?;
        } else {
            anyhow::ensure!(
                version == 6,
                "unsupported library schema version {version}; library was not overwritten"
            );
            validate_library(&conn)?;
        }
        conn.pragma_update(None, "journal_mode", "WAL")?;
        let lib = Self { conn };
        lib.settings()?;
        Ok(lib)
    }
    pub fn projects(&self) -> Result<Vec<Project>> {
        let mut stmt = self
            .conn
            .prepare("SELECT id,name,icon,created_ms,default_harness,default_model FROM projects ORDER BY created_ms DESC,id")?;
        let mut projects = stmt
            .query_map([], |r| {
                Ok(Project {
                    id: r.get::<_, i64>(0)?.to_string(),
                    name: r.get(1)?,
                    icon: r.get(2)?,
                    created_ms: r.get(3)?,
                    folders: vec![],
                    default_harness: r.get(4)?,
                    default_model: r.get(5)?,
                })
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        let mut folders = self
            .conn
            .prepare("SELECT path FROM project_folders WHERE project_id=? ORDER BY position")?;
        for p in &mut projects {
            p.folders = folders
                .query_map([id(&p.id)?], |r| r.get(0))?
                .collect::<rusqlite::Result<_>>()?;
            anyhow::ensure!(
                !p.folders.is_empty(),
                "malformed library: project {} has no source folders",
                p.id
            );
        }
        Ok(projects)
    }
    pub fn project(&self, project_id: &str) -> Result<Project> {
        self.projects()?
            .into_iter()
            .find(|p| p.id == project_id)
            .context("project no longer exists")
    }
    pub fn settings(&self) -> Result<Value> {
        let get = |key: &str| -> Result<Option<Value>> {
            let raw: Option<String> = self
                .conn
                .query_row("SELECT value FROM settings WHERE key=?", [key], |r| {
                    r.get(0)
                })
                .optional()?;
            raw.map(|s| serde_json::from_str(&s).context("malformed library setting"))
                .transpose()
        };
        let default = get("default_harness")?.unwrap_or(Value::Null);
        validate_harness(&default)?;
        let style = get("icon_style")?.unwrap_or(json!("color"));
        anyhow::ensure!(
            style == "color" || style == "monochrome",
            "malformed icon_style setting"
        );
        let pins = string_list(&self.conn, "pinned_projects")?;
        let order = string_list(&self.conn, "project_order")?;
        let pr_status = get("pr_status")?.unwrap_or(json!(true));
        anyhow::ensure!(pr_status.is_boolean(), "malformed pr_status setting");
        let project_sort = get("project_sort")?.unwrap_or(json!("updated"));
        anyhow::ensure!(
            project_sort == "updated" || project_sort == "created",
            "malformed project_sort setting"
        );
        Ok(json!({"default_harness":default,"icon_style":style,"pinned_projects":pins,"project_order":order,"pr_status":pr_status,"project_sort":project_sort}))
    }
    pub fn save_project(
        &mut self,
        project_id: Option<&str>,
        name: &str,
        icon: &str,
        folders: &[String],
        cwd: &str,
        home: &Path,
        index: &Connection,
        default_harness: Option<Value>,
        default_model: Option<String>,
    ) -> Result<Value> {
        let name = name.trim();
        anyhow::ensure!(!name.is_empty(), "Name: enter a project name");
        anyhow::ensure!(
            ["folder", "code", "terminal", "puzzle", "wrench", "rocket"].contains(&icon),
            "Icon: choose a supported icon"
        );
        anyhow::ensure!(
            !folders.is_empty(),
            "Source folders: at least one source folder is required"
        );
        let harness = default_harness.unwrap_or(Value::Null);
        validate_harness(&harness)?;
        let default_harness = harness.as_str().map(str::to_owned);
        let default_model = normalize_default_model(default_model)?;
        if default_model.is_some() {
            anyhow::ensure!(default_harness.is_some(), "默认模型需要先选择默认工具");
        }
        let old = project_id.map(|i| self.project(i)).transpose()?;
        let mut paths = Vec::new();
        let mut seen = HashSet::new();
        for folder in folders {
            let expanded = expand(folder, cwd, home)?;
            // Editing must not force removal of a previously configured missing folder.
            let normalized = match readable_dir(&expanded) {
                Ok(p) => p,
                Err(e)
                    if old
                        .as_ref()
                        .is_some_and(|p| p.folders.iter().any(|s| Path::new(s) == expanded)) =>
                {
                    let _ = e;
                    lexical(&expanded)
                }
                Err(e) => return Err(e).context("Source folders"),
            };
            if seen.insert(normalized.clone()) {
                paths.push(normalized.to_string_lossy().into_owned());
            }
        }
        let tx = self
            .conn
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let project_id = if let Some(project_id) = project_id {
            let project_key = project_id;
            let project_id = id(project_key)?;
            // Re-read folders under the library write lock. Keep current chat
            // identities, not a live rule for an old path that may be reused.
            let old_folders = {
                let mut stmt = tx.prepare(
                    "SELECT path FROM project_folders WHERE project_id=? ORDER BY position",
                )?;
                let folders = stmt.query_map([project_id], |r| r.get::<_, String>(0))?
                    .collect::<rusqlite::Result<Vec<_>>>()?;
                folders
            };
            anyhow::ensure!(!old_folders.is_empty(), "project no longer exists");
            if old_folders.len() != paths.len()
                || old_folders.iter().any(|folder| !paths.contains(folder))
            {
                let mut previous = old.context("missing project before folder change")?;
                previous.folders = old_folders;
                let mut membership = Membership::new(vec![previous]);
                let mut sessions = index.prepare(
                    "SELECT s.uid,s.cwd FROM sessions s
                     LEFT JOIN library.chat_state cs ON cs.uid=s.uid
                     WHERE COALESCE(cs.assignment,'automatic')='automatic'",
                )?;
                let mut records = sessions.query([])?;
                let mut retain = tx.prepare(
                    "INSERT OR IGNORE INTO project_chats(project_id,uid) VALUES(?,?)",
                )?;
                while let Some(row) = records.next()? {
                    let uid: String = row.get(0)?;
                    let cwd: String = row.get(1)?;
                    if membership.matches(project_key, &uid, &cwd, "automatic", None)
                    {
                        retain.execute(params![project_id, uid])?;
                    }
                }
            }
            tx.execute(
                "UPDATE projects SET name=?,icon=?,default_harness=?,default_model=? WHERE id=?",
                params![name, icon, default_harness.as_deref(), default_model.as_deref(), project_id],
            )?;
            tx.execute(
                "DELETE FROM project_folders WHERE project_id=?",
                [project_id],
            )?;
            project_id
        } else {
            tx.execute(
                "INSERT INTO projects(name,icon,created_ms,default_harness,default_model) VALUES(?,?,?,?,?)",
                params![name, icon, now_ms(), default_harness.as_deref(), default_model.as_deref()],
            )?;
            tx.last_insert_rowid()
        };
        for (position, folder) in paths.iter().enumerate() {
            tx.execute(
                "INSERT INTO project_folders(project_id,position,path) VALUES(?,?,?)",
                params![project_id, position as i64, folder],
            )?;
        }
        tx.commit()?;
        Ok(json!({"project":self.project(&project_id.to_string())?}))
    }
    pub fn membership(&self) -> Result<Membership> {
        let mut membership = Membership::new(self.projects()?);
        let mut stmt = self.conn.prepare("SELECT project_id,uid FROM project_chats")?;
        let mut rows = stmt.query([])?;
        while let Some(row) = rows.next()? {
            let project_id = row.get::<_, i64>(0)?.to_string();
            membership
                .retained
                .entry(project_id)
                .or_default()
                .insert(row.get(1)?);
        }
        Ok(membership)
    }
    pub fn remove_project(&mut self, project_id: &str) -> Result<Value> {
        self.project(project_id)?;
        let tx = self.conn.transaction()?;
        let project_id = id(project_id)?;
        tx.execute(
            "UPDATE chat_state SET assignment='automatic',project_id=NULL WHERE project_id=?",
            [project_id],
        )?;
        tx.execute("DELETE FROM projects WHERE id=?", [project_id])?;
        tx.commit()?;
        Ok(json!({"ok":true}))
    }
    pub fn update_chat(
        &mut self,
        index: Option<&Connection>,
        uid: &str,
        pinned: Option<bool>,
        archived: Option<bool>,
        assignment: Option<Assignment>,
        title: Option<String>,
    ) -> Result<Value> {
        anyhow::ensure!(!uid.is_empty(), "missing chat UID");
        let title = match title {
            Some(raw) => {
                anyhow::ensure!(
                    !raw.chars().any(|c: char| c.is_control()),
                    "标题不能包含控制字符"
                );
                let trimmed = raw.trim();
                anyhow::ensure!(
                    trimmed.chars().count() <= 200,
                    "标题不能超过 200 个字符"
                );
                Some((!trimmed.is_empty()).then(|| trimmed.to_owned()))
            }
            None => None,
        };
        let assigned = self.assigned_project(&assignment)?;
        let tx = self.conn.transaction()?;
        tx.execute("INSERT OR IGNORE INTO chat_state(uid) VALUES(?)", [uid])?;
        if let Some(value) = &title {
            tx.execute(
                "UPDATE chat_state SET title=? WHERE uid=?",
                params![value.as_deref(), uid],
            )?;
        }
        update_chat_flags(&tx, uid, archived, assignment.as_ref(), assigned)?;
        if let Some(pinned) = pinned {
            tx.execute("UPDATE chat_state SET pinned_ms=CASE WHEN ? THEN COALESCE(pinned_ms,?) ELSE NULL END WHERE uid=?", params![pinned,now_ms(),uid])?;
        }
        tx.commit()?;
        if let Some(value) = &title {
            if let Some(index) = index {
                update_search_title(index, &self.conn, uid, value.as_deref())?;
            }
        }
        Ok(json!({"ok":true}))
    }
    fn assigned_project(&self, assignment: &Option<Assignment>) -> Result<Option<i64>> {
        match assignment {
            Some(a) => match a.mode.as_str() {
                "project" => Ok(Some(id(&self
                    .project(
                        a.project_id
                            .as_deref()
                            .context("assignment requires project_id")?,
                    )?
                    .id)?)),
                "automatic" | "none" => {
                    anyhow::ensure!(
                        a.project_id.is_none(),
                        "only project assignments accept project_id"
                    );
                    Ok(None)
                }
                _ => bail!("invalid assignment mode"),
            },
            None => Ok(None),
        }
    }
    pub fn update_chats(
        &mut self,
        uids: &[String],
        archived: Option<bool>,
        assignment: Option<Assignment>,
        unread: Option<bool>,
        snooze: Patch<Option<i64>>,
    ) -> Result<Value> {
        anyhow::ensure!((1..=200).contains(&uids.len()), "uids must contain 1–200 chats");
        anyhow::ensure!(uids.iter().all(|u| !u.is_empty()), "missing chat UID");
        if let Patch::Present(Some(t)) = &snooze {
            anyhow::ensure!(*t > now_ms(), "提醒时间已经过去");
        }
        let assigned = self.assigned_project(&assignment)?;
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        for uid in uids {
            tx.execute("INSERT OR IGNORE INTO chat_state(uid) VALUES(?)", [uid])?;
            update_chat_flags(&tx, uid, archived, assignment.as_ref(), assigned)?;
            if let Some(unread) = unread {
                tx.execute(
                    "UPDATE chat_state SET unread_ms=CASE WHEN ? THEN COALESCE(unread_ms,?) ELSE NULL END WHERE uid=?",
                    params![unread, now_ms(), uid],
                )?;
            }
            if let Patch::Present(time) = &snooze {
                tx.execute(
                    "UPDATE chat_state SET snooze_until_ms=? WHERE uid=?",
                    params![time, uid],
                )?;
                if time.is_some() {
                    tx.execute(
                        "UPDATE chat_state SET unread_ms=NULL WHERE uid=?",
                        [uid],
                    )?;
                }
            }
        }
        tx.commit()?;
        Ok(json!({"ok":true}))
    }
    pub fn update_settings(
        &mut self,
        default: Patch<Value>,
        style: Option<String>,
        pr_status: Option<bool>,
        project_sort: Option<String>,
    ) -> Result<Value> {
        if let Patch::Present(v) = &default {
            validate_harness(v)?;
        }
        if let Some(style) = &style {
            anyhow::ensure!(
                style == "color" || style == "monochrome",
                "invalid icon style"
            );
        }
        if let Some(sort) = &project_sort {
            anyhow::ensure!(
                sort == "updated" || sort == "created",
                "invalid project sort"
            );
        }
        let tx = self.conn.transaction()?;
        if let Patch::Present(v) = default {
            tx.execute("INSERT INTO settings(key,value) VALUES('default_harness',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [v.to_string()])?;
        }
        if let Some(style) = style {
            tx.execute("INSERT INTO settings(key,value) VALUES('icon_style',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [json!(style).to_string()])?;
        }
        if let Some(flag) = pr_status {
            tx.execute("INSERT INTO settings(key,value) VALUES('pr_status',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [json!(flag).to_string()])?;
        }
        if let Some(sort) = project_sort {
            tx.execute("INSERT INTO settings(key,value) VALUES('project_sort',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [json!(sort).to_string()])?;
        }
        tx.commit()?;
        Ok(json!({"settings":self.settings()?}))
    }
    /// Discovered folders the user removed from the workspace list.
    pub fn hidden_roots(&self) -> Result<HashSet<String>> {
        Ok(string_list(&self.conn, "hidden_roots")?.into_iter().collect())
    }
    pub fn hide_root(&mut self, root: &str) -> Result<Value> {
        anyhow::ensure!(!root.trim().is_empty(), "missing folder");
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut list = string_list(&tx, "hidden_roots")?;
        if !list.iter().any(|r| r == root) {
            list.push(root.to_string());
        }
        save_string_list(&tx, "hidden_roots", &list)?;
        tx.commit()?;
        Ok(json!({"hidden": list.len()}))
    }
    pub fn unhide_root(&mut self, root: &str) -> Result<Value> {
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut list = string_list(&tx, "hidden_roots")?;
        list.retain(|r| r != root);
        save_string_list(&tx, "hidden_roots", &list)?;
        tx.commit()?;
        Ok(json!({"hidden": list.len()}))
    }
    pub fn unhide_roots(&mut self) -> Result<Value> {
        self.conn.execute("DELETE FROM settings WHERE key='hidden_roots'", [])?;
        Ok(json!({"hidden": 0}))
    }
    /// Pins a project row to the top of the list, the newest pin first.
    pub fn pin_project(&mut self, key: &str, pinned: bool) -> Result<Value> {
        anyhow::ensure!(is_project_key(key), "invalid project key");
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut list = string_list(&tx, "pinned_projects")?;
        list.retain(|k| k != key);
        if pinned {
            list.insert(0, key.to_string());
        }
        save_string_list(&tx, "pinned_projects", &list)?;
        tx.commit()?;
        Ok(json!({"settings":self.settings()?}))
    }
    /// Saves a manual row order. Saved keys the panel did not list (hidden, ignored or missing
    /// folders) keep their slots. Pinned rows reorder `pinned_projects` itself, which this never
    /// adds to: a stale panel cannot bring back a removed pin.
    pub fn order_projects(&mut self, keys: &[String], pinned: bool) -> Result<Value> {
        anyhow::ensure!(keys.iter().all(|k| is_project_key(k)), "invalid project key");
        let setting = if pinned { "pinned_projects" } else { "project_order" };
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let saved = string_list(&tx, setting)?;
        let mut listed = HashSet::new();
        let moved: Vec<&String> = keys
            .iter()
            .filter(|k| (!pinned || saved.contains(k)) && listed.insert(*k))
            .collect();
        let mut next = moved.into_iter();
        let mut list: Vec<String> = Vec::with_capacity(saved.len() + keys.len());
        if pinned || !keys.is_empty() {
            for key in &saved {
                let slot = if listed.contains(key) { next.next() } else { Some(key) };
                list.extend(slot.cloned());
            }
            list.extend(next.cloned());
        }
        save_string_list(&tx, setting, &list)?;
        tx.commit()?;
        Ok(json!({"settings":self.settings()?}))
    }

    /// Rewrites a moved folder's library references: project folders (skipped
    /// when the project already lists the new path), pins, manual order and hidden roots.
    pub fn relocate(&mut self, from: &str, to: &str) -> Result<Value> {
        let from = crate::text::index_path(from);
        let to = crate::text::index_path(to);
        let tx = self
            .conn
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let rows: Vec<(i64, i64, String)> = {
            let mut stmt = tx.prepare(
                "SELECT project_id,position,path FROM project_folders ORDER BY project_id,position",
            )?;
            let rows = stmt
                .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            rows
        };
        let mut has_to: HashSet<i64> = rows
            .iter()
            .filter(|(_, _, path)| crate::text::index_path(path) == to)
            .map(|(project_id, _, _)| *project_id)
            .collect();
        for (project_id, position, path) in &rows {
            if crate::text::index_path(path) != from || has_to.contains(project_id) {
                continue;
            }
            tx.execute(
                "UPDATE project_folders SET path=? WHERE project_id=? AND position=?",
                params![to.as_str(), project_id, position],
            )?;
            has_to.insert(*project_id);
        }
        rewrite_root_list(&tx, "pinned_projects", "discovered:", &from, &to)?;
        rewrite_root_list(&tx, "project_order", "discovered:", &from, &to)?;
        rewrite_root_list(&tx, "hidden_roots", "", &from, &to)?;
        tx.commit()?;
        Ok(json!({"ok":true}))
    }

    /// `[{path}]`; each path is the exact identity `unignore_source` accepts.
    pub fn ignored_sources(&self) -> Result<Value> {
        let mut stmt = self
            .conn
            .prepare("SELECT path FROM ignored_sources ORDER BY path")?;
        let rules = stmt
            .query_map([], |r| Ok(json!({"path": r.get::<_, String>(0)?})))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        Ok(Value::Array(rules))
    }
    pub fn ignore_source(&mut self, value: &str, cwd: &str, home: &Path) -> Result<Value> {
        // Missing historical folders stay valid: no existence check.
        let path = expand(value, cwd, home).context("Source folder")?;
        anyhow::ensure!(path.is_absolute(), "Source folder: an absolute path is required");
        let path = path.to_string_lossy();
        self.conn.execute(
            "INSERT OR IGNORE INTO ignored_sources(path,resolved) VALUES(?,?)",
            params![&*path, &*normalized(&path).to_string_lossy()],
        )?;
        Ok(json!({"ignored_sources":self.ignored_sources()?}))
    }
    pub fn unignore_source(&mut self, path: &str) -> Result<Value> {
        let removed = self
            .conn
            .execute("DELETE FROM ignored_sources WHERE path=?", [path])?;
        anyhow::ensure!(removed == 1, "ignored source folder no longer exists");
        Ok(json!({"ignored_sources":self.ignored_sources()?}))
    }
    pub fn ignores(&self) -> Result<Ignores> {
        let mut stmt = self.conn.prepare("SELECT path,resolved FROM ignored_sources")?;
        let mut rows = stmt.query([])?;
        let mut rules = Vec::new();
        while let Some(row) = rows.next()? {
            let path: String = row.get(0)?;
            let resolved: String = row.get(1)?;
            rules.push(lexical(Path::new(&path)));
            rules.push(normalized(&path));
            rules.push(PathBuf::from(resolved));
        }
        rules.retain(|rule| rule.is_absolute());
        Ok(Ignores { rules, cache: HashMap::new() })
    }
}


/// Shared per-uid archived and assignment writes for single and bulk updates.
fn update_chat_flags(
    tx: &Connection,
    uid: &str,
    archived: Option<bool>,
    assignment: Option<&Assignment>,
    assigned: Option<i64>,
) -> Result<()> {
    if let Some(archived) = archived {
        tx.execute("UPDATE chat_state SET archived_ms=CASE WHEN ? THEN COALESCE(archived_ms,?) ELSE NULL END WHERE uid=?", params![archived,now_ms(),uid])?;
    }
    if let Some(a) = assignment {
        tx.execute(
            "UPDATE chat_state SET assignment=?,project_id=? WHERE uid=?",
            params![a.mode, assigned, uid],
        )?;
    }
    Ok(())
}

/// A project row's identity in the panel.
fn is_project_key(key: &str) -> bool {
    key.starts_with("project:") || key.starts_with("discovered:")
}
/// A setting holding a JSON array of strings (`hidden_roots`, `pinned_projects`, `project_order`); empty when absent.
fn string_list(conn: &Connection, key: &str) -> Result<Vec<String>> {
    let raw: Option<String> = conn
        .query_row("SELECT value FROM settings WHERE key=?", [key], |r| r.get(0))
        .optional()?;
    raw.map(|s| serde_json::from_str(&s).with_context(|| format!("malformed {key} setting")))
        .transpose()
        .map(|v| v.unwrap_or_default())
}
fn save_string_list(conn: &Connection, key: &str, list: &[String]) -> Result<()> {
    conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", params![key, json!(list).to_string()])?;
    Ok(())
}
/// Rewrites entries whose root (after `prefix`, if any) matches `from` by
/// index-path spelling; keeps order and drops a duplicate of the new root.
fn rewrite_root_list(
    conn: &Connection,
    key: &str,
    prefix: &str,
    from: &str,
    to: &str,
) -> Result<()> {
    let list = string_list(conn, key)?;
    let matches = |entry: &str| {
        entry
            .strip_prefix(prefix)
            .is_some_and(|root| crate::text::index_path(root) == from)
    };
    if !list.iter().any(|entry| matches(entry)) {
        return Ok(());
    }
    let replacement = format!("{prefix}{to}");
    let mut out = Vec::with_capacity(list.len());
    let mut seen = false;
    for entry in list {
        if matches(&entry) || entry == replacement {
            if !seen {
                seen = true;
                out.push(replacement.clone());
            }
        } else {
            out.push(entry);
        }
    }
    save_string_list(conn, key, &out)
}

fn validate_library(conn: &Connection) -> Result<()> {
    validate_schema(conn)?;
    let malformed: i64 = conn.query_row("SELECT count(*) FROM chat_state WHERE assignment NOT IN ('automatic','project','none') OR (assignment='project' AND project_id IS NULL) OR (assignment!='project' AND project_id IS NOT NULL)", [], |r| r.get(0))?;
    anyhow::ensure!(malformed == 0, "malformed library chat assignments");
    Ok(())
}

fn validate_schema(conn: &Connection) -> Result<()> {
    let version: i64 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    let projects_before_v5: [(&str, &str, i64); 4] = [
        ("id", "INTEGER", 1),
        ("name", "TEXT", 0),
        ("icon", "TEXT", 0),
        ("created_ms", "INTEGER", 0),
    ];
    let projects_v5: [(&str, &str, i64); 6] = [
        ("id", "INTEGER", 1),
        ("name", "TEXT", 0),
        ("icon", "TEXT", 0),
        ("created_ms", "INTEGER", 0),
        ("default_harness", "TEXT", 0),
        ("default_model", "TEXT", 0),
    ];
    let chat_state_before_v5: [(&str, &str, i64); 5] = [
        ("uid", "TEXT", 1),
        ("assignment", "TEXT", 0),
        ("project_id", "INTEGER", 0),
        ("pinned_ms", "INTEGER", 0),
        ("archived_ms", "INTEGER", 0),
    ];
    let chat_state_v5: [(&str, &str, i64); 6] = [
        ("uid", "TEXT", 1),
        ("assignment", "TEXT", 0),
        ("project_id", "INTEGER", 0),
        ("pinned_ms", "INTEGER", 0),
        ("archived_ms", "INTEGER", 0),
        ("title", "TEXT", 0),
    ];
    let chat_state_v6: [(&str, &str, i64); 8] = [
        ("uid", "TEXT", 1),
        ("assignment", "TEXT", 0),
        ("project_id", "INTEGER", 0),
        ("pinned_ms", "INTEGER", 0),
        ("archived_ms", "INTEGER", 0),
        ("title", "TEXT", 0),
        ("unread_ms", "INTEGER", 0),
        ("snooze_until_ms", "INTEGER", 0),
    ];
    let projects: &[(&str, &str, i64)] = if version >= 5 {
        &projects_v5
    } else {
        &projects_before_v5
    };
    let chat_state: &[(&str, &str, i64)] = if version >= 6 {
        &chat_state_v6
    } else if version >= 5 {
        &chat_state_v5
    } else {
        &chat_state_before_v5
    };
    let tables: &[(&str, &[(&str, &str, i64)])] = &[
        ("projects", projects),
        (
            "project_folders",
            &[
                ("project_id", "INTEGER", 1),
                ("position", "INTEGER", 2),
                ("path", "TEXT", 0),
            ],
        ),
        ("chat_state", chat_state),
        ("settings", &[("key", "TEXT", 1), ("value", "TEXT", 0)]),
        ("project_chats", &[("project_id", "INTEGER", 1), ("uid", "TEXT", 2)]),
        ("ignored_sources", &[("path", "TEXT", 1), ("resolved", "TEXT", 0)]),
        (
            "chat_titles",
            &[
                ("uid", "TEXT", 1),
                ("title", "TEXT", 0),
                ("generated_ms", "INTEGER", 0),
                ("fail_ms", "INTEGER", 0),
                ("last_error", "TEXT", 0),
            ],
        ),
    ];
    for (table, expected) in tables {
        if (*table == "project_chats" && version < 2)
            || (*table == "ignored_sources" && version < 3)
            || (*table == "chat_titles" && version < 4)
        {
            continue;
        }
        let mut stmt = conn.prepare(&format!("PRAGMA table_info({table})"))?;
        let columns = stmt
            .query_map([], |r| {
                Ok((
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(5)?,
                ))
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        anyhow::ensure!(
            columns.len() == expected.len()
                && columns.iter().zip(*expected).all(|(actual, expected)| {
                    actual.0 == expected.0
                        && actual.1.eq_ignore_ascii_case(expected.1)
                        && actual.2 == expected.2
                }),
            "malformed library schema: unsupported {table} columns or primary key"
        );
    }
    let mut foreign_keys = conn.prepare("PRAGMA foreign_key_check")?;
    anyhow::ensure!(
        foreign_keys.query([])?.next()?.is_none(),
        "malformed library: invalid project references"
    );
    let malformed: i64 = conn.query_row(
        "SELECT count(*) FROM projects p WHERE trim(p.name)='' OR NOT EXISTS (SELECT 1 FROM project_folders f WHERE f.project_id=p.id AND f.position=0)",
        [], |r| r.get(0))?;
    anyhow::ensure!(
        malformed == 0,
        "malformed library: projects require a name and a Primary folder"
    );
    Ok(())
}
fn validate_harness(v: &Value) -> Result<()> {
    anyhow::ensure!(
        v.is_null()
            || v.as_str().is_some_and(
                |s| ["omp", "claude", "codex", "pi", "opencode", "cursor"].contains(&s)
            ),
        "invalid default harness"
    );
    Ok(())
}
fn normalize_default_model(raw: Option<String>) -> Result<Option<String>> {
    let Some(raw) = raw else { return Ok(None) };
    anyhow::ensure!(
        !raw.chars().any(|c| c.is_control()),
        "默认模型不能包含空白或控制字符"
    );
    let model = raw.trim();
    if model.is_empty() {
        return Ok(None);
    }
    anyhow::ensure!(!model.starts_with('-'), "默认模型不能以 - 开头");
    anyhow::ensure!(
        !model.chars().any(|c| c.is_whitespace()),
        "默认模型不能包含空白或控制字符"
    );
    Ok(Some(model.to_owned()))
}
fn update_search_title(
    index: &Connection,
    library: &Connection,
    uid: &str,
    title: Option<&str>,
) -> Result<()> {
    let row: Option<(i64, String, String)> = index
        .query_row(
            "SELECT rowid,title,title_kind FROM sessions WHERE uid=?",
            [uid],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?;
    let Some((rowid, indexed_title, title_kind)) = row else {
        return Ok(());
    };
    let title = match title {
        Some(title) => title.to_owned(),
        None => {
            let generated: Option<String> = library
                .query_row("SELECT title FROM chat_titles WHERE uid=?", [uid], |r| {
                    r.get(0)
                })
                .optional()?;
            match generated {
                Some(generated) if title_kind != "real" && !generated.is_empty() => generated,
                _ => indexed_title,
            }
        }
    };
    index.execute(
        "UPDATE sessions_fts SET title=? WHERE rowid=?",
        params![crate::text::cjk_split(&title), rowid],
    )?;
    Ok(())
}
pub fn lexical(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in path.components() {
        match c {
            Component::CurDir => {}
            Component::ParentDir => {
                if matches!(out.components().next_back(), Some(Component::Normal(_))) {
                    out.pop();
                }
            }
            _ => out.push(c.as_os_str()),
        }
    }
    out
}
pub fn expand(value: &str, cwd: &str, home: &Path) -> Result<PathBuf> {
    anyhow::ensure!(!value.is_empty(), "enter a folder path");
    anyhow::ensure!(
        !value.contains(['\0', '\n', '\r']),
        "folder path contains a control character"
    );
    let path = if value == "~" {
        home.to_owned()
    } else if value.starts_with("~/") || value.starts_with("~\\") {
        home.join(&value[2..])
    } else {
        PathBuf::from(value)
    };
    let path = if path.is_absolute() {
        path
    } else {
        anyhow::ensure!(
            Path::new(cwd).is_absolute(),
            "a current working directory is required for relative paths"
        );
        Path::new(cwd).join(path)
    };
    Ok(lexical(&path))
}
pub fn readable_dir(path: &Path) -> Result<PathBuf> {
    anyhow::ensure!(
        path.is_dir(),
        "not an existing directory: {}",
        path.display()
    );
    std::fs::read_dir(path).with_context(|| format!("cannot read directory {}", path.display()))?;
    std::fs::canonicalize(path)
        .map(plain_path)
        .with_context(|| format!("cannot resolve directory {}", path.display()))
}
pub fn folders(value: &str, cwd: &str, home: &Path, offset: i64, limit: i64) -> Result<Value> {
    anyhow::ensure!(
        offset >= 0 && (1..=100).contains(&limit),
        "invalid folder page"
    );
    let path = readable_dir(&expand(value, cwd, home)?)?;
    let mut entries = Vec::new();
    for entry in std::fs::read_dir(&path)? {
        let entry = entry?;
        if entry.path().is_dir() {
            entries.push((
                entry.file_name().to_string_lossy().into_owned(),
                entry.path(),
            ));
        }
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    let total = entries.len();
    let entries: Vec<_> = entries
        .into_iter()
        .skip(offset as usize)
        .take(limit as usize)
        .map(|(name, path)| json!({"name":name,"path":path}))
        .collect();
    Ok(json!({"path":path,"parent":path.parent(),"entries":entries,"total":total}))
}
/// Source-folder ignore rules matched by path components against both the
/// recorded and the resolved form of a path.
pub struct Ignores {
    rules: Vec<PathBuf>,
    cache: HashMap<String, bool>,
}
impl Ignores {
    pub fn is_empty(&self) -> bool {
        self.rules.is_empty()
    }
    pub fn covers(&mut self, path: &str) -> bool {
        if let Some(&hit) = self.cache.get(path) {
            return hit;
        }
        let raw = lexical(Path::new(path));
        // Relative paths would resolve against this process's cwd.
        let hit = raw.is_absolute()
            && (self.rules.iter().any(|rule| raw.starts_with(rule)) || {
                let resolved = normalized(path);
                self.rules.iter().any(|rule| resolved.starts_with(rule))
            });
        self.cache.insert(path.to_owned(), hit);
        hit
    }
}

pub struct Membership {
    folders: HashMap<String, Vec<PathBuf>>,
    paths: HashMap<String, PathBuf>,
    retained: HashMap<String, HashSet<String>>,
}
fn normalized(path: &str) -> PathBuf {
    let path = resolved(path);
    #[cfg(windows)]
    {
        PathBuf::from(path.to_string_lossy().to_lowercase())
    }
    #[cfg(not(windows))]
    {
        path
    }
}
/// `path` with symlinks resolved, so aliases such as /tmp and /private/tmp agree.
pub fn resolved(path: &str) -> PathBuf {
    std::fs::canonicalize(path).map(plain_path).unwrap_or_else(|_| {
        let path = lexical(Path::new(path));
        if path.is_absolute() {
            // Transcripts keep the old cwd after a directory move. Resolve its
            // surviving parent so aliases such as /var and /private/var agree.
            for parent in path.ancestors().skip(1) {
                if let Ok(resolved) = std::fs::canonicalize(parent) {
                    return plain_path(resolved).join(
                        path.strip_prefix(parent).expect("ancestor is a path prefix"),
                    );
                }
            }
        }
        path
    })
}
impl Membership {
    pub fn new(projects: Vec<Project>) -> Self {
        let folders = projects
            .into_iter()
            .map(|p| (p.id, p.folders.iter().map(|f| normalized(f)).collect()))
            .collect();
        Self {
            folders,
            paths: HashMap::new(),
            retained: HashMap::new(),
        }
    }
    /// Whether some project lists `root` itself, not only a parent, as a source folder.
    pub fn has_folder(&self, root: &str) -> bool {
        let root = normalized(root);
        self.folders.values().flatten().any(|folder| *folder == root)
    }
    pub fn matches(
        &mut self,
        project_id: &str,
        uid: &str,
        cwd: &str,
        assignment: &str,
        assigned: Option<i64>,
    ) -> bool {
        match assignment {
            "none" => false,
            "project" => project_id.parse::<i64>().ok() == assigned,
            _ => {
                if self.retained.get(project_id).is_some_and(|uids| uids.contains(uid)) {
                    return true;
                }
                if !self.paths.contains_key(cwd) {
                    self.paths.insert(cwd.to_owned(), normalized(cwd));
                }
                let path = &self.paths[cwd];
                path.is_absolute()
                    && self.folders.get(project_id).is_some_and(|folders| {
                        folders.iter().any(|folder| path.starts_with(folder))
                    })
            }
        }
    }
}
