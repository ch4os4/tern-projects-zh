# ADR 0001：独立中文 fork，换插件 id 与路由 scheme

日期：2026-11-06
状态：已接受

## 背景

上游 `thegeneralist01/tern-projects` 已有正式发布版，id 为 `tern-projects`。本项目要在它的基础上做常驻侧栏与全中文界面。用户同时装了上游版。

Tern 的插件隔离规则：
- `tern.plugin.data` 与 `tern.kv` 按插件 id 隔离（`<state>/plugin-data/<id>`）。
- `tern.route.link` **不**按插件隔离。所有插件都收到每个链接，按插件 id 字典序执行，直到某个 handler 返回决定。

## 决定

1. 插件 id 用 `tern-projects-zh`，显示名用 `项目`。
2. 路由 scheme 用 `tern-projects-zh://`。
3. UI role 前缀改为 `tern-projects-zh.*`。
4. 与上游并存，不要求用户卸载上游。

## 理由

若沿用 id，两个插件会争同一个数据目录。若沿用 scheme，`tern-projects` 的字典序在前，上游 handler 会先消费链接，中文版永远收不到。换 scheme 是唯一无冲突的做法。

## 代价

- 换 id 后数据目录变化，`index.sqlite`（126MB）不继承，首次要全量重建。
- 与上游的 diff 变大，后续合并上游提交成本上升。
- 上游已有的用户需要重装。

## 备选方案

- **沿用 id，要求卸载上游**：省一次重建索引，但两个仓库长期撞名，且用户无法对照两个版本。
- **保留 `tern-projects://`，靠 handler 内部判断**：上游 handler 先跑并返回 `handled`，中文版没有机会拒绝，不可行。
