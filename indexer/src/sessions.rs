//! One projection/filter path for search, discovered folders and the curated library.
use crate::{
    db, git,
    library::{self, Library},
    model::{project_label, Assignment, SessionJson},
    text,
};
use anyhow::{Context, Result};
use rusqlite::{params_from_iter, types::Value as SqlValue, Connection};
use serde_json::{json, Value};
use std::path::Path;

pub(crate) const TITLE: &str = "CASE WHEN cs.title IS NOT NULL AND cs.title<>'' THEN cs.title WHEN s.title_kind='real' OR ct.title IS NULL OR ct.title='' THEN s.title ELSE ct.title END";
pub(crate) const JOIN: &str = " LEFT JOIN library.chat_state cs ON cs.uid=s.uid LEFT JOIN library.chat_titles ct ON ct.uid=s.uid ";
// Ignored source folders hide chats everywhere, before counts and paging.
const SHOWN: &str = "s.uid NOT IN (SELECT uid FROM temp.ignored_uids)";
const VISIBLE: &str =
    "cs.archived_ms IS NULL AND s.uid NOT IN (SELECT uid FROM temp.ignored_uids)";

pub fn open(db_path: &Path) -> Result<(Connection, Library)> {
    let lib = Library::open(db_path)?;
    let conn = db::open(db_path)?;
    conn.execute(
        "ATTACH DATABASE ? AS library",
        [crate::library::path(db_path).to_string_lossy().as_ref()],
    )?;
    // Library-side writers (project-save retention) read `sessions` directly
    // and stay unfiltered; only SHOWN/VISIBLE consult this table.
    let mut ignores = lib.ignores()?;
    conn.execute_batch("CREATE TEMP TABLE ignored_uids(uid TEXT PRIMARY KEY);")?;
    // Keep the exclusion set, counts and pages on one index snapshot even if
    // background indexing commits new chats while this response is assembled.
    conn.execute_batch("BEGIN DEFERRED;")?;
    if !ignores.is_empty() {
        let mut stmt = conn.prepare("SELECT uid,cwd,project_root,worktree_root FROM sessions")?;
        let mut insert = conn.prepare("INSERT INTO temp.ignored_uids(uid) VALUES(?)")?;
        let mut records = stmt.query([])?;
        while let Some(r) = records.next()? {
            // Matching repository/worktree roots keeps linked worktrees hidden too.
            let mut hidden = false;
            for i in 1..4 {
                hidden = hidden || ignores.covers(&r.get::<_, String>(i)?);
            }
            if hidden {
                insert.execute([r.get::<_, String>(0)?])?;
            }
        }
    }
    Ok((conn, lib))
}
fn rows(conn: &Connection, sql: &str, values: &[SqlValue], home: &str, recaps: &std::collections::HashMap<String, String>) -> Result<Vec<SessionJson>> {
    let mut stmt = conn.prepare(sql)?;
    let rows = stmt
        .query_map(params_from_iter(values), |r| {
            let root: String = r.get(5)?;
            let parent: Option<String> = r.get(14)?;
            let assigned: Option<i64> = r.get(22)?;
            let agent: String = r.get(1)?;
            let id: String = r.get(2)?;
            let raw: String = r.get(13)?;
            let resume = serde_json::from_str(&raw).map_err(|e| {
                rusqlite::Error::FromSqlConversionFailure(
                    13,
                    rusqlite::types::Type::Text,
                    Box::new(e),
                )
            })?;
            let recap = if agent == "omp" { recaps.get(&id).cloned() } else { None };
            Ok(SessionJson {
                uid: r.get(0)?,
                agent,
                id,
                title: r.get(3)?,
                renamed: r.get::<_, i64>(23)? != 0,
                cwd: r.get(4)?,
                project_label: project_label(&root, home),
                project_root: root,
                worktree_root: r.get(6)?,
                branch: r.get(7)?,
                model: r.get(8)?,
                created_ms: r.get(9)?,
                updated_ms: r.get(10)?,
                messages: r.get(11)?,
                last_assistant: r.get(12)?,
                resume,
                snippet: r.get::<_, Option<String>>(18)?.map(|s| s.replace('\u{200b}', "")),
                pinned: r.get::<_, Option<i64>>(19)?.is_some(),
                archived: r.get::<_, Option<i64>>(20)?.is_some(),
                unread: r.get::<_, Option<i64>>(24)?.is_some(),
                snooze_until_ms: r.get(25)?,
                parent,
                assignment: Assignment {
                    mode: r.get(21)?,
                    project_id: assigned.map(|i| i.to_string()),
                },
                interrupted: r.get::<_, i64>(15)? != 0,
                tokens: r.get(16)?,
                cost: r.get(17)?,
                recap,
            })
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(rows)
}
fn select(snippet: &str) -> String {
    format!("SELECT s.uid,s.agent,s.id,{TITLE},s.cwd,s.project_root,s.worktree_root,s.branch,s.model,s.created_ms,s.updated_ms,s.messages,s.last_assistant,s.resume,s.parent,s.interrupted,s.tokens,s.cost,{snippet},cs.pinned_ms,cs.archived_ms,COALESCE(cs.assignment,'automatic'),cs.project_id,CASE WHEN cs.title IS NOT NULL AND cs.title<>'' THEN 1 ELSE 0 END,cs.unread_ms,cs.snooze_until_ms FROM sessions s")
}
fn page(limit: i64, offset: i64) -> Result<()> {
    anyhow::ensure!(
        (1..=1000).contains(&limit) && offset >= 0,
        "invalid page: limit must be 1–1000 and offset nonnegative"
    );
    Ok(())
}
fn members(conn: &Connection, lib: &Library, project_id: &str) -> Result<()> {
    lib.project(project_id)?;
    let mut membership = lib.membership()?;
    conn.execute_batch("CREATE TEMP TABLE project_members(uid TEXT PRIMARY KEY);")?;
    let mut stmt = conn.prepare(&format!("SELECT s.uid,s.cwd,COALESCE(cs.assignment,'automatic'),cs.project_id FROM sessions s{JOIN}WHERE {VISIBLE}"))?;
    let mut insert = conn.prepare("INSERT INTO project_members(uid) VALUES(?)")?;
    let mut records = stmt.query([])?;
    while let Some(r) = records.next()? {
        let uid: String = r.get(0)?;
        let cwd: String = r.get(1)?;
        let assignment: String = r.get(2)?;
        if membership.matches(project_id, &uid, &cwd, &assignment, r.get(3)?) {
            insert.execute([uid])?;
        }
    }
    Ok(())
}
pub struct Query<'a> {
    pub text: &'a str,
    pub scope: &'a str,
    pub cwd: &'a str,
    pub sort: &'a str,
    pub limit: i64,
    pub offset: i64,
    pub project_id: Option<&'a str>,
}
/// The session column and roots a scoped list matches: `workspace` is Search's Worktree
/// scope, `repository` its Repository scope. An empty cwd means home. Harnesses record the
/// resolved directory while the panel's folder may be spelled through a symlink (/tmp on
/// macOS), so the folder's resolved form matches too.
fn scope_roots(scope: &str, cwd: &str, home: &str) -> (&'static str, Vec<String>) {
    // Same stored spelling the index writes, so verbatim or `/`-separated input still matches.
    let effective = text::index_path(if cwd.is_empty() { home } else { cwd });
    let workspace = scope == "workspace";
    let mut cache = std::collections::HashMap::new();
    let mut root = |path: &str| {
        let info = git::resolve(path, &mut cache);
        let raw = if workspace { info.worktree_root } else { info.project_root };
        text::index_path(&raw)
    };
    let mut roots = vec![root(&effective)];
    // A relative path would resolve against this process's cwd.
    if Path::new(&effective).is_absolute() {
        if let Some(resolved) = library::resolved(&effective).to_str().map(&mut root) {
            if !roots.contains(&resolved) {
                roots.push(resolved);
            }
        }
    }
    let column = if workspace { "s.worktree_root" } else { "s.project_root" };
    (column, roots)
}
pub fn query(db_path: &Path, home: &str, q: Query<'_>) -> Result<Value> {
    page(q.limit, q.offset)?;
    anyhow::ensure!(
        ["workspace", "repository", "all"].contains(&q.scope),
        "invalid scope: use workspace, repository or all"
    );
    anyhow::ensure!(["updated", "relevance"].contains(&q.sort), "invalid sort");
    let (conn, lib) = open(db_path)?;
    let recaps = crate::recaps::load(Path::new(home));
    if let Some(project_id) = q.project_id {
        members(&conn, &lib, project_id)?;
    }
    let tokens: Vec<String> = q
        .text
        .split_whitespace()
        .map(|s| s.replace('"', ""))
        .filter(|s| !s.is_empty())
        .collect();
    let fts = tokens
        .iter()
        .map(|s| format!("\"{}\"*", text::cjk_split(s)))
        .collect::<Vec<_>>()
        .join(" ");
    let mut joins = JOIN.to_owned();
    let mut conditions = vec![VISIBLE.to_owned()];
    let mut values: Vec<SqlValue> = vec![];
    if !fts.is_empty() {
        joins.push_str(" JOIN sessions_fts f ON f.rowid=s.rowid ");
        conditions.push("sessions_fts MATCH ?".into());
        values.push(fts.clone().into());
    }
    if q.scope != "all" {
        let (column, roots) = scope_roots(q.scope, q.cwd, home);
        conditions.push(format!("{column} IN ({})", vec!["?"; roots.len()].join(",")));
        values.extend(roots.into_iter().map(SqlValue::from));
    }
    if q.project_id.is_some() {
        joins.push_str(" JOIN project_members pm ON pm.uid=s.uid ");
    }
    let where_clause = conditions.join(" AND ");
    let from = format!("{joins} WHERE {where_clause}");
    let total: i64 = conn.query_row(
        &format!("SELECT count(*) FROM sessions s{from}"),
        params_from_iter(&values),
        |r| r.get(0),
    )?;
    let snippet = if fts.is_empty() {
        "NULL"
    } else {
        "snippet(sessions_fts,1,char(1),char(2),'…',12)"
    };
    let order = if q.sort == "relevance" && !fts.is_empty() {
        "bm25(sessions_fts,10.0,1.0),s.updated_ms DESC,s.uid"
    } else {
        "s.updated_ms DESC,s.uid"
    };
    values.push(q.limit.into());
    values.push(q.offset.into());
    let sessions = rows(
        &conn,
        &format!(
            "{}{from} ORDER BY {order} LIMIT ? OFFSET ?",
            select(snippet)
        ),
        &values,
        home,
        &recaps,
    )?;
    Ok(json!({"sessions":sessions,"total":total,"offset":q.offset}))
}
fn parent_index(s: &SessionJson, positions: &std::collections::HashMap<String, usize>) -> Option<usize> {
	let parent = s.parent.as_deref()?;
	positions.get(parent).copied().or_else(|| positions.get(&format!("{}:{}", s.agent, parent)).copied())
}

fn tree_slice<'a>(sessions: &[&'a SessionJson], limit: usize) -> (Vec<&'a SessionJson>, usize) {
	let positions: std::collections::HashMap<String, usize> = sessions.iter().enumerate().map(|(i, s)| (s.uid.clone(), i)).collect();
	let roots: Vec<usize> = sessions.iter().enumerate().filter_map(|(i, s)| parent_index(s, &positions).is_none().then_some(i)).collect();
	let selected: std::collections::HashSet<usize> = roots.iter().take(limit).copied().collect();
	let mut result = Vec::new();
	for (i, _) in sessions.iter().enumerate() {
		let mut root = i;
		let mut seen = std::collections::HashSet::new();
		while let Some(parent) = parent_index(sessions[root], &positions) {
			if !seen.insert(root) { break; }
			root = parent;
		}
		if selected.contains(&root) { result.push(sessions[i]); }
	}
	(result, roots.len())
}

fn visible(conn: &Connection, home: &str, recaps: &std::collections::HashMap<String, String>) -> Result<Vec<SessionJson>> {
    let list = rows(
        conn,
        &format!(
            "{}{JOIN}WHERE {VISIBLE} ORDER BY s.updated_ms DESC,s.uid",
            select("NULL")
        ),
        &[],
        home,
        recaps,
    )?;
    let positions: std::collections::HashMap<String, usize> = list.iter().enumerate().map(|(i, s)| (s.uid.clone(), i)).collect();
    let mut children: std::collections::HashMap<usize, Vec<usize>> = std::collections::HashMap::new();
    let mut attached = vec![false; list.len()];
    for (i, session) in list.iter().enumerate() {
        if let Some(parent) = parent_index(session, &positions) {
            children.entry(parent).or_default().push(i);
            attached[i] = true;
        }
    }
    for kids in children.values_mut() { kids.sort_by_key(|&i| std::cmp::Reverse(list[i].updated_ms)); }
    fn append_tree(index: usize, list: &[SessionJson], children: &std::collections::HashMap<usize, Vec<usize>>, seen: &mut std::collections::HashSet<usize>, output: &mut Vec<SessionJson>) {
        if !seen.insert(index) { return; }
        output.push(list[index].clone());
        if let Some(kids) = children.get(&index) { for &child in kids { append_tree(child, list, children, seen, output); } }
    }
    let mut ordered = Vec::with_capacity(list.len());
    let mut seen = std::collections::HashSet::new();
    for (i, _) in list.iter().enumerate() { if !attached[i] { append_tree(i, &list, &children, &mut seen, &mut ordered); } }
    debug_assert_eq!(ordered.len(), list.len());
    Ok(ordered)
}
pub fn snapshot(
    db_path: &Path,
    home: &str,
    view: &str,
    per: i64,
    recent: i64,
    recent_cwd: Option<&str>,
) -> Result<Value> {
    projection(db_path, home, view, per, recent, None, recent_cwd)
}
/// `keep` names a curated project to return even when ignores hide its card.
fn projection(
    db_path: &Path,
    home: &str,
    view: &str,
    per: i64,
    recent: i64,
    keep: Option<&str>,
    recent_cwd: Option<&str>,
) -> Result<Value> {
    anyhow::ensure!(
        ["mine", "discovered"].contains(&view),
        "invalid project view"
    );
    anyhow::ensure!(
        (0..=1000).contains(&per) && (0..=1000).contains(&recent),
        "invalid snapshot limits"
    );
    let (conn, lib) = open(db_path)?;
    let settings = lib.settings()?;
    let created_sort = settings["project_sort"] == "created";
    let recaps = crate::recaps::load(Path::new(home));
    let visible_sessions = visible(&conn, home, &recaps)?;
    let now = library::now_ms();
    let is_snoozed = |s: &SessionJson| s.snooze_until_ms.is_some_and(|t| t > now);
    let positions: std::collections::HashMap<String, usize> = visible_sessions.iter().enumerate().map(|(i, s)| (s.uid.clone(), i)).collect();
    let mut hidden_idx: std::collections::HashSet<usize> = std::collections::HashSet::new();
    for (i, s) in visible_sessions.iter().enumerate() {
        if is_snoozed(s) || parent_index(s, &positions).is_some_and(|p| hidden_idx.contains(&p)) {
            hidden_idx.insert(i);
        }
    }
    let hidden_uids: std::collections::HashSet<String> = visible_sessions.iter().enumerate()
        .filter(|(i, _)| hidden_idx.contains(i))
        .map(|(_, s)| s.uid.clone())
        .collect();
    let mut snoozed: Vec<SessionJson> = Vec::new();
    let mut sessions: Vec<SessionJson> = Vec::new();
    for (i, s) in visible_sessions.into_iter().enumerate() {
        if hidden_idx.contains(&i) {
            if is_snoozed(&s) { snoozed.push(s); }
        } else {
            sessions.push(s);
        }
    }
    snoozed.sort_by_key(|s| s.snooze_until_ms);
    let marked: Vec<&SessionJson> = sessions.iter().filter(|s| s.unread || s.snooze_until_ms.is_some()).collect();
    // `recent_cwd` keeps only chats started where Search's Worktree scope would find them.
    // Ignored sources are already absent from `sessions`, so they stay hidden here too.
    let recent_roots = recent_cwd.map(|cwd| scope_roots("workspace", cwd, home).1);
    let recents: Vec<_> = sessions
        .iter()
        // Recents answer "which conversations did I have": subagent transcripts
        // stay attached to their spawning chat in project cards and search
        // instead of flooding this list.
        .filter(|s| s.parent.is_none())
        .filter(|s| recent_roots.as_ref().is_none_or(|roots| roots.contains(&s.worktree_root)))
        .take(recent as usize)
        .collect();
    let pinned: Vec<SessionJson> = rows(
        &conn,
        &format!(
            "{}{JOIN}WHERE {VISIBLE} AND cs.pinned_ms IS NOT NULL ORDER BY cs.pinned_ms DESC,s.uid",
            select("NULL")
        ),
        &[],
        home,
        &recaps,
    )?
        .into_iter()
        .filter(|s| !is_snoozed(s) && !hidden_uids.contains(&s.uid))
        .collect();
    let mut hidden_groups = 0usize;
    let projects = if view == "mine" {
        let projects = lib.projects()?;
        let mut membership = lib.membership()?;
        let mut ignores = lib.ignores()?;
        let mut result = Vec::with_capacity(projects.len());
        for p in projects {
            let matching: Vec<_> = sessions
                .iter()
                .filter(|s| {
                    membership.matches(
                        &p.id,
                        &s.uid,
                        &s.cwd,
                        &s.assignment.mode,
                        s.assignment
                            .project_id
                            .as_deref()
                            .and_then(|s| s.parse().ok()),
                    )
                })
                .collect();
            // Definitions stay durable; only the card of a fully ignored, empty project hides.
            let hidden = matching.is_empty() && p.folders.iter().all(|f| ignores.covers(f));
            if hidden && keep != Some(p.id.as_str()) {
                continue;
            }
			// The panel sorts by this: a project without chats counts from when it was made, not from 1970.
			let updated = matching.first().map(|s| s.updated_ms).unwrap_or(p.created_ms);
			let usage = usage_json(&matching);
			let (page_sessions, root_count) = tree_slice(&matching, per as usize);
			result.push((!matching.is_empty(),updated,p.created_ms,p.id.parse::<i64>()?,json!({"id":p.id,"name":p.name,"icon":p.icon,"folders":p.folders,"default_harness":p.default_harness,"default_model":p.default_model,"hidden":hidden,"count":root_count,"updated_ms":updated,"sessions":page_sessions,"usage":usage})));
        }
        result.sort_by(|a, b| {
            if created_sort {
                b.2.cmp(&a.2).then(a.3.cmp(&b.3))
            } else {
                b.0.cmp(&a.0)
                    .then(b.1.cmp(&a.1))
                    .then(b.2.cmp(&a.2))
                    .then(a.3.cmp(&b.3))
            }
        });
        result.into_iter().map(|r| r.4).collect::<Vec<_>>()
    } else {
		let mut groups: Vec<Value> = Vec::new();
		let mut group_sessions: Vec<Vec<&SessionJson>> = Vec::new();
		let mut positions: std::collections::HashMap<String, usize> = std::collections::HashMap::new();
		let hidden = lib.hidden_roots()?;
		let curated_projects = lib.projects()?;
		let mut membership = lib.membership()?;
		let mut skipped: std::collections::HashSet<String> = std::collections::HashSet::new();
		for s in &sessions {
			let root = text::index_path(&s.project_root);
			if scratch_root(&root, home) { continue; }
			if hidden.contains(&root) { skipped.insert(root); continue; }
			let pos = *positions.entry(root.clone()).or_insert_with(|| {
				let pos = groups.len();
				let label = project_label(&root, home);
				let missing = !Path::new(&root).is_dir();
				let junk = if missing { Value::Null } else {
					match crate::junk::kind(Path::new(&root), Path::new(home)) {
						Some(kind) => json!(kind),
						None => Value::Null,
					}
				};
				groups.push(json!({"root":root,"label":label,"missing":missing,"junk":junk,"count":0,"updated_ms":s.updated_ms,"sessions":[]}));
				group_sessions.push(Vec::new());
				pos
			});
			group_sessions[pos].push(s);
		}
		for (i, chats) in group_sessions.iter().enumerate() {
			let usage = usage_json(chats);
			let (page_sessions, root_count) = tree_slice(chats, per as usize);
			let omp_count = if chats.iter().any(|s| s.agent == "omp") {
				let positions: std::collections::HashMap<String, usize> = chats
					.iter()
					.enumerate()
					.map(|(j, s)| (s.uid.clone(), j))
					.collect();
				chats
					.iter()
					.filter(|s| s.agent == "omp" && parent_index(s, &positions).is_none())
					.count()
			} else {
				0
			};
			groups[i]["count"] = json!(root_count);
			groups[i]["omp_count"] = json!(omp_count);
			groups[i]["usage"] = usage;
			// The panel leaves out a saved folder's group only when project cards already hold all its chats.
			let curated = membership.has_folder(groups[i]["root"].as_str().unwrap_or_default())
				&& chats.iter().all(|s| curated_projects.iter().any(|p| {
					let assigned = s.assignment.project_id.as_deref().and_then(|id| id.parse().ok());
					membership.matches(&p.id, &s.uid, &s.cwd, &s.assignment.mode, assigned)
				}));
			groups[i]["curated"] = json!(curated);
			groups[i]["sessions"] = serde_json::to_value(page_sessions)?;
		}
		hidden_groups = skipped.len();
		if created_sort {
			let mut order: Vec<usize> = (0..groups.len()).collect();
			order.sort_by_key(|&i| std::cmp::Reverse(group_sessions[i].iter().map(|s| s.created_ms).min().unwrap_or(0)));
			let mut reordered: Vec<Value> = Vec::with_capacity(groups.len());
			for i in order { reordered.push(std::mem::take(&mut groups[i])); }
			groups = reordered;
		}
		groups
	};
    Ok(json!({"projects":projects,"pinned":pinned,"recent":recents,"snoozed":snoozed,"marked":marked,"settings":settings,"hidden":hidden_groups,"ignored_sources":lib.ignored_sources()?}))
}
/// Scratch locations are noise in the workspace list: the OS temp directory and Claude Code's
/// `.claude-quarantine` sandbox. A home inside the temp directory (test fixtures) keeps its groups.
fn scratch_root(root: &str, home: &str) -> bool {
    let temp = text::plain_path(std::env::temp_dir())
        .to_string_lossy()
        .trim_end_matches(['/', '\\'])
        .to_lowercase();
    let under = |path: &str| {
        let path = path.to_lowercase();
        path == temp || path.starts_with(&format!("{temp}/")) || path.starts_with(&format!("{temp}\\"))
    };
    if !temp.is_empty() && !under(home) && under(root) {
        return true;
    }
    Path::new(root)
        .components()
        .any(|c| matches!(c, std::path::Component::Normal(n) if n == ".claude-quarantine"))
}
fn usage_json(chats: &[&SessionJson]) -> Value {
    let tokens: i64 = chats.iter().map(|s| s.tokens).sum();
    let cost: f64 = chats.iter().map(|s| s.cost).sum();
    json!({"tokens": tokens, "cost": cost})
}

pub fn archived(db_path: &Path, home: &str, limit: i64, offset: i64) -> Result<Value> {
    page(limit, offset)?;
    let (conn, _) = open(db_path)?;
    let recaps = crate::recaps::load(Path::new(home));
    let total: i64 = conn.query_row(
        &format!("SELECT count(*) FROM sessions s{JOIN}WHERE cs.archived_ms IS NOT NULL AND {SHOWN}"),
        [],
        |r| r.get(0),
    )?;
    let sessions=rows(&conn,&format!("{}{JOIN}WHERE cs.archived_ms IS NOT NULL AND {SHOWN} ORDER BY cs.archived_ms DESC,s.uid LIMIT ? OFFSET ?",select("NULL")),&[limit.into(),offset.into()],home,&recaps)?;
    Ok(json!({"sessions":sessions,"total":total,"offset":offset}))
}
pub fn saved_project(db_path: &Path, home: &str, project_id: &str) -> Result<Value> {
    let snapshot = projection(db_path, home, "mine", 25, 15, Some(project_id), None)?;
    snapshot["projects"]
        .as_array()
        .and_then(|projects| projects.iter().find(|p| p["id"] == project_id))
        .cloned()
        .map(|project| json!({"project":project}))
        .context("project no longer exists")
}
/// Re-apply stored user titles to the disposable FTS title column. `run_index`
/// calls this after source upserts and again after generated titles.
pub fn reapply_user_titles(conn: &Connection, db_path: &Path) -> Result<usize> {
    if !library::path(db_path).exists() {
        return Ok(0);
    }
    let lib = Library::open(db_path)?;
    let mut stmt = lib
        .conn
        .prepare("SELECT uid,title FROM chat_state WHERE title IS NOT NULL AND title<>''")?;
    let titles: Vec<(String, String)> = stmt
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
        .collect::<rusqlite::Result<_>>()?;
    let mut update = conn.prepare(
        "UPDATE sessions_fts SET title=?1 WHERE rowid=(SELECT rowid FROM sessions WHERE uid=?2)",
    )?;
    let mut updated = 0usize;
    for (uid, title) in titles {
        updated += update.execute(rusqlite::params![text::cjk_split(&title), uid])?;
    }
    Ok(updated)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn indexing_cannot_leak_ignored_chats_into_an_open_projection() {
        let temp = tempfile::tempdir().unwrap();
        let db = temp.path().join("index.sqlite");
        let folder = temp.path().join("ignored");
        Library::open(&db).unwrap()
            .ignore_source(folder.to_str().unwrap(), "", temp.path()).unwrap();
        let (reader, _) = open(&db).unwrap();
        let writer = db::open(&db).unwrap();
        writer.execute(
            "INSERT INTO sessions(uid,agent,id,source,title,cwd,project_root,worktree_root,created_ms,updated_ms,messages,last_assistant,resume)
             VALUES('omp:new','omp','new','synthetic.jsonl','New chat',?1,?1,?1,1,2,1,'','{}')",
            [folder.to_str().unwrap()],
        ).unwrap();
        let empty = std::collections::HashMap::new();
        assert!(visible(&reader, "", &empty).unwrap().is_empty(),
            "a chat indexed after the exclusion scan must not leak into this response");
        drop(reader);
        let (next, _) = open(&db).unwrap();
        assert!(visible(&next, "", &empty).unwrap().is_empty(),
            "the next response must exclude the newly indexed chat too");
    }
}
