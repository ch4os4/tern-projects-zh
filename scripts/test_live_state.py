#!/usr/bin/env python3
"""Exercise live chat state across tabs and sessions, and the remembered sidebar width."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

PRELUDE = r'''
local assertions = 0
local function check(value, message)
    assert(value, message)
    assertions += 1
end
-- Deterministic JSON for payload comparison; `decoded` maps each string back to its table.
local decoded = {}
local function encode(v)
    if type(v) == "table" then
        if #v > 0 or next(v) == nil then
            local parts = {}
            for _, x in v do table.insert(parts, encode(x)) end
            return "[" .. table.concat(parts, ",") .. "]"
        end
        local keys = {}
        for k in v do table.insert(keys, k) end
        table.sort(keys)
        local parts = {}
        for _, k in keys do table.insert(parts, string.format("%q:", k) .. encode(v[k])) end
        return "{" .. table.concat(parts, ",") .. "}"
    elseif type(v) == "string" then return string.format("%q", v) end
    return tostring(v)
end
'''

WINDOW = PRELUDE + r'''
local KIND = "tern-projects-zh.panel"
local hooks, timers, kv, sent, sent2, runs, fail_event, warnings = {}, {}, {}, {}, {}, 0, {}, {}
local link_handlers, toasts, toasts2, prompts, asks, outer_asks, interrupts = {}, {}, {}, {}, {}, {}, {}
local pending_prompt, ask_error, interrupt_error = nil, nil, nil
local commands, picks, pending_pick = {}, {}, nil
local focus_log, focus_error = {}, nil
local keymap = {["ctrl+alt+r"] = {"plugin.tern-projects-zh.recent"}, ["cmd+alt+s"] = {"plugin.tern-projects-zh.projects"}}
tern = {
    runtime = {os = "linux"},
    getenv = function() return nil end,
    on = function(name, fn) hooks[name] = hooks[name] or {}; table.insert(hooks[name], fn) end,
    fire = nil,
    command = function(def) commands[def.id] = def end,
    timer = function(ms, fn) table.insert(timers, {ms = ms, fn = fn}); return {cancel = function() end} end,
    route = {link = function(fn) table.insert(link_handlers, fn) end},
    kv = {get = function(k) return kv[k] end, set = function(k, v) kv[k] = v end},
    json = {encode = function(v) local s = encode(v); decoded[s] = v; return s end, decode = function(v) return v end},
    log = {warn = function(msg) table.insert(warnings, msg) end, info = function() end},
}
-- The idle sweep runs once a minute; `skew` moves the clock instead of waiting.
local skew = 0
local real_os = os
local os = setmetatable({time = function(t) return if t then real_os.time(t) else real_os.time() + skew end}, {__index = real_os})
local function fire(name, ev, cx) for _, fn in hooks[name] or {} do fn(ev, cx) end end
local panes = {
    {pane = 100, block = KIND, tab = 1},
    {pane = 1, tab = 1, focused = true},
    {pane = 200, block = KIND, tab = 2},
    {pane = 2, tab = 2},
}
local agents = {{pane = 1, state = "working"}, {pane = 2, state = "waiting_input"}}
local listing = {
    panes = {{pane = 1, omp_session_file = "/s/omp-aaa.jsonl", cwd = "/a/repo"}},
    sessions = {
        {name = "会话一", tabs = {{id = 1, blocks = {{id = 100, live = true, program = KIND}, {id = 1, live = true, program = "omp", title = "标题一"}}}}},
        {name = "会话二", tabs = {{id = 2, blocks = {{id = 200, live = true, program = KIND}, {id = 2, live = true, program = "claude", args = {"--resume", "bbb"}, title = "标题二"}}}}},
    },
}
local layouts = {}
local created = {}
local focused = 1
local function record_ask(log, pane, text)
    table.insert(log, {pane = pane, text = text})
    if ask_error then error(ask_error) end
end
local cx
cx = {
    session = {
        panes = function() return panes end,
        tabs = function() return {{id = 1, position = 1, cwd = "/a"}, {id = 2, position = 2, cwd = "/b"}, {id = 3, position = 3, cwd = "/c"}} end,
        focused = function() return focused end,
        tab_of = function(_, pane) for _, p in panes do if p.pane == pane then return p.tab end end return nil end,
        layout = function(_, tab) return layouts[tab] end,
        event = function(_, pane, ev)
            if fail_event[pane] and fail_event[pane][ev.act] then error("pane not running") end
            table.insert(sent, {pane = pane, act = ev.act, value = ev.value})
        end,
        close = function() end,
    },
    agents = {
        list = function() return agents end,
        ask = function(_, pane, text) record_ask(outer_asks, pane, text) end,
        interrupt = function(_, pane) table.insert(interrupts, pane); if interrupt_error then error(interrupt_error) end end,
    },
    toast = function(_, level, text, sub) table.insert(toasts, {level = level, text = text, sub = sub}) end,
    prompt = function(_, opts)
        table.insert(prompts, opts)
        return {next = function(_, fn) pending_prompt = fn end}
    end,
    pick = function(_, opts)
        table.insert(picks, opts)
        return {next = function(_, fn) pending_pick = fn end}
    end,
    layout = {
        focus = function(_, pane)
            table.insert(focus_log, pane)
            if focus_error then error(focus_error) end
        end,
    },
    actions = {keys = function() return keymap end},
    settings = {keybinds = function() return {} end},
    new_block = function(_, kind, args, how, opts)
        local id = 300 + #created
        table.insert(created, {kind = kind, how = how, opts = opts})
        table.insert(panes, {pane = id, block = KIND, tab = 3})
        return id
    end,
}
tern.process = {run = function(_, _, cb) runs += 1; cb({status = 0, stdout = listing}, cx) end}
local modules = {
    fmt = (function()
__FMT__
    end)(),
    resume = {command = function(c) return c end},
    ["workspace-agents"] = {start = function() end},
    ["follow-cwd"] = {start = function() end},
}
local function require(path) return assert(modules[string.match(path, "([^/]+)$")], path) end
;(function()
__WINDOW__
end)()

local test_fmt = require("./lib/fmt")
local function fresh_cx(panel_list, event_log)
    return {
        session = {
            panes = function() return panel_list end,
            event = function(_, pane, ev) table.insert(event_log, {pane = pane, act = ev.act, value = ev.value}) end,
        },
        toast = function(_, level, text, sub) table.insert(toasts2, {level = level, text = text, sub = sub}) end,
        agents = {
            ask = function(_, pane, text) record_ask(asks, pane, text) end,
            interrupt = function(_, pane) table.insert(interrupts, pane) end,
        },
    }
end
local function open_link(url, pane)
    assert(#link_handlers >= 1, "window registered a link route")
    return link_handlers[1]({url = url, pane = pane}, cx)
end

local function poll()
    for i, t in timers do
        if t.ms == 2500 then table.remove(timers, i); t.fn(); return end
    end
    error("no poll timer")
end
local function take(act)
    local out = {}
    for _, e in sent do if e.act == act then out[e.pane] = decoded[e.value] end end
    sent = {}
    return out
end
local function entry(list, key) for _, e in list do if e.key == key then return e end end end

poll()
local got = take("live-state")
check(got[100] and got[200], "every sidebar receives live state")
check(entry(got[100], "/s/omp-aaa.jsonl").here == true and entry(got[100], "/s/omp-aaa.jsonl").state == "working", "a chat in the sidebar's own tab is marked here")
check(entry(got[100], "claude --resume bbb").here == nil and entry(got[100], "claude --resume bbb").state == "waiting_input", "a chat in another session reaches the sidebar, not marked here")
check(entry(got[200], "claude --resume bbb").here == true and entry(got[200], "/s/omp-aaa.jsonl").here == nil, "here follows each sidebar's tab")
check(entry(got[100], "/s/omp-aaa.jsonl").cwd == "/a/repo" and entry(got[200], "/s/omp-aaa.jsonl").cwd == nil and entry(got[200], "claude --resume bbb").cwd == nil, "only an OMP chat in the sidebar's own tab carries its folder")
check(entry(got[100], KIND) == nil, "sidebar panes are not listed")
poll()
check(next(take("live-state")) == nil, "an unchanged listing sends nothing")
agents[1].state = "idle"
local before = runs
fire("agent_state", {pane = 1, old = "working", new = "idle"}, cx)
got = take("live-state")
check(runs == before, "a state change does not wait for a poll")
check(got[100] and entry(got[100], "/s/omp-aaa.jsonl").state == "idle" and got[200] and entry(got[200], "/s/omp-aaa.jsonl").state == "idle", "a state change reaches every sidebar at once")

-- Unread: a turn that ends out of view stays marked until its chat comes into view.
fire("agent_finished", {pane = 2, result = "done"}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == true and entry(got[200], "claude --resume bbb").unread == true, "a turn ending in an unfocused pane is unread in every sidebar")
check(entry(got[100], "/s/omp-aaa.jsonl").unread == nil, "unread marks only the pane whose turn ended")
fire("agent_finished", {pane = 1, result = "done"}, cx)
check(next(take("live-state")) == nil, "a turn ending in the focused pane is not unread")
fire("focus", {pane = 2, tab = 2}, cx)
got = take("live-state")
check(got[100] and entry(got[100], "claude --resume bbb").unread == nil, "focusing the pane clears unread at once")
-- A tab left through its sidebar gives the sidebar the focus again: the chat beside it is in view then.
fire("agent_finished", {pane = 2, result = "done"}, cx)
fire("focus", {pane = 100, tab = 1}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == true, "focusing another tab's sidebar leaves the turn unread")
fire("focus", {pane = 200, tab = 2}, cx)
got = take("live-state")
check(got[100] and entry(got[100], "claude --resume bbb").unread == nil, "focusing the sidebar beside the chat clears unread")
focused = 200
fire("agent_finished", {pane = 2, result = "done"}, cx)
check(next(take("live-state")) == nil, "a turn ending beside the focused sidebar is not unread")
focused = 1
fire("agent_finished", {pane = 2, result = "failed"}, cx)
fire("agent_finished", {pane = 2, result = "exited"}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == nil, "an agent that exits is no longer unread")

-- A sidebar whose send fails is not marked sent: other sidebars still receive it, the
-- failure warns once per pane, and the next successful poll delivers the missed payload.
fail_event[100] = {["live-state"] = true}
agents[1].state = "working"
fire("agent_state", {pane = 1, old = "idle", new = "working"}, cx)
got = take("live-state")
check(got[200] ~= nil and got[100] == nil, "a failed send to one sidebar does not block the others")
poll()
check(next(take("live-state")) == nil, "a failing send stays unmarked and retries quietly on the next poll")
check(#warnings == 1, "a failing send warns once per pane instead of spamming")
fail_event[100] = nil
poll()
got = take("live-state")
check(got[100] ~= nil and got[200] == nil, "a failed send is delivered on the next successful poll")
-- Width: a share that moved since the last look is a drag and is stored; nothing else is.
layouts[1] = {root = {split = "right", ratio = 0.16, {pane = 100}, {pane = 1}}}
layouts[2] = {root = {split = "right", ratio = 0.16, {pane = 200}, {pane = 2}}}
fire("focus", {pane = 1, tab = 1}, cx)
check(kv["sidebar-share"] == nil, "a first look records the share without storing it")
layouts[1].root.ratio = 0.25
fire("focus", {pane = 2, tab = 2}, cx)
check(kv["sidebar-share"] == 0.25, "a drag is stored even when focus moves to another tab")
fire("focus", {pane = 1, tab = 1}, cx)
fire("focus", {pane = 2, tab = 2}, cx)
check(kv["sidebar-share"] == 0.25, "visiting a tab whose sidebar was never resized keeps the drag")
layouts[2] = {root = {split = "down", ratio = 0.5, {split = "right", ratio = 0.4, {pane = 200}, {pane = 2}}, {pane = 5}}}
fire("focus", {pane = 2, tab = 2}, cx)
layouts[2].root[1].ratio = 0.3
fire("focus", {pane = 2, tab = 2}, cx)
check(kv["sidebar-share"] == 0.25, "a sidebar in a nested split is not remembered")
layouts[1].root.ratio = 0.97
fire("focus", {pane = 1, tab = 1}, cx)
check(kv["sidebar-share"] == 0.25, "an out-of-range share is not stored")
table.insert(panes, {pane = 3, tab = 3})
layouts[3] = {root = {split = "right", ratio = 0.6, {pane = 300}, {pane = 3}}}
fire("focus", {pane = 3, tab = 3}, cx)
check(#created == 1 and created[1].opts.ratio == 0.25, "a new tab's sidebar opens at the remembered share")
check(kv["sidebar-share"] == 0.25, "the focus that creates a sidebar does not store its share")

-- Only the sidebar of the tab in view is shown; the others are told to rest, each once.
local function shown()
    local out = {}
    for _, e in sent do if e.act == "shown" then out[e.pane] = string.sub(e.value, 1, 2) end end
    sent = {}
    return out
end
fire("focus", {pane = 1, tab = 1}, cx)
sent = {}
fire("focus", {pane = 2, tab = 2}, cx)
local vis = shown()
check(vis[100] == "0 " and vis[200] == "1 ", "moving to another tab rests the old sidebar and wakes the new one")
fire("focus", {pane = 200, tab = 2}, cx)
check(next(shown()) == nil, "focus inside the same tab sends nothing")
focused = 1
poll()
vis = shown()
check(vis[100] == "1 " and vis[200] == "0 ", "the poll corrects a tab change no focus event told")

-- Prompt routes: only a focused live panel of this window may ask the window to open a
-- prompt, ask an agent or interrupt it.
local r
focused = 1
table.clear(prompts)
r = open_link("tern-projects-zh://prompt?kind=rename&key=" .. test_fmt.pct("omp:chat") .. "&value=", 100)
check(r ~= nil and r.handled == true and #prompts == 0, "an unfocused panel cannot open a prompt")
r = open_link("tern-projects-zh://ask?id=aaa", 100)
check(r ~= nil and r.handled == true and #prompts == 0 and #asks == 0 and #outer_asks == 0, "an unfocused panel cannot ask")
r = open_link("tern-projects-zh://interrupt?id=aaa", 100)
check(r ~= nil and r.handled == true and #interrupts == 0 and #toasts == 0, "an unfocused panel cannot interrupt")
r = open_link("tern-projects-zh://prompt?kind=rename&key=x&value=", 1)
check(r ~= nil and r.handled == true and #prompts == 0, "a foreign pane cannot open a prompt")
r = open_link("tern-projects-zh://ask?id=aaa", 1)
check(r ~= nil and r.handled == true and #prompts == 0 and #asks == 0, "a foreign pane cannot ask")
r = open_link("tern-projects-zh://interrupt?id=aaa", 1)
check(r ~= nil and r.handled == true and #interrupts == 0 and #toasts == 0, "a foreign pane cannot interrupt")
focused = 100
panes[1].exited = 1
r = open_link("tern-projects-zh://prompt?kind=rename&key=x&value=", 100)
panes[1].exited = nil
check(r ~= nil and r.handled == true and #prompts == 0, "an exited panel cannot open a prompt")
r = open_link("tern-projects-zh://prompt?kind=other&key=x&value=", 100)
check(r ~= nil and r.handled == true and #prompts == 0, "an unknown prompt kind opens no prompt")

-- prompt?kind=rename: prefills the current title and returns the answer to the asking pane.
table.clear(prompts); table.clear(sent2)
local answer_cx = fresh_cx(panes, sent2)
r = open_link("tern-projects-zh://prompt?kind=rename&key=" .. test_fmt.pct("omp:chat") .. "&value=" .. test_fmt.pct("旧标题"), 100)
check(r ~= nil and r.handled == true, "the prompt route is handled")
check(#prompts == 1 and prompts[1].placeholder == "会话标题，留空恢复原标题", "rename prompt has the rename placeholder")
check(prompts[1].value == "旧标题", "rename prompt starts with the current title")
check(prompts[1].icon == "pen" and prompts[1].action == "重命名", "rename prompt names its icon and action")
pending_prompt("新标题", nil, answer_cx)
check(#sent2 == 1 and sent2[1].pane == 100 and sent2[1].act == "prompt-answer", "the prompt answer returns to the asking panel")
local answer_value = decoded[sent2[1].value]
check(type(answer_value) == "table" and answer_value.kind == "rename" and answer_value.key == "omp:chat" and answer_value.text == "新标题", "the prompt answer carries kind, key and text")
table.clear(sent2)
pending_prompt(nil, nil, answer_cx)
check(#sent2 == 0, "a dismissed prompt sends nothing")
pending_prompt("", nil, answer_cx)
check(#sent2 == 1 and decoded[sent2[1].value].text == "" and decoded[sent2[1].value].key == "omp:chat", "an empty answer comes back as empty text")
table.clear(sent2)
pending_prompt("x", nil, nil)
check(#sent2 == 0, "an answer without a callback window does nothing")
local closed_cx = fresh_cx({{pane = 200, block = KIND, tab = 2}}, sent2)
pending_prompt("x", nil, closed_cx)
check(#sent2 == 0, "an answer after the asking panel closed sends nothing")

-- prompt?kind=model: placeholder and controls for Task 6's project model prompt.
table.clear(prompts)
open_link("tern-projects-zh://prompt?kind=model&key=" .. test_fmt.pct("draft-1") .. "&value=", 100)
check(#prompts == 1 and prompts[1].placeholder == "模型名，留空使用工具默认", "model prompt has the model placeholder")
check(prompts[1].icon == "sliders" and prompts[1].action == "确定", "model prompt names its icon and action")

-- ask: one prompt, then agents:ask on the live pane found again when the answer arrives.
table.clear(prompts); table.clear(asks); table.clear(outer_asks); table.clear(toasts); table.clear(toasts2)
local ask_cx = fresh_cx(panes, sent2)
r = open_link("tern-projects-zh://ask?id=" .. test_fmt.pct("aaa"), 100)
check(r ~= nil and r.handled == true and #prompts == 1, "ask opens one prompt")
check(prompts[1].placeholder == "发给这个会话" and prompts[1].icon == "message" and prompts[1].action == "发送", "ask prompt names its placeholder, icon and action")
check(#asks == 0 and #outer_asks == 0, "asking waits for the answer")
pending_prompt("继续", nil, ask_cx)
check(#asks == 1 and asks[1].pane == 1 and asks[1].text == "继续", "an answer is asked of the live pane once with the text")
check(#outer_asks == 0, "the answer uses the callback's own window, not the stale one")
check(#toasts2 == 1 and toasts2[1].level == "success" and toasts2[1].text == "已发送", "a sent ask toasts 已发送")
table.clear(asks); table.clear(toasts2)
open_link("tern-projects-zh://ask?id=aaa", 100)
pending_prompt("", nil, ask_cx)
pending_prompt("   ", nil, ask_cx)
pending_prompt(nil, nil, ask_cx)
check(#asks == 0 and #toasts2 == 0, "blank or dismissed ask text sends nothing")
table.clear(asks); table.clear(toasts2)
ask_error = "omp needs updating"
open_link("tern-projects-zh://ask?id=aaa", 100)
pending_prompt("再试", nil, ask_cx)
ask_error = nil
check(#asks == 1 and #toasts2 == 1 and toasts2[1].level == "error" and toasts2[1].text == "未能发送" and string.find(tostring(toasts2[1].sub), "omp needs updating", 1, true) ~= nil, "an ask failure toasts 未能发送 with the reason")
table.clear(prompts); table.clear(asks); table.clear(toasts2)
r = open_link("tern-projects-zh://ask?id=aaa", 100)
check(#prompts == 1, "ask opens for a live pane")
listing.sessions[1].tabs[1].blocks[2].live = false
poll()
pending_prompt("还发吗", nil, ask_cx)
listing.sessions[1].tabs[1].blocks[2].live = true
poll()
check(#asks == 0 and #toasts2 == 1 and toasts2[1].level == "error" and toasts2[1].text == "这个会话没有在运行", "an ask whose live pane vanished before the answer toasts and sends nothing")
table.clear(prompts); table.clear(toasts); table.clear(asks)
r = open_link("tern-projects-zh://ask?id=zzz", 100)
check(r ~= nil and r.handled == true and #prompts == 0 and #asks == 0 and #toasts == 1 and toasts[1].text == "这个会话没有在运行", "an unknown chat id opens no prompt and toasts")

-- interrupt: reaches the live pane once; failures and unknown ids toast.
table.clear(interrupts); table.clear(toasts)
r = open_link("tern-projects-zh://interrupt?id=" .. test_fmt.pct("aaa"), 100)
check(r ~= nil and r.handled == true and #interrupts == 1 and interrupts[1] == 1, "interrupt reaches the live pane once")
check(#toasts == 1 and toasts[1].level == "success" and toasts[1].text == "已中断", "a successful interrupt toasts 已中断")
table.clear(interrupts); table.clear(toasts)
interrupt_error = "pane has no agent"
open_link("tern-projects-zh://interrupt?id=aaa", 100)
interrupt_error = nil
check(#toasts == 1 and toasts[1].level == "error" and toasts[1].text == "未能中断" and string.find(tostring(toasts[1].sub), "pane has no agent", 1, true) ~= nil, "an interrupt failure toasts 未能中断 with the reason")
table.clear(interrupts); table.clear(toasts)
open_link("tern-projects-zh://interrupt?id=zzz", 100)
check(#interrupts == 0 and #toasts == 1 and toasts[1].text == "这个会话没有在运行", "interrupting an unknown chat toasts instead of calling the agent")

-- Failed turns mark unread + failed until a later done turn or a focus clears them.
focused = 1
fire("focus", {pane = 1, tab = 1}, cx)
fire("agent_finished", {pane = 2, result = "failed"}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == true and entry(got[100], "claude --resume bbb").failed == true, "a failed turn in an unfocused pane is unread and failed")
fire("agent_finished", {pane = 2, result = "done"}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == true and entry(got[100], "claude --resume bbb").failed == nil, "a later done turn keeps unread and clears failed")
fire("agent_finished", {pane = 2, result = "failed"}, cx)
fire("focus", {pane = 2, tab = 2}, cx)
got = take("live-state")
check(entry(got[100], "claude --resume bbb").unread == nil and entry(got[100], "claude --resume bbb").failed == nil, "focusing clears unread and failed")

-- seen?id=...: clears unread of every live pane whose key contains the id; only the focused live panel may call it.
table.clear(toasts)
focused = 1
fire("agent_finished", {pane = 2, result = "failed"}, cx)
take("live-state")
focused = 100
r = open_link("tern-projects-zh://seen?id=bbb", 100)
got = take("live-state")
check(r ~= nil and r.handled == true and got[100] and entry(got[100], "claude --resume bbb").unread == nil, "seen clears pane 2's mark at once without a poll")
check(#toasts == 0, "seen toasts nothing")
focused = 1
fire("agent_finished", {pane = 2, result = "failed"}, cx)
take("live-state")
r = open_link("tern-projects-zh://seen?id=bbb", 100)
check(r ~= nil and r.handled == true and next(take("live-state")) == nil, "seen from an unfocused panel does nothing")
r = open_link("tern-projects-zh://seen?id=bbb", 1)
check(r ~= nil and r.handled == true and next(take("live-state")) == nil, "seen from a foreign pane does nothing")
focused = 100
r = open_link("tern-projects-zh://seen?id=zzz", 100)
check(r ~= nil and r.handled == true and next(take("live-state")) == nil and #toasts == 0, "seen with an unknown id changes nothing and toasts nothing")
open_link("tern-projects-zh://seen?id=bbb", 100)
take("live-state")

-- recent: lists non-focused, non-exited agents in visit order, then list order, at most ten.
check(commands.recent ~= nil and commands.recent.title == "项目：最近的会话" and commands.recent.icon == "clock" and commands.recent.keys == nil, "recent command is registered without default keys")
agents[1].state = "idle"
agents[2].state = "waiting_input"
focused = 1
fire("focus", {pane = 1, tab = 1}, cx)
focused = 2
fire("focus", {pane = 2, tab = 2}, cx)
focused = 100
fire("focus", {pane = 100, tab = 1}, cx)
table.clear(picks)
commands.recent.run(cx)
check(#picks == 1 and picks[1].placeholder == "最近的会话" and picks[1].action == "切换" and picks[1].icon == "clock", "recent opens one pick with its placeholder, action and icon")
local ritems = picks[1].items
check(#ritems == 2 and ritems[1].pane == 2 and ritems[2].pane == 1, "recent lists pane 2 before pane 1 in visit order")
check(ritems[1].label == "标题二" and ritems[2].label == "标题一", "recent item labels are the listing titles")
check(ritems[1].detail == "会话二 · 等待输入" and ritems[2].detail == "会话一 · 空闲", "recent item details join session name and state word")
check(ritems[1].icon == "terminal" and ritems[1].pane == 2, "recent items carry icon terminal and pane")
local function word_after(result, state)
    agents[2].state = state
    fire("agent_finished", {pane = 2, result = result}, cx)
    table.clear(picks)
    commands.recent.run(cx)
    return string.match(picks[1].items[1].detail, "· (.+)$")
end
check(word_after("done", "idle") == "完成" and word_after("failed", "idle") == "失败" and word_after("done", "working") == "工作中", "recent names how an unseen turn ended until the chat works again")
agents[2].state = "waiting_input"
fire("focus", {pane = 2, tab = 2}, cx)
take("live-state")
focused = 2
table.clear(picks)
commands.recent.run(cx)
check(#picks == 1 and #picks[1].items == 1 and picks[1].items[1].pane == 1, "recent omits the focused pane")
table.insert(agents, {pane = 3, state = "exited", cwd = "/tmp/exited"})
focused = 100
table.clear(picks)
commands.recent.run(cx)
check(#picks[1].items == 2, "recent omits exited agents")

table.clear(focus_log)
pending_pick(picks[1].items[2], nil, cx)
check(#focus_log == 1 and focus_log[1] == 1, "choosing an item focuses its pane once")
pending_pick(nil, nil, cx)
check(#focus_log == 1, "dismissing the picker focuses nothing")
focus_error = "gone"
table.clear(toasts)
pending_pick(picks[1].items[1], nil, cx)
focus_error = nil
check(#toasts == 1 and toasts[1].text == "无法切换到这个会话", "a focus error toasts 无法切换到这个会话")

local saved_agents = agents
agents = {{pane = 100, state = "idle", cwd = "/a"}}
table.clear(picks); table.clear(toasts)
commands.recent.run(cx)
check(#picks == 0 and #toasts == 1 and toasts[1].text == "没有其他正在运行的会话", "no other running agent toasts and opens no pick")

local saved_list = cx.agents.list
cx.agents.list = function() error("boom") end
table.clear(picks); table.clear(toasts)
commands.recent.run(cx)
check(#picks == 0 and #toasts == 1 and toasts[1].level == "error" and toasts[1].text == "无法列出正在运行的会话", "a failed agents:list toasts the error instead of saying there are none")
cx.agents.list = saved_list

agents = {}
for i = 1, 12 do table.insert(agents, {pane = i, state = "idle", cwd = "/dir" .. i}) end
table.clear(picks)
commands.recent.run(cx)
check(#picks == 1 and #picks[1].items == 10, "recent lists at most ten agents")
check(picks[1].items[3].label == "dir3", "recent label falls back to the cwd basename without a title")
agents = saved_agents

table.clear(sent)
open_link("tern-projects-zh://shortcuts?", 100)
local sc = take("shortcut-state")[100]
local found_recent = false
for _, chord in sc.bindings.recent or {} do if chord == "ctrl+alt+r" then found_recent = true end end
check(found_recent, "shortcuts? reports the chords bound to recent")

-- Ending idle chats: only an OMP chat quiet past the threshold, off screen and with nothing to
-- lose ends. Its tab goes with it, except a session's last.
do
    local HOUR = 3600000
    local function dock(...) return {main = {id = "dock", k = "col", p = {}, c = {...}}} end
    local function row(role, p, k) p = p or {}; p.role = role; return {id = role, k = k or "row", p = p} end
    local quiet_dock = dock(row("omp.composer.chips", {hidden = true}), {id = "input", k = "editor", p = {text = ""}}, row("omp.tray.card", {status = "done"}))
    local cases = {
        {id = 11, ends = true, why = "an idle chat past the threshold ends"},
        {id = 12, state = "working", why = "a working chat stays"},
        {id = 13, state = "waiting_input", why = "a chat waiting for an answer stays"},
        {id = 14, quiet = HOUR, why = "a chat with recent output stays"},
        {id = 15, typed = true, why = "OMP typed into the user's own shell stays"},
        {id = 16, unread = "done", why = "an unread chat stays"},
        {id = 17, unread = "failed", why = "a failed turn nobody saw stays"},
        {id = 18, tree = dock({id = "jobs", k = "col", c = {row("omp.hud.job", {status = "running"})}}), why = "a chat with a background job stays, though OMP says idle"},
        {id = 19, tree = dock(row("omp.tray.card", {status = "running"})), why = "a chat with a subagent at work stays"},
        {id = 20, tree = dock(row("omp.tray.card", {status = "queued"})), why = "a chat with a queued subagent stays"},
        {id = 21, tree = dock(row("omp.composer.focus")), why = "a chat showing a subagent stays: its job rows are hidden"},
        {id = 22, tree = dock({id = "input", k = "editor", p = {text = "草稿"}}), why = "a chat with an unsent draft stays"},
        {id = 23, tree = dock(row("omp.composer.chips")), why = "a chat with unsent attachments stays"},
        {id = 24, tree = {main = {id = "dock", k = "col", more = 3}}, why = "a chat whose dock came back cut short stays"},
        {id = 25, tree = {main = {id = "main", k = "col"}}, why = "a chat without a dock stays"},
        {id = 26, tree = "boom", why = "a chat whose dock cannot be read stays"},
        {id = 27, awake = true, why = "a pane pinned awake stays"},
        {id = 28, other = true, why = "an agent other than OMP stays"},
        {id = 29, shown = true, why = "a chat on screen in another window stays"},
        {id = 30, locked = true, why = "a chat in a locked session stays"},
        {id = 31, beside = true, ends = true, why = "an idle chat beside another block ends"},
        {id = 32, last = true, ends = true, title = "omp", why = "an idle chat in a session's last tab ends"},
        {id = 33, ends = true, refuses = true, why = "a chat Tern refuses to end is reported"},
    }
    local stopped, closed, tree_of, refuse = {}, {}, {}, {}
    -- The listing still says tab 1 is off screen: the user came to it a moment later.
    local main_tabs, locked_tabs, last_tabs, tabs_json = {1}, {}, {}, {{id = 1, shown = false, blocks = {}}}
    listing = {panes = {{pane = 1, omp_session_file = "/s/1.jsonl", quiet_ms = 9 * HOUR, title = "正在看"}}, sessions = {{name = "S", tabs = tabs_json}}}
    panes = {{pane = 100, block = KIND, tab = 1}, {pane = 1, tab = 1, focused = true}}
    agents = {{pane = 1, state = "idle", command = "omp"}}
    tree_of[1] = quiet_dock
    for _, c in cases do
        table.insert(panes, {pane = 1000 + c.id, block = KIND, tab = c.id})
        table.insert(panes, {pane = c.id, tab = c.id})
        if c.beside then table.insert(panes, {pane = 2000 + c.id, tab = c.id}) end
        table.insert(listing.panes, {pane = c.id, omp_session_file = if c.other then nil else "/s/" .. c.id .. ".jsonl", quiet_ms = c.quiet or 3 * HOUR, keep_awake = c.awake == true, title = c.title or "会话" .. c.id, cwd = "/w/乙"})
        table.insert(agents, {pane = c.id, state = c.state or "idle", command = if c.typed then nil else "omp"})
        table.insert(tabs_json, {id = c.id, shown = c.shown == true, blocks = {}})
        table.insert(if c.locked then locked_tabs elseif c.last then last_tabs else main_tabs, c.id)
        tree_of[c.id] = c.tree or quiet_dock
        refuse[c.id] = c.refuses
    end
    cx.session.sessions = function() return {{id = 1, current = true, locked = false, tabs = main_tabs}, {id = 2, locked = true, tabs = locked_tabs}, {id = 3, locked = false, tabs = last_tabs}} end
    cx.session.tab_of = function(_, pane) for _, p in panes do if p.pane == pane then return p.tab end end return nil end
    cx.session.surface = function(_, pane, opts)
        check(opts.root == "dock", "only the dock is read")
        if tree_of[pane] == "boom" then error("no surface") end
        return tree_of[pane]
    end
    cx.agents.stop = function(_, pane) if refuse[pane] then error("refused") end; stopped[pane] = true end
    cx.layout.close = function(_, pane) closed[pane] = true end
    focused = 1
    fire("agent_finished", {pane = 16, result = "done"}, cx)
    fire("agent_finished", {pane = 17, result = "failed"}, cx)
    local function sweep() skew += 61; poll() end

    sweep()
    check(next(stopped) == nil, "without a threshold nothing ends")

    -- The preview names what a threshold would end, and ends nothing.
    table.clear(sent)
    open_link("tern-projects-zh://idle?minutes=120", 100)
    check(take("idle-preview")[100] == nil, "an unfocused panel gets no preview")
    focused = 100
    open_link("tern-projects-zh://idle?minutes=120", 100)
    local seen = take("idle-preview")[100]
    check(seen.minutes == 120 and seen.error == nil and table.concat(seen.titles, ",") == "会话11,会话31,omp · 乙,会话33", "the preview names the chats that would end")
    check(next(stopped) == nil, "a preview ends nothing")
    focused = 1

    kv["tpzh-idle-minutes"] = 120
    table.clear(toasts); table.clear(warnings)
    poll()
    check(next(stopped) == nil, "the sweep waits out its minute")
    sweep()
    check(stopped[1] == nil, "the chat in the focused tab stays, even when the listing is older than the switch")
    for _, c in cases do
        check((stopped[c.id] == true) == (c.ends == true and not c.refuses), c.why)
        check((closed[1000 + c.id] == true) == (c.id == 11), "only a tab left with just its sidebar closes: " .. c.id)
    end
    check(closed[2031] == nil, "a block beside an ended chat stays")
    check(#toasts == 1 and toasts[1].text == "已结束 3 个空闲会话" and string.find(toasts[1].sub, "会话11、会话31、omp · 乙", 1, true) ~= nil, "one toast counts and names the ended chats")
    check(#warnings == 1 and string.find(warnings[1], "pane 33", 1, true) ~= nil, "a refused end is logged")
    cx.agents.stop = function() error("still refused") end
    table.clear(toasts)
    sweep()
    check(#toasts == 0, "no toast when nothing ended")
    cx.session.sessions = function() error("boom") end
    sweep(); poll()
    check(true, "a failing sweep does not stop the live poll")
end
print("Live state (window): " .. tostring(assertions) .. " assertions passed (no terminal or window)")
'''

PANEL = PRELUDE + r'''
local function node(kind, props, children)
    return {kind = kind, props = props or {}, children = children or {}}
end
local kv = {["tpzh-expanded-folders"] = {["project:1"] = true}}
tern = {
    ui = {node = node, el = node, col = function(children) return node("col", nil, children) end, span = function(text, class) return node("span", {text = text, class = class}) end},
    json = {array = function(value) return value end, null = false, decode = function(value) return value end},
    fs = {exists = function() return true end, write = function() end},
    pane = {list = function() return {{pane = 1}} end},
    plugin = {data = "/tmp/live-test/plugin"},
    runtime = {os = "linux"},
    getenv = function() return nil end,
    now = function() return 1 end,
    timer = function(_, _) return {cancel = function() end} end,
    kv = {get = function(key) return kv[key] end, set = function(key, value) kv[key] = value end},
}
local chats = {
    {uid = "omp:m1", id = "m1", agent = "omp", title = "Waits", cwd = "/tmp/proj", updated_ms = 100},
    {uid = "omp:m2", id = "m2", agent = "omp", title = "Works here", cwd = "/tmp/proj", updated_ms = 90},
    {uid = "omp:m3", id = "m3", agent = "omp", title = "Idle elsewhere", cwd = "/tmp/proj", updated_ms = 80},
    {uid = "omp:m4", id = "m4", agent = "omp", title = "Not running", cwd = "/tmp/proj", updated_ms = 70},
}
local pending = {}
local requests, opened = {}, {}
local marked_chats, snoozed_chats = {}, {}
local modules = {picker = {}}
modules.cli = {
    status = function() return nil end,
    run = function(_, _, cb) if cb then cb({}) end end,
    request = function(payload, cb)
        table.insert(pending, {payload = payload, cb = cb})
        table.insert(requests, payload)
    end,
}
local function require(path) return assert(modules[string.match(path, "([^/]+)$")], path) end
__MODULES__
local panel = modules.panel
local function flush()
    while #pending > 0 do
        local job = table.remove(pending, 1)
        if job.payload.op == "snapshot" and job.payload.view == "mine" then
            local copy = {}
            for _, c in chats do table.insert(copy, table.clone(c)) end
            job.cb({projects = {{id = 1, name = "P", folders = {"/tmp/proj"}, sessions = copy, count = #copy}}, settings = {}, pinned = {}, recent = {}, marked = marked_chats, snoozed = snoozed_chats}, nil)
        elseif job.payload.op == "snapshot" then
            job.cb({projects = {}, settings = {}, pinned = {}, recent = {}}, nil)
        else
            job.cb({}, nil)
        end
    end
end
local toasts_p = {}
local cx = {pane = 1, render = function() end, frame = function() end, toast = function(_, level, text) table.insert(toasts_p, text) end, open = function(_, url) table.insert(opened, url) end, copy = function() end}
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
local function says(value, text)
    if type(value) ~= "table" then return false end
    for _, sp in value do if sp.props and sp.props.text == text then return true end end
    return false
end
local function stat(s, label) for _, n in nodes(s) do if n.props.class == "tp-stat-l" and n.props.text == label then return true end end return false end

local s = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(item(s, "project:1:omp:m1") ~= nil, "the project's chats render")
-- A plugin reload runs init without a resize event; the width must come from cx.
local wide_cx = table.clone(cx)
wide_cx.cols = 51
local function nav_labels(p) for _, n in nodes(p) do if n.props.class == "tp-seg-t" and n.props.text == "搜索" then return true end end return false end
check(nav_labels(panel.init(wide_cx, {"projects", "/tmp/proj"}, nil)) and not nav_labels(s), "a reloaded 51-column panel gets the wide layout")
flush()
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "waiting_input", unread = true},
    {key = "/home/.omp/m2.jsonl", state = "working", here = true},
    {key = "/home/.omp/m3.jsonl", state = "idle", unread = true},
    {key = "pwsh.exe", here = true},
}}, cx)
local waits = item(s, "project:1:omp:m1")
check(waits.role == "tern-projects.in-chat-away-waiting", "a chat waiting in another tab gets the away LED, nested in its project")
check(says(waits.value, "等待输入 ") and not says(waits.value, "完成 "), "a waiting chat says so in words, and waiting outranks a finished turn")
check(string.find(waits.title, "正在其他标签页运行（等待输入）", 1, true) ~= nil, "the tooltip names where and what state")
local works = item(s, "project:1:omp:m2")
check(works.role == "tern-projects.in-chat-live-working", "a chat working in this tab keeps the tinted live role")
check(not says(works.value, "等待输入 "), "a working chat shows no waiting text")
local idle = item(s, "project:1:omp:m3")
check(idle.role == "tern-projects.in-chat-away", "an idle chat elsewhere gets the plain away role")
check(says(idle.value, "完成 ") and string.find(idle.title, "完成", 1, true) ~= nil, "a finished turn nobody saw is named in words and in the tooltip")
check(not says(works.value, "完成 "), "a chat without an unseen turn shows no finished text")
check(item(s, "project:1:omp:m4").role == "tern-projects.in-chat", "a chat with no pane stays plain")
check(stat(s, "工作中") and not stat(s, "运行中"), "the third readout is labelled 工作中, not 运行中")
local function stat_box(p, label)
    for _, n in nodes(p) do
        if (n.props.class == "tp-stat" or string.find(n.props.class or "", "tp-stat-b", 1, true)) and n.children and n.children[1] and n.children[1].props.text == label then return n end
    end
end
local function count_of(p, label) local box = stat_box(p, label); return box and box.children[2].props.text end
check(s.stat_shown[3] == "1" and count_of(s, "工作中") == "1" and s.stat_shown[4] == "1", "工作中 counts only working agents (1), while 1 agent waits")
local work_btn = stat_box(s, "工作中")
check(work_btn.kind == "button" and work_btn.props.attrs["aria-expanded"] == "false", "工作中 is a collapsed button while an agent works")
check(stat(s, "等待输入"), "the waiting readout appears while an agent waits")
-- Chats that need you in another tab lead the list: waiting first, then finished; this tab's chats are on screen.
local attn = s.rows["h:attention"]
check(attn ~= nil and attn.ref.label == "需要你" and attn.ref.value == "2 会话", "the 需要你 section leads and counts its chats")
local i_wait, i_unread, i_projects = table.find(s.order, "attn:omp:m1"), table.find(s.order, "attn:omp:m3"), table.find(s.order, "h:projects")
check(i_wait ~= nil and i_unread ~= nil and i_wait < i_unread and i_unread < i_projects, "a waiting chat comes before an unread one, both above the projects")
check(s.rows["attn:omp:m2"] == nil and s.rows["attn:omp:m4"] == nil, "a chat in this tab, or with no pane, is not listed")
check(item(s, "attn:omp:m1").role == "tern-projects.chat-away-waiting", "a listed chat keeps its LED and its words")
local rows_before = s.rows
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "waiting_input", unread = true},
    {key = "/home/.omp/m2.jsonl", state = "idle", here = true},
    {key = "/home/.omp/m3.jsonl", state = "idle", unread = true},
    {key = "pwsh.exe", here = true},
}}, cx)
check(s.rows == rows_before, "a state change that leaves 需要你 as it is keeps the rows (no page jump)")
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "working"},
    {key = "/home/.omp/m1.jsonl", state = "idle", here = true},
}}, cx)
check(item(s, "project:1:omp:m1").role == "tern-projects.in-chat-live", "a pane in this tab wins over the same chat elsewhere")
check(s.rows["h:attention"] == nil and s.rows["attn:omp:m1"] == nil, "the section leaves once nothing elsewhere needs you")
check(not stat(s, "等待输入") and s.stat_shown[4] == "0", "the waiting readout leaves once no agent waits")
-- A folded group names its most urgent chat state; expanded, the rows do, and the group only names unseen turns.
local function name_class(s, key)
    for _, n in nodes(s) do if n.kind == "item" and n.props.key == key then return n.children[1].children[1].props.class end end
end
local function folded(s) panel.event(s, {ev = "action", act = "activate", value = "project%3A1"}, cx) end
check(item(s, "project:1").value == "4", "an expanded group shows its chat count and leaves states to its rows")
check(string.find(item(s, "project:1").title, "4 个会话", 1, true) ~= nil, "the group tooltip names the count")
folded(s)
check(item(s, "project:1:omp:m1") == nil, "activating the group folds it")
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "working"},
    {key = "/home/.omp/m2.jsonl", state = "working"},
    {key = "/home/.omp/m3.jsonl", state = "waiting_input"},
    {key = "/home/.omp/m4.jsonl", state = "idle", unread = true},
}}, cx)
local group = item(s, "project:1")
check(says(group.value, "等待输入") and not says(group.value, "工作中 2"), "waiting outranks working on a folded group")
check(string.find(group.title, "等待输入：1 个会话", 1, true) ~= nil, "the tooltip counts the chats in that state")
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "working"},
    {key = "/home/.omp/m2.jsonl", state = "working"},
    {key = "/home/.omp/m4.jsonl", state = "idle", unread = true},
}}, cx)
local done_group = item(s, "project:1")
check(says(done_group.value, "完成") and string.find(done_group.title, "完成：1 个会话", 1, true) ~= nil, "a finished chat outranks working ones on a folded group")
check(name_class(s, "project:1") == "tp-name-t done", "and colours the group's name")
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "working"},
    {key = "/home/.omp/m2.jsonl", state = "working"},
    {key = "/home/.omp/m4.jsonl", state = "idle"},
}}, cx)
check(says(item(s, "project:1").value, "工作中 2") and name_class(s, "project:1") == "tp-name-t", "once seen, the group says how many chats work")
panel.event(s, {ev = "action", act = "live-state", value = {{key = "/home/.omp/m4.jsonl", state = "idle", unread = true}}}, cx)
check(says(item(s, "project:1").value, "完成"), "a finished turn shows when nothing runs")
panel.event(s, {ev = "action", act = "live-state", value = {{key = "/home/.omp/m4.jsonl", state = "idle"}}}, cx)
check(item(s, "project:1").value == "4", "an idle, read group shows only its chat count")
folded(s)
panel.event(s, {ev = "action", act = "live-state", value = {
    {key = "/home/.omp/m1.jsonl", state = "waiting_input"},
    {key = "/home/.omp/m2.jsonl", state = "working"},
    {key = "/home/.omp/m4.jsonl", state = "idle", unread = true},
}}, cx)
check(item(s, "project:1:omp:m4") ~= nil and says(item(s, "project:1").value, "完成") and name_class(s, "project:1") == "tp-name-t done", "an expanded group says a chat finished and leaves the rest to its rows")
panel.event(s, {ev = "action", act = "live-state", value = {{key = "/home/.omp/m4.jsonl", state = "idle", unread = true, failed = true}}}, cx)
check(says(item(s, "project:1").value, "失败") and name_class(s, "project:1") == "tp-name-t", "an expanded group says a turn failed, without the finished colour")
panel.event(s, {ev = "action", act = "live-state", value = {{key = "/home/.omp/m4.jsonl", state = "idle"}}}, cx)
check(item(s, "project:1").value == "4", "an expanded group goes back to its count once the turn is seen")
folded(s)
-- 全部收起 shows while a project is open and folds every project.
local function button(s, key) for _, n in nodes(s) do if n.kind == "button" and n.props.key == key then return n end end end
check(button(s, "collapse-all") == nil, "全部收起 hides while every project is folded")
folded(s)
check(button(s, "collapse-all") ~= nil, "全部收起 shows while a project is open")
panel.event(s, {ev = "action", act = "collapse-all"}, cx)
check(item(s, "project:1:omp:m1") == nil and kv["tpzh-expanded-folders"]["project:1"] == nil, "全部收起 folds every project and remembers it")
check(button(s, "collapse-all") == nil, "全部收起 leaves once nothing is open")
-- A new session selects the repository it runs in until its chat is indexed, then the chat.
local function open_at(cwd) local n = panel.init(cx, {"projects", cwd}, nil); flush(); return n end
local function follow(n, act, value) panel.event(n, {ev = "action", act = act, value = value}, cx) end
check(open_at("/tmp/other").sel == nil, "a folder with no group selects nothing")
local late = open_at("")
check(late.sel == nil, "a sidebar without a folder waits for one")
follow(late, "follow-cwd", "/tmp/proj"); flush()
check(late.sel == "project:1", "the folder reported after the list loaded selects its group")
local fresh = open_at("/tmp/proj")
check(fresh.sel == "project:1", "a new sidebar selects the group of its folder")
fresh.sel = nil
follow(fresh, "refresh"); flush()
check(fresh.sel == nil, "a reload does not select it again")
follow(fresh, "follow-chat", "/home/.omp/m1.jsonl")
check(fresh.sel == "project:1:omp:m1", "a listed chat wins over its group")
follow(fresh, "follow-chat", "/home/.omp/m5.jsonl")
check(fresh.sel == "project:1", "a chat that is not indexed yet selects the group")
follow(fresh, "preview", "project%3A1%3Aomp%3Am3"); flush()
local function kept() return fresh.sel == "project:1:omp:m3" and fresh.preview ~= nil and fresh.preview.want == "omp:m3" end
check(kept(), "a chat picked by hand opens its preview")
follow(fresh, "follow-chat", "pwsh.exe")
check(kept(), "focusing a plain shell keeps the picked chat and its preview")
follow(fresh, "follow-chat", "/home/.omp/m5.jsonl")
check(kept(), "focusing the same unlisted chat again keeps them too")
table.insert(chats, 1, {uid = "omp:m5", id = "m5", agent = "omp", title = "New", cwd = "/tmp/proj", updated_ms = 110})
follow(fresh, "refresh"); flush()
check(fresh.sel == "project:1:omp:m5", "the new chat is selected once it is indexed")
-- Motion: Tern tracks rows by `motionKey`, so keys must be unique in the list and survive a reload.
local function motion_keys(s)
    local out, seen = {}, {}
    for _, n in nodes(s) do
        if n.kind == "list" and n.props.key == "rows" then
            for _, row in n.children do
                local key = row.props.motionKey
                check(type(key) == "string" and not seen[key], "a list row has its own motion key")
                seen[key] = true; table.insert(out, key)
            end
        end
    end
    return table.concat(out, " ")
end
local function dock(s, class)
    local out = {}
    walk(panel.view(s, cx).dock, out)
    for _, n in out do if string.find(n.props.class or "", class, 1, true) then return n end end
end
local calm = open_at("/tmp/proj")
local before = motion_keys(calm)
check(#before > 0 and dock(calm, "tp-dock-in").props.key == "on:project:1", "the dock's content is keyed by the selection")
follow(calm, "refresh"); flush()
check(motion_keys(calm) == before, "a reload with the same rows moves nothing")
check(dock(calm, "tp-dock-in").props.key == "on:project:1", "a reload does not replay the dock's entrance")
calm.sel = "project:1:omp:m3"
check(dock(calm, "tp-dock-in").props.key == "on:project:1:omp:m3", "another selection plays the dock's entrance again")
-- Figure repaints: run every short timer the panel arms; with nothing moving, none is armed again.
local short = {}
tern.timer = function(ms, fn)
    if ms <= 1000 then table.insert(short, fn) end
    return {cancel = function() end}
end
local function settle(s)
    local runs = 0
    while #short > 0 and runs < 10 do runs += 1; table.remove(short)(); flush(); panel.view(s, cx) end
    return #short == 0
end
calm = open_at("/tmp/proj")
check(dock(calm, "tp-fig heat") ~= nil, "the selected project shows its activity figure")
check(settle(calm), "an activity figure at rest arms no repaint timer")
modules.cli.run = function(_, _, cb) if cb then cb({total = 41, sessions = {}}) end end
follow(calm, "refresh"); flush()
local counted = false
for _, n in nodes(calm) do if n.props.class == "tp-stat-n" and n.props.text == "41" then counted = true end end
check(counted and settle(calm), "a changed count is shown at once and arms no repaint timer")
local armed = nil
tern.timer = function(_, fn) armed = fn; return {cancel = function() end} end
chats[1].resume = {kind = "tab", command = "omp --resume m5"}
chats[2].resume = {kind = "tab", command = "omp --resume m1"}
follow(calm, "refresh"); flush()
calm.sel = "project:1:omp:m5"
armed = nil
follow(calm, "copy-chat-id")
follow(calm, "copy-resume-command", "project%3A1%3Aomp%3Am1")
check(armed == nil and dock(calm, "sm done") == nil, "only the shown chat's own copy button confirms")
follow(calm, "copy-resume-command")
check(dock(calm, "sm done") ~= nil, "the copy button confirms in place")
armed()
check(dock(calm, "sm done") == nil, "and returns to its icon")
local function index_figure(s) for _, n in nodes(s) do if n.props.class == "tp-fig index" then return true end end return false end
calm.indexing = true; calm.index_t0 = os.clock()
check(not index_figure(calm), "a short index run shows no figure")
calm.index_t0 = os.clock() - 1
check(index_figure(calm), "a longer index run shows its figure")
calm.indexing = false
check(not index_figure(calm), "the figure leaves with the index run")
tern.runtime.os = "windows"
check(open_at("\\TMP\\Proj").sel == "project:1", "Windows folders match across slashes and case")
tern.runtime.os = "linux"

-- 工作中 section and per-chat marks.
local function menu_has(s, key, id)
    local it = item(s, key)
    for _, e in it.actions.menu or {} do if e.id == id then return true end end
    return false
end
local function live_send(s, value) panel.event(s, {ev = "action", act = "live-state", value = value}, cx) end
kv["tpzh-show-working"] = nil
local w = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
check(w.show_working == false, "工作中 starts closed")
live_send(w, {
    {key = "/s/m1.jsonl", state = "waiting_input"},
    {key = "/s/m2.jsonl", state = "working", here = true},
    {key = "claude --resume unknown-z", state = "working"},
})
check(count_of(w, "工作中") == "2" and stat_box(w, "工作中").kind == "button", "工作中 counts 2 working agents")
panel.event(w, {ev = "action", act = "working"}, cx)
check(kv["tpzh-show-working"] == true and w.rows["h:working"] and w.rows["h:working"].ref.label == "工作中", "working opens the 工作中 section and remembers it")
check(w.sel and string.sub(w.sel, 1, 5) == "work:", "opening 工作中 selects its first row")
local i_attn_end = 0
for i, k in w.order do if string.sub(k, 1, 5) == "attn:" then i_attn_end = i end end
local i_hw, i_w1, i_wrest, i_pin_or_proj = table.find(w.order, "h:working"), table.find(w.order, "work:omp:m2"), table.find(w.order, "work:rest"), table.find(w.order, "h:pinned") or table.find(w.order, "h:projects")
check(i_hw and i_hw > i_attn_end and i_w1 and i_w1 > i_hw and i_wrest and i_wrest > i_w1 and i_pin_or_proj and i_wrest < i_pin_or_proj, "工作中 sits after 需要你 and before 已置顶 / 项目, with work: rows and the note row")
check(item(w, "work:rest").label == "另有 1 个工作中的 agent 不在面板已载入的会话里", "work:rest names the unlisted working agent count")
check(stat_box(w, "工作中").props.attrs["aria-expanded"] == "true", "an open 工作中 button reports aria-expanded true")
local w2 = panel.init(cx, {"projects", "/tmp/proj"}, nil); flush()
live_send(w2, {{key = "/s/m2.jsonl", state = "working", here = true}})
check(w2.show_working == true and w2.rows["h:working"] ~= nil, "a reopened panel remembers 工作中 open")
panel.event(w, {ev = "action", act = "working"}, cx)
check(kv["tpzh-show-working"] == false and w.rows["h:working"] == nil, "firing working again closes the section and stores false")
panel.event(w, {ev = "action", act = "working"}, cx)
local rows_open = w.rows
live_send(w, {
    {key = "/s/m1.jsonl", state = "waiting_input"},
    {key = "/s/m2.jsonl", state = "working", here = true},
    {key = "claude --resume unknown-z", state = "working"},
})
check(w.rows == rows_open, "a payload that leaves working chats unchanged keeps the rows")
live_send(w, {
    {key = "/s/m1.jsonl", state = "waiting_input"},
    {key = "/s/m3.jsonl", state = "working"},
})
check(w.rows ~= rows_open and w.rows["work:omp:m3"] ~= nil, "a payload that changes working chats rebuilds the rows")
live_send(w, {{key = "/s/m4.jsonl", state = "idle"}})
check(count_of(w, "工作中") == "0" and stat_box(w, "工作中").kind == "div", "工作中 is a plain div when no agent works")

-- Unlisted count: listed chats (in 需要你 or working in two panes) never add to unlisted.
live_send(w, {{key = "/s/m1.jsonl", state = "waiting_input"}, {key = "/other/m1.jsonl", state = "working"}})
check(w.rows["attn:omp:m1"] ~= nil and w.rows["work:rest"] == nil, "a chat listed in 需要你 that works in another pane is not counted as unlisted")
live_send(w, {{key = "/s/m2.jsonl", state = "working"}, {key = "/other/m2.jsonl", state = "working"}})
check(w.rows["work:rest"] == nil, "a chat working in two panes is not counted as unlisted")
live_send(w, {{key = "pwsh.exe --unknown", state = "working"}})
check(w.rows["work:rest"] ~= nil and string.find(w.rows["work:rest"].ref.label, "另有 1 个", 1, true) ~= nil, "one unknown working pane still adds the unlisted note")

-- Selection follows its chat from 需要你 or 工作中 to another row of the same chat.
live_send(w, {{key = "/s/m1.jsonl", state = "waiting_input"}})
check(w.rows["attn:omp:m1"] ~= nil, "setup: m1 is in 需要你")
w.sel = "attn:omp:m1"
live_send(w, {{key = "/s/m1.jsonl", state = "idle"}})
check(w.sel == "project:1:omp:m1" or w.sel == "recent:omp:m1", "selection follows attn chat to its project or recent row, got " .. tostring(w.sel))
w.sel = "work:omp:m2"
w.show_working = true
live_send(w, {{key = "/s/m2.jsonl", state = "working"}})
w.sel = "work:omp:m2"
live_send(w, {{key = "/s/m2.jsonl", state = "idle"}})
check(w.rows["work:omp:m2"] == nil and (w.sel == "project:1:omp:m2" or w.sel == "recent:omp:m2"), "selection follows work chat to its project or recent row, got " .. tostring(w.sel))

-- Panel options offers show-working only while an agent works; hide-working while the section is on.
w.show_working = false
w.menu = nil
panel.event(w, {ev = "action", act = "panel-options"}, cx)
check(table.find(w.menu.ids, "show-working") == nil and table.find(w.menu.ids, "hide-working") == nil, "no show-working option when no agent works and section is off")
live_send(w, {{key = "/s/m2.jsonl", state = "working"}})
w.menu = nil
panel.event(w, {ev = "action", act = "panel-options"}, cx)
check(table.find(w.menu.ids, "show-working") ~= nil, "show-working offered while an agent works and section is off")
w.show_working = true
w.menu = nil
panel.event(w, {ev = "action", act = "panel-options"}, cx)
check(table.find(w.menu.ids, "hide-working") ~= nil and table.find(w.menu.ids, "show-working") == nil, "hide-working offered while section is on")
w.show_working = false

-- 失败 outranks 已到时间 and 未读, and yields to a new working turn.
live_send(w, {
    {key = "/s/m1.jsonl", state = "waiting_input"},
    {key = "/s/m2.jsonl", state = "idle", unread = true, failed = true},
    {key = "/s/m3.jsonl", state = "idle", unread = true},
})
local v_m2 = item(w, "project:1:omp:m2").value
check(says(v_m2, "失败 ") and v_m2[1].props.class == "error", "a failed turn reads 失败 with class error")
local iw, ifail, iun = table.find(w.order, "attn:omp:m1"), table.find(w.order, "attn:omp:m2"), table.find(w.order, "attn:omp:m3")
check(iw and ifail and iun and iw < ifail and ifail < iun, "需要你 orders 等待输入, 失败, 完成")
panel.event(w, {ev = "action", act = "live-state", value = {{key = "/s/m3.jsonl", state = "working"}, {key = "/s/m2.jsonl", state = "idle", unread = true, failed = true}}}, cx)
folded(w)
check(says(item(w, "project:1").value, "失败"), "a folded project says 失败")
panel.event(w, {ev = "action", act = "live-state", value = {{key = "/s/m1.jsonl", state = "working"}, {key = "/s/m3.jsonl", state = "working"}, {key = "/s/m2.jsonl", state = "idle", unread = true, failed = true}}}, cx)
check(says(item(w, "project:1").value, "失败") and not says(item(w, "project:1").value, "工作中"), "失败 outranks 工作中 on a folded group")
panel.event(w, {ev = "action", act = "activate", value = "project%3A1"}, cx)
live_send(w, {{key = "/s/m2.jsonl", state = "working", unread = true, failed = true}})
local work_m2 = item(w, "project:1:omp:m2")
check(not says(work_m2.value, "失败 ") and not says(work_m2.value, "完成 "), "a working turn supersedes how the last one ended")
live_send(w, {{key = "/s/m2.jsonl", state = "working", unread = true}})
check(not says(item(w, "project:1:omp:m2").value, "完成 ") and w.rows["attn:omp:m2"] == nil, "a chat that works again is not finished")

-- 已到时间 stands after 失败 and 完成, and before 未读.
local failed_chat = {uid = "omp:f1", id = "f1", agent = "omp", title = "Failed", cwd = "/tmp/proj", updated_ms = 60}
local unread_chat = {uid = "omp:u1", id = "u1", agent = "omp", title = "Unread", cwd = "/tmp/proj", updated_ms = 50, unread = true}
chats[#chats + 1] = failed_chat
chats[#chats + 1] = unread_chat
marked_chats = {unread_chat}
local m = panel.init(cx, {"projects", "/tmp/proj"}, nil)
flush()
live_send(m, {{key = "/s/m2.jsonl", state = "idle", unread = true, failed = true}})
-- Put the due chat into the snapshot lists and reload so m holds it.
chats[#chats + 1] = {uid = "omp:due2", id = "due2", agent = "omp", title = "Due2", cwd = "/tmp/proj", updated_ms = 40, snooze_until_ms = os.time() * 1000 - 1000}
marked_chats = {unread_chat, chats[#chats]}
follow(m, "refresh"); flush()
check(m.rows["attn:omp:u1"] ~= nil, "a chat marked unread by hand is in 需要你 even with an empty live payload")
check(m.rows["attn:omp:due2"] ~= nil, "a due chat is listed in 需要你")
live_send(m, {{key = "/s/m2.jsonl", state = "idle", unread = true, failed = true}, {key = "/s/m3.jsonl", state = "idle", unread = true}})
local i_f, i_n, i_d, i_u = table.find(m.order, "attn:omp:m2"), table.find(m.order, "attn:omp:m3"), table.find(m.order, "attn:" .. chats[#chats].uid), table.find(m.order, "attn:omp:u1")
check(i_f and i_n and i_d and i_u and i_f < i_n and i_n < i_d and i_d < i_u, "需要你 orders 失败, 完成, 已到时间, 未读")
check(says(item(m, "attn:omp:u1").value, "未读 "), "hand-marked unread row reads 未读")
check(says(item(m, "attn:" .. chats[#chats].uid).value, "已到时间 "), "due row reads 已到时间")
check(menu_has(m, "attn:omp:u1", "mark-read") and not menu_has(m, "attn:omp:u1", "mark-unread"), "a marked chat's menu offers mark-read, not mark-unread")
check(menu_has(m, "project:1:omp:m1", "mark-unread") and not menu_has(m, "project:1:omp:m1", "mark-read"), "an ordinary chat's menu offers mark-unread")

table.clear(requests)
panel.event(m, {ev = "action", act = "mark-unread", value = "project%3A1%3Aomp%3Am1"}, cx)
flush()
check(requests[1] and requests[1].op == "chats-update" and requests[1].unread == true and requests[1].uids[1] == "omp:m1", "mark-unread sends chats-update with unread=true for that uid")
table.clear(opened); table.clear(requests)
panel.event(m, {ev = "action", act = "mark-read", value = "attn%3Aomp%3A" .. chats[#chats].id}, cx)
flush()
check(requests[1] and requests[1].op == "chats-update" and requests[1].unread == false and requests[1].snooze_until_ms == tern.json.null, "mark-read on a due chat sends unread=false and null snooze_until_ms")
-- A live unread turn's mark-read opens the seen route instead.
live_send(m, {{key = "/s/m3.jsonl", state = "idle", unread = true}})
table.clear(opened)
panel.event(m, {ev = "action", act = "mark-read", value = "project%3A1%3Aomp%3Am3"}, cx)
check(#opened == 1 and opened[1] == "tern-projects-zh://seen?id=m3", "mark-read on a live unread turn opens seen?id=")

-- Opening (not forking) and following a marked chat clear its hand marks once.
local m1_chat
for _, c in chats do if c.uid == "omp:m1" then m1_chat = c end end
m1_chat.unread = true
m1_chat.snooze_until_ms = nil
marked_chats = {m1_chat}
m1_chat.resume = {kind = "tab", command = "omp --resume m1", fork_command = "omp --fork m1"}
follow(m, "refresh"); flush()
table.clear(requests)
panel.event(m, {ev = "action", act = "fork", value = "project%3A1%3Aomp%3Am1"}, cx)
local fork_clears = 0
for _, r in requests do if r.op == "chats-update" and r.unread == false then fork_clears += 1 end end
check(fork_clears == 0, "forking a marked chat does not clear its marks")
table.clear(requests)
panel.event(m, {ev = "action", act = "activate", value = "project%3A1%3Aomp%3Am1"}, cx)
local resume_clears = 0
for _, r in requests do if r.op == "chats-update" and r.unread == false and r.uids[1] == "omp:m1" then resume_clears += 1 end end
check(resume_clears == 1, "resuming a marked chat sends the clearing request once")
m1_chat.unread = true
marked_chats = {m1_chat}
follow(m, "refresh"); flush()
table.clear(requests)
follow(m, "follow-chat", "/s/m1.jsonl")
follow(m, "follow-chat", "/s/m1.jsonl")
local follow_clears = 0
for _, r in requests do if r.op == "chats-update" and r.unread == false and r.uids[1] == "omp:m1" then follow_clears += 1 end end
check(follow_clears == 1, "a second follow-chat for an already-cleared chat sends nothing")

-- Fix round 1: signature boundary between attention uids and working uids.
local saved_chats, saved_marked = chats, marked_chats
chats = {
    {uid = "omp:m1", id = "m1", agent = "omp", title = "Waits", cwd = "/tmp/proj", updated_ms = 100},
    {uid = "omp:m3", id = "m3", agent = "omp", title = "Works", cwd = "/tmp/proj", updated_ms = 80},
}
marked_chats = {}
kv["tpzh-show-working"] = true
local sigp = panel.init(cx, {"projects", "/tmp/proj"}, nil); flush()
live_send(sigp, {{key = "/s/m1.jsonl", state = "waiting_input"}, {key = "/s/m3.jsonl", state = "working"}})
local sig_rows = sigp.rows
check(sigp.rows["attn:omp:m1"] ~= nil and sigp.rows["work:omp:m3"] ~= nil, "setup: m1 in 需要你, m3 in 工作中")
live_send(sigp, {{key = "/s/m1.jsonl", state = "waiting_input"}, {key = "/s/m3.jsonl", state = "idle", unread = true, failed = true}})
check(sigp.rows ~= sig_rows and sigp.rows["work:omp:m3"] == nil and sigp.rows["attn:omp:m3"] ~= nil, "signature separates attention uids from working uids so rows rebuild")
kv["tpzh-show-working"] = false
chats, marked_chats = saved_chats, saved_marked

-- Fix round 1: an in-flight clear by uid dedupes copies, and an error restores the fields.
m1_chat.unread = true; m1_chat.snooze_until_ms = nil
marked_chats = {m1_chat}
follow(m, "refresh"); flush()
table.clear(requests)
panel.event(m, {ev = "action", act = "activate", value = "project%3A1%3Aomp%3Am1"}, cx)
follow(m, "follow-chat", "/s/m1.jsonl")
local inflight, clear_job = 0, nil
for i, j in pending do if j.payload.op == "chats-update" then inflight += 1; clear_job = {i = i, job = j} end end
check(inflight == 1, "resume plus follow-chat before the answer sends one clearing request")
if clear_job then
    table.remove(pending, clear_job.i)
    clear_job.job.cb({}, "network down")
end
local row_m1 = m.rows["project:1:omp:m1"] and m.rows["project:1:omp:m1"].ref
check(row_m1 and row_m1.unread == true, "an error answer restores unread on the chat table")
table.clear(requests)
panel.event(m, {ev = "action", act = "activate", value = "project%3A1%3Aomp%3Am1"}, cx)
local retry_clears = 0
for _, r in requests do if r.op == "chats-update" and r.unread == false and r.uids[1] == "omp:m1" then retry_clears += 1 end end
check(retry_clears == 1, "a later resume after an error sends the clearing request again")
flush()

-- Fix round 1: mark-read with a live unread turn AND a stored mark clears both.
local both_chat = {uid = "omp:both1", id = "both1", agent = "omp", title = "Both", cwd = "/tmp/proj", updated_ms = 30, unread = true, snooze_until_ms = os.time() * 1000 - 5000}
table.insert(chats, both_chat)
table.insert(marked_chats, both_chat)
follow(m, "refresh"); flush()
live_send(m, {{key = "/s/both1.jsonl", state = "idle", unread = true}})
table.clear(opened); table.clear(requests); table.clear(toasts_p)
panel.event(m, {ev = "action", act = "mark-read", value = "attn%3Aomp%3Aboth1"}, cx)
flush()
check(#opened == 1 and opened[1] == "tern-projects-zh://seen?id=both1", "mark-read with both live unread and stored marks opens one seen link")
check(#toasts_p == 1 and toasts_p[1] == "已标为已读", "mark-read with both toasts 已标为已读 once")
local both_updates = 0
for _, r in requests do if r.op == "chats-update" and r.uids and r.uids[1] == "omp:both1" and r.unread == false then both_updates += 1 end end
check(both_updates == 1, "mark-read with both also sends one chats-update clearing stored marks")
-- A failed mark-read save leaves the stored unread mark (and its 需要你 row) intact.
local fail_mr = {uid = "omp:mr_fail", id = "mr_fail", agent = "omp", title = "MR fail", cwd = "/tmp/proj", updated_ms = 40, unread = true, snooze_until_ms = os.time() * 1000 - 5000}
table.insert(chats, fail_mr)
table.insert(marked_chats, fail_mr)
follow(m, "refresh"); flush()
live_send(m, {{key = "/s/mr_fail.jsonl", state = "idle", unread = true}})
follow(m, "refresh"); flush()
table.clear(pending); table.clear(requests)
check(m.rows["attn:omp:mr_fail"] ~= nil, "setup: mr_fail is in 需要你")
panel.event(m, {ev = "action", act = "mark-read", value = "attn%3Aomp%3Amr_fail"}, cx)
local mr_job, mr_idx = nil, nil
for i, j in pending do if j.payload.op == "chats-update" then mr_job = j; mr_idx = i end end
check(mr_job ~= nil, "mark-read queues a chats-update")
if mr_job and mr_idx then
    table.remove(pending, mr_idx)
    mr_job.cb(nil, "save failed")
    flush()
end
check(fail_mr.unread == true and fail_mr.snooze_until_ms ~= nil, "a failed mark-read save keeps unread and snooze_until_ms")
check(m.rows["attn:omp:mr_fail"] ~= nil, "a failed mark-read save leaves the chat in 需要你")
table.clear(requests); table.clear(pending)

-- A turn that ends runs the index at once: its chat may be new to it, and its project moves up.
do
    local r = open_at("/tmp/proj")
    local indexed = 0
    modules.cli.run = function(args, _, cb) if args[1] == "index" then indexed += 1 end; if cb then cb({}) end end
    local function turn(state, unread) live_send(r, {{key = "/s/new.jsonl", state = state, unread = unread}}); flush() end
    turn("working"); turn("waiting_input"); turn("working")
    check(indexed == 0, "a turn that runs or waits leaves the index alone")
    table.insert(chats, 1, {uid = "omp:new", id = "new", agent = "omp", title = "New", cwd = "/tmp/proj", updated_ms = 500})
    turn("idle", true)
    check(indexed == 1 and r.rows["attn:omp:new"] ~= nil, "a finished chat the index did not know is in 需要你 at once")
    follow(r, "shown", "1 win"); follow(r, "shown", "0 win")
    turn("working"); turn("idle", true)
    check(indexed == 1, "a sidebar no window shows leaves the index alone")
    follow(r, "shown", "1 win"); flush()
    check(indexed == 2, "and catches up when shown")
end

-- Ending idle chats: the threshold lives in tern.kv; the window says what it would end first.
do
    local g = panel.init(cx, {"settings", "/tmp/proj"}, nil)
    flush()
    local KEY, late = "tpzh-idle-minutes", nil
    tern.timer = function(ms, fn) if ms == 3000 then late = fn end; return {cancel = function() end} end
    local function act(name, value) panel.event(g, {ev = "action", act = name, value = value}, cx) end
    local function choose(id) act("idle-picker"); g.picker.selected = id; act("choose") end
    local function answer(data) panel.event(g, {ev = "action", act = "idle-preview", value = data}, cx) end
    local function shows(text)
        for _, n in nodes(g) do if n.props.text == text or n.props.label == text then return true end end
        return false
    end
    table.clear(opened); table.clear(toasts_p)
    act("idle-picker")
    check(g.picker.kind == "idle" and g.picker.selected == "0", "with no threshold the picker starts at 关")
    act("close")
    choose("120")
    check(opened[#opened] == "tern-projects-zh://idle?minutes=120" and kv[KEY] == nil, "a threshold is not saved before the window answers")
    answer({minutes = 60, titles = {}})
    check(kv[KEY] == nil, "an answer to another question is ignored")
    answer({minutes = 120, titles = {"甲", "乙"}})
    check(g.confirm and g.confirm.kind == "idle" and kv[KEY] == nil, "chats that would end at once are confirmed first")
    act("confirm", "cancel")
    check(g.confirm == nil and kv[KEY] == nil, "cancel saves nothing")
    choose("120"); answer({minutes = 120, titles = {"甲"}}); act("confirm", "idle-confirm")
    check(g.confirm == nil and kv[KEY] == 120, "confirming saves the threshold")
    check(shows("2 小时"), "Settings shows the saved threshold")
    late()
    check(toasts_p[#toasts_p] ~= "设置没有保存", "an answered question does not time out")
    choose("480"); answer({minutes = 480, titles = {}})
    check(kv[KEY] == 480 and g.confirm == nil, "with nothing to end the threshold is saved at once")
    choose("60"); answer({minutes = 60, error = "x"})
    check(kv[KEY] == 480 and toasts_p[#toasts_p] == "设置没有保存", "an error keeps the old threshold and says so")
    choose("60"); late()
    check(kv[KEY] == 480 and toasts_p[#toasts_p] == "设置没有保存", "no answer keeps the old threshold and says so")
    answer({minutes = 60, titles = {}})
    check(kv[KEY] == 480, "an answer after the timeout is ignored")
    table.clear(opened)
    choose("0")
    check(kv[KEY] == nil and #opened == 0, "turning it off needs no question")
end

print("Live state (panel): " .. tostring(assertions) .. " assertions passed (no model or network)")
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

    window = WINDOW.replace("__FMT__", read("lib/fmt.luau")).replace("__WINDOW__", read("window.luau"))
    names = ("textfield", "fmt", "input", "ui", "project-editor", "picker", "ascii", "resume", "workspaces", "panel")
    modules = []
    for name in names:
        source = read("blocks/panel.luau" if name == "panel" else f"lib/{name}.luau")
        modules.append(f'modules["{name}"] = (function()\n{source}\nend)()')
    panel = PANEL.replace("__MODULES__", "\n".join(modules))
    with tempfile.TemporaryDirectory(prefix="live-state-") as directory:
        for name, text in (("window.luau", window), ("panel.luau", panel)):
            file = Path(directory) / name
            file.write_text(text, encoding="utf-8")
            code = subprocess.run([runtime, str(file)], check=False).returncode
            if code != 0:
                return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
