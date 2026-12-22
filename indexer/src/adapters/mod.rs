use std::path::Path;
use crate::model::{Candidate, Parsed};

pub mod claude;
pub mod codex;
pub mod omp;
pub mod pi;
pub mod opencode;
pub mod cursor;

use crate::model::TitleKind;

/// Classify how a stored title was produced. Harness-native titles (generated
/// or user-authored) are `Real`; a title that merely restates the first user
/// message is a `Fallback` copy; empty input is `None`. Comparison is loose —
/// whitespace, case and bracketed persona prefixes like `[主人]` are ignored —
/// because harnesses truncate and normalize differently.
pub fn classify_title(title: &str, first_user: &str, first_assistant: &str, harness_produced: bool) -> TitleKind {
    if title.trim().is_empty() {
        return TitleKind::None;
    }
    // A bracketed persona prefix (`[主人] …`) is scaffolding, not a title:
    // judge the remainder instead. Bare-prefix titles with nothing left are
    // fallbacks regardless of provenance.
    let trimmed = title.trim_start();
    let stripped = strip_persona_prefix(title);
    // A title that is nothing but the bracketed prefix (`[主人]`) is content-free
    // regardless of what strip returned for the empty remainder.
    let had_prefix = trimmed.starts_with('[') && trimmed.contains(']');
    if stripped.trim().is_empty() || trimmed == stripped && had_prefix && trimmed.ends_with(']') {
        return TitleKind::Fallback;
    }
    let echo = is_message_echo(title, first_user)
        || is_message_echo(title, first_assistant)
        || is_message_echo(stripped, first_user)
        || is_message_echo(stripped, first_assistant);
    if had_prefix {
        // Even non-echo content behind a persona prefix is a harness artifact
        // (omp's fallback copies the assistant's `[主人]`-opened lines); the
        // plugin regenerates it rather than displaying persona decoration.
        return TitleKind::Fallback;
    }
    if harness_produced && !echo {
        return TitleKind::Real;
    }
    TitleKind::Fallback
}

/// Lowercase, whitespace-collapsed, punctuation-free form for echo comparison.
fn normalize_echo(s: &str) -> String {
    strip_persona_prefix(s)
        .chars()
        .filter(|c| !c.is_whitespace() && !matches!(c, ':' | '：' | ',' | '，' | '.' | '。' | ';' | '；' | '、' | '-' | '—' | '_' | '(' | ')' | '（' | '）' | '[' | ']' | '【' | '】' | '"' | '\'' | '‘' | '’' | '“' | '”' | '!' | '！' | '?' | '？' | '#' | '*'))
        .flat_map(|c| c.to_lowercase())
        .collect()
}

/// True when the title is essentially the first user message restated —
/// either direction may be truncated, so prefix equality in either direction
/// once both sides have enough substance counts as an echo.
pub fn is_message_echo(title: &str, first_user: &str) -> bool {
    let t = normalize_echo(title);
    let u = normalize_echo(&crate::text::one_line(first_user, 400));
    if t.len() < 6 || u.is_empty() {
        return false;
    }
    u.starts_with(&t) || (u.len() >= 6 && t.starts_with(&u))
}

/// Strip a leading bracketed persona prefix (`[主人] `, `[name]:` etc.) that
/// agent personas prepend to user-facing text; such prefixes must not seed
/// generated titles.
pub fn strip_persona_prefix(s: &str) -> &str {
    let t = s.trim_start();
    if t.starts_with('[') {
        if let Some(end) = t.find(']') {
            let inner = &t[1..end];
            if !inner.is_empty() && inner.chars().count() <= 24 {
                let rest = t[end + 1..].trim_start_matches([' ', ':', '：', '—', '-']);
                if !rest.is_empty() {
                    return rest.trim_start();
                }
            }
        }
    }
    t
}

pub trait Adapter {
    fn agent(&self) -> &'static str;
    /// All current sources; Ok(vec![]) when the store doesn't exist.
    fn candidates(&mut self, home: &Path) -> anyhow::Result<Vec<Candidate>>;
    /// Ok(None): not a listable session (empty, no user text).
    fn parse(&mut self, home: &Path, c: &Candidate) -> anyhow::Result<Option<Parsed>>;
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_user_echo_is_fallback() {
        let first = "关于你问的三件事，逐一说明：然后是一大段正文内容";
        assert!(is_message_echo("关于你问的三件事，逐一说明", first));
    }

    #[test]
    fn persona_prefixed_title_matches_persona_free_user_text() {
        // omp fallback titles copy the assistant's `[主人]`-prefixed opening;
        // classification inputs strip that prefix, so the echo must match.
        assert!(is_message_echo("先摸现场，找到 indexer 源码和插件结构", "先摸现场，找到 indexer 源码和插件结构。"));
    }

    #[test]
    fn persona_prefix_stripped() {
        assert_eq!(strip_persona_prefix("[主人] 先摸现场"), "先摸现场");
        assert_eq!(strip_persona_prefix("[T3 Code: x] rest"), "rest");
        assert_eq!(strip_persona_prefix("plain text"), "plain text");
    }

    #[test]
    fn real_generated_title_is_not_echo() {
        assert!(!is_message_echo("统一会话标题管线", "帮我解决标题不生成的问题，先分析再动手"));
    }

    #[test]
    fn classify_real_vs_fallback() {
        use crate::model::TitleKind;
        assert_eq!(classify_title("统一标题管线", "很长的用户需求原文", "", true), TitleKind::Real);
        assert_eq!(classify_title("很长的用户需求原文", "很长的用户需求原文", "", true), TitleKind::Fallback);
        assert_eq!(classify_title("", "x", "", true), TitleKind::None);
        assert_eq!(classify_title("很长的用户需求原文", "很长的用户需求原文", "", false), TitleKind::Fallback);
        // assistant-open echo: omp fallback titles copy the assistant opening,
        // which matches neither the user text nor anything meaningful
        assert_eq!(classify_title("先摸现场找源码", "用户原始需求完全不同", "先摸现场找源码", true), TitleKind::Fallback);
    }
}
