use serde::Serialize;

/// A source record identifying one indexable unit (file or DB row).
#[derive(Debug, Clone)]
pub struct Candidate {
    pub source: String,
    pub version: String,
}

/// Where the stored title came from. `real` titles were explicitly produced by
/// the harness (generated or user-authored); `fallback` titles are copies of
/// the first user message; `none` means nothing usable existed. Only fallback
/// and none sessions are candidates for plugin-side title generation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TitleKind {
    Real,
    Fallback,
    None,
}

impl TitleKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            TitleKind::Real => "real",
            TitleKind::Fallback => "fallback",
            TitleKind::None => "none",
        }
    }
}
/// A fully-parsed session ready for insertion.

#[derive(Debug, Clone)]
pub struct Parsed {
    pub id: String,
    pub title: String,
    pub cwd: String,
    pub branch: Option<String>,
    pub model: Option<String>,
    pub created_ms: i64,
    pub updated_ms: i64,
    pub messages: i64,
    pub first_user: String,
    pub first_assistant: String,
    pub title_kind: TitleKind,
    pub last_assistant: String,
    pub body: String,
    pub resume: Resume,
    /// Subagent transcripts name their spawning session; listed sessions leave it empty.
    pub parent: Option<String>,
    pub interrupted: bool,
    pub tokens: i64,
    pub cost: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Resume {
    pub kind: &'static str, // "tab" | "spawn"
    pub cwd: String,
    pub argv: Vec<String>,
    pub command: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub restore_command: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fork_command: Option<String>,
}

impl Resume {
    pub fn tab(cwd: impl Into<String>, argv: Vec<String>) -> Self {
        let command = crate::text::shell_join(&argv);
        Resume {
            kind: "tab",
            cwd: cwd.into(),
            argv,
            command,
            restore_command: None,
            fork_command: None,
        }
    }

    pub fn spawn(cwd: impl Into<String>, argv: Vec<String>) -> Self {
        let command = crate::text::shell_join(&argv);
        Resume {
            kind: "spawn",
            cwd: cwd.into(),
            argv,
            command,
            restore_command: None,
            fork_command: None,
        }
    }
}

/// Session as returned in JSON responses.
#[derive(Debug, Clone, Serialize)]
pub struct SessionJson {
    pub uid: String,
    pub agent: String,
    pub id: String,
    pub title: String,
    pub renamed: bool,
    pub cwd: String,
    pub project_root: String,
    pub project_label: String,
    pub worktree_root: String,
    pub branch: Option<String>,
    pub model: Option<String>,
    pub created_ms: i64,
    pub updated_ms: i64,
    pub messages: i64,
    pub last_assistant: String,
    pub snippet: Option<String>,
    pub resume: serde_json::Value,
    pub pinned: bool,
    pub archived: bool,
    pub unread: bool,
    pub snooze_until_ms: Option<i64>,
    /// Spawning session's uid for subagent transcripts, otherwise absent.
    pub parent: Option<String>,
    pub assignment: Assignment,
    pub interrupted: bool,
    pub tokens: i64,
    pub cost: f64,
    pub recap: Option<String>,
}

#[derive(Debug, Clone, serde::Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Assignment {
    pub mode: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub project_id: Option<String>,
}

/// Compute a human-readable project label from a project_root path and a home dir.
pub fn project_label(root: &str, home: &str) -> String {
    if root.is_empty() {
        return "No project".to_string();
    }
    if root == home {
        return "~".to_string();
    }
    // basename — split on both POSIX and Windows separators
    root.trim_end_matches(['/', '\\'])
        .rsplit(['/', '\\'])
        .next()
        .filter(|s| !s.is_empty())
        .unwrap_or(root)
        .to_string()
}
