# Changelog

All notable changes to `tern-projects` will be documented in this file.

## [Unreleased] — tern-projects-zh

### Fixed
- **项目统一按最近活动排序**: 保存过的项目以前总排在自动分组前面，很久没用也一样。现在置顶项在最前面，其余不分来源，按最近消息从新到旧排列；还没有会话的项目按创建时间算。手动拖动过的顺序仍然优先。
- **看过会话后提示会清除**: 切回一个标签页时，焦点可能停在侧栏上，以前要再点一下会话，「需要你」里的提示才消失。现在切到会话所在的标签页就会清除。
- **保存为项目的目录不再列两次**: 目录保存为项目后，它的自动分组不再出现在列表里。组里还有不属于任何项目的会话时，分组仍会保留。
- **正在打开的会话也能永久删除**: 以前会提示「先关闭它再删除」，只能归档。现在确认后先关闭运行它的 Tern 窗格，再删除会话；确认框会说明进行中的工作会中断。删除后，所有侧栏都不再列出或选中它，空出来的标签页会关闭并切到下一个；如果是最后一个标签页，就只留下侧栏。在 Tern 之外打开，或由上级会话占用的会话仍会保留，并说明原因。
- **窄侧栏里对话框的按钮不再被裁掉**: 放不下时按钮会换行。
- **刚用过的会话也能永久删除**: 会话在上次索引后有新内容时，以前会提示「Original source changed since indexing」，只能归档。现在直接按会话文件的当前内容检查。确认后会话又有变化时，仍会保留它。
- **标签页多时不再卡顿**: 每个标签页都有一个侧栏，以前看不见的侧栏也在每秒重绘、定时刷新，标签页越多越卡。现在只有正在显示的侧栏工作，其他侧栏切换过去时立即更新。
- **其他会话在运行时也能永久删除**: 以前只要有一个 OMP 或 Claude Code 进程开着，所有会话都只能归档。现在只检查要删除的会话是否正在运行。Claude Code 的这项改进只在 Windows 上生效；OMP 需要支持 `omp session lease`。
- **自动 ACP 不再丢掉启动参数**: Tern 的 `agents.auto_acp` 开启时，Claude Code 和 Codex 的新会话以前收不到项目的默认模型，Claude Code 有多个附加目录时只收到第一个。现在模型和全部附加目录都会传入；Windows 上目录名含中文时，也用 Tern 的聊天界面打开。遇到 Tern 聊天界面不支持的参数，或者附加目录、模型名含有 `$`、反引号或双引号时，会改用工具自己的终端界面打开。
- **中文搜索能在任意位置匹配**: 连续的中文以前按一整段索引，只能从这段开头匹配，例如「解决样式冲突」里搜「样式」找不到。现在每个汉字单独索引，中文、英文和数字混写也能搜到，索引升级后自动重建一次。
- **A reloaded sidebar keeps its layout**: after a plugin reload the panel laid itself out for 44 columns whatever its real width, so a wide sidebar showed the narrow layout. It now takes the pane's width when it starts.
- **View tabs show their names in a wide sidebar**: from 48 columns the 项目 / 工作区 / 搜索 / 设置 tabs carry labels, but the labels were squeezed to nothing and only the icons showed.
- **Dead sidebar panes are closed**: before rebuilding a tab's sidebar, the window closed exited sidebar panes through `cx.session:close`, which the Tern SDK does not have; the error was swallowed and the dead pane stayed. It now uses `cx.layout:close`.
- **Tab stops on every view once**: Tab and Shift+Tab cycle 项目 / 工作区 / 搜索 / 设置, as the top bar does. The old cycle still stopped on a separate "discovered" view that the merged list no longer has, so one press reloaded the same list.
- **Continued chats are not subagents**: OMP also writes `parentSession` on a top-level session when a chat is forked or continued, so those chats were filed under the earlier chat as subagents. Only a transcript inside its parent's companion folder is a subagent now; the parser revision bump re-reads indexed OMP chats once.
- **Subagent rows read as children**: a subagent row has a neutral tree icon and a smaller, muted title, its connector starts at the row's edge, and a parent row says `子代理 N` instead of a branch glyph and count.
- **Projects and chats look different**: a project's chats now indent under its row, with their icons under the project icon (subagents one level further), instead of starting at the project's own left edge. A chat with subagents hangs its chevron left of its icon, so every chat icon lines up. A project row has a semibold name and shows its chat count on the right (a folded row shows its most urgent state there instead); chat rows keep their age.
- **Right-click menus in Chinese**: project and chat rows passed bare action ids to Tern's native menu, which labelled them in English (`Copy resume command`). They now carry the same Chinese labels, icons and keys as the keyboard menu, with separators, a red 永久删除…, and 复制 last.
- **OMP subagent transcripts**: task-tool subagents write their transcripts one level deeper, inside the spawning session's companion folder (`<session-stem>/<Agent>.jsonl`), where the depth-2 scan never reached them — invisible in search and preview while their files kept growing on disk. The indexer now walks that level, reads the `parentSession` record for attribution (schema v4 adds the `parent` column and migrates existing databases), titles the row after its spawn prompt — the only text that ever says what the agent was asked to do — and pins each transcript directly beneath its spawning chat in project cards with a tree connector (├─ / └─), newest first. Recents keeps listing conversations only, so a busy parent no longer floods the list with one row per subagent; deletion accepts the nested depth and the existing dependent-inventory still covers the companion folder.

### Added
- **会话完成提示**: 会话完成一轮而你还没看过时，它在「需要你」里显示「完成」，所在项目的名字变色并标「完成」。项目展开时，或者同一项目里还有会话在工作时，也会提示。一轮结束后索引立即刷新，新开的会话不用再等两分钟。
- **AI 提交**: 项目有未提交的改动时，右键菜单多出「AI 提交…」。OMP 的 commit 角色模型按主题把改动分成一个或几个提交，侧栏列出每个提交的标题、说明和文件；你点「提交」后，插件才在本地提交，不推送。整个过程不经过会话，也不带会话的上下文。已经暂存了一部分时，只把暂存的部分写成一个提交。删除的文件和依赖锁文件只发文件名，不发内容。文件名像密钥的文件不发给模型，也不提交。
- **自动结束空闲会话**: 「设置 → 会话 → 结束空闲会话」可以选 30 分钟到 24 小时，默认关。OMP 会话空闲超过这个时间就结束，空出来的标签页也会关闭；对话记录保留，在侧栏点会话可以恢复。正在显示、工作中、等待输入、结果还没看过、有后台任务或子代理、有未发送文字的会话不会结束。如果开启后马上有会话要结束，会先列出来让你确认。
- **Windows 用资源管理器选择项目目录**: 点「新建项目」会直接弹出资源管理器的目录选择窗口，从当前标签页的目录开始；表单里的「添加目录…」也用这个窗口。窗口打不开时改用面板内的目录浏览器。
- **「工作中」读数和列表**: 顶部读数由「运行中」改为「工作中」，只统计正在干活的 agent。数字大于 0 时点击它，或从「面板选项…」里选「显示工作中的会话」，就能在「需要你」下面展开这些会话；不在面板已载入会话里的工作中的 agent 会单独列出数量。
- **失败标记**: 一轮出错的会话在还没看过时显示「失败」，项目行也会优先提示「失败」。切到会话所在的标签页或等 agent 重新工作后，标记消失。
- **标为未读与标为已读**: 会话右键菜单新增「标为未读」和「标为已读」。手动标的未读会进入「需要你」，重载插件和重启后仍保留；打开会话会自动清除它。
- **稍后提醒**: 右键菜单的「稍后提醒…」可以把会话暂时移出项目、已置顶和最近列表，可选 1 小时后、3 小时后、今天 18:00、明天 09:00 或下周一 09:00。列表底部的「稍后提醒」一节集中列出它们；到时间后，或会话等待输入、失败、完成一轮时，会话回到「需要你」。搜索和已归档列表不受影响。
- **多选与批量操作**: 按住 `Ctrl`（macOS 为 `Cmd`）点击逐个选中会话，按住 `Shift` 点击选中一段；键盘可按 `x` 选中当前会话、按 `Shift+↑/↓` 扩大范围。底部面板显示已选数量，可批量归档、移到项目、稍后提醒或永久删除，一次最多处理 200 个会话。永久删除前会列出哪些会删除、哪些会保留和原因，删除后不能撤销。按 `Esc` 取消选择。
- **撤销**: 归档会话、隐藏目录或设置稍后提醒后，列表下方会出现 5 秒撤销提示，点击「撤销」或按 `Ctrl+Z` 即可撤回。稍后提醒只在一次操作能准确还原全部会话时提供撤销。
- **数字键打开会话**: 侧栏有焦点时，当前页前 9 个根会话旁边显示编号，按 `1`–`9` 直接打开；侧栏失去焦点时编号隐藏。
- **「最近的会话」命令**: 在 Tern 命令面板运行「项目：最近的会话」，或给动作 `plugin.tern-projects-zh.recent` 绑定快捷键，即可在最多 10 个正在运行的其他会话之间选择切换，最近聚焦过的排在前面。
- **复制目录路径与分支名**: 项目和会话的右键菜单新增「复制目录路径」；有分支信息时还会显示「复制分支名」。
- **自动排序设置**: 设置 → 项目列表 → 自动排序可选「最近消息」（默认）或「创建时间」。手动拖动排序仍然优先，在「面板选项…」里选「恢复自动排序」后按所选规则排列。
- **拖入文件夹新建项目**: 把一个或多个文件夹（最多 20 个）拖进侧栏，会直接打开填好名称和目录的项目表单，确认保存后创建。如果拖入的单个文件夹已经属于某个项目，会直接选中该项目。
- **项目可以拖动排序**: 拖动项目名改变顺序，或选中项目后按 `Alt+↑` / `Alt+↓`，也可以用右键菜单的「上移」「下移」。顺序存在 `library.sqlite`，重启和重建索引后保留。置顶项目和其他项目分开排序；「面板选项…」里可以恢复自动排序。
- **项目行上的新建会话按钮**: 鼠标移到项目行或选中它时，项目名旁边显示 `+`，点击后直接在该项目新建会话，不展开也不折叠项目。
- **动效更新**: 展开、折叠和置顶时列表行平滑让位，新行淡入；标签底板滑到选中的标签；选中内容淡入，活动图从最早一周向右显现；数字变化时滚动；按钮有按压回弹，复制后变为对勾。工作中的状态点由闪烁改为呼吸，刚开始等待输入时提示两次。很快结束的索引不再闪出图框。系统开启「减少动态效果」后没有位移和循环。做法取自 oil-ui（MIT）。窄侧栏的会话用量行不再写工具名，费用不会被截断。
- **项目显示当前分支的 PR 状态**: 选中或展开项目时通过 GitHub CLI（gh）查询仓库的拉取请求并缓存两分钟，只查询 GitHub 远程；项目提示和底部「拉取请求」块显示当前分支 PR 的检查结果（`#123 ✓` / `✗` / `◔`）与草稿、已合并、已关闭状态，再列最多三个打开的 PR，点击打开 GitHub 链接；设置里可关闭查询，未安装或未登录 gh 时照常工作并说明原因。
- **符合特征的垃圾目录可以移到回收站**: 自动发现且符合清理规则的目录（空目录、名字像临时目录、Codex 按日期建立的临时位置）可在行菜单里「移到回收站…」；删除前会检查内容、占用情况和链接，只移到系统回收站，会话记录不会删除，也能从回收站恢复。
- **搬走的目录可以重新关联**: 已发现的目录在磁盘上不存在后，设置 → 会话 会显示丢失的目录和会话数量，可用「重新关联」选择新位置；OMP 的 `mv --virtual` 把 OMP 会话移到新位置，其他工具的会话保持原样，并同步项目目录、置顶和手动隐藏记录，不会移动目录里的文件。
- **项目行显示未提交和未推送的改动**: 项目行在会话数前显示当前仓库未提交的文件数（`±N`）和未推送的提交数（`↑N`），项目提示和底部详情写明分支、未提交文件、未推送提交和落后的提交数；只读取系统 Git 的状态，超时或出错的仓库不显示标记。
- **每个项目记住自己的默认工具和模型**: 编辑项目时可选默认工具（或跟随全局），选定工具后可填写默认模型；新会话优先用项目的默认工具，项目没设时用全局默认工具。模型只在用对应工具启动时传入，工具不支持时会先提示。
- **侧栏里改名、追问和中断会话**: 会话的行菜单新增「重命名…」，改名后的标题用于列表、预览和搜索，优先于自动标题，重建索引后仍保留，留空恢复原标题；运行中的 OMP 会话可在「追问…」里发一句消息，工作中的会话可「中断」，失败时会提示原因。
- **选中的会话显示摘要、用量与续跑、分叉操作**: 侧栏底部显示 OMP 会话的最新摘要（取自 OMP 的 `history.db`，没有摘要时显示最后一条回复）和累计 token、按标价估算的费用，项目底部显示合计用量；上一轮中断且没有在运行的 OMP 会话可以从行菜单或底部按钮续跑，也能从行菜单分叉成新会话。索引升级后旧 OMP 会话会自动重读一次。
- **Pinned projects**: the row menu of a project or folder has 置顶项目 / 取消置顶. Pinned rows lead the 项目 list, newest pin first, and carry the pin glyph pinned chats have. Pins live in the library setting `pinned_projects`, so they survive an index rebuild.
- **Live chat highlight**: chats running in a sibling pane of the sidebar's tab get a tinted row and a state dot — pulsing accent while the agent works, warn while it waits for input, muted when idle. The window reads `tern inspect --json` every 2.5 s, keys omp panes by their current session file (fresh chats included) and other panes by their command line, and takes the agent state from `cx.agents:list()`.
- **Switch instead of resume**: a chat that already runs anywhere in the window is focused (switching session if needed) rather than started a second time; the dock button reads 切换 for such rows.
- **One Tern session per project**: 新建会话 and 恢复 open the chat in a session named after the project (curated name, or the discovered folder; worktree chats follow their project; same-named folders get their parent appended), switching to it when it exists and creating it otherwise; a newly created session keeps only the chat tab.
- **ASCII figures**: drawn in the terminal mono, one row per line. While the index runs, a spinning torus (ported from ascii-magic-art 1.0.2's `spinning-torus`, MIT) beside the elapsed time and the chat total. In the dock, a live chat shows its agent states over the last two minutes as a strip (working / waiting / idle); a project shows the chats started on each day of up to 16 weeks as a dot grid with the peak day in the accent, revealed once per selection. A narrow sidebar shows fewer cells or weeks instead of cutting off the newest. Under the new-chat button, three readouts (会话 · 今日 · 工作中: indexed chats, chats updated since midnight, agents working right now) whose digits roll when a value changes. One timer repaints only while a figure moves. Settings → 外观 → ASCII 动画 turns all of it off (`tern.kv` `tpzh-ascii`).
- **Subagent rows fold behind their spawning session**: project-card subagent transcripts no longer sit inline beside every other chat. A parent session carries a disclosure chevron and child count; descendants render as a nested tree with ├─ / └─ connectors only while each parent is expanded. Single-click selects, Enter resumes, Left/Right and the row menu fold or reveal children, and expansion follows the session uid across project and pinned rows and survives panel/plugin reload. Recents stays conversation-only; search results remain flat matches.
- **Chats running in other tabs and sessions**: a chat whose agent runs anywhere, not only beside the sidebar, gets the LED after its age (no row tint, which stays for this tab's chats). Idle LEDs are hollow instead of dim, so working, waiting and idle differ by shape and motion, not colour alone; a waiting chat also reads 等待输入 before its age. A fourth readout, 等待输入, appears under the new-chat button only while an agent waits, and 工作中 counts only agents currently working in any session instead of every agent pane beside this tab. Tern's `agent_state` event pushes state changes at once instead of at the next 2.5 s poll.
- **Sidebar width is remembered**: after you drag a sidebar's edge, the next tab's sidebar opens at that width (`sidebar-share`, stored on the next focus in any tab). Visiting a tab whose sidebar was never resized does not overwrite it.
- **Unread chats**: when an agent's turn ends (done or failed) while you are not looking at it, its row reads 完成 (or 失败 for a failed turn) before its age until you go to its tab. A waiting prompt still reads 等待输入 instead. These marks are kept for the window's life; hand-set 未读 from the row menu is stored in `library.sqlite` and survives a reload.
- **Folded projects say what needs you**: a collapsed project row shows the most urgent state among its chats: 等待输入, then 失败, then 完成, then 工作中, then 已到时间, then 未读, with a count when more than one chat is in it. Expanded, the project row names only 失败 and 完成, and the chat rows say the rest.
- **需要你 section**: chats in another tab or session that wait for input, failed, finished unseen, reached their reminder time, or are marked 未读 by hand, are listed at the top of the projects view, above 工作中 (when expanded) and 已置顶, in that order. A chat in the sidebar's own tab is not listed, since it is on screen. The section lists chats from the panel's snapshots (including `marked`, pinned, each project's listed chats, Recents, and live `snoozed` entries) and leaves once nothing needs you.
- **全部收起**: while any project is open, the projects heading shows a 全部收起 button (Orca's collapse-all) that folds every project and remembers it. Each chat's subagent fold is kept for when its project reopens.
- **A new session selects its repository**: a new sidebar, a terminal that changes folder, and a chat that is not indexed yet select the project or folder they run in; the chat's own row takes over once it is indexed. Only the project's own folders match, not their subfolders.

### Changed
- **No default shortcuts off macOS**: Tern 1.0 binds `ctrl+alt+s` (and `ctrl+alt+shift+s`, Save as) itself, so the plugin's defaults were left out of the keymap with a warning. The Projects and Search commands now ship without keys on Windows and Linux; bind them in Settings → 全局快捷键 or Tern's Keyboard settings. macOS keeps `cmd+alt+s` / `ctrl+alt+cmd+s`.
- **More Chinese copy**: page counters (`第 1 / 3 页`, `1–50 / 共 230`), the 或 / 然后 between shortcut keys, and picker nouns are Chinese. The search scope button says 工作树 for the worktree scope, so 工作区 only names OVNFS checkouts; the hidden-folders hint says 项目列表.
- **Chinese copy**: the remaining English UI strings (search empty states, ignored folders, launch warnings, deletion notes, chat preview, Workspaces, the project editor and backend build messages) are now Chinese. The projects section heading reads `项目 · N 组`; the search scope menu says 当前工作树 / 当前仓库.
- **The panel follows Tern's theme**: text uses Tern's interface font instead of the terminal font, and colours, lines and corners come from the active theme in light, dark and increased contrast. The accent marks only the dock's primary action, keyboard focus, working chats, 完成 and 未读; the warning colour marks 等待输入. Section headings are plain (`项目 4 组`), without numbers, uppercase labels or rules, and the dock is separated by one line.
- **Narrow sidebars**: the dock's buttons stay on one line at the default width, rows fade out above the dock instead of being cut mid-line, the keyboard menu no longer runs past the panel's edge, and a long folder path in the chat preview wraps.
- **Chinese README**: the README describes this fork, its differences from tern-projects 0.2.18 and the title-generation settings.

## [Unreleased]

## [0.2.18] — 2026-12-08

### Fixed
- **Workspaces dialogs**: **New workspace**, branch, apply preview, removal and the workspace actions menu now open as a dialog over a dimmed list, with their title, instead of drawing their text, name field and buttons straight over the Workspaces page ([#18](https://github.com/thegeneralist01/tern-projects/issues/18)).

## [0.2.17] — 2026-12-02

### Added
- **Chat placement**: choose where **New chat** and **Resume** open — **New tab** (default), **Split right**, **Split down**, or **New window** on the local desktop — under Projects Settings. The two choices are independent; splits open beside the tab's work pane instead of dividing the sidebar, and external-app resumes still open in their app.
- Thanks to [@theLastOfCats](https://github.com/theLastOfCats) for [PR #14](https://github.com/thegeneralist01/tern-projects/pull/14).

### Fixed
- **Symlinked folders**: Recents' **This folder** and Search's **Worktree** / **Repository** scopes now find chats started in a folder reached through a symlink, such as `/tmp` on macOS ([#15](https://github.com/thegeneralist01/tern-projects/issues/15)).

## [0.2.16] — 2026-11-18

### Added
- **Optional OVNFS Workspaces**: a hidden-when-uninstalled tab for creating and forking checkouts, native Tern agent status, source-change and commit inspection, guarded apply previews and removal, branch preservation, and adding unassigned workspaces as projects. Commit warnings cover all checkout refs; save-before-remove requires all unreturned commits to be reachable from HEAD. Apply is disabled when Git history is unreadable. New chat follows the normal default-harness/picker flow in the checkout. Discovery includes official installer locations; Refresh picks up installation or removal without reopening. Workspace UI verified on Linux only; macOS and Windows have not been tested interactively.
- **Read-only chat preview**: **Preview** (dock button, actions menu, or `Space` in Projects) opens the selected OMP or Claude Code chat in a drawer over the lower part of the panel, as a chat view (your messages right, the agent's left), without starting the agent or adding a block to the layout. Thinking and tool output stay hidden, consecutive tool calls condense to one line, prompts you queued while the agent worked appear as your messages, an OMP session shows only the branch OMP resumes on (including one you returned to with a branch summary), and long chats show their newest part. The drawer follows the selection and keeps the selected row visible above it; `Esc`, `Space` on the shown chat, or its close button closes it. Settings and Workspaces hide the drawer.
- Thanks to [@chrisro320](https://github.com/chrisro320) for [PR #11](https://github.com/thegeneralist01/tern-projects/pull/11) and [PR #13](https://github.com/thegeneralist01/tern-projects/pull/13).

## [0.2.15] — 2026-11-14

### Added
- **Sidebar position memory**: closing Projects with its shortcut remembers which side of its neighbor it sat on (left, right, above or below), and the next panel opens on that side instead of always on the left. Only a panel that lands beside its neighbor is narrowed to the sidebar width. The Projects shortcut on a focused panel also closes it right after a plugin reload, instead of first only refocusing it; Search and Settings still switch it.
- **Recents folder scope**: a **This folder** / **All** toggle beside Projects' Recents header narrows the 15 most recent chats to those started in the panel's folder, using the same matching as Search's Worktree scope (so a repository's subfolders count as one folder). **This folder** is the default; **All** shows the previous global list. Ignored source folders stay hidden from both scopes. The choice is remembered across panel reopen and plugin reload, a panel retargeted to another folder keeps that folder across reload until the tab's terminal is followed again (see below), an empty folder shows its own empty state, a scope switch never shows the previous scope's chats, and the same scopes are reachable from Panel options (`Shift + F10`). Search is unchanged.
- **Panel folder follows the terminal**: the folder behind **New chat**, Recents' **This folder** and Search's **Worktree** / **Repository** scopes (unless Search is pinned to a discovered folder) now follows the terminal or agent last focused in the panel's tab, as Tern's Files pane does. A `cd` there or a click on another terminal updates it in place without closing open dialogs or leaving the Recents page (a row menu for a chat from the old folder closes with its row); **Refresh** re-reads it. After a plugin reload, until you click a terminal, the panel follows the tab's focused or only terminal. Previously the panel kept the folder it was opened with until reopened.
- Thanks to [@chrisro320](https://github.com/chrisro320) for [PR #10](https://github.com/thegeneralist01/tern-projects/pull/10) and [PR #12](https://github.com/thegeneralist01/tern-projects/pull/12).

## [0.2.14] — 2026-11-13

### Fixed
- **Remote chat launches**: start and resume chats through the host CLI in the originating panel's window and session, preserving ACP preferences. Link fallback receives a fresh authorization lifetime after CLI failure.

## [0.2.13] — 2026-11-12

### Added
- **Source-folder ignores**: Discovered folders offer a reversible **Ignore source folder…** action; Settings lists ignored paths with **Unignore**. Rules cover existing and future descendant/worktree chats consistently across projects, recents, pins, search, and archived browsing, before counts and pagination. Library schema v3 preserves rules across index rebuilds without changing transcripts, assignments, retained memberships, pins, or archive state.
- **Pull request checks**: GitHub Actions runs backend tests and Clippy correctness/suspicious-pattern checks on Linux, macOS (Intel), and Windows, compiles runtime Luau and enforces strict headers, and validates workflows and shell scripts. A stable **PR checks** status aggregates the results; fork runs require no secrets and use read-only permissions and pinned, verified tools.

### Changed
- **Library compatibility**: source-folder ignores upgrade library schema v1/v2 to v3. Older builds cannot open v3; they refuse it without overwriting data. Back up the library before upgrading if rollback is required.
- **Portable integration fixtures**: select Cursor storage by platform, JSON-escape Windows worktree paths, compare folder and repository roots without platform-specific spelling assumptions (including concurrent first-open checks), and generate synthetic Git metadata inside the temporary home for clean CI checkouts.

### Fixed
- **ACP resumes**: Codex and Claude Code Resume open Tern’s ACP interface when automatic ACP is enabled, while respecting each agent’s own-interface preference. Copied resume commands remain portable CLI commands.

## [0.2.12] — 2026-11-06

### Fixed
- **Rust toolchain discovery and builds**: honor Cargo installations selected through the host's `PATH` before checking Cargo home and common Unix installation locations, including Homebrew. Add the resolved Cargo directory to the build `PATH` across platforms so Cargo can find `rustc` and sibling tools, while preserving Apple's SDK/compiler overrides on macOS.
- Thanks to [@lumiarna](https://github.com/lumiarna) for their first contribution in [PR #1](https://github.com/thegeneralist01/tern-projects/pull/1).

## [0.2.11] — 2026-11-05

### Added
- **Native shortcut customization**: Projects Settings shows Tern’s actual global bindings, including user overrides, unbound commands, multiple shortcuts, and key sequences. **Edit in Tern** opens native Settings; copyable action IDs and **Open settings.json** cover unbound commands absent from Tern’s Keyboard page. Panel-only controls remain a separately labeled reference, with no second shortcut configuration.

## [0.2.10] — 2026-11-04

### Added
- **Update confirmation toast**: successful manual and automatic in-app updates show **Updated!** with the installed version, even if the Projects panel closes during reload. Failed or unconfirmed installations stay silent; acknowledged successes are not repeated on subsequent reloads.

### Fixed
- **Chats survive project folder changes**: existing indexed chats remain associated with their project when its source folders are changed or renamed, including archived chats and overlapping projects. Retained associations survive reindexing and apply to project-scoped search; explicit assignment choices still take precedence. Reusing the old path does not pull unrelated new chats into the project. Historical missing paths resolve through surviving parents, including macOS filesystem aliases. Original transcripts are unchanged.

## [0.2.9] — 2026-11-03

### Changed
- **Update checks every 6 hours**: automatic checks now run at startup when the last check is at least 6 hours old, then every 6 hours, instead of daily. With Automatic installation enabled, new releases arrive within about 6 hours.

## [0.2.8] — 2026-11-03

### Added
- **Automatic installation**: opt-in automatic updates under Settings → Plugin updates (off by default). When enabled alongside automatic checks, newly checked official versions install without manual review. Automatic installation attempts at most once per version without automatic retry on failure, defers while permanent chat deletion is active, and preserves manual review after a failed attempt.

## [0.2.7] — 2026-11-03

### Fixed
- **Stale update errors**: after a terminal update installs the version a failed in-app installation targeted (or newer), Settings shows the plugin as current instead of keeping the old installer error. Check failures and failures for versions still newer than the installation remain visible.

## [0.2.6] — 2026-11-03

### Fixed
- **In-app installer discovery**: resolve the Tern executable from the host's PATH or standard user-local CLI and macOS application locations before starting the approved installation. Updates no longer depend on the GUI host finding a bare `tern` command. Installation consent, deletion exclusion, disk verification, and the single-attempt policy are unchanged.
- Older installations that cannot launch the installer can bootstrap this fix with the README's manual update command from a terminal.

## [0.2.5] — 2026-11-03

### Fixed
- **macOS backend builds**: use the selected Apple SDK and compiler/linker together. An older linker inherited through `PATH` can otherwise fail on newer Command Line Tools SDK architecture entries even when Rust and Cargo are installed.
- **Build diagnostics**: surface compiler errors instead of leading progress/warning output, keep complete Cargo output in Tern's log, and distinguish SDK discovery, Cargo startup, and compilation failures.

## [0.2.4] — 2026-11-03

### Added
- **Plugin update checks**: checks the official stable manifest version at startup when due and every 24 hours, with a persistent opt-out, Check now, and available-update notice.
- **Consent-based installation**: Settings shows installed/latest versions, offers Cancel-first installation review, and always provides the README's manual command. Installation uses Tern's supported installer, verifies the resulting version from disk, recovers status after plugin reload, and never overwrites a linked checkout.
- **Deletion-safe updates**: the in-app installer and permanent chat deletion exclude one another, including deletion requests queued during an installation. Checks remain independent of the Rust backend.

### Fixed
- **OMP permanent deletion**: removes prompt history attributed to the selected session and verified owned dependents, while preserving other sessions and unattributed prompts. Unsupported schemas, trigger side effects, ambiguous identities, busy stores, and stale confirmations refuse before source removal; SQL statement failures roll back before unlinking transcripts.
- **Projects commands and New chat on Tern 0.9.5**: `Projects`, `Projects: Search` and `Projects: Settings` now open the panel, and **New chat** opens its tab. Tern 0.9.5's `cx.session:pane(id)` and `cx.layout:split(id, …)` can return nil for a live pane id, so the window now looks panes up through `cx.session:panes()` and opens the panel with `cx:new_block(…, "split")` when `split` finds no target.
- Thanks to [Florian Séran (@flosrn)](https://github.com/flosrn) for this fix, imported from [commit `abcdcdf`](https://github.com/flosrn/tern-projects/commit/abcdcdfc87f85868d38835e5d7fbaa0fb7b3648e).
- **Responsive New chat**: a configured default harness skips the full tool survey. Preparation shows progress and Cancel, with 15-second launch-plan and 65-second survey deadlines. Timed-out launch plans retain verified alternatives; failed surveys offer an explicit retry without enabling unverified tools.
- **Request lifecycle**: spawn failures reach callers, failing build callbacks no longer strand other requests, and cancelled or superseded launches cannot start queued processes or apply late results.
- **Launch authorization**: short-lived, pane- and payload-bound claims isolate concurrent launches, reject changed commands and replay, and preserve the focused local Projects-panel requirement. Cancel now works while a picker is open.
- **Windows paths**: launch plans, OMP overlays, saved project folders, and folder browsing use normal drive/UNC spellings instead of `\\?\` prefixes. Unsupported device paths and non-Unicode paths are preserved rather than silently redirected.
- Thanks to [Shengfu Zhao (@Zestful-ss)](https://github.com/Zestful-ss) for the [Windows launch fix](https://github.com/Zestful-ss/tern-projects/commit/adb7395f50fdd5331e015a8fecb7b1e76fdbd85c), [folder-storage fix](https://github.com/Zestful-ss/tern-projects/commit/7470c81b6dd21dfebc200dbfd4c7e77ba5619947), [New-chat improvements](https://github.com/Zestful-ss/tern-projects/commit/cca6635cb7081fc1c43e74ec39ab60d2c07cdcba), and [OMP history cleanup](https://github.com/Zestful-ss/tern-projects/commit/f70784911f20fb04e22a92e6c3bd5467ec6a4a6d). Original authorship is preserved; upstream safety and interaction corrections are recorded separately.

## [0.2.3] — 2026-10-16

### Added
- **Visual hierarchy**: title-case section headings (`Pinned`, `Projects`, `Folders`, `Recents`), aligned margins, and an inline `+` button on the Projects header for immediate project creation.
- **Multi-folder workspaces**: projects group multiple source folders with a designated **Primary** launch directory; automatic `--add-dir` flag passing for supported harnesses (OMP, Claude Code, Codex).
- **One-handed keyboard navigation**: 4-stop `Tab` view cycling (`My projects` ➔ `Discovered` ➔ `Search` ➔ `Settings`), `Shift+F10` options menu, keyboard-navigable archived pages (`Ctrl+P` / `Ctrl+N`), and `Esc` hide for in-flight mutations.
- **Inspectable dock**: dedicated branch indicators (`⎇ main`) that don't truncate when directory paths are long.
- **Safe operation lifecycle**: operation errors stay inside their active sheet; in-flight tasks can be dismissed (`Esc`) without cancelling background execution.

### Changed
- Overlay cards, dialogs, and menus now use solid backgrounds (`var(--card)`) to eliminate background bleed-through.
- Unified primary buttons to match native Tern sheet styling in both light and dark appearances.

### Fixed
- Serialized SQLite first-open initialization lock to eliminate database busy errors during concurrent first launches.
- Preserved nearby row selection when an active project, pin, or chat is archived, unpinned, or deleted.

---

## [0.2.2] — 2026-10-15

### Added
- **Automatic backend build**: compiles the Rust indexer in the background on first plugin load without manual steps.
- **Product rename**: clean migration from legacy `tern-sessions` namespace to `tern-projects`.

### Fixed
- Serialized index schema migration in a single SQLite transaction with lock re-checks to prevent startup races.

---

## [0.2.0] — 2026-10-15

### Added
- Curated **My Projects** view alongside automatic **Discovered** folder groups.
- Durable project metadata storage in `library.sqlite`, isolated from the disposable search cache.
- Fresh chat launching directly into installed agent CLIs (`omp`, `claude`, `codex`, `pi`, `opencode`, `cursor`).
- Global pinned chats and 15-chat recents list.
- Local chat archiving and verified native deletion across all 6 supported harnesses.
