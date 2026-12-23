#!/usr/bin/env python3
"""Exercise the Projects subagent folding: rows hide behind their spawning session until expanded."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", default="luau")
    args = parser.parse_args()
    runtime = shutil.which(args.runtime) or (args.runtime if Path(args.runtime).exists() else None)
    if runtime is None:
        parser.error(f"Luau runtime not found: {args.runtime}")
    root = Path(__file__).resolve().parent.parent
    fixture = r'''
local assertions = 0
local function check(value, message)
    assert(value, message)
    assertions += 1
end
local function node(kind, props, children)
    return {kind = kind, props = props or {}, children = children or {}}
end
local kv = {}
tern = {
    ui = {node = node, el = node, col = function(children) return node("col", nil, children) end, span = function(text, class) return node("span", {text = text, class = class}) end},
    json = {array = function(value) return value end, null = false, decode = function(value) return value end},
    fs = {exists = function() return true end, write = function() end},
    pane = {list = function() return {{pane = 1}} end},
    plugin = {data = "/tmp/subagents-test/plugin"},
    runtime = {os = "linux"},
    getenv = function() return nil end,
    now = function() return 1 end,
    timer = function(_, _) return {cancel = function() end} end,
    kv = {get = function(key) return kv[key] end, set = function(key, value) kv[key] = value end},
}
-- Backend order splices each child right after its parent; c2 spawns gc1 one level deeper,
-- and x1 is an orphan whose parent never made it into this card.
local chats = {
    {uid = "omp:m1", id = "m1", agent = "omp", title = "Main one", cwd = "/tmp/proj", updated_ms = 100},
    {uid = "omp:c1", id = "c1", agent = "omp", title = "Child one", cwd = "/tmp/proj", updated_ms = 90, parent = "m1"},
    {uid = "omp:gc1", id = "gc1", agent = "omp", title = "Grandchild", cwd = "/tmp/proj", updated_ms = 80, parent = "c1"},
    {uid = "omp:c2", id = "c2", agent = "omp", title = "Child two", cwd = "/tmp/proj", updated_ms = 70, parent = "m1"},
    {uid = "omp:m2", id = "m2", agent = "omp", title = "Main two", cwd = "/tmp/proj", updated_ms = 60},
    {uid = "omp:x1", id = "x1", agent = "omp", title = "Orphan", cwd = "/tmp/proj", updated_ms = 50, parent = "missing"},
}
local projects = {{id = 1, name = "P", folders = {"/tmp/proj"}, sessions = chats, count = 3}}
local calls, pending = {}, {}
local modules = {picker = {}, updates = {get = function() return {} end, subscribe = function() return function() end end}}
modules.cli = {
    status = function() return nil end,
    run = function(_, _, cb) if cb then cb({}) end end,
    request = function(payload, cb) table.insert(calls, payload); table.insert(pending, {payload = payload, cb = cb}) end,
}
local function require(path)
    local name = string.match(path, "([^/]+)$")
    return assert(modules[name], "unknown fixture dependency: " .. path)
end
__MODULES__
local panel = modules.panel
local function flush()
    local count = 0
    while #pending > 0 do
        count += 1
        assert(count < 200, "unexpected request loop")
        local job = table.remove(pending, 1)
        if job.payload.op == "snapshot" then
            -- Mine and discovered need distinct tables: the panel tags `_kind` in
            -- place on each project, and a shared table would leak the tag across.
            local copy = {}
            for _, p in projects do
                local one = table.clone(p)
                one.sessions = {}
                for _, chat in p.sessions do table.insert(one.sessions, table.clone(chat)) end
                table.insert(copy, one)
            end
            if job.payload.view == "mine" then job.cb({projects = copy, settings = {}, pinned = {}, recent = {}}, nil)
            else job.cb({projects = {}, settings = {}, pinned = {}, recent = {}}, nil) end
        else
            job.cb({}, nil)
        end
    end
end
local cx = {pane = 1, render = function() end, frame = function() end, toast = function() end, open = function() end, copy = function() end}
local function action(s, act, value)
    panel.event(s, {ev = "action", act = act, value = value}, cx)
end
local function key(s, name)
    panel.key(s, {name = name}, cx)
end
local function walk(n, out)
    if type(n) ~= "table" then return end
    if n.kind == "item" then table.insert(out, n) end
    for _, ch in n.children or {} do walk(ch, out) end
end
local function items(s)
    local out = {}
    walk(panel.view(s, cx).main, out)
    return out
end
local function find(items, key)
    for _, it in items do if it.props.key == key then return it end end
end
local function row(s, key) return s.rows[key] end

local s = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(row(s, "project:1") ~= nil, "the project row renders")
-- Subagent rows stay hidden behind their spawning session until it is expanded.
s.more["project:1"] = true -- widen the 5-root window so every fixture session is in view
key(s, "enter") -- expand the project a new panel selects for its folder
check(row(s, "project:1:omp:m1") ~= nil, "top-level sessions render inside the expanded project")
check(row(s, "project:1:omp:m1").subs == 2, "the parent counts its direct children")
check(row(s, "project:1:omp:c1") == nil, "children stay folded behind their parent")
check(row(s, "project:1:omp:gc1") == nil, "grandchildren stay folded with them")
check(row(s, "project:1:omp:m2") ~= nil, "sessions without children render as plain rows")
check(row(s, "project:1:omp:m2").subs == nil, "plain rows carry no child count")
-- Orphans whose parent is missing from the card stay inline, ungrouped.
check(row(s, "project:1:omp:x1") ~= nil, "orphaned subagents stay visible as plain rows")
check(row(s, "project:1:omp:x1").depth == 0, "orphan rows do not indent")
local it = find(items(s), "project:1:omp:m1")
check(it ~= nil and it.props.role == "tern-projects.in-chat-parent", "a folded parent in a project carries the nested parent role")
check(it.props.actions ~= nil and it.props.actions.menu ~= nil, "parent rows retain native selection and menu actions")
local subs_entry = nil
for _, e in it.props.actions.menu do if type(e) == "table" and e.id == "toggle-subs" then subs_entry = e end end
check(subs_entry ~= nil and subs_entry.label == "展开/收起子代理", "the parent's right-click menu offers expansion, labelled in Chinese")
local last = it.props.actions.menu[#it.props.actions.menu]
check(type(last) == "table" and last.id == "copy" and last.label == "复制", "Tern's Copy row is named in Chinese")
local subs_label = nil
for _, sp in (type(it.props.value) == "table" and it.props.value or {}) do if type(sp) == "table" and type(sp.props and sp.props.text) == "string" and string.find(sp.props.text, "^子代理 ") then subs_label = sp.props.text end end
check(subs_label == "子代理 2\u{2003}", "the parent row labels its subagent count")
-- Expanding reveals the children nested under their parent, deepest last.
action(s, "subtoggle", "project%3A1%3Aomp%3Am1")
check(row(s, "project:1:omp:c1") ~= nil and row(s, "project:1:omp:c2") ~= nil, "expanding reveals both children")
check(row(s, "project:1:omp:c1").depth == 1 and row(s, "project:1:omp:c1").parent == "project:1", "children keep the project container parent")
check(row(s, "project:1:omp:c1").tree_parent == "project:1:omp:m1", "children keep a separate tree parent")
check(row(s, "project:1:omp:gc1") == nil, "grandchildren need their own parent expanded")
check(row(s, "project:1:omp:c1").subs == 1, "a child that spawned again counts its own children")
-- Order: children follow their parent before the next top-level session.
local order = table.concat(s.order, ",")
check(string.find(order, "project:1:omp:m1,project:1:omp:c1") ~= nil or string.find(order, "m1,project:1:omp:c1") ~= nil, "children render right after their parent")
check(string.find(order, "omp:c2,project:1:omp:m2") ~= nil, "the next top-level session follows the whole group")
-- Nested expansion reveals the grandchild one level deeper.
action(s, "subtoggle", "project%3A1%3Aomp%3Ac1")
check(row(s, "project:1:omp:gc1") ~= nil, "expanding the child reveals the grandchild")
check(row(s, "project:1:omp:gc1").depth == 2 and row(s, "project:1:omp:gc1").tail == true, "the grandchild nests deeper and closes its group")
local gc = find(items(s), "project:1:omp:gc1")
check(gc ~= nil and gc.props.label == "  └─ Grandchild", "the grandchild label indents for its depth")
check(gc ~= nil and gc.props.icon == "tree" and gc.props.tone == nil, "subagent rows use the neutral tree icon")
local c1 = find(items(s), "project:1:omp:c1")
check(c1 ~= nil and c1.props.role == "tern-projects.in-child", "child rows in a project keep the nested child role")
check(c1.props.label == "├─ Child one", "a continuing child uses the branch glyph")
-- Arrow keys mirror the disclosure: right opens, left folds.
s.sel = "project:1:omp:m1"
key(s, "right")
check(s.expanded["subs:omp:m1"] == true, "right opens a folded parent")
key(s, "left")
check(s.expanded["subs:omp:m1"] == nil, "left folds an open parent")
check(row(s, "project:1:omp:c1") == nil, "folding hides the children again")
-- Left on a visible child jumps the selection to its parent row.
action(s, "subtoggle", "project%3A1%3Aomp%3Am1")
s.sel = "project:1:omp:c2"
key(s, "left")
check(s.sel == "project:1:omp:m1", "left on a child selects its parent row")
local saved = panel.save(s)
local found = false
for _, k in saved.expanded do if k == "subs:omp:m1" then found = true end end
check(found, "subagent expansion survives in the saved state")
check(type(kv["tpzh-expanded-folders"]) == "table" and kv["tpzh-expanded-folders"]["subs:omp:m1"] == true, "subagent expansion persists in shared KV")
local reopened = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(row(reopened, "project:1:omp:c1") ~= nil, "a reopened panel restores expanded subagent rows")
print("Subagent folding: " .. tostring(assertions) .. " assertions passed (no model or network)")
'''
    names = ("textfield", "fmt", "input", "ui", "project-editor", "picker", "ascii", "resume", "workspaces", "panel")
    modules = []
    for name in names:
        path = root / ("blocks/panel.luau" if name == "panel" else f"lib/{name}.luau")
        source = path.read_text(encoding="utf-8")
        modules.append(f'modules["{name}"] = (function()\n{source}\nend)()')
    fixture = fixture.replace("__MODULES__", "\n".join(modules))
    with tempfile.TemporaryDirectory(prefix="subagents-") as directory:
        file = Path(directory) / "subagents.luau"
        file.write_text(fixture, encoding="utf-8")
        return subprocess.run([runtime, str(file)], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
