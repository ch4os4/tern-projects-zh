//! 「AI 提交…」 end to end: the real binary and Git, with a stand-in for the OMP CLI.

use serde_json::{json, Value};
use std::ffi::OsString;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

const BIN: &str = env!("CARGO_BIN_EXE_tern-projects");

struct Fixture {
    temp: tempfile::TempDir,
    repo: PathBuf,
    path: OsString,
}

impl Fixture {
    /// A repository with one commit, and a fake `omp` ahead of any real one.
    fn new() -> Self {
        let temp = tempfile::tempdir().unwrap();
        let (repo, bin) = (temp.path().join("repo"), temp.path().join("bin"));
        std::fs::create_dir_all(repo.join("src")).unwrap();
        std::fs::create_dir_all(&bin).unwrap();
        fake_omp(&bin, temp.path());
        let mut dirs = vec![bin];
        dirs.extend(std::env::split_paths(&std::env::var_os("PATH").unwrap()));
        let path = std::env::join_paths(dirs).unwrap();
        let fixture = Fixture { temp, repo, path };
        fixture.git(&["init", "-q", "-b", "main"]);
        for (key, value) in [
            ("user.name", "Test"),
            ("user.email", "test@example.invalid"),
            ("commit.gpgsign", "false"),
            ("core.autocrlf", "false"),
            ("core.hooksPath", ".git/hooks"),
            ("commit.cleanup", "strip"),
        ] {
            fixture.git(&["config", key, value]);
        }
        fixture.write("src/calc.py", "def add(a, b):\n    return a + b\n");
        fixture.write("a.txt", "a\n");
        fixture.write("b.txt", "b\n");
        fixture.git(&["add", "-A"]);
        fixture.git(&["commit", "-q", "-m", "feat: 初始提交"]);
        fixture
    }

    fn write(&self, name: &str, text: &str) {
        std::fs::write(self.repo.join(name), text).unwrap();
    }

    fn git(&self, args: &[&str]) -> String {
        let out = Command::new("git")
            .args(["-c", "core.quotePath=false"])
            .args(args)
            .current_dir(&self.repo)
            .output()
            .unwrap();
        assert!(out.status.success(), "git {args:?}: {}", String::from_utf8_lossy(&out.stderr));
        String::from_utf8(out.stdout).unwrap()
    }

    /// What the fake `omp` prints next: a run whose last assistant message is `text`.
    fn answer(&self, text: &str) {
        self.message(json!({"stopReason": "stop", "content": [{"type": "thinking", "thinking": "{"}, {"type": "text", "text": text}]}));
    }

    fn message(&self, mut message: Value) {
        message["role"] = json!("assistant");
        message["provider"] = json!("mock");
        message["model"] = json!("commit-1");
        let events = [
            json!({"type": "session"}),
            json!({"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": "{}"}]}}),
            json!({"type": "message_end", "message": message}),
            json!({"type": "agent_end"}),
        ];
        let lines: Vec<String> = events.iter().map(Value::to_string).collect();
        self.omp(&lines.join("\n"), "", 0);
    }

    fn omp(&self, stdout: &str, stderr: &str, code: i32) {
        for (name, text) in [("stdout", format!("{stdout}\n")), ("stderr", format!("{stderr}\n")), ("code", format!("{code}\n"))] {
            std::fs::write(self.temp.path().join(name), text).unwrap();
        }
    }

    /// Arguments and prompt of the fake `omp`'s last run, none when it did not run.
    fn asked(&self) -> Option<(Vec<String>, String)> {
        let read = |name: &str| std::fs::read(self.temp.path().join(name)).ok().map(|bytes| String::from_utf8_lossy(&bytes).into_owned());
        Some((read("args")?.lines().map(str::to_owned).collect(), read("prompt")?))
    }

    fn call(&self, request: Value) -> Output {
        let mut child = Command::new(BIN)
            .env("TERN_PROJECTS_HOME", self.temp.path().join("home"))
            .env("PATH", &self.path)
            .arg("--db")
            .arg(self.temp.path().join("data/index.sqlite"))
            .arg("library")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child.stdin.take().unwrap().write_all(request.to_string().as_bytes()).unwrap();
        child.wait_with_output().unwrap()
    }

    fn ok(&self, request: Value) -> Value {
        let out = self.call(request);
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        serde_json::from_slice(&out.stdout).unwrap()
    }

    fn error(&self, request: Value) -> String {
        let out = self.call(request);
        assert!(!out.status.success(), "succeeded: {}", String::from_utf8_lossy(&out.stdout));
        String::from_utf8(out.stderr).unwrap()
    }

    fn plan(&self) -> Value {
        self.ok(json!({"op": "commit-plan", "root": self.repo}))
    }

    fn apply(&self, plan: &Value) -> Value {
        json!({"op": "commit-apply", "root": self.repo, "token": plan["token"], "commits": plan["commits"]})
    }

    fn titles(&self) -> Vec<String> {
        self.git(&["log", "--format=%s"]).lines().map(str::to_owned).collect()
    }
}

fn fake_omp(bin: &Path, data: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let script = format!(
            r#"#!/bin/sh
if [ "$1" = "--help" ]; then echo "omp v0.0.0-test"; exit 0; fi
here=$(pwd)
cd '{}' || exit 9
printf '%s\n' "$here" "$@" > args
cat > prompt
cat stderr >&2
cat stdout
exit "$(cat code)"
"#,
            data.display()
        );
        let path = bin.join("omp");
        std::fs::write(&path, script).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    #[cfg(windows)]
    {
        let script = format!(
            r#"@echo off
if "%~1"=="--help" (
  echo omp v0.0.0-test
  exit /b 0
)
set "HERE=%CD%"
cd /d "{}"
>args echo(%HERE%
:loop
if "%~1"=="" goto done
>>args echo(%~1
shift
goto loop
:done
findstr "^" > prompt
type stderr 1>&2
type stdout
set /p CODE=<code
exit /b %CODE%
"#,
            data.display()
        )
        .replace('\n', "\r\n");
        std::fs::write(bin.join("omp.cmd"), script).unwrap();
    }
}

#[test]
fn a_plan_reads_only_and_becomes_exactly_its_commits() {
    let f = Fixture::new();
    f.write("src/calc.py", "def add(a, b):\n    return a + b\n\ndef div(a, b):\n    return a / b\n");
    std::fs::remove_file(f.repo.join("b.txt")).unwrap();
    f.write("新 说明.md", "# 用法\n");
    f.write("notes.txt", "todo\n");
    f.write(".env.local", "TOKEN=abc123\n");
    let before = f.git(&["status", "--porcelain=v2", "--untracked-files=all"]);
    let reply = json!({
        "commits": [
            {"subject": "feat(calc): 新增除法\n多余的一行", "body": " 除数由调用方保证不为 0。\n#1 相关 ", "files": ["src/calc.py", "src/calc.py", "没有.py"]},
            {"subject": "docs: 补充用法", "files": ["新 说明.md", "src/calc.py"]},
            {"subject": "chore: 没有文件", "files": ["没有.py"]},
        ],
        "left_out": [{"path": "b.txt", "reason": "看不出用途"}, {"path": "src/calc.py", "reason": "重复"}, {"path": "没有.txt", "reason": "不存在"}],
    });
    f.answer(&format!("方案如下：\n```json\n{reply}\n```"));
    let plan = f.plan();

    let (args, prompt) = f.asked().unwrap();
    assert!(Path::new(&args[0]).ends_with("repo"), "a project's own commit role counts only from its folder: {args:?}");
    for flag in [
        "--print",
        "--mode=json",
        "--model=@commit",
        "--no-session",
        "--no-title",
        "--no-tools",
        "--no-extensions",
        "--no-skills",
        "--no-rules",
        "--no-context-files",
    ] {
        assert!(args.iter().any(|arg| arg == flag), "missing {flag}: {args:?}");
    }
    let overlay = args.iter().find_map(|arg| arg.strip_prefix("--config=")).unwrap();
    let overlay = std::fs::read_to_string(overlay).unwrap();
    assert!(overlay.contains("advisor: {enabled: false}") && overlay.contains("modelFallback: false"), "{overlay}");
    for part in ["分支：main", "feat: 初始提交", "M src/calc.py", "+    return a / b", "D b.txt", "A 新 说明.md", "# 用法"] {
        assert!(prompt.contains(part), "the prompt lacks {part}: {prompt}");
    }
    assert!(!prompt.contains("abc123") && !prompt.contains(".env.local"), "a credential file reached the model");
    assert_eq!(f.git(&["status", "--porcelain=v2", "--untracked-files=all"]), before, "planning changed the repository");

    assert_eq!((&plan["branch"], &plan["model"]), (&json!("main"), &json!("mock/commit-1")));
    assert_eq!(
        plan["commits"],
        json!([
            {"subject": "feat(calc): 新增除法", "body": "除数由调用方保证不为 0。\n#1 相关", "files": ["src/calc.py"]},
            {"subject": "docs: 补充用法", "body": "", "files": ["新 说明.md"]},
        ]),
        "each file is in one commit, and unknown ones in none"
    );
    let left: Vec<&str> = plan["left_out"].as_array().unwrap().iter().map(|left| left["path"].as_str().unwrap()).collect();
    assert_eq!(left, [".env.local", "b.txt", "notes.txt"], "every other file is named: {plan}");

    assert_eq!(f.ok(f.apply(&plan)), json!({"done": 2}));
    assert_eq!(f.titles(), ["docs: 补充用法", "feat(calc): 新增除法", "feat: 初始提交"]);
    assert_eq!(f.git(&["show", "--format=%b", "--name-only", "HEAD~1"]).trim(), "除数由调用方保证不为 0。\n#1 相关\n\n\nsrc/calc.py");
    assert_eq!(f.git(&["show", "--format=", "--name-only", "HEAD"]).trim(), "新 说明.md");
    assert_eq!(f.git(&["status", "--porcelain"]), " D b.txt\n?? .env.local\n?? notes.txt\n", "the rest stays as it was, unstaged");
}

#[test]
fn deleted_and_lock_files_are_sent_by_name_only() {
    let f = Fixture::new();
    f.write("old.py", "deleted_text = 1\n");
    f.write("package-lock.json", "{}\n");
    f.git(&["add", "-A"]);
    f.git(&["commit", "-q", "-m", "chore: 准备"]);
    std::fs::remove_file(f.repo.join("old.py")).unwrap();
    f.write("package-lock.json", "{\"tracked_lock\": 1}\n");
    f.write("Cargo.lock", "new_lock = 1\n");
    f.write("src/lock.py", "source_text = 1\n");
    f.answer(r#"{"commits":[{"subject":"chore: 全部","files":["old.py","package-lock.json","Cargo.lock","src/lock.py"]}]}"#);
    for staged in [false, true] {
        if staged {
            f.git(&["add", "-A"]);
        }
        let plan = f.plan();
        let (_, prompt) = f.asked().unwrap();
        let sent = |texts: &[&'static str]| texts.iter().copied().filter(|text| prompt.contains(text)).collect::<Vec<_>>();
        assert_eq!(sent(&["deleted_text", "tracked_lock", "new_lock", "source_text"]), ["source_text"], "staged: {staged}");
        let names = ["D old.py", "M package-lock.json", "A Cargo.lock", "A src/lock.py"];
        assert_eq!(sent(&names), names, "staged: {staged}");
        assert_eq!(plan["commits"][0]["files"].as_array().unwrap().len(), 4, "all of them are still committed: {plan}");
    }
}

#[test]
fn a_plan_is_void_once_the_files_or_the_branch_move() {
    let f = Fixture::new();
    f.write("a.txt", "changed\n");
    f.answer(r#"{"commits":[{"subject":"fix: a","body":"","files":["a.txt"]}],"left_out":[]}"#);
    let plan = f.plan();
    f.write("a.txt", "changed again\n");
    assert!(f.error(f.apply(&plan)).contains("文件又有改动"));
    let plan = f.plan();
    f.write("new.txt", "new\n");
    assert!(f.error(f.apply(&plan)).contains("文件又有改动"));
    let plan = f.plan();
    f.git(&["commit", "-q", "--allow-empty", "-m", "chore: 别处的提交"]);
    assert!(f.error(f.apply(&plan)).contains("文件又有改动"));
    assert_eq!(f.titles(), ["chore: 别处的提交", "feat: 初始提交"]);
    assert_eq!(f.git(&["diff", "--cached", "--name-only"]), "", "a refused plan stages nothing");
}

#[test]
fn staged_changes_become_one_commit_and_nothing_else_does() {
    let f = Fixture::new();
    f.write("a.txt", "staged\n");
    f.git(&["add", "a.txt"]);
    f.write("a.txt", "later\n");
    f.write("b.txt", "unstaged\n");
    f.answer(r#"{"commits":[{"subject":"fix: 只提交暂存的","body":"","files":[]}],"left_out":[]}"#);
    let plan = f.plan();
    let (_, prompt) = f.asked().unwrap();
    assert!(prompt.contains("+staged") && !prompt.contains("later") && !prompt.contains("b.txt"), "{prompt}");
    assert_eq!((&plan["commits"][0]["files"], &plan["left_out"]), (&json!(["a.txt"]), &json!([])));
    f.write("b.txt", "edited meanwhile\n");
    assert_eq!(f.ok(f.apply(&plan)), json!({"done": 1}), "a file outside the plan may change");
    assert_eq!(f.git(&["show", "HEAD:a.txt"]), "staged\n");
    assert_eq!(f.git(&["status", "--porcelain"]), " M a.txt\n M b.txt\n");

    f.git(&["add", "a.txt"]);
    f.answer(r#"{"commits":[{"subject":"fix: 一"},{"subject":"fix: 二"}]}"#);
    assert!(f.error(json!({"op": "commit-plan", "root": f.repo})).contains("没有按要求回答"));
    f.write("server.key", "secret\n");
    f.git(&["add", "server.key"]);
    std::fs::remove_file(f.temp.path().join("args")).unwrap();
    assert!(f.error(json!({"op": "commit-plan", "root": f.repo})).contains("疑似密钥：server.key"));
    assert!(f.asked().is_none(), "a staged credential file reached the model");
}

#[test]
fn a_refused_commit_keeps_earlier_ones_and_leaves_its_files_unstaged() {
    let f = Fixture::new();
    let hook = f.repo.join(".git/hooks/pre-commit");
    std::fs::create_dir_all(hook.parent().unwrap()).unwrap();
    std::fs::write(&hook, "#!/bin/sh\nif git diff --cached --name-only | grep -q b.txt; then echo 'lint: b.txt is wrong' >&2; exit 1; fi\n").unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&hook, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    f.write("a.txt", "changed\n");
    f.write("b.txt", "changed\n");
    f.answer(r#"{"commits":[{"subject":"fix: a","files":["a.txt"]},{"subject":"fix: b","files":["b.txt"]}],"left_out":[]}"#);
    let answer = f.ok(f.apply(&f.plan()));
    assert_eq!(answer["done"], 1);
    assert!(answer["error"].as_str().unwrap().contains("lint: b.txt is wrong"), "{answer}");
    assert_eq!(f.titles(), ["fix: a", "feat: 初始提交"]);
    assert_eq!(f.git(&["status", "--porcelain"]), " M b.txt\n");
    f.answer(r#"{"commits":[{"subject":"fix: b","files":["b.txt"]}]}"#);
    assert!(f.error(f.apply(&f.plan())).contains("lint: b.txt is wrong"), "a plan of which nothing was committed fails");
    // A hook that dies holding the index lock keeps the files staged: that is told, not hidden.
    std::fs::write(&hook, "#!/bin/sh\n: > .git/index.lock\nexit 1\n").unwrap();
    assert!(f.error(f.apply(&f.plan())).contains("还留在暂存区"));
}

#[test]
fn a_missing_role_a_bad_answer_or_an_unfinished_merge_is_told() {
    let f = Fixture::new();
    f.write("a.txt", "changed\n");
    let ask = || f.error(json!({"op": "commit-plan", "root": f.repo}));
    f.omp("", "Model \"@commit\" not found\n\nRun `omp models` to list all.", 1);
    assert!(ask().contains("没有可用的 commit 角色模型"));
    f.omp("", "No API key for mock", 1);
    assert!(ask().contains("No API key for mock"));
    f.message(json!({"stopReason": "error", "errorMessage": "429 slow down", "content": []}));
    assert!(ask().contains("429 slow down"));
    f.answer("我不确定该怎么分。");
    assert!(ask().contains("没有按要求回答"));

    std::fs::remove_file(f.temp.path().join("args")).unwrap();
    std::fs::write(f.repo.join(".git/MERGE_HEAD"), format!("{}\n", f.git(&["rev-parse", "HEAD"]).trim())).unwrap();
    assert!(ask().contains("正在合并"));
    std::fs::remove_file(f.repo.join(".git/MERGE_HEAD")).unwrap();
    f.git(&["checkout", "-q", "--", "a.txt"]);
    assert!(ask().contains("没有还没提交的改动"));
    f.write(".env", "TOKEN=abc123\n");
    let plan = f.plan();
    assert_eq!((&plan["commits"], &plan["model"]), (&json!([]), &json!(null)));
    assert!(f.asked().is_none(), "OMP was asked with nothing to plan");
}
