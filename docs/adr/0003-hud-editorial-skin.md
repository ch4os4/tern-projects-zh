# ADR 0003：外观改为 HUD Editorial 皮肤，版式保留 Claude Desktop

日期：2026-11-07
状态：已接受

## 背景

ADR 0001/0002 与当时的设计规格把视觉准绳定为 Claude Code Desktop 左栏：圆角卡片、柔和阴影、sans 标注。用户要求按 hud-editorial 风格重设计，并选定范围为「皮肤」：版式、密度、交互与数据流不变，只换 token 与「声音」（字体角色）。字体策略选定「本机近似替代」：不内嵌字体文件，不装机。

Tern 0.9.12 的渲染事实（实测）：

- 插件只能声明样式表（`plugin.toml` 的 `styles`），不能带脚本。HUD 的 `hud.js`（scramble / flap / 括号追踪等 JS 动效）不可用；动效只剩 CSS 关键帧。
- 渲染器是 stencil，不是浏览器。`font-stretch` 被判为未知属性，整张表以 `plugin style sheet has errors` 记日志。
- `[data-surface="plugin.tern-projects-zh.panel"]` 同时匹配 `.sf-main`、`.sf-dock` 和承载菜单/选择器的覆盖层。根规则上的 `background` 会把覆盖层涂成不透明，盖住整个面板（二分定位到 `background` 一条声明）。
- 本机没有 Barlow Condensed、Silkscreen、Doto；侧栏标题全是中文，Bahnschrift 没有 CJK 字形。

## 决定

1. 配色：深色主题 Night（墨 `#0f1216` / 骨 `#eee9df`），浅色主题 Fog（`#e3e6e6` / `#151515`），用 `light-dark()` 切换。
2. 单一强调色 Ember `#db5c34`，面积压在 5% 以内：新建会话按钮、选中行左侧 2px 竖线、primary 按钮、聚焦框、LED。`--accent`、`--accent-ink`、`--warn` 全部映射到它。例外：harness 图标保留用户在设置里选的色调。
3. 半径 0；边线一律 1px 细线（`inset box-shadow`）；不用阴影。
4. 四种声音的映射：DISPLAY 省略（没有可用字形）；LABEL = `var(--mono)` 10.5px 大写 +0.12em 字距，用于章节标题、计数、相对时间、按钮文字、标签；CAPTION = `var(--sans)` 正文；PIXEL/DOT = 运行中行末尾的 6px 方块 LED（闪烁 = 工作中，常亮 = 等待输入，暗 = 空闲）。
5. 章节编号：列表表头格式 `01 — 工作区 ———— 48 目录`，编号按显示顺序，计数带单位。
6. 面板背景只画在 `&.sf-main` 与 `&.sf-dock`；根规则只放变量、字体与 `color`。
7. 样式表只用旧表已验证过的写法：`light-dark()` 内只放字面色值；字体只引用 Tern 的 `--sans` / `--mono`；`@keyframes` 放在顶层。
8. ASCII 动画（用户追加要求；参考 easyui.site 的 ai-agent-activity / activity-heatmap / metric-hud，动画部分用 ascii-magic 的 `spinning-torus`）：插件不能带 JS，所以把环面算法移植为 `lib/ascii.luau`（MIT 声明随文件），用 `tern.timer` 逐帧重排「一行一个 `div`」的等宽文本，空白用 NBSP 保宽。spike 实测：48×12 网格 6 fps，cpu p50 1.2 ms / p95 2.5 ms。图框只画真实数据：索引进度、代理状态历史、每天开始的会话数（`created_ms`，不是最后活跃日）、三项读数。热力图成员取 `--scope repository --cwd <root>`，实测 48/48 个 discovered 分组的 count 与 uid 集合与分组一致。
9. 单一定时器：按当前最快的动画需求取周期（环面 166 ms、读数滚动 80 ms、热力图显现 100 ms、有运行中会话 1 s），无动画即停。设置页「外观 → ASCII 动画」存 `tern.kv` 键 `tpzh-ascii`；关闭后不显示任何图框，读数不滚动。

## 理由

皮肤范围能在一张样式表 + 两处 Luau 表头改动内完成，可整体回退。HUD 的核心原则「标注而非装饰」在侧栏尺度仍成立：编号、计数、细线、LED 都指向真实内容。

## 代价

- 放弃 Claude Desktop 准绳：圆角、阴影、徽章式计数不再出现。
- 有运行中会话时面板每秒重绘一次（条带与相对时间前进）；每个项目首次选中发一次最多 1000 条的 `query`；每次刷新多一次 300 条的读数 `query`。
- curated 项目的热力图路径（`--project-id`）未验证：本机 library 没有 curated 项目。
- 无 DISPLAY 声音，标题只靠字重区分。
- 浅色主题（Fog）未目视验证。
- `font-stretch` 之外，渲染器还有哪些属性不支持没有逐一摸清；新增规则要看 `tern.log` 的 `style sheet has errors`。

## 备选方案

- **完整 HUD 版式重做**（masthead、括号追踪框、读数区、定时器动效）：要改节点树与 Luau 定时器，工作量大；用户未选。
- **内嵌字体文件**：要先验证 `@font-face` 与 `plugin:` 协议能否加载；用户未选。
- **不改外观**：用户未选。

## 修订

2026-12-22：用户要求按 taste 技能重做样式，HUD 皮肤被替换。以代码为准：

- 决定 1 至 7 不再成立。调色板、直角、编号、大写等宽标签、装饰线和 dock 四角标记都已删除，改用 Tern 的主题变量。
- 决定 4 的 `var(--sans)` 从未对列表行生效：块没有声明 `font`，Tern 用终端字体画列表行和文本节点。现在块定义声明 `font = "sans"`。
- 决定 8、9 保留。图框去掉 `FIG.` 编号和 `SCAN`，格数按面板宽度减少。
- 「代价」里「浅色主题未目视验证」不再成立：深色和浅色都在隔离的 Tern 1.0.1 窗口里看过。原浅色主题的次要文字对比度只有 3.47:1。

2026-12-23：动效改用 Tern 自己的动画，取代决定 9 的大部分定时器：

- 读数滚动改用 `-stencil-text-effect: numeric`，热力图改为整张画好后用 CSS 遮罩显现，80 ms 和 100 ms 的重绘都已删除。定时器只剩环面（166 ms）和有运行中会话时的每秒一次。
- 行、章节标题和标签底板用 `transition = "layout"` 与 `motionKey`。面板不记录「哪些行是新的」，Tern 自己比较前后两次的位置。
- 工作中的状态点改为呼吸，每 1.8 s 只画 12 帧。实测 4 个工作中的行：平滑循环 58.9 帧/秒，分级后 16.3 帧/秒，原来的闪烁 2.3 帧/秒。
- 索引图框在索引超过 0.8 s 后才出现。多数索引不到半秒，以前图框会闪一下，把列表推下再弹回。
- 按压、底板、显现和呼吸的做法取自 oil-ui 的 oil-motion-effect（MIT，© 2026 oil-oil），声明在 `styles.css`。
- 「ASCII 动画」开关现在只管图框，读数一直显示，也不再受它影响。
