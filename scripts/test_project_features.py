#!/usr/bin/env python3
"""Exercise the panel's chat summary, usage, restore and fork."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

PANEL = r'''
local assertions = 0
local function check(value, message)
    assert(value, message)
    assertions += 1
end
local function node(kind, props, children)
    return {kind = kind, props = props or {}, children = children or {}}
end
local nullish = {}
local kv = {["tpzh-expanded-folders"] = {["project:1"] = true}}
local opened = {}
local pane_list = {{pane = 1}}
tern = {
    ui = {node = node, el = node, col = function(children) return node("col", nil, children) end, span = function(text, class) return node("span", {text = text, class = class}) end},
    json = {array = function(value) return value end, null = nullish, decode = function(value) return value end},
    fs = {exists = function() return true end, write = function() end},
    pane = {list = function() return pane_list end},
    plugin = {data = "/tmp/project-features/plugin"},
    runtime = {os = "linux"},
    getenv = function() return nil end,
    now = function() return 1 end,
    timer = function(_, _) return {cancel = function() end} end,
    kv = {get = function(key) return kv[key] end, set = function(key, value) kv[key] = value end},
}
local function session(uid, id, agent, title, extra)
    local chat = {uid = uid, id = id, agent = agent, title = title, cwd = "/tmp/proj", updated_ms = 100, messages = 1}
    for k, v in extra or {} do chat[k] = v end
    return chat
end
local chats = {
    session("omp:done1", "done1", "omp", "有摘要", {
        updated_ms = 400, messages = 4, tokens = 1240000, cost = 3.4,
        recap = "上次做到这里", last_assistant = "不该显示的最后回复", interrupted = false,
        resume = {command = "omp --resume '/tmp/omp/done1.jsonl'", restore_command = "omp --restore '/tmp/omp/done1.jsonl'", fork_command = "omp --fork '/tmp/omp/done1.jsonl'"},
    }),
    session("omp:cut1", "cut1", "omp", "中断的", {
        updated_ms = 300, messages = 2, tokens = 0, cost = 0, interrupted = true,
        last_assistant = "未完成的一轮",
        resume = {command = "omp --resume '/tmp/omp/cut1.jsonl'", restore_command = "omp --restore '/tmp/omp/cut1.jsonl'", fork_command = "omp --fork '/tmp/omp/cut1.jsonl'"},
    }),
    session("omp:plain1", "plain1", "omp", "完成的", {
        updated_ms = 250, messages = 2, tokens = 900, cost = 0.004, interrupted = false,
        last_assistant = "完成了",
        resume = {command = "omp --resume '/tmp/omp/plain1.jsonl'", restore_command = "omp --restore '/tmp/omp/plain1.jsonl'", fork_command = "omp --fork '/tmp/omp/plain1.jsonl'"},
    }),
    session("omp:live1", "live1", "omp", "运行中的", {
        updated_ms = 200, messages = 1, tokens = 500, cost = 0.01, interrupted = true,
        last_assistant = "还在跑",
        resume = {command = "omp --resume '/tmp/omp/live1.jsonl'", restore_command = "omp --restore '/tmp/omp/live1.jsonl'", fork_command = "omp --fork '/tmp/omp/live1.jsonl'"},
    }),
    session("claude:c1", "c1", "claude", "Claude 会话", {
        updated_ms = 150, messages = 1, tokens = 0, cost = 0, interrupted = false,
        last_assistant = "Claude 回复",
        resume = {command = "claude --resume c1", restore_command = nullish, fork_command = nullish},
    }),
}
local projects = {{
    id = 1, name = "P", folders = {"/tmp/proj"}, count = #chats, updated_ms = 400,
    usage = {tokens = 340000, cost = 1.25},
    sessions = chats,
}}
local pending = {}
local requests = {}
local settings = {}
local discovered = {}
local discovered_hidden = 0
local folder_entries = {}
local fail_relocate = nil
local junk_replies = {}
local fail_junk_delete = nil
local index_runs = {}
local toasts = {}
local launch_error = nil
local git_repos = {}
local defer_git = false
local deferred = {}
local prs_answer = nil
local prs_error = nil
local defer_prs = false
local deferred_prs = {}
local modules = {picker = {}}
modules.cli = {
    status = function() return nil end,
    run = function(args, _, cb) table.insert(index_runs, args); if cb then cb({}) end end,
    request = function(payload, cb) table.insert(pending, {payload = payload, cb = cb}); table.insert(requests, payload) end,
}
local function require(path) return assert(modules[string.match(path, "([^/]+)$")], path) end
__MODULES__
local panel = modules.panel
local fmt = modules.fmt
local function flush()
    while #pending > 0 do
        local job = table.remove(pending, 1)
        if job.payload.op == "relocate" and fail_relocate then
            local message = fail_relocate
            fail_relocate = nil
            job.cb(nil, message)
        elseif defer_git and job.payload.op == "git-status" then
            table.insert(deferred, job)
        elseif job.payload.op == "snapshot" and job.payload.view == "discovered" then
            job.cb({projects = discovered, settings = settings, pinned = {}, recent = {}, hidden = discovered_hidden}, nil)
        elseif job.payload.op == "snapshot" and job.payload.view == "mine" then
            local copy = {}
            for _, chat in chats do table.insert(copy, table.clone(chat)) end
            local snapshot = {}
            for _, p in projects do p.sessions = copy; table.insert(snapshot, p) end
            job.cb({projects = snapshot, settings = settings, pinned = {}, recent = {}}, nil)
        elseif job.payload.op == "folders" then
            local path = job.payload.path or "/tmp/proj"
            local entries = folder_entries[path] or {}
            job.cb({path = path, entries = entries, total = #entries}, nil)
        elseif job.payload.op == "junk-check" then
            job.cb(junk_replies[job.payload.root] or {}, nil)
        elseif job.payload.op == "junk-delete" then
            if fail_junk_delete then
                local message = fail_junk_delete
                fail_junk_delete = nil
                job.cb(nil, message)
            else
                job.cb({ok = true}, nil)
            end
        elseif job.payload.op == "launch-plan" then
            job.cb({cwd = job.payload.cwd or "/tmp/proj", command = job.payload.harness .. " --fixture", warnings = {}}, launch_error)
        elseif job.payload.op == "harnesses" then
            job.cb({harnesses = {{id = "codex", label = "Codex", installed = true, multi_root = true, path = "/bin/codex"}, {id = "omp", label = "OMP", installed = false, reason = "OMP CLI was not found"}}}, nil)
        elseif job.payload.op == "git-status" then
            local repos = {}
            for _, root in job.payload.roots or {} do
                if git_repos[root] then repos[root] = git_repos[root] end
            end
            job.cb({repos = repos}, nil)
        elseif defer_prs and job.payload.op == "prs" then
            table.insert(deferred_prs, job)
        elseif job.payload.op == "prs" then
            if prs_error then
                local message = prs_error
                prs_error = nil
                job.cb(nil, message)
            else
                local answer = if type(prs_answer) == "function" then prs_answer(job.payload) else prs_answer
                job.cb(answer or {gh = nullish, message = nullish, repos = {}}, nil)
            end
        else
            job.cb({}, nil)
        end
    end
end
local cx = {pane = 1, render = function() end, frame = function() end, toast = function(_, level, text, sub) table.insert(toasts, {level = level, text = text, sub = sub}) end, open = function(_, url) table.insert(opened, url) end, copy = function() end}
local function walk(n, out)
    if type(n) ~= "table" then return end
    table.insert(out, n)
    for _, ch in n.children or {} do walk(ch, out) end
end
local function nodes(s)
    local out = {}
    walk(panel.view(s, cx).main, out)
    return out
end
local function item(s, key) for _, n in nodes(s) do if n.kind == "item" and n.props.key == key then return n.props end end end
local function dock_nodes(s)
    local out = {}
    local view = panel.view(s, cx).dock
    if view then walk(view, out) end
    return out
end
local function dock_node(s, role)
    for _, n in dock_nodes(s) do if n.props.role == role then return n end end
end
local function dock_buttons(s)
    local out = {}
    for _, n in dock_nodes(s) do
        if n.kind == "button" then
            local label = ""
            local function find_label(x)
                if type(x) ~= "table" then return end
                if x.props and x.props.class == "tp-btn-t" then label = x.props.text or "" end
                for _, ch in x.children or {} do find_label(ch) end
            end
            find_label(n)
            table.insert(out, {label = label, node = n})
        end
    end
    return out
end
local function dock_button(s, label)
    for _, b in dock_buttons(s) do if b.label == label then return b end end
end
local function menu_entries_of(s, key)
    local props = item(s, key)
    if not props or not props.actions or type(props.actions.menu) ~= "table" then return {} end
    return props.actions.menu
end
local function menu_entry(s, key, id)
    for _, entry in menu_entries_of(s, key) do
        if type(entry) == "table" and entry.id == id then return entry end
    end
end
local function menu_has(s, key, id) return menu_entry(s, key, id) ~= nil end
local function menu_index(s, key, id)
    local i = 0
    for _, entry in menu_entries_of(s, key) do
        i += 1
        if type(entry) == "table" and entry.id == id then return i end
    end
end
local function fire(s, act, value)
    panel.event(s, {ev = "action", act = act, value = value}, cx)
end
local function key_of(uid) return "project:1:" .. uid end
local function layer_nodes(s)
    local out = {}
    local layer = panel.view(s, cx).layer
    if layer then walk(layer, out) end
    return out
end
local function has_text(list, text)
    for _, n in list do
        if n.props and n.props.text == text then return true end
    end
    return false
end
local function layer_click(s, click)
    for _, n in layer_nodes(s) do
        if n.props and n.props.actions and n.props.actions.click == click then return n.props end
    end
end
local function last_request(op)
    for i = #requests, 1, -1 do if requests[i].op == op then return requests[i] end end
end

local s = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()

-- fmt.usage rounding and cost threshold.
check(fmt.usage(0, 100) == "", "no usage text for zero tokens")
check(fmt.usage(900, 0) == "900 token", "small token counts are plain numbers")
check(fmt.usage(1000, 0.004) == "1K token", "thousands are whole K and cheap runs omit cost")
check(fmt.usage(340000, 1.25) == "340K token · 约 $1.25", "hundreds of thousands use K with the estimated cost")
check(fmt.usage(999499, 0) == "999K token", "just below the million mark stays K")
check(fmt.usage(999500, 0) == "1.0M token", "from 999,500 tokens up uses M with one decimal")
check(fmt.usage(1240000, 3.4) == "1.2M token · 约 $3.40", "millions use one decimal and cost two")

-- dock: recap wins over last_assistant; without recap the last reply shows.
s.sel = key_of("omp:done1")
local recaps = {}
for _, n in dock_nodes(s) do if n.props.role == "tern-projects.dock-recap" then table.insert(recaps, n) end end
check(#recaps == 1 and recaps[1].props.text == "上次做到这里", "a chat with a recap shows it in the dock")
check(recaps[1].props.lines == 3, "the recap allows three lines")
local previews = {}
for _, n in dock_nodes(s) do if n.props.role == "tern-projects.dock-preview" then table.insert(previews, n) end end
check(#previews == 0, "the recap replaces the last reply")
for _, n in dock_nodes(s) do check(n.props.text ~= "不该显示的最后回复", "the last reply is not shown beside a recap") end
s.sel = key_of("omp:cut1")
local last = nil
for _, n in dock_nodes(s) do if n.props.role == "tern-projects.dock-preview" then last = n end end
check(last ~= nil and last.props.text == "未完成的一轮" and last.props.lines == 2, "without a recap the dock shows the last reply")

-- usage on the chat and project meta lines, with the estimate tooltip.
s.sel = key_of("omp:done1")
local meta = dock_node(s, "tern-projects.dock-meta")
check(meta ~= nil and string.find(meta.props.text, fmt.usage(1240000, 3.4), 1, true) ~= nil, "a chat's dock meta carries its usage")
check(meta.props.title == "OMP · " .. meta.props.text .. "\n按标价估算，不是账单", "a narrow chat meta leaves the tool to its tooltip, with the estimate note")
s.sel = key_of("omp:cut1")
meta = dock_node(s, "tern-projects.dock-meta")
check(meta ~= nil and string.find(meta.props.text, "token", 1, true) == nil, "a chat without tokens shows no usage")
check(meta.props.title == "OMP · " .. meta.props.text, "a chat meta without usage names its full text in the tooltip")
local was_cols = s.cols
s.cols = 60
meta = dock_node(s, "tern-projects.dock-meta")
check(string.sub(meta.props.text, 1, #"OMP · ") == "OMP · " and meta.props.title == meta.props.text, "a wide chat meta names the tool")
s.cols = was_cols
s.sel = "project:1"
meta = dock_node(s, "tern-projects.dock-meta")
check(meta ~= nil and string.find(meta.props.text, fmt.usage(340000, 1.25), 1, true) ~= nil, "a project's dock shows its summed usage")
check(meta.props.title == meta.props.text .. "\n按标价估算，不是账单", "the project meta tooltip repeats its full text and the estimate note")

-- dock restore button: after 恢复, secondary, only on an interrupted chat that is not live.
s.sel = key_of("omp:cut1")
local labels = {}
for _, b in dock_buttons(s) do table.insert(labels, b.label) end
local restore_at = table.find(labels, "恢复")
local rerun_at = table.find(labels, "续跑")
check(restore_at ~= nil and rerun_at ~= nil and rerun_at == restore_at + 1, "续跑 follows 恢复 on an interrupted dock")
local rerun = dock_button(s, "续跑")
check(rerun ~= nil and rerun.node.props.actions and rerun.node.props.actions.click == "restore-run", "续跑 runs restore-run")
check(not string.find(rerun.node.props.class, "primary", 1, true), "续跑 is a secondary button")
s.sel = key_of("omp:plain1")
check(dock_button(s, "续跑") == nil, "a finished chat has no 续跑 button")

-- row tooltips name the interruption.
check(string.find(item(s, key_of("omp:cut1")).title, "上一轮中断", 1, true) ~= nil, "an interrupted row tooltip says 上一轮中断")
check(string.find(item(s, key_of("omp:plain1")).title, "上一轮中断", 1, true) == nil, "a finished row tooltip does not")

-- menus: interrupted OMP offers restore-run + fork; finished offers fork only; Claude neither.
check(menu_has(s, key_of("omp:cut1"), "restore-run") and menu_has(s, key_of("omp:cut1"), "fork"), "an interrupted OMP chat offers restore-run and fork")
check(menu_has(s, key_of("omp:plain1"), "fork") and not menu_has(s, key_of("omp:plain1"), "restore-run"), "a finished OMP chat offers fork only")
check(not menu_has(s, key_of("claude:c1"), "restore-run") and not menu_has(s, key_of("claude:c1"), "fork"), "a Claude chat offers neither")
local rr = menu_entry(s, key_of("omp:cut1"), "restore-run")
check(rr.label == "续跑" and rr.icon == "play", "restore-run carries the Chinese label and play icon")
local fk = menu_entry(s, key_of("omp:cut1"), "fork")
check(fk.label == "分叉会话" and fk.icon == "branch", "fork carries the Chinese label and branch icon")
check(menu_index(s, key_of("omp:cut1"), "preview") == 2, "preview keeps its menu position after resume")

-- a live interrupted chat offers fork but not restore-run.
fire(s, "live-state", {{key = "omp-live1", state = "working"}})
check(not menu_has(s, key_of("omp:live1"), "restore-run"), "a live interrupted chat does not offer restore-run")
check(menu_has(s, key_of("omp:live1"), "fork"), "a live interrupted chat still offers fork")
s.sel = key_of("omp:live1")
check(dock_button(s, "续跑") == nil, "a live interrupted chat shows no 续跑 button")

-- restore-run and fork open resume links.
local function parse_link(url)
    local cmd = modules.fmt.unpct(string.match(url, "cmd=([^&]*)") or "")
    local id = string.match(url, "[&?]id=([^&]*)")
    return cmd, if id then modules.fmt.unpct(id) else nil
end
opened = {}
fire(s, "restore-run", fmt.pct(key_of("omp:cut1")))
check(#opened == 1, "choosing restore-run from the row menu opens one link")
local url = opened[1]
check(string.find(url, "tern-projects-zh://resume?", 1, true) == 1, "restore-run uses the resume route")
local cmd, id = parse_link(url)
check(cmd == "omp --restore '/tmp/omp/cut1.jsonl'", "restore-run opens with the restore command")
check(string.find(url, "id=", 1, true) ~= nil and id == "cut1", "restore-run keeps the chat id")
opened = {}
s.sel = key_of("omp:cut1")
fire(s, "restore-run")
check(#opened == 1 and parse_link(opened[1]) == "omp --restore '/tmp/omp/cut1.jsonl'", "the dock button restores the selected chat")
check(string.find(opened[1], "id=", 1, true) ~= nil, "the dock restore keeps the chat id")

opened = {}
fire(s, "fork", fmt.pct(key_of("omp:cut1")))
check(#opened == 1, "choosing fork opens one link")
url = opened[1]
check(string.find(url, "tern-projects-zh://resume?", 1, true) == 1, "fork uses the resume route")
cmd, id = parse_link(url)
check(cmd == "omp --fork '/tmp/omp/cut1.jsonl'", "fork opens with the fork command")
check(string.find(url, "id=", 1, true) == nil and id == nil, "fork leaves the chat id out")

opened = {}
fire(s, "fork", fmt.pct(key_of("omp:live1")))
check(#opened == 1 and parse_link(opened[1]) == "omp --fork '/tmp/omp/live1.jsonl'", "a live chat can be forked")
check(string.find(opened[1], "id=", 1, true) == nil, "forking a live chat leaves the id out")

-- Row menu: rename on every chat; ask on a live OMP chat; interrupt on a working chat.
for _, uid in {"omp:done1", "omp:cut1", "omp:plain1", "omp:live1", "claude:c1"} do
    check(menu_has(s, key_of(uid), "rename"), "every chat offers rename: " .. uid)
end
local rename_entry = menu_entry(s, key_of("omp:done1"), "rename")
check(rename_entry.label == "重命名…" and rename_entry.icon == "pen", "rename carries the Chinese label and pen icon")
check(menu_has(s, key_of("omp:live1"), "ask"), "a live OMP chat offers ask")
check(not menu_has(s, key_of("omp:done1"), "ask"), "a chat with no live pane offers no ask")
check(not menu_has(s, key_of("claude:c1"), "ask"), "a Claude chat offers no ask")
check(menu_has(s, key_of("omp:live1"), "interrupt"), "a working chat offers interrupt")
check(not menu_has(s, key_of("omp:done1"), "interrupt"), "a chat with no live pane offers no interrupt")
fire(s, "live-state", {
    {key = "omp-live1", state = "working"},
    {key = "omp-done1", state = "waiting_input"},
    {key = "omp-plain1", state = "idle"},
    {key = "claude-c1", state = "working"},
})
check(menu_has(s, key_of("omp:done1"), "ask") and menu_has(s, key_of("omp:plain1"), "ask"), "a live idle or waiting OMP chat still offers ask")
check(not menu_has(s, key_of("claude:c1"), "ask"), "a live Claude chat offers no ask")
check(not menu_has(s, key_of("omp:done1"), "interrupt"), "a waiting chat offers no interrupt")
check(not menu_has(s, key_of("omp:plain1"), "interrupt"), "an idle chat offers no interrupt")
check(menu_has(s, key_of("claude:c1"), "interrupt"), "a working Claude chat offers interrupt")
local ask_entry = menu_entry(s, key_of("omp:done1"), "ask")
check(ask_entry.label == "追问…" and ask_entry.icon == "message", "ask carries the Chinese label and message icon")
local interrupt_entry = menu_entry(s, key_of("claude:c1"), "interrupt")
check(interrupt_entry.label == "中断" and interrupt_entry.icon == "stop", "interrupt carries the Chinese label and stop icon")
check(menu_index(s, key_of("omp:done1"), "preview") == 2, "preview keeps its second menu slot")
s.rows[key_of("omp:done1")].subs = 1
check(menu_index(s, key_of("omp:done1"), "toggle-subs") == 4, "toggle-subs keeps its fourth menu slot")
s.rows[key_of("omp:done1")].subs = nil

-- Choosing rename opens the prompt link with the chat's uid and current title.
opened = {}
fire(s, "rename", fmt.pct(key_of("omp:done1")))
check(#opened == 1, "choosing rename opens one prompt link")
local prompt_url = opened[1]
check(string.find(prompt_url, "tern-projects-zh://prompt?", 1, true) == 1, "rename uses the prompt route")
check(string.find(prompt_url, "kind=rename", 1, true) ~= nil, "rename names its kind")
local rename_key = fmt.unpct(string.match(prompt_url, "[?&]key=([^&]*)") or "")
local rename_value = fmt.unpct(string.match(prompt_url, "[?&]value=([^&]*)") or "")
check(rename_key == "omp:done1" and rename_value == "有摘要", "rename link carries the chat uid and current title")
check(string.find(prompt_url, "key=" .. fmt.pct("omp:done1"), 1, true) ~= nil and string.find(prompt_url, "value=" .. fmt.pct("有摘要"), 1, true) ~= nil, "rename link values are percent-encoded")

-- Choosing ask or interrupt opens links with the chat's session id.
opened = {}
fire(s, "ask", fmt.pct(key_of("omp:live1")))
check(#opened == 1 and opened[1] == "tern-projects-zh://ask?id=live1", "choosing ask opens the ask link with the session id")
opened = {}
fire(s, "interrupt", fmt.pct(key_of("omp:live1")))
check(#opened == 1 and opened[1] == "tern-projects-zh://interrupt?id=live1", "choosing interrupt opens the interrupt link with the session id")

-- A rename answer updates the uid in its key, not the current selection.
s.sel = key_of("omp:cut1")
table.clear(requests)
fire(s, "prompt-answer", {kind = "rename", key = "omp:done1", text = "新标题"})
flush()
local update = nil
for _, req in requests do if req.op == "chat-update" then update = req end end
check(update ~= nil and update.uid == "omp:done1" and update.title == "新标题", "a rename answer sends chat-update for the uid it was opened for with the text")
table.clear(requests)
fire(s, "prompt-answer", {kind = "rename", key = "omp:done1", text = ""})
flush()
update = nil
for _, req in requests do if req.op == "chat-update" then update = req end end
check(update ~= nil and update.uid == "omp:done1" and update.title == "", "an empty rename answer sends an empty title")
table.clear(requests)
fire(s, "prompt-answer", {kind = "other", key = "omp:done1", text = "x"})
flush()
local stray = false
for _, req in requests do if req.op == "chat-update" then stray = true end end
check(not stray, "an answer for an unknown kind is ignored")

-- Project editor: default tool and model.
projects[1].default_harness = "omp"
projects[1].default_model = "gpt-5"
fire(s, "reload"); flush()
fire(s, "edit-project…", fmt.pct("project:1"))
check(s.editor ~= nil and s.editor.default_harness == "omp" and s.editor.default_model == "gpt-5", "opening the editor reads the project's stored tool and model")
check(type(s.editor.token) == "string" and s.editor.token ~= "", "a draft carries a token for the model prompt")
local token1 = s.editor.token
local omp_tile = layer_click(s, "editor=tool%3Domp")
check(omp_tile ~= nil and omp_tile.attrs["aria-checked"] == "true" and string.find(omp_tile.class, " on", 1, true) ~= nil, "the stored tool is the selected radio tile")
check(has_text(layer_nodes(s), "OMP"), "the tool label names the stored tool")
check(has_text(layer_nodes(s), "模型：gpt-5"), "the model button reads the stored model")

-- Left/right moves the single tool tab stop.
local omp_tab = omp_tile.attrs.tabindex
check(omp_tab == "0" and layer_click(s, "editor=tool%3Dglobal").attrs.tabindex == "-1", "only the chosen tool is in the tab order")
local controls = modules["project-editor"].controls(s.editor)
local tool_controls = 0
for _, id in controls do if string.sub(id, 1, 5) == "tool=" then tool_controls += 1 end end
check(tool_controls == 1 and table.find(controls, "tool=omp") ~= nil and table.find(controls, "model") ~= nil, "the tool row is one tab stop followed by the model button")
s.editor.focus = "tool=omp"
panel.key(s, {name = "right"}, cx)
check(s.editor.default_harness == "claude" and s.editor.focus == "tool=claude", "right moves the tool row to the next tool")
panel.key(s, {name = "left"}, cx)
check(s.editor.default_harness == "omp" and s.editor.focus == "tool=omp", "left moves the tool row back")

-- The model button opens the prompt link for the open draft with the current model.
opened = {}
fire(s, "editor", fmt.pct("model"))
check(#opened == 1 and string.find(opened[1], "tern-projects-zh://prompt?", 1, true) == 1, "the model button opens the prompt route")
check(string.find(opened[1], "kind=model", 1, true) ~= nil, "the model prompt names its kind")
local model_key = fmt.unpct(string.match(opened[1], "[?&]key=([^&]*)") or "")
local model_value = fmt.unpct(string.match(opened[1], "[?&]value=([^&]*)") or "")
check(model_key == token1 and model_value == "gpt-5", "the model prompt carries the draft token and current model")

-- A prompt answer for the open draft sets the model; a stale key is ignored.
fire(s, "prompt-answer", {kind = "model", key = token1, text = "opus-4"})
check(s.editor.default_model == "opus-4", "a model answer for the open draft sets its model")
check(has_text(layer_nodes(s), "模型：opus-4"), "the model button updates to the answered model")
fire(s, "prompt-answer", {kind = "model", key = "stale-token", text = "wrong-model"})
check(s.editor.default_model == "opus-4", "a model answer with an old key changes nothing")
fire(s, "prompt-answer", {kind = "model", key = token1, text = ""})
check(s.editor.default_model == nil and has_text(layer_nodes(s), "模型：工具默认"), "an empty model answer falls back to 工具默认")
fire(s, "prompt-answer", {kind = "model", key = token1, text = "opus-4"})

-- Picking another tool and saving sends both project defaults.
fire(s, "editor", fmt.pct("tool=claude"))
check(s.editor.default_harness == "claude" and s.editor.default_model == nil, "another tool does not inherit the model")
fire(s, "editor", fmt.pct("tool=omp"))
check(s.editor.default_model == "opus-4", "going back to a tool brings its model back")
fire(s, "editor", fmt.pct("tool=claude"))
fire(s, "prompt-answer", {kind = "model", key = token1, text = "sonnet"})
table.clear(requests)
fire(s, "editor", fmt.pct("save")); flush()
local saved = last_request("project-save")
check(saved ~= nil and saved.default_harness == "claude" and saved.default_model == "sonnet", "saving sends the picked tool and model")
check(saved.id == 1 and saved.name == "P", "saving keeps the project identity")
check(s.editor == nil, "saving closes the editor")

-- A new draft starts at 跟随全局 and has no model button.
fire(s, "create"); flush()
check(s.editor ~= nil and s.editor.id == nil and s.editor.default_harness == nil and s.editor.default_model == nil, "a new project draft starts at 跟随全局")
local global_tile = layer_click(s, "editor=tool%3Dglobal")
check(global_tile ~= nil and global_tile.attrs["aria-checked"] == "true", "跟随全局 is the selected tool on a new draft")
check(layer_click(s, "editor=model") == nil, "no model button shows while 跟随全局 is selected")
fire(s, "editor", fmt.pct("cancel"))

-- Choosing 跟随全局 clears the model and saving sends null for both.
fire(s, "edit-project…", fmt.pct("project:1"))
local token2 = s.editor.token
check(token2 ~= token1, "each opened draft gets its own token")
fire(s, "editor", fmt.pct("tool=global"))
check(s.editor.default_harness == nil and s.editor.default_model == nil, "choosing 跟随全局 clears the tool and model")
check(layer_click(s, "editor=model") == nil, "the model button leaves with the chosen tool")
table.clear(requests)
fire(s, "editor", fmt.pct("save")); flush()
saved = last_request("project-save")
check(saved ~= nil and saved.default_harness == nullish and saved.default_model == nullish, "saving 跟随全局 sends null for both fields")

-- New chat uses the project's default tool even when the global default differs.
projects[1].default_harness = "omp"
projects[1].default_model = "gpt-5"
settings.default_harness = "codex"
fire(s, "reload"); flush()
table.clear(requests); opened = {}
fire(s, "new-chat", fmt.pct("project:1")); flush()
local plan = last_request("launch-plan")
check(plan ~= nil and plan.harness == "omp" and plan.project_id == "1", "new chat on a project uses its default tool over the global one")
check(#opened == 1 and string.find(opened[1], "tern-projects-zh://launch?", 1, true) == 1, "the project default tool launches")
check(s.picker == nil, "no picker opens when the project has a tool")

-- A chat row inside the project uses the same project default.
table.clear(requests); opened = {}
s.sel = key_of("omp:done1")
fire(s, "new-chat"); flush()
plan = last_request("launch-plan")
check(plan ~= nil and plan.harness == "omp" and plan.project_id == "1", "new chat from a chat row inside a project uses the project default")
check(#opened == 1, "the chat row launch opens a launch link")

-- A project without a default uses the global default; stored nulls read as absent.
projects[1].default_harness = nullish
projects[1].default_model = nullish
settings.default_harness = "codex"
fire(s, "reload"); flush()
fire(s, "edit-project…", fmt.pct("project:1"))
check(s.editor.default_harness == nil and s.editor.default_model == nil, "stored nulls open as no project defaults")
fire(s, "editor", fmt.pct("cancel"))
table.clear(requests); opened = {}
fire(s, "new-chat", fmt.pct("project:1")); flush()
plan = last_request("launch-plan")
check(plan ~= nil and plan.harness == "codex" and plan.project_id == "1", "a project without a default uses the global default")

-- A project default tool that is not installed explains why and opens the picker.
projects[1].default_harness = "omp"
projects[1].default_model = nullish
settings.default_harness = "codex"
launch_error = "OMP CLI is not installed"
fire(s, "reload"); flush()
table.clear(requests); opened = {}
fire(s, "new-chat", fmt.pct("project:1")); flush()
check(#opened == 0, "an unavailable project tool does not launch")
check(s.picker ~= nil and s.picker.kind == "harness", "an unavailable project tool falls back to the tool picker")
check(type(s.default_unavailable) == "string" and string.find(s.default_unavailable, "OMP", 1, true) ~= nil, "the fallback explains which project tool is unavailable")
launch_error = nil
fire(s, "close")
check(s.picker == nil, "the fallback picker closes")

-- With no project or global default, new chat opens the picker; the explicit picker action always asks.
projects[1].default_harness = nullish
settings.default_harness = nil
fire(s, "reload"); flush()
table.clear(requests); opened = {}
fire(s, "new-chat", fmt.pct("project:1")); flush()
check(s.picker ~= nil and s.picker.kind == "harness" and last_request("launch-plan") == nil, "no project or global default opens the tool picker")
fire(s, "close")
projects[1].default_harness = "omp"
settings.default_harness = "codex"
fire(s, "reload"); flush()
table.clear(requests); opened = {}
fire(s, "new-chat-with…", fmt.pct("project:1")); flush()
check(s.picker ~= nil and s.picker.kind == "harness" and last_request("launch-plan") == nil, "新建会话，指定工具… asks even when defaults exist")
fire(s, "close")

-- Git status: sentence helper, request roots, badges, tooltip, dock, throttle, late answer.
check(fmt.git_summary({branch = "main", dirty = 3, ahead = 2, behind = 1}) == "分支 main · 3 个文件未提交 · 2 个提交未推送 · 落后 1 个提交", "the git sentence names the branch and nonzero changes")
check(fmt.git_summary({branch = "main", dirty = 0, ahead = 0, behind = 0}) == "分支 main", "a clean repository names only its branch")
check(fmt.git_summary(nil) == "", "no repository gives no git sentence")

local old_folders = projects[1].folders
projects[1].folders = {"/tmp/proj", "/tmp/proj-extra"}
local clean_project = {id = 2, name = "Clean", folders = {"/tmp/clean", "/tmp/clean-extra"}, count = 0, updated_ms = 0}
table.insert(projects, clean_project)
git_repos = {
    ["/tmp/proj"] = {branch = "main", dirty = 2, ahead = 1, behind = 1},
    ["/tmp/clean"] = {branch = "main", dirty = 0, ahead = 0, behind = 0},
}
table.clear(requests)
table.clear(pending)
local gs = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()

local git_request = last_request("git-status")
local git_roots = {}
for _, root in git_request and git_request.roots or {} do git_roots[root] = true end
check(git_request ~= nil and #git_request.roots == 2 and git_roots["/tmp/proj"] and git_roots["/tmp/clean"], "git status asks each project's first folder")
check(not git_roots["/tmp/proj-extra"] and not git_roots["/tmp/clean-extra"], "git status skips later folders")

local function value_text(value)
    if type(value) == "string" then return value end
    local text = ""
    if type(value) == "table" then
        for _, span in value do
            if type(span) == "table" and span.props and type(span.props.text) == "string" then text ..= span.props.text end
        end
    end
    return text
end

local dirty_row = item(gs, "project:1")
check(dirty_row ~= nil, "the dirty project row exists")
local dirty_value = value_text(dirty_row.value)
local badge_at = string.find(dirty_value, "±2 ↑1", 1, true)
check(badge_at == 1, "a dirty project row shows ±2 and ↑1 before the count")
check(string.sub(dirty_value, -1) == tostring(#chats), "the project count follows the git badge")
local muted_badge = false
for _, span in dirty_row.value or {} do
    if type(span) == "table" and span.props and type(span.props.text) == "string" and string.find(span.props.text, "±2", 1, true) then
        muted_badge = span.props.class == "muted"
    end
end
check(muted_badge, "the git badge is muted")
local sentence = "分支 main · 2 个文件未提交 · 1 个提交未推送 · 落后 1 个提交"
check(string.find(dirty_row.title, sentence, 1, true) ~= nil, "the dirty project tooltip carries the full git sentence")

local clean_row = item(gs, "project:2")
local clean_value = value_text(clean_row.value)
check(string.find(clean_value, "±", 1, true) == nil and string.find(clean_value, "↑", 1, true) == nil, "a clean project row shows no git sign")
check(string.find(clean_row.title, "分支 main", 1, true) ~= nil, "a clean repository still names its branch in the tooltip")

gs.sel = "project:1"
local git_dock = dock_node(gs, "tern-projects.dock-git")
check(git_dock ~= nil and git_dock.props.text == sentence, "a project dock shows the full git sentence")
gs.sel = "project:2"
git_dock = dock_node(gs, "tern-projects.dock-git")
check(git_dock ~= nil and git_dock.props.text == "分支 main", "a clean project dock says only the branch")

table.clear(requests)
fire(gs, "reload"); flush()
local throttled = 0
for _, req in requests do if req.op == "git-status" then throttled += 1 end end
check(throttled == 0, "a second reload within 30 s sends no second git request")

table.clear(requests)
fire(gs, "refresh"); flush()
local refreshed = 0
for _, req in requests do if req.op == "git-status" then refreshed += 1 end end
check(refreshed == 1, "an explicit refresh asks for git status once")

table.clear(requests); table.clear(pending); table.clear(deferred)
defer_git = true
fire(gs, "refresh")
flush()
defer_git = false
check(#deferred == 1, "the explicit refresh queued a git status request")
check(string.find(value_text(item(gs, "project:1").value), "±2", 1, true) ~= nil, "the last badges stay while a new request is on its way")
git_repos["/tmp/proj"] = {branch = "dev", dirty = 9, ahead = 0, behind = 0}
gs.mode = "search"
gs.error = nil
deferred[1].cb({repos = {["/tmp/proj"] = git_repos["/tmp/proj"]}}, nil)
check(gs.error == nil, "a git answer after leaving the projects view adds no error")
check(gs.git["/tmp/proj"].dirty == 9, "a git answer after leaving the projects view is kept for the return")
deferred[1].cb(nil, "后端失败")
check(gs.error == nil, "a failed git answer adds no error")
gs.mode = "projects"
table.clear(deferred)
defer_git = true
fire(gs, "refresh"); flush()
table.insert(projects, {id = 9, name = "Later", folders = {"/tmp/later"}, sessions = {}, count = 0})
fire(gs, "reload"); flush()
defer_git = false
check(#deferred == 2 and #deferred[2].payload.roots == 1 and deferred[2].payload.roots[1] == "/tmp/later", "a folder found later is asked for on its own")
deferred[2].cb({repos = {}}, nil)
deferred[1].cb({repos = {["/tmp/proj"] = {branch = "dev", dirty = 4, ahead = 0, behind = 0}}}, nil)
check(gs.git["/tmp/proj"].dirty == 4, "a slow git answer survives a newer request for another folder")
table.remove(projects)

projects[1].folders = old_folders
table.remove(projects)

-- Relink moved folders: missing groups, settings row, picker, browser, confirmation.
discovered_hidden = 1
discovered = {
    {root = "/tmp/alive", label = "alive", missing = false, count = 1, omp_count = 1, updated_ms = 50, sessions = {}},
    {root = "/tmp/gone", label = "gone", missing = true, count = 5, omp_count = 2, updated_ms = 40, sessions = {}},
    {root = "/tmp/other-gone", label = "other-gone", missing = true, count = 2, omp_count = 0, updated_ms = 30, sessions = {}},
}
folder_entries["/tmp/proj"] = {{name = "moved", path = "/tmp/moved"}}
table.clear(requests); table.clear(pending); table.clear(index_runs); table.clear(toasts); opened = {}
local rs = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(item(rs, "discovered:/tmp/alive") ~= nil, "a discovered folder still on disk stays in the project list")
check(item(rs, "discovered:/tmp/gone") == nil and item(rs, "discovered:/tmp/other-gone") == nil, "missing groups stay out of the project list")
check(#(rs.missing or {}) == 2 and rs.missing[1].root == "/tmp/gone", "the panel keeps the missing groups it received")
check(rs.hidden_total == 1, "only folders hidden by hand count toward hidden_total")
check(last_request("relocate") == nil, "loading the list sends no relocate")

local function settings_node_text(needle)
    for _, n in nodes(rs) do
        local text = n.props and n.props.text
        if type(text) == "string" and string.find(text, needle, 1, true) ~= nil then return text end
    end
end
local function main_click(click)
    for _, n in nodes(rs) do
        if n.props and type(n.props.actions) == "table" and n.props.actions.click == click then return n end
    end
end
fire(rs, "mode", "settings"); flush()
check(settings_node_text("目录已不存在") ~= nil, "Settings lists folders whose directory is gone")
local missing_text = settings_node_text("2 个目录")
check(missing_text ~= nil and string.find(missing_text, "7 个会话", 1, true) ~= nil, "the missing row counts missing groups and their chats")
local hidden_text = settings_node_text("已手动隐藏")
check(hidden_text ~= nil and string.find(hidden_text, "1 个目录", 1, true) ~= nil and string.find(hidden_text, "目录已不存在", 1, true) == nil, "the hidden row speaks only of hand-hidden folders")
local relink_button = main_click("relink")
check(relink_button ~= nil, "the missing row offers 重新关联 when folders are gone")
local relink_label = false
if relink_button then
    for _, ch in relink_button.children or {} do
        if ch.props and ch.props.text == "重新关联" then relink_label = true end
    end
end
check(relink_label, "the settings button reads 重新关联")

table.clear(requests)
rs.settings_focus = "missing"
panel.key(rs, {name = "enter"}, cx)
check(rs.picker ~= nil and rs.picker.kind == "relink", "Enter on the settings row opens the missing-group picker")
fire(rs, "close")
table.clear(requests)
fire(rs, "relink")
local function picker_props()
    for _, n in layer_nodes(rs) do if n.kind == "picker" then return n.props end end
end
local pk = picker_props()
check(pk ~= nil and pk.title == "重新关联目录", "the settings button opens the missing-group picker")
local items = {}
for _, it in (pk and pk.items) or {} do items[it.id] = it end
check(items["/tmp/gone"] ~= nil and items["/tmp/gone"].label == "gone", "the picker lists each missing group by label")
check(items["/tmp/gone"] ~= nil and string.find(items["/tmp/gone"].detail, "/tmp/gone", 1, true) ~= nil and string.find(items["/tmp/gone"].detail, "2 个 OMP 会话", 1, true) ~= nil, "a missing group shows its old path and OMP chat count")
check(items["/tmp/other-gone"] ~= nil and items["/tmp/other-gone"].disabled == "只有 OMP 会话可以移动", "a group without OMP chats is listed but disabled with the reason")
check(items["/tmp/other-gone"] ~= nil and string.find(items["/tmp/other-gone"].detail, "/tmp/other-gone", 1, true) ~= nil and string.find(items["/tmp/other-gone"].detail, "0 个 OMP 会话", 1, true) ~= nil, "a disabled group still shows its path and zero OMP chats")
panel.event(rs, {ev = "select", item = "/tmp/other-gone"}, cx)
local disabled_choice = false
local pk_disabled = picker_props()
for _, a in (pk_disabled and pk_disabled.actions) or {} do
    if a.id == "choose" then disabled_choice = a.disabled == true end
end
check(disabled_choice, "重新关联 is disabled for a group without OMP chats")
check(last_request("relocate") == nil, "opening the picker sends no relocate")
panel.event(rs, {ev = "select", item = "/tmp/gone"}, cx)
table.clear(requests); table.clear(pending)
fire(rs, "choose")
check(rs.picker == nil and rs.editor ~= nil and rs.editor.browser ~= nil, "choosing a missing group opens the existing folder browser")
flush()
local browser = picker_props()
check(browser ~= nil and browser.title == "重新关联目录", "the folder browser opens for the new location")
panel.event(rs, {ev = "select", item = "dir:/tmp/moved"}, cx)
check(rs.editor ~= nil and rs.editor.browser.target == "/tmp/moved", "selecting a folder sets the new location")
fire(rs, "add")
check(rs.editor == nil and rs.confirm ~= nil and rs.confirm.kind == "relink", "adding the chosen folder opens the confirmation")
local function layer_text(needle)
    for _, n in layer_nodes(rs) do
        local text = n.props and n.props.text
        if type(text) == "string" and string.find(text, needle, 1, true) ~= nil then return true end
    end
    return false
end
check(layer_text("/tmp/gone") and layer_text("/tmp/moved"), "the confirmation names both paths")
check(layer_text("2 个 OMP 会话会移到新位置。其他工具的 3 个会话保持原样。文件不会移动。"), "the confirmation states both counts and that files stay put")
check(last_request("relocate") == nil, "building the confirmation sends no relocate")

table.clear(requests); table.clear(index_runs); table.clear(toasts)
fire(rs, "confirm", "relink-confirm"); flush()
local relocate = last_request("relocate")
check(relocate ~= nil and relocate.from == "/tmp/gone" and relocate.to == "/tmp/moved", "accepting sends relocate with both paths")
check(rs.confirm == nil and rs.busy == false, "the confirmation closes after the relocate succeeds")
check(#toasts > 0 and toasts[#toasts].level == "success", "a successful relink shows a success toast")
local ran_index = false
for _, args in index_runs do if args[1] == "index" then ran_index = true end end
check(ran_index, "relinking refreshes and re-indexes")

-- Cancelling at any step sends nothing.
table.clear(requests); table.clear(pending)
fire(rs, "relink")
fire(rs, "close")
check(rs.picker == nil, "cancelling the group picker closes it")
check(last_request("relocate") == nil, "cancelling the group picker sends no relocate")
table.clear(requests); table.clear(pending)
fire(rs, "relink")
fire(rs, "choose")
flush()
check(rs.editor ~= nil and rs.editor.browser ~= nil, "the folder browser reopens")
fire(rs, "close")
check(rs.editor == nil and rs.confirm == nil, "cancelling the folder browser closes it without a confirmation")
check(last_request("relocate") == nil, "cancelling the folder browser sends no relocate")
table.clear(requests); table.clear(pending)
fire(rs, "relink")
fire(rs, "choose")
flush()
panel.event(rs, {ev = "select", item = "dir:/tmp/moved"}, cx)
fire(rs, "add")
check(rs.confirm ~= nil, "the confirmation reopens")
fire(rs, "confirm", "cancel")
check(rs.confirm == nil, "cancelling the confirmation closes it")
check(last_request("relocate") == nil, "cancelling the confirmation sends no relocate")

-- A backend error stays in the confirmation.
table.clear(requests); table.clear(pending); table.clear(toasts)
fail_relocate = "OMP 无法重新关联目录：模拟失败"
fire(rs, "relink")
fire(rs, "choose")
flush()
panel.event(rs, {ev = "select", item = "dir:/tmp/moved"}, cx)
fire(rs, "add")
fire(rs, "confirm", "relink-confirm")
flush()
check(rs.confirm ~= nil and rs.busy == false, "a failed relink keeps the confirmation open")
local error_banner = false
for _, n in layer_nodes(rs) do
    if n.props and n.props.role == "tern-projects.banner-text" and n.props.text == fmt.error("OMP 无法重新关联目录：模拟失败") then error_banner = true end
end
check(error_banner, "a backend error stays in the confirmation")
local error_toast = false
for _, t in toasts do if t.level == "error" then error_toast = true end end
check(error_toast, "a failed relink shows an error toast")
fire(rs, "confirm", "cancel")
check(rs.confirm == nil, "the failed confirmation can be dismissed")

-- Junk folders: recycle-dir menu, guard, dialog, token, refusal and errors.
pane_list = {{pane = 1}}
discovered_hidden = 0
discovered = {
    {root = "/tmp/junk-empty", label = "junk-empty", missing = false, junk = "empty", count = 0, omp_count = 0, updated_ms = 10, sessions = {}},
    {root = "/tmp/junk-name", label = "junk-name", missing = false, junk = "name", count = 1, omp_count = 1, updated_ms = 20, sessions = {session("omp:live1", "live1", "omp", "运行中的", {})}},
    {root = "/tmp/junk-scratch", label = "junk-scratch", missing = false, junk = "scratch", count = 0, omp_count = 0, updated_ms = 30, sessions = {}},
    {root = "/tmp/work", label = "work", missing = false, junk = nullish, count = 0, omp_count = 0, updated_ms = 40, sessions = {}},
}
table.clear(requests); table.clear(pending); table.clear(toasts)
local js = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
local function dialog_text(state, needle)
    for _, n in layer_nodes(state) do
        local text = n.props and n.props.text
        if type(text) == "string" and string.find(text, needle, 1, true) ~= nil then return true end
    end
    return false
end

check(menu_has(js, "discovered:/tmp/junk-name", "recycle-dir"), "a junk group offers recycle-dir")
check(not menu_has(js, "discovered:/tmp/work", "recycle-dir"), "a normal group offers no recycle-dir")
check(not menu_has(js, "project:1", "recycle-dir"), "a curated project offers no recycle-dir")
local recycle_entry = menu_entry(js, "discovered:/tmp/junk-name", "recycle-dir")
check(recycle_entry ~= nil and recycle_entry.label == "移到回收站…" and recycle_entry.icon == "trash" and recycle_entry.danger == true, "recycle-dir carries its label, trash icon and danger")
check(menu_index(js, "discovered:/tmp/junk-name", "recycle-dir") == menu_index(js, "discovered:/tmp/junk-name", "hide-dir") + 1, "recycle-dir sits after 从列表隐藏")

-- A pane whose cwd is at or under the folder refuses before any request.
pane_list = {{pane = 1, cwd = "/TMP\\junk-name\\sub"}}
table.clear(requests); table.clear(pending); table.clear(toasts)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-name"))
check(#requests == 0, "a pane under the folder refuses before any request")
check(js.confirm == nil, "no dialog opens while a pane uses the folder")
check(#toasts == 1 and toasts[1].text == "有终端或会话正在使用这个目录", "the pane refusal names the running use")
pane_list = {{pane = 1}}

-- A blocked check shows the reason and offers no delete.
junk_replies["/tmp/junk-name"] = {root = "/tmp/junk-name", kind = "name", files = 0, bytes = 0, token = "", blocked_reason = "目录里有 .git，不能移到回收站"}
table.clear(requests); table.clear(pending); table.clear(toasts)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-name"))
flush()
local check_req = last_request("junk-check")
check(check_req ~= nil and check_req.root == "/tmp/junk-name", "recycle-dir checks the folder")
check(js.confirm ~= nil and js.confirm.kind == "recycle", "the check opens the recycle dialog")
check(dialog_text(js, "/tmp/junk-name"), "the blocked dialog names the path")
check(dialog_text(js, "目录里有 .git，不能移到回收站"), "a blocked check shows the reason")
check(layer_click(js, "confirm=recycle-confirm") == nil, "a blocked check offers no delete button")
check(last_request("junk-delete") == nil, "a blocked check sends no delete")
fire(js, "confirm", "cancel")
check(js.confirm == nil, "the blocked dialog closes")

-- An accepted dialog sends junk-delete with the checked token.
junk_replies["/tmp/junk-name"] = {root = "/tmp/junk-name", kind = "name", files = 3, bytes = 2048, token = "tok-abc", blocked_reason = nullish}
table.clear(requests); table.clear(pending); table.clear(toasts); opened = {}
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-name"))
flush()
check(js.confirm ~= nil and js.confirm.kind == "recycle", "the check opens the recycle dialog")
check(dialog_text(js, "/tmp/junk-name"), "the dialog shows the full path")
check(dialog_text(js, "3 个文件，共 2.0 KB"), "the dialog counts files and size")
check(dialog_text(js, "名字像临时目录"), "the dialog says why the folder counts as junk")
check(dialog_text(js, "会话记录不会删除。可以从回收站恢复。"), "the dialog says chats stay and can be restored")
check(layer_click(js, "confirm=recycle-confirm") ~= nil, "the dialog offers the delete button")
check(last_request("junk-delete") == nil, "building the dialog sends no delete")
fire(js, "confirm", "recycle-confirm")
flush()
local del = last_request("junk-delete")
check(del ~= nil and del.root == "/tmp/junk-name" and del.token == "tok-abc", "accepting sends junk-delete with the checked token")
check(js.confirm == nil and js.busy == false, "the dialog closes after the delete succeeds")
check(#toasts > 0 and toasts[#toasts].level == "success", "a successful delete shows a success toast")

-- The dialog names each kind of junk.
junk_replies["/tmp/junk-empty"] = {root = "/tmp/junk-empty", kind = "empty", files = 0, bytes = 0, token = "tok-empty", blocked_reason = nullish}
table.clear(requests); table.clear(pending)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-empty"))
flush()
check(dialog_text(js, "空目录") and dialog_text(js, "0 个文件，共 0 B"), "an empty folder reads 空目录")
fire(js, "confirm", "cancel")
junk_replies["/tmp/junk-scratch"] = {root = "/tmp/junk-scratch", kind = "scratch", files = 1, bytes = 1536, token = "tok-scratch", blocked_reason = nullish}
table.clear(requests); table.clear(pending)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-scratch"))
flush()
check(dialog_text(js, "工具的临时位置") and dialog_text(js, "1 个文件，共 1.5 KB"), "a Codex date folder reads 工具的临时位置")
fire(js, "confirm", "cancel")

-- A listed chat of the group that is live refuses before any request.
fire(js, "live-state", {{key = "omp-live1", state = "working"}})
table.clear(requests); table.clear(pending); table.clear(toasts)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-name"))
check(#requests == 0 and js.confirm == nil, "a live chat of the group refuses before any request")
check(#toasts == 1 and toasts[1].text == "有终端或会话正在使用这个目录", "the live chat refusal names the running use")
fire(js, "live-state", {})

-- Accepting re-checks panes; a folder now in use is refused without a delete.
junk_replies["/tmp/junk-scratch"] = {root = "/tmp/junk-scratch", kind = "scratch", files = 1, bytes = 1536, token = "tok-scratch", blocked_reason = nullish}
table.clear(requests); table.clear(pending); table.clear(toasts)
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-scratch"))
flush()
check(js.confirm ~= nil and js.confirm.kind == "recycle", "the dialog opens while the folder is free")
pane_list = {{pane = 1, cwd = "/tmp/junk-scratch/child"}}
table.clear(requests); table.clear(pending); table.clear(toasts)
fire(js, "confirm", "recycle-confirm")
flush()
check(last_request("junk-delete") == nil, "accepting re-checks panes before sending junk-delete")
check(js.confirm == nil, "the refused dialog closes")
check(#toasts == 1 and toasts[1].text == "有终端或会话正在使用这个目录", "accepting in use refuses with the toast")
pane_list = {{pane = 1}}

-- A backend error stays in the dialog.
junk_replies["/tmp/junk-name"] = {root = "/tmp/junk-name", kind = "name", files = 3, bytes = 2048, token = "tok-abc", blocked_reason = nullish}
table.clear(requests); table.clear(pending); table.clear(toasts)
fail_junk_delete = "目录内容已变化，请重新确认。"
fire(js, "recycle-dir", fmt.pct("discovered:/tmp/junk-name"))
flush()
fire(js, "confirm", "recycle-confirm")
flush()
check(js.confirm ~= nil and js.busy == false, "a failed delete keeps the dialog open")
check(dialog_text(js, fmt.error("目录内容已变化，请重新确认。")), "the backend error stays in the dialog")
local recycle_error_toast = false
for _, t in toasts do if t.level == "error" then recycle_error_toast = true end end
check(recycle_error_toast, "a failed delete shows an error toast")
fire(js, "confirm", "cancel")
check(js.confirm == nil, "the failed dialog can be dismissed")

-- Pull request status: request gating, dock block, open URL and settings row.
local function prs_fixture(number, title, checks, extra)
    local p = {number = number, title = title, state = "OPEN", draft = false, url = "https://github.com/acme/demo/pull/" .. tostring(number), branch = "feature", updated_ms = 1000 - number, review = "APPROVED", checks = checks, author = "alice"}
    for k, v in extra or {} do p[k] = v end
    return p
end
local function text_in(state, needle)
    for _, n in nodes(state) do
        local text = n.props and n.props.text
        if type(text) == "string" and string.find(text, needle, 1, true) ~= nil then return true end
    end
    return false
end
local function prs_requests_in(list)
    local out = {}
    for _, req in list do if req.op == "prs" then table.insert(out, req) end end
    return out
end

table.clear(requests); table.clear(pending); table.clear(deferred)
kv["tpzh-expanded-folders"] = {}
settings.pr_status = false
prs_answer = {gh = "ok", message = nullish, repos = {}}
local offs = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(#prs_requests_in(requests) == 0, "no PR request while the setting is off")
panel.event(offs, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(#prs_requests_in(requests) == 0, "selecting a project requests nothing while the setting is off")
fire(offs, "mode", "settings"); flush()
check(text_in(offs, "拉取请求"), "Settings has a 拉取请求 card")
check(text_in(offs, "通过 GitHub CLI（gh）查询，会访问网络。"), "the PR setting explains the network access")

settings.pr_status = true
table.clear(requests); table.clear(pending); table.clear(deferred)
kv["tpzh-expanded-folders"] = {}
prs_answer = {gh = "ok", message = nullish, repos = {}}
local ps = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
check(#prs_requests_in(requests) == 0, "no PR request while no project is selected")
table.clear(requests); table.clear(pending); table.clear(deferred)
panel.event(ps, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
local prs_calls = prs_requests_in(requests)
check(#prs_calls == 1, "selecting a project requests PRs once")
check(prs_calls[1] ~= nil and #prs_calls[1].roots == 1 and prs_calls[1].roots[1] == "/tmp/proj", "the PR request names the selected project's root")
check(prs_calls[1] ~= nil and prs_calls[1].refresh == nil, "an ordinary PR request does not force refresh")
table.clear(requests); table.clear(pending)
panel.event(ps, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(#prs_requests_in(requests) == 0, "a second selection within two minutes asks again for nothing")

table.clear(requests); table.clear(pending); table.clear(deferred)
settings.pr_status = true
fire(ps, "refresh"); flush()
local forced = nil
for _, req in prs_requests_in(requests) do if req.refresh == true then forced = req end end
check(forced ~= nil and #forced.roots == 1 and forced.roots[1] == "/tmp/proj", "explicit refresh asks refresh for the selected root")

table.clear(requests); table.clear(pending); table.clear(deferred); opened = {}
local prs_current = prs_fixture(3, "当前 PR", "failing", {draft = true})
local prs_open = {
    prs_fixture(3, "当前 PR", "failing", {draft = true}),
    prs_fixture(4, "通过", "passing"),
    prs_fixture(5, "进行中", "pending"),
    prs_fixture(6, "第四个", nil),
    prs_fixture(7, "第五个", "passing"),
}
local prs_repo = {root = "/tmp/proj", repo = "acme/demo", branch = "feature", error = nullish, current = prs_current, open = prs_open, by_branch = {feature = prs_current}}
prs_answer = function(payload)
    local repos = {}
    for _, root in payload.roots or {} do
        if root == "/tmp/proj" then table.insert(repos, prs_repo) end
    end
    return {gh = "ok", message = nullish, repos = repos}
end
kv["tpzh-expanded-folders"] = {}
local ds = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
panel.event(ds, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
ds.sel = "project:1"
check(dock_node(ds, "tern-projects.dock-prs") ~= nil, "the project dock shows a 拉取请求 block")
check(has_text(dock_nodes(ds), "拉取请求"), "the block is titled 拉取请求")
local pr_rows = {}
for _, b in dock_buttons(ds) do
    if string.sub(b.label, 1, 1) == "#" then table.insert(pr_rows, b) end
end
check(#pr_rows == 4, "the dock lists the current PR and at most three open ones")
check(string.find(pr_rows[1].label, "#3 ✗", 1, true) ~= nil and string.find(pr_rows[1].label, "草稿", 1, true) ~= nil and string.find(pr_rows[1].label, "当前 PR", 1, true) ~= nil, "the first row names the current PR with its check and draft words")
check(string.find(pr_rows[2].label, "#4 ✓", 1, true) ~= nil, "#4 passing is shown")
check(string.find(pr_rows[3].label, "#5 ◔", 1, true) ~= nil, "#5 pending is shown")
check(string.find(pr_rows[4].label, "#6", 1, true) ~= nil, "#6 stands as the third open PR")
local seen7 = false
for _, b in pr_rows do if string.find(b.label, "#7", 1, true) ~= nil then seen7 = true end end
check(not seen7, "only three open PRs are listed")
check(pr_rows[1].node.props.title == "当前分支\n" .. pr_rows[1].label .. "\n检查失败", "the current PR's tooltip says whose it is, its full title and its check")
check(pr_rows[2].node.props.title == pr_rows[2].label .. "\n检查通过", "the passing glyph carries a check tooltip")
check(pr_rows[3].node.props.title == pr_rows[3].label .. "\n检查进行中", "the pending glyph carries a check tooltip")
check(pr_rows[4].node.props.title == pr_rows[4].label, "a PR without checks repeats its title only")
ds.prs["/tmp/proj"].current.draft = false
ds.prs["/tmp/proj"].current.state = "MERGED"
local merged_row = nil
for _, b in dock_buttons(ds) do if string.find(b.label, "#3", 1, true) ~= nil then merged_row = b end end
check(merged_row ~= nil and string.find(merged_row.label, "已合并", 1, true) ~= nil, "a merged PR says 已合并 in words")
ds.prs["/tmp/proj"].current.state = "CLOSED"
local closed_row = nil
for _, b in dock_buttons(ds) do if string.find(b.label, "#3", 1, true) ~= nil then closed_row = b end end
check(closed_row ~= nil and string.find(closed_row.label, "已关闭", 1, true) ~= nil, "a closed PR says 已关闭 in words")
ds.prs["/tmp/proj"].current.state = "OPEN"
ds.prs["/tmp/proj"].current.draft = true
local pr_tip = item(ds, "project:1").title
check(string.find(pr_tip, "#3 ✗", 1, true) ~= nil, "the project tooltip names the current PR")
check(string.find(pr_tip, "草稿", 1, true) ~= nil, "the project tooltip says the PR is a draft")
opened = {}
local function click_pr(b)
    local click = b.node.props.actions and b.node.props.actions.click
    check(type(click) == "string", "the PR row is clickable")
    local a, v = string.match(click, "^([^=]+)=(.*)$")
    fire(ds, a, v)
end
click_pr(pr_rows[1])
check(#opened == 1 and opened[1] == "https://github.com/acme/demo/pull/3", "clicking the current PR opens its URL")
opened = {}
click_pr(pr_rows[2])
check(#opened == 1 and opened[1] == "https://github.com/acme/demo/pull/4", "clicking an open PR opens its URL")
opened = {}
fire(ds, "pr-open", fmt.pct("https://evil.example/acme/demo/pull/9"))
fire(ds, "pr-open", fmt.pct("http://github.com/acme/demo/pull/9"))
check(#opened == 0, "a URL on another host is not opened")
ds.prs["/tmp/proj"].open[3].url = "https://github.com.evil.example/pull/5"
local evil_click = nil
for _, b in dock_buttons(ds) do
    if string.find(b.label, "#5", 1, true) ~= nil then evil_click = b.node.props.actions and b.node.props.actions.click end
end
check(evil_click == nil, "a PR URL on another host is not clickable")
fire(ds, "pr-open", fmt.pct("https://github.com.evil.example/pull/5"))
check(#opened == 0, "a URL on another host is not opened")

-- PRs open from the row menu through a picker; Enter uses the same URL check.
check(menu_has(ds, "project:1", "open-pr…"), "a project row with PRs offers the PR picker")
local pr_menu = menu_entry(ds, "project:1", "open-pr…")
check(pr_menu ~= nil and pr_menu.label == "打开拉取请求…" and pr_menu.icon == "branch", "the PR menu row carries its label and branch icon")
check(menu_index(ds, "project:1", "open-pr…") == menu_index(ds, "project:1", "new-chat-with…") + 1, "the PR menu row follows new-chat-with…")
local function open_pr_picker(state, key)
    fire(state, "actions", fmt.pct(key or "project:1"))
    check(state.menu ~= nil, "the row menu opens")
    state.menu.selected = "open-pr…"
    panel.key(state, {name = "enter"}, cx)
    local props = nil
    for _, n in layer_nodes(state) do if n.kind == "picker" then props = n.props end end
    return props
end
local pk_bad = open_pr_picker(ds)
check(ds.picker ~= nil and ds.picker.kind == "prs", "open-pr opens the PR picker")
check(pk_bad ~= nil and #pk_bad.items == 4, "the picker lists the same PRs as the dock")
for i, row in pr_rows do
    check(pk_bad ~= nil and pk_bad.items[i] ~= nil and pk_bad.items[i].label == row.label, "picker row " .. tostring(i) .. " matches the dock row")
end
check(pk_bad ~= nil and pk_bad.items[1].detail == "当前分支", "the current PR says 当前分支")
check(pk_bad ~= nil and pk_bad.items[2].detail == nil, "other PR rows carry no current detail")
opened = {}
panel.key(ds, {name = "down"}, cx)
panel.key(ds, {name = "down"}, cx)
check(#opened == 0, "selecting a PR without Enter opens nothing")
panel.key(ds, {name = "enter"}, cx)
check(#opened == 0, "a PR URL on another host is not opened from the picker")
fire(ds, "close")
check(ds.picker == nil, "closing the PR picker works")
ds.prs["/tmp/proj"].open[3].url = "https://github.com/acme/demo/pull/5"
local pk = open_pr_picker(ds)
check(pk ~= nil and ds.picker ~= nil and ds.picker.kind == "prs", "the PR picker opens again")
opened = {}
panel.key(ds, {name = "enter"}, cx)
check(#opened == 1 and opened[1] == "https://github.com/acme/demo/pull/3", "Enter opens the selected PR's URL")
check(ds.picker == nil, "opening a PR closes the picker")
open_pr_picker(ds)
opened = {}
panel.key(ds, {name = "down"}, cx)
panel.key(ds, {name = "enter"}, cx)
check(#opened == 1 and opened[1] == "https://github.com/acme/demo/pull/4", "Enter opens the chosen PR's URL")

fire(ds, "mode", "settings"); flush()
check(text_in(ds, "通过 GitHub CLI（gh）查询，会访问网络。"), "the settings row explains network access")
ds.prs_gh = "missing"; ds.prs_message = "没有安装 GitHub CLI（gh）"
check(text_in(ds, "没有安装 GitHub CLI（gh）"), "the settings row says when gh is missing")
ds.prs_gh = "unauthenticated"; ds.prs_message = "GitHub CLI 未登录：在终端运行 gh auth login"
check(text_in(ds, "GitHub CLI 未登录：在终端运行 gh auth login"), "the settings row says when gh is signed out")
fire(ds, "mode", "projects"); flush()
ds.sel = "project:1"
check(dock_node(ds, "tern-projects.dock-prs") == nil, "the PR block is not drawn when gh is missing or signed out")
fire(ds, "mode", "settings"); flush()
table.clear(requests)
settings.pr_status = false
ds.settings.pr_status = true
ds.settings_focus = "prs"
panel.key(ds, {name = "right"}, cx)
flush()
local pr_change = last_request("settings-update")
check(pr_change ~= nil and pr_change.pr_status == false, "the settings switch turns PR queries off")

-- A late PR answer merges its own root after a newer request for another root.
local p2 = {id = 2, name = "Q", folders = {"/tmp/other"}, count = 1, updated_ms = 100, sessions = {}}
table.insert(projects, p2)
settings.pr_status = true
kv["tpzh-expanded-folders"] = {}
prs_answer = {gh = "ok", message = nullish, repos = {}}
table.clear(requests); table.clear(pending); table.clear(deferred_prs)
local ms = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
defer_prs = true
panel.event(ms, {ev = "select", id = "main.rows", item = "project:1"}, cx)
panel.event(ms, {ev = "select", id = "main.rows", item = "project:2"}, cx)
flush()
check(#deferred_prs == 2, "two selected projects each requested PRs")
local first_job, second_job = nil, nil
for _, job in deferred_prs do
    if job.payload.roots[1] == "/tmp/proj" then first_job = job else second_job = job end
end
check(first_job ~= nil and second_job ~= nil, "the requests name their roots")
local function prs_answer_for(root, number)
    local p = prs_fixture(number, "分支 PR", "passing")
    return {gh = "ok", message = nullish, repos = {{root = root, repo = "acme/demo", branch = "feature", error = nullish, current = p, open = {p}, by_branch = {feature = p}}}}
end
second_job.cb(prs_answer_for("/tmp/other", 22), nil)
first_job.cb(prs_answer_for("/tmp/proj", 21), nil)
check(ms.prs["/tmp/proj"] ~= nil and ms.prs["/tmp/proj"].current.number == 21, "a late PR answer merges its own root")
check(ms.prs["/tmp/other"] ~= nil and ms.prs["/tmp/other"].current.number == 22, "the newer request's root is kept too")
defer_prs = false
table.remove(projects)

-- A missing project folder is never queried for PRs.
table.clear(requests); table.clear(pending); table.clear(deferred_prs)
kv["tpzh-expanded-folders"] = {}
local ms2 = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
check(#prs_requests_in(requests) == 0, "no PR request while nothing is selected")
table.clear(requests); table.clear(pending)
local old_exists = tern.fs.exists
tern.fs.exists = function() return false end
panel.event(ms2, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(#prs_requests_in(requests) == 0, "a missing project folder requests no PRs")
tern.fs.exists = old_exists

-- A signed-out gh hides the block even when old PRs are cached.
table.clear(requests); table.clear(pending); table.clear(deferred)
local cached_pr = prs_fixture(3, "旧 PR", "passing")
local cached_repo = {root = "/tmp/proj", repo = "acme/demo", branch = "feature", error = nullish, current = cached_pr, open = {cached_pr}, by_branch = {feature = cached_pr}}
prs_answer = function() return {gh = "ok", message = nullish, repos = {cached_repo}} end
settings.pr_status = true
kv["tpzh-expanded-folders"] = {}
local us = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
panel.event(us, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(dock_node(us, "tern-projects.dock-prs") ~= nil, "cached PRs show before sign-out")
prs_answer = function() return {gh = "unauthenticated", message = "GitHub CLI 未登录：在终端运行 gh auth login", repos = {cached_repo}} end
fire(us, "refresh"); flush()
check(us.prs_gh == "unauthenticated", "a signed-out answer sets gh unauthenticated")
check(us.prs_message == "GitHub CLI 未登录：在终端运行 gh auth login", "a signed-out answer carries the Chinese message")
check(us.prs["/tmp/proj"] ~= nil and us.prs["/tmp/proj"].current.number == 3, "old PRs stay in state when signed out")
us.sel = "project:1"
check(dock_node(us, "tern-projects.dock-prs") == nil, "the dock draws no block when signed out even with cached PRs")
check(not menu_has(us, "project:1", "open-pr…"), "a signed-out project offers no PR picker")
fire(us, "mode", "settings"); flush()
check(text_in(us, "GitHub CLI 未登录：在终端运行 gh auth login"), "the settings row says gh is signed out")

-- A timed-out or failed PR request explains why and keeps the PRs already shown.
table.clear(requests); table.clear(pending); table.clear(deferred)
settings.pr_status = true
kv["tpzh-expanded-folders"] = {}
local err_pr = prs_fixture(3, "当前 PR", "failing")
local err_repo = {root = "/tmp/proj", repo = "acme/demo", branch = "feature", error = nullish, current = err_pr, open = {err_pr}, by_branch = {feature = err_pr}}
prs_answer = function() return {gh = "ok", message = nullish, repos = {err_repo}} end
local es = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
panel.event(es, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(dock_node(es, "tern-projects.dock-prs") ~= nil, "PRs show before a failed request")
table.clear(requests); table.clear(pending)
prs_error = "后端失败"
fire(es, "refresh"); flush()
check(es.prs_gh == "error", "a PR request error sets gh error")
check(es.prs_message == fmt.error("后端失败"), "the panel keeps the readable error for the settings row")
check(es.prs["/tmp/proj"] ~= nil and es.prs["/tmp/proj"].current.number == 3, "PRs already shown are kept on error")
fire(es, "mode", "settings"); flush()
check(text_in(es, fmt.error("后端失败")), "the settings row says why the PR request failed")
table.clear(requests); table.clear(pending)
fire(es, "mode", "projects"); flush()
es.sel = "project:1"
check(dock_node(es, "tern-projects.dock-prs") ~= nil, "cached PRs stay visible after an error")
local retried = false
for _, req in requests do if req.op == "prs" then retried = true end end
check(not retried, "a failed request keeps the two-minute throttle")

-- Two requests in the same second keep the newer answer for their root.
table.clear(requests); table.clear(pending); table.clear(deferred_prs)
settings.pr_status = true
kv["tpzh-expanded-folders"] = {}
prs_answer = {gh = "ok", message = nullish, repos = {}}
local vs = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
local edge = os.time()
while os.time() == edge do end
table.clear(requests); table.clear(pending); table.clear(deferred_prs)
defer_prs = true
panel.event(vs, {ev = "select", id = "main.rows", item = "project:1"}, cx)
flush()
check(#deferred_prs == 1, "the selected project queues one PR request")
local older_job = deferred_prs[1]
table.clear(requests); table.clear(pending)
fire(vs, "refresh"); flush()
check(#deferred_prs == 2, "the explicit refresh queues a second PR request in the same second")
local newer_job = deferred_prs[2]
check(older_job.payload.refresh == nil and newer_job.payload.refresh == true, "the second request is the forced refresh")
local function same_second_answer(number)
    local p = prs_fixture(number, "版本 PR", "passing")
    return {gh = "ok", message = nullish, repos = {{root = "/tmp/proj", repo = "acme/demo", branch = "feature", error = nullish, current = p, open = {p}, by_branch = {feature = p}}}}
end
newer_job.cb(same_second_answer(32), nil)
older_job.cb(same_second_answer(31), nil)
check(vs.prs["/tmp/proj"] ~= nil and vs.prs["/tmp/proj"].current.number == 32, "within one second the newer request's answer wins")
older_job.cb(nil, "超时")
check(vs.prs_gh == "ok" and vs.prs_message == nil, "a late failure of an older request does not replace the newer state")
defer_prs = false

-- Rows without PRs offer no picker; folder rows with PRs do.
local saved_discovered = discovered
discovered = {{root = "/tmp/folder", label = "folder", missing = false, count = 0, omp_count = 0, updated_ms = 10, sessions = {}}}
settings.pr_status = true
kv["tpzh-expanded-folders"] = {}
prs_answer = {gh = "ok", message = nullish, repos = {}}
table.clear(requests); table.clear(pending)
local ns = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
flush()
check(not menu_has(ns, "discovered:/tmp/folder", "open-pr…"), "a row without PRs offers no PR picker")
local folder_pr = prs_fixture(8, "目录 PR", "passing")
local folder_repo = {root = "/tmp/folder", repo = "acme/folder", branch = "feature", error = nullish, current = folder_pr, open = {folder_pr}, by_branch = {feature = folder_pr}}
prs_answer = function(payload)
    local repos = {}
    for _, root in payload.roots or {} do
        if root == "/tmp/folder" then table.insert(repos, folder_repo) end
    end
    return {gh = "ok", message = nullish, repos = repos}
end
table.clear(requests); table.clear(pending)
panel.event(ns, {ev = "select", id = "main.rows", item = "discovered:/tmp/folder"}, cx)
flush()
check(menu_has(ns, "discovered:/tmp/folder", "open-pr…"), "a folder row with PRs offers the PR picker")
discovered = saved_discovered

print("Project features (panel): " .. tostring(assertions) .. " assertions passed (no model or network)")
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", default="luau")
    args = parser.parse_args()
    runtime = shutil.which(args.runtime) or (args.runtime if Path(args.runtime).exists() else None)
    if runtime is None:
        parser.error(f"Luau runtime not found: {args.runtime}")
    root = Path(__file__).resolve().parent.parent

    def read(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    names = ("textfield", "fmt", "input", "ui", "picker", "project-editor", "ascii", "resume", "workspaces", "panel")
    modules = []
    for name in names:
        source = read("blocks/panel.luau" if name == "panel" else f"lib/{name}.luau")
        modules.append(f'modules["{name}"] = (function()\n{source}\nend)()')
    panel = PANEL.replace("__MODULES__", "\n".join(modules))
    with tempfile.TemporaryDirectory(prefix="project-features-") as directory:
        file = Path(directory) / "panel.luau"
        file.write_text(panel, encoding="utf-8")
        code = subprocess.run([runtime, str(file)], check=False).returncode
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
