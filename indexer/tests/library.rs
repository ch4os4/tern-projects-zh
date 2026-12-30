use serde_json::{json, Value};
use std::{
    io::Write,
    path::{Path, PathBuf},
    process::{Command, Output, Stdio},
};
const BIN: &str = env!("CARGO_BIN_EXE_tern-projects");

fn command(db: &Path, home: &Path, args: &[&str], request: Option<&Value>) -> Output {
    let mut cmd = Command::new(BIN);
    cmd.env("TERN_PROJECTS_HOME", home)
        .arg("--db")
        .arg(db)
        .args(args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if request.is_some() {
        cmd.stdin(Stdio::piped());
    }
    let mut child = cmd.spawn().unwrap();
    if let Some(request) = request {
        child
            .stdin
            .take()
            .unwrap()
            .write_all(request.to_string().as_bytes())
            .unwrap();
    }
    child.wait_with_output().unwrap()
}
fn run(db: &Path, home: &Path, args: &[&str]) -> Value {
    let out = command(db, home, args, None);
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}
fn library(db: &Path, home: &Path, request: Value) -> Value {
    let out = command(db, home, &["library"], Some(&request));
    assert!(
        out.status.success(),
        "request {request}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}
fn fails(db: &Path, home: &Path, request: Value) -> String {
    let out = command(db, home, &["library"], Some(&request));
    assert!(
        !out.status.success(),
        "unexpected success: {}",
        String::from_utf8_lossy(&out.stdout)
    );
    String::from_utf8(out.stderr).unwrap()
}
fn seed(home: &Path, id: &str, cwd: &Path, updated: i64) -> PathBuf {
    let dir = home.join(".omp/agent/sessions/fixture");
    std::fs::create_dir_all(&dir).unwrap();
    let file = dir.join(format!("{id}.jsonl"));
    let records = [
        json!({"type":"session","id":id,"cwd":cwd,"timestamp":updated-1}),
        json!({"type":"message","timestamp":updated,"message":{"role":"user","content":[{"type":"text","text":"shared searchable needle"}]}}),
    ];
    std::fs::write(
        &file,
        records
            .iter()
            .map(Value::to_string)
            .collect::<Vec<_>>()
            .join("\n")
            + "\n",
    )
    .unwrap();
    file
}
fn snapshot(db: &Path, home: &Path) -> Value {
    library(
        db,
        home,
        json!({"op":"snapshot","view":"mine","per":25,"recent":15}),
    )
}
fn project<'a>(snapshot: &'a Value, id: &str) -> &'a Value {
    snapshot["projects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|p| p["id"] == id)
        .unwrap()
}
fn create(db: &Path, home: &Path, name: &str, folders: Value) -> String {
    library(
        db,
        home,
        json!({"op":"project-save","name":name,"icon":"folder","folders":folders}),
    )["project"]["id"]
        .as_str()
        .unwrap()
        .to_owned()
}
fn uids(value: &Value) -> Vec<&str> {
    value
        .as_array()
        .unwrap()
        .iter()
        .map(|s| s["uid"].as_str().unwrap())
        .collect()
}

#[test]
fn membership_overrides_pins_archive_and_rebuild_are_consistent() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let app = home.join("app");
    let sub = app.join("sub");
    let other = home.join("app-old");
    let backend = home.join("backend");
    let empty = home.join("empty");
    for path in [&sub, &other, &backend, &empty] {
        std::fs::create_dir_all(path).unwrap();
    }
    let source = seed(&home, "app", &app, 100);
    seed(&home, "sub", &sub, 200);
    seed(&home, "other", &other, 300);
    seed(&home, "back", &backend, 400);
    let original = std::fs::read(&source).unwrap();
    run(&db, &home, &["index"]);
    let a = create(&db, &home, "A", json!([app, app.join("."), backend]));
    let b = create(&db, &home, "B", json!([sub]));
    let c = create(&db, &home, "C", json!([empty]));
    let snap = snapshot(&db, &home);
    let folders = project(&snap, &a)["folders"].as_array().unwrap();
    assert!(
        folders.iter()
            .map(|folder| std::fs::canonicalize(folder.as_str().unwrap()).unwrap())
            .eq([app.canonicalize().unwrap(), backend.canonicalize().unwrap()]),
        "project folders must resolve to app, then backend: {folders:?}"
    );
    assert_eq!(
        uids(&project(&snap, &a)["sessions"]),
        ["omp:back", "omp:sub", "omp:app"]
    );
    assert_eq!(uids(&project(&snap, &b)["sessions"]), ["omp:sub"]);
    assert_eq!(project(&snap, &c)["count"], 0);
    let before = run(&db, &home, &["query", "--q", "needle"])["sessions"]
        .as_array()
        .unwrap()
        .iter()
        .find(|s| s["uid"] == "omp:sub")
        .unwrap()
        .clone();
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:sub","assignment":{"mode":"project","project_id":c}}),
    );
    let snap = snapshot(&db, &home);
    assert_eq!(project(&snap, &a)["count"], 2);
    assert_eq!(project(&snap, &b)["count"], 0);
    let moved = &project(&snap, &c)["sessions"][0];
    assert_eq!(moved["cwd"], before["cwd"]);
    assert_eq!(moved["resume"], before["resume"]);
    let filtered = run(&db, &home, &["query", "--project-id", &c, "--q", "needle"]);
    assert_eq!(filtered["total"], 1);
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:sub","assignment":{"mode":"none"}}),
    );
    let snap = snapshot(&db, &home);
    assert_eq!(project(&snap, &c)["count"], 0);
    assert!(uids(&snap["recent"]).contains(&"omp:sub"));
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:sub","assignment":{"mode":"automatic"}}),
    );
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:app","pinned":true}),
    );
    library(
        &db,
        &home,
        json!({"op":"settings-update","default_harness":"omp","icon_style":"monochrome"}),
    );
    let snap = snapshot(&db, &home);
    assert_eq!(uids(&snap["pinned"]), ["omp:app"]);
    assert!(uids(&snap["recent"]).contains(&"omp:app"));
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:app","archived":true}),
    );
    let snap = snapshot(&db, &home);
    assert!(uids(&snap["pinned"]).is_empty());
    assert!(!uids(&snap["recent"]).contains(&"omp:app"));
    assert_eq!(project(&snap, &a)["count"], 2);
    assert_eq!(run(&db, &home, &["query", "--q", "needle"])["total"], 3);
    assert_eq!(
        uids(&library(&db, &home, json!({"op":"archived","limit":50,"offset":0}))["sessions"]),
        ["omp:app"]
    );
    assert_eq!(std::fs::read(&source).unwrap(), original);
    // Destroy only the cache, then rebuild. Durable annotations must remain.
    std::fs::remove_file(&db).unwrap();
    run(&db, &home, &["index"]);
    let snap = snapshot(&db, &home);
    assert_eq!(snap["settings"]["default_harness"], "omp");
    assert_eq!(snap["settings"]["icon_style"], "monochrome");
    assert_eq!(project(&snap, &a)["count"], 2);
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:app","archived":false}),
    );
    assert_eq!(uids(&snapshot(&db, &home)["pinned"]), ["omp:app"]);
    let error = fails(
        &db,
        &home,
        json!({"op":"project-save","id":a,"name":" ","icon":"folder","folders":[app]}),
    );
    assert!(error.contains("Name"));
    assert_eq!(project(&snapshot(&db, &home), &a)["name"], "A");
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:sub","assignment":{"mode":"project","project_id":c}}),
    );
    library(&db, &home, json!({"op":"project-remove","id":c}));
    assert!(source.exists());
    let after_removal = snapshot(&db, &home);
    assert_eq!(project(&after_removal, &a)["count"], 3);
    assert_eq!(project(&after_removal, &b)["count"], 1);
    library(
        &db,
        &home,
        json!({"op":"settings-update","default_harness":null}),
    );
    assert!(snapshot(&db, &home)["settings"]["default_harness"].is_null());
}

#[test]
fn project_pins_keep_newest_first_and_survive_an_index_rebuild() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let app = home.join("app");
    std::fs::create_dir_all(&app).unwrap();
    seed(&home, "app", &app, 100);
    run(&db, &home, &["index"]);
    let project = format!("project:{}", create(&db, &home, "A", json!([app])));
    let folder = format!("discovered:{}", app.display());
    let pin = |key: &str, pinned: bool| {
        library(&db, &home, json!({"op":"project-pin","key":key,"pinned":pinned}))["settings"]["pinned_projects"].clone()
    };
    assert_eq!(snapshot(&db, &home)["settings"]["pinned_projects"], json!([]));
    assert_eq!(pin(&project, true), json!([project]));
    assert_eq!(pin(&folder, true), json!([folder, project]));
    // Pinning again moves the row up instead of listing it twice.
    assert_eq!(pin(&project, true), json!([project, folder]));
    std::fs::remove_file(&db).unwrap();
    run(&db, &home, &["index"]);
    assert_eq!(snapshot(&db, &home)["settings"]["pinned_projects"], json!([project, folder]));
    assert_eq!(pin(&project, false), json!([folder]));
    assert_eq!(pin(&project, false), json!([folder]), "unpinning an unpinned row changes nothing");
    assert!(fails(&db, &home, json!({"op":"project-pin","key":"app","pinned":true})).contains("invalid project key"));
}

#[test]
fn manual_project_order_keeps_unlisted_slots_and_never_adds_pins() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let app = home.join("app");
    std::fs::create_dir_all(&app).unwrap();
    seed(&home, "app", &app, 100);
    run(&db, &home, &["index"]);
    let order = |keys: Value, pinned: bool| {
        library(&db, &home, json!({"op":"project-order","keys":keys,"pinned":pinned}))["settings"].clone()
    };
    assert_eq!(snapshot(&db, &home)["settings"]["project_order"], json!([]));
    order(json!(["project:1", "discovered:/hidden", "project:2"]), false);
    // A row the panel no longer lists keeps its slot; a new one is added; a repeat counts once.
    assert_eq!(
        order(json!(["project:3", "project:2", "project:2", "project:1"]), false)["project_order"],
        json!(["project:3", "discovered:/hidden", "project:2", "project:1"])
    );
    std::fs::remove_file(&db).unwrap();
    run(&db, &home, &["index"]);
    assert_eq!(
        snapshot(&db, &home)["settings"]["project_order"],
        json!(["project:3", "discovered:/hidden", "project:2", "project:1"]),
        "the order outlives the index"
    );
    for key in ["project:1", "project:2"] {
        library(&db, &home, json!({"op":"project-pin","key":key,"pinned":true}));
    }
    let settings = order(json!(["project:1", "project:9", "project:2"]), true);
    assert_eq!(settings["pinned_projects"], json!(["project:1", "project:2"]), "a row that is not pinned stays unpinned");
    assert_eq!(settings["project_order"].as_array().unwrap().len(), 4, "pins sort apart from the other rows");
    assert_eq!(order(json!([]), true)["pinned_projects"], json!(["project:1", "project:2"]), "no keys never unpins");
    assert_eq!(order(json!([]), false)["project_order"], json!([]), "no keys returns to the automatic order");
    assert!(fails(&db, &home, json!({"op":"project-order","keys":["app"],"pinned":false})).contains("invalid project key"));
}

#[test]
fn curated_filter_precedes_fts_count_and_paging() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let app = home.join("app");
    let other = home.join("other");
    std::fs::create_dir_all(&app).unwrap();
    std::fs::create_dir_all(&other).unwrap();
    for i in 0..115 {
        seed(
            &home,
            &format!("s{i:03}"),
            if i < 60 { &other } else { &app },
            1000 - i,
        );
    }
    run(&db, &home, &["index"]);
    let project = create(&db, &home, "Paged", json!([app]));
    for text in ["", "needle"] {
        let first = run(
            &db,
            &home,
            &[
                "query",
                "--project-id",
                &project,
                "--q",
                text,
                "--limit",
                "50",
            ],
        );
        let second = run(
            &db,
            &home,
            &[
                "query",
                "--project-id",
                &project,
                "--q",
                text,
                "--limit",
                "50",
                "--offset",
                "50",
            ],
        );
        assert_eq!(first["total"], 55);
        assert_eq!(second["total"], 55);
        let first = uids(&first["sessions"]);
        let second = uids(&second["sessions"]);
        assert_eq!(first.first(), Some(&"omp:s060"));
        assert_eq!(first.last(), Some(&"omp:s109"));
        assert_eq!(
            second,
            ["omp:s110", "omp:s111", "omp:s112", "omp:s113", "omp:s114"]
        );
    }
}

#[test]
fn library_schema_and_folder_validation_fail_without_overwrite() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    std::fs::create_dir_all(&home).unwrap();
    let db = temp.path().join("index.sqlite");
    run(&db, &home, &["index"]);
    let error = fails(
        &db,
        &home,
        json!({"op":"project-save","name":"Invalid","icon":"folder","folders":[home.join("missing")]}),
    );
    assert!(error.contains("directory"));
    assert_eq!(snapshot(&db, &home)["projects"], json!([]));
    let lib = temp.path().join("library.sqlite");
    let conn = rusqlite::Connection::open(&lib).unwrap();
    conn.pragma_update(None, "user_version", 99).unwrap();
    drop(conn);
    assert!(fails(
        &db,
        &home,
        json!({"op":"snapshot","view":"mine","per":25,"recent":15})
    )
    .contains("version 99"));
    let conn = rusqlite::Connection::open(lib).unwrap();
    assert_eq!(
        conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        99
    );
}

#[test]
fn migration_includes_live_wal_and_refuses_existing_destinations() {
    let temp = tempfile::tempdir().unwrap();
    let old = temp.path().join("legacy");
    let home = temp.path().join("home");
    std::fs::create_dir_all(&old).unwrap();
    let source = old.join("index.sqlite");
    let conn = rusqlite::Connection::open(&source).unwrap();
    conn.execute_batch("PRAGMA journal_mode=WAL;PRAGMA wal_autocheckpoint=0;CREATE TABLE proof(value TEXT);INSERT INTO proof VALUES('in WAL');").unwrap();
    let db = temp.path().join("new/index.sqlite");
    run(
        &db,
        &home,
        &["migrate-data", "--from", old.to_str().unwrap()],
    );
    let dest = rusqlite::Connection::open(&db).unwrap();
    assert_eq!(
        dest.query_row("SELECT value FROM proof", [], |r| r.get::<_, String>(0))
            .unwrap(),
        "in WAL"
    );
    let out = command(
        &db,
        &home,
        &["migrate-data", "--from", old.to_str().unwrap()],
        None,
    );
    assert!(!out.status.success());
    assert_eq!(
        dest.query_row("SELECT value FROM proof", [], |r| r.get::<_, String>(0))
            .unwrap(),
        "in WAL"
    );
    assert_eq!(
        conn.query_row("SELECT value FROM proof", [], |r| r.get::<_, String>(0))
            .unwrap(),
        "in WAL"
    );
}

#[test]
fn project_folder_moves_preserve_chats_search_and_explicit_choices() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let old = home.join("original");
    let sub = old.join("sub");
    let moved = home.join("renamed");
    let other = home.join("other");
    for folder in [&sub, &other] {
        std::fs::create_dir_all(folder).unwrap();
    }
    #[cfg(unix)]
    let transcript_cwd = {
        let alias = temp.path().join("home-alias");
        std::os::unix::fs::symlink(&home, &alias).unwrap();
        alias.join("original")
    };
    #[cfg(not(unix))]
    let transcript_cwd = old.clone();
    let source = seed(&home, "original", &transcript_cwd, 100);
    let original_bytes = std::fs::read(&source).unwrap();
    seed(&home, "child", &sub, 200);
    seed(&home, "archived", &old, 300);
    seed(&home, "excluded", &old, 400);
    seed(&home, "assigned-away", &old, 500);
    run(&db, &home, &["index"]);
    let a = create(&db, &home, "Original", json!([old]));
    let b = create(&db, &home, "Overlapping", json!([sub]));
    let c = create(&db, &home, "Other", json!([other]));
    for (uid, patch) in [
        ("omp:original", json!({"pinned":true})),
        ("omp:archived", json!({"archived":true})),
        ("omp:excluded", json!({"assignment":{"mode":"none"}})),
        ("omp:assigned-away", json!({"assignment":{"mode":"project","project_id":c}})),
    ] {
        let mut request = patch;
        request["op"] = json!("chat-update");
        request["uid"] = json!(uid);
        library(&db, &home, request);
    }
    library(&db, &home, json!({
        "op":"project-save","id":a,"name":"New label","icon":"code","folders":[old]
    }));
    assert_eq!(uids(&project(&snapshot(&db, &home), &a)["sessions"]), ["omp:child", "omp:original"]);
    std::fs::rename(&old, &moved).unwrap();
    // Edit both overlapping projects: retention must not turn automatic membership
    // into a single-project override.
    for (id, folders) in [(&a, json!([moved])), (&b, json!([moved.join("sub")]))] {
        library(&db, &home, json!({
            "op":"project-save","id":id,"name":"Moved","icon":"folder","folders":folders
        }));
    }
    // Reusing the old path must not attach unrelated new chats to the moved project.
    std::fs::create_dir_all(&old).unwrap();
    seed(&home, "reused-old-path", &old, 600);
    seed(&home, "new-location", &moved, 700);
    run(&db, &home, &["index"]);
    for rebuild in [false, true] {
        if rebuild {
            let conn = rusqlite::Connection::open(&db).unwrap();
            conn.pragma_update(None, "user_version", 99).unwrap();
            drop(conn);
            run(&db, &home, &["index"]);
        }
        let snap = snapshot(&db, &home);
        assert_eq!(uids(&project(&snap, &a)["sessions"]), ["omp:new-location", "omp:child", "omp:original"]);
        assert_eq!(uids(&project(&snap, &b)["sessions"]), ["omp:child"]);
        assert_eq!(uids(&project(&snap, &c)["sessions"]), ["omp:assigned-away"]);
        assert_eq!(uids(&snap["pinned"]), ["omp:original"]);
        for text in ["", "needle"] {
            let result = run(&db, &home, &["query", "--project-id", &a, "--q", text, "--limit", "2"]);
            assert_eq!(result["total"], 3);
            assert_eq!(uids(&result["sessions"]), ["omp:new-location", "omp:child"]);
            let tail = run(&db, &home, &["query", "--project-id", &a, "--q", text, "--limit", "2", "--offset", "2"]);
            assert_eq!(uids(&tail["sessions"]), ["omp:original"]);
        }
    }
    library(&db, &home, json!({"op":"chat-update","uid":"omp:archived","archived":false}));
    assert_eq!(project(&snapshot(&db, &home), &a)["count"], 4);
    library(&db, &home, json!({"op":"chat-update","uid":"omp:original","assignment":{"mode":"none"}}));
    assert_eq!(project(&snapshot(&db, &home), &a)["count"], 3);
    library(&db, &home, json!({"op":"chat-update","uid":"omp:original","assignment":{"mode":"automatic"}}));
    assert_eq!(project(&snapshot(&db, &home), &a)["count"], 4);
    assert_eq!(std::fs::read(source).unwrap(), original_bytes);
    library(&db, &home, json!({"op":"project-remove","id":a}));
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    assert_eq!(conn.query_row("SELECT count(*) FROM project_chats WHERE project_id=?",
        [&a], |r| r.get::<_, i64>(0)).unwrap(), 0);
    assert_eq!(uids(&project(&snapshot(&db, &home), &b)["sessions"]), ["omp:child"]);
}

#[test]
fn legacy_library_migration_preserves_projects_annotations_and_settings() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let folder = home.join("project");
    std::fs::create_dir_all(&folder).unwrap();
    let db = temp.path().join("index.sqlite");
    seed(&home, "legacy", &folder, 100);
    run(&db, &home, &["index"]);
    // An actual v1 library, not a re-labeled v2 database.
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    conn.execute_batch("
        CREATE TABLE projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,icon TEXT NOT NULL,created_ms INTEGER NOT NULL);
        CREATE TABLE project_folders(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,position INTEGER NOT NULL,path TEXT NOT NULL,PRIMARY KEY(project_id,position),UNIQUE(project_id,path));
        CREATE TABLE chat_state(uid TEXT PRIMARY KEY,assignment TEXT NOT NULL DEFAULT 'automatic',project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,pinned_ms INTEGER,archived_ms INTEGER);
        CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        INSERT INTO projects VALUES(1,'Legacy','code',100);
        INSERT INTO chat_state VALUES('omp:legacy','automatic',NULL,100,NULL);
        INSERT INTO settings VALUES('default_harness','\"omp\"');
        PRAGMA user_version=1;").unwrap();
    conn.execute("INSERT INTO project_folders VALUES(1,0,?)", [folder.to_str().unwrap()]).unwrap();
    drop(conn);
    let snap = snapshot(&db, &home);
    assert_eq!(project(&snap, "1")["name"], "Legacy");
    assert_eq!(uids(&snap["pinned"]), ["omp:legacy"]);
    assert_eq!(snap["settings"]["default_harness"], "omp");
    let moved = home.join("moved");
    std::fs::rename(&folder, &moved).unwrap();
    library(&db, &home, json!({"op":"project-save","id":"1","name":"Moved","icon":"code","folders":[moved]}));
    assert_eq!(uids(&project(&snapshot(&db, &home), "1")["sessions"]), ["omp:legacy"]);
}

#[test]
fn malformed_legacy_library_is_not_migrated_or_overwritten() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    std::fs::create_dir_all(&home).unwrap();
    let db = temp.path().join("index.sqlite");
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    conn.execute_batch("CREATE TABLE projects(id INTEGER PRIMARY KEY,name TEXT);
        INSERT INTO projects VALUES(1,'Keep me'); PRAGMA user_version=1;").unwrap();
    assert!(fails(&db, &home, json!({"op":"snapshot","view":"mine","per":25,"recent":15}))
        .contains("malformed library schema"));
    assert_eq!(conn.query_row("SELECT name FROM projects", [], |r| r.get::<_, String>(0)).unwrap(), "Keep me");
    assert_eq!(conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0)).unwrap(), 1);
    assert_eq!(conn.query_row(
        "SELECT count(*) FROM sqlite_master WHERE name='project_chats'", [],
        |r| r.get::<_, i64>(0)).unwrap(), 0);
}

#[test]
fn failed_folder_change_rolls_back_retained_membership() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let old = home.join("old");
    let new = home.join("new");
    for folder in [&old, &new] {
        std::fs::create_dir_all(folder).unwrap();
    }
    let db = temp.path().join("index.sqlite");
    seed(&home, "original", &old, 100);
    run(&db, &home, &["index"]);
    let id = create(&db, &home, "Original", json!([old]));
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    conn.execute_batch("CREATE TRIGGER reject_folder BEFORE INSERT ON project_folders
        BEGIN SELECT RAISE(ABORT,'fixture rejection'); END;").unwrap();
    assert!(fails(&db, &home, json!({
        "op":"project-save","id":id,"name":"Changed","icon":"code","folders":[new]
    })).contains("fixture rejection"));
    let snap = snapshot(&db, &home);
    assert_eq!(project(&snap, &id)["name"], "Original");
    assert_eq!(uids(&project(&snap, &id)["sessions"]), ["omp:original"]);
    assert_eq!(conn.query_row("SELECT count(*) FROM project_chats", [], |r| r.get::<_, i64>(0)).unwrap(), 0);
}

fn ignored(value: &Value) -> Vec<&str> {
    value["ignored_sources"]
        .as_array()
        .unwrap()
        .iter()
        .map(|rule| rule["path"].as_str().unwrap())
        .collect()
}
fn total(db: &Path, home: &Path) -> Value {
    run(db, home, &["query", "--q", "needle"])["total"].clone()
}

#[test]
fn source_ignores_hide_everywhere_and_survive_migration_rebuild_and_unignore() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let repo = home.join("repo");
    let sub = repo.join("sub");
    let worktree = home.join("wt");
    let sibling = home.join("repo-sibling");
    let mixed = home.join("mixed");
    let gone = home.join("gone");
    for folder in [&sub, &worktree, &sibling, &mixed] {
        std::fs::create_dir_all(folder).unwrap();
    }
    // `wt` is a linked worktree of `repo`; `gone` never exists on disk.
    std::fs::create_dir_all(repo.join(".git/worktrees/w")).unwrap();
    std::fs::write(repo.join(".git/HEAD"), "ref: refs/heads/main").unwrap();
    std::fs::write(repo.join(".git/worktrees/w/HEAD"), "ref: refs/heads/wt").unwrap();
    std::fs::write(repo.join(".git/worktrees/w/commondir"), "../..").unwrap();
    std::fs::write(worktree.join(".git"), "gitdir: ../repo/.git/worktrees/w").unwrap();
    let source = seed(&home, "root", &repo, 100);
    let original = std::fs::read(&source).unwrap();
    seed(&home, "sub", &sub, 200);
    seed(&home, "wt", &worktree, 300);
    seed(&home, "sibling", &sibling, 400);
    seed(&home, "mixed", &mixed, 500);
    seed(&home, "gone", &gone.join("deep"), 600);
    run(&db, &home, &["index"]);
    fn path(p: &Path) -> String {
        p.to_str().unwrap().to_owned()
    }
    // A real v2 library: explicit, retained, pinned and archived state.
    let lib = temp.path().join("library.sqlite");
    let conn = rusqlite::Connection::open(&lib).unwrap();
    conn.execute_batch("
        CREATE TABLE projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,icon TEXT NOT NULL,created_ms INTEGER NOT NULL);
        CREATE TABLE project_folders(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,position INTEGER NOT NULL,path TEXT NOT NULL,PRIMARY KEY(project_id,position),UNIQUE(project_id,path));
        CREATE TABLE chat_state(uid TEXT PRIMARY KEY,assignment TEXT NOT NULL DEFAULT 'automatic',project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,pinned_ms INTEGER,archived_ms INTEGER);
        CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE project_chats(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,uid TEXT NOT NULL,PRIMARY KEY(project_id,uid));
        INSERT INTO projects VALUES(1,'Repo','code',300),(2,'Mixed','code',200),(3,'Gone','code',100);
        INSERT INTO chat_state VALUES('omp:sub','automatic',NULL,100,NULL),('omp:wt','automatic',NULL,NULL,100),('omp:mixed','project',1,NULL,NULL);
        INSERT INTO project_chats VALUES(2,'omp:gone');
        INSERT INTO settings VALUES('icon_style','\"monochrome\"');
        PRAGMA user_version=2;").unwrap();
    for (id, folder) in [(1, &repo), (2, &mixed), (3, &gone)] {
        conn.execute("INSERT INTO project_folders VALUES(?,0,?)", rusqlite::params![id, path(folder)]).unwrap();
    }
    let before = snapshot(&db, &home);
    assert_eq!(conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0)).unwrap(), 6);
    assert_eq!(before["ignored_sources"], json!([]));
    assert_eq!(before["settings"]["icon_style"], "monochrome");
    assert_eq!(uids(&before["pinned"]), ["omp:sub"]);
    assert_eq!(uids(&project(&before, "1")["sessions"]), ["omp:mixed", "omp:sub", "omp:root"]);
    assert_eq!(uids(&project(&before, "2")["sessions"]), ["omp:gone"]);
    assert_eq!(uids(&project(&before, "3")["sessions"]), ["omp:gone"]);

    let error = fails(&db, &home, json!({"op":"source-ignore","path":"repo"}));
    assert!(error.contains("working directory"), "{error}");
    assert!(ignored(&library(&db, &home, json!({"op":"source-ignores"}))).is_empty());
    #[cfg(windows)]
    {
        let error = fails(&db, &home, json!({"op":"source-ignore","path":"Z:relative","cwd":home}));
        assert!(error.contains("absolute path"), "{error}");
        assert!(ignored(&library(&db, &home, json!({"op":"source-ignores"}))).is_empty());
    }
    library(&db, &home, json!({"op":"source-ignore","path":"repo","cwd":home}));
    library(&db, &home, json!({"op":"source-ignore","path":"~/gone"}));
    let rules = library(&db, &home, json!({"op":"source-ignore","path":sub.join(".")}));
    assert_eq!(ignored(&rules), [path(&gone), path(&repo), path(&sub)]);

    let snap = snapshot(&db, &home);
    assert_eq!(ignored(&snap), ignored(&rules));
    assert!(uids(&snap["pinned"]).is_empty());
    assert_eq!(uids(&snap["recent"]), ["omp:mixed", "omp:sibling"]);
    // Explicit chats keep an all-ignored project visible; an empty one hides.
    assert_eq!(uids(&project(&snap, "1")["sessions"]), ["omp:mixed"]);
    assert_eq!(project(&snap, "1")["count"], 1);
    assert_eq!(project(&snap, "2")["count"], 0);
    assert!(snap["projects"].as_array().unwrap().iter().all(|p| p["id"] != "3"));
    let discovered = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let roots: Vec<_> = discovered["projects"].as_array().unwrap().iter().map(|g| g["root"].as_str().unwrap()).collect();
    assert_eq!(roots, [path(&mixed), path(&sibling)]);
    for text in ["", "needle"] {
        let first = run(&db, &home, &["query", "--q", text, "--limit", "1"]);
        let rest = run(&db, &home, &["query", "--q", text, "--limit", "1", "--offset", "1"]);
        assert_eq!((first["total"].clone(), rest["total"].clone()), (json!(2), json!(2)));
        assert_eq!(uids(&first["sessions"]), ["omp:mixed"]);
        assert_eq!(uids(&rest["sessions"]), ["omp:sibling"]);
    }
    assert_eq!(run(&db, &home, &["query", "--project-id", "1", "--q", "needle"])["total"], 1);
    let archived = library(&db, &home, json!({"op":"archived","limit":50,"offset":0}));
    assert_eq!(archived["total"], 0);
    // Saving a hidden project still returns it.
    let saved = library(&db, &home, json!({"op":"project-save","id":"3","name":"Gone","icon":"code","folders":[gone]}));
    assert_eq!(saved["project"]["id"], "3");
    assert_eq!(saved["project"]["hidden"], true);

    // Removing one rule leaves an overlapping descendant rule in force.
    let rules = library(&db, &home, json!({"op":"source-unignore","path":path(&repo)}));
    assert_eq!(ignored(&rules), [path(&gone), path(&sub)]);
    let snap = snapshot(&db, &home);
    assert_eq!(uids(&project(&snap, "1")["sessions"]), ["omp:mixed", "omp:root"]);
    assert!(uids(&snap["pinned"]).is_empty());
    assert_eq!(uids(&library(&db, &home, json!({"op":"archived","limit":50,"offset":0}))["sessions"]), ["omp:wt"]);
    // Future chats and index rebuilds keep the rules.
    std::fs::create_dir_all(sub.join("new")).unwrap();
    seed(&home, "later", &sub.join("new"), 700);
    run(&db, &home, &["index"]);
    assert_eq!(total(&db, &home), 3);
    std::fs::remove_file(&db).unwrap();
    run(&db, &home, &["index"]);
    assert_eq!(ignored(&library(&db, &home, json!({"op":"source-ignores"}))), [path(&gone), path(&sub)]);
    assert_eq!(total(&db, &home), 3);

    assert!(fails(&db, &home, json!({"op":"source-unignore","path":path(&repo)})).contains("no longer exists"));
    for rule in [&gone, &sub] {
        library(&db, &home, json!({"op":"source-unignore","path":path(rule)}));
    }
    let after = snapshot(&db, &home);
    assert_eq!(after["ignored_sources"], json!([]));
    assert_eq!(total(&db, &home), 6);
    assert_eq!(after["pinned"], before["pinned"]);
    assert_eq!(project(&after, "2")["sessions"], project(&before, "2")["sessions"]);
    assert_eq!(project(&after, "3")["sessions"], project(&before, "3")["sessions"]);
    assert_eq!(conn.query_row("SELECT count(*) FROM project_chats", [], |r| r.get::<_, i64>(0)).unwrap(), 1);
    assert_eq!(std::fs::read(&source).unwrap(), original);
    // Folder edits while hidden must retain automatic memberships underneath
    // the visibility filter, including chats indexed after the rule was added.
    library(&db, &home, json!({"op":"source-ignore","path":repo}));
    library(&db, &home, json!({"op":"project-save","id":"1","name":"Repo","icon":"code","folders":[sibling]}));
    library(&db, &home, json!({"op":"source-unignore","path":path(&repo)}));
    assert_eq!(uids(&project(&snapshot(&db, &home), "1")["sessions"]),
        ["omp:later", "omp:mixed", "omp:sibling", "omp:sub", "omp:root"]);
}

#[cfg(unix)]
#[test]
fn source_ignore_through_removed_alias_keeps_hiding_both_forms() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let app = home.join("app");
    let other = home.join("other");
    for folder in [&app, &other] {
        std::fs::create_dir_all(folder).unwrap();
    }
    let alias = temp.path().join("alias");
    std::os::unix::fs::symlink(&home, &alias).unwrap();
    seed(&home, "real", &app, 100);
    seed(&home, "via-alias", &alias.join("app"), 200);
    seed(&home, "other", &other, 300);
    run(&db, &home, &["index"]);
    let rule = alias.join("app").to_str().unwrap().to_owned();
    library(&db, &home, json!({"op":"source-ignore","path":rule}));
    std::fs::remove_file(&alias).unwrap();
    let result = run(&db, &home, &["query", "--q", "needle"]);
    assert_eq!(uids(&result["sessions"]), ["omp:other"]);
    assert_eq!(result["total"], 1);
    // The exact listed path removes the rule after its alias is gone.
    assert_eq!(ignored(&library(&db, &home, json!({"op":"source-ignores"}))), [rule.as_str()]);
    library(&db, &home, json!({"op":"source-unignore","path":rule}));
    assert_eq!(total(&db, &home), 3);
}

fn scoped_recents(db: &Path, home: &Path, cwd: Option<&Path>) -> Vec<String> {
    let mut request = json!({"op":"snapshot","view":"mine","per":25,"recent":15});
    if let Some(cwd) = cwd {
        request["recent_cwd"] = json!(cwd);
    }
    library(db, home, request)["recent"]
        .as_array()
        .unwrap()
        .iter()
        .map(|s| s["uid"].as_str().unwrap().to_owned())
        .collect()
}

#[test]
fn recents_scope_to_the_panel_folder_like_worktree_search() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let repo = home.join("repo");
    let sub = repo.join("sub");
    let other = home.join("other");
    let empty = home.join("empty");
    for folder in [&sub, &other, &empty, &repo.join(".git")] {
        std::fs::create_dir_all(folder).unwrap();
    }
    // A repository marker is enough for Worktree scope: chats started in `repo` and in
    // `repo/sub` share one worktree root without running Git.
    std::fs::write(repo.join(".git/HEAD"), "ref: refs/heads/main\n").unwrap();
    for i in 0..10 {
        seed(&home, &format!("root{i}"), &repo, 100 + i);
        seed(&home, &format!("sub{i}"), &sub, 200 + i);
    }
    for i in 0..3 {
        seed(&home, &format!("other{i}"), &other, 300 + i);
    }
    run(&db, &home, &["index"]);
    // Absent `recent_cwd` keeps the global newest-first list, capped at 15.
    let all = scoped_recents(&db, &home, None);
    assert_eq!(all.len(), 15);
    assert_eq!(all.first().map(String::as_str), Some("omp:other2"));
    assert!(all.iter().any(|uid| uid == "omp:other0"));
    // This folder keeps the 15 newest chats under the repository worktree, including
    // chats started in its subfolders, exactly as Search's Worktree scope does.
    let scoped = scoped_recents(&db, &home, Some(&sub));
    assert_eq!(scoped.len(), 15);
    assert!(scoped
        .iter()
        .all(|uid| uid.starts_with("omp:sub") || uid.starts_with("omp:root")));
    assert_eq!(scoped.first().map(String::as_str), Some("omp:sub9"));
    let search = run(
        &db,
        &home,
        &[
            "query",
            "--scope",
            "workspace",
            "--cwd",
            sub.to_str().unwrap(),
            "--limit",
            "15",
            "--q",
            "",
        ],
    );
    assert_eq!(scoped, uids(&search["sessions"]));
    assert_eq!(
        scoped_recents(&db, &home, Some(&other)),
        ["omp:other2", "omp:other1", "omp:other0"]
    );
    assert!(scoped_recents(&db, &home, Some(&empty)).is_empty());
    // Archived chats stay out of both scopes, and the global list still hides them.
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:sub9","archived":true}),
    );
    assert_eq!(
        scoped_recents(&db, &home, Some(&sub)).first().map(String::as_str),
        Some("omp:sub8")
    );
    assert!(!scoped_recents(&db, &home, None)
        .iter()
        .any(|uid| uid == "omp:sub9"));
}

#[cfg(unix)]
#[test]
fn folder_scopes_find_chats_through_a_symlinked_panel_folder() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let repo = home.join("repo");
    let plain = home.join("plain");
    for folder in [&repo.join("sub"), &plain, &repo.join(".git")] {
        std::fs::create_dir_all(folder).unwrap();
    }
    std::fs::write(repo.join(".git/HEAD"), "ref: refs/heads/main\n").unwrap();
    // Harnesses record the resolved directory, as Claude Code records /private/tmp for /tmp.
    seed(&home, "repo", &repo.join("sub").canonicalize().unwrap(), 100);
    seed(&home, "plain", &plain.canonicalize().unwrap(), 200);
    run(&db, &home, &["index"]);
    // The panel follows the shell, which keeps the symlinked spelling.
    let alias = temp.path().join("alias");
    std::os::unix::fs::symlink(&home, &alias).unwrap();
    assert_eq!(scoped_recents(&db, &home, Some(&alias.join("plain"))), ["omp:plain"]);
    let sub = alias.join("repo/sub");
    assert_eq!(scoped_recents(&db, &home, Some(&sub)), ["omp:repo"]);
    for scope in ["workspace", "repository"] {
        let search = run(&db, &home, &["query", "--scope", scope, "--cwd", sub.to_str().unwrap(), "--q", ""]);
        assert_eq!(uids(&search["sessions"]), ["omp:repo"], "{scope} scope");
    }
}

#[test]
fn scoped_recents_hide_ignored_sources_before_the_cap() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let repo = home.join("repo");
    let sub = repo.join("sub");
    let other = home.join("other");
    for folder in [&sub, &other, &repo.join(".git")] {
        std::fs::create_dir_all(folder).unwrap();
    }
    std::fs::write(repo.join(".git/HEAD"), "ref: refs/heads/main\n").unwrap();
    for i in 0..20 {
        seed(&home, &format!("sub{i}"), &sub, 200 + i);
    }
    for i in 0..3 {
        seed(&home, &format!("root{i}"), &repo, 100 + i);
        seed(&home, &format!("other{i}"), &other, 300 + i);
    }
    run(&db, &home, &["index"]);
    assert_eq!(scoped_recents(&db, &home, Some(&sub)).len(), 15);
    library(
        &db,
        &home,
        json!({"op":"source-ignore","path":sub.to_str().unwrap()}),
    );
    // The 20 newest chats in the worktree are ignored, so the cap must count what is
    // left instead of truncating first and then hiding every row.
    let scoped = scoped_recents(&db, &home, Some(&sub));
    assert_eq!(scoped, ["omp:root2", "omp:root1", "omp:root0"]);
    let search = run(
        &db,
        &home,
        &[
            "query",
            "--scope",
            "workspace",
            "--cwd",
            sub.to_str().unwrap(),
            "--limit",
            "15",
            "--q",
            "",
        ],
    );
    assert_eq!(search["total"], 3);
    assert_eq!(scoped, uids(&search["sessions"]));
    // The global list hides them too, and it also fills its cap after filtering.
    let all = scoped_recents(&db, &home, None);
    assert_eq!(all.len(), 6);
    assert!(all.iter().all(|uid| !uid.starts_with("omp:sub")));
    assert_eq!(all.first().map(String::as_str), Some("omp:other2"));
}

#[test]
fn user_titles_win_and_are_searchable() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let app = home.join("app");
    std::fs::create_dir_all(&app).unwrap();
    let db = temp.path().join("index.sqlite");
    let source = seed(&home, "chat", &app, 100);
    run(&db, &home, &["index"]);
    let snapshot_chat = || {
        snapshot(&db, &home)["recent"]
            .as_array()
            .unwrap()
            .iter()
            .find(|chat| chat["uid"] == "omp:chat")
            .cloned()
            .unwrap()
    };
    let original = snapshot_chat()["title"].as_str().unwrap().to_owned();
    assert_eq!(original, "shared searchable needle");
    let preview_title = || {
        library(&db, &home, json!({"op":"transcript","uid":"omp:chat"}))["title"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:chat","title":"改过的标题"}),
    );
    let chat = snapshot_chat();
    assert_eq!(chat["title"], "改过的标题");
    assert_eq!(chat["renamed"], true);
    assert_eq!(preview_title(), "改过的标题", "the preview header shows the user title");
    let found = run(&db, &home, &["query", "--q", "改过"]);
    assert_eq!(found["total"], 1);
    assert_eq!(uids(&found["sessions"]), ["omp:chat"]);

    let mut content = std::fs::read_to_string(&source).unwrap();
    content.push_str(
        &json!({"type":"message","timestamp":101,"message":{"role":"assistant","content":[{"type":"text","text":"another reply"}]}})
            .to_string(),
    );
    content.push('\n');
    std::fs::write(&source, content).unwrap();
    run(&db, &home, &["index"]);
    let chat = snapshot_chat();
    assert_eq!(chat["title"], "改过的标题");
    assert_eq!(chat["renamed"], true);
    assert_eq!(preview_title(), "改过的标题", "the preview header keeps the user title after reindex");
    assert_eq!(run(&db, &home, &["query", "--q", "改过"])["total"], 1);

    library(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:chat","title":""}),
    );
    let chat = snapshot_chat();
    assert_eq!(chat["title"], original);
    assert_eq!(chat["renamed"], false);
    assert_eq!(preview_title(), original, "the preview header returns to the indexed title after clearing");
    assert_eq!(run(&db, &home, &["query", "--q", "改过"])["total"], 0);

    let error = fails(
        &db,
        &home,
        json!({"op":"chat-update","uid":"omp:chat","title":"a".repeat(201)}),
    );
    assert!(error.contains("标题"), "{error}");
}

#[test]
fn project_defaults_survive_and_validate() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let folder = home.join("app");
    std::fs::create_dir_all(&folder).unwrap();
    let db = temp.path().join("index.sqlite");
    let saved = library(
        &db,
        &home,
        json!({
            "op":"project-save","name":"Defaults","icon":"folder","folders":[folder],
            "default_harness":"omp","default_model":"opus"
        }),
    );
    let id = saved["project"]["id"].as_str().unwrap().to_owned();
    assert_eq!(saved["project"]["default_harness"], "omp");
    assert_eq!(saved["project"]["default_model"], "opus");
    let snap = snapshot(&db, &home);
    assert_eq!(project(&snap, &id)["default_harness"], "omp");
    assert_eq!(project(&snap, &id)["default_model"], "opus");

    library(
        &db,
        &home,
        json!({"op":"project-save","id":id,"name":"Defaults","icon":"folder","folders":[folder]}),
    );
    let snap = snapshot(&db, &home);
    assert!(project(&snap, &id)["default_harness"].is_null());
    assert!(project(&snap, &id)["default_model"].is_null());

    for request in [
        json!({"op":"project-save","id":id,"name":"Defaults","icon":"folder","folders":[folder],"default_model":"opus"}),
        json!({"op":"project-save","id":id,"name":"Defaults","icon":"folder","folders":[folder],"default_harness":"omp","default_model":"--evil"}),
        json!({"op":"project-save","id":id,"name":"Defaults","icon":"folder","folders":[folder],"default_harness":"omp","default_model":"a b"}),
    ] {
        let error = fails(&db, &home, request);
        assert!(error.contains("默认模型"), "{error}");
    }
}

#[test]
fn library_v4_upgrades_without_losing_rows() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let folder = home.join("project");
    std::fs::create_dir_all(&folder).unwrap();
    let db = temp.path().join("index.sqlite");
    seed(&home, "legacy", &folder, 100);
    seed(&home, "archived", &folder, 200);
    run(&db, &home, &["index"]);
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    conn.execute_batch(
        "
        CREATE TABLE projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,icon TEXT NOT NULL,created_ms INTEGER NOT NULL);
        CREATE TABLE project_folders(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,position INTEGER NOT NULL,path TEXT NOT NULL,PRIMARY KEY(project_id,position),UNIQUE(project_id,path));
        CREATE TABLE chat_state(uid TEXT PRIMARY KEY,assignment TEXT NOT NULL DEFAULT 'automatic',project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,pinned_ms INTEGER,archived_ms INTEGER);
        CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE project_chats(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,uid TEXT NOT NULL,PRIMARY KEY(project_id,uid));
        CREATE TABLE ignored_sources(path TEXT PRIMARY KEY,resolved TEXT NOT NULL);
        CREATE TABLE chat_titles(uid TEXT PRIMARY KEY,title TEXT NOT NULL,generated_ms INTEGER,fail_ms INTEGER,last_error TEXT);
        INSERT INTO projects VALUES(1,'Legacy','code',100);
        INSERT INTO chat_state VALUES('omp:legacy','automatic',NULL,100,NULL),('omp:archived','automatic',NULL,NULL,100);
        INSERT INTO settings VALUES('default_harness','\"omp\"');
        PRAGMA user_version=4;",
    )
    .unwrap();
    conn.execute(
        "INSERT INTO project_folders VALUES(1,0,?)",
        [folder.to_str().unwrap()],
    )
    .unwrap();
    drop(conn);

    let snap = snapshot(&db, &home);
    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    assert_eq!(
        conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        6
    );
    assert_eq!(project(&snap, "1")["name"], "Legacy");
    assert!(project(&snap, "1")["default_harness"].is_null());
    assert!(project(&snap, "1")["default_model"].is_null());
    assert_eq!(uids(&snap["pinned"]), ["omp:legacy"]);
    assert_eq!(snap["settings"]["default_harness"], "omp");
    let archived = library(&db, &home, json!({"op":"archived","limit":50,"offset":0}));
    assert_eq!(uids(&archived["sessions"]), ["omp:archived"]);
}

#[test]
fn chats_update_changes_every_chat_or_none() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("repo");
    std::fs::create_dir_all(&folder).unwrap();
    seed(&home, "a", &folder, 100);
    seed(&home, "b", &folder, 200);
    run(&db, &home, &["index"]);
    let pair = json!(["omp:a", "omp:b"]);

    library(&db, &home, json!({"op":"chats-update","uids":pair,"archived":true}));
    let archived = library(&db, &home, json!({"op":"archived","limit":50,"offset":0}));
    let mut got = uids(&archived["sessions"]);
    got.sort();
    assert_eq!(got, ["omp:a", "omp:b"]);
    assert!(uids(&snapshot(&db, &home)["recent"]).is_empty());

    library(&db, &home, json!({"op":"chats-update","uids":pair,"archived":false}));
    let snap = snapshot(&db, &home);
    let mut got = uids(&snap["recent"]);
    got.sort();
    assert_eq!(got, ["omp:a", "omp:b"]);

    fails(&db, &home, json!({"op":"chats-update","uids":pair,"archived":true,"assignment":{"mode":"project","project_id":"99"}}));
    let snap = snapshot(&db, &home);
    let mut got = uids(&snap["recent"]);
    got.sort();
    assert_eq!(got, ["omp:a", "omp:b"], "failed batch must leave both unarchived");

    fails(&db, &home, json!({"op":"chats-update","uids":[],"archived":true}));
    let many: Vec<String> = (0..201).map(|i| format!("omp:{i}")).collect();
    fails(&db, &home, json!({"op":"chats-update","uids":many,"archived":true}));
    fails(&db, &home, json!({"op":"chats-update","uids":[""],"archived":true}));
}

#[test]
fn unread_marks_survive_a_rebuild_and_reach_marked() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("repo");
    std::fs::create_dir_all(&folder).unwrap();
    seed(&home, "a", &folder, 100);
    run(&db, &home, &["index"]);

    library(&db, &home, json!({"op":"chats-update","uids":["omp:a"],"unread":true}));
    let snap = snapshot(&db, &home);
    assert_eq!(snap["recent"][0]["unread"], true);
    assert_eq!(uids(&snap["marked"]), ["omp:a"]);

    std::fs::remove_file(&db).unwrap();
    run(&db, &home, &["index"]);
    assert_eq!(uids(&snapshot(&db, &home)["marked"]), ["omp:a"]);

    library(&db, &home, json!({"op":"chats-update","uids":["omp:a"],"unread":false}));
    assert!(uids(&snapshot(&db, &home)["marked"]).is_empty());
}

#[test]
fn snoozed_chats_leave_the_lists_until_due() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("repo");
    std::fs::create_dir_all(&folder).unwrap();
    let parent_file = seed(&home, "first", &folder, 200);
    seed(&home, "second", &folder, 100);
    let nested = parent_file.parent().unwrap().join("first");
    std::fs::create_dir_all(&nested).unwrap();
    let records = [
        json!({"type":"session","id":"child","cwd":folder,"timestamp":190,"parentSession":parent_file.to_string_lossy()}),
        json!({"type":"message","timestamp":195,"message":{"role":"user","content":[{"type":"text","text":"child work"}]}}),
    ];
    std::fs::write(
        nested.join("Worker.jsonl"),
        records.iter().map(Value::to_string).collect::<Vec<_>>().join("\n") + "\n",
    )
    .unwrap();
    run(&db, &home, &["index"]);
    library(&db, &home, json!({"op":"chat-update","uid":"omp:first","pinned":true}));
    let pid = create(&db, &home, "Repo", json!([folder.to_string_lossy()]));

    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_millis() as i64;
    let until = now + 3_600_000;
    library(&db, &home, json!({"op":"chats-update","uids":["omp:first"],"snooze_until_ms":until}));
    let snap = snapshot(&db, &home);
    let proj = project(&snap, &pid);
    assert_eq!(proj["count"], 1);
    assert_eq!(uids(&proj["sessions"]), ["omp:second"]);
    assert_eq!(uids(&snap["pinned"]), [] as [&str; 0]);
    assert!(!uids(&snap["recent"]).contains(&"omp:first"));
    assert_eq!(uids(&snap["snoozed"]), ["omp:first"]);
    assert_eq!(snap["snoozed"][0]["snooze_until_ms"], until);

    let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let group = disc["projects"].as_array().unwrap().iter().find(|g| g["sessions"].as_array().unwrap().iter().any(|s| s["uid"] == "omp:second")).unwrap();
    assert_eq!(uids(&group["sessions"]), ["omp:second"]);

    let found = run(&db, &home, &["query", "--q", "needle"]);
    assert!(uids(&found["sessions"]).contains(&"omp:first"), "query still finds snoozed chats");

    let err = fails(&db, &home, json!({"op":"chats-update","uids":["omp:first"],"snooze_until_ms":1}));
    assert!(err.contains("提醒时间"), "{err}");

    library(&db, &home, json!({"op":"chats-update","uids":["omp:first"],"snooze_until_ms":null,"unread":true}));
    assert_eq!(snapshot(&db, &home)["recent"][0]["unread"], true);
    library(&db, &home, json!({"op":"chats-update","uids":["omp:first"],"snooze_until_ms":until}));
    assert_eq!(snapshot(&db, &home)["snoozed"][0]["unread"], false, "snoozing clears unread");

    let conn = rusqlite::Connection::open(temp.path().join("library.sqlite")).unwrap();
    conn.execute("UPDATE chat_state SET snooze_until_ms=1 WHERE uid='omp:first'", []).unwrap();
    drop(conn);
    let snap = snapshot(&db, &home);
    assert!(uids(&snap["recent"]).contains(&"omp:first"));
    assert!(uids(&snap["marked"]).contains(&"omp:first"));
    assert!(uids(&snap["snoozed"]).is_empty());

    library(&db, &home, json!({"op":"chats-update","uids":["omp:first"],"snooze_until_ms":null}));
    assert!(uids(&snapshot(&db, &home)["marked"]).is_empty());
}

#[test]
fn pinned_child_follows_parent_reminder() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("repo");
    std::fs::create_dir_all(&folder).unwrap();
    let parent_file = seed(&home, "parent", &folder, 200);
    let nested = parent_file.parent().unwrap().join("parent");
    std::fs::create_dir_all(&nested).unwrap();
    let records = [
        json!({"type":"session","id":"child","cwd":folder,"timestamp":190,"parentSession":parent_file.to_string_lossy()}),
        json!({"type":"message","timestamp":195,"message":{"role":"user","content":[{"type":"text","text":"child work"}]}}),
    ];
    std::fs::write(nested.join("Child.jsonl"), records.iter().map(Value::to_string).collect::<Vec<_>>().join("\n") + "\n").unwrap();
    run(&db, &home, &["index"]);
    library(&db, &home, json!({"op":"chat-update","uid":"omp:child","pinned":true}));
    assert_eq!(uids(&snapshot(&db, &home)["pinned"]), ["omp:child"]);
    let until = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_millis() as i64 + 3_600_000;
    library(&db, &home, json!({"op":"chats-update","uids":["omp:parent"],"snooze_until_ms":until}));
    assert!(uids(&snapshot(&db, &home)["pinned"]).is_empty(), "pinned child leaves pinned while its parent is snoozed");
    library(&db, &home, json!({"op":"chats-update","uids":["omp:parent"],"snooze_until_ms":null}));
    assert_eq!(uids(&snapshot(&db, &home)["pinned"]), ["omp:child"], "pinned child returns when the reminder is cleared");
}

#[test]
fn automatic_order_can_follow_creation() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let f1 = home.join("one");
    let f2 = home.join("two");
    std::fs::create_dir_all(&f1).unwrap();
    std::fs::create_dir_all(&f2).unwrap();
    seed(&home, "newer-chat", &f1, 2000);
    seed(&home, "older-chat", &f2, 1000);
    run(&db, &home, &["index"]);
    let p1 = create(&db, &home, "Older", json!([f1.to_string_lossy()]));
    std::thread::sleep(std::time::Duration::from_millis(10));
    let p2 = create(&db, &home, "Newer", json!([f2.to_string_lossy()]));

    let snap = snapshot(&db, &home);
    let ids: Vec<&str> = snap["projects"].as_array().unwrap().iter().map(|p| p["id"].as_str().unwrap()).collect();
    assert_eq!(ids, [p1.as_str(), p2.as_str()]);

    fails(&db, &home, json!({"op":"settings-update","project_sort":"name"}));
    let res = library(&db, &home, json!({"op":"settings-update","project_sort":"created"}));
    assert_eq!(res["settings"]["project_sort"], "created");
    assert_eq!(snapshot(&db, &home)["settings"]["project_sort"], "created");
    let snap = snapshot(&db, &home);
    let ids: Vec<&str> = snap["projects"].as_array().unwrap().iter().map(|p| p["id"].as_str().unwrap()).collect();
    assert_eq!(ids, [p2.as_str(), p1.as_str()]);

    // Group two gains the most recently updated chat, but group one's earliest chat started later.
    seed(&home, "bump", &f2, 5000);
    run(&db, &home, &["index"]);
    library(&db, &home, json!({"op":"settings-update","project_sort":"updated"}));
    let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let roots: Vec<&str> = disc["projects"].as_array().unwrap().iter().map(|g| g["root"].as_str().unwrap()).collect();
    assert!(roots[0].ends_with("two"), "{roots:?}");
    library(&db, &home, json!({"op":"settings-update","project_sort":"created"}));
    let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let roots: Vec<&str> = disc["projects"].as_array().unwrap().iter().map(|g| g["root"].as_str().unwrap()).collect();
    assert!(roots[0].ends_with("one") && roots[1].ends_with("two"), "{roots:?}");
}

#[test]
fn a_project_without_chats_counts_from_its_creation() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("empty");
    std::fs::create_dir_all(&folder).unwrap();
    let before = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_millis() as i64;
    let id = create(&db, &home, "Empty", json!([folder.to_string_lossy()]));
    let snap = snapshot(&db, &home);
    let row = project(&snap, &id);
    assert_eq!(row["count"], 0);
    assert!(row["updated_ms"].as_i64().unwrap() >= before, "{row}");
}

#[test]
fn one_hidden_folder_can_return() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let r1 = home.join("r1");
    let r2 = home.join("r2");
    std::fs::create_dir_all(&r1).unwrap();
    std::fs::create_dir_all(&r2).unwrap();
    seed(&home, "a", &r1, 100);
    seed(&home, "b", &r2, 200);
    run(&db, &home, &["index"]);
    let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let roots: Vec<String> = disc["projects"].as_array().unwrap().iter().map(|g| g["root"].as_str().unwrap().to_owned()).collect();
    assert_eq!(roots.len(), 2);
    library(&db, &home, json!({"op":"root-hide","root":roots[0]}));
    library(&db, &home, json!({"op":"root-hide","root":roots[1]}));
    let res = library(&db, &home, json!({"op":"root-unhide","root":roots[0]}));
    assert_eq!(res, json!({"hidden":1}));
    let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":25,"recent":15}));
    let left: Vec<&str> = disc["projects"].as_array().unwrap().iter().map(|g| g["root"].as_str().unwrap()).collect();
    assert_eq!(left, [roots[0].as_str()]);
    let res = library(&db, &home, json!({"op":"root-unhide","root":roots[0]}));
    assert_eq!(res, json!({"hidden":1}));
}

#[test]
fn a_saved_folder_marks_its_group_until_a_chat_leaves_every_project() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let saved = home.join("work").join("saved");
    let inside = home.join("work").join("inside");
    std::fs::create_dir_all(&saved).unwrap();
    std::fs::create_dir_all(&inside).unwrap();
    seed(&home, "a", &saved, 100);
    seed(&home, "b", &saved, 200);
    seed(&home, "c", &inside, 300);
    run(&db, &home, &["index"]);
    let curated = |name: &str| {
        let disc = library(&db, &home, json!({"op":"snapshot","view":"discovered","per":1,"recent":0}));
        let group = disc["projects"].as_array().unwrap().iter().find(|g| g["root"].as_str().unwrap().ends_with(name)).unwrap().clone();
        group["curated"].as_bool().unwrap()
    };
    assert!(!curated("saved"));
    create(&db, &home, "Saved", json!([saved.to_string_lossy()]));
    assert!(curated("saved"));

    let other = create(&db, &home, "Work", json!([home.join("work").to_string_lossy()]));
    assert!(!curated("inside"), "a parent folder's project does not replace the subfolder's group");

    library(&db, &home, json!({"op":"chat-update","uid":"omp:a","assignment":{"mode":"project","project_id":other}}));
    assert!(curated("saved"), "a chat moved to another project is still listed there");
    library(&db, &home, json!({"op":"chat-update","uid":"omp:a","assignment":{"mode":"none"}}));
    assert!(!curated("saved"), "a chat outside every project keeps its group");
}

fn git(dir: &Path, args: &[&str]) {
    let out = Command::new("git")
        .arg("-C")
        .arg(dir)
        .args([
            "-c", "user.name=Test",
            "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false",
            "-c", "init.defaultBranch=main",
        ])
        .args(args)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "git {}: {}",
        args.join(" "),
        String::from_utf8_lossy(&out.stderr)
    );
}

#[test]
fn git_status_counts_and_skips() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let repo = temp.path().join("repo");
    std::fs::create_dir_all(&repo).unwrap();
    git(&repo, &["init"]);
    std::fs::write(repo.join("tracked.txt"), "one\n").unwrap();
    git(&repo, &["add", "tracked.txt"]);
    git(&repo, &["commit", "-m", "initial"]);
    std::fs::write(repo.join("tracked.txt"), "changed\n").unwrap();
    std::fs::write(repo.join("untracked.txt"), "new\n").unwrap();

    let plain = temp.path().join("plain");
    std::fs::create_dir_all(&plain).unwrap();
    let missing = temp.path().join("missing");

    let answer = library(
        &db,
        &home,
        json!({"op":"git-status","roots":[repo, plain, missing]}),
    );
    let repos = answer["repos"].as_object().unwrap();
    assert_eq!(repos.len(), 1, "{answer}");
    let entry = &repos[repo.to_str().unwrap()];
    assert_eq!(entry["dirty"], 2);
    assert_eq!(entry["ahead"], 0);
    assert_eq!(entry["behind"], 0);
    assert_eq!(entry["branch"], "main");

    let clone = temp.path().join("clone");
    git(
        temp.path(),
        &["clone", repo.to_str().unwrap(), clone.to_str().unwrap()],
    );
    std::fs::write(clone.join("tracked.txt"), "three\n").unwrap();
    git(&clone, &["add", "tracked.txt"]);
    git(&clone, &["commit", "-m", "second"]);
    let answer = library(
        &db,
        &home,
        json!({"op":"git-status","roots":[clone]}),
    );
    let entry = &answer["repos"][clone.to_str().unwrap()];
    assert_eq!(entry["branch"], "main");
    assert_eq!(entry["dirty"], 0);
    assert_eq!(entry["ahead"], 1);
    assert_eq!(entry["behind"], 0);

    for mut request in [json!({"op":"git-status"}), json!({"op":"prs","refresh":false})] {
        for roots in [json!([]), json!(["relative/path"])] {
            request["roots"] = roots;
            let error = fails(&db, &home, request.clone());
            assert!(error.contains("absolute"), "{request}: {error}");
        }
    }
}

fn plain_canonical(path: &Path) -> PathBuf {
    let canonical = std::fs::canonicalize(path).unwrap();
    #[cfg(windows)]
    {
        let text = canonical.to_string_lossy();
        if let Some(rest) = text.strip_prefix(r"\\?\") {
            return PathBuf::from(rest);
        }
    }
    canonical
}

fn fake_omp(home: &Path, args_log: &Path, code_file: &Path) {
    let bin = home.join(".local/bin");
    std::fs::create_dir_all(&bin).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fn quoted(path: &Path) -> String {
            format!("'{}'", path.to_string_lossy().replace('\'', "'\\''"))
        }
        let args = quoted(args_log);
        let code = quoted(code_file);
        let sessions = quoted(&home.join(".omp/agent/sessions"));
        let script = format!(
            r#"#!/bin/sh
if [ "$1" = "--help" ]; then echo "omp v0.0.0-test"; exit 0; fi
if [ "$1" = "mv" ] && [ "$2" = "--help" ]; then
  echo "Usage: omp mv SOURCE DESTINATION [FLAGS]"
  echo "      --virtual  You already moved the directory: ..."
  exit 0
fi
for arg in "$@"; do printf '%s\n' "$arg" >> {args}; done
code=0
if [ -f {code} ]; then IFS= read -r code < {code}; fi
if [ "$code" = "noop" ]; then exit 0; fi
if [ "$code" != "0" ]; then
  echo "omp first failure line" >&2
  echo "omp mv failed: simulated" >&2
else
  mv {sessions}/fixture {sessions}/relocated
fi
exit "${{code:-0}}"
"#
        );
        let path = bin.join("omp");
        std::fs::write(&path, script).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    #[cfg(windows)]
    {
        let args = args_log.to_string_lossy();
        let code = code_file.to_string_lossy();
        let sessions = home
            .join(".omp/agent/sessions")
            .to_string_lossy()
            .replace('/', "\\");
        let script = format!(
            r#"@echo off
if "%~1"=="--help" (
  echo omp v0.0.0-test
  exit /b 0
)
if "%~1"=="mv" (
  if "%~2"=="--help" (
    echo Usage: omp mv SOURCE DESTINATION [FLAGS]
    echo       --virtual  You already moved the directory: ...
    exit /b 0
  )
)
:loop
if "%~1"=="" goto done
>>"{args}" echo(%~1
shift
goto loop
:done
set "CODE=0"
if exist "{code}" set /p CODE=<"{code}"
if "%CODE%"=="noop" exit /b 0
if "%CODE%"=="0" move "{sessions}\fixture" "{sessions}\relocated" >NUL
if not "%CODE%"=="0" (
  echo omp first failure line 1>&2
  echo omp mv failed: simulated 1>&2
)
exit /b %CODE%
"#
        )
        .replace('\n', "\r\n");
        std::fs::write(bin.join("omp.cmd"), script).unwrap();
    }
}

fn library_with_path(
    db: &Path,
    home: &Path,
    request: Value,
    path: &std::ffi::OsStr,
) -> Output {
    let mut child = Command::new(BIN)
        .env("TERN_PROJECTS_HOME", home)
        .env("PATH", path)
        .arg("--db")
        .arg(db)
        .arg("library")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(request.to_string().as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}

#[test]
fn relocate_runs_omp_and_moves_library_paths() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let old_raw = home.join("old-moved");
    let new_raw = home.join("new-place");
    let extra_raw = home.join("extra");
    for dir in [&old_raw, &new_raw, &extra_raw] {
        std::fs::create_dir_all(dir).unwrap();
    }
    let old = plain_canonical(&old_raw);
    let new = plain_canonical(&new_raw);
    let extra = plain_canonical(&extra_raw);
    let from = old.to_str().unwrap().to_owned();
    let to = new.to_str().unwrap().to_owned();

    seed(&home, "one", &old, 100);
    seed(&home, "two", &old, 200);
    let claude_dir = home.join(".claude/projects/fixture");
    std::fs::create_dir_all(&claude_dir).unwrap();
    std::fs::write(
        claude_dir.join("other.jsonl"),
        format!(
            "{}\n",
            json!({
                "type":"user","cwd":old,"timestamp":"1970-01-01T00:00:01.000Z",
                "message":{"role":"user","content":[{"type":"text","text":"Other tool chat"}]}
            })
        ),
    )
    .unwrap();
    run(&db, &home, &["index"]);
    let project_a = create(&db, &home, "A", json!([old, extra]));
    let project_b = create(&db, &home, "B", json!([old, new]));
    // The folder has moved: its old path no longer exists, chats still index there.
    std::fs::remove_dir_all(&old).unwrap();

    let discovered = library(
        &db,
        &home,
        json!({"op":"snapshot","view":"discovered","per":25,"recent":15}),
    );
    let group = discovered["projects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|g| g["root"] == from)
        .unwrap_or_else(|| panic!("missing discovered group {from}: {discovered}"));
    assert_eq!(group["missing"], true);
    assert_eq!(group["count"], 3);
    assert_eq!(group["omp_count"], 2);
    assert_eq!(group["count"].as_i64().unwrap() - group["omp_count"].as_i64().unwrap(), 1);

    let project_key = format!("project:{project_a}");
    let old_key = format!("discovered:{from}");
    let new_key = format!("discovered:{to}");
    library(&db, &home, json!({"op":"project-pin","key":project_key,"pinned":true}));
    library(&db, &home, json!({"op":"project-pin","key":new_key,"pinned":true}));
    library(&db, &home, json!({"op":"project-pin","key":old_key,"pinned":true}));
    library(&db, &home, json!({"op":"project-order","keys":[old_key, project_key],"pinned":false}));
    let hidden_extra = home.join("hidden-extra").to_str().unwrap().to_owned();
    library(&db, &home, json!({"op":"root-hide","root":hidden_extra}));
    library(&db, &home, json!({"op":"root-hide","root":from}));
    library(&db, &home, json!({"op":"root-hide","root":to}));

    let args_log = temp.path().join("omp-args.log");
    let code_file = temp.path().join("omp-exit");
    std::fs::write(&code_file, if cfg!(windows) { "0" } else { "0\n" }).unwrap();
    fake_omp(&home, &args_log, &code_file);
    let path_env: std::ffi::OsString = if cfg!(windows) {
        let root = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
        PathBuf::from(root).join("System32").into_os_string()
    } else {
        let empty = temp.path().join("empty-path");
        std::fs::create_dir_all(&empty).unwrap();
        empty.into_os_string()
    };
    let call = |request: Value| library_with_path(&db, &home, request, &path_env);

    let before_invalid = snapshot(&db, &home);
    let cases = [
        (
            json!({"op":"relocate","from":extra,"to":new}),
            "仍然存在",
        ),
        (
            json!({"op":"relocate","from":old,"to":home.join("missing-new")}),
            "directory",
        ),
        (
            {
                let inside_from = home.join("inside-src");
                let inside_to = inside_from.join("nested");
                std::fs::create_dir_all(&inside_to).unwrap();
                let inside_from = plain_canonical(&inside_from);
                let inside_to = plain_canonical(&inside_to);
                json!({"op":"relocate","from":inside_from,"to":inside_to})
            },
            "里面",
        ),
    ];
    for (request, needle) in cases {
        let out = call(request.clone());
        assert!(!out.status.success(), "invalid request succeeded: {request}");
        let stderr = String::from_utf8_lossy(&out.stderr);
        assert!(stderr.contains(needle), "{request}: {stderr}");
        assert!(!args_log.exists(), "invalid request ran omp: {request}");
    }
    assert_eq!(snapshot(&db, &home), before_invalid);

    // OMP may exit 0 without having found a chat to move: that is no success.
    std::fs::write(&code_file, if cfg!(windows) { "noop" } else { "noop\n" }).unwrap();
    let out = call(json!({"op":"relocate","from":from,"to":to}));
    assert!(!out.status.success(), "a move of nothing reported success");
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("没有移动"), "{stderr}");
    assert_eq!(snapshot(&db, &home), before_invalid);
    std::fs::remove_file(&args_log).unwrap();
    std::fs::write(&code_file, if cfg!(windows) { "0" } else { "0\n" }).unwrap();

    let out = call(json!({"op":"relocate","from":from,"to":to}));
    assert!(
        out.status.success(),
        "relocate failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    let answer: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(answer, json!({"ok": true, "left": 0}));
    let arguments: Vec<String> = std::fs::read_to_string(&args_log)
        .unwrap()
        .lines()
        .map(str::to_owned)
        .collect();
    assert_eq!(arguments, ["mv", "--virtual", &from, &to]);

    let after = snapshot(&db, &home);
    let folders = |id: &str| -> Vec<String> {
        project(&after, id)["folders"]
            .as_array()
            .unwrap()
            .iter()
            .map(|f| f.as_str().unwrap().to_owned())
            .collect()
    };
    let to_str = to.clone();
    let extra_str = extra.to_str().unwrap().to_owned();
    let old_str = from.clone();
    assert_eq!(folders(&project_a), [to_str.clone(), extra_str]);
    assert_eq!(
        folders(&project_b),
        [old_str, to_str.clone()],
        "a project that already lists the new root keeps its folders"
    );
    assert_eq!(
        after["settings"]["pinned_projects"],
        json!([new_key, project_key]),
        "pins keep order, follow the moved root and drop the duplicate"
    );
    assert_eq!(after["settings"]["project_order"], json!([new_key, project_key]), "the manual order follows the moved root");
    let conn = rusqlite::Connection::open(db.with_file_name("library.sqlite")).unwrap();
    let hidden_raw: String = conn
        .query_row(
            "SELECT value FROM settings WHERE key='hidden_roots'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let hidden: Value = serde_json::from_str(&hidden_raw).unwrap();
    assert_eq!(
        hidden,
        json!([hidden_extra, to_str]),
        "hidden roots keep order, follow the moved root and drop the duplicate"
    );
    drop(conn);

    // A failing OMP exit reports its last stderr line and leaves the library unchanged.
    std::fs::write(&code_file, if cfg!(windows) { "1" } else { "1\n" }).unwrap();
    std::fs::remove_file(&args_log).unwrap();
    let out = call(json!({"op":"relocate","from":from,"to":to}));
    assert!(!out.status.success(), "failing fake reported success");
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("omp mv failed: simulated"), "{stderr}");
    assert!(!stderr.contains("omp first failure line"), "{stderr}");
    assert_eq!(snapshot(&db, &home), after);
    let conn = rusqlite::Connection::open(db.with_file_name("library.sqlite")).unwrap();
    let hidden_raw: String = conn
        .query_row(
            "SELECT value FROM settings WHERE key='hidden_roots'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(serde_json::from_str::<Value>(&hidden_raw).unwrap(), hidden);
    let arguments: Vec<String> = std::fs::read_to_string(&args_log)
        .unwrap()
        .lines()
        .map(str::to_owned)
        .collect();
    assert_eq!(arguments, ["mv", "--virtual", &from, &to]);
}

fn index_spelling(path: &Path) -> String {
    let text = path.to_string_lossy().into_owned();
    if cfg!(windows) {
        text.replace('/', "\\")
    } else {
        text
    }
}

fn library_with_env(db: &Path, home: &Path, request: Value, env: &[(&str, &str)]) -> Output {
    let mut cmd = Command::new(BIN);
    cmd.env("TERN_PROJECTS_HOME", home)
        .arg("--db")
        .arg(db)
        .arg("library")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    for (key, value) in env {
        cmd.env(key, value);
    }
    let mut child = cmd.spawn().unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(request.to_string().as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}

fn make_dir_link(link: &Path, target: &Path) -> bool {
    #[cfg(windows)]
    {
        if std::os::windows::fs::symlink_dir(target, link).is_ok() {
            return true;
        }
        use std::os::windows::process::CommandExt;
        let command = format!(
            "/C mklink /J \"{}\" \"{}\"",
            link.display(),
            target.display()
        );
        return Command::new("cmd")
            .raw_arg(command)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false);
    }
    #[cfg(not(windows))]
    {
        std::os::unix::fs::symlink(target, link).is_ok()
    }
}

#[test]
fn junk_folders_are_recognised_by_shape() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    std::fs::create_dir_all(&home).unwrap();
    let base = home.join("cases");
    std::fs::create_dir_all(&base).unwrap();
    let named: &[(&str, Option<&str>)] = &[
        ("empty-case", Some("empty")),
        ("tmp", Some("name")),
        ("temp", Some("name")),
        ("tmp-build", Some("name")),
        ("tmp_notes", Some("name")),
        ("temp-run", Some("name")),
        ("temp_logs", Some("name")),
        ("check-smoke", Some("name")),
        ("check_smoke", Some("name")),
        ("run-scratch", Some("name")),
        ("run_scratch", Some("name")),
        ("Claude-Quarantine", Some("name")),
        ("template", None),
        ("claude-temp", None),
        ("smoke-tests", None),
        ("normal-project", None),
    ];
    let mut cases: Vec<(std::path::PathBuf, Option<&str>)> = Vec::new();
    for (name, expected) in named {
        let dir = base.join(name);
        std::fs::create_dir_all(&dir).unwrap();
        if *name != "empty-case" {
            std::fs::write(dir.join("file.txt"), b"x").unwrap();
        }
        seed(&home, name, &dir, 100);
        cases.push((dir, *expected));
    }
    let scratch = home
        .join("Documents")
        .join("Codex")
        .join("2026-12-22")
        .join("run-notes");
    std::fs::create_dir_all(&scratch).unwrap();
    std::fs::write(scratch.join("file.txt"), b"x").unwrap();
    seed(&home, "scratch-run", &scratch, 100);
    cases.push((scratch, Some("scratch")));
    let bad_date = home
        .join("Documents")
        .join("Codex")
        .join("not-a-date")
        .join("run-notes");
    std::fs::create_dir_all(&bad_date).unwrap();
    std::fs::write(bad_date.join("file.txt"), b"x").unwrap();
    seed(&home, "scratch-bad", &bad_date, 100);
    cases.push((bad_date, None));

    run(&db, &home, &["index"]);
    let discovered = library(
        &db,
        &home,
        json!({"op":"snapshot","view":"discovered","per":25,"recent":0}),
    );
    let groups = discovered["projects"].as_array().unwrap();
    for (dir, expected) in &cases {
        let root = index_spelling(dir);
        let group = groups
            .iter()
            .find(|group| group["root"] == root)
            .unwrap_or_else(|| panic!("missing discovered group {root}: {discovered}"));
        assert!(
            group.get("junk").is_some(),
            "every discovered group carries junk: {group}"
        );
        match expected {
            Some(kind) => assert_eq!(group["junk"], json!(kind), "{root}"),
            None => assert!(group["junk"].is_null(), "{root}"),
        }
    }
}

#[test]
fn recycling_moves_only_what_was_confirmed() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let trash = temp.path().join("trash");
    let trash_str = trash.to_string_lossy().into_owned();
    let env = [("TERN_PROJECTS_TRASH", trash_str.as_str())];
    let folder = home.join("tmp-build");
    std::fs::create_dir_all(&folder).unwrap();
    std::fs::write(folder.join("note.txt"), b"scratch").unwrap();
    seed(&home, "junk-one", &folder, 100);
    seed(&home, "junk-two", &folder, 200);
    let changed = home.join("tmp-changed");
    std::fs::create_dir_all(&changed).unwrap();
    std::fs::write(changed.join("a.txt"), b"one").unwrap();
    seed(&home, "changed-one", &changed, 150);
    run(&db, &home, &["index"]);

    let discovered = library(
        &db,
        &home,
        json!({"op":"snapshot","view":"discovered","per":25,"recent":0}),
    );
    let root = index_spelling(&folder);
    let group = discovered["projects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|group| group["root"] == root)
        .unwrap_or_else(|| panic!("missing group {root}: {discovered}"));
    assert_eq!(group["junk"], "name");

    let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
    assert!(checked["blocked_reason"].is_null(), "{checked}");
    assert_eq!(checked["root"], root);
    assert_eq!(checked["kind"], "name");
    assert_eq!(checked["files"], 1);
    assert_eq!(checked["bytes"], 7);
    let token = checked["token"].as_str().unwrap();
    assert_eq!(token.len(), 64, "sha-256 hex token: {checked}");

    let out = library_with_env(
        &db,
        &home,
        json!({"op":"junk-delete","root":root,"token":token}),
        &env,
    );
    assert!(
        out.status.success(),
        "junk-delete failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    let answer: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(answer, json!({"ok": true}));
    assert!(!folder.exists(), "the folder left its old place");
    assert!(
        trash.join("tmp-build").join("note.txt").is_file(),
        "the folder moved to TERN_PROJECTS_TRASH"
    );
    let found = run(
        &db,
        &home,
        &[
            "query",
            "--q",
            "shared searchable needle",
            "--scope",
            "all",
            "--sort",
            "updated",
            "--limit",
            "50",
            "--offset",
            "0",
        ],
    );
    let ids = uids(&found["sessions"]);
    assert!(ids.contains(&"omp:junk-one") && ids.contains(&"omp:junk-two"), "chats stay searchable: {found}");

    let changed_root = index_spelling(&changed);
    let checked = library(
        &db,
        &home,
        json!({"op":"junk-check","root":changed_root}),
    );
    assert!(checked["blocked_reason"].is_null(), "{checked}");
    let changed_token = checked["token"].as_str().unwrap().to_owned();
    std::fs::write(changed.join("b.txt"), b"two").unwrap();
    let out = library_with_env(
        &db,
        &home,
        json!({"op":"junk-delete","root":changed_root,"token":changed_token}),
        &env,
    );
    assert!(!out.status.success(), "a changed folder was recycled");
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("目录内容已变化，请重新确认。"), "{stderr}");
    assert!(changed.is_dir() && changed.join("b.txt").is_file(), "the folder stays");
}

#[test]
fn protected_folders_are_never_recycled() {
    let temp = tempfile::tempdir().unwrap();
    let ancestor = temp.path().join("tmp-ancestor");
    let home = ancestor.join("tmp-home");
    let db = temp.path().join("index.sqlite");
    std::fs::create_dir_all(&home).unwrap();
    let trash = temp.path().join("trash");
    let trash_str = trash.to_string_lossy().into_owned();
    let env = [("TERN_PROJECTS_TRASH", trash_str.as_str())];

    seed(&home, "at-home", &home, 100);
    seed(&home, "at-ancestor", &ancestor, 100);

    let missing = home.join("tmp-missing");
    std::fs::create_dir_all(&missing).unwrap();
    std::fs::write(missing.join("file.txt"), b"x").unwrap();
    seed(&home, "missing-one", &missing, 100);

    let normal = home.join("normal-project");
    std::fs::create_dir_all(&normal).unwrap();
    std::fs::write(normal.join("file.txt"), b"x").unwrap();
    seed(&home, "normal-one", &normal, 100);

    let link_target = home.join("link-target");
    std::fs::create_dir_all(&link_target).unwrap();
    let link = home.join("tmp-link");
    assert!(
        make_dir_link(&link, &link_target),
        "cannot create a directory link for the symlink case"
    );
    seed(&home, "link-one", &link, 100);

    let holder = home.join("tmp-holder");
    let child_project = holder.join("child-project");
    std::fs::create_dir_all(&child_project).unwrap();
    std::fs::write(holder.join("file.txt"), b"x").unwrap();
    seed(&home, "holder-one", &holder, 100);

    let owned = home.join("tmp-owned");
    std::fs::create_dir_all(&owned).unwrap();
    std::fs::write(owned.join("file.txt"), b"x").unwrap();
    seed(&home, "owned-one", &owned, 100);

    let bundle = home.join("tmp-bundle");
    let inner = bundle.join("inner-group");
    std::fs::create_dir_all(&inner).unwrap();
    std::fs::write(bundle.join("file.txt"), b"x").unwrap();
    std::fs::write(inner.join("file.txt"), b"x").unwrap();
    seed(&home, "bundle-one", &bundle, 100);
    seed(&home, "inner-one", &inner, 100);

    let git_root = home.join("tmp-gitroot");
    let git_nested = git_root.join("level1").join("level2").join(".git");
    std::fs::create_dir_all(&git_nested).unwrap();
    seed(&home, "git-one", &git_root, 100);

    let many = home.join("tmp-many");
    std::fs::create_dir_all(&many).unwrap();
    for i in 0..2001 {
        std::fs::write(many.join(format!("f{i}.txt")), b"x").unwrap();
    }
    seed(&home, "many-one", &many, 100);

    let big = home.join("tmp-big");
    std::fs::create_dir_all(&big).unwrap();
    let big_file = std::fs::File::create(big.join("big.bin")).unwrap();
    big_file.set_len(201 * 1024 * 1024).unwrap();
    drop(big_file);
    seed(&home, "big-one", &big, 100);

    let drive_root = temp.path().ancestors().last().unwrap().to_path_buf();
    seed(&home, "drive-one", &drive_root, 100);

    let orphan = home.join("tmp-orphan");
    std::fs::create_dir_all(&orphan).unwrap();
    std::fs::write(orphan.join("file.txt"), b"x").unwrap();

    run(&db, &home, &["index"]);
    create(&db, &home, "Contains", json!([child_project]));
    create(&db, &home, "Equals", json!([owned]));
    std::fs::remove_dir_all(&missing).unwrap();

    let assert_blocked = |root: &str, keyword: &str, attempt_delete: bool| -> String {
        let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
        let reason = checked["blocked_reason"]
            .as_str()
            .unwrap_or_else(|| panic!("{root} was not blocked: {checked}"))
            .to_owned();
        assert!(!reason.is_empty(), "{root} has no reason");
        if !keyword.is_empty() {
            assert!(reason.contains(keyword), "{root}: {reason}");
        }
        if attempt_delete {
            let token = checked["token"].as_str().unwrap_or("");
            let out = library_with_env(
                &db,
                &home,
                json!({"op":"junk-delete","root":root,"token":token}),
                &env,
            );
            assert!(!out.status.success(), "blocked folder was recycled: {root}");
            let stderr = String::from_utf8_lossy(&out.stderr);
            assert!(stderr.contains(&reason), "{root}: {stderr}");
        }
        reason
    };

    assert_eq!(
        assert_blocked(&index_spelling(&orphan), "不在项目列表", true),
        "这个目录不在项目列表里"
    );
    assert!(orphan.is_dir());
    assert_blocked(&index_spelling(&missing), "已不存在", true);
    assert!(!missing.exists());
    assert_blocked(&index_spelling(&normal), "规则", true);
    assert!(normal.is_dir());
    assert_blocked(&index_spelling(&link), "链接", true);
    assert!(std::fs::symlink_metadata(&link).is_ok(), "the link stays");
    assert_blocked(&index_spelling(&holder), "项目", true);
    assert!(holder.is_dir());
    assert_blocked(&index_spelling(&owned), "项目", true);
    assert!(owned.is_dir());
    assert_blocked(&index_spelling(&bundle), "项目", true);
    assert!(bundle.is_dir());
    assert_blocked(&index_spelling(&git_root), ".git", true);
    assert!(git_root.is_dir());
    assert_blocked(&index_spelling(&many), "2000", true);
    assert!(many.is_dir());
    assert_blocked(&index_spelling(&big), "200", true);
    assert!(big.is_dir());
    assert_blocked(&index_spelling(&home), "主目录", false);
    assert!(home.is_dir());
    assert_blocked(&index_spelling(&ancestor), "主目录", false);
    assert!(ancestor.is_dir());
    assert_blocked(&index_spelling(&drive_root), "", false);
    assert!(drive_root.is_dir());
}

fn pr_repo(parent: &Path, name: &str, origin: &str, branch: &str) -> PathBuf {
    let dir = parent.join(name);
    std::fs::create_dir_all(&dir).unwrap();
    git(&dir, &["init", "-q"]);
    git(&dir, &["symbolic-ref", "HEAD", branch]);
    git(&dir, &["remote", "add", "origin", origin]);
    dir
}

fn pr_json(number: i64, branch: &str, state: &str, updated: &str, rollup: Value) -> Value {
    json!({
        "number": number,
        "title": format!("PR {number}"),
        "state": state,
        "isDraft": number == 2,
        "isCrossRepository": false,
        "headRefName": branch,
        "url": format!("https://github.com/acme/demo/pull/{number}"),
        "updatedAt": updated,
        "reviewDecision": "APPROVED",
        "statusCheckRollup": rollup,
        "author": {"login": "alice"},
    })
}

fn fake_gh(bin: &Path, calls: &Path, fixture: &Path, fail: &Path) {
    std::fs::create_dir_all(bin).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{}'\nif [ -f '{}' ]; then\n  echo 'To get started with GitHub CLI, please run:  gh auth login' >&2\n  echo 'Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token.' >&2\n  exit 4\nfi\n/bin/cat '{}'\n",
            calls.display(),
            fail.display(),
            fixture.display()
        );
        let path = bin.join("gh");
        std::fs::write(&path, script).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    #[cfg(windows)]
    {
        let script = format!(
            "@echo off\r\n>>\"{}\" echo(%*\r\nif exist \"{}\" (\r\n  echo To get started with GitHub CLI, please run:  gh auth login 1>&2\r\n  echo Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token. 1>&2\r\n  exit /b 4\r\n)\r\ntype \"{}\"\r\n",
            calls.display(),
            fail.display(),
            fixture.display()
        );
        std::fs::write(bin.join("gh.cmd"), script).unwrap();
    }
}

fn test_path(fake_bin: Option<&Path>) -> std::ffi::OsString {
    let mut dirs: Vec<PathBuf> = Vec::new();
    if let Some(bin) = fake_bin {
        dirs.push(bin.to_path_buf());
    }
    let git_name = if cfg!(windows) { "git.exe" } else { "git" };
    let git_dir = std::env::var_os("PATH")
        .and_then(|path| std::env::split_paths(&path).find(|dir| dir.join(git_name).is_file()))
        .expect("git is on PATH");
    dirs.push(git_dir);
    #[cfg(windows)]
    dirs.push(PathBuf::from(r"C:\Windows\System32"));
    std::env::join_paths(dirs).unwrap()
}

fn prs_request(db: &Path, home: &Path, request: Value, path: &std::ffi::OsStr) -> Value {
    let out = library_with_path(db, home, request, path);
    assert!(
        out.status.success(),
        "prs request failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}

#[test]
fn prs_map_branches_summarize_checks_cache_refresh_and_preserve_on_auth_failure() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let bin = temp.path().join("bin");
    let calls = temp.path().join("calls");
    let fail = temp.path().join("fail");
    let fixture = temp.path().join("prs.json");
    let a = pr_repo(temp.path(), "a", "git@github.com:acme/demo.git", "refs/heads/feature");
    let b = pr_repo(temp.path(), "b", "ssh://git@github.com/acme/demo", "refs/heads/draft");
    let c = pr_repo(temp.path(), "c", "https://example.com/acme/demo.git", "refs/heads/main");
    let mut prs = vec![
        pr_json(1, "feature", "MERGED", "2025-01-03T00:00:00Z", json!([])),
        pr_json(2, "draft", "OPEN", "2025-01-02T00:00:00Z", json!([{"status": "IN_PROGRESS"}])),
        pr_json(3, "feature", "OPEN", "2025-01-01T00:00:00Z", json!([{"conclusion": "SUCCESS"}, {"state": "ERROR"}])),
        pr_json(4, "pass", "OPEN", "2024-12-31T00:00:00Z", json!([{"state": "SUCCESS"}])),
        pr_json(5, "none", "OPEN", "2024-12-30T00:00:00Z", json!([])),
    ];
    let mut cross = pr_json(6, "feature", "OPEN", "2025-01-04T00:00:00Z", json!([]));
    cross["isCrossRepository"] = json!(true);
    prs.push(cross);
    std::fs::write(&fixture, Value::Array(prs).to_string()).unwrap();
    fake_gh(&bin, &calls, &fixture, &fail);
    let path = test_path(Some(&bin));
    let roots = json!([a, b, c]);
    let request = json!({"op":"prs","roots":roots});

    let v = prs_request(&db, &home, request.clone(), &path);
    assert_eq!(v["gh"], "ok", "{v}");
    assert_eq!(v["message"], Value::Null);
    assert_eq!(v["repos"][0]["current"]["number"], 3, "a cross-repository PR is not current");
    assert_eq!(v["repos"][0]["current"]["checks"], "failing");
    assert_eq!(v["repos"][1]["current"]["draft"], true);
    assert_eq!(v["repos"][1]["current"]["checks"], "pending");
    assert_eq!(v["repos"][0]["by_branch"]["pass"]["checks"], "passing");
    assert_eq!(v["repos"][0]["by_branch"]["none"]["checks"], Value::Null);
    assert_eq!(v["repos"][0]["by_branch"]["feature"]["number"], 3, "a cross-repository PR is not in by_branch");
    assert_eq!(v["repos"][0]["open"][0]["number"], 6, "a cross-repository PR stays in open");
    assert_eq!(v["repos"][2]["repo"], Value::Null);
    assert_eq!(v["repos"][0]["current"]["updated_ms"], 1735689600000i64);
    assert_eq!(v["repos"][0]["current"]["author"], "alice");
    let logged = std::fs::read_to_string(&calls).unwrap();
    assert_eq!(logged.lines().count(), 1, "one repository queried once: {logged}");
    assert!(logged.contains("-R github.com/acme/demo"), "explicit host: {logged}");
    assert!(logged.contains("isCrossRepository"), "cross-repository flag requested: {logged}");
    assert!(!logged.contains("example.com"), "non-GitHub remote never queried: {logged}");

    prs_request(&db, &home, request.clone(), &path);
    assert_eq!(std::fs::read_to_string(&calls).unwrap().lines().count(), 1);
    prs_request(&db, &home, json!({"op":"prs","roots":roots,"refresh":true}), &path);
    assert_eq!(std::fs::read_to_string(&calls).unwrap().lines().count(), 2);
    let cache_path = db.parent().unwrap().join("prs-cache.json");
    let mut cache: Value = serde_json::from_slice(&std::fs::read(&cache_path).unwrap()).unwrap();
    cache["acme/demo"]["fetched_ms"] = json!(0);
    std::fs::write(&cache_path, cache.to_string()).unwrap();
    prs_request(&db, &home, request.clone(), &path);
    assert_eq!(std::fs::read_to_string(&calls).unwrap().lines().count(), 3);

    std::fs::write(&fail, "").unwrap();
    let v = prs_request(&db, &home, json!({"op":"prs","roots":roots,"refresh":true}), &path);
    assert_eq!(v["gh"], "unauthenticated");
    assert_eq!(v["message"], "GitHub CLI 未登录：在终端运行 gh auth login");
    assert_eq!(v["repos"][0]["current"]["number"], 3);
    let error = v["repos"][0]["error"].as_str().unwrap();
    assert!(
        error.contains("gh auth login") && error.contains("GH_TOKEN"),
        "unauthenticated keeps the whole stderr: {error}"
    );

    std::fs::remove_file(&fail).unwrap();
    std::fs::write(&cache_path, "not json").unwrap();
    let v = prs_request(&db, &home, request.clone(), &path);
    assert_eq!(v["gh"], "ok", "an unreadable cache counts as empty: {v}");
    assert_eq!(v["repos"][0]["current"]["number"], 3);
}

fn fake_gh_error(bin: &Path) {
    std::fs::create_dir_all(bin).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let path = bin.join("gh");
        std::fs::write(&path, "#!/bin/sh\necho 'first line' >&2\necho 'second line' >&2\nexit 1\n").unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    #[cfg(windows)]
    {
        std::fs::write(
            bin.join("gh.cmd"),
            "@echo off\r\necho(first line 1>&2\r\necho(second line 1>&2\r\nexit /b 1\r\n",
        )
        .unwrap();
    }
}

#[test]
fn prs_error_message_is_the_last_stderr_line() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let bin = temp.path().join("bin");
    let repo = pr_repo(temp.path(), "repo", "https://github.com/acme/demo", "refs/heads/main");
    fake_gh_error(&bin);
    let path = test_path(Some(&bin));
    let v = prs_request(&db, &home, json!({"op":"prs","roots":[repo]}), &path);
    assert_eq!(v["gh"], "error");
    assert_eq!(v["message"], "second line");
    assert_eq!(v["repos"][0]["error"], "second line");
    assert!(v["repos"][0]["current"].is_null());
}

#[test]
fn prs_cross_repository_is_not_current_or_by_branch_but_stays_open() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let bin = temp.path().join("bin");
    let calls = temp.path().join("calls");
    let fail = temp.path().join("fail");
    let fixture = temp.path().join("prs.json");
    let repo = pr_repo(temp.path(), "repo", "https://github.com/acme/demo", "refs/heads/feature");
    let mut cross = pr_json(10, "feature", "OPEN", "2025-01-05T00:00:00Z", json!([{"state": "SUCCESS"}]));
    cross["isCrossRepository"] = json!(true);
    let own = pr_json(11, "feature", "OPEN", "2025-01-04T00:00:00Z", json!([{"state": "SUCCESS"}]));
    std::fs::write(&fixture, json!([cross, own]).to_string()).unwrap();
    fake_gh(&bin, &calls, &fixture, &fail);
    let path = test_path(Some(&bin));

    let v = prs_request(&db, &home, json!({"op":"prs","roots":[repo]}), &path);
    assert_eq!(v["gh"], "ok", "{v}");
    assert_eq!(v["repos"][0]["current"]["number"], 11);
    assert_eq!(v["repos"][0]["by_branch"]["feature"]["number"], 11);
    let open: Vec<i64> = v["repos"][0]["open"]
        .as_array()
        .unwrap()
        .iter()
        .map(|p| p["number"].as_i64().unwrap())
        .collect();
    assert!(open.contains(&10) && open.contains(&11), "cross-repository stays in open: {open:?}");
}

#[cfg(windows)]
#[test]
fn prs_reports_missing_when_gh_is_not_installed() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let repo = pr_repo(temp.path(), "repo", "https://github.com/acme/demo", "refs/heads/main");
    let path = test_path(None);
    let v = prs_request(&db, &home, json!({"op":"prs","roots":[repo]}), &path);
    assert_eq!(v["gh"], "missing");
    assert_eq!(v["message"], "没有安装 GitHub CLI（gh）");
    assert_eq!(v["repos"][0]["repo"], "acme/demo");
    assert!(v["repos"][0]["current"].is_null());
    assert!(v["repos"][0]["open"].as_array().unwrap().is_empty());
}

#[test]
fn prs_disabled_setting_runs_no_lock_cache_or_process() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("cache/index.sqlite");
    let bin = temp.path().join("bin");
    let calls = temp.path().join("calls");
    let fail = temp.path().join("fail");
    let fixture = temp.path().join("prs.json");
    let repo = pr_repo(temp.path(), "repo", "https://github.com/acme/demo", "refs/heads/main");
    std::fs::write(&fixture, json!([pr_json(1, "main", "OPEN", "2025-01-01T00:00:00Z", json!([]))]).to_string()).unwrap();
    fake_gh(&bin, &calls, &fixture, &fail);
    let path = test_path(Some(&bin));

    let defaults = library(&db, &home, json!({"op":"settings-update"}));
    assert_eq!(defaults["settings"]["pr_status"], true);
    let updated = library(&db, &home, json!({"op":"settings-update","pr_status":false}));
    assert_eq!(updated["settings"]["pr_status"], false);
    let v = prs_request(&db, &home, json!({"op":"prs","roots":[repo],"refresh":true}), &path);
    assert_eq!(v, json!({"gh":"off","message":null,"repos":[]}));
    assert!(!calls.exists(), "gh must not run while the setting is off");
    assert!(!db.parent().unwrap().join("prs-cache.lock").exists());
    assert!(!db.parent().unwrap().join("prs-cache.json").exists());
}

#[test]
fn hidden_ignored_or_archived_groups_still_protect_contained_folders() {
    for mode in ["hidden", "ignored", "archived"] {
        let temp = tempfile::tempdir().unwrap();
        let home = temp.path().join("home");
        let db = temp.path().join("index.sqlite");
        let trash = temp.path().join("trash");
        let trash_text = trash.to_string_lossy().into_owned();
        let env = [("TERN_PROJECTS_TRASH", trash_text.as_str())];
        let outer = home.join("tmp-work");
        let inner = outer.join("app");
        std::fs::create_dir_all(&inner).unwrap();
        std::fs::write(outer.join("outer.txt"), b"x").unwrap();
        std::fs::write(inner.join("inner.txt"), b"x").unwrap();
        seed(&home, "outer-one", &outer, 100);
        seed(&home, "inner-one", &inner, 100);
        run(&db, &home, &["index"]);
        let outer_root = index_spelling(&outer);
        let inner_root = index_spelling(&inner);
        match mode {
            "hidden" => {
                library(
                    &db,
                    &home,
                    json!({"op":"root-hide","root":inner_root}),
                );
            }
            "ignored" => {
                library(
                    &db,
                    &home,
                    json!({"op":"source-ignore","path":inner_root}),
                );
            }
            "archived" => {
                library(
                    &db,
                    &home,
                    json!({"op":"chat-update","uid":"omp:inner-one","archived":true}),
                );
            }
            _ => unreachable!(),
        }
        let discovered = library(
            &db,
            &home,
            json!({"op":"snapshot","view":"discovered","per":25,"recent":0}),
        );
        let roots: Vec<&str> = discovered["projects"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|group| group["root"].as_str())
            .collect();
        assert!(
            roots.contains(&outer_root.as_str()),
            "{mode}: outer group missing: {discovered}"
        );
        assert!(
            !roots.contains(&inner_root.as_str()),
            "{mode}: inner group still listed: {discovered}"
        );
        let checked = library(
            &db,
            &home,
            json!({"op":"junk-check","root":outer_root}),
        );
        let reason = checked["blocked_reason"]
            .as_str()
            .unwrap_or_else(|| panic!("{mode}: contained group not protected: {checked}"));
        assert!(reason.contains("项目"), "{mode}: {reason}");
        let token = checked["token"].as_str().unwrap_or("");
        let out = library_with_env(
            &db,
            &home,
            json!({"op":"junk-delete","root":outer_root,"token":token}),
            &env,
        );
        assert!(!out.status.success(), "{mode}: contained group was recycled");
        assert!(
            outer.is_dir() && inner.is_dir(),
            "{mode}: folders disappeared"
        );
    }
}

#[test]
fn uppercase_git_entry_blocks_recycling() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let trash = temp.path().join("trash");
    let trash_text = trash.to_string_lossy().into_owned();
    let env = [("TERN_PROJECTS_TRASH", trash_text.as_str())];
    let folder = home.join("tmp-upper-git");
    std::fs::create_dir_all(folder.join("level1").join(".GIT")).unwrap();
    seed(&home, "upper-git", &folder, 100);
    run(&db, &home, &["index"]);
    let root = index_spelling(&folder);
    let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
    let reason = checked["blocked_reason"]
        .as_str()
        .unwrap_or_else(|| panic!("uppercase .GIT was not blocked: {checked}"));
    assert!(reason.contains(".git"), "{reason}");
    let token = checked["token"].as_str().unwrap_or("");
    let out = library_with_env(
        &db,
        &home,
        json!({"op":"junk-delete","root":root,"token":token}),
        &env,
    );
    assert!(!out.status.success(), "folder with .GIT was recycled");
    assert!(folder.is_dir(), "the folder stays");
}

#[test]
fn more_than_two_thousand_entries_are_refused() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let trash = temp.path().join("trash");
    let trash_text = trash.to_string_lossy().into_owned();
    let env = [("TERN_PROJECTS_TRASH", trash_text.as_str())];
    let folder = home.join("tmp-dirs");
    std::fs::create_dir_all(&folder).unwrap();
    for i in 0..2001 {
        std::fs::create_dir_all(folder.join(format!("d{i}"))).unwrap();
    }
    seed(&home, "dirs-one", &folder, 100);
    run(&db, &home, &["index"]);
    let root = index_spelling(&folder);
    let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
    let reason = checked["blocked_reason"]
        .as_str()
        .unwrap_or_else(|| panic!("2001 folders were not blocked: {checked}"));
    assert!(reason.contains("2000 项"), "{reason}");
    let token = checked["token"].as_str().unwrap_or("");
    let out = library_with_env(
        &db,
        &home,
        json!({"op":"junk-delete","root":root,"token":token}),
        &env,
    );
    assert!(!out.status.success(), "folder with 2001 subfolders was recycled");
    assert!(folder.is_dir(), "the folder stays");
}

#[test]
fn unreadable_other_root_is_refused() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let trash = temp.path().join("trash");
    let trash_text = trash.to_string_lossy().into_owned();
    let env = [("TERN_PROJECTS_TRASH", trash_text.as_str())];
    let folder = home.join("tmp-work");
    std::fs::create_dir_all(&folder).unwrap();
    std::fs::write(folder.join("file.txt"), b"x").unwrap();
    seed(&home, "outer-one", &folder, 100);
    #[cfg(windows)]
    let bad_root = std::path::PathBuf::from("C:\\bad|name");
    #[cfg(not(windows))]
    let bad_root = home.join("x".repeat(300));
    let bad_error = std::fs::metadata(&bad_root).unwrap_err();
    assert_ne!(
        bad_error.kind(),
        std::io::ErrorKind::NotFound,
        "test root must fail for a reason other than not found: {bad_error}"
    );
    seed(&home, "bad-root", &bad_root, 100);
    run(&db, &home, &["index"]);
    let root = index_spelling(&folder);
    let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
    let reason = checked["blocked_reason"]
        .as_str()
        .unwrap_or_else(|| panic!("unreadable other root was not refused: {checked}"));
    assert!(reason.contains("无法检查"), "{reason}");
    let token = checked["token"].as_str().unwrap_or("");
    let out = library_with_env(
        &db,
        &home,
        json!({"op":"junk-delete","root":root,"token":token}),
        &env,
    );
    assert!(
        !out.status.success(),
        "folder was recycled despite an unreadable root"
    );
    assert!(folder.is_dir(), "the folder stays");
}

#[cfg(windows)]
#[test]
fn missing_drive_other_root_is_skipped() {
    let temp = tempfile::tempdir().unwrap();
    let home = temp.path().join("home");
    let db = temp.path().join("index.sqlite");
    let folder = home.join("tmp-work");
    std::fs::create_dir_all(&folder).unwrap();
    std::fs::write(folder.join("file.txt"), b"x").unwrap();
    seed(&home, "outer-one", &folder, 100);
    let mut probe: Option<String> = None;
    for letter in 'D'..='Z' {
        let root = format!("{letter}:\\");
        if std::path::Path::new(&root).exists() {
            continue;
        }
        let candidate = format!("{letter}:\\missing-root\\app");
        let not_found = std::fs::metadata(&candidate)
            .err()
            .is_some_and(|error| error.kind() == std::io::ErrorKind::NotFound);
        if not_found {
            probe = Some(candidate);
            break;
        }
    }
    let Some(probe) = probe else {
        panic!("no unused drive letter to test a missing drive");
    };
    seed(&home, "missing-drive-one", std::path::Path::new(&probe), 100);
    run(&db, &home, &["index"]);
    let root = index_spelling(&folder);
    let checked = library(&db, &home, json!({"op":"junk-check","root":root}));
    assert!(
        checked["blocked_reason"].is_null(),
        "a root on a missing drive must be skipped: {checked}"
    );
    assert_eq!(checked["kind"], "name");
}
