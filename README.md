# tern-projects-zh

[Tern](https://stencil.so/tern) 的中文侧栏插件。它在每个标签页左侧放一条侧栏，列出你的项目和各个 agent 的历史会话。你可以在侧栏里新建、恢复、搜索和整理会话。

支持六种工具：**OMP、Claude Code、Codex、Pi、OpenCode、Cursor**。

> 本项目基于 [thegeneralist01/tern-projects](https://github.com/thegeneralist01/tern-projects) 0.2.18，之后做了大量修改。界面、侧栏行为和后端都已经不同，用法以本文为准。

![侧栏：需要你、项目列表，以及底部所选项目的活动图](docs/screenshots/zh-sidebar.png)

截图是示例数据，拍摄时还没有 Git 和 PR 状态。

**目录**：[安装](#安装) · [使用](#使用) · [功能](#功能) · [配置](#配置) · [键盘操作](#键盘操作) · [支持的工具](#支持的工具) · [数据与联网](#数据与联网) · [目录结构](#目录结构) · [开发与测试](#开发与测试) · [已知限制](#已知限制)

---

## 安装

需要先准备：

- **Tern**。当前版本在 Tern 1.0.1 上运行过。
- **Rust**（当前 stable 版，含 Cargo）和系统的 C 编译工具。macOS 用 `xcode-select --install` 安装 Apple 开发者工具。
- **仓库的访问权限**。仓库目前是私有的。

步骤：

1. 克隆仓库，并把它链接到 Tern：

   ```sh
   git clone <仓库地址> tern-projects-zh
   cd tern-projects-zh
   tern plugin link .
   ```

2. 运行 `tern plugin list`。列表里应有 `tern-projects-zh`，状态是「就绪」。

插件第一次加载时自动编译 Rust 后端，可能需要几分钟，侧栏顶部会显示进度。你不需要手动运行构建脚本。编译失败时，侧栏显示错误原因，完整输出在 Tern 日志里。修好后点「刷新」重试。

插件按这个顺序找 Cargo：Tern 进程的 `PATH`、`$CARGO_HOME/bin`（没有设置时用 `~/.cargo/bin`）。macOS 和 Linux 还会找 `/opt/homebrew/bin`、`/usr/local/bin` 和 `/usr/bin`。

**更新**：在仓库目录里运行下面两条命令。插件没有应用内更新。

```sh
git pull
tern plugin reload tern-projects-zh
```

**停用**：`tern plugin unlink tern-projects-zh`。

### 可选组件

| 组件 | 用途 | 没有时 |
|---|---|---|
| [GitHub CLI](https://cli.github.com)（`gh`，需要登录） | 显示拉取请求状态 | 不显示，设置页写明原因 |
| 兼容 OpenAI Responses 的本机网关 | 自动生成会话标题 | 显示会话原来的标题 |
| [OVNFS](https://github.com/stencil-hq/ovnfs) | 「工作区」视图 | 不显示这个视图 |

---

## 使用

侧栏自动出现在每个标签页左侧。侧栏被关掉后会自动重建。

- **恢复会话**：点击项目展开，再双击会话，或选中后按 `Enter`。
- **新建会话**：点顶部的「新建会话」。会话在所选项目的主目录，或所选会话的目录里启动。都没有选中时，使用侧栏当前跟随的目录。
- **更多操作**：右键点项目或会话，或按 `Shift+F10`。
- **聚焦侧栏**：在 Tern 命令面板里运行 **项目**、**项目：搜索** 或 **项目：设置**。macOS 可以按 `⌘⌥S`；Windows 和 Linux 要先[设置快捷键](#全局快捷键)。

---

## 功能

### 项目列表

- **一个列表**：你保存的项目和自动发现的代码目录都在「项目」下。项目有名称、图标和一个或多个源目录，第一个是主目录。
- **需要你**：列在最上面。包括其他标签页里等待输入的会话，以及结束后你还没看过的会话（未读）。未读标记只存在窗口内存里，重新加载插件后会清空。
- **置顶**：右键选「置顶项目」，项目就排到列表最前面。置顶的会话单独列在「已置顶」。
- **每组的会话数**：先显示 5 个，最多展开到 25 个，更早的会话转到搜索里看。
- **最近**：最近 15 个会话，可以切换「此目录」和「全部」。
- **跟随终端**：侧栏的目录跟随当前标签页里最近聚焦的终端。切到正在运行的会话时，侧栏选中它那一行。
- **顶部读数**：会话总数、今日更新的会话数、运行中的 agent 数。有 agent 等待输入时，多显示一项「等待输入」。
- **活动图**：选中项目时，显示最多 16 周里每天开始的会话数。

修改项目的目录后，已经归入项目的会话不会丢失。用「移到项目…」手动选择的归属优先于按目录匹配。

### 会话

- **运行状态**：行尾的圆点表示状态。呼吸是工作中，常亮是等待输入，空心是空闲。收起的项目显示其中最紧急的状态。
- **切换**：会话已经在运行时，恢复操作直接切换到它的窗格，不会启动第二份。
- **打开位置**：会话在新标签页里打开，并放进以项目命名的 Tern 会话。
- **预览**：选中会话后按 `Space`，不启动 agent 就能阅读内容。只支持 OMP 和 Claude Code，最多显示最新的 400 轮或 128 KiB。
- **重命名**：新标题用于列表、预览和搜索，留空恢复原标题。
- **中断**：停止正在工作的 agent 的当前一轮。
- **归档与永久删除**：归档只是隐藏，可以恢复。永久删除会移除原始会话，范围见[支持的工具](#支持的工具)。

以下功能只支持 OMP 会话：

- **摘要与用量**：底部显示最新摘要、token 数和费用。费用按标价估算，不是账单。
- **续跑**：继续上一轮中断的内容。
- **分叉会话**：从现有会话另开一个，原会话不变。
- **追问**：直接给运行中的会话发一条消息，不切换窗格。
- **子代理会话**：收在父会话下面，点击父会话展开。

### 新会话的工具和模型

插件按这个顺序选择工具：

1. 你选了「新建会话，指定工具…」时，每次都询问。
2. 项目的默认工具。
3. 全局的默认工具。
4. 都没有设置时，询问。

项目还可以设置默认模型，它只在使用该项目的默认工具时生效。项目有多个目录时，其他目录通过 `--add-dir` 传给工具。工具不支持多个目录时，插件先提示，再只用主目录启动。

Tern 开启自动 ACP 后，Claude Code 和 Codex 会话用 Tern 的聊天界面打开，默认模型和附加目录照常传入。命令里有 Tern 的聊天界面不支持的参数，或者附加目录、模型名含有 `$`、反引号或双引号时，插件改用工具自己的终端界面打开，不丢参数。

### 搜索

- 搜索所有会话的标题和消息，中文可以从任意位置匹配。
- 范围可选当前工作树、当前仓库或全部会话，也可以只搜某个项目。
- 结果按时间或相关度排序，每页 50 个。

### Git 与拉取请求

- **Git 状态**：项目行显示未提交的文件数（`±N`）和未推送的提交数（`↑N`）。底部写明分支和落后的提交数。只看项目的主目录，只读取状态，不执行 fetch。
- **拉取请求**：选中项目时，底部显示当前分支的 PR，以及最多 3 个其他未合并的 PR，并标明检查结果。点击在浏览器里打开。只支持远程 `origin` 在 GitHub 上的仓库，查询结果缓存 2 分钟。

### 整理目录

- **隐藏**：右键选「从列表隐藏」。只影响项目列表，会话仍在「最近」和搜索里。
- **忽略**：右键选「忽略源目录…」。这个目录及其子目录的会话从列表、搜索和计数里全部隐藏。
- **重新关联**：目录搬走后，在 **设置 → 会话 → 目录已不存在** 里选择新位置。插件调用 `omp mv --virtual`，只移动 OMP 会话，不移动目录里的文件。
- **移到回收站**：只对空目录、名字像临时目录的目录，以及 Codex 按日期建立的临时目录提供。含有 `.git`、包含其他项目、正在使用、超过 2000 项或超过 200 MB 的目录会被拒绝。完整规则见 [ADR 0004](docs/adr/0004-recycle-junk-folders.md)。

系统临时目录、`.claude-quarantine` 和已经不存在的目录不进项目列表。

### 自动标题

有些会话没有标题，或标题只是第一条消息的副本。插件会为它们生成简短的标题，语言与第一条消息相同。标题只存在插件的数据库里，不写回原始会话。

> **这项功能默认开启。** 索引时，插件把这类会话的第一条用户消息（前 600 个字符）发给模型网关。默认网关在本机，但它可能再转发给云端模型。不需要时，把 [`titles.json`](#自动标题的配置) 里的 `enabled` 改为 `false`。

### 工作区

「工作区」视图管理 OVNFS 的临时检出：创建、派生、查看改动和未带回的提交、预览并应用改动、把提交保存为分支，以及删除检出。

插件在 `PATH`、`~/.local/bin` 和 Windows 的 `%LOCALAPPDATA%\Programs\ovnfs` 里查找 OVNFS。装在其他位置时，先把它的目录加进 `PATH`，再按 `Ctrl+R` 刷新侧栏。

- 插件不会自动启动 OVNFS，需要你点「启动」。
- agent 正在工作或等待输入时，不能应用改动。工作区里还有运行中的 agent 时，不能删除。
- 删除工作区也会删除被忽略的文件、缓存和超过 100 MB 的文件，这些文件不计入改动列表。

---

## 配置

### 侧栏里的设置

下面的设置都在侧栏里修改。最后一列是存储位置，供排查问题时使用，请不要手动改这些文件。

| 设置 | 在哪里改 | 默认值 | 存储位置和键 |
|---|---|---|---|
| 默认工具 | 设置 → 新会话 | 每次询问 | `library.sqlite`：`default_harness` |
| 工具图标 | 设置 → 外观 | 彩色 | `library.sqlite`：`icon_style` |
| ASCII 动画（索引环面、代理状态条带、活动点阵） | 设置 → 外观 | 开 | `kv.json`：`tpzh-ascii` |
| 未显示的目录 | 设置 → 会话 | 空 | `library.sqlite`：`hidden_roots` |
| 忽略的源目录 | 设置 → 会话 | 空 | `library.sqlite`：`ignored_sources` 表 |
| 拉取请求 | 设置 → Git 与 PR | 开 | `library.sqlite`：`pr_status` |
| 置顶的项目 | 项目的右键菜单 | 空 | `library.sqlite`：`pinned_projects` |
| 项目的名称、图标、默认工具、默认模型、源目录 | 右键 → 编辑项目… | 工具跟随全局 | `library.sqlite`：`projects` 和 `project_folders` 表 |
| 「最近」的范围 | 「最近」标题右侧 | 此目录 | `kv.json`：`recents-filter:v2` |
| 侧栏宽度 | 拖动侧栏边缘 | 标签页宽度的 16% | `kv.json`：`sidebar-share` |

「会话」一节还有三项操作：查看已归档会话、重新关联目录、刷新会话索引。索引每 2 分钟自动刷新一次。

### 自动标题的配置

文件是插件数据目录里的 `titles.json`，首次索引时自动创建，可以手动编辑：

| 键 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `true` | 改为 `false` 关闭标题生成 |
| `gateway_url` | `http://127.0.0.1:3425/v1` | 网关地址，只支持 `http://` |
| `api_key` | 空 | 网关密钥 |
| `model` | `opencode-go/deepseek-v4.1-flash` | 生成标题的模型 |
| `timeout_ms` | `20000` | 单次请求的超时，最小 1000 |
| `max_sessions_per_index` | `24` | 每次索引最多生成的标题数 |

文件格式有误或含有其他键时，插件停止生成标题，但不影响索引。请求失败后，同一会话 6 小时内不再重试。

### Tern 的设置

这些键在 Tern 的 `settings.json` 里，不在本仓库。可以用 **设置 → 全局快捷键 → 打开 settings.json** 打开它。

| 键 | 对本插件的影响 |
|---|---|
| `keybinds` | 绑定插件的全局快捷键，见下一节 |
| `agents.auto_acp` | 为 `true` 时，Claude Code 和 Codex 会话用 Tern 的聊天界面打开 |
| `agents.keep_tui` | 列在这里的工具保留终端界面，例如 `["claude"]` |

### 全局快捷键

Tern 1.0 占用了 `Ctrl+Alt+S` 和 `Ctrl+Alt+Shift+S`，所以插件在 Windows 和 Linux 上没有默认快捷键。要绑定时，把动作 ID 加进 `keybinds`：

```json
{
  "keybinds": {
    "ctrl+alt+p": "plugin.tern-projects-zh.projects",
    "ctrl+alt+shift+p": "plugin.tern-projects-zh.search",
    "ctrl+alt+shift+o": "plugin.tern-projects-zh.settings"
  }
}
```

按键是示例，可以换成别的。**设置 → 全局快捷键** 显示实际生效的绑定，也可以复制动作 ID。

---

## 键盘操作

下面的按键固定不变，只在侧栏有焦点时生效。前两行是全局快捷键，可以改。

| 操作 | macOS | Windows / Linux |
|---|---|---|
| 聚焦侧栏（全局） | `⌘ ⌥ S` | 未绑定 |
| 全局搜索（全局） | `⌃ ⌥ ⌘ S` | 未绑定 |
| 切换视图（项目、工作区、搜索、设置） | `Tab` / `⇧ Tab` | `Tab` / `Shift+Tab` |
| 搜索 | `/` | `/` |
| 移动选择 | `↑` / `↓` | `↑` / `↓` |
| 移动 10 行 | `PageUp` / `PageDown` | `PageUp` / `PageDown` |
| 展开或收起项目、子代理会话 | `→` / `←` | `→` / `←` |
| 恢复会话，或展开项目 | `Enter` | `Enter` |
| 预览会话（项目视图） | `Space` | `Space` |
| 新会话 | `⌘ N` | `Ctrl+N` |
| 新会话，指定工具 | `⇧ ⌘ N` | `Ctrl+Shift+N` |
| 操作菜单 | `⇧ F10` | `Shift+F10` |
| 复制恢复命令 | `⌃ Y` | `Ctrl+Y` |
| 刷新 | `⌃ R` | `Ctrl+R` |
| 关闭预览、清除选择、清空或退出搜索 | `Esc` | `Esc` |

---

## 支持的工具

| 工具 | 读取的历史 | 新会话 | 恢复 | 多个目录 |
|---|---|---|---|---|
| OMP | `~/.omp/agent/sessions` | `omp --cwd <主目录>` | `omp --resume <路径>` | 支持 |
| Claude Code | `~/.claude/projects` | `claude` | `claude --resume <id>` | 支持 |
| Codex | `~/.codex/state_*.sqlite` | `codex --cd <主目录>` | `codex resume <id>` | 支持 |
| Pi | `~/.pi/agent/sessions` | `pi` | `pi --session <路径>` | 只用主目录 |
| OpenCode | `~/.local/share/opencode/opencode.db` | `opencode <主目录>` | `opencode --session <id>` | 只用主目录 |
| Cursor | 见[已知限制](#已知限制) | `cursor-agent` | `open -a Cursor <目录>` | CLI 有 `--add-dir` 时支持 |

插件在 `PATH`、`~/.local/bin`、`~/.cargo/bin`、`~/.npm-packages/bin` 和 `~/.opencode/bin` 里找这些工具，并用 `--help` 的输出确认身份。

**永久删除的范围**：

- **OMP**：会话文件、同名附件目录、备份，以及 `history.db` 里属于该会话的记录。
- **Claude Code**：会话文件、该会话的附属文件，以及 `history.jsonl` 里它的记录。
- **Pi**：会话文件。
- **Codex**：运行 `codex delete <uuid> --force`。
- **OpenCode**：运行 `opencode session delete <id>`。
- **Cursor**：该会话的数据库记录。

删除前，插件列出将要删除的内容，并要求确认。格式不认识、来源不明确、内容已变化或存储正忙时，插件拒绝删除。删除中途崩溃时，可能只删掉一部分，插件不会自动重试。

---

## 数据与联网

Windows 上的数据目录是 `%LOCALAPPDATA%\Tern\plugin-data\tern-projects-zh`。

| 文件 | 内容 | 可以删除 |
|---|---|---|
| `library.sqlite` | 项目、置顶、归档、改过的标题、生成的标题和设置 | **不可以**，删除后无法重建 |
| `kv.json` | 侧栏宽度、展开状态和界面开关 | 会恢复默认值 |
| `titles.json` | 自动标题的配置 | 会按默认值重建，标题生成随之开启 |
| `index.sqlite` | 会话的全文索引 | 可以，下次索引时重建 |
| `prs-cache.json` | PR 查询的缓存 | 可以 |
| `backend/` | 编译好的后端 | 可以，下次加载时重新编译 |

删除任何文件前，先退出 Tern。

**联网**：

- **自动标题**：请求 `titles.json` 里的网关。默认开启，可以关闭。
- **拉取请求**：通过 `gh` 查询 GitHub。默认开启，可以关闭。
- **编译后端**：Cargo 下载缺少的依赖。只在首次加载或 Rust 源码变化后发生。

**会改动插件以外内容的操作**：永久删除会话、重新关联目录、移到回收站，以及在工作区里应用改动、保存分支和删除检出。这些操作都要先确认。索引和搜索只读取会话。

---

## 目录结构

```
plugin.toml              插件清单：ID、名称、版本和入口
host.luau                宿主进程入口：注册面板，启动后端
window.luau              窗口进程入口：常驻侧栏、快捷键、运行状态、启动和恢复会话
blocks/panel.luau        侧栏界面：项目、搜索、设置和各个对话框
styles.css               样式，颜色和圆角取自 Tern 主题
lib/
  backend.luau           自动编译 Rust 后端
  cli.luau               调用后端，解析 JSON
  resume.luau            把命令改写为 Tern 的 ACP 形式
  follow-cwd.luau        跟随终端目录
  project-editor.luau    项目编辑器和目录选择器
  picker.luau            选择列表
  workspaces.luau        工作区视图
  workspace-agents.luau  工作区里的 agent 状态
  ascii.luau             索引环面、状态条带和活动点阵
  fmt.luau  input.luau  textfield.luau  ui.luau    格式化、输入和通用组件
indexer/                 Rust 后端，命令行程序 tern-projects
  src/adapters/          六种工具的历史读取
  src/db.rs              可重建的索引（index.sqlite）
  src/library.rs         持久的项目库（library.sqlite）
  src/sessions.rs        列表、搜索和计数
  src/harnesses.rs       查找工具，生成启动命令
  src/titles.rs          自动标题
  src/gitstatus.rs  src/prs.rs       Git 和 PR 状态
  src/relocate.rs   src/junk.rs      重新关联目录、移到回收站
  src/delete*.rs         永久删除
  src/workspaces.rs      OVNFS 工作区
  tests/                 集成测试
scripts/                 面板测试和构建脚本
docs/adr/                设计决定
docs/screenshots/        截图
AGENTS.md                架构约束和开发约定
GLOSSARY.md              界面和代码共用的术语
CHANGELOG.md             更新日志
```

---

## 开发与测试

用 `tern plugin link .` 链接后，直接修改仓库里的文件。改完运行 `tern plugin reload tern-projects-zh`。Rust 源码有变化时，插件会重新编译后端。

后端检查：

```sh
cargo test --locked --manifest-path indexer/Cargo.toml
cargo clippy --locked --manifest-path indexer/Cargo.toml --all-targets -- -D clippy::correctness -D clippy::suspicious
```

面板检查需要 Python 3 和 [Luau 0.745](https://github.com/luau-lang/luau/releases/tag/0.745)。`luau` 和 `luau-compile` 要在 `PATH` 里；不在时，给 `check-luau.py` 加 `--compiler <路径>`，给其他脚本加 `--runtime <路径>`。

```sh
python scripts/check-luau.py
python scripts/test_recents.py
python scripts/test_follow_cwd.py
python scripts/test_acp_args.py
python scripts/test_live_state.py
python scripts/test_subagents.py
python scripts/test_project_features.py
python scripts/test-workspaces.py
python scripts/test-workspace-agents.py
```

当前有一个测试在 Windows 上失败，还有一个脚本不能运行，见[已知缺陷](#已知缺陷)。`cargo test` 遇到失败的测试程序会停下，加上 `--no-fail-fast` 可以跑完其余测试。

`scripts/build.sh` 只在你要单独使用后端程序时才需要。它把程序放到 `bin/`，并复制一份到 `~/.cargo/bin`。

GitHub Actions 不会自动运行，只能手动触发。修改代码前先读 [AGENTS.md](AGENTS.md)。接入新的 AI 工具时看 [docs/adding-a-harness.md](docs/adding-a-harness.md)，它沿用原项目的内容。

---

## 已知限制

### 已知缺陷

这些问题已经在代码或测试里确认，还没有修复。

- **Cursor 的恢复命令只适用于 macOS，Windows 上的历史也没有读取。** 恢复命令在所有系统上都是 `open -a Cursor`，这是 macOS 的命令。历史在 macOS 上从 `~/Library/Application Support/Cursor` 读取，在其他系统上只从 `~/.config/Cursor` 读取，不读取 Windows 的 `%APPDATA%\Cursor`。
- **保存为项目的目录会列两次。** 一次是项目，一次是自动发现的目录。可以右键把后者从列表隐藏。
- **`cargo test` 的 `test_worktree_scope` 在 Windows 上失败。** 测试的预期路径混用了 `/` 和 `\`，后端返回的路径只用 `\`，按字符串比较时不相等。失败来自测试的写法，与搜索功能无关。
- **`scripts/test_chat_launch.py` 不能运行。** 它要读取已经删除的 `lib/chat-launch.luau`，在任何系统上都会报错退出。

### 未验证项

这些部分还没有实际测试，不代表有问题，也不代表可用。

- **从零安装**：没有在新环境里从克隆开始，完整走一遍安装步骤。
- **macOS 和 Linux**：本项目新增的功能只在 Windows 上运行过。移到回收站在这两个系统上也没有测试。
- **追问和中断**：没有对真实的 agent 测试过。
- **工作区**：在 Windows 上只确认过能列出检出，创建、应用和删除没有测试。

---

## 来源与致谢

本项目源自 [tern-projects](https://github.com/thegeneralist01/tern-projects)，拉取请求查询移植自它的 0.2.21。两者的插件 ID 不同，可以同时安装，数据互不共用。感谢原项目的贡献者：

<p>
<a href="https://github.com/flosrn"><img src="docs/contributors/flosrn.png" width="48" height="48" alt="@flosrn" title="@flosrn"></a>
<a href="https://github.com/lumiarna"><img src="docs/contributors/lumiarna.png" width="48" height="48" alt="@lumiarna" title="@lumiarna"></a>
<a href="https://github.com/Zestful-ss"><img src="docs/contributors/Zestful-ss.png" width="48" height="48" alt="@Zestful-ss" title="@Zestful-ss"></a>
<a href="https://github.com/panosAthDBX"><img src="docs/contributors/panosAthDBX.png" width="48" height="48" alt="@panosAthDBX" title="@panosAthDBX"></a>
<a href="https://github.com/mtardal"><img src="docs/contributors/mtardal.png" width="48" height="48" alt="@mtardal" title="@mtardal"></a>
<a href="https://github.com/122yjs"><img src="docs/contributors/122yjs.png" width="48" height="48" alt="@122yjs" title="@122yjs"></a>
<a href="https://github.com/chrisro320"><img src="docs/contributors/chrisro320.png" width="48" height="48" alt="@chrisro320" title="@chrisro320"></a>
<a href="https://github.com/theLastOfCats"><img src="docs/contributors/theLastOfCats.png" width="48" height="48" alt="@theLastOfCats" title="@theLastOfCats"></a>
</p>

- 索引环面移植自 [ascii-magic-art](https://github.com/kailashsr38/ascii-magic-art) 的 `spinning-torus`（MIT，© 2026 ASCII Magic），声明在 `lib/ascii.luau`。
- 动效做法取自 [oil-ui](https://github.com/oil-oil/oil-ui)（MIT，© 2026 oil-oil），声明在 `styles.css`。

许可证：[MIT](LICENSE)，© 2026 thegeneralist01。

---

## 核对依据

本文按 2026-12-23 的代码写成。要抽查时，从这些位置开始：

| 内容 | 依据 |
|---|---|
| 名称、版本、入口 | `plugin.toml`、`host.luau` |
| 自动编译和 Cargo 查找顺序 | `lib/backend.luau` |
| 常驻侧栏、宽度、快捷键、运行状态 | `window.luau` |
| 列表、菜单、设置项、面板按键 | `blocks/panel.luau` |
| 项目的默认工具和模型 | `lib/project-editor.luau`、`indexer/src/harnesses.rs`、`lib/resume.luau` |
| 设置的键和默认值 | `indexer/src/library.rs`、`indexer/src/titles.rs` |
| 历史位置和恢复命令 | `indexer/src/adapters/` |
| 永久删除的范围 | `indexer/src/delete.rs`、`delete_files.rs`、`delete_native.rs` |
| Git、PR、重新关联、回收站 | `indexer/src/gitstatus.rs`、`prs.rs`、`relocate.rs`、`junk.rs` |
| 工作区 | `lib/workspaces.luau`、`indexer/src/workspaces.rs` |
| 已知缺陷 | `indexer/src/adapters/cursor.rs`、`indexer/src/sessions.rs`、`indexer/tests/index.rs` |
| 未验证项 | 没有单独的记录文件。工作区另见 `CHANGELOG.md` 的 0.2.16 |

近期功能的代码位置：

- 运行状态和未读：`window.luau` 的 `publish_live`、`blocks/panel.luau` 的 `live_state`
- 选中新会话的仓库：`blocks/panel.luau` 的 `select_repo`
- 置顶项目：`indexer/src/library.rs` 的 `pin_project`
- 摘要：`indexer/src/recaps.rs`；用量、续跑和分叉：`indexer/src/adapters/omp.rs`
- 重命名、追问和中断：`window.luau` 的 `prompt`、`ask` 和 `interrupt` 路由
- 项目的默认模型：`indexer/src/harnesses.rs` 的 `append_default_model`
- 中文匹配：`indexer/src/text.rs` 的 `cjk_split`；自动标题：`indexer/src/titles.rs` 的 `generate`
- 外观和动效：`styles.css`、[ADR 0003](docs/adr/0003-hud-editorial-skin.md) 的「修订」
