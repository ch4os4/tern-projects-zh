<h1 align="center">tern-projects-zh</h1>

<p align="center">
  Tern 的中文项目侧栏：在一处查看、恢复、搜索和整理所有 agent 会话。
</p>

<p align="center">
  <a href="#安装">安装</a> ·
  <a href="#上手">上手</a> ·
  <a href="#功能">功能</a> ·
  <a href="#快捷键">快捷键</a> ·
  <a href="#支持的工具">支持的工具</a> ·
  <a href="#隐私与数据">隐私与数据</a> ·
  <a href="#已知限制">已知限制</a> ·
  <a href="CHANGELOG.md">更新日志</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sidebar-dark.png">
    <img src="docs/screenshots/sidebar-light.png" width="100%" alt="侧栏的三个画面：项目列表和活动图、选中三个会话后的批量操作、稍后提醒的时间选择">
  </picture>
</p>

<p align="center">
  <sub>左：项目列表和活动图。中：选中 3 个会话后批量处理。右：设置稍后提醒。图中的项目和会话都是示例数据。</sub>
</p>

[Tern](https://stencil.so/tern) 是支持会话复用的终端。这个插件在每个标签页左侧放一条侧栏，按项目列出你和 agent 的历史会话，并指出哪些会话在等你处理。

它读取 **OMP、Claude Code、Codex、Pi、OpenCode 和 Cursor** 的本机会话记录。这些工具不需要任何改动。

## 你能得到什么

- **先看到该处理的会话。** 等待输入、失败、刚完成、到了提醒时间和标为未读的会话，集中列在最上面的「需要你」。
- **接着上次继续。** 选中会话按 `Enter` 就能恢复。会话已经在运行时，直接切换到它的窗格，不会启动第二份。
- **一次处理一批。** 多选后一起归档、移动、设置提醒或永久删除。归档和提醒做错了，5 秒内可以撤销。
- **搜得到中文。** 搜索覆盖标题和消息，中文词可以从任意位置匹配。
- **知道项目的状态。** 在项目名右侧看到未提交和未推送的数量，在底部看到当前分支的拉取请求。
- **跟随你的主题。** 颜色和圆角取自 Tern 主题，浅色和深色都适用。

## 安装

先准备好：

- **Tern**。当前版本在 Tern 1.0.2 上运行过。
- **Rust** stable 版（含 Cargo）和系统的 C 编译工具。macOS 用 `xcode-select --install` 安装 Apple 开发者工具。

然后克隆本仓库，并链接到 Tern：

```sh
git clone <仓库地址> tern-projects-zh
cd tern-projects-zh
tern plugin link .
tern plugin list
```

`tern plugin list` 里应有 `tern-projects-zh`，状态是「就绪」。

第一次加载时，插件自动编译 Rust 后端，侧栏顶部显示进度。编译失败时，侧栏显示原因，完整输出在 Tern 日志里。修好后点「刷新」重试。

> [!IMPORTANT]
> **自动标题默认开启。** 会话没有合适的标题时，插件把第一条用户消息（最多 600 个字符）发给 `titles.json` 里的模型网关。默认网关在本机，但它可能再转发给云端模型。不需要时，把 `enabled` 改为 `false`，见[自动标题](#自动标题)。

**更新**：在仓库目录里运行 `git pull`，再运行 `tern plugin reload tern-projects-zh`。项目库会自动升级，旧版插件不能打开升级后的项目库。

**停用**：运行 `tern plugin unlink tern-projects-zh`。

<details>
<summary><b>可选组件</b></summary>

| 组件 | 用途 | 没有时 |
|---|---|---|
| [GitHub CLI](https://cli.github.com)（`gh`，需要登录） | 显示拉取请求 | 不显示，设置页写明原因 |
| 兼容 OpenAI Responses 的本机网关 | 生成会话标题 | 显示会话原来的标题 |
| [OVNFS](https://github.com/stencil-hq/ovnfs) | 「工作区」视图 | 不显示这个视图 |

</details>

## 上手

侧栏自动出现在每个标签页左侧。你关掉它，它会重新出现。

1. 点击项目名，展开它的会话。
2. 双击会话恢复它，或选中后按 `Enter`。
3. 鼠标移到项目名上，点旁边的 `+`，在这个项目里新建会话。
4. 右键点项目或会话，查看全部操作。键盘按 `Shift+F10`。
5. 按 `/` 搜索。

## 功能

### 看清每个会话的状态

行尾的圆点表示运行状态：呼吸是工作中，常亮是等待输入，空心是空闲。重要的状态同时写成文字，不只靠颜色区分。

| 位置 | 内容 |
|---|---|
| **需要你** | 其他标签页里要你处理的会话，按「等待输入、失败、完成、已到时间、未读」的顺序排列 |
| **工作中** | 正在干活的 agent。点顶部的「工作中」读数展开，默认收起 |
| **项目** | 收起时显示其中最紧急的一种状态。有会话完成而你还没看过时，项目名变色并标「完成」，展开时也一样 |
| **稍后提醒** | 你推迟处理的会话，在列表最下面，默认收起 |

切到会话所在的标签页，「完成」和「失败」就会清除。右键选「标为未读」，可以把会话留在「需要你」里。这个标记在重启后仍然保留，打开会话后自动清除。

### 快速处理会话

- **稍后提醒**：右键选「稍后提醒…」，可选 1 小时后、3 小时后、今天 18:00（17:00 前可选）、明天 09:00 或下周一 09:00。会话先离开列表，到时间回到「需要你」。agent 提前等待输入、失败或完成一轮时，会话会提前回来。
- **多选**：`Ctrl` 点击逐个选中，`Shift` 点击选中一段，也可以按 `x`。macOS 用 `⌘` 代替 `Ctrl`。一次最多处理 200 个会话。
- **撤销**：归档、隐藏目录或设置提醒后，点「撤销」或按 `Ctrl+Z`，5 秒内有效。批量提醒只在能准确还原全部会话时提供撤销。
- **按数字打开**：侧栏有焦点时，前 9 个会话显示编号，按 `1` 到 `9` 直接打开。
- **最近的会话**：在 Tern 命令面板运行「项目：最近的会话」，在正在运行的会话之间切换，最多列出 10 个。
- **结束空闲会话**：在设置里选一个时间，OMP 会话空闲超过它就自动结束，释放内存。默认关。对话记录保留，点会话可以恢复。正在显示、等待输入、结果还没看过、有后台任务或有未发送文字的会话不会结束。
- **预览**：按 `Space` 阅读内容，不启动 agent。支持 OMP 和 Claude Code，最多显示最新的 400 轮或 128 KiB。
- **重命名、置顶、归档、移到项目、永久删除**：都在右键菜单里。新标题也能搜到。

OMP 会话还能**续跑**中断的一轮、**分叉**成新会话、直接**追问**，并显示摘要和用量。费用按标价估算，不是账单。OMP 的子代理会话收在父会话下面。

### 管理项目

- **自动分组**：没有保存成项目的会话，按所在目录自动成组。
- **保存为项目**：给项目起名、选图标，并添加一个或多个目录。也可以把文件夹拖进侧栏新建，一次最多 20 个。
- **排序**：置顶的项目始终在最前面，其余按最近消息从新到旧排列。也可以拖动项目名，或按 `Alt+↑` / `Alt+↓` 手动排序。设置里可以改为按创建时间排列。
- **默认工具和模型**：每个项目可以单独设置。没有设置时用全局默认工具，全局也没有时询问。
- **跟随终端**：侧栏跟随当前标签页里最近聚焦的终端目录。切到正在运行的会话时，侧栏选中它。
- **活动图**：选中项目，查看最多 16 周里每天开始了多少个会话。

### 搜索

按 `/` 搜索全部会话的标题和消息。范围可以是当前工作树、当前仓库、全部会话或某个项目。结果按时间或相关度排序，每页 50 个。

### Git 与拉取请求

项目行的 `±N` 是未提交的文件数，`↑N` 是未推送的提交数。插件只读取状态，不执行 fetch。

行上有 `±N` 时，可以右键选「AI 提交…」：

1. 插件把未提交的改动交给 OMP 的 commit 角色模型，按主题分成一个或几个提交。这一步只读取，不经过任何会话，也不带 AGENTS.md、技能和 MCP。
2. 侧栏列出每个提交的标题、说明和文件，以及不提交的文件和原因。
3. 点「提交」后，插件才在本地提交，不推送。写好方案后文件又有改动时，插件拒绝提交。

- 已经暂存了一部分时，只把暂存的部分写成一个提交。
- 改动内容会发给 commit 模型。文件名像密钥的文件（例如 `.env`、`*.pem`）除外，它们也不会放进提交。
- 删除的文件和依赖锁文件（例如 `Cargo.lock`、`package-lock.json`）只发文件名，不发内容，其余和普通文件一样处理。
- 在 OMP 里用 `/model` 设置 commit 角色。没有设置时插件只提示，不改用主会话的模型。
- 当前标签页没有这个项目的 OMP 会话，或者会话还在忙时，插件只提示，不写方案。

选中项目时，底部显示当前分支的拉取请求和检查结果，以及最多 3 个其他未合并的拉取请求。只支持 GitHub 仓库，结果缓存 2 分钟，可以在设置里关闭。

### 整理目录

| 操作 | 效果 |
|---|---|
| **从列表隐藏** | 目录不再出现在项目列表里，会话仍能搜到 |
| **忽略源目录…** | 目录和子目录的会话从列表、搜索和计数里全部隐藏 |
| **重新关联** | 目录搬走后指定新位置。只移动 OMP 会话的记录，不移动文件 |
| **移到回收站…** | 只对空目录和临时目录提供。含有 `.git` 或正在使用的目录会被拒绝 |

「移到回收站」的完整规则见 [ADR 0004](docs/adr/0004-recycle-junk-folders.md)。

### 工作区

安装 OVNFS 后，侧栏多出「工作区」视图，用来管理临时检出：创建、派生、查看改动、应用改动、把提交保存为分支和删除。插件不会自动启动 OVNFS。

## 快捷键

下面的按键在侧栏有焦点时生效。

| 操作 | 按键 |
|---|---|
| 移动选择 | `↑` / `↓`，`PageUp` / `PageDown` |
| 展开或收起 | `→` / `←` |
| 恢复会话，或展开项目 | `Enter` |
| 打开前 9 个会话 | `1`–`9` |
| 预览 | `Space` |
| 选中会话，扩大范围 | `x`，`Shift+↑` / `Shift+↓` |
| 撤销 | `Ctrl+Z` |
| 搜索 | `/` |
| 切换视图 | `Tab` / `Shift+Tab` |
| 新会话 | `Ctrl+N`，macOS 用 `⌘N` |
| 新会话，指定工具 | `Ctrl+Shift+N`，macOS 用 `⇧⌘N` |
| 上移或下移项目 | `Alt+↑` / `Alt+↓` |
| 操作菜单 | `Shift+F10` |
| 复制恢复命令 | `Ctrl+Y` |
| 刷新 | `Ctrl+R` |
| 关闭预览、取消多选、退出搜索 | `Esc` |

### 全局快捷键

macOS 默认用 `⌘⌥S` 聚焦侧栏，用 `⌃⌥⌘S` 搜索。Windows 和 Linux 没有默认按键，因为 Tern 已经占用了对应的组合。把动作 ID 加进 Tern 的 `settings.json` 就能绑定：

```json
{
  "keybinds": {
    "ctrl+alt+p": "plugin.tern-projects-zh.projects",
    "ctrl+alt+shift+p": "plugin.tern-projects-zh.search",
    "ctrl+alt+shift+o": "plugin.tern-projects-zh.settings",
    "ctrl+alt+shift+m": "plugin.tern-projects-zh.recent"
  }
}
```

按键是示例，请避开 Tern 自己的组合。**设置 → 全局快捷键** 显示实际生效的绑定，也能复制动作 ID。

## 支持的工具

| 工具 | 读取的历史 | 恢复命令 | 多个目录 |
|---|---|---|---|
| OMP | `~/.omp/agent/sessions` | `omp --resume <路径>` | 支持 |
| Claude Code | `~/.claude/projects` | `claude --resume <id>` | 支持 |
| Codex | `~/.codex/state_*.sqlite` | `codex resume <id>` | 支持 |
| Pi | `~/.pi/agent/sessions` | `pi --session <路径>` | 只用主目录 |
| OpenCode | `~/.local/share/opencode/opencode.db` | `opencode --session <id>` | 只用主目录 |
| Cursor | 见[已知限制](#已知限制) | `open -a Cursor <目录>` | CLI 有 `--add-dir` 时支持 |

插件在 `PATH`、`~/.local/bin`、`~/.cargo/bin`、`~/.npm-packages/bin` 和 `~/.opencode/bin` 里查找这些工具，并用 `--help` 的输出确认身份。

Tern 开启自动 ACP 后，Claude Code 和 Codex 用 Tern 的聊天界面打开。遇到聊天界面不支持的参数时，插件改用工具自己的终端界面，不丢参数。

<details>
<summary><b>永久删除会移除什么</b></summary>

归档只是隐藏，可以恢复。永久删除会移除原始会话：

| 工具 | 删除的内容 |
|---|---|
| OMP | 会话文件、同名附件目录、备份，以及 `history.db` 里属于该会话的记录 |
| Claude Code | 会话文件、附属文件，以及 `history.jsonl` 里它的记录 |
| Pi | 会话文件 |
| Codex | 运行 `codex delete <id> --force` |
| OpenCode | 运行 `opencode session delete <id>` |
| Cursor | 该会话的数据库记录 |

删除前，插件列出将要删除的内容并要求确认。选中多个会话时，确认框会写明哪些会删除、哪些会保留和原因。永久删除不能撤销。

会话正在 Tern 窗格里打开时也能删除：确认后，插件先关闭窗格，再删除会话，进行中的工作会中断。由上级会话占用，或在 Tern 之外打开的会话会保留。其他会话开着时能不能删，取决于工具：

- **OMP**：可以。OMP 版本没有 `omp session lease` 时，要先退出所有 OMP。
- **Claude Code**：Windows 上可以。macOS 和 Linux 上要先退出所有 Claude Code。
- **Pi、Cursor**：不可以，要先全部退出。

格式不认识、来源不明确、内容已变化或存储正忙时，插件拒绝删除。删除中途崩溃时，可能只删掉一部分，插件不会自动重试。

</details>

## 配置

常用设置都在侧栏的「设置」里：默认工具、自动排序、工具图标、ASCII 动画、结束空闲会话、拉取请求、已归档会话、隐藏和忽略的目录。侧栏宽度直接拖动边缘调整，新标签页会沿用。

### 自动标题

配置文件是数据目录里的 `titles.json`，首次索引时自动创建。生成的标题只存在插件的数据库里，不写回原始会话。

| 键 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `true` | 改为 `false` 关闭标题生成 |
| `gateway_url` | `http://127.0.0.1:3425/v1` | 网关地址，只支持 `http://` |
| `api_key` | 空 | 网关密钥 |
| `model` | `opencode-go/deepseek-v4.1-flash` | 生成标题的模型 |
| `timeout_ms` | `20000` | 单次请求的超时，最小 1000 |
| `max_sessions_per_index` | `24` | 每次索引最多生成的标题数 |

请求失败后，同一会话 6 小时内不再重试。

<details>
<summary><b>相关的 Tern 设置</b></summary>

这些键在 Tern 的 `settings.json` 里：

| 键 | 对本插件的影响 |
|---|---|
| `keybinds` | 绑定插件的全局快捷键 |
| `agents.auto_acp` | 为 `true` 时，Claude Code 和 Codex 用 Tern 的聊天界面打开 |
| `agents.keep_tui` | 列在这里的工具保留终端界面，例如 `["claude"]` |

</details>

## 隐私与数据

索引和搜索只读取会话，全部在本机完成。插件只在三种情况下联网：

| 用途 | 连接到 | 关闭方法 |
|---|---|---|
| 自动标题 | `titles.json` 里的网关 | 把 `enabled` 改为 `false` |
| 拉取请求 | GitHub，通过 `gh` | 设置 → Git 与 PR |
| 编译后端 | Cargo 的依赖源 | 只在首次加载或 Rust 源码变化后发生 |

会改动插件以外内容的操作都要先确认：永久删除会话、重新关联目录、移到回收站，以及在工作区里应用改动、保存分支和删除检出。

<details>
<summary><b>数据文件</b></summary>

Windows 上的数据目录是 `%LOCALAPPDATA%\Tern\plugin-data\tern-projects-zh`。删除任何文件前，先退出 Tern。

| 文件 | 内容 | 能否删除 |
|---|---|---|
| `library.sqlite` | 项目、置顶、归档、标题、未读标记、提醒和设置 | **不能**，删除后无法重建 |
| `kv.json` | 侧栏宽度、展开状态和界面开关 | 能，会恢复默认值 |
| `titles.json` | 自动标题的配置 | 能，但会按默认值重建，标题生成随之开启 |
| `index.sqlite` | 会话的全文索引 | 能，下次索引时重建 |
| `prs-cache.json` | 拉取请求的缓存 | 能 |
| `backend/` | 编译好的后端 | 能，下次加载时重新编译 |

</details>

## 已知限制

**已确认，还没有修复：**

- Cursor 的恢复命令只适用于 macOS。插件也不读取 Windows 上的 Cursor 历史。

**还没有实际测试：**

- 在新环境里从克隆开始完整安装。
- macOS 和 Linux。本项目新增的功能只在 Windows 上运行过。
- 用真实的 agent 测试「等待输入」「失败」、追问、中断和「最近的会话」命令。其中的状态显示和切换逻辑有脚本测试。
- 工作区的创建、应用和删除。在 Windows 上只确认过能列出检出。

## 开发

链接后直接修改仓库里的文件，再运行 `tern plugin reload tern-projects-zh`。Rust 源码有变化时，插件自动重新编译后端。

```sh
# 后端
cargo test --locked --no-fail-fast --manifest-path indexer/Cargo.toml
cargo clippy --locked --manifest-path indexer/Cargo.toml --all-targets -- -D clippy::correctness -D clippy::suspicious

# 界面：需要 Python 3 和 Luau 0.745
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

`luau` 和 `luau-compile` 不在 `PATH` 里时，给 `check-luau.py` 加 `--compiler <路径>`，给其他脚本加 `--runtime <路径>`。

目前有两处检查不能通过，都与使用无关：`test_worktree_scope` 在 Windows 上因为测试里的路径写法而失败；`scripts/test_chat_launch.py` 依赖一个已经删除的文件，不能运行。

<details>
<summary><b>目录结构</b></summary>

```
plugin.toml              插件清单
host.luau                宿主进程入口：注册面板，启动后端
window.luau              窗口进程入口：常驻侧栏、运行状态、启动和恢复会话
blocks/panel.luau        侧栏界面
styles.css               样式，取自 Tern 主题
lib/                     界面组件、后端调用和工作区视图
indexer/                 Rust 后端
  src/adapters/          六种工具的历史读取
  src/library.rs         持久的项目库
  src/sessions.rs        列表、搜索和计数
  tests/                 集成测试
scripts/                 界面测试和构建脚本
docs/adr/                设计决定
```

</details>

修改代码前先读 [AGENTS.md](AGENTS.md)，它写明架构和必须遵守的约束。界面和代码共用的词在 [GLOSSARY.md](GLOSSARY.md)。接入新工具的步骤在 [docs/adding-a-harness.md](docs/adding-a-harness.md)。

## 来源与致谢

本项目基于 [thegeneralist01/tern-projects](https://github.com/thegeneralist01/tern-projects) 0.2.18，拉取请求查询移植自它的 0.2.21。两者的插件 ID 不同，可以同时安装，数据互不共用。感谢原项目的贡献者：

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

- 索引环面移植自 [ascii-magic-art](https://github.com/kailashsr38/ascii-magic-art) 的 `spinning-torus`（MIT，© 2026 ASCII Magic）。
- 动效做法取自 [oil-ui](https://github.com/oil-oil/oil-ui)（MIT，© 2026 oil-oil）。

## 许可证

[MIT](LICENSE)，© 2026 thegeneralist01。
