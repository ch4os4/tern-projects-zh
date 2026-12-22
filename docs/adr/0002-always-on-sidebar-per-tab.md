# ADR 0002：每个 tab 常驻侧栏，懒创建

日期：2026-11-06
状态：已接受

## 背景

上游的侧栏由快捷键打开，关掉就消失。目标是 Claude Desktop 那种「每个 tab 左边永远有一条栏」。

Tern 的布局事实（来源：`reference/api-window.md`、`reference/events.md`，以及在 0.9.12 上跑通的原型）：
- pane 属于 tab。关闭 tab 会连带关闭它的 pane，并先发 `tab_closed` 再发各 `pane_closed`。
- `cx:new_block(kind, args, how, {target, dir, ratio, focus})` 可以对非聚焦 tab 的 pane 调用，`focus = false` 不抢焦点。
- `tab_created` 的 payload 只有 `{tab}`，不含 cwd；cwd 要从 `cx.session:tabs()` 取。
- `focus` 事件在活动 tab 的聚焦 pane 变化时触发，按 pane 去重。
- 从 daemon 恢复的 tab 不发 `tab_created`，只有 `window_start` 能看到它们。
- 没有「折叠成图标条」的 API。

## 决定

1. 侧栏按 tab 常驻，每个 tab 一个 pane。
2. **懒创建**：只在 tab 成为活动 tab 时创建，不在 `window_start` 批量建。
3. 创建时 `focus = false`，用户当前焦点不动。
4. 用户手动关掉后，本窗口内不再为该 tab 自动创建；快捷键可再打开。

## 理由

用户只能看到活动 tab。非活动 tab 有没有 panes 不可见，批量建会增加启动时的布局抖动与代码量。

`focus = false` 是关键：否则每次切 tab 都会把焦点从会话抢到侧栏。

## 代价

- 每个 tab 多一个 block 实例，宿主内存随 tab 数线性增长。
- 与 Tern 自带的 Files pane 并列时，左边会有两条竖栏。
- 用户手动关闭的意图要额外记录，`focus` 每次都要查这个标记。

## 备选方案

- **批量创建**：启动时给所有 tab 建 pane。布局稳定，但 N 次 split 有可见抖动。
- **折叠成图标条**：Tern 没有这个 API。`park` 会把 pane 收进 deck，不是图标条。
- **单一面板跟随活动 tab**：省内存，但切换 tab 时内容要重算，且 pane 不属于 tab，无法与 tab 的布局一起保存。

## 修订

当前代码与原决定有两处不同，以代码为准：

- 决定 2：`window_start` 为所有 tab 建侧栏，不只建活动 tab（见 `window.luau` 的 `window_start` 处理函数）。
- 决定 4：侧栏不能被手动关掉，关闭后自动重建（见 `window.luau` 的 `pane_closed` 处理函数）。任何 pane 关闭后 120 ms，窗口重查所有 tab，为缺侧栏的 tab 重建。没有 `dismissed` 标记，「代价」第 3 条不再成立。
