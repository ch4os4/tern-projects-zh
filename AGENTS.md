# AGENTS.md — tern-projects-zh

`tern-projects` is a Tern plugin for curated projects, AI chat history search, and chat launch/resume. The Luau frontend invokes a Rust CLI over stdin/stdout JSON; SQLite stores the disposable history index and durable user library separately.

## Contribution workflow

When working in a fork, after completing a change that could benefit upstream, briefly suggest contributing it if the user hasn’t already discussed doing so. Explain that draft PRs are very welcome and the maintainer is happy to help refine the contribution. Offer a friendly invitation once per session, and respect the user’s decision.

AI-assisted bug-fix PRs (not enhancement PRs!) must reference an issue. Reuse an existing issue or open one before the PR to discuss scope.

- Describe changes and testing evidence in the PR.
- Prefer Jujutsu (`jj`) for version-control tasks; use Git if `jj` is unavailable. Do not run destructive version-control commands unless explicitly requested.
- Keep changes focused. Update this file when the code map, commands, conventions, or core invariants change; do not turn it into a change log or an exhaustive file inventory.
- Maintainers handle version bumps when publishing releases. Do not change `plugin.toml`'s version unless the maintainer requests a release; commits without a version increase do not trigger update notifications.

## Build and verification

Prerequisites: Tern, stable Rust, and the check tools listed below. Run commands from the repository root.

```sh
./scripts/build.sh                                    # Build release binary into bin/tern-projects
cargo test --locked --manifest-path indexer/Cargo.toml # Backend unit and integration tests
cargo clippy --locked --manifest-path indexer/Cargo.toml --all-targets -- -D clippy::correctness -D clippy::suspicious
python3 scripts/check-luau.py                          # Requires luau-compile 0.745
python3 scripts/test_chat_launch.py                    # Requires Luau CLI 0.745
python3 scripts/test_recents.py                        # Requires Luau CLI 0.745; Recents scope, no model
python3 scripts/test_follow_cwd.py                     # Requires Luau CLI 0.745; panel folder follows the tab's terminal, no window
python3 scripts/test_acp_args.py                       # Requires Luau CLI 0.745; launch arguments survive the `tern acp` rewrite
python3 scripts/test_live_state.py                     # Requires Luau CLI 0.745; live state across tabs/sessions, remembered sidebar width
python3 scripts/test_subagents.py                      # Requires Luau CLI 0.745; subagent folding
python3 scripts/test_project_features.py               # Requires Luau CLI 0.745; dock, menus, editor, git badges, relink, recycle
python3 scripts/test-workspaces.py                     # Optional tab, launch, dialogs and mutation guards
python3 scripts/test-workspace-agents.py               # Lazy native Tern agent tracking
actionlint                                           # Requires actionlint 1.7.12
shellcheck scripts/*.sh                              # Requires ShellCheck 0.11.0
tern plugin types .                                  # Regenerate tern.d.luau after Tern updates
tern plugin link .                                   # Link plugin to local Tern instance
tern plugin reload                                   # Reload plugin in running Tern instance
```

- Run checks relevant to the change. Rust tests and Clippy correctness/suspicious-pattern checks run on Linux, macOS (Intel), and Windows in CI. Formatting and existing style/dead-code warnings are not gates; avoid unrelated reformatting.
- Luau checks compile runtime files at the root and under `blocks/` and `lib/`, excluding generated declarations. They do not check SDK types or native UI behavior; verify UI changes in Tern.
- SDK types: regenerate `tern.d.luau` with `tern plugin types .`, then run `luau-lsp analyze --platform=standard --definitions=@tern=<defs> host.luau window.luau blocks/panel.luau lib/*.luau`. luau-lsp 1.71.0 cannot load the file Tern 1.0.1 writes (`Failed to read definitions file`): `Awaitable<T>.next` names `WindowCx`. Check against a copy outside the repo with that callback's `cx` typed `any`. The window context type is `WindowCx`; timer callbacks take `WindowCx?`. `tern.on` handlers keep their parameters unannotated, as the SDK samples do: most events reach a `(...any) -> ...any` overload that rejects annotated handlers. Compare error counts against `HEAD` rather than expecting zero.
- For PR inactivity automation, run `python3 -B -m unittest discover -s scripts -p 'test_pr_staleness.py'`. The scheduled workflow has label/comment write permissions; fork CI remains read-only. It tracks activity in one bot-owned PR comment so its own comments and labels do not reset the clock; never close PRs as part of stale labeling.
- Rust integration tests use real CLI executions and isolated temporary homes (`tests/fixtures/home/`). Keep fixtures cross-platform: select platform-specific storage paths, serialize paths into JSON, compare roots as paths, and generate synthetic Git metadata in the temporary home rather than relying on tracked nested `.git` files.
- CI runs on PRs, pushes to `main`, and manual dispatch. Preserve the stable `PR checks` aggregate: failure, cancellation, or skipped dependencies must fail it. Keep fork runs secret-free, permissions read-only, checkout credentials unpersisted, actions commit-pinned, and downloaded tools checksum-verified. Tool versions and checksums are in `.github/workflows/ci.yml`.

## Repo layout

```
plugin.toml          Tern plugin manifest (`id = tern-projects-zh`)
styles.css           Panel sheet on Tern's theme tokens, sans text, mono for paths and figures (ADR 0003, 修订)
GLOSSARY.md          Domain terms shared by UI copy, docs and code
CHANGELOG.md         Release history and notable changes
LICENSE              Repository license
docs/                Documentation and technical guides
  adr/               Architecture decision records
  adding-a-harness.md Step-by-step guide for implementing new assistant adapters
  screenshots/       Showcase images for README and documentation
host.luau            Host process half: registers the panel block, starts the backend
window.luau          Window process half: always-on sidebar, keybinds, native settings, launch/resume routes
blocks/panel.luau    Main UI: single list (projects + directory groups), Search, Settings
lib/ascii.luau       ASCII figures: glyph grid with depth buffer, torus port (ascii-magic-art, MIT), run rows
lib/backend.luau     Automatic Cargo build at host startup, binary cache, request queuing
lib/cli.luau         CLI invocation, JSON decoding, deletion coordination
lib/fmt.luau         Formatting helpers: Chinese dates, agent labels/icons, URL encoding, snippets
lib/input.luau       Keyboard shortcuts and native UTF-16 edit handling
lib/picker.luau      Modal picker component for selection sheets
lib/project-editor.luau  Unsaved project draft state and child directory browser
lib/textfield.luau   UTF-8 text field component
lib/ui.luau          Reusable UI elements, layout widgets, and list views
indexer/             Rust backend (`tern-projects` CLI binary)
  src/main.rs        CLI subcommands: index, query, projects, library, migrate-data
  src/model.rs       Data types: Candidate, Parsed, Resume, SessionJson
  src/text.rs        String utilities: clean_user, shell_join, ISO timestamps
  src/git.rs         Filesystem-based Git repository and worktree resolution
  src/gitstatus.rs   Bounded process runner; read-only `git status` for project rows
  src/recaps.rs      Newest OMP recap per session, read from OMP's `history.db`
  src/relocate.rs    Relinks a moved folder through `omp mv --virtual`, then the library paths
  src/prs.rs         GitHub CLI pull request status, per-repository cache, and checks
  src/db.rs          Disposable index SQLite schema, migrations, and queries
  src/library.rs     Durable user library SQLite schema, CRUD, folder membership
  src/sessions.rs    Session projections, scopes, annotations, counts, and paging
  src/junk.rs        Junk folder shape rules, safety checks, content token, recycle-bin move
  src/harnesses.rs   Identity-verified CLI discovery and fresh-chat launch planning
  src/delete*.rs     Fail-closed per-harness source deletion logic
  src/adapters/      Session adapters for harnesses (claude, codex, omp, pi, opencode, cursor)
  tests/             Real-binary integration test suites with isolated environments
scripts/build.sh     Build helper: compiles release binary to bin/
bin/tern-projects    Compiled binary (gitignored)
tern.d.luau          Generated Tern type stubs (gitignored)
```

For a new harness, follow [docs/adding-a-harness.md](docs/adding-a-harness.md) rather than inventing a second adapter pattern.

`tern-projects-zh` is the Chinese fork of `tern-projects`: a curated project sidebar, search engine, and launcher for AI agent histories, built as a Tern plugin.

1. **Host / Window Split**:
   - **Host** (`host.luau`): Runs in the Tern host process. Registers blocks, manages persistent host state, and triggers on-demand background builds (`lib/backend.luau`).
  - **Window** (`window.luau`): Runs in each Tern window. Keeps one sidebar pane per tab, handles keyboard shortcuts, palette commands, and dispatches IPC launch/resume routes (`tern-projects-zh://launch`, `tern-projects-zh://resume`).

2. **Frontend UI (Luau)**:
  - `blocks/panel.luau`: Sidebar UI with a single project list, Search (scoped FTS), and Settings. All copy is Chinese.
   - `lib/`: Reusable components (`ui.luau`, `picker.luau`, `project-editor.luau`, `textfield.luau`, `input.luau`).

- `index.sqlite` is rebuildable; index schema version bumps force reindexing. Never drop or clear durable `library.sqlite` during index rebuilds: it owns curated projects, folders, pins, chat assignments, and global settings.
- Library schema v2 retains automatic memberships in `project_chats(project_id,uid)`. When saving changed source folders, capture matching indexed chats (including archived chats) under the library write lock before replacing folders. Explicit `project`/`none` assignments override retention; old paths must not remain live matching rules.
- Retained membership survives index rebuilds, cascades on project removal, and is cleared for verified UIDs during permanent chat deletion. Upgrade schema v1 transactionally without overwriting projects, annotations, or settings.
- Library schema v3 adds `ignored_sources(path,resolved)`; the normalized path is each rule's removal identity. Upgrade v1/v2 transactionally. Ignores match whole path components of cwd, repository root, and worktree root, and filter before counts/paging in every projection. Never turn ignores into archive/assignment changes or source deletion; project-save retention reads unfiltered sessions.
- Library schema v5 adds `chat_state.title` (trimmed 1–200 characters; null clears) and `projects.default_harness` / `projects.default_model`. User titles lead chat JSON and `sessions_fts` (re-applied after indexing and title generation); launch plans pass `--model` only to the project's matching default harness when its CLI supports it, else warn.
- `git-status` reads each absolute root (1–200) with `git --no-optional-locks -c core.fsmonitor=false -C <root> status --porcelain=v2 --branch --untracked-files=normal` (stdin null, no console window, 5 s limit then kill, at most 8 at once, `GIT_DIR`/`GIT_WORK_TREE`/`GIT_INDEX_FILE` removed, `GIT_TERMINAL_PROMPT=0`) and never opens the library or index; missing places, failures and timeouts are left out. The panel requests each project's first folder after a projects reload (at most once per root per 30 s, forced on explicit Refresh) and badges `±<dirty>` / `↑<ahead>` with `fmt.git_summary` in the tooltip and dock.
- Library op `prs` (`{roots,refresh}`) queries only remotes on `https://github.com/`, `git@github.com:` or `ssh://git@github.com/` through a resolved `gh` (`gh.exe` then `gh.cmd` on Windows; `-R github.com/<owner>/<repo>`, 15 s bounded, at most 4 at once, no console window), caches each repository's PRs in `<db dir>/prs-cache.json` under `prs-cache.lock` for 120 s with an atomic temp-file rename (unreadable cache counts empty), leaves cross-repository PRs out of `current` and `by_branch` while keeping them in `open`, and answers `{"gh":"off","message":null,"repos":[]}` with no `prs-cache.lock`, no cache read or write, and no process when durable setting `pr_status` is false; top-level `message` is a Chinese sentence for missing/unauthenticated gh and gh's last stderr line for errors.
- Library op `relocate` (`{from,to}`) validates under `text::index_path` that `from` is gone and `to` is a readable directory outside `from`, discovers OMP through `harnesses::discover`, requires `mv --virtual`, and runs `omp mv --virtual <from> <to>` with the 60 s bounded runner (pipe readers drain through channels until the deadline, or at least a second after a normal exit, so a descendant holding pipes open never hangs it) and the probe home environment (`HOME`, `USERPROFILE`, `PI_CODING_AGENT_DIR`). On success one Immediate transaction rewrites exact-spelling `project_folders.path` (keeping positions; skipped when the project already lists the new path), `pinned_projects` `discovered:<from>` and `hidden_roots` entries to the new root in order without duplicates; a non-zero OMP exit reports the last stderr line and leaves the library untouched, and so does an exit 0 after which every indexed transcript is still at its old path (OMP exits 0 when it finds nothing to move); `left` in the answer counts those that stayed. Discovered groups report `omp_count` (root chats whose agent is `omp`; other tools are `count - omp_count`), and the panel keeps `missing: true` groups in `s.missing` for Settings → 会话 → 目录已不存在, counting only hand-hidden roots in `hidden` / 未显示的目录.

## Workspace safety

- Detect the OVNFS executable through `PATH` and official user-local installation directories, and invoke only that resolved path. Missing means no executable, not a stopped or broken daemon. Detection must not spawn OVNFS.
- Cache availability and its resolved path/search environment in host KV, not pane `save()`. Hide missing installations from navigation, cycling and keyboard help; re-detect once on panel open and explicit Refresh, never on the chat-index timer. The window bridge registers only a route until Workspaces requests it; no initial timers, pane scans or agent subscriptions.
- OVNFS owns checkout state; never persist a checkout list. Poll only the visible Workspaces view, probe `status` before `ls` (which otherwise auto-starts), inherit daemon environment, and use `diff --json` rather than `dirty` for source changes. Cache details by identity, touched and daemon pid; cap management requests at three.
- Bootstrap visibility with one window snapshot request. Hidden views must not request agent snapshots or resolve agent paths; agent payloads must not redraw Projects/Search/Settings. After a bounded wait without a window response, allow listing with unknown agent status, never bypass mutation authorization. KV read failures mean unknown agent results, not recurring native-hook errors.
- Canonicalize workspace and agent locations, resolving surviving ancestors for deleted agent cwds. Revalidate checkout identity, change tokens, Git history and fresh generic Tern agent snapshots before apply/removal; reject unsafe operations without replay. Use the OS operation lock across CLI requests and plugin reloads, recognizing platform-specific lock-contention errors.
- Workspace New chat uses Projects' default-harness/picker flow with a checkout `cwd`, never a hardcoded harness. Git subfolder captures must explicitly show and validate the repository root.

This file is the living architectural map for AI agents and human contributors working on `tern-projects-zh`. Always keep it up to date:
- **Structural updates**: Whenever files are added, moved, or deleted, update the `Repo layout` above.
- **Architectural shifts**: If database schemas, storage separation, IPC routes, or deletion contracts change, document the new invariants here.
- **Tooling & workflow**: If build commands, test harnesses, or plugin lifecycle hooks change, update the commands section.
Keeping this file accurate prevents regressions and context drift across autonomous agent sessions.
## VCS Conventions

This repository is a plain Git clone (no `.jj`). Prefer `git status` and `git diff`; avoid destructive or mutating commands unless specifically requested.

## Plugin updates

```sh
./scripts/build.sh                                # Build release binary into bin/tern-projects
cargo test --manifest-path indexer/Cargo.toml     # Run backend unit and integration tests
tern plugin types .                              # Regenerate tern.d.luau after Tern updates
tern plugin link .                               # Link plugin to local Tern instance
tern plugin reload                               # Reload plugin in running Tern instance
tern ctl css plugin:local:tern-projects-zh:styles styles.css   # Hot-swap the sheet into the running window (no reload); prints parse errors
```

## Deletion safety

- **Durable Library vs. Disposable Index**:
  - `index.sqlite` is a rebuildable cache of history transcripts. Schema version bumps force a reindex.
  - `library.sqlite` stores durable user configurations (curated projects, folder associations, custom pins, chat assignments, global settings). Never drop or clear `library.sqlite` during index rebuilds.
  - Library schema v2 adds `project_chats(project_id,uid)` for retained automatic memberships. Saving changed source folders captures matching indexed chats, including archived chats, under the library write lock before replacing folders. Explicit `project`/`none` assignments override retained membership; old paths are not kept as live matching rules. Retention survives disposable-index rebuilds, cascades on project removal, and is cleared for verified UIDs during permanent chat deletion. Schema v1 upgrades transactionally without overwriting projects, annotations, or settings.
  - Index schema v3 stores `cwd`, `project_root` and `worktree_root` through `text::index_path` (verbatim prefix stripped, native separators on Windows); query scopes and discovered grouping key on the same spelling. The discovered snapshot skips the OS temp directory, `.claude-quarantine`, and roots listed in the library setting `hidden_roots` (JSON array, written by the `root-hide` / `roots-unhide` library ops), reporting the skipped count as `hidden`; it marks groups whose folder no longer exists on disk with `missing: true`, and the panel leaves those out of the workspace list. Skipped chats stay in Recent and in search.
  - Index schema v7 adds `interrupted`, `tokens` and `cost` columns (defaults 0) to `sessions`, and stores `sessions_fts` through `text::cjk_split` (U+200B between adjacent token characters when either is CJK); queries turn each word into a quoted split-token phrase with a prefix on the last term, and snippets drop U+200B before reaching the panel.
  - OMP chats record `interrupted` (last message assistant `stopReason` `error`/`aborted` or role `toolResult`; subagents stay false), `tokens`/`cost` summed over `message` and `model_usage` usage, and `resume.restore_command`/`fork_command`; `recaps::load` reads the newest recap per session id from `<home>/.omp/agent/history.db` once per snapshot/query/archived call (missing or foreign DB means null recap, never an error; recaps stay out of FTS), and snapshot project/discovered groups report `usage` summed over every visible chat including subagents before `per` paging.
  - The library setting `pinned_projects` (JSON array of row keys, `project:<id>` or `discovered:<root>`, newest first; op `project-pin`) orders the projects list. Every settings reply carries it; the panel merges both snapshots and moves pinned rows to the front, skipping keys with no row. So a hidden or ignored folder keeps its pin for when it returns, and a removed project's key is inert (project ids are never reused).
- **Automatic Compilation**:
  - `lib/backend.luau` automatically compiles the Rust binary with Cargo when the plugin loads and caches the binary inside `<plugin.data>/backend/`. Requests queue until compilation finishes.
  - On macOS, resolve the active Apple SDK with `/usr/bin/xcrun --sdk macosx --show-sdk-path`, set `SDKROOT`, and use `/usr/bin/clang` for native C compilation and both supported Cargo target linkers. This avoids mixing PATH-provided linkers with an incompatible SDK; other platforms retain Cargo's defaults.
  - Build failures retain complete Cargo output in Tern's log and summarize compiler errors before progress/warning noise in the UI. SDK discovery and asynchronous Cargo spawn failures must settle all queued callers.
- **Always-on Sidebar**:
  - `window.luau` keeps one `tern-projects-zh.panel` pane per tab. It creates it on `window_start`, `focus`, and `tab_created`; restored tabs that never receive `tab_created` are covered by the `focus` path.
  - Creation goes through `cx:new_block(kind, args, "split", { target, dir = "left", ratio, focus = false })`. `focus = false` is mandatory: a default split would steal focus from the chat pane.
  - The anchor is a terminal pane (`PaneInfo.kind == nil`), never another block pane: sharing a split with a narrow block makes the ratio land far below a readable width.
  - Width is a share, not a column count. `cx.layout:resize` returns true but does not resize a plugin block pane on Tern 0.9.12, and a block's `cx.cols` is a placeholder until it re-renders, so neither can be used to hit an exact column width. New sidebars open at `tern.kv` `sidebar-share` (default 0.16). On every `focus`, the window compares each tab's sidebar share (the `ratio` of the tab's root split, sidebar first) with the share it last saw for that tab; a share that moved is a drag and is stored, so the width carries to the next tab even when focus moves to another tab. A first look and a new sidebar only record the share; nested splits are not remembered.
  - The sidebar is never dismissable: every `pane_closed` re-checks all tabs on the next tick and recreates a missing sidebar. `tab_closed` only forgets the panes the window created.
- **Fail-Closed Deletion Safety**:
  - Permanent chat deletion verifies source identity and idle store conditions before removing any files or database records.
  - Harnesses with native CLI commands (e.g. Codex, OpenCode) use their verified native CLI deletion subcommands.
  - Harnesses without native deletion (OMP, Claude, Pi, Cursor) remove only verified session files/artifacts and refuse if the process is running or store ownership cannot be proven.
  - OMP history cleanup accepts only verified table/FTS schemas and bounded indexing triggers, deletes exact binary-matched session IDs and verified owned dependents, and preserves unattributed history. Unknown triggers, foreign-key dependencies, or ambiguous indexed/unindexed dependent identities refuse deletion.
  - OMP confirmation is revalidated after acquiring the history write lock with a 5000ms busy timeout; SQL deletion and FTS repair must succeed before transcript removal. Filesystem removals and SQLite commit are not crash-atomic; partial failures are reported without automatic retry.
  - Never delete user project files, repositories, or worktrees during chat deletion. The one exception is recycling a discovered junk folder (ADR 0004): library ops `junk-check` and `junk-delete` accept only a present or missing discovered group root in `text::index_path` spelling, repeat the full safety check and content-token comparison before moving, refuse unreadable entries, reparse points, `.git` (any ASCII case), curated or other existing roots (including hidden, ignored and fully archived groups; a root whose metadata fails for a reason other than not-found refuses) and the home/root chain, walk at most 2000 entries / 200 MB without following links, and only move the folder to the system recycle bin (no permanent-delete fallback).
- **Keyboard Shortcuts**:
  - Global shortcuts remain Tern-owned (`settings.json` `keybinds`). The window reports `cx.actions:keys()` effective bindings to Settings; the plugin never stores a second keymap in the library, KV, or saved pane state.
  - `tern-projects-zh://shortcuts?`, `keyboard?`, and `keyconfig?` require a live focused sidebar in the calling window. They respectively report the keymap or invoke only the fixed `preferences` / `open_config` commands; no arbitrary command or file path is accepted.
  - Settings requests a keymap snapshot every second while open. Pane/generation liveness stops stale polling, and identical snapshots do not redraw or disturb dialogs. Panel-only navigation and actions remain a separate fixed reference.
  - Tern’s native Keyboard editor may omit unbound plugin actions; Settings exposes their copyable IDs and the native settings-file command without inventing replacement defaults.
  - Off macOS the `projects` and `search` commands carry no default keys: Tern 1.0 binds `ctrl+alt+s` and `ctrl+alt+shift+s` itself, and a plugin bind on keys the defaults or the preset use is left out (`plugin bind left out` in `tern.log`). macOS keeps `cmd+alt+s` / `ctrl+alt+cmd+s`, not checked against Tern 1.0's macOS keymap. Before adding a default chord, reload and check `tern.log` for that warning.
- **Live Chat Highlight**:
  - The window polls `tern inspect --json` every 2.5 s (`tern.process.run`; the window API exposes a pane's program but not its arguments) and keys each live non-panel pane by its `omp_session_file` when present (the transcript omp writes now, which also covers a fresh `omp` and a pane that switched sessions), else by its command line. `cx.agents:list()` supplies the pane's agent state (`working`, `waiting_input`, `idle`, `exited`). Every sidebar receives every session's live panes as `{key, state, here, unread}` entries in a `live-state` action, `here` marking panes in the sidebar's own tab; only changed payloads are sent. An `agent_state` event re-publishes the last listing with fresh states at once; new panes wait for the next poll. A failed poll logs and retries; three consecutive failures stop polling until the next plugin reload.
  - Unread: an `agent_finished` event with result `done` or `failed` for a pane other than `cx.session:focused()` marks that pane `unread` until a `focus` event names it; `exited` / `closed` results and `pane_closed` clear it. Each change re-publishes the last listing at once. Unread lives in window memory only: a plugin reload clears it, and nothing is stored in the library, KV or pane state.
  - The panel marks a chat row live when a key contains the chat's session id (the `uid` after `agent:`): role `tern-projects.chat-live` / `child-live` for a pane in this tab (tinted row), `-away` instead of `-live` for one in another tab or session (no tint), with suffix `-working` or `-waiting` by state. The dot after the age breathes while working, is steady while waiting (two ring pulses when the state arrives) and hollow when idle; a waiting row also shows 等待输入 before its age and an unread one 未读 (waiting wins), so no state rests on colour or motion alone. This covers every omp pane, `claude --resume <id>`, `codex resume <id>`, and `opencode --session <id>`; Pi resumes by path, and a fresh non-omp chat has no id in its command line, so neither is matched.
  - A folded project row shows the most urgent state among the chats it lists (at most 25): 等待输入, then 工作中, then 未读, with a count above one and the count per state in its tooltip; an expanded row shows none, since its chat rows say it (`group_attention` in `panel.luau`).
  - The projects view opens with a `需要你` section (`h:attention`, rows `attn:<uid>`, from `attention_chats`) while any chat the panel holds (pinned, each group's listed chats, Recents) waits for input or has an unread turn in another tab or session; waiting chats come first. Chats in the sidebar's own tab are never listed. A `live-state` payload rebuilds the projects rows only when the section's chats change; rows read their state at render, so the page and selection stay put otherwise.
  - Resuming a chat that already runs in any pane focuses that pane (`cx.layout:focus`, which also switches session) instead of starting a second process on the transcript. The resume URL carries `id=`; the dock's primary button reads 切换 for such rows.
- **Appearance (Tern's own look, ADR 0003 修订)**:
  - Layout and density stay Claude-Desktop. The sheet holds no palette: colours, lines and radii are Tern's theme tokens (`--t1`…`--t3`, `--l1`/`--l2`, `--fill-1`…`--fill-4`, `--accent-*`, `--warn-*`, `--bad-*`, `--r-chip`, `--r-ctl`), so light, dark, custom themes and increased contrast follow Tern. Do not redefine those tokens on the panel root: Tern's own parts inside the panel read them too.
  - `font = "sans"` on the block definition (`blocks/panel.luau`) sets the UI face. Without it Tern draws list rows and text nodes in the terminal font whatever the sheet says. `var(--mono)` is only for paths, branches, commands and figure rows.
  - Colour carries meaning: accent = the dock's one primary action, keyboard focus, a working chat, unread; warning = a chat waiting for input. The new-chat row is a plain fill because the dock already holds the primary. The state dot is 6px: `tp-working` while working, steady while waiting, a hollow ring when idle.
  - Section headers are the name and its counted unit, then actions at the right edge (`panel.luau` `heading()`, `ui.luau` `c.header`: `.tp-sec-l` / `.tp-sec-v`). No numbering, no uppercase or tracked labels, no decorative rules.
  - Projects and chats differ by position and voice: a project row sits flush with its chevron, a semibold name and its chat count (`count`) on the right, replaced on a folded row by its most urgent state; a chat row shows its age there. A project's own chats and their subagents carry the role prefix `tern-projects.in-` (`in-chat`, `in-chat-parent`, `in-child`, with the usual `-live` / `-away` suffixes) and indent one level (icon under the project icon, 22px; subagents 36px). Pinned, 需要你, Recents and search rows keep `tern-projects.chat…` and stay flush.
  - A chat with subagents hangs its disclosure chevron in the row padding (negative margins on `::before`), so its icon lines up with every other chat's; its subagents sit 14px further in.
  - Right-click menus on project and chat rows are Tern's native menu: `native_menu` passes `{id, label, icon, keys, danger}` rows built from `menu_entries` and `MENU_META`, plus a Chinese `copy` row. A bare id string would be labelled from itself in English.
  - ASCII figures (`lib/ascii.luau`; `panel.luau` "ASCII figures" and "Dock figures" blocks) carry real content only: each is a `.tp-fig` with a name and a reading. 索引 is the spinning torus beside the elapsed time and the chat total once an index run lasts 0.8 s (`index_shown`; shorter runs show nothing, so the list is not pushed down and back). The dock holds the other two: 代理状态, for a live chat, its agent states over the last two minutes in up to 40 cells (`s.live_hist`, appended on every changed `live-state` payload; a key that disappears is recorded `exited`); 活动, for a project group, the chats started on each day (`created_ms`, not the last-active day) over up to 16 Monday-first weeks from one `query --limit 1000` per group (`--project-id` for curated, `--scope repository --cwd <root>` for discovered; the latter's membership equals the discovered group's, verified by count and uid set on 48/48 groups), cached in `s.heat` for the panel's life, peak day in the accent. `fig_cells` fits both dock figures to the panel's columns so a narrow sidebar keeps the newest cell in view. The readouts under the new-chat button (`.tp-stats`: 会话 · 今日 · 运行中, plus 等待输入 only while an agent waits) come from a `query --scope all --limit 300` issued with every projects reload (the total, and chats updated since local midnight, `300+` past the limit) plus the `live-state` entries (agents in any session that have not exited, and those in `waiting_input`). One timer (`fig_loop` / `fig_wake`) repaints the panel only when a figure needs new content (torus 166 ms, else 1 s while any live pane is listed so the strip and the ages advance) and stops otherwise. Grid rows are one `div` per row with no-break-space blanks. `tern.kv` `tpzh-ascii = false` (Settings → 外观 → ASCII 动画) turns every figure off; the readouts stay. The torus is a port of ascii-magic-art 1.0.2's `spinning-torus` (MIT, © 2026 ASCII Magic); the notice in `lib/ascii.luau` must stay with any copy.
  - Motion runs on Tern's clock; the panel does not repaint for it. The figure timer is the one exception: it draws the torus, and repaints once a second while any live pane is listed. The rest is CSS transitions and keyframes, `-stencil-text-effect: numeric` for the readouts, and `transition = "layout"` on the list and the segmented control with a `motionKey` on what travels. A `motionKey` is unique in its list and stable across reloads, or rows fly on every reload. Entrances play once because the node's `key` changes with its subject (`on:<selection>`, `heat:<group>`). Only the working dot and the torus loop; the dot is stepped to 12 paints per 1.8 s because a smooth loop holds the window at 60 fps. Tern animates menus, dialogs and the preview drawer itself; do not add a second entrance there.
  - Every width-dependent layout reads `s.cols`: `cx.cols` at `init`, then each `resize`. A plugin reload runs `init` on a pane that keeps its size, and Tern sends no `resize` for it, so without the `init` value a reloaded panel falls back to 44 columns.
  - Tern renders plugin CSS with stencil, not a browser. `[data-surface="plugin.tern-projects-zh.panel"]` also matches the overlay layer that hosts menus and pickers: a `background` on that root paints an opaque sheet over the whole pane (bisected). `font-stretch` is an unknown property; any parse error is logged once at load as `plugin style sheet has errors`, so check `tern.log` after every stylesheet change. `@keyframes` stay top-level.
  - To look at a style change without touching the user's window, start a second window with its own `TERN_CONFIG_DIR`, `TERN_DAEMON_SOCKET`, `HOME`/`USERPROFILE` and `--control PORT`, link the checkout in `<config>/plugins/tern-projects-zh.path`, set `"enabled": false` in that data folder's `titles.json`, then drive it with `tern ctl --control PORT` (`appearance`, `click`, `key`, `shot`). Send `window-focus on` first: an unfocused window carries Tern's `html.inactive` styles and does not report pane sizes, so `cx.cols` stays put while the panel's pixels change.
- **Launch and Resume Contracts**:
  - Fresh chats launch with the primary project directory as `cwd`. Any additional folders are passed via harness-supported CLI flags (e.g. `--add-dir`), or a warning is surfaced before launching primary-only.
  - Command generation must be safely quoted per OS (`shell_join` on Unix, Base64-encoded command blocks on Windows).
  - Fresh-chat launch URLs carry a per-nonce `launch:<nonce>` claim bound to the exact pane, command, and directory. Claims expire after 10 seconds and must be consumed before tab creation; a claim never substitutes for a live focused Projects panel on the local host.
  - Launch and resume open the chat tab in one Tern session per project. The panel names it (`name=` query parameter, also bound into the launch claim). Curated membership is the backend's decision, so the panel reads it off the groups it holds (`s.projects`, or `s.project_list` in Search; each group lists at most 25 chats): the group listing the chat's uid, else the curated project the chat is explicitly assigned to. Otherwise the chat's indexed `project_label` — the discovered group's own name, computed from the same `project_root` — so worktree and subfolder chats join their project's session even when older than the group's listed chats or opened from Search; a chat with no project root, or a launch from the tab's own directory, uses the directory's basename. When another held group shares the name but not its root, the parent folder is appended (`app (dev)`). Known gap: an automatically matched chat of a curated project whose name differs from its folder, when not among the group's listed chats, lands in the folder-named session. The window switches to an existing session (`cx.session:find_session`) or creates one (`cx.sessions:create`); both settle asynchronously, so the route polls `cx.session:sessions()` (100 ms, 30 tries) until the target is current before `cx.layout:new_tab`. A session created here also opened Tern's default tab; its panes are closed (sidebar last) once the chat tab exists.

## Keyboard shortcuts and chat launch

- Global shortcuts belong to Tern's `settings.json` `keybinds`. Report `cx.actions:keys()` effective bindings to Settings; never store a second keymap in the library, KV, or pane state. Keep panel-only actions/navigation as a separate fixed reference.
- `tern-projects-zh://shortcuts?`, `keyboard?`, and `keyconfig?` require a live focused Projects panel in the calling window. They only report bindings or invoke fixed `preferences` / `open_config` commands; never accept arbitrary commands or file paths.
- `tern-projects-zh://prompt?` (`kind=rename|model`, `key`, `value`), `ask?id=` and `interrupt?id=` require a live focused Projects panel in the calling window. `prompt` returns a non-nil `cx:prompt` answer to that pane as a `prompt-answer` JSON event; `ask` and `interrupt` resolve the id in the last live-pane listing, re-check the asking panel or a live target after a prompt, and toast the agent failure reason.
- `tern-projects-zh://follow?` must not require a focused panel (Refresh and panel init ask from the background). It only answers the calling pane, with the folder of a shell in that pane's own tab.
- While Settings is open, request a keymap snapshot every second. Stop stale polling through pane/generation liveness; identical snapshots must not redraw or disturb dialogs. Tern's Keyboard editor may omit unbound plugin actions: expose copyable IDs and the native settings-file command without inventing defaults.
- Fresh chats use the primary project directory as `cwd`. Pass additional folders through supported harness flags (such as `--add-dir`), or warn before launching primary-only. Quote commands per OS: `shell_join` on Unix, Base64-encoded command blocks on Windows.
- Open tabs and splits through the host CLI, resolving the panel's exact window and session before creation and focus. Splits target the first non-Projects pane in the origin tab (the origin panel if alone). Never substitute the CLI's default window or session when the panel cannot be found.
- New chat and Resume have separate plugin KV placement preferences and both default to a tab. Each can split right/down or open a local desktop window; external app resumes retain their own placement.
- Create `launch:<nonce>` claims after the host CLI fails or when New window requires the desktop process. Store the pane, command, directory, placement and launch kind in the claim; pass only its nonce in the link. Require the exact live focused Projects panel on the local host, expire after 10 seconds, and consume before creation.
- Resolve Codex/Claude Resume commands at both launch boundaries: current persisted host ACP preferences for the CLI, and current window preferences for link fallback. Preserve backend/copy commands and `agents.auto_acp` / `agents.keep_tui` opt-outs.
- `resume.command` rewrites a launch to `tern acp <agent>` without losing arguments: `--model` and each `--add-dir` folder (one flag per folder; Claude's own CLI lists several after one) pass through, and only `--cd` is dropped because the tab's cwd carries it. Any argument it does not know, or cannot quote safely, keeps the original CLI command. When `harnesses::launch` gains a flag, add it there and to `scripts/test_acp_args.py`.

## Chat preview

- The preview is read-only: the panel fetches the selected chat through the `transcript` library request and never launches an agent or adds a block. A selection moved by a reload or by search paging refetches it; a selection that is not a chat clears the drawer instead of leaving stale text. `Esc`, `Space` on the shown chat, or the close button closes it.
- The preview header uses the same title the chat list shows: the shared `TITLE` SQL expression in `sessions.rs` (user title, then the existing tool/generated/first-message rule), with the library opened and joined.
- Keep one transcript request in flight per panel: while it runs, remember only the newest wanted chat and fetch it when the answer lands, and drop answers for a cleared or superseded drawer.
- Open the transcript through the deletion-safe path check (`delete::safe_path`): a real file inside the harness's own history folder (`source` without its `agent:` prefix), with symlinked or escaping paths refused. Parse OMP and Claude Code only; other harnesses keep the backend's "not available" notice, and no preview affordance is offered for them.
- Stream the file line by line and retain only bounded state, over one consistent snapshot: bound the second pass by the first pass's file length, retry both passes once when the file is rewritten, then report that the chat changed instead of mixing versions. OMP sessions are trees, so render only the branch OMP resumes on and ignore abandoned entries: as OMP's loader, the last tree record selects itself (branch summaries, records after a `/tree` jump) unless its `activeLeafId` names the branch it was written beside (`null` clears it; a vanished id falls back to the newest self-selecting record). Files without parent links render in file order. Claude Code keeps the user's text beside tool output and shows human-queued prompts, but not task notifications or non-human origins.
- Return at most the newest 128 KiB of markdown from at most 400 turns, plus how many messages were omitted, so one canvas update stays inside Tern's limits even for a single oversized record. Hide thinking and tool output; condense consecutive tool calls to one line with clipped names and a capped summary.


## Contribution workflow

When working in a fork, after completing a change that could benefit upstream, briefly suggest contributing it if the user hasn’t already discussed doing so. Explain that draft PRs are very welcome and the maintainer is happy to help refine the contribution. Offer a friendly invitation once per session, and respect the user’s decision.

AI-assisted bug-fix PRs (not enhancement PRs!) must reference an issue. Reuse an existing issue or open one before the PR to discuss scope.

- Describe changes and testing evidence in the PR.
- Prefer Jujutsu (`jj`) for version-control tasks; use Git if `jj` is unavailable. Do not run destructive version-control commands unless explicitly requested.
- Keep changes focused. Update this file when the code map, commands, conventions, or core invariants change; do not turn it into a change log or an exhaustive file inventory.
- Maintainers handle version bumps when publishing releases. Do not change `plugin.toml`'s version unless the maintainer requests a release; commits without a version increase do not trigger update notifications.
