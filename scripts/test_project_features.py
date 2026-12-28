#!/usr/bin/env python3
"""Exercise the panel's chat summary, usage, restore and fork."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

PANEL = r'''
local assertions = 0
local timers = {}
local function check(value, message)
    assert(value, message)
    assertions += 1
end
local function node(kind, props, children)
    props = props or {}
    if props.attrs and type(props.attrs) == "table" and not table.isfrozen(props.attrs) then table.freeze(props.attrs) end
    if not table.isfrozen(props) then table.freeze(props) end
    return {kind = kind, props = props, children = children or {}}
end
local nullish = {}
local kv = {["tpzh-expanded-folders"] = {["project:1"] = true}}
-- What `tern inspect` lists; `tern close` takes a pane out of it, and its tab once that is empty.
local listing, closed, close_fails = {panes = {}, sessions = {}}, {}, nil
function run_tern(argv, cb)
    if argv[2] == "inspect" then cb({status = 0, stdout = listing, stderr = ""}); return end
    if argv[2] ~= "close" then error("unexpected process: " .. table.concat(argv, " ")) end
    if close_fails then cb({status = 1, stdout = "", stderr = close_fails}); return end
    table.insert(closed, argv[3])
    for i = #listing.panes, 1, -1 do if tostring(listing.panes[i].pane) == argv[3] then table.remove(listing.panes, i) end end
    for _, s in listing.sessions do
        for t = #s.tabs, 1, -1 do
            local blocks = s.tabs[t].blocks
            for b = #blocks, 1, -1 do if tostring(blocks[b].id) == argv[3] then table.remove(blocks, b) end end
            if #blocks == 0 then table.remove(s.tabs, t) end
        end
    end
    cb({status = 0, stdout = "", stderr = ""})
end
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
    timer = function(ms, cb) local t = {ms = ms, cb = cb, cancelled = false}; t.cancel = function() t.cancelled = true end; table.insert(timers, t); return t end,
    log = {warn = function() end},
    process = {run = function(argv, _, cb) run_tern(argv, cb) end},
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
local fail_mutate = nil
local snoozed_list = nil
local copied_texts = {}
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
        if fail_mutate and (job.payload.op == "settings-update" or job.payload.op == "chats-update" or job.payload.op == "chat-update" or job.payload.op == "root-unhide" or job.payload.op == "root-hide") then
            local message = fail_mutate
            fail_mutate = nil
            job.cb(nil, message)
        elseif job.payload.op == "relocate" and fail_relocate then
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
            job.cb({projects = snapshot, settings = settings, pinned = {}, recent = {}, snoozed = snoozed_list or {}}, nil)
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
local cx = {pane = 1, render = function() end, frame = function() end, toast = function(_, level, text, sub) table.insert(toasts, {level = level, text = text, sub = sub}) end, open = function(_, url) table.insert(opened, url) end, copy = function(_, text) table.insert(copied_texts, text) end}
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
    {root = "/tmp/proj", label = "proj", missing = false, curated = true, count = 1, omp_count = 1, updated_ms = 45, sessions = {}},
    {root = "/tmp/gone", label = "gone", missing = true, count = 5, omp_count = 2, updated_ms = 40, sessions = {}},
    {root = "/tmp/other-gone", label = "other-gone", missing = true, count = 2, omp_count = 0, updated_ms = 30, sessions = {}},
}
folder_entries["/tmp/proj"] = {{name = "moved", path = "/tmp/moved"}}
table.clear(requests); table.clear(pending); table.clear(index_runs); table.clear(toasts); opened = {}
local rs = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(item(rs, "discovered:/tmp/alive") ~= nil, "a discovered folder still on disk stays in the project list")
check(item(rs, "discovered:/tmp/proj") == nil, "a folder saved as a project is not listed a second time")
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
-- Each project row carries its own new-chat button, folded or open.
do
    projects[1].name = ""
    discovered = {
        {root = "/tmp/folder", label = "folder", count = 1, updated_ms = 1, sessions = {}},
        {root = "", label = "No project", count = 1, updated_ms = 1, sessions = {}},
    }
    settings = {default_harness = "codex"}
    table.clear(requests); table.clear(pending)
    local bs = panel.init(cx, {"projects", "/tmp/elsewhere"}, nil)
    flush()
    local function plus(key)
        for _, n in nodes(bs) do
            if n.kind == "item" and n.props.key == key then
                local inside = {}
                walk(n, inside)
                for _, x in inside do if x.kind == "button" then return x.props end end
            end
        end
        return nil
    end
    local function press(key)
        local act, value = string.match(plus(key).actions.click, "^([^=]+)=(.*)$")
        fire(bs, act, value); flush()
        return last_request("launch-plan")
    end
    check(item(bs, "project:1").label == "未命名项目", "a project without a name still has one to read")
    for _, open in {true, false} do
        bs.expanded["project:1"] = open
        check(plus("project:1") ~= nil, "the button is there whether the project is open or folded")
    end
    check(plus("project:1").title == "在「未命名项目」中新建会话" and plus("project:1").aria == plus("project:1").title, "the button names the project it starts in")
    check(press("project:1").project_id == "1", "the button starts a chat in its own project")
    check(bs.expanded["project:1"] == false, "the button does not open the project")
    check(press("discovered:/tmp/folder").cwd == "/tmp/folder", "a folder's button starts in that folder")
    bs.sel = "discovered:/tmp/folder"
    check(string.find(plus("discovered:/tmp/folder").title, "Ctrl+N", 1, true) ~= nil, "the selected row names the key that does the same")
    check(plus("discovered:") == nil, "a group without a folder has no button")
end

-- Task 4: undo for archive/hide, copy path and branch, automatic order, recent shortcut.
local function undo_node(st)
    for _, n in nodes(st) do if n.props.class == "tp-undo" then return n end end
    return nil
end
local function undo_bar(st)
    local u = undo_node(st)
    if not u then return nil, nil end
    local text, btn = nil, nil
    for _, ch in u.children do
        if ch.props and ch.props.text and not ch.props.actions then text = ch.props.text end
        if ch.kind == "button" then btn = ch.props end
    end
    return text, btn
end
local function click_undo(btn)
    local click = btn.actions.click
    local act, val = string.match(click, "^([^=]+)=(.*)$")
    fire(s, act or click, if val and val ~= "" then val else nil)
end
kv["tpzh-expanded-folders"] = {["project:1"] = true}
local us0 = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
s = us0
flush()
table.clear(requests); table.clear(pending); table.clear(toasts)
s.sel = key_of("omp:done1")
s.menu = {target = s.sel, ids = {"archive"}, selected = "archive"}; panel.key(s, {name = "enter"}, cx)
flush()
local bar_text, bar_btn = undo_bar(s)
check(bar_text == "已归档「有摘要」", "archive offers an undo bar with the chat title, got " .. tostring(bar_text))
check(bar_btn ~= nil and bar_btn.title == "撤销（Ctrl+Z）", "undo bar has a 撤销 button")
local undo_btn_label = nil
for _, n in nodes(s) do if n.props and n.props.actions and n.props.actions.click == "undo" and n.props.class and string.find(n.props.class, "tp-btn-t", 1, true) then undo_btn_label = n.props.text end end
if not undo_btn_label then
    for _, n in nodes(s) do if n.props and n.props.text == "撤销" then undo_btn_label = n.props.text end end
end
check(undo_btn_label == "撤销", "undo button reads 撤销")
local archived_toast = false
for _, t in toasts do if t.text == "已归档" then archived_toast = true end end
check(not archived_toast, "archiving does not show an archive toast")
local function count_undo_requests() local n = 0 for _, r in requests do if r.op == "chats-update" and r.archived == false and r.uids and r.uids[1] == "omp:done1" then n += 1 end end return n end
table.clear(requests)
click_undo(bar_btn)
check(s.undo == nil and undo_node(s) == nil, "undo bar leaves after clicking 撤销")
flush()
check(count_undo_requests() == 1, "撤销 sends archived=false once")
table.clear(requests)
s.menu = {target = s.sel, ids = {"archive"}, selected = "archive"}; panel.key(s, {name = "enter"}, cx); flush()
local _, old_timer = #timers, nil
for i = #timers, 1, -1 do if timers[i].ms == 5000 then old_timer = timers[i]; break end end
s.menu = {target = s.sel, ids = {"archive"}, selected = "archive"}; panel.key(s, {name = "enter"}, cx); flush()
local newest = s.undo
check(newest ~= nil, "second archive replaces notice")
if old_timer then old_timer.cb() end
check(s.undo == newest and undo_node(s) ~= nil, "old timer does not remove the newer notice")
for i = #timers, 1, -1 do if timers[i].ms == 5000 then timers[i].cb(); break end end
check(s.undo == nil and undo_node(s) == nil, "5000 ms timer removes the undo bar")
s.menu = {target = s.sel, ids = {"archive"}, selected = "archive"}; panel.key(s, {name = "enter"}, cx); flush()
table.clear(requests)
panel.key(s, {name = "z", ctrl = true}, cx)
check(s.undo == nil and undo_node(s) == nil, "Ctrl+Z clears undo notice")
flush()
check(count_undo_requests() == 1, "Ctrl+Z sends the inverse payload")
check(panel.key(s, {name = "z", ctrl = true}, cx) ~= nil, "Ctrl+Z without a notice is safe")
table.clear(requests)
local saved_disc_for_hide = discovered
discovered = {{root = "/tmp/hfolder", label = "hfolder", count = 0, updated_ms = 1, sessions = {}}}
fire(s, "view", "discovered"); flush()
s.sel = "discovered:/tmp/hfolder"
s.menu = {target = s.sel, ids = {"hide-dir"}, selected = "hide-dir"}; panel.key(s, {name = "enter"}, cx); flush()
local htext = undo_bar(s)
check(htext == "已隐藏「hfolder」", "hiding a folder offers 已隐藏 undo, got " .. tostring(htext))
table.clear(requests)
panel.key(s, {name = "z", ctrl = true}, cx)
check(s.undo == nil, "Ctrl+Z undoes hide")
flush()
local unhide = last_request("root-unhide")
check(unhide ~= nil and unhide.root == "/tmp/hfolder", "undo hide sends root-unhide with the root: " .. tostring(unhide and unhide.root))
fire(s, "view", "mine"); flush()
discovered = saved_disc_for_hide
s.confirm = {kind = "delete", title = "t", body = {}, buttons = {{id = "cancel", label = "取消"}}, focus = 1, chat = chats[2]}
table.clear(requests)
panel.event(s, {ev = "action", act = "confirm", value = "archive-instead"}, cx)
flush()
local ai_text = undo_bar(s)
check(ai_text == "已归档「中断的」", "改为归档 offers undo, got " .. tostring(ai_text))
-- Dialog open: Ctrl+Z must not undo, and Search field keeps Ctrl+Z when there is no notice.
s.undo = {text = "x", payload = {op = "root-unhide", root = "/x"}}
s.confirm = {kind = "x", title = "t", body = {}, buttons = {{id = "cancel", label = "取消"}}, focus = 1}
panel.key(s, {name = "z", ctrl = true}, cx)
check(s.undo ~= nil, "Ctrl+Z does nothing while a dialog is open")
s.confirm = nil; s.undo = nil
fire(s, "mode", "search"); flush()
s.query.text = "abc"
table.clear(requests)
local handled_no_undo = panel.key(s, {name = "z", ctrl = true}, cx)
local undo_reqs_no_notice = 0
for _, r in requests do if r.op == "chat-update" or r.op == "chats-update" or r.op == "root-unhide" then undo_reqs_no_notice += 1 end end
check(undo_reqs_no_notice == 0 and s.undo == nil and s.query.text == "abc" and not handled_no_undo, "in Search without a notice Ctrl+Z sends no undo request")
s.undo = {text = "x", payload = {op = "root-unhide", root = "/tmp/hfolder"}}
panel.key(s, {name = "z", ctrl = true}, cx)
check(s.undo == nil, "in Search Ctrl+Z with a notice undoes")
flush()
s.query.text = ""
panel.key(s, {name = "z", ctrl = true}, cx)
fire(s, "mode", "projects"); flush()

check(menu_has(s, key_of("omp:done1"), "copy-chat-id"), "setup menu")
local cp_idx = menu_index(s, key_of("omp:done1"), "copy-chat-id")
check(menu_index(s, key_of("omp:done1"), "copy-path") == cp_idx + 1, "copy-path follows copy-chat-id")
check(menu_entry(s, key_of("omp:done1"), "copy-path").label == "复制目录路径", "copy-path label")
check(not menu_has(s, key_of("omp:done1"), "copy-branch"), "no branch means no copy-branch")
for _, p in projects do for _, ch in p.sessions do if ch.id == "done1" then ch.branch = "feat/x y" end end end
s.projects[1].sessions[1].branch = "feat/x y"
if s.rows[key_of("omp:done1")] then s.rows[key_of("omp:done1")].ref.branch = "feat/x y" end
check(menu_entry(s, key_of("omp:done1"), "copy-branch") and menu_entry(s, key_of("omp:done1"), "copy-branch").label == "复制分支名", "branch chat offers copy-branch")
check(menu_index(s, key_of("omp:done1"), "copy-branch") == menu_index(s, key_of("omp:done1"), "copy-path") + 1, "copy-branch follows copy-path")
local sub_row_key = "project:1:codex:subp1"
local sub_parent = session("codex:subp1", "subp1", "codex", "父会话", {branch = "sub-br"})
chats[1].branch = "feat/x y"
chats[#chats + 1] = sub_parent
chats[#chats + 1] = session("codex:subc1", "subc1", "codex", "子会话", {parent = "subp1"})
projects[1].sessions = chats
projects[1].count = #chats
s.more["project:1"] = true
fire(s, "refresh"); flush()
local cid = menu_index(s, sub_row_key, "copy-chat-id")
local ts = menu_index(s, sub_row_key, "toggle-subs")
local cp = menu_index(s, sub_row_key, "copy-path")
local cb = menu_index(s, sub_row_key, "copy-branch")
check(ts == 6 and cid == 3 and cp == cid + 1 and cb == cp + 1 and menu_index(s, sub_row_key, "toggle-subs") ~= 4, "non-previewable chat with subs and branch puts copy-path and copy-branch right after copy-chat-id, got cid=" .. tostring(cid) .. " ts=" .. tostring(ts) .. " cp=" .. tostring(cp))
table.remove(chats, #chats); table.remove(chats, #chats)
projects[1].count = 5
s.more["project:1"] = nil
s.sel = key_of("omp:done1")
fire(s, "refresh"); flush()

-- A failed undo offers the same notice again so the user can retry.
s.undo = nil
s.menu = {target = s.sel or key_of("omp:done1"), ids = {"archive"}, selected = "archive"}
s.sel = key_of("omp:done1")
panel.key(s, {name = "enter"}, cx); flush()
local before_undo = s.undo
check(before_undo ~= nil, "setup: notice offered before failing undo")
table.clear(requests)
fail_mutate = "undo failed"
click_undo({actions = {click = "undo"}})
check(s.undo == nil or s.busy, "undo notice is cleared while the retry save is in flight")
flush()
check(s.undo ~= nil and undo_node(s) ~= nil, "a failed undo keeps the undo bar")
table.clear(requests)
local _, retry_btn = undo_bar(s)
click_undo(retry_btn)
flush()
local retry_sent = 0
for _, r in requests do if r.op == "chats-update" and r.archived == false and r.uids and r.uids[1] == "omp:done1" then retry_sent += 1 end end
check(retry_sent == 1 and s.undo == nil, "a second press after failure sends the same payload again and clears the bar on success")
copied_texts = {}
fire(s, "copy-path", fmt.pct(key_of("omp:done1")))
fire(s, "copy-branch", fmt.pct(key_of("omp:done1")))
check(copied_texts[1] == "/tmp/proj" and copied_texts[2] == "feat/x y", "copy actions copy raw path and branch")
local proj_entries = {}
for _, e in menu_entries_of(s, "project:1") do table.insert(proj_entries, if type(e) == "table" then e.id else e) end
local cp_p, cb_p, po_p = menu_index(s, "project:1", "copy-path"), menu_index(s, "project:1", "copy-branch"), menu_index(s, "project:1", "panel-options")
check(cp_p and cb_p and po_p and cb_p == cp_p + 1 and po_p == cb_p + 2 and cp_p > menu_index(s, "project:1", "edit-project…") , "project row offers copy-path and copy-branch right before the last separator: " .. table.concat(proj_entries, ","))
s.git["/tmp/proj"] = {branch = "main b"}
copied_texts = {}
fire(s, "copy-path", fmt.pct("project:1"))
fire(s, "copy-branch", fmt.pct("project:1"))
check(copied_texts[1] == "/tmp/proj" and copied_texts[2] == "main b", "project copy uses first folder and s.git branch")

-- AI 提交… goes through no chat: the backend writes the plan, a dialog shows it, and only its button commits.
do
    check(not menu_has(s, "project:1", "ai-commit…"), "a project without uncommitted files offers no AI commit")
    s.git["/tmp/proj"] = {branch = "main b", dirty = 3}
    local entry = menu_entry(s, "project:1", "ai-commit…")
    check(entry ~= nil and entry.label == "AI 提交…", "uncommitted files add AI 提交… to the project menu")
    local live_before = s.live
    local plan = {token = "t1", branch = "main", model = "mock/commit-1", commits = {
        {subject = "feat(calc): 新增除法", body = "除数由调用方保证不为 0。", files = {"src/calc.py", "tests/test_calc.py"}},
        {subject = "docs: 补充用法", body = "", files = {"README.md"}},
    }, left_out = {{path = ".env.local", reason = "疑似密钥，内容没有发给模型"}}}
    local function start(live_panes)
        if s.confirm then fire(s, "confirm", "cancel") end
        flush()
        fire(s, "live-state", live_panes)
        table.clear(requests); table.clear(toasts); opened = {}
        fire(s, "ai-commit…", fmt.pct("project:1"))
    end
    local function take(op)
        for i, job in pending do if job.payload.op == op then return table.remove(pending, i) end end
    end
    local function button(id)
        for _, b in s.confirm.buttons do if b.id == id then return b end end
    end

    for _, state in {"working", "waiting_input"} do
        start({{key = "omp-done1", state = "idle", here = true, cwd = "/tmp/proj"}, {key = "omp-plain1", state = state, here = true, cwd = "/tmp/proj"}})
        check(s.confirm == nil and #requests == 0 and #toasts == 1 and toasts[1].text == "这个会话还在忙", "while a chat of the project is " .. state .. " it only says so")
    end
    start({
        {key = "omp-done1", state = "idle"},
        {key = "claude --resume c1", state = "idle", here = true},
        {key = "omp-plain1", state = "exited", here = true, cwd = "/tmp/proj"},
        {key = "omp-cut1", state = "idle", here = true, cwd = "/tmp/project-b"},
    })
    check(s.confirm == nil and #requests == 0 and #toasts == 1 and toasts[1].text == "当前标签页没有这个项目的 OMP 会话", "without a running OMP chat of the project in this tab it only says so")

    -- A new chat is in no list until the next index: its folder tells its project.
    local idle = {{key = "omp-done1", state = "working"}, {key = "omp-fresh1", state = "idle", here = true, cwd = "/tmp/proj/src"}}
    start(idle)
    local job = take("commit-plan")
    check(job ~= nil and job.payload.root == "/tmp/proj" and #requests == 1 and #opened == 0, "an idle chat in this tab lets the backend plan; no chat is asked or opened")
    check(dialog_text(s, "commit 模型正在写提交方案…") and button("commit-confirm").disabled == true, "the dialog waits with nothing to confirm")
    fire(s, "confirm", "commit-confirm")
    check(take("commit-apply") == nil, "the disabled button commits nothing")
    job.cb(plan, nil)
    check(s.confirm.title == "提交到 main？" and button("commit-confirm").label == "提交 2 个", "the plan asks before committing, and names the branch")
    for _, text in {"feat(calc): 新增除法", "除数由调用方保证不为 0。", "tests/test_calc.py", "docs: 补充用法", "README.md", ".env.local：疑似密钥，内容没有发给模型", "mock/commit-1"} do
        check(dialog_text(s, text), "the plan shows " .. text)
    end
    check(#requests == 1, "showing a plan commits nothing")
    fire(s, "confirm", "commit-confirm")
    job = take("commit-apply")
    check(job ~= nil and job.payload.root == "/tmp/proj" and job.payload.token == "t1" and job.payload.commits == plan.commits, "confirming sends the plan that was shown")
    s.git_at["/tmp/proj"] = os.time()
    table.clear(requests)
    job.cb({done = 2}, nil)
    check(s.confirm == nil and #toasts == 1 and toasts[1].level == "success" and toasts[1].text == "已提交 2 个", "a finished commit closes the dialog and says how many")
    flush()
    local asked = false
    for _, payload in requests do if payload.op == "git-status" and table.find(payload.roots, "/tmp/proj") then asked = true end end
    check(asked, "the uncommitted badge is read again at once")

    s.git["/tmp/proj"] = {branch = "main b", dirty = 3}
    start(idle)
    job = take("commit-plan")
    fire(s, "confirm", "cancel")
    job.cb(plan, nil)
    check(s.confirm == nil, "a plan that arrives after cancelling opens nothing")

    start(idle)
    take("commit-plan").cb(nil, "Error: OMP 没有可用的 commit 角色模型。")
    check(dialog_text(s, "OMP 没有可用的 commit 角色模型。") and button("commit-confirm") == nil, "a failed plan tells why and offers no commit")

    start(idle)
    take("commit-plan").cb({token = "t2", branch = nullish, model = nullish, commits = {}, left_out = plan.left_out}, nil)
    check(s.confirm.title == "没有改动可提交" and dialog_text(s, ".env.local") and button("commit-confirm") == nil, "a plan without commits only names what it left out")

    start(idle)
    take("commit-plan").cb({token = "t3", branch = nullish, model = "mock/commit-1", commits = {plan.commits[1]}, left_out = {}}, nil)
    check(s.confirm.title == "提交到 游离的 HEAD？" and button("commit-confirm").label == "提交" and not dialog_text(s, "不提交"), "one commit on a detached HEAD says so")
    fire(s, "confirm", "commit-confirm")
    take("commit-apply").cb(nil, "Error: 写好方案后，文件又有改动。")
    check(s.confirm ~= nil and s.busy == false and dialog_text(s, "写好方案后，文件又有改动。"), "a refused plan stays open with the reason")

    start(idle)
    take("commit-plan").cb(plan, nil)
    fire(s, "confirm", "commit-confirm")
    table.clear(toasts)
    take("commit-apply").cb({done = 1, error = "lint failed"}, nil)
    check(s.confirm.title == "只提交了 1 个" and dialog_text(s, "docs: 补充用法") and not dialog_text(s, "feat(calc)") and dialog_text(s, "lint failed"), "a commit refused halfway names what is left and why")
    check(button("commit-confirm") == nil and #toasts == 1 and toasts[1].level == "error", "and it cannot be confirmed twice")
    fire(s, "confirm", "cancel"); flush()
    fire(s, "live-state", live_before)
    s.git["/tmp/proj"] = {branch = "main b"}
end

fire(s, "mode", "settings"); flush()
settings.project_order = {"project:1"}
s.settings.project_order = {"project:1"}
s.settings.project_sort = "updated"
local found_sort = false
for _, n in nodes(s) do if n.props.text == "自动排序" then found_sort = true end end
check(found_sort and text_in(s, "最近消息") and text_in(s, "创建时间"), "settings shows 自动排序 with 最近消息 and 创建时间")
check(text_in(s, "已手动排序。在面板选项里恢复自动排序后生效。"), "project_order description mentions manual order")
s.settings.project_order = nil
check(text_in(s, "没有手动拖动时，项目按这个顺序排列。"), "default sort description")
table.clear(requests)
fire(s, "project-sort", "created")
check(s.settings.project_sort == "created", "project-sort updates optimistically")
local sort_req = last_request("settings-update")
check(sort_req ~= nil and sort_req.project_sort == "created", "project-sort sends settings-update project_sort")
flush()
table.clear(requests)
fail_mutate = "sort down"
fire(s, "project-sort", "updated")
flush()
check(s.settings.project_sort == "created", "failed sort save restores the previous value")
s.settings_focus = "sort"
s.settings.project_sort = "updated"
table.clear(requests)
panel.key(s, {name = "right"}, cx)
check(s.settings.project_sort == "created", "Right on sort chooses 创建时间")
flush()
panel.key(s, {name = "enter"}, cx)
check(s.settings.project_sort == "updated", "Enter on sort toggles the value")
flush()

local has_recent_copy = false
for _, n in nodes(s) do if n.props and n.props.actions and n.props.actions.click == "shortcut-copy=recent" then has_recent_copy = true end end
check(has_recent_copy and text_in(s, "最近的会话"), "settings lists 最近的会话 with a copy button")
copied_texts = {}
fire(s, "shortcut-copy", "recent")
check(copied_texts[#copied_texts] == "plugin.tern-projects-zh.recent", "shortcut-recent copies the action id")
s.sel = "project:1"
s.undo = {text = "x", payload = {op = "root-unhide", root = "/x"}}
fire(s, "mode", "projects"); flush(); local found_text, busy_btn = undo_bar(s)
s.busy = true
click_undo(busy_btn)
check(s.undo ~= nil, "undo pressed while busy keeps its notice")
s.busy = false
check(found_text == "x", "notice text present")

-- Task 5: number keys open the numbered root chats; dropped folders start a project.
local input_mod = modules.input
local function encode_drop(paths)
    local out = {}
    for _, p in paths do table.insert(out, (string.gsub(p, "([\\ %'%(%)%[%]])", "\\%1"))) end
    return table.concat(out, " ")
end
local brief_w = input_mod.dropped_paths("C:\\\\Users\\\\a\\\\probe\\ folder2 C:/x")
check(#brief_w == 2 and brief_w[1] == "C:\\Users\\a\\probe folder2" and brief_w[2] == "C:/x", "brief literal escaped Windows string gives the two expected paths")
local win_raw = encode_drop({"C:\\Users\\a\\probe folder2", "C:/x"})
local w_exact = input_mod.dropped_paths(win_raw)
check(#w_exact == 2 and w_exact[1] == "C:\\Users\\a\\probe folder2" and w_exact[2] == "C:/x", "escaped Windows path gives two paths, got " .. tostring(w_exact[1]) .. " / " .. tostring(w_exact[2]) .. " from " .. win_raw)
local p2 = input_mod.dropped_paths("/home/a/b\\'c\\ \\(d\\)\\ 中文")
check(#p2 == 1 and p2[1] == "/home/a/b'c (d) 中文", "escaped POSIX path with Chinese is one path")
check(#input_mod.dropped_paths("hello world") == 0, "plain words without absolute roots give no dropped paths")
check(#input_mod.dropped_paths("foo/bar rel/baz") == 0, "relative paths are dropped")
local many = {}
for i = 1, 25 do table.insert(many, "/tmp/d" .. tostring(i)) end
check(#input_mod.dropped_paths(table.concat(many, " ")) == 20, "dropped_paths caps at 20 paths")
local cwin = input_mod.dropped_paths(encode_drop({"C:\\a b\\c"}))
check(#cwin == 1 and cwin[1] == "C:\\a b\\c", "dropped_paths parses Windows backslash path")
local unc = input_mod.dropped_paths(encode_drop({"\\\\server\\share\\a b"}))
check(#unc == 1 and unc[1] == "\\\\server\\share\\a b", "dropped_paths accepts an escaped UNC share path, got " .. tostring(unc[1]))

local function key_spans(props)
    local out = {}
    if props and type(props.value) == "table" then
        for _, sp in props.value do
            if type(sp) == "table" and sp.props and sp.props.class == "key" then table.insert(out, sp) end
        end
    end
    return out
end

do
    local many_chats = {}
    for i = 1, 12 do
        table.insert(many_chats, session("omp:n" .. tostring(i), "n" .. tostring(i), "omp", "会话" .. tostring(i), {
            updated_ms = 1000 - i, resume = {command = "omp --resume n" .. tostring(i)},
        }))
    end
    table.insert(many_chats, 2, session("omp:subn1", "subn1", "omp", "子1", {parent = "n1"}))
    local saved_chats, saved_count = {}
    for i, c in chats do saved_chats[i] = c end
    saved_count = projects[1].count
    table.clear(chats)
    for _, c in many_chats do table.insert(chats, c) end
    projects[1].count = 12
    local s_old = s
    kv["tpzh-expanded-folders"] = {["project:1"] = true, ["subs:omp:n1"] = true}
    local ns = panel.init(cx, {"projects", "/tmp/proj"}, nil)
    flush()
    s = ns
    ns.more["project:1"] = true
    ns.expanded["project:1"] = true; ns.expanded["subs:omp:n1"] = true
    panel.event(ns, {ev = "action", act = "mode", value = "projects"}, cx); flush()

    local k1 = key_spans(item(ns, key_of("omp:n1")))
    check(#k1 == 1 and k1[1].props.text == "1", "first root chat carries leading 1")
    local k2 = key_spans(item(ns, key_of("omp:n2")))
    check(#k2 == 1 and k2[1].props.text == "2", "second root chat carries leading 2")
    local sub_row = nil
    for _, rk in ns.order do
        local r = ns.rows[rk]
        if r.kind == "session" and (r.depth or 0) > 0 then sub_row = rk; break end
    end
    check(sub_row ~= nil and #key_spans(item(ns, sub_row)) == 0, "subagent row has no key number")
    check(#key_spans(item(ns, "project:1")) == 0, "project row has no key number")

    -- Digit 2 opens chat n2 via resume, without toggling subagent fold state.
    local before_open = #opened
    local sub_flag_before = ns.expanded["subs:omp:n1"]
    check(panel.key(ns, {name = "2"}, cx) == true, "pressing 2 is handled in Projects")
    check(#opened == before_open + 1 and string.find(opened[#opened], "tern-projects-zh://resume?", 1, true) == 1, "pressing 2 opens a resume link")
    check(string.find(opened[#opened], "cmd=omp%20--resume%20n2", 1, true) ~= nil, "pressing 2 resumes chat n2, got " .. tostring(opened[#opened]))
    check(ns.expanded["subs:omp:n1"] == sub_flag_before, "digit jump does not fold subagent rows")

    ns.more["project:1"] = nil
    panel.event(ns, {ev = "action", act = "mode", value = "projects"}, cx); flush()
    local before_9 = #opened
    check(panel.key(ns, {name = "9"}, cx) == true and #opened == before_9, "9 with only five numbered chats does nothing and is handled")
    for _, mod in {"ctrl", "alt", "meta"} do
        local b = #opened
        panel.key(ns, {name = "1", [mod] = true}, cx)
        check(#opened == b, mod .. "+1 is not a jump")
    end
    ns.menu = {target = ns.sel or key_of("omp:n1"), ids = {"archive"}, selected = "archive"}
    local bm = #opened
    panel.key(ns, {name = "3"}, cx)
    check(#opened == bm, "with a menu open 3 does not jump")
    ns.menu = nil

    -- Folding the project renumbers away its chats.
    ns.expanded["project:1"] = false
    panel.event(ns, {ev = "action", act = "mode", value = "projects"}, cx); flush()
    check(item(ns, key_of("omp:n1")) == nil, "folded project hides its chat rows")
    ns.expanded["project:1"] = true
    panel.event(ns, {ev = "action", act = "mode", value = "projects"}, cx); flush()
    check(key_spans(item(ns, key_of("omp:n1")))[1].props.text == "1", "unfolding renumbers root chat back to 1")

    -- In Search, 2 types into the query and rows carry no number.
    panel.key(ns, {name = "/"}, cx); flush()
    panel.key(ns, {name = "2", text = "2"}, cx); flush()
    check(string.find(ns.query.text, "2", 1, true) ~= nil, "2 in Search types into the query")
    for _, rk in ns.order do
        if ns.rows[rk].kind == "session" then
            check(#key_spans(item(ns, rk)) == 0, "Search session row carries no number")
            break
        end
    end
    s = s_old
    table.clear(chats)
    for i, c in saved_chats do table.insert(chats, c) end
    projects[1].count = saved_count
    kv["tpzh-expanded-folders"] = {["project:1"] = true}
end

-- Folder drop via paste.
local function folders_requests() local out = {} for _, r in requests do if r.op == "folders" then table.insert(out, r) end end return out end
local function folder_jobs()
    local out = {}
    for i = #pending, 1, -1 do
        if pending[i].payload.op == "folders" then table.insert(out, 1, table.remove(pending, i)) end
    end
    return out
end

do
    local ds = panel.init(cx, {"projects", "/tmp/proj"}, nil)
    flush()
    local s = ds
    -- Plain text paste is not handled and sends nothing.
    table.clear(requests); table.clear(pending)
    check(panel.key(ds, {name = "paste", text = "hello world"}, cx) == false and #requests == 0, "pasted plain text is not handled and sends nothing")

    -- Two folders, answered out of order, open one editor named after the first with both folders in order.
    table.clear(requests); table.clear(pending)
    local dtext = encode_drop({"/tmp/foldA", "/tmp/foldB"})
    check(panel.key(ds, {name = "paste", text = dtext}, cx) == true, "paste with two folders is handled")
    local jobs = folder_jobs()
    check(#jobs == 2 and jobs[1].payload.limit == 1 and jobs[2].payload.limit == 1, "one folders request with limit=1 per path")
    jobs[2].cb({path = "/tmp/foldB"}, nil)
    check(ds.editor == nil, "editor waits until all folder answers arrive")
    jobs[1].cb({path = "/tmp/foldA"}, nil)
    check(ds.editor ~= nil and ds.editor.name.text == "foldA" and #ds.editor.folders == 2 and ds.editor.folders[1] == "/tmp/foldA" and ds.editor.folders[2] == "/tmp/foldB",
        "editor opens with first folder's name and both folders in path order")

    -- Refused paths are left out; if none survive, toast 只能用文件夹新建项目.
    ds.editor = nil
    table.clear(pending); table.clear(toasts)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/badA", "/tmp/goodB"})}, cx)
    local j2 = folder_jobs()
    j2[1].cb(nil, "not a directory"); j2[2].cb({path = "/tmp/goodB"}, nil)
    check(ds.editor ~= nil and #ds.editor.folders == 1 and ds.editor.folders[1] == "/tmp/goodB", "refused folder is left out of editor")
    ds.editor = nil
    table.clear(pending); table.clear(toasts)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/bad1", "/tmp/bad2"})}, cx)
    j2 = folder_jobs()
    j2[1].cb(nil, "bad1"); j2[2].cb(nil, "bad2")
    local saw_toast = false
    for _, t in toasts do if t.text == "只能用文件夹新建项目" then saw_toast = true end end
    check(ds.editor == nil and saw_toast, "all refused folders toast 只能用文件夹新建项目 and open no editor")

    -- A second drop before the first answers replaces it.
    ds.editor = nil
    table.clear(pending); table.clear(toasts)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/firstDrop"})}, cx)
    local j_first = folder_jobs()[1]
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/secondDrop"})}, cx)
    local j_second = folder_jobs()[1]
    j_first.cb({path = "/tmp/firstDrop"}, nil)
    check(ds.editor == nil, "superseded drop's answer does not open an editor")
    j_second.cb({path = "/tmp/secondDrop"}, nil)
    check(ds.editor ~= nil and ds.editor.folders[1] == "/tmp/secondDrop", "newest drop opens its editor")

    -- A single folder already in a saved project selects that project's row and toasts.
    ds.editor = nil
    table.clear(pending); table.clear(toasts)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/proj"})}, cx)
    local j_same = folder_jobs()[1]
    j_same.cb({path = "/tmp/proj"}, nil)
    local saw_existing = false
    for _, t in toasts do if t.text == "已有项目包含这个目录" then saw_existing = true end end
    check(ds.editor == nil and ds.sel == "project:1" and saw_existing, "existing project folder selects its row and toasts 已有项目包含这个目录")

    -- Dialog opened before answers: no editor opens.
    ds.editor = nil
    table.clear(pending); table.clear(toasts)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/lateFolder"})}, cx)
    local j_late = folder_jobs()[1]
    ds.confirm = {kind = "x", title = "t", body = {}, buttons = {{id = "cancel", label = "取消"}}, focus = 1}
    j_late.cb({path = "/tmp/lateFolder"}, nil)
    check(ds.editor == nil, "no editor opens when a dialog was opened before answers")
    ds.confirm = nil

    -- Mode change before answers: no editor opens.
    table.clear(pending)
    panel.key(ds, {name = "paste", text = encode_drop({"/tmp/modeFolder"})}, cx)
    local j_mode = folder_jobs()[1]
    ds.mode = "search"
    j_mode.cb({path = "/tmp/modeFolder"}, nil)
    check(ds.editor == nil, "no editor opens when mode changed before answers")
    ds.mode = "projects"
    local _, k2 = pcall(function() return modules.input end)
    check(k2 == modules.input, "module intact")
end

-- Task 6: multi-select of chats, bulk archive and move.
do
    local function mods_click(st, key, act, mods)
        panel.event(st, {ev = "action", id = "main.rows." .. key, act = act or "row", value = fmt.pct(key), mods = mods}, cx)
    end
    local function row_keys_for(st, uid)
        local out = {}
        for _, k in st.order do
            local r = st.rows[k]
            if r.kind == "session" and r.ref.uid == uid then table.insert(out, k) end
        end
        return out
    end
    local function pick_set(st)
        local out = {}
        for uid in st.picked or {} do if st.picked[uid] then table.insert(out, uid) end end
        table.sort(out)
        return out
    end
    local function order_uids(st, uids)
        local wanted, out, seen = {}, {}, {}
        for _, u in uids do wanted[u] = true end
        for _, k in st.order do
            local r = st.rows[k]
            if r.kind == "session" and wanted[r.ref.uid] and not seen[r.ref.uid] then
                seen[r.ref.uid] = true
                table.insert(out, r.ref.uid)
            end
        end
        return out
    end
    local function same_list(a, b)
        if #a ~= #b then return false end
        for i = 1, #a do if a[i] ~= b[i] then return false end end
        return true
    end
    local function menu_id_list(st, key)
        local out = {}
        for _, e in menu_entries_of(st, key) do table.insert(out, if type(e) == "table" then e.id else e) end
        return out
    end

    local saved_chats = {}
    for i, c in chats do saved_chats[i] = c end
    local saved_count = projects[1].count
    table.insert(chats, session("codex:subp1", "subp1", "codex", "带子代理的会话", {resume = {command = "codex resume subp1"}}))
    table.insert(chats, session("codex:subc1", "subc1", "codex", "子会话", {parent = "subp1", resume = {command = "codex resume subc1"}}))
    projects[1].count = #chats
    kv["tpzh-expanded-folders"] = {["project:1"] = true}

    local ms = panel.init(cx, {"projects", "/tmp/proj"}, nil)
    flush()
    ms.more["project:1"] = true
    ms.expanded["project:1"] = true
    ms.recent_filter = "all"; ms.recent_scope = "all"
    ms.pinned = {chats[5]} -- claude:c1 also appears in 已置顶
    ms.recent = {chats[5], chats[1]} -- and 最近, twice across sections with project row
    fire(ms, "working", "off") -- rebuilds without reloading the snapshot

    local k_done = key_of("omp:done1")
    local k_cut = key_of("omp:cut1")
    local k_plain = key_of("omp:plain1")
    local k_live = key_of("omp:live1")
    local k_subp = key_of("codex:subp1")
    local k_claude_pin = "pin:claude:c1"
    local k_claude_proj = key_of("claude:c1")
    local k_claude_recent = "recent:claude:c1"
    check(row_keys_for(ms, "claude:c1") and #row_keys_for(ms, "claude:c1") == 3, "fixture claude:c1 has three session rows in three sections")
    check(item(ms, k_plain).actions.click == "row=" .. fmt.pct(k_plain), "plain chat row carries row=<pct key> click action")
    check(item(ms, k_subp).actions.click == "subtoggle=" .. fmt.pct(k_subp), "chat row with subagents keeps subtoggle click action")

    -- Plain click selects and clears picks; ctrl/meta toggle; ctrl on parent picks without unfolding.
    ms.sel = k_done
    mods_click(ms, k_plain, "row", nil)
    check(ms.sel == k_plain and next(ms.picked or {}) == nil, "plain click selects the row and clears picks")
    mods_click(ms, k_done, "row", {"ctrl"})
    check(ms.picked and ms.picked["omp:done1"] == true, "ctrl click picks a chat")
    mods_click(ms, k_done, "row", {"meta"})
    check(ms.picked["omp:done1"] == nil, "meta click toggles a picked chat off")
    local sub_open_before = ms.expanded["subs:codex:subp1"] == true
    mods_click(ms, k_subp, "subtoggle", {"ctrl"})
    check(ms.picked["codex:subp1"] == true and (ms.expanded["subs:codex:subp1"] == true) == sub_open_before, "ctrl on a subagent parent picks it without unfolding")

    -- Shift range from selected chat row when no anchor; both ends included; skips non-chat rows; replaces earlier picks.
    local ai = table.find(ms.order, k_cut)
    local bi = table.find(ms.order, k_plain)
    local expected_range = {}
    for i = ai, bi do local r = ms.rows[ms.order[i]]; if r.kind == "session" then expected_range[r.ref.uid] = true end end
    ms.picked = {["omp:live1"] = true} -- an earlier pick outside the range
    ms.pick_anchor = nil
    ms.sel = k_cut
    mods_click(ms, k_plain, "row", {"shift"})
    local got_range = {}
    for uid in ms.picked do got_range[uid] = true end
    local range_ok = next(got_range) ~= nil
    for u in expected_range do if not got_range[u] then range_ok = false end end
    for u in got_range do if not expected_range[u] then range_ok = false end end
    check(range_ok and got_range["omp:plain1"] == true and got_range["omp:cut1"] == true and got_range["omp:done1"] == nil and got_range["omp:live1"] == nil, "shift click from selected chat row picks the range and replaces earlier picks")
    check(ms.pick_anchor == k_cut or ms.pick_anchor == k_plain, "range records a row key anchor")

    -- Reverse direction from anchor; repeated shift click replaces from the same anchor; without anchor or selected chat row starts at clicked row.
    mods_click(ms, k_done, "row", {"shift"}) -- anchor stays k_cut: range k_done..k_cut replaces k_cut..k_plain
    check(ms.picked["omp:done1"] == true and ms.picked["omp:cut1"] == true and ms.picked["omp:plain1"] == nil, "shift click in reverse direction uses the same anchor and replaces the earlier range")
    check(ms.pick_anchor == k_cut, "repeated shift click keeps the anchor row key")
    mods_click(ms, k_subp, "row", {"shift"})
    check(ms.picked["codex:subp1"] == true and ms.picked["omp:plain1"] == true and ms.picked["omp:done1"] == nil and ms.pick_anchor == k_cut, "shift click forward from same anchor replaces range with anchor-to-new-end")
    ms.sel = "project:1"
    ms.pick_anchor = nil
    mods_click(ms, k_live, "row", {"shift"})
    local only_live = next(ms.picked) ~= nil and ms.picked["omp:live1"] == true
    for _, u in pick_set(ms) do if u ~= "omp:live1" then only_live = false end end
    check(only_live, "shift click without anchor or selected chat row picks from the clicked row")

    -- Picked rows show check icon and 已选择 tooltip in every section listing the chat; picked_chats dedups in list order.
    mods_click(ms, k_done, "row", nil)
    mods_click(ms, k_claude_proj, "row", {"ctrl"})
    mods_click(ms, k_plain, "row", {"ctrl"})
    for _, rk in {k_claude_pin, k_claude_proj, k_claude_recent} do
        local it = item(ms, rk)
        check(it ~= nil and it.icon == "check" and string.find(it.title, " · 已选择", 1, true) ~= nil, "picked chat row shows check icon and 已选择 tooltip: " .. rk)
    end
    check(item(ms, k_done).icon ~= "check" and string.find(item(ms, k_done).title, " · 已选择", 1, true) == nil, "unpicked row has neither check icon nor 已选择")
    check((ms.expanded["subs:codex:subp1"] == true) == sub_open_before, "ctrl clicks did not unfold the subagent parent")

    -- Any pick replaces the dock and closes an open preview.
    fire(ms, "picks-clear")
    ms.sel = k_done
    fire(ms, "preview")
    check(ms.preview ~= nil, "preview open before picking")
    mods_click(ms, k_claude_proj, "row", {"ctrl"})
    mods_click(ms, k_plain, "row", {"ctrl"})
    check(ms.preview == nil, "picking a chat closes an open preview")
    local dview = panel.view(ms, cx).dock
    check(has_text(dock_nodes(ms), "已选 2 个会话"), "picks dock reads 已选 2 个会话")
    check(dview ~= nil and dock_button(ms, "归档") ~= nil and dock_button(ms, "移到项目…") ~= nil and dock_button(ms, "取消选择") ~= nil, "picks dock has 归档, 移到项目… and 取消选择 buttons")

    -- Right-click menu on a picked row with >= 2 picks offers only picks actions; other rows normal menu.
    local bulk_ids = {"picks-archive", "picks-move", "picks-snooze", "-", "picks-delete…", "-", "picks-clear"}
    local bulk_native = table.clone(bulk_ids)
    table.insert(bulk_native, "-"); table.insert(bulk_native, "copy")
    check(same_list(menu_id_list(ms, k_claude_pin), bulk_native) and same_list(menu_id_list(ms, k_plain), bulk_native), "picked row native menu lists the bulk entries plus the standard 复制 entry")
    local pin_menu_entries = menu_entries_of(ms, k_claude_pin)
    local last_menu_entry = pin_menu_entries[#pin_menu_entries]
    check(type(last_menu_entry) == "table" and last_menu_entry.label == "复制", "picked row native menu ends with the row labelled 复制")
    check(menu_entry(ms, k_claude_pin, "picks-archive").label == "归档所选会话" and menu_entry(ms, k_claude_pin, "picks-move").label == "移动所选会话…" and menu_entry(ms, k_claude_pin, "picks-snooze").label == "所选会话稍后提醒…" and menu_entry(ms, k_claude_pin, "picks-clear").label == "取消选择", "bulk menu labels in Chinese")
    check(not menu_has(ms, k_done, "picks-archive") and menu_has(ms, k_done, "resume"), "unpicked row keeps normal menu")
    fire(ms, "actions", fmt.pct(k_claude_pin))
    local m_ids = {}
    for _, id in (ms.menu and ms.menu.ids or {}) do table.insert(m_ids, id) end
    check(same_list(m_ids, bulk_ids), "keyboard menu on picked row also lists only the bulk entries")
    panel.event(ms, {ev = "action", id = "layer.menu.list", act = "menu", value = "picks-clear"}, cx)
    check(next(ms.picked) == nil and ms.menu == nil, "menu picks-clear routes through row_action and clears picks")

    -- Keyboard: x toggles selected chat, Shift+arrows extend range, Esc order, Search behavior.
    ms.sel = k_cut
    check(panel.key(ms, {name = "x"}, cx) == true and ms.picked["omp:cut1"] == true, "x picks the selected chat")
    panel.key(ms, {name = "x"}, cx)
    check(ms.picked["omp:cut1"] ~= true, "x toggles the selected chat off")
    ms.sel = k_done; ms.picked = {}; ms.pick_anchor = nil
    local anchor_i = table.find(ms.order, k_done)
    panel.key(ms, {name = "down", shift = true}, cx)
    check(ms.sel ~= k_done and next(ms.picked) ~= nil and ms.picked["omp:done1"] == true, "Shift+down moves selection and picks from anchor")
    panel.key(ms, {name = "down", shift = true}, cx)
    panel.key(ms, {name = "up", shift = true}, cx)
    local after_up = pick_set(ms)
    check(#after_up >= 1 and #after_up <= 4, "Shift+up extends range back from the anchor, got " .. #after_up)
    -- Esc order: menu/dialog/preview first, then picks, then selection.
    ms.picked = {["omp:done1"] = true}
    ms.preview = {seq = 0, want = "omp:done1", title = "t", agent = "omp"}
    panel.key(ms, {name = "escape"}, cx)
    check(ms.preview == nil and ms.picked["omp:done1"] == true, "Esc closes preview before clearing picks")
    ms.menu = {ids = {"resume"}, selected = "resume"}
    panel.key(ms, {name = "escape"}, cx)
    check(ms.menu == nil and ms.picked["omp:done1"] == true, "Esc closes menu before clearing picks")
    ms.confirm = {kind = "x", title = "t", body = {}, buttons = {{id = "cancel", label = "取消"}}, focus = 1}
    panel.key(ms, {name = "escape"}, cx)
    check(ms.confirm == nil and ms.picked["omp:done1"] == true, "Esc closes dialog before clearing picks")
    ms.sel = k_done
    panel.key(ms, {name = "escape"}, cx)
    check(next(ms.picked) == nil and ms.sel == k_done, "Esc clears picks before selection")
    panel.key(ms, {name = "escape"}, cx)
    check(ms.sel == nil, "second Esc clears selection")

    -- Fix 2: Shift+range from non-chat selection to a non-chat target with no anchor leaves picks untouched.
    ms.picked = {["omp:done1"] = true}
    ms.sel = "h:projects"
    ms.pick_anchor = nil
    mods_click(ms, "h:projects", "row", {"shift"})
    check(ms.picked["omp:done1"] == true and ms.pick_anchor == nil, "range with no chat anchor and non-chat target keeps picks and anchor")
    -- Shift+Down with selection on a project row and no anchor: picks still kept when landing on a non-chat row.
    local found_proj_pair = false
    for i = 1, #ms.order - 1 do
        local k1, k2 = ms.order[i], ms.order[i + 1]
        if ms.rows[k1].kind == "project" and ms.rows[k2].kind == "project" then
            found_proj_pair = true
            ms.sel = k1; ms.pick_anchor = nil; ms.picked = {["omp:done1"] = true}
            panel.key(ms, {name = "down", shift = true}, cx)
            check(ms.sel == k2 and ms.picked["omp:done1"] == true and ms.pick_anchor == nil, "Shift+Down from project row to project row keeps picks and anchor")
            break
        end
    end
    if not found_proj_pair then
        -- Adjacent non-chat rows: header to project row (also non-session -> session nil anchor).
        for i = 1, #ms.order - 1 do
            local k1, k2 = ms.order[i], ms.order[i + 1]
            if ms.rows[k1].kind ~= "session" and ms.rows[k2].kind ~= "session" then
                ms.sel = k1; ms.pick_anchor = nil; ms.picked = {["omp:done1"] = true}
                panel.key(ms, {name = "down", shift = true}, cx)
                check(ms.picked["omp:done1"] == true and ms.pick_anchor == nil, "Shift+Down between non-chat rows keeps picks and anchor")
                break
            end
        end
    end
    ms.picked = {}; ms.pick_anchor = nil

    -- Fix 1: switching to Search (or any mode change) clears picks even if results list the same chat.
    ms.picked = {["omp:done1"] = true}; ms.pick_anchor = key_of("omp:done1"); ms.results = {chats[1]}
    local orig_run_sw = modules.cli.run
    modules.cli.run = function(args, _, cb) if cb then cb({sessions = {chats[1]}, total = 1}, nil) end end
    fire(ms, "mode", "search"); flush()
    modules.cli.run = orig_run_sw
    ms.sel = "search:omp:done1"
    check(next(ms.picked) == nil and ms.pick_anchor == nil and not has_text(dock_nodes(ms), "已选 1 个会话") and ms.rows["search:omp:done1"] ~= nil, "switching to Search clears picks so no picks dock shows for the same chat")
    fire(ms, "mode", "projects"); flush()
    ms.picked = {["omp:done1"] = true}; ms.pick_anchor = key_of("omp:done1")
    fire(ms, "mode", "settings"); flush()
    check(next(ms.picked) == nil and ms.pick_anchor == nil, "change_mode to settings clears picks")
    fire(ms, "mode", "projects"); flush()

    -- Folding the project removes picks with no row anywhere, keeps uids that still have a row (pinned/recent).
    ms.pinned = {chats[5]}
    ms.recent_filter = "all"; ms.recent_scope = "all"
    ms.recent = {chats[5], chats[1]}
    ms.picked = {["omp:done1"] = true, ["omp:live1"] = true, ["claude:c1"] = true}
    ms.pick_anchor = k_live
    ms.expanded["project:1"] = false
    fire(ms, "working", "on")
    check(item(ms, k_live) == nil and ms.picked["omp:live1"] == nil and ms.picked["claude:c1"] == true and ms.picked["omp:done1"] == true and ms.pick_anchor == nil, "rebuild drops picks with no row and keeps uids still listed in pinned or recent sections")
    -- A plain select event still works and clears picks.
    ms.expanded["project:1"] = true
    fire(ms, "working", "off")
    panel.event(ms, {ev = "select", id = "main.rows", item = "main.rows." .. k_done}, cx)
    check(ms.sel == k_done and next(ms.picked) == nil, "plain select event selects the row and clears picks")

    -- In Search only the mouse picks: x types, Shift+arrows do not extend picks, Esc clears picks first.
    local orig_run = modules.cli.run
    modules.cli.run = function(args, _, cb) if cb then cb({sessions = {chats[1], chats[3]}, total = 2}, nil) end end
    fire(ms, "mode", "search"); flush()
    modules.cli.run = orig_run
    local sr_a, sr_b = "search:omp:done1", "search:omp:plain1"
    check(ms.rows[sr_a] ~= nil and ms.rows[sr_b] ~= nil, "search fixture rows exist")
    ms.sel = sr_a; ms.picked = {}; ms.pick_anchor = nil; ms.query.text = ""
    check(panel.key(ms, {name = "x", text = "x"}, cx) == true, "x handled by Search input")
    check(string.find(ms.query.text, "x", 1, true) ~= nil and next(ms.picked) == nil, "in Search x types into the query and does not pick")
    panel.event(ms, {ev = "action", act = "row", id = "main.rows." .. sr_b, value = fmt.pct(sr_b), mods = {"ctrl"}}, cx)
    check(ms.picked["omp:plain1"] == true, "in Search mouse ctrl click picks")
    local sel_before = ms.sel
    panel.key(ms, {name = "down", shift = true}, cx)
    check(ms.sel == sel_before and ms.picked["omp:done1"] == nil, "in Search Shift+arrow does not extend picks")
    panel.key(ms, {name = "escape"}, cx)
    check(next(ms.picked) == nil and ms.mode == "search", "in Search Esc clears picks first without leaving Search")

    -- Bulk archive: list-order uids (visible rows only), clears picks on success, undo restores exact uids.
    fire(ms, "mode", "projects"); flush()
    ms.expanded["project:1"] = true; ms.more["project:1"] = true
    ms.picked = {["omp:plain1"] = true, ["omp:done1"] = true, ["omp:ghost"] = true}
    ms.sel = k_done
    local expected_uids = order_uids(ms, {"omp:done1", "omp:plain1"})
    table.clear(requests); table.clear(pending)
    fire(ms, "picks-archive")
    check(#requests == 1 and requests[1].op == "chats-update" and requests[1].archived == true and same_list(requests[1].uids, expected_uids) and requests[1].uids[3] == nil, "picks-archive sends one chats-update in list order for visible picked uids, got " .. tostring(#requests))
    check(s.busy ~= true and ms.busy == true and next(ms.picked) ~= nil or ms.busy == true and next(ms.picked) ~= nil, "picks stay during in-flight archive")
    -- A second action while busy is dropped without losing picks.
    fire(ms, "picks-archive")
    local count_chats_update = 0
    for _, r in requests do if r.op == "chats-update" then count_chats_update += 1 end end
    check(count_chats_update == 1, "while busy a bulk action sends nothing extra")
    -- Fail this save: picks are kept.
    fail_mutate = "archive failed"
    flush()
    check(next(ms.picked) ~= nil and ms.busy == false, "failed archive keeps picks and clears busy")
    table.clear(requests)
    fire(ms, "picks-archive")
    flush()
    local ok_arch = last_request("chats-update")
    check(ok_arch ~= nil and ok_arch.archived == true and same_list(ok_arch.uids, expected_uids) and next(ms.picked) == nil, "successful archive clears picks")
    local utext, ubtn = undo_bar(ms)
    check(utext == "已归档 " .. tostring(#expected_uids) .. " 个会话" and ubtn ~= nil, "bulk archive undo bar reads 已归档 N 个会话, got " .. tostring(utext))
    table.clear(requests)
    panel.event(ms, {ev = "action", act = "undo"}, cx)
    flush()
    local undo_arch = last_request("chats-update")
    check(undo_arch ~= nil and undo_arch.archived == false and same_list(undo_arch.uids, expected_uids), "undo after bulk archive sends archived=false for exactly the same uids")

    -- More than 200 picked uids (that still have rows? picked_chats only counts rows; build 201 row uids? s.order only has fixture rows).
    -- Build >200 session rows in a fresh fixture via search results so picked_chats sees 201 visible chats.
    local many201 = {}
    for i = 1, 205 do table.insert(many201, session("omp:b" .. tostring(i), "b" .. tostring(i), "omp", "批量" .. tostring(i))) end
    local s_bulk = panel.init(cx, {"projects", "/tmp/proj"}, nil)
    flush()
    local orig_run2 = modules.cli.run
    modules.cli.run = function(args, _, cb) if cb then cb({sessions = many201, total = #many201}, nil) end end
    fire(s_bulk, "mode", "search"); flush()
    modules.cli.run = orig_run2
    for i = 1, 201 do s_bulk.picked[many201[i].uid] = true end
    table.clear(requests); table.clear(pending); table.clear(toasts)
    fire(s_bulk, "picks-archive")
    flush()
    local cap_toast = false
    for _, t in toasts do if t.text == "一次最多处理 200 个会话" then cap_toast = true end end
    local bulk_sent = 0
    for _, r in requests do if r.op == "chats-update" then bulk_sent += 1 end end
    check(bulk_sent == 0 and cap_toast and next(s_bulk.picked) ~= nil, "201 visible picks send nothing and toast 一次最多处理 200 个会话")

    -- Reload dropping a chat removes its uid from picks.
    s_bulk.picked["omp:b1"] = true; s_bulk.picked["omp:b2"] = true
    modules.cli.run = function(args, _, cb) if cb then cb({sessions = {many201[1]}, total = 1}, nil) end end
    panel.event(s_bulk, {ev = "action", act = "reload"}, cx); flush()
    modules.cli.run = orig_run2
    check(s_bulk.picked["omp:b1"] == true and s_bulk.picked["omp:b2"] == nil, "reload drops picks whose chat no longer has a row")

    -- Bulk move: dock opens picker with subtitle '2 个会话' and no current mark; choosing sends one chats-update with uids and assignment.
    table.clear(requests); table.clear(pending)
    fire(ms, "mode", "projects"); flush()
    ms.expanded["project:1"] = true; ms.more["project:1"] = true
    ms.picked = {["omp:plain1"] = true, ["omp:done1"] = true}
    local mv_uids = order_uids(ms, {"omp:done1", "omp:plain1"})
    local mv_dock_btn = dock_button(ms, "移到项目…")
    check(mv_dock_btn ~= nil, "picks dock move button found")
    fire(ms, "picks-move")
    check(ms.picker ~= nil and ms.picker.kind == "move" and ms.picker.subtitle == "2 个会话" and #ms.picker.current == 0, "picks-move opens picker with subtitle 2 个会话 and no current mark")
    flush() -- choices snapshot
    -- choose the first project item (not automatic/none)
    local chosen_proj = nil
    for _, it in ms.picker.items do if it.group == "项目" then chosen_proj = it; break end end
    check(chosen_proj ~= nil, "move picker loaded project items")
    ms.picker.selected = chosen_proj.id
    table.clear(requests); table.clear(pending)
    panel.event(ms, {ev = "action", id = "picker:move", act = "choose"}, cx)
    check(ms.busy == true and next(ms.picked) ~= nil, "bulk move keeps picks until save succeeds")
    flush()
    local mv_req = last_request("chats-update")
    check(mv_req ~= nil and same_list(mv_req.uids, mv_uids) and mv_req.assignment ~= nil and tostring(mv_req.assignment.project_id) == tostring(chosen_proj.id) and mv_req.uid == nil, "bulk move sends one chats-update with uids and assignment")
    check(next(ms.picked) == nil and ms.picker == nil, "bulk move clears picks and picker after success")

    -- Moving one chat from its row menu keeps title line and current mark, sends chats-update with one uid.
    ms.picked = {["omp:done1"] = true, ["omp:plain1"] = true}
    -- One chat from row menu while other chats are picked must move only that row's chat.
    local mv_row = key_of("claude:c1")
    ms.sel = mv_row
    ms.menu = {target = mv_row, ids = {"move-to-project…"}, selected = "move-to-project…"}
    panel.key(ms, {name = "enter"}, cx)
    check(ms.picker ~= nil and ms.picker.subtitle == "Claude 会话", "single row move keeps chat title subtitle")
    -- single chat has no assignment -> current is 'automatic'
    check(same_list(ms.picker.current, {"automatic"}) and ms.picker.selected == "automatic", "single row move keeps current mark")
    ms.picker.selected = "none"
    table.clear(requests); table.clear(pending)
    panel.event(ms, {ev = "action", id = "picker:move", act = "choose"}, cx)
    flush()
    local one_mv = last_request("chats-update")
    check(one_mv ~= nil and same_list(one_mv.uids, {"claude:c1"}) and one_mv.assignment ~= nil and one_mv.assignment.mode == "none", "single row move sends chats-update with its one uid")
    check(next(ms.picked) ~= nil, "moving one chat from row menu does not touch unrelated picks")

    -- Dock figures and their timer keep working while picks dock is shown.
    ms.live = {{key = "omp-live1-pane", state = "working", here = true}}
    ms.live_hist["omp-live1-pane"] = {{t = os.time() - 10, state = "working"}}
    ms.ascii = true
    ms.sel = k_live
    ms.picked = {["omp:done1"] = true}
    local fig_dock = panel.view(ms, cx).dock
    check(fig_dock ~= nil and has_text(dock_nodes(ms), "已选 1 个会话"), "picks dock replaces the chat dock even for a live chat")
    local period_ok = pcall(function() return #ms.live >= 1 end)
    ms.live = {}
    check(period_ok, "dock figures live state untouched by picks dock")

    -- Settings help entries.
    fire(ms, "mode", "settings"); flush()
    local found_x, found_shift = false, false
    for _, n in nodes(ms) do
        if n.props.text == "选中或取消选中会话" then found_x = true end
        if n.props.text == "扩大选择范围" then found_shift = true end
    end
    check(found_x and found_shift, "settings help lists 选中或取消选中会话 and 扩大选择范围")

    table.clear(chats)
    for i, c in saved_chats do table.insert(chats, c) end
    projects[1].count = saved_count
    kv["tpzh-expanded-folders"] = {["project:1"] = true}
end

fire(s, "mode", "settings"); flush()
local found_jump_help = false
for _, n in nodes(s) do if n.props.text == "打开编号 1–9 的会话" then found_jump_help = true end end
check(found_jump_help, "settings help lists 打开编号 1–9 的会话")

-- Task 7: 稍后提醒 ------------------------------------------------------------
local function same_ids(a, b) if #a ~= #b then return false end for i, v in a do if b[i] ~= v then return false end end return true end
local function labels_of(times) local out = {} for _, t in times do table.insert(out, t.label) end return table.concat(out, "|") end
local function local_ts(y, m, day, hour, min)
    local raw = os.time({year = y, month = m, day = day, hour = hour, min = min or 0, sec = 0})
    local d = os.date("*t", raw)
    local off = os.time({year = d.year, month = d.month, day = d.day, hour = d.hour, min = d.min, sec = d.sec}) - raw
    return raw - off
end
local wed10 = local_ts(2026, 12, 23, 10) -- Wednesday 10:00 local
local wd = os.date("*t", wed10)
local function day_at(days, hour, min) return local_ts(wd.year, wd.month, wd.day + days, hour, min) end
local r1 = fmt.reminder_times(wed10)
check(labels_of(r1) == "1 小时后|3 小时后|今天 18:00|明天 09:00|下周一 09:00", "reminder times at Wednesday 10:00: " .. labels_of(r1))
check(r1[3].at == day_at(0, 18) and r1[4].at == day_at(1, 9) and r1[5].at == day_at(5, 9), "reminder at values match wall times")
local r17 = fmt.reminder_times(day_at(0, 17, 30))
check(string.find(labels_of(r17), "今天 18:00", 1, true) == nil, "今天 18:00 absent from 17:00 on")
local rsun = fmt.reminder_times(local_ts(2026, 12, 27, 10))
check(string.find(labels_of(rsun), "下周一", 1, true) == nil, "下周一 09:00 absent on Sunday")
local at_mon
for _, t in fmt.reminder_times(day_at(5, 12)) do if t.label == "下周一 09:00" then at_mon = t.at end end -- Monday 2026-12-28
check(at_mon == day_at(12, 9), "下周一 is seven days away on Monday")
for _, base in {wed10, day_at(0, 17)} do
    for _, t in fmt.reminder_times(base) do check(t.at > base and t.at % 60 == 0, "every reminder time is after now and a whole minute") end
end
check(fmt.clock(day_at(0, 15, 30) * 1000, wed10) == "今天 15:30", "fmt.clock today: " .. fmt.clock(day_at(0, 15, 30) * 1000, wed10))
check(fmt.clock(day_at(1, 9) * 1000, wed10) == "明天 09:00", "fmt.clock tomorrow: " .. fmt.clock(day_at(1, 9) * 1000, wed10))
check(fmt.clock(local_ts(2026, 12, 28, 9) * 1000, wed10) == "12月28日 09:00", "fmt.clock later date: " .. fmt.clock(local_ts(2026, 12, 28, 9) * 1000, wed10))

local function plain_text(v)
    if type(v) == "string" then return v end
    if type(v) == "table" then
        local out = {}
        for _, sp in v do if sp.props and sp.props.text then table.insert(out, sp.props.text) elseif sp.props then for _, ch in sp.children or {} do if ch.props and ch.props.text then table.insert(out, ch.props.text) end end end end
        return table.concat(out)
    end
    return ""
end
local function native_ids(s, key) local out = {} for _, e in menu_entries_of(s, key) do if type(e) == "table" then table.insert(out, e.id) end end return out end
local function find_snooze_btn(s)
    for _, n in nodes(s) do
        if n.kind == "button" and (n.props.title == "展开" or n.props.title == "收起") and n.props.actions and string.find(n.props.actions.click, "snoozed", 1, true) then return n.props end
    end
end
local function menu_ids_arr(s)
    local out = {}
    for _, id in (s.menu and s.menu.ids or {}) do table.insert(out, id) end
    return table.concat(out, ",")
end
local function short_clock(ms)
    local d = os.date("*t", math.floor(ms / 1000))
    local n = os.date("*t", os.time())
    local tmr = os.date("*t", local_ts(n.year, n.month, n.day + 1, 12))
    local hm = string.format("%02d:%02d", d.hour, d.min)
    if d.year == n.year and d.month == n.month and d.day == n.day then return hm end
    if d.year == tmr.year and d.month == tmr.month and d.day == tmr.day then return "明天 " .. hm end
    return string.format("%d月%d日", d.month, d.day)
end
kv["tpzh-show-snoozed"] = nil
local snz_chat = session("omp:snz1", "snz1", "omp", "稍后提醒会话", {snooze_until_ms = (os.time() + 7200) * 1000, resume = {command = "omp --resume snz1"}})
snoozed_list = {snz_chat}
local ss = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(ss.show_snoozed ~= true, "稍后提醒 section is closed by default")
local sh_row = ss.rows["h:snoozed"]
check(sh_row ~= nil and sh_row.ref.label == "稍后提醒" and sh_row.ref.value == "1 会话", "h:snoozed header label and value")
local last_h = nil
for _, k in ss.order do if string.match(k, "^h:") then last_h = k end end
check(last_h == "h:snoozed", "稍后提醒 is the last section, got " .. tostring(last_h))
local sbtn = find_snooze_btn(ss)
check(sbtn ~= nil and sbtn.title == "展开" and sbtn.attrs["aria-expanded"] == "false", "snoozed header button 展开 with aria-expanded")
ss.menu = nil; fire(ss, "panel-options"); flush()
check(string.find(menu_ids_arr(ss), "show-snoozed", 1, true) ~= nil, "panel options offers show-snoozed when snoozed exist: " .. menu_ids_arr(ss))
fire(ss, "show-snoozed")
check(ss.show_snoozed == true and kv["tpzh-show-snoozed"] == true and ss.rows["snooze:omp:snz1"] ~= nil, "show-snoozed opens section, persists KV and adds snooze rows")
local sr_props = item(ss, "snooze:omp:snz1")
check(sr_props ~= nil and string.find(plain_text(sr_props.value), short_clock(snoozed_list[1].snooze_until_ms), 1, true) ~= nil, "snooze row shows short clock time: " .. plain_text(sr_props and sr_props.value))
local has_key_span = false
for _, n in nodes(ss) do
    if n.kind == "item" and n.props.key == "snooze:omp:snz1" then
        for _, ch in n.children or {} do if ch.props and ch.props.class == "key" then has_key_span = true end end
    end
    if type(sr_props and sr_props.value) == "table" then
        for _, sp in sr_props.value do if sp.props and sp.props.class == "key" then has_key_span = true end end
    end
end
check(not has_key_span, "snooze row carries no key number span")
ss.sel = "snooze:omp:snz1"
panel.key(ss, {name = "1"}, cx)
check(ss.sel ~= nil and string.sub(ss.sel, 1, 7) ~= "snooze:", "pressing 1 skips snooze row and selects a non-snoozed chat, got " .. tostring(ss.sel))
check(string.find(sr_props.title, " · 稍后提醒：" .. fmt.clock(snoozed_list[1].snooze_until_ms), 1, true) ~= nil, "snooze row tooltip carries full clock in Projects")

-- Short forms for today (or across midnight), tomorrow and later dates in snoozed section.
local now_d = os.date("*t", os.time())
local tmr_d = os.date("*t", local_ts(now_d.year, now_d.month, now_d.day + 1, 12))
local tmr_ms = local_ts(tmr_d.year, tmr_d.month, tmr_d.day, 0, 48) * 1000
if tmr_ms <= os.time() * 1000 then tmr_ms = local_ts(tmr_d.year, tmr_d.month, tmr_d.day, 1, 0) * 1000 end
local soon_ms = (os.time() + 60) * 1000
snoozed_list = {
    session("omp:snzd", "snzd", "omp", "今天提醒", {snooze_until_ms = soon_ms}),
    session("omp:snzt", "snzt", "omp", "明天提醒", {snooze_until_ms = tmr_ms}),
    session("omp:snzl", "snzl", "omp", "以后提醒", {snooze_until_ms = local_ts(2099, 12, 28, 9) * 1000}),
}
fire(ss, "reload"); flush()
local today_v = plain_text(item(ss, "snooze:omp:snzd").value)
local tmr_v = plain_text(item(ss, "snooze:omp:snzt").value)
local lat_v = plain_text(item(ss, "snooze:omp:snzl").value)
check(today_v == short_clock(soon_ms), "today short form: expected " .. short_clock(soon_ms) .. ", got " .. today_v)
check(tmr_v == short_clock(tmr_ms), "tomorrow short form: expected " .. short_clock(tmr_ms) .. ", got " .. tmr_v)
check(lat_v == "12月28日", "later short form is date only 12月28日, got " .. lat_v)
local sbtn_open = find_snooze_btn(ss)
check(sbtn_open ~= nil and sbtn_open.title == "收起" and sbtn_open.attrs["aria-expanded"] == "true", "open snoozed header button 收起")
fire(ss, "hide-snoozed")
check(ss.show_snoozed == false and kv["tpzh-show-snoozed"] == false and ss.rows["snooze:omp:snz1"] == nil, "hide-snoozed closes section and persists KV")

-- No snoozed chats: no header, no panel-options entry.
snoozed_list = {}
fire(ss, "reload"); flush()
check(ss.rows["h:snoozed"] == nil, "no snoozed header without snoozed chats")
ss.menu = nil; fire(ss, "panel-options")
check(string.find(menu_ids_arr(ss), "snoozed", 1, true) == nil, "panel options omits show-snoozed when none")
ss.menu = nil

-- Snoozed chat whose live entry waits for input appears in 需要你.
snz_chat.snooze_until_ms = os.time() * 1000 + 3600000
ss.snoozed = {snz_chat}
ss.live = {{key = "omp-snz1-pane", state = "waiting_input"}}
panel.view(ss, cx)
ss.sel = nil
-- trigger rebuild through an action that rebuilds
fire(ss, "show-snoozed"); fire(ss, "hide-snoozed")
check(ss.rows["attn:omp:snz1"] ~= nil, "snoozed chat waiting for input appears in 需要你")
ss.live = {}

-- Row menu: snooze… right after mark-unread/mark-read; picker; undo sends null.
snoozed_list = {}
ss.snoozed = {}
fire(ss, "reload"); flush()
ss.picked = {}
local mkey = key_of("omp:plain1")
ss.sel = mkey
local ids = native_ids(ss, mkey)
local m_pos, s_pos
for i, id in ids do if id == "mark-unread" or id == "mark-read" then m_pos = i elseif id == "snooze…" then s_pos = i end end
check(m_pos ~= nil and s_pos == m_pos + 1, "snooze… sits right after mark-unread/mark-read: " .. table.concat(ids, ","))
check(menu_entry(ss, mkey, "snooze…") and menu_entry(ss, mkey, "snooze…").label == "稍后提醒…" and menu_entry(ss, mkey, "snooze…").icon == "clock", "snooze… label and icon")
ss.snoozed = {}
fire(ss, "snooze…", fmt.pct(mkey))
check(ss.picker ~= nil and ss.picker.kind == "snooze" and ss.picker.title == "稍后提醒" and ss.picker.subtitle == "完成的", "snooze picker title and chat title subtitle")
check(ss.picker and #ss.picker.items == #fmt.reminder_times(os.time()) and #ss.picker.items >= 4 and ss.picker.state == "ready" and ss.picker.data.bulk == false, "snooze picker ready items and bulk flag")
local found_detail = true
for _, it in ss.picker and ss.picker.items or {} do
    local expect_detail = nil
    if it.label == "1 小时后" or it.label == "3 小时后" then expect_detail = string.sub(fmt.clock(it.data.at * 1000), -5)
    elseif it.label == "下周一 09:00" then expect_detail = string.match(fmt.clock(it.data.at * 1000), "^(%d+月%d+日)") end
    if it.detail ~= expect_detail or it.title ~= fmt.clock(it.data.at * 1000) then found_detail = false end
end
check(found_detail, "picker details: HH:MM for relative labels, date for 下周一, nil for 今天/明天, full clock in tooltip")
table.clear(requests)
ss.picker.selected = ss.picker.items[1].id
local chosen_at = ss.picker.items[1].data.at
for _, r in fmt.reminder_times(os.time()) do if r.label == ss.picker.items[1].label then chosen_at = r.at end end
panel.event(ss, {ev = "action", id = "picker:snooze", act = "choose"}, cx)
flush()
local sreq = last_request("chats-update")
check(sreq ~= nil and same_ids(sreq.uids, {"omp:plain1"}) and sreq.snooze_until_ms == chosen_at * 1000, "choosing snooze time sends chats-update with snooze_until_ms ms")
check(ss.undo ~= nil and ss.undo.text == "已设为" .. fmt.clock(chosen_at * 1000) .. "提醒", "undo bar text after snooze: " .. tostring(ss.undo and ss.undo.text))
table.clear(requests)
fire(ss, "undo"); flush()
local ureq = last_request("chats-update")
check(ureq ~= nil and ureq.snooze_until_ms == nullish and same_ids(ureq.uids, {"omp:plain1"}), "undo of snooze sends null snooze_until_ms for same uids")

-- Undo rules: due chat -> no undo; mixed unread -> no undo; all unread -> restore unread=true and null time.
local function run_snooze_case(row_key, label, checks)
    ss.sel = row_key
    ss.undo = nil
    ss.picker = nil
    ss.busy = false
    table.clear(toasts)
    fire(ss, "snooze…", fmt.pct(row_key))
    check(ss.picker ~= nil and ss.picker.kind == "snooze", "snooze picker opens for " .. label)
    ss.picker.selected = ss.picker.items[1].id
    local at = ss.picker.items[1].data.at
    table.clear(requests)
    panel.event(ss, {ev = "action", id = "picker:snooze", act = "choose"}, cx)
    flush()
    checks(ss, last_request("chats-update"), fmt.clock(at * 1000))
end
chats[4].snooze_until_ms = os.time() * 1000 - 5000 -- due chat
chats[4].unread = false
fire(ss, "reload"); flush()
ss.sel = key_of("omp:live1")
panel.event(ss, {ev = "action", act = "snooze…"}, cx)
check(ss.picker ~= nil and ss.picker.data.undo == "none", "due chat snooze picker marks undo as none")
ss.picker.selected = ss.picker.items[1].id
local due_at_chosen = ss.picker.items[1].data.at
table.clear(toasts)
panel.event(ss, {ev = "action", id = "picker:snooze", act = "choose"}, cx)
flush()
check(ss.undo == nil and toasts[#toasts] ~= nil and toasts[#toasts].text == "已设为" .. fmt.clock(due_at_chosen * 1000) .. "提醒", "due chat snooze offers no undo and toasts 已设为<clock>提醒")
chats[4].snooze_until_ms = nil
chats[3].unread = true
chats[3].snooze_until_ms = nil
chats[4].unread = false
fire(ss, "reload"); flush()
local k3 = key_of("omp:plain1")
ss.sel = k3
ss.picked = {["omp:plain1"] = true, ["omp:live1"] = true}
ss.undo = nil
table.clear(toasts)
fire(ss, "picks-snooze")
ss.picker.selected = ss.picker.items[1].id
table.clear(requests)
panel.event(ss, {ev = "action", id = "picker:snooze", act = "choose"}, cx)
flush()
check(ss.undo == nil and toasts[#toasts] ~= nil and string.sub(toasts[#toasts].text, 1, 9) == "已设为", "mixed unread picks snooze offers no undo and toasts")
ss.picked = {}
-- single unread chat alone: undo restores unread = true and snooze_until_ms = NULL
chats[3].unread = true
fire(ss, "reload"); flush()
run_snooze_case(k3, "single unread", function(st, _, clock_text)
    check(st.undo ~= nil and st.undo.text == "已设为" .. clock_text .. "提醒", "unread chat snooze still offers undo bar")
    table.clear(requests)
    fire(st, "undo"); flush()
    local ur = last_request("chats-update")
    check(ur ~= nil and ur.unread == true and ur.snooze_until_ms == nullish and same_ids(ur.uids, {"omp:plain1"}), "unread chat undo restores unread=true and snooze_until_ms=NULL")
end)
chats[3].unread = nil

-- Future reminder offers unsnooze; due reminder still offers snooze…
chats[2].snooze_until_ms = (os.time() + 3600) * 1000
fire(ss, "reload"); flush()
local fkey = key_of("omp:cut1")
check(not menu_has(ss, fkey, "snooze…") and menu_entry(ss, fkey, "unsnooze") and menu_entry(ss, fkey, "unsnooze").label == "取消稍后提醒", "future reminder offers unsnooze instead of snooze…")
table.clear(requests)
table.clear(toasts)
fire(ss, "unsnooze", fmt.pct(fkey)); flush()
local u2 = last_request("chats-update")
check(u2 ~= nil and u2.snooze_until_ms == nullish and u2.uids[1] == "omp:cut1" and #toasts > 0 and toasts[#toasts].text == "已取消稍后提醒", "unsnooze sends null time and toasts 已取消稍后提醒")
chats[2].snooze_until_ms = os.time() * 1000 - 1000
fire(ss, "reload"); flush()
check(menu_has(ss, fkey, "snooze…") and not menu_has(ss, fkey, "unsnooze"), "due reminder offers snooze…")
chats[2].snooze_until_ms = nil

-- Picks: picks-snooze in dock and menu, subtitle "2 个会话", one request, clears picks.
local pk = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
pk.picked = {["omp:done1"] = true, ["claude:c1"] = true}
check(dock_button(pk, "稍后提醒…") ~= nil and dock_button(pk, "稍后提醒…").node.props.actions.click == "picks-snooze", "picks dock has 稍后提醒… button")
fire(pk, "picks-snooze")
check(pk.picker ~= nil and pk.picker.kind == "snooze" and pk.picker.subtitle == "2 个会话" and pk.picker.data.bulk == true, "picks-snooze picker subtitle 2 个会话 and bulk")
table.clear(requests)
pk.picker.selected = pk.picker.items[1].id
panel.event(pk, {ev = "action", id = "picker:snooze", act = "choose"}, cx)
flush()
local breq = last_request("chats-update")
check(breq ~= nil and #breq.uids == 2 and breq.snooze_until_ms ~= nil and next(pk.picked) == nil, "bulk snooze sends one request for all uids and clears picks")

-- Resume a snoozed chat clears its time through triage.clear_marks.
chats[3].snooze_until_ms = (os.time() + 3600) * 1000
fire(pk, "reload"); flush()
table.clear(requests)
fire(pk, "resume", fmt.pct(key_of("omp:plain1")))
local rreq = nil
for _, q in requests do if q.op == "chats-update" then rreq = q end end
check(rreq ~= nil and rreq.snooze_until_ms == nullish and rreq.unread == false, "resuming a snoozed chat clears its reminder")
chats[3].snooze_until_ms = nil

-- An older undo notice does not survive a later successful change.
do
    local su = panel.init(cx, {"projects", "/tmp/nowhere"}, nil)
    flush()
    su.sel = key_of("omp:done1")
    su.menu = {target = su.sel, ids = {"archive"}, selected = "archive"}; panel.key(su, {name = "enter"}, cx)
    flush()
    check(su.undo ~= nil and undo_node(su) ~= nil, "setup: archive offers an undo notice")
    su.sel = key_of("omp:cut1")
    su.menu = {target = su.sel, ids = {"unsnooze"}, selected = "unsnooze"}
    fire(su, "unsnooze")
    flush()
    check(su.undo == nil and undo_node(su) == nil, "unsnooze after archive clears the old undo bar")
    table.clear(requests)
    check(panel.key(su, {name = "z", ctrl = true}, cx) == false and #requests == 0, "Ctrl+Z after unsnooze sends nothing")
    su.sel = key_of("omp:done1")
    su.menu = {target = su.sel, ids = {"archive"}, selected = "archive"}; panel.key(su, {name = "enter"}, cx); flush()
    su.sel = key_of("omp:cut1")
    su.menu = {target = su.sel, ids = {"archive"}, selected = "archive"}; panel.key(su, {name = "enter"}, cx); flush()
    check(su.undo ~= nil and string.find(su.undo.text, "中断的", 1, true) ~= nil, "archive then archive keeps only the second notice")
    su.undo = nil
end

-- Search tooltip suffix for future reminder.
local fut_ms = (os.time() + 7200) * 1000
local ts_chat = session("omp:ts1", "ts1", "omp", "搜索提醒", {snooze_until_ms = fut_ms})
local saved_run = modules.cli.run
modules.cli.run = function(args, _, cb) if cb then cb({sessions = {ts_chat}, total = 1}, nil) end end
local tsearch = panel.init(cx, {"search", "/tmp/proj"}, nil)
flush()
modules.cli.run = saved_run
local tit = item(tsearch, "search:omp:ts1")
check(tit ~= nil and string.find(tit.title, " · 稍后提醒：" .. fmt.clock(fut_ms), 1, true) ~= nil, "search row tooltip carries 稍后提醒 suffix")

-- Timer: reload with a snoozed chat due in 90s arms one ~90s timer; next reload cancels and stale callback is inert.
local due_at = os.time() + 90
local due_chat = session("omp:due90", "due90", "omp", "九十秒后提醒", {snooze_until_ms = due_at * 1000})
snoozed_list = {due_chat}
local ts2 = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
local function live_snooze_timers(st)
    local out = {}
    for _, t in timers do if not t.cancelled and t.ms >= 85000 and t.ms <= 95000 and t ~= st.fig_timer then table.insert(out, t) end end
    return out
end
local stimers = {}
for _, t in timers do if not t.cancelled and t.ms >= 85000 and t.ms <= 95000 and t ~= ts2.fig_timer then table.insert(stimers, t) end end
check(#stimers == 1 and math.abs(stimers[1].ms - 90500) <= 1500, "one ~90s snooze timer armed on accept, got " .. tostring(#stimers) .. " ms=" .. tostring(stimers[1] and stimers[1].ms))
local first_t = stimers[1]
snoozed_list = {session("omp:due90b", "due90b", "omp", "九十秒后提醒", {snooze_until_ms = (os.time() + 90) * 1000})}
table.clear(pending)
fire(ts2, "reload"); flush()
check(first_t.cancelled == true, "later accepted snapshot cancels previous snooze timer")
local gen_after = ts2.gen
first_t.cb()
flush()
check(ts2.gen == gen_after, "stale snooze timer callback is inert")
local cur_t = ts2.snooze_timer
local gen_before_fire = ts2.gen
cur_t.cb()
flush()
check(ts2.gen > gen_before_fire, "firing current snooze timer reloads")
snoozed_list = nil

-- Permanent deletion: one chat or several, each looked at again right before it goes.
do
    local function dtext(st)
        local out = {}
        for _, n in layer_nodes(st) do if n.props and type(n.props.text) == "string" then table.insert(out, n.props.text) end end
        return table.concat(out, "\n")
    end
    local blocked, deps, targets, failures, contents = {}, {}, {}, {}, {}
    local sources, held = {}, {}
    local version, log = 0, {}
    local orig = modules.cli.request
    modules.cli.request = function(payload, cb, ...)
        if payload.op == "delete-preview" then
            version += 1
            local agent, id = string.match(payload.uid, "^([^:]+):(.+)$")
            local answer = {uid = payload.uid, agent = agent, source = agent .. ":" .. (sources[payload.uid] or "/tmp/omp/" .. id .. ".jsonl"), source_version = contents[payload.uid] or "w1", version = "v" .. tostring(version), targets = targets[payload.uid] or {"file:" .. id}, dependent_ids = deps[payload.uid] or {}, blocked_reason = blocked[payload.uid] or nullish}
            if held[payload.uid] and held[payload.uid](answer) then answer.open = true; answer.blocked_reason = "这个会话正在 OMP 里运行，先关闭它再删除" end
            cb(answer, nil)
        elseif payload.op == "delete" then
            table.insert(log, payload.uid .. "@" .. payload.expected_version)
            local err = table.remove(failures, 1)
            if err and err ~= "" then cb(nil, err) else
                local uids = {payload.uid}
                for _, id in deps[payload.uid] or {} do table.insert(uids, "omp:" .. id) end
                cb({ok = true, deleted_uids = uids}, nil)
            end
        else return orig(payload, cb, ...) end
    end
    local ds = panel.init(cx, {"projects", "/tmp/proj"}, nil); flush()
    ds.expanded["project:1"] = true; ds.more["project:1"] = true
    fire(ds, "reload"); flush()
    local function pick(...) ds.picked = {}; for _, uid in {...} do ds.picked[uid] = true end; table.clear(log); table.clear(toasts); fire(ds, "picks-delete…") end

    blocked["claude:c1"] = "正在运行"
    check(dock_button(ds, "永久删除…") == nil, "one selected chat keeps its own dock")
    pick("omp:done1", "omp:cut1", "claude:c1")
    check(ds.confirm ~= nil and ds.confirm.title == "永久删除 2 个会话？" and #log == 0, "the dialog counts what can go and deletes nothing yet")
    check(string.find(dtext(ds), "Claude 会话：正在运行", 1, true) ~= nil, "the dialog names the chat that stays and why")
    fire(ds, "confirm", "cancel")
    check(ds.confirm == nil and #log == 0, "cancelling deletes nothing")

    pick("omp:done1", "omp:cut1")
    failures = {"Chat or owned source data changed; obtain a fresh deletion preview and confirm again"}
    fire(ds, "confirm", "delete-confirm")
    check(ds.busy == true and #log == 1, "a voided preview waits before the next look")
    timers[#timers].cb(); flush()
    check(#log == 3 and log[1] ~= log[2] and string.match(log[2], "^[^@]+") == string.match(log[1], "^[^@]+"), "the same chat is retried with a fresh preview, then the next one goes")
    check(ds.confirm == nil and ds.busy == false and toasts[#toasts].text == "已永久删除 2 个会话", "success closes the dialog and says how many went")

    deps["omp:done1"] = {"plain1"}
    pick("omp:done1", "omp:plain1")
    check(ds.confirm.title == "永久删除 1 个会话？" and string.find(dtext(ds), "还会删除 1 个子代理或派生会话。", 1, true) ~= nil, "a chat that goes with another is listed once")
    fire(ds, "confirm", "delete-confirm"); flush()
    check(#log == 1, "and deleted once")
    deps["omp:done1"] = nil

    pick("omp:done1", "omp:cut1")
    targets["omp:cut1"] = {"file:cut1", "file:new-child"}
    fire(ds, "confirm", "delete-confirm"); flush()
    check(#log == 1 and ds.confirm ~= nil and ds.confirm.title == "1 个会话没有删除" and string.find(dtext(ds), "中断的：确认后会话内容有变化", 1, true) ~= nil, "a chat that would now remove more than was confirmed stays")
    fire(ds, "confirm", "cancel")
    targets["omp:cut1"] = nil

    pick("omp:done1", "omp:cut1")
    contents["omp:cut1"] = "w2"
    fire(ds, "confirm", "delete-confirm"); flush()
    check(#log == 1 and ds.confirm ~= nil and string.find(dtext(ds), "中断的：确认后会话内容有变化", 1, true) ~= nil, "a chat written to after the confirmation stays")
    fire(ds, "confirm", "cancel")
    contents["omp:cut1"] = nil

    ds.picked = {}; table.clear(log)
    fire(ds, "delete-permanently…", fmt.pct("project:1:omp:done1"))
    check(ds.confirm ~= nil and ds.confirm.title == "永久删除该会话？", "one chat keeps its own dialog")
    failures = {"disk failed"}
    fire(ds, "confirm", "delete-confirm"); flush()
    check(#log == 1 and ds.busy == false and ds.confirm ~= nil and ds.confirm.error == "Disk failed", "a failure stays in the dialog")
    fire(ds, "confirm", "delete-confirm"); flush()
    check(#log == 2 and ds.confirm == nil and toasts[#toasts].text == "会话已永久删除", "a second try closes it")

    -- A chat that is open: its panes close first, then it goes, and no sidebar stays on it.
    local KIND = "tern-projects-zh.panel"
    local function tab(id, ...)
        local blocks = {}
        for _, b in {...} do
            table.insert(blocks, {id = b[1], program = b[2] or "pwsh.exe"})
            table.insert(listing.panes, {pane = b[1], program = b[2] or "pwsh.exe", args = b[4] or {}, omp_session_file = b[3] or nullish})
        end
        return {id = id, blocks = blocks}
    end
    local function runs(pane) for _, p in listing.panes do if p.pane == pane then return true end end return false end
    local function lists(st, uid) for _, row in st.rows do if row.kind == "session" and row.ref.uid == uid then return true end end return false end
    local function wait_over() for i = #timers, 1, -1 do if timers[i].ms == 400 then local t = table.remove(timers, i); t.cb(); return true end end return false end
    local function open_dialog(uid) table.clear(log); table.clear(closed); table.clear(toasts); fire(ds, "delete-permanently…", fmt.pct("project:1:" .. uid)) end
    local function button() return ds.confirm.buttons[2] and ds.confirm.buttons[2].id .. "/" .. ds.confirm.buttons[2].label end

    pane_list = {{pane = 1}, {pane = 2}}
    local cx2 = table.clone(cx); cx2.pane = 2
    local far = panel.init(cx2, {"projects", "/tmp/proj"}, nil); flush()
    far.expanded["project:1"] = true; far.more["project:1"] = true; fire(far, "reload"); flush()
    listing.panes = {}
    listing.sessions = {{tabs = {
        tab(10, {1, KIND}, {11, nil, "\\tmp\\omp/done1.jsonl"}),
        tab(20, {2, KIND}, {21, nil, "/tmp/omp/cut1.jsonl"}),
    }}}
    local letting_go = 1
    held["omp:done1"] = function()
        if runs(11) then return true end
        contents["omp:done1"] = "written on exit"
        letting_go -= 1
        return letting_go >= 0
    end
    for _, st in {ds, far} do
        st.sel = "project:1:omp:done1"
        st.heat.old = {}
        st.preview = {seq = 0, title = "有摘要", agent = "omp", want = "omp:done1", data = {turns = {}}}
    end
    ds.picked = {["omp:done1"] = true}; far.expanded["subs:omp:done1"] = true
    open_dialog("omp:done1")
    check(button() == "delete-confirm/关闭并永久删除" and string.find(dtext(ds), "这个会话正在打开", 1, true) ~= nil, "an open chat can be deleted, and the dialog says its pane closes")
    fire(ds, "confirm", "cancel")
    check(#closed == 0 and #log == 0, "cancelling closes no pane")
    ds.picked = {["omp:done1"] = true}
    open_dialog("omp:done1")
    fire(ds, "confirm", "delete-confirm")
    check(table.concat(closed, " ") == "11" and #log == 0 and ds.busy == true, "the pane closes before anything is deleted")
    check(wait_over() and #log == 1 and toasts[#toasts].text == "会话已永久删除", "once OMP lets go the chat goes, with what it wrote on the way out")
    check(ds.confirm == nil and ds.busy == false, "and the dialog closes")
    for name, st in {own = ds, other = far} do
        check(not lists(st, "omp:done1"), name .. " sidebar no longer lists the chat")
        check(st.sel ~= nil and st.rows[st.sel] ~= nil and st.rows[st.sel].ref.uid ~= "omp:done1", name .. " sidebar selects another row")
        check(st.preview.want ~= "omp:done1", name .. " drawer leaves the chat")
        check(st.heat.old == nil, name .. " activity figure counts again")
        check(st.expanded["subs:omp:done1"] == nil and not st.picked["omp:done1"], name .. " sidebar keeps no mark of it")
    end
    check(table.concat(closed, " ") == "11 1" and #listing.sessions[1].tabs == 1, "the emptied tab closes, so Tern shows the next one")
    flush(); held["omp:done1"] = nil; contents["omp:done1"] = nil

    held["omp:cut1"] = function() return runs(21) end
    open_dialog("omp:cut1"); fire(ds, "confirm", "delete-confirm")
    check(#log == 1 and table.concat(closed, " ") == "21" and #listing.sessions[1].tabs == 1, "the last tab of a session stays, empty but for its sidebar")
    flush(); held["omp:cut1"] = nil

    -- A subagent opened on its own: its path names its parent's id, not its own.
    listing.panes = {}
    listing.sessions = {{tabs = {tab(30, {31, nil, "/tmp/omp/done1.jsonl"}), tab(40, {41, nil, "/tmp/omp/done1/Echo.jsonl"}), tab(50, {51, nil, "/tmp/omp/done10.jsonl"})}}}
    sources["omp:plain1"] = "/tmp/omp/done1/Echo.jsonl"
    held["omp:plain1"] = function() return runs(41) end
    open_dialog("omp:plain1"); fire(ds, "confirm", "delete-confirm")
    check(#log == 1 and table.concat(closed, " ") == "41", "deleting a subagent closes its own pane, not its parent's")
    flush(); sources["omp:plain1"] = nil; held["omp:plain1"] = nil
    table.insert(listing.sessions[1].tabs, tab(40, {41, nil, "/tmp/omp/done1/Echo.jsonl"}))
    open_dialog("omp:done1"); fire(ds, "confirm", "delete-confirm")
    table.sort(closed)
    check(#log == 1 and table.concat(closed, " ") == "31 41", "deleting the parent closes both, and no pane of a similar name")
    flush()

    held["omp:done1"] = function() return true end
    open_dialog("omp:done1")
    check(button() == "archive-instead/改为归档" and string.find(dtext(ds), "没有找到运行它的 Tern 窗格", 1, true) ~= nil and #closed == 0, "a chat open outside Tern stays, and the dialog says why")
    fire(ds, "confirm", "cancel")

    listing.panes = {}
    listing.sessions = {{tabs = {tab(60, {61, nil, "/tmp/omp/cut1.jsonl"}), tab(70, {71})}}}
    held["omp:cut1"] = function() return runs(61) end
    table.clear(closed)
    pick("omp:done1", "omp:cut1", "omp:plain1")
    check(ds.confirm.title == "永久删除 2 个会话？" and string.find(dtext(ds), "其中 1 个正在打开", 1, true) ~= nil and string.find(dtext(ds), "没有找到运行它的 Tern 窗格", 1, true) ~= nil, "several at once: open ones go too, unreachable ones are named")
    close_fails = "拒绝访问"
    fire(ds, "confirm", "delete-confirm")
    check(#log == 1 and ds.confirm.title == "1 个会话没有删除" and string.find(dtext(ds), "无法关闭运行它的窗格：拒绝访问", 1, true) ~= nil, "a chat whose pane does not close is kept")
    fire(ds, "confirm", "cancel"); flush(); close_fails = nil
    held = {}; pane_list = {{pane = 1}}
    modules.cli.request = orig
end

-- A sidebar no window shows rests: it neither repaints nor refreshes until it is shown.
do
    local renders = 0
    local rcx = table.clone(cx)
    rcx.render = function() renders += 1 end
    table.clear(timers)
    local rs = panel.init(rcx, {"projects", "/tmp/proj"}, nil); flush()
    local tick
    for _, t in timers do if t.ms == 120000 then tick = t end end
    local function send(act, value) panel.event(rs, {ev = "action", id = "main", act = act, value = value}, rcx) end
    send("live-state", {{key = "omp-live1", state = "working"}})
    rs.fig_timer.cb() -- the index run's own fast timer ends here
    check(rs.fig_timer.ms == 1000, "a shown sidebar repaints each second while a chat runs")
    send("shown", "1 a"); send("shown", "0 a")
    local loop = rs.fig_timer
    renders = 0
    loop.cb()
    send("live-state", {{key = "omp-live1", state = "waiting_input"}})
    check(renders == 0 and rs.fig_timer == nil, "a hidden sidebar does not repaint")
    table.clear(requests); table.clear(timers)
    tick.cb(); flush()
    check(#requests == 0 and #timers == 1 and timers[1].ms == 120000, "nor refresh, but its clock goes on")
    send("shown", "1 b"); flush()
    check(renders > 0 and last_request("snapshot") ~= nil and rs.live[1].state == "waiting_input" and rs.order[1] == "h:attention", "shown again, it catches up at once")
    send("shown", "0 a")
    check(rs.resting == false, "another window still shows it")
    send("shown", "0 b")
    check(rs.resting == true, "no window shows it")
    panel.key(rs, {name = "down"}, rcx)
    check(rs.resting == false, "a key wakes it")
end

-- Windows picks project folders in Explorer's dialog; a failed dialog falls back to the built-in browser.
do
    tern.runtime.os = "windows"
    local ws = panel.init(cx, {"projects", "C:\\work\\app"}, nil); flush()
    local function dialogs()
        local out = {}
        for i = #pending, 1, -1 do
            if pending[i].payload.op == "folder-pick" then table.insert(out, 1, table.remove(pending, i)) end
        end
        return out
    end
    table.clear(requests)
    fire(ws, "create")
    local first = dialogs()
    check(#first == 1 and first[1].payload.path == "C:\\work\\app" and last_request("folders") == nil, "新建项目 opens the dialog in the tab's folder and adds nothing by itself")
    fire(ws, "editor", "cancel")
    table.clear(toasts)
    fire(ws, "create")
    check(#dialogs() == 0 and toasts[1].text == "目录选择窗口已经打开", "an open dialog is not opened twice")
    first[1].cb({path = "D:\\code\\demo"}, nil)
    check(ws.editor.folders[1] == "D:\\code\\demo" and ws.editor.name.text == "demo" and ws.editor.browser == nil, "the chosen folder joins the open form and names it")

    fire(ws, "editor", "add-folder")
    local second = dialogs()
    check(#second == 1 and second[1].payload.path == "D:\\code\\", "添加目录… starts beside the primary folder")
    second[1].cb({path = nullish}, nil)
    check(#ws.editor.folders == 1 and ws.editor.browser == nil, "cancelling the dialog changes nothing")

    fire(ws, "editor", "add-folder")
    dialogs()[1].cb(nil, "error: 当前会话没有可用的桌面")
    check(ws.editor.browser ~= nil and last_request("folders").path == "D:\\code\\", "a failed dialog opens the built-in browser")
    table.clear(pending)

    ws.editor = nil
    fire(ws, "create")
    table.clear(requests)
    dialogs()[1].cb(nil, "error: 当前会话没有可用的桌面")
    check(ws.editor.browser ~= nil and last_request("folders").path == "C:\\work\\app", "a failed dialog for a new project lists the tab's folder")
    table.clear(pending)
    ws.editor = nil
    fire(ws, "create")
    local late = dialogs()[1]
    fire(ws, "editor", "cancel")
    late.cb({path = "D:\\code\\late"}, nil)
    check(ws.editor == nil, "an answer after the form closed is dropped")
    table.clear(pending)
    tern.runtime.os = "linux"
end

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
