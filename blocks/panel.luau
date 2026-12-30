--!strict
-- Durable library metadata comes from the backend, never pane persistence.
local ui = tern.ui
local cli = require("../lib/cli")
local fmt = require("../lib/fmt")
local tf = require("../lib/textfield")
local input = require("../lib/input")
local editor = require("../lib/project-editor")
local picker = require("../lib/picker")
local c = require("../lib/ui")
local ascii = require("../lib/ascii")
local workspaces = require("../lib/workspaces")

local PAGE = 150 -- rendered list rows; Tern virtualizes (and unwires row actions) past 200
local SEARCH_PAGE = 50
local NAME_FIELD = "layer.editor.form.name"
local SEARCH_FIELD = "main.searchbox.query"
local NULL = (tern.json :: any).null
local LAUNCH_CLAIM_LIFETIME = 10 -- seconds; window.luau rejects claims outside the same bound
local launch_nonce = 0
-- Every tab has its own sidebar, all in this one host VM: a saved order reaches the others through this.
local panels: {[any]: boolean} = {}
local cancel_flow: (any) -> ()

local function pane_alive(id: number): boolean
	for _, p in tern.pane.list() do if p.pane == id then return true end end
	return false
end
local function live(s: any): boolean
	if not s.alive then return false end
	if pane_alive(s.cx.pane) then return true end
	s.alive = false
	cancel_flow(s)
	return false
end
local function toast(s: any, level: any, text: string, sub: string?) s.cx:toast(level, text, sub) end
local function project_key(s: any, p: any): string
	if (p._kind or (if s.view == "mine" then "project" else "dir")) == "project" then return "project:" .. tostring(p.id) end
	return "discovered:" .. tostring(p.root)
end
local function project_name(p: any): string
	local name = p.name or p.label or fmt.basename(p.root or "")
	return if name == "" then "未命名项目" else name
end
local function first_folder(p: any): string?
	if (p._kind or "project") == "project" then
		local first = (p.folders or {})[1]
		return if type(first) == "string" and first ~= "" then first else nil
	end
	return if type(p.root) == "string" and p.root ~= "" then p.root else nil
end
local function git_badge(repo: any): string
	if type(repo) ~= "table" then return "" end
	local parts: {string} = {}
	if type(repo.dirty) == "number" and repo.dirty > 0 then table.insert(parts, "±" .. tostring(repo.dirty)) end
	if type(repo.ahead) == "number" and repo.ahead > 0 then table.insert(parts, "↑" .. tostring(repo.ahead)) end
	return table.concat(parts, " ")
end
local function navigable(row: any): boolean return row.kind ~= "header" and row.kind ~= "note" and row.kind ~= "card" end
local function scope_label(s: any): string
	local path = fmt.path(s.search_cwd or s.ctx_cwd)
	local scoped = if s.scope == "all" then "全部会话" else "位于 " .. path
	return if s.project_id then (s.project_label or "项目") .. (if s.scope ~= "all" then " · " .. scoped else "") else scoped
end
-- Shorten only at folder boundaries; native truncation handles a single long basename.
local function display_path(path: string, budget: number): string
	local shown = fmt.path(path)
	if #shown <= budget then return shown end
	local rest = string.gsub(shown, "^[/\\]+", "")
	while #rest + 2 > budget do
		local next = string.match(rest, "^[^/\\]+[/\\](.+)$")
		if not next then break end
		rest = next
	end
	return "…/" .. rest
end

-- Recents scope: a plugin-level memory of the choice (a reopened panel has no saved state)
-- and the key of the list a snapshot would show, so stale rows never appear under a new scope.
-- v1 and the saved `recent_filter` field held the old automatic All default, so they are not read.
local RECENTS_KEY = "recents-filter:v2"
local function recent_key(s: any): string
	return if s.recent_filter == "folder" then "folder:" .. s.ctx_cwd else "all"
end
local function stored_filter(): string?
	local ok, value = pcall(tern.kv.get, RECENTS_KEY)
	if ok and (value == "all" or value == "folder") then return value end
	return nil
end
local function remember_filter(filter: string) pcall(tern.kv.set, RECENTS_KEY, filter) end
local function reveal_recents(s: any)
	local idx = table.find(s.order, "h:recent")
	if idx then s.page = math.floor((idx - 1) / PAGE) end
end

-- A chat runs in some pane when that pane's key names its session id. Returns state, here,
-- unread and failed across its live panes; a pane in this tab wins over one elsewhere, and a
-- working state supersedes how the last turn ended.
local triage = {}
local function live_state(s: any, chat: any): (string?, boolean, boolean, boolean)
	local id = string.match(chat.uid or "", "^[^:]+:(.+)$") or ""
	if id == "" then return nil, false, false, false end
	local state: string?, here, unread, failed = nil, false, false, false
	for _, entry in s.live :: { any } do
		if type(entry.key) == "string" and string.find(entry.key, id, 1, true) then
			if entry.unread == true then unread = true end
			if entry.failed == true then failed = true end
			if entry.here == true and not here then state, here = entry.state or "idle", true
			elseif state == nil then state = entry.state or "idle" end
		end
	end
	if state == "working" then unread, failed = false, false end
	return state, here, unread, failed
end

function triage.is_due(chat: any): boolean
	return type(chat.snooze_until_ms) == "number" and chat.snooze_until_ms <= os.time() * 1000
end
-- What a chat's row says beside its age: the most urgent thing only.
function triage.chat_mark(chat: any, state: string?, unread: boolean, failed: boolean): (string?, string?)
	if state == "waiting_input" then return "等待输入", "warning" end
	if failed then return "失败", "error" end
	if unread then return "完成", "accent" end
	if triage.is_due(chat) then return "已到时间", "accent" end
	if chat.unread == true then return "未读", "accent" end
	return nil, nil
end

-- Chats that need you lead; while the 工作中 section is open it lists working chats (this tab's
-- included) that 需要你 does not. Returns (attention, working, unlisted, signature).
-- shortcut: live-only chats the panel holds (marked always; pinned, groups, Recents, snoozed while live) are counted for 工作中; only marked chats appear in 需要你 without a pane.
local function attention_chats(s: any): ({any}, {any}, number, string)
	local waiting, failed, finished, due, unseen, working, seen = {}, {}, {}, {}, {}, {}, {}
	local function rank(chat: any, state: string?, here: boolean, unread: boolean, is_failed: boolean)
		local label = triage.chat_mark(chat, state, unread, is_failed)
		if label and not here then
			if label == "等待输入" then table.insert(waiting, chat)
			elseif label == "失败" then table.insert(failed, chat)
			elseif label == "完成" then table.insert(finished, chat)
			elseif label == "已到时间" then table.insert(due, chat)
			else table.insert(unseen, chat) end
		elseif state == "working" then
			table.insert(working, chat)
		end
	end
	local function consider(chat: any)
		if type(chat) ~= "table" or type(chat.uid) ~= "string" or seen[chat.uid] then return end
		seen[chat.uid] = true
		local state, here, unread, is_failed = live_state(s, chat)
		rank(chat, state, here, unread, is_failed)
	end
	for _, chat in s.marked or {} do consider(chat) end
	if #s.live > 0 then
		for _, chat in s.pinned do consider(chat) end
		for _, p in s.projects do for _, chat in p.sessions or {} do consider(chat) end end
		for _, chat in s.recent do consider(chat) end
		for _, chat in s.snoozed or {} do consider(chat) end
	end
	local attention = waiting
	table.move(failed, 1, #failed, #attention + 1, attention)
	table.move(finished, 1, #finished, #attention + 1, attention)
	table.move(due, 1, #due, #attention + 1, attention)
	table.move(unseen, 1, #unseen, #attention + 1, attention)
	local unlisted = 0
	for _, e in s.live :: { any } do
		if e.state == "working" then
			local matched = false
			if type(e.key) == "string" then
				for uid in seen do
					local id = string.match(uid, "^[^:]+:(.+)$") or ""
					if id ~= "" and string.find(e.key, id, 1, true) then matched = true; break end
				end
			end
			if not matched then unlisted += 1 end
		end
	end
	local uids = {}
	for i, chat in attention do uids[#uids + 1] = chat.uid end
	if s.show_working then
		uids[#uids + 1] = "--"
		for _, chat in working do uids[#uids + 1] = chat.uid end
		uids[#uids + 1] = "unlisted:" .. tostring(unlisted)
	end
	return attention, working, unlisted, table.concat(uids, "\n")
end

-- Rows -----------------------------------------------------------------------------------

local function rebuild(s: any)
	local old_index = table.find(s.order, s.sel)
	local old_row = if s.sel then s.rows[s.sel] else nil
	local rows, order = {}, {}
	-- Subagent rows are spliced right after their parent in the flat backend list.
	-- They render only while their spawning session is expanded: emit_tree resolves
	-- each child's parent uid against the sessions of this card, and emit_chat
	-- descends recursively so deeper levels nest under their own parent.
	local function emit_tree(chats: {any})
		local by_uid: {[string]: any} = {}
		for _, chat in chats do if type(chat) == "table" and type(chat.uid) == "string" then by_uid[chat.uid] = chat end end
		local groups: {[string]: {any}} = {}
		local attached: {[string]: boolean} = {}
		for _, chat in chats do
			if type(chat) == "table" and type(chat.parent) == "string" then
				-- Parents are stored as bare session ids; the uid carries the agent prefix.
				-- An exact uid match wins over the prefixed form, and an unmatched parent
				-- leaves the child an orphan that stays inline.
				local pu = nil
				if by_uid[chat.parent] then pu = chat.parent
				else
					local prefixed = (chat.agent or "") .. ":" .. chat.parent
					if by_uid[prefixed] then pu = prefixed end
				end
				if pu then
					local g = groups[pu]
					if not g then g = {}; groups[pu] = g end
					table.insert(g, chat)
					attached[chat.uid] = true
				end
			end
		end
		return groups, attached
	end
	local function emit_chat(k: string, chat: any, container: string, tree_parent: string?, depth: number, tail: boolean, groups: {[string]: {any}}, prefix: string)
		rows[k] = {kind = "session", ref = chat, parent = container, tree_parent = tree_parent, depth = depth, tail = tail}
		table.insert(order, k)
		local kids = groups[chat.uid]
		if not kids then return end
		rows[k].subs = #kids
		if depth >= 6 or not s.expanded["subs:" .. chat.uid] then return end
		for i, child in kids do
			emit_chat(prefix .. child.uid, child, container, k, depth + 1, i == #kids, groups, prefix)
		end
	end
	local function emit_chats(chats: {any}, shown: number, parent_key: string): number
		local prefix = parent_key .. ":"
		local groups, attached = emit_tree(chats)
		local roots = 0
		for _, chat in chats do
			if type(chat) == "table" and not attached[chat.uid] then
				roots += 1
				if roots <= shown then emit_chat(prefix .. chat.uid, chat, parent_key, nil, 0, false, groups, prefix) end
			end
		end
		return roots
	end
	-- Expansion keys follow the chat identity across project, pinned and search rows.
	local function add(k: string, kind: string, ref: any, parent: string?)
		rows[k] = {kind = kind, ref = ref, parent = parent}; table.insert(order, k)
	end
	local function card(k: string, ref: any)
		add(k, "card", ref)
		for _, b in ref.buttons or {} do add(b.row, "cardbtn", b, k) end
	end
	if s.mode == "projects" then
		-- The count names the unit (chats or groups).
		local function heading(k: string, label: string, count: number?, unit: string)
			add(k, "header", {label = label, value = if count then tostring(count) .. " " .. unit else nil})
		end
		local attention, working, unlisted, sig = attention_chats(s)
		s.attention_sig = sig
		if #attention > 0 then
			heading("h:attention", "需要你", #attention, "会话")
			for _, chat in attention do add("attn:" .. chat.uid, "session", chat, "attn") end
		end
		if s.show_working and (#working > 0 or unlisted > 0) then
			heading("h:working", "工作中", #working + unlisted, "会话")
			for _, chat in working do add("work:" .. chat.uid, "session", chat, "working") end
			if unlisted > 0 then
				add("work:rest", "note", {label = "另有 " .. tostring(unlisted) .. " 个工作中的 agent 不在面板已载入的会话里"}, "working")
			end
		end
		if #s.pinned > 0 then
			heading("h:pinned", "已置顶", #s.pinned, "会话")
			emit_chats(s.pinned, #s.pinned, "pin")
		end
		heading("h:projects", "项目", if s.loaded then #s.projects else nil, "组")
		if s.loaded and #s.projects == 0 then
			card("card:first", {icon = "folder-plus", title = "还没有会话", body = "新建会话，或刷新索引把历史会话收进来。", buttons = {
				{row = "create", label = "新建项目", act = "create", variant = "ghost", icon = "plus"},
				{row = "discover", label = "刷新索引", act = "refresh", variant = "primary", icon = "redo"},
			}})
		end
		for _, p in s.projects do
			local key = project_key(s, p)
			add(key, "project", p)
			if s.expanded[key] then
				local chats = p.sessions or {}
				if #chats == 0 then add(key .. ":start", "start", p, key) end
				local total_roots = p.count or #chats
				local shown = math.min(total_roots, if s.more[key] then 25 else 5)
				emit_chats(chats, shown, key)
				if total_roots > shown and shown < 25 then add(key .. ":more", "more", {count = math.min(total_roots, 25) - shown}, key) end
				if s.more[key] and shown > 5 then add(key .. ":fewer", "fewer", p, key) end
				if total_roots > shown and shown >= 25 then add(key .. ":older", "older", p, key) end
			end
		end
		add("h:recent", "header", {label = "最近", filter = s.recent_filter})
		local key = recent_key(s)
		if s.recent_scope ~= key then
			add("recent:wait", "note", {label = if s.recent_error == key then "会话加载失败" else "正在加载会话…"})
		elseif s.loaded and #s.recent == 0 then
			add("recent:none", "note", {label = if s.recent_filter == "folder" then "此目录还没有会话" else "还没有会话"})
		end
		for _, chat in s.recent do add("recent:" .. chat.uid, "session", chat) end
		if #(s.snoozed or {}) > 0 then
			heading("h:snoozed", "稍后提醒", #s.snoozed, "会话")
			if s.show_snoozed then for _, chat in s.snoozed do add("snooze:" .. chat.uid, "session", chat, "snoozed") end end
		end
	elseif s.mode == "search" then
		for _, chat in s.results do add("search:" .. chat.uid, "session", chat) end
		if s.loaded and #s.results == 0 then
			local q = s.query.text
			local buttons = {}
			if s.scope ~= "all" then table.insert(buttons, {row = "widen", label = if q ~= "" then "搜索全部会话" else "显示全部会话", act = "scope=all", variant = "primary", icon = "search"}) end
			if s.project_id then table.insert(buttons, {row = "unfilter", label = "清除项目筛选", act = "filter-project=all", variant = "ghost"}) end
			local title = if q ~= "" then "没有匹配「" .. q .. "」" else "没有会话"
			local body = if s.scope ~= "all" or s.project_id then scope_label(s) .. (if q ~= "" then " · 没有匹配。" else " · 还没有会话。") else (if q ~= "" then "换个词试试。" else "索引完成后显示会话。")
			card("card:noresults", {icon = "search", title = title, body = body, buttons = buttons})
		end
	end
	s.rows, s.order = rows, order
	s.page = math.min(s.page, math.max(0, math.ceil(#order / PAGE) - 1))
	if s.sel and not rows[s.sel] then
		-- A chat leaving 需要你 or 工作中 keeps the selection on another row of the same chat.
		local uid = if old_row and old_row.kind == "session" and (old_row.parent == "attn" or old_row.parent == "working") then old_row.ref.uid else nil
		s.sel = nil
		if uid then
			for _, k in order do
				local r = rows[k]
				if r.kind == "session" and r.parent ~= "snoozed" and r.ref.uid == uid then s.sel = k; break end
			end
		end
		if not s.sel then
			local idx = math.max(1, math.min(old_index or 1, #order))
			for i = idx, #order do if navigable(rows[order[i]]) then s.sel = order[i]; break end end
			if not s.sel then for i = idx - 1, 1, -1 do if navigable(rows[order[i]]) then s.sel = order[i]; break end end end
		end
	end
	if s.sel and rows[s.sel] then
		local idx = table.find(order, s.sel) or 1
		if idx <= s.page * PAGE or idx > (s.page + 1) * PAGE then s.page = math.floor((idx - 1) / PAGE) end
	end
	if s.picked then
		local visible: {[string]: boolean} = {}
		for _, k in order do
			local row = rows[k]
			if row.kind == "session" then visible[row.ref.uid] = true end
		end
		for uid in s.picked do if not visible[uid] then s.picked[uid] = nil end end
		if s.pick_anchor and (not rows[s.pick_anchor] or rows[s.pick_anchor].kind ~= "session") then s.pick_anchor = nil end
	end
end

-- Expansion is remembered across reloads in the shared KV store, because window.luau
-- recreates panels with `cx:new_block` and never replays the block's saved state.
local EXPANDED_KEY = "tpzh-expanded-folders"
local function persist_expanded(s: any)
	local map: {[string]: boolean} = {}
	for key, open in s.expanded do if open then map[key] = true end end
	pcall(tern.kv.set, EXPANDED_KEY, map)
end

-- Requests -------------------------------------------------------------------------------

local reload: (any) -> ()
-- Re-armed on every accepted projects snapshot; a token makes an already-fired stale callback inert.
function triage.arm_snooze(s: any)
	if s.snooze_timer then pcall(function() s.snooze_timer:cancel() end); s.snooze_timer = nil end
	s.snooze_seq = (s.snooze_seq or 0) + 1
	local earliest = nil
	for _, chat in s.snoozed or {} do
		if type(chat) == "table" and type(chat.snooze_until_ms) == "number" and (not earliest or chat.snooze_until_ms < earliest) then earliest = chat.snooze_until_ms end
	end
	if not earliest then return end
	local ms = math.max(1000, math.floor(earliest - os.time() * 1000 + 500))
	local seq = s.snooze_seq
	s.snooze_timer = tern.timer(ms, function()
		if not live(s) or s.snooze_seq ~= seq then return end
		s.snooze_timer = nil
		reload(s)
	end)
end
local action: (any, string, string?) -> ()
local end_launch_wait: (any) -> ()
local follow_preview: (any) -> ()
local follow_chat: (any, any) -> boolean
local select_repo: (any) -> ()

-- Launch waiting: New chat reports a stage and a deadline instead of going quiet ------
local LAUNCH_TIMEOUT = {["launch-plan"] = 15000, harnesses = 65000}

-- ASCII figures (lib/ascii): one timer repaints the panel while a figure needs new content -------
-- The torus turns at 6 fps while the index runs; the agent strip and the ages advance once a
-- second while a pane runs a chat. Everything else that moves is on Tern's clock (styles.css).
local ASCII_KEY = "tpzh-ascii" -- tern.kv: false turns every figure off
local HEAT_WEEKS, TODAY_LIMIT = 16, 300
local function ascii_on(s: any): boolean return s.ascii ~= false end
local function fig_period(s: any): number?
	if s.resting or not ascii_on(s) then return nil end
	if s.indexing then return 166 end
	return if #s.live > 0 then 1000 else nil
end
local function fig_loop(s: any)
	s.fig_timer = nil
	if not live(s) then return end
	local ms = fig_period(s)
	if not ms then return end
	s.cx:render()
	s.fig_timer = tern.timer(ms, function() fig_loop(s) end)
end
-- Arms the loop after a change that may start a figure; a running loop re-reads its period.
local function fig_wake(s: any)
	if s.fig_timer then return end
	local ms = fig_period(s)
	if ms then s.fig_timer = tern.timer(ms, function() fig_loop(s) end) end
end
-- Agent state transitions per live pane key, from the window's polls: the agent strip's data.
-- Returns whether a turn ended.
local function record_live(s: any, entries: {any}): boolean
	local now, ended = os.time(), false
	local seen: {[string]: boolean} = {}
	for _, e in entries do
		if type(e.key) == "string" then
			seen[e.key] = true
			local h = s.live_hist[e.key]
			if not h then h = {}; s.live_hist[e.key] = h end
			local state = e.state or "idle"
			if #h == 0 or h[#h].state ~= state then
				if #h > 0 and h[#h].state == "working" and state ~= "waiting_input" then ended = true end
				table.insert(h, {t = now, state = state})
				if #h > 64 then table.remove(h, 1) end
			end
		end
	end
	for key, h in s.live_hist do
		if not seen[key] and #h > 0 and h[#h].state ~= "exited" then table.insert(h, {t = now, state = "exited"}) end
	end
	return ended
end
-- Readouts: chats the index holds, chats updated today (both from the readout query), agents
-- running in any session, and agents waiting for input. Tern rolls the digits that change.
local function stat_update(s: any)
	local working, waiting = 0, 0
	for _, e in s.live :: { any } do
		if e.state == "working" then working += 1 end
		if e.state == "waiting_input" then waiting += 1 end
	end
	s.stat_shown = {if s.chat_total == nil then "—" else tostring(s.chat_total), if s.today == nil then "—" else tostring(s.today), tostring(working), tostring(waiting)}
end
local function stat_row(s: any): any
	local v = s.stat_shown or {"—", "—", "0", "0"}
	local function cell(label: string, value: string, needs_you: boolean?): any
		return ui.el("div", {key = label, class = "tp-stat"}, {ui.el("span", {class = "tp-stat-l", text = label}), ui.el("span", {key = "n", class = if needs_you then "tp-stat-n w" else "tp-stat-n", text = value})})
	end
	local open = s.show_working == true
	local work_cell: any = cell("工作中", v[3])
	if v[3] ~= "0" then
		work_cell = ui.el("button", {key = "工作中", class = "tp-stat tp-stat-b" .. (open and " on" or ""), title = "展开或收起工作中的会话", attrs = {["aria-expanded"] = if open then "true" else "false"}, actions = {click = "working"}}, {
			ui.el("span", {class = "tp-stat-l", text = "工作中"}),
			ui.el("span", {key = "n", class = "tp-stat-n", text = v[3]}),
			ui.node("icon", {name = "chev"}),
		})
	end
	local cells = {cell("会话", v[1]), cell("今日", v[2]), work_cell}
	-- The waiting count shows only while an agent waits, so the word, not a colour, carries it.
	if v[4] ~= "0" then table.insert(cells, cell("等待输入", v[4], true)) end
	return ui.el("div", {key = "stats", class = "tp-stats"}, cells)
end
-- Most index runs end within half a second; a figure for those would only push the list down and back.
local function index_shown(s: any): boolean return s.indexing and ascii_on(s) and os.clock() - s.index_t0 >= 0.8 end
-- While the index runs: the spinning torus (a scan in progress) beside its readings.
local function index_fig(s: any): any
	local g = ascii.grid(48, 12)
	local t = os.clock() - (s.index_t0 or os.clock())
	ascii.torus(g, t, 12, 6, 5.6)
	ascii.text(g, 27, 4, string.format("用时 %02d:%02d", math.floor(t / 60), math.floor(t % 60)))
	if s.chat_total then ascii.text(g, 27, 6, string.format("%d 会话", s.chat_total)) end
	return ascii.fig("index-fig", "索引", "进行中", ascii.lines(g), "index")
end

local function clear_launch_claim(s: any)
	local claim = s.launch_claim
	s.launch_claim = nil
	if not claim then return end
	if claim.timer then pcall(function() claim.timer:cancel() end) end
	pcall(tern.kv.set, claim.key, nil)
end

end_launch_wait = function(s: any)
	for _, timer in s.launch_timers or {} do pcall(function() timer:cancel() end) end
	s.launch_timers = nil
	s.launch_wait_seq = (s.launch_wait_seq or 0) + 1
	s.launch_pending = false
	s.launch_slow = false
	s.launch_phase = nil
	-- The picker's subtitle is the only line a loading sheet shows.
	local p = s.launch_picker
	if p and p.subtitle_backup then p.subtitle = p.subtitle_backup; p.subtitle_backup = nil end
	s.launch_picker = nil
end

cancel_flow = function(s: any)
	s.flow = (s.flow or 0) + 1
	s.picker = nil; s.menu = nil; s.confirm = nil; s.pending_plan = nil
	end_launch_wait(s)
	clear_launch_claim(s)
end

-- A picker names its own stage; the panel banner names the launch itself.
local function wait_text(s: any, in_picker: boolean): string
	if s.launch_slow then return "仍在准备。可以取消后重试。" end
	if not in_picker then return "正在准备新会话…" end
	return if s.launch_phase == "harnesses" then "正在检查已安装的工具…" else "正在准备启动…"
end

local function launch_timeout_text(): string
	return if cli.status() then "后端仍在编译。编译完成后重试。" else "准备新会话超时。重试或选择另一个工具。"
end

local function begin_launch_wait(s: any, phase: string)
	end_launch_wait(s)
	local seq = s.launch_wait_seq
	s.launch_pending = true
	s.launch_slow = false
	s.launch_phase = phase
	-- A new attempt supersedes the banner of the last one.
	s.error = nil; s.error_reload = false
	if s.picker then
		s.launch_picker = s.picker
		s.picker.subtitle_backup = s.picker.subtitle
		s.picker.subtitle = wait_text(s, true)
	end
	local function current(): boolean return live(s) and s.launch_pending and s.launch_wait_seq == seq end
	s.launch_timers = {
		tern.timer(5000, function()
			if not current() then return end
			s.launch_slow = true
			if s.picker then s.picker.subtitle = wait_text(s, true) end
			s.cx:render()
		end),
		tern.timer(LAUNCH_TIMEOUT[phase], function()
			if not current() then return end
			local p = s.picker
			local text = launch_timeout_text()
			cancel_flow(s)
			-- Verified tools remain actionable after a plan timeout; survey seeds never do.
			if p then
				p.state = if p.data and p.data.verified then "ready" else "error"
				p.message = text
				for _, a in p.actions do if a.id == "retry-harnesses" then a.disabled = false end end
				s.picker = p; picker.settle(p)
			else s.error = text; s.error_reload = false end
			toast(s, "error", "无法准备新会话", text)
			s.cx:render()
		end),
	}
	s.cx:render()
end

local function request(s: any, payload: any, cb: (any) -> (), channel: string?, on_err: ((string) -> ())?)
	local key = channel or "request"
	s.tokens[key] = (s.tokens[key] or 0) + 1
	local token = s.tokens[key]
	local mode, flow = s.mode, s.flow or 0
	local function current(): boolean
		return live(s) and s.tokens[key] == token and s.mode == mode and (s.flow or 0) == flow
	end
	cli.request(payload, function(data, err)
		if not live(s) or s.tokens[key] ~= token then return end
		if key ~= "mutation" and (s.mode ~= mode or (s.flow or 0) ~= flow) then s.cx:render(); return end
		if err then
			if key == "mutation" then s.busy = false end
			if on_err then on_err(err) else s.error = err; s.error_reload = false end
		else cb(data) end
		s.cx:render()
	end, if key == "launch" or key == "harnesses" then current else nil)
end
-- Pinned rows lead in pin order; a pin whose row is hidden or gone matches nothing. The others keep
-- the manual order once there is one, and rows it does not know yet stay ahead of it. Without one the
-- newest activity leads, saved projects and folders alike; by creation, the backend's order stands.
local function arrange(s: any, groups: {any}, settings: any): {any}
	local pin_rank: {[string]: number}, rank: {[string]: number} = {}, {}
	for i, key in settings.pinned_projects or {} do pin_rank[key] = i end
	for i, key in settings.project_order or {} do rank[key] = i end
	local ordered, rest = {}, {}
	for _, p in groups do
		local key = project_key(s, p)
		p._pin = pin_rank[key]
		p._rank = rank[key] or 0
		table.insert(if p._pin then ordered else rest, p)
	end
	table.sort(ordered, function(a, b) return a._pin < b._pin end)
	local newest = settings.project_sort ~= "created"
	table.sort(rest, function(a, b)
		if a._rank ~= b._rank then return a._rank < b._rank end
		local at, bt = a.updated_ms or 0, b.updated_ms or 0
		return if newest and at ~= bt then at > bt else a._at < b._at
	end)
	return table.move(rest, 1, #rest, #ordered + 1, ordered)
end
-- Other tabs' sidebars take saved settings at once: a drag in a stale one would save its old order over this.
local function share_settings(s: any, settings: any)
	for other in panels do
		if not live(other) then panels[other] = nil
		elseif other ~= s and other.mode == "projects" and other.loaded and not other.busy then
			other.settings = settings
			other.projects = arrange(other, other.projects, settings)
			rebuild(other)
			-- A pane can outlive its panel instance after a plugin reload; one dead panel must not stop this save.
			if not pcall(function() other.cx:render() end) then panels[other] = nil end
		end
	end
end
local function mutate(s: any, payload: any, done: ((any) -> ())?, on_err: ((string) -> ())?)
	if s.busy then return end
	local conf, p = s.confirm, s.picker
	-- A dragged row has already moved: a banner coming and going would shift the list under the pointer.
	local verb = if payload.op == "project-order" then nil elseif payload.op == "delete" then "正在删除…" elseif payload.op == "project-remove" then "正在删除…" elseif payload.op == "source-ignore" then "正在忽略…" elseif payload.op == "source-unignore" then "正在取消忽略…" elseif payload.op == "relocate" then "正在重新关联…" elseif payload.op == "junk-delete" then "正在移到回收站…" elseif payload.op == "commit-apply" then "正在提交…" elseif payload.assignment then "正在移动…" elseif payload.archived == false or payload.op == "root-unhide" then "正在恢复…" else "正在保存…"
	s.busy = true; s.busy_label = verb
	if conf then conf.error = nil end
	if p then p.message = nil; p.busy_label = verb end
	request(s, payload, function(data)
		s.busy = false; s.busy_label = nil; s.error = nil
		if type(data) == "table" and type(data.settings) == "table" then share_settings(s, data.settings) end
		s.undo = nil
		if done then done(data) else toast(s, "success", "修改已保存") end
		reload(s)
	end, "mutation", function(err)
		s.busy_label = nil
		if conf and s.confirm == conf then conf.error = fmt.error(err)
		elseif p and s.picker == p then p.message = fmt.error(err)
		else s.error = err; s.error_reload = false end
		toast(s, "error", "未能完成修改", fmt.error(err))
		if on_err then on_err(err) end
	end)
end
local GIT_INTERVAL = 30
-- Git badges never block the list. Each folder keeps its own newest answer: a later request may ask for other
-- folders only (one the index just found), and must not discard an answer still on its way.
local function request_git(s: any)
	if s.mode ~= "projects" then return end
	local force = s.git_force == true
	local now = os.time()
	local roots, seen = {}, {}
	for _, p in s.projects do
		local root = first_folder(p)
		if root and not seen[root] then
			seen[root] = true
			local at = s.git_at[root]
			if force or type(at) ~= "number" or now - at >= GIT_INTERVAL then table.insert(roots, root) end
		end
	end
	if #roots == 0 then return end
	s.git_force = nil
	s.git_seq += 1
	local seq = s.git_seq
	for _, root in roots do s.git_at[root] = now; s.git_ver[root] = seq end
	cli.request({op = "git-status", roots = roots}, function(data: any, err: string?)
		if err ~= nil or not live(s) or type(data) ~= "table" then return end
		local repos = data.repos
		if type(repos) ~= "table" then return end
		for _, root in roots do
			local repo = repos[root]
			if s.git_ver[root] == seq then s.git[root] = if type(repo) == "table" then repo else nil end
		end
		s.cx:render()
	end)
end
local PRS_INTERVAL = 120
local PR_CHECK_GLYPH = {passing = "✓", failing = "✗", pending = "◔"}
local PR_CHECK_TIP = {passing = "检查通过", failing = "检查失败", pending = "检查进行中"}
local function pr_url_ok(url: any): boolean
	return type(url) == "string" and string.sub(url, 1, 19) == "https://github.com/"
end
local function open_pr_url(s: any, url: any): boolean
	if not pr_url_ok(url) then return false end
	s.cx:open(url)
	return true
end
local function pr_label(p: any): string
	if type(p) ~= "table" or p == NULL or type(p.number) ~= "number" then return "" end
	local parts = {"#" .. tostring(p.number)}
	local glyph = if type(p.checks) == "string" then PR_CHECK_GLYPH[p.checks] else nil
	if glyph then parts[1] ..= " " .. glyph end
	if p.draft == true then table.insert(parts, "草稿") end
	if p.state == "MERGED" then table.insert(parts, "已合并")
	elseif p.state == "CLOSED" then table.insert(parts, "已关闭") end
	if type(p.title) == "string" and p.title ~= "" then table.insert(parts, p.title) end
	return table.concat(parts, " ")
end
local function prs_available(s: any): boolean
	return s.settings.pr_status ~= false and s.prs_gh ~= "missing" and s.prs_gh ~= "unauthenticated" and s.prs_gh ~= "off"
end
local function pr_entry(s: any, root: any): any?
	if not prs_available(s) or type(root) ~= "string" then return nil end
	local entry = s.prs[root]
	if type(entry) ~= "table" or entry == NULL then return nil end
	return entry
end
local function pr_current_tooltip(s: any, root: any): string
	local entry = pr_entry(s, root)
	local current = entry and entry.current
	if type(current) ~= "table" or current == NULL then return "" end
	return pr_label(current)
end
-- PR rows in dock order: current first when present, then up to three other open PRs.
local function pr_list(s: any, r: any): {any}
	local entry = pr_entry(s, first_folder(r))
	if not entry then return {} end
	local rows, seen = {}, {}
	local current = entry.current
	if pr_label(current) ~= "" then
		table.insert(rows, {pr = current, current = true})
		seen[tostring(current.number)] = true
	end
	local open = entry.open
	if type(open) == "table" and open ~= NULL then
		local added = 0
		for _, p in open do
			if added >= 3 then break end
			if pr_label(p) ~= "" and not seen[tostring(p.number)] then
				seen[tostring(p.number)] = true
				table.insert(rows, {pr = p})
				added += 1
			end
		end
	end
	return rows
end
local function pr_block(s: any, r: any): any?
	local rows = pr_list(s, r)
	if #rows == 0 then return nil end
	local kids: {any} = {ui.node("text", {text = "拉取请求", role = "tern-projects.dock-prs-title"})}
	for _, item in rows do
		local p = item.pr
		-- The row may be cut off, and only its place says that it is the current branch's.
		local tip = (if item.current then "当前分支\n" else "") .. pr_label(p) .. (if type(p.checks) == "string" and PR_CHECK_TIP[p.checks] then "\n" .. PR_CHECK_TIP[p.checks] else "")
		local act = if pr_url_ok(p.url) then "pr-open=" .. fmt.pct(p.url) else nil
		table.insert(kids, c.button(pr_label(p), act, {size = "sm", variant = "ghost", key = "pr:" .. tostring(p.number), title = tip}))
	end
	return ui.el("div", {key = "prs", class = "tp-dock-prs", role = "tern-projects.dock-prs"}, kids)
end
local function pr_setting_desc(s: any): string
	if (s.prs_gh == "missing" or s.prs_gh == "unauthenticated" or s.prs_gh == "error") and type(s.prs_message) == "string" and s.prs_message ~= "" then
		return s.prs_message
	end
	return "通过 GitHub CLI（gh）查询，会访问网络。"
end
local function folder_ready(root: any): boolean
	if type(root) ~= "string" or root == "" then return false end
	local ok, exists = pcall(tern.fs.exists, root)
	return not ok or exists ~= false
end
local function request_prs(s: any)
	-- Used up at once: a refresh that meets no selected project must not force a later, ordinary request.
	local explicit = s.prs_force == true
	s.prs_force = nil
	if s.mode ~= "projects" or not s.loaded or s.settings.pr_status == false then return end
	local now = os.time()
	local row = s.rows[s.sel or ""]
	local selected = if row and row.kind == "project" then first_folder(row.ref) else nil
	local roots: {string} = {}
	if explicit then
		if folder_ready(selected) then table.insert(roots, selected :: string) end
	else
		local seen: {[string]: boolean} = {}
		local function offer(root: string?)
			if not root or seen[root] or not folder_ready(root) then return end
			seen[root] = true
			local at = s.prs_at[root]
			if type(at) ~= "number" or now - at >= PRS_INTERVAL then table.insert(roots, root) end
		end
		offer(selected)
		for _, p in s.projects do
			if s.expanded[project_key(s, p)] then offer(first_folder(p)) end
		end
	end
	if #roots == 0 then return end
	s.prs_seq += 1
	local seq = s.prs_seq
	local sent: {[string]: number} = {}
	for _, root in roots do
		s.prs_at[root] = now
		s.prs_ver[root] = seq
		sent[root] = seq
	end
	local payload: any = {op = "prs", roots = roots}
	if explicit then payload.refresh = true end
	cli.request(payload, function(data: any, err: string?)
		if not live(s) then return end
		-- Whether gh works is one answer for the panel: the newest request that came back gives it.
		local newest = seq > (s.prs_told or 0)
		if newest then s.prs_told = seq end
		if err ~= nil then
			if newest then s.prs_gh = "error"; s.prs_message = fmt.error(err); s.cx:render() end
			return
		end
		if type(data) ~= "table" or data == NULL then return end
		if newest then
			if type(data.gh) == "string" then s.prs_gh = data.gh end
			s.prs_message = if type(data.message) == "string" then data.message else nil
		end
		if type(data.repos) == "table" and data.repos ~= NULL then
			for _, repo in data.repos do
				if type(repo) == "table" and repo ~= NULL and type(repo.root) == "string" then
					local root = repo.root
					-- Merge by root: a late answer never loses to a request for other roots.
					if sent[root] ~= nil and s.prs_ver[root] == sent[root] then s.prs[root] = repo end
				end
			end
		end
		s.cx:render()
	end)
end
reload = function(s: any)
	if s.mode == "workspaces" then workspaces.library_changed(s); return end
	s.gen += 1
	local gen = s.gen
	local function accept(data: any, err: string?)
		if not live(s) or s.gen ~= gen then return end
		local key = recent_key(s)
		s.loading = false
		if err then
			s.error = err; s.error_reload = true
			if s.mode == "projects" and s.recent_pending == key then
				s.recent, s.recent_scope = {}, nil
				s.recent_error = key; s.recent_pending = nil; rebuild(s)
			end
		else
			s.error = nil; s.loaded = true
			if s.mode == "search" then s.results = data.sessions or {}; s.total = data.total or 0
			else
				s.projects = data.projects or {}; s.pinned = data.pinned or {}; s.marked = data.marked or {}; s.snoozed = data.snoozed or {}; s.settings = data.settings or s.settings; s.ignored_sources = data.ignored_sources or s.ignored_sources; s.hidden_total = data.hidden or 0; s.missing = data.missing or {}
				triage.arm_snooze(s)
				-- Only this scope's answer may replace its rows; a stale or mismatched reply is dropped.
				if s.mode == "projects" and s.recent_pending == key then
					s.recent = data.recent or {}; s.recent_scope = key; s.recent_error = nil; s.recent_pending = nil
				end
			end
			rebuild(s)
			if s.pending_follow then
				local pending = s.pending_follow
				if follow_chat(s, pending) then s.pending_follow = nil end
			end
			select_repo(s)
			request_git(s)
			request_prs(s)
			stat_update(s); fig_wake(s)
			if s.search_edge and s.mode == "search" then
				s.sel = s.order[if s.search_edge == "last" then #s.order else 1]
				s.search_edge = nil
			end
			-- A rebuild or page change can move the selection without input; the drawer follows it.
			follow_preview(s)
		end
		s.cx:render()
	end
	s.loading = true
	if s.mode == "search" then
		cli.request({op = "snapshot", view = "mine", per = 0, recent = 0}, function(data, err)
			if not live(s) or s.gen ~= gen or err or not data then return end
			s.settings = data.settings or s.settings
			s.ignored_sources = data.ignored_sources or s.ignored_sources
			s.project_list = data.projects or {}
			if s.project_id then
				local found = false
				for _, p in s.project_list do if tostring(p.id) == s.project_id then found = true; s.project_label = p.name end end
				if not found then s.project_id = nil; s.project_label = nil; s.search_cwd = nil; s.offset = 0; reload(s); return end
			end
			s.cx:render()
		end)
		local args = {"query", "--scope", s.scope, "--cwd", s.search_cwd or s.ctx_cwd, "--sort", s.sort, "--limit", tostring(SEARCH_PAGE), "--offset", tostring(s.offset), "--q", s.query.text}
		if s.project_id then table.insert(args, "--project-id"); table.insert(args, s.project_id) end
		cli.run(args, cli.TIMEOUT_QUERY, accept)
	else
		local key = recent_key(s)
		if s.recent_scope ~= key then
			-- Never show the previous scope's chats under the new scope while its snapshot runs; dropping the
			-- cached scope keeps the rows "loading" until this scope's own answer lands.
			s.recent, s.recent_error, s.recent_scope = {}, nil, nil
			rebuild(s)
		end
		s.recent_pending = if s.mode == "projects" then key else nil
		local packed, left = {}, 2
		local function finish()
			left -= 1
			if left > 0 then return end
			local base = packed.mine or {projects = {}}
			local groups = {}
			for _, p in base.projects or {} do p._kind = "project"; table.insert(groups, p) end
			-- Folders gone from disk are not workspaces to open; their chats stay in Recent and search.
			local missing = {}
			for _, d in (packed.dirs or {}).projects or {} do
				if d.missing then table.insert(missing, d)
				-- A folder saved as a project already has its row above.
				elseif not d.curated then d._kind = "dir"; table.insert(groups, d) end
			end
			for i, p in groups do p._at = i end
			accept({projects = arrange(s, groups, base.settings or {}), pinned = base.pinned, recent = base.recent, marked = base.marked, snoozed = base.snoozed, settings = base.settings, ignored_sources = base.ignored_sources, hidden = (packed.dirs or {}).hidden or 0, missing = missing}, packed.err)
		end
		-- One sidebar lists both: pinned rows, then user projects, then directories found in history.
		-- This folder reuses Search's Worktree scope in the backend.
		local mine_payload: any = {op = "snapshot", view = "mine", per = 25, recent = 15}
		if s.recent_filter == "folder" then mine_payload.recent_cwd = s.ctx_cwd end
		cli.request(mine_payload, function(data, err)
			packed.mine, packed.err = data, err
			finish()
		end)
		cli.request({op = "snapshot", view = "discovered", per = 25, recent = 0}, function(data)
			packed.dirs = data
			finish()
		end)
		-- The readout query: every visible chat's total, and how many were updated since local midnight.
		cli.run({"query", "--scope", "all", "--cwd", if s.ctx_cwd ~= "" then s.ctx_cwd else ".", "--sort", "updated", "--limit", tostring(TODAY_LIMIT), "--offset", "0", "--q", ""}, cli.TIMEOUT_QUERY, function(data, err)
			if not live(s) or s.gen ~= gen or err or type(data) ~= "table" then return end
			local d = os.date("*t")
			local midnight = os.time({year = d.year, month = d.month, day = d.day, hour = 0, min = 0, sec = 0}) * 1000
			local n = 0
			for _, chat in data.sessions or {} do if (chat.updated_ms or 0) >= midnight then n += 1 end end
			s.chat_total = data.total
			s.today = if n >= TODAY_LIMIT then tostring(TODAY_LIMIT) .. "+" else n
			stat_update(s); fig_wake(s); s.cx:render()
		end)
		if s.mode == "settings" then
			cli.request({op = "archived", limit = 1, offset = 0}, function(data, err)
				if not live(s) or err or not data then return end
				s.archived_total = data.total or 0
				s.cx:render()
			end)
		end
	end
end
local function refresh(s: any, automatic: boolean?)
	-- The window answers with the followed shell's folder (see lib/follow-cwd).
	s.cx:open("tern-projects-zh://follow?")
	if not automatic then workspaces.detect(s); s.git_force = true; s.prs_force = true end
	reload(s)
	if s.mode == "workspaces" then return end
	if s.indexing or not live(s) then return end
	s.indexing = true; s.index_t0 = os.clock(); fig_wake(s)
	cli.run({"index"}, cli.TIMEOUT_INDEX, function(_, err)
		if not live(s) then return end
		s.indexing = false
		if err then s.error = err; s.error_reload = false; s.cx:render() else s.indexed_at = os.time(); reload(s) end
	end)
end
-- Rows already read their state at render; only a change in 需要你 (or 工作中 while open) rebuilds them,
-- so the page and selection stay put otherwise. The drawer follows a selection that left.
function triage.show_live(s: any)
	stat_update(s); fig_wake(s)
	if s.mode == "projects" and select(4, attention_chats(s)) ~= s.attention_sig then rebuild(s); follow_preview(s) end
	s.cx:render()
end
-- Every tab has a sidebar, and Tern draws a repaint of a hidden one in full. One that no window shows
-- rests: no figures, no timed refresh. It keeps the live states it is sent and catches up when shown.
function triage.rest(s: any, resting: boolean)
	if (s.resting == true) == resting then return end
	s.resting = resting
	if resting then return end
	triage.show_live(s)
	if s.refresh_due then s.refresh_due = nil; refresh(s, true) end
end
local LIVE_LABEL: {[string]: string} = {working = "工作中", waiting_input = "等待输入", idle = "空闲", exited = "已退出"}
-- A folded group says which of its chats needs you most: 等待输入, 失败, 完成, 工作中, 已到时间, 未读.
-- An open one says only how unseen turns ended: its chat rows say the rest, and can be below those shown.
-- Returns that label, its span tone, and how many of the group's chats are in it.
-- shortcut: counts only the chats the group lists (at most 25); a live chat older than those is missed.
local function group_attention(s: any, p: any, open: boolean): (string?, string?, number)
	local order = if open then {"失败", "完成"} else {"等待输入", "失败", "完成", "工作中", "已到时间", "未读"}
	local counts, tones = {}, {}
	for _, chat in p.sessions or {} do
		if type(chat) == "table" then
			local state, _, unread, is_failed = live_state(s, chat)
			local label, tone
			if state == "working" then label, tone = "工作中", "muted" else label, tone = triage.chat_mark(chat, state, unread, is_failed) end
			if label then counts[label] = (counts[label] or 0) + 1; tones[label] = tone end
		end
	end
	for _, label in order do if counts[label] then return label, tones[label], counts[label] end end
	return nil, nil, 0
end
local function group_root(p: any): string
	if (p._kind or "project") == "project" then return (p.folders or {})[1] or "" end
	return p.root or ""
end
-- The Tern session a chat belongs in. Curated membership is the backend's decision, read off
-- the groups the panel holds (each lists at most `per` chats; the search panel holds curated
-- projects without chats): the group listing the chat's uid, else the curated project the chat
-- is explicitly assigned to. Otherwise the chat's indexed project (`project_label`: the
-- discovered group's own name, from the same `project_root`), so worktree and subfolder chats
-- stay with their project; a chat with no project root uses its own directory name. Two groups
-- sharing a name but not a root (`app` under two parents) get the parent folder appended.
local function session_name(s: any, chat: any): string
	local groups: {any} = if #s.projects > 0 then s.projects else (s.project_list or {})
	local mine: any = nil
	for _, p in groups do
		for _, c in p.sessions or {} do
			if c.uid == chat.uid then mine = p; break end
		end
		if mine then break end
	end
	if not mine and chat.assignment and chat.assignment.mode == "project" then
		for _, p in groups do
			if (p._kind or "project") == "project" and tostring(p.id) == tostring(chat.assignment.project_id) then mine = p; break end
		end
	end
	local name, root = "", ""
	if mine then
		name, root = project_name(mine), group_root(mine)
	else
		local label = chat.project_label
		if type(label) ~= "string" or label == "" or label == "No project" then return fmt.basename(chat.cwd or "") end
		name, root = label, (if type(chat.project_root) == "string" then chat.project_root else "")
	end
	for _, p in groups do
		if p ~= mine and project_name(p) == name and group_root(p) ~= root then
			local parent = fmt.basename((string.gsub(root, "[/\\][^/\\]+[/\\]*$", "")))
			return if parent ~= "" then name .. " (" .. parent .. ")" else name
		end
	end
	return name
end
-- Open dialogs, menus and the Recents page stay; only lists scoped to the folder reload.
local function follow_cwd(s: any, cwd: any): boolean
	if type(cwd) ~= "string" or cwd == "" or cwd == s.ctx_cwd then return false end
	s.ctx_cwd = cwd
	if s.mode == "projects" and s.recent_filter == "folder" then
		-- The old folder's chats leave the list: drop their selection (which would move the page to a
		-- neighbor) and their row menu (whose actions would find no row).
		if s.sel and string.sub(s.sel, 1, 7) == "recent:" then s.sel = nil end
		if s.menu and s.menu.target and string.sub(s.menu.target, 1, 7) == "recent:" then s.menu = nil end
		reload(s)
	elseif s.mode == "search" and s.scope ~= "all" and not s.search_cwd then s.offset = 0; s.page = 0; reload(s) end
	return true
end
local function live_chat_matches(chat: any, key: string): boolean
	local id = string.match(chat and chat.uid or "", "^[^:]+:(.+)$") or ""
	return id ~= "" and string.find(key, id, 1, true) ~= nil
end

local function live_row_key(s: any, key: string): string?
	for _, k in s.order do
		local row = s.rows[k]
		if row ~= nil and row.kind == "session" and live_chat_matches(row.ref, key) then return k end
	end
	return nil
end

local function select_live_row(s: any, key: string)
	s.sel = key
	s.want_repo = nil
	local idx = table.find(s.order, key)
	if idx then s.page = math.floor((idx - 1) / PAGE) end
	request_prs(s)
end

-- A live chat can be hidden under a collapsed project or subagent. Reveal its ancestors,
-- then select its row. The backend ships each project's full session tree.
local function reveal_live_chat(s: any, key: string): boolean
	if s.mode ~= "projects" then return false end
	local projects: {any} = s.projects or {}
	for _, p in projects do
		local chats: {any} = p.sessions or {}
		local by_uid: {[string]: any} = {}
		for _, chat in chats do
			if type(chat) == "table" and type(chat.uid) == "string" then by_uid[chat.uid] = chat end
		end
		for _, chat in chats do
			if type(chat) == "table" and live_chat_matches(chat, key) then
				local pk = project_key(s, p)
				s.expanded[pk] = true
				local cur = chat
				local seen: {[string]: boolean} = {}
				while type(cur.parent) == "string" and not seen[cur.uid] do
					seen[cur.uid] = true
					local pu = cur.parent
					if not by_uid[pu] then
						local prefixed = (cur.agent or "") .. ":" .. cur.parent
						if by_uid[prefixed] then pu = prefixed else break end
					end
					local parent = by_uid[pu]
					if not parent then break end
					s.expanded["subs:" .. parent.uid] = true
					cur = parent
				end
				persist_expanded(s)
				rebuild(s)
				local k = live_row_key(s, key)
				if not k then
					-- The chat can sit beyond the first five top-level sessions.
					s.more[pk] = true
					rebuild(s)
					k = live_row_key(s, key)
				end
				if k then select_live_row(s, k); return true end
				return false
			end
		end
	end
	return false
end

follow_chat = function(s: any, key: any): boolean
	if type(key) ~= "string" or key == "" then return false end
	local k = live_row_key(s, key)
	if k then select_live_row(s, k); return true end
	return reveal_live_chat(s, key)
end

-- Until a followed chat is indexed, the group of the sidebar's folder is selected instead:
-- a new sidebar, a changed folder and an unlisted chat each ask once (`want_repo`).
-- shortcut: exact folder match, so New chat still starts in a subfolder or worktree; ask the backend for the folder's group if those must select it too.
function triage.same_folder(path: any): string
	return if tern.runtime.os == "windows" then string.lower((string.gsub(tostring(path), "/", "\\"))) else tostring(path)
end
select_repo = function(s: any)
	if not s.want_repo or s.mode ~= "projects" or s.ctx_cwd == "" then return end
	local cwd = triage.same_folder(s.ctx_cwd)
	for _, p in s.projects do
		for _, root in if (p._kind or "project") == "project" then p.folders or {} else {p.root} do
			if triage.same_folder(root) == cwd then select_live_row(s, project_key(s, p)); return end
		end
	end
end

-- Opening a chat settles what brought it back: a hand-set 未读 and its reminder.
-- s.clearing tracks uids with a request in flight, since list copies of one chat are separate tables.
function triage.clear_marks(s: any, chat: any)
	if chat.unread ~= true and type(chat.snooze_until_ms) ~= "number" then return end
	s.clearing = s.clearing or {}
	if s.clearing[chat.uid] then return end
	s.clearing[chat.uid] = true
	local was_unread, was_snooze = chat.unread, chat.snooze_until_ms
	chat.unread = false; chat.snooze_until_ms = nil
	cli.request({op = "chats-update", uids = {chat.uid}, unread = false, snooze_until_ms = NULL}, function(_, err)
		s.clearing[chat.uid] = nil
		if err then chat.unread = was_unread; chat.snooze_until_ms = was_snooze end
		if not live(s) then return end
		if err then toast(s, "error", "未能清除标记", fmt.error(err)) else reload(s) end
	end)
end

local function resume(s: any, chat: any, command: string?, keep_id: boolean?)
	local r = chat.resume
	if type(r) ~= "table" then return end
	local cmd = command or r.command
	if command == nil and r.kind == "spawn" then
		(tern :: any).process.run(r.argv or {}, {timeout_ms = 10000}, function(result: any)
			if not live(s) then return end
			if result.status ~= 0 then toast(s, "error", "无法恢复会话", if result.stderr ~= "" then result.stderr else result.stdout) end
		end)
		if keep_id ~= false then triage.clear_marks(s, chat) end
		return
	end
	if type(cmd) ~= "string" or cmd == "" then return end
	if keep_id ~= false then triage.clear_marks(s, chat) end
	local link = "tern-projects-zh://resume?cwd=" .. fmt.pct(chat.cwd or "") .. "&cmd=" .. fmt.pct(cmd) .. "&name=" .. fmt.pct(session_name(s, chat))
	-- Restore keeps the chat id so the window focuses a running chat; fork omits it.
	if keep_id ~= false then link ..= "&id=" .. fmt.pct(string.match(chat.uid or "", "^[^:]+:(.+)$") or "") end
	s.cx:open(link)
end
local function copy(s: any, text: string, what: string)
	if text == "" then return end
	s.cx:copy(text)
	toast(s, "success", "已复制 " .. what)
end
-- The dock's copy button answers in place, for the chat it shows: a check for a moment, then its icon again.
local function mark_copied(s: any, chat: any)
	local row = s.rows[s.sel or ""]
	if not row or row.kind ~= "session" or row.ref.uid ~= chat.uid then return end
	local mark = {sel = s.sel}
	s.copied = mark
	tern.timer(1500, function()
		if not live(s) or s.copied ~= mark then return end
		s.copied = nil
		if s.sel == mark.sel then s.cx:render() end
	end)
end

-- Chat preview -------------------------------------------------------------------------------
-- A read-only drawer over the lower part of the panel; while open it follows the selection.
local PREVIEW_DELAY = 150 -- ms; arrowing through the list fetches only the chat it settles on
local function previewable(chat: any): boolean
	return chat ~= nil and (chat.agent == "omp" or chat.agent == "claude")
end
local function preview_title(title: any): string
	return if type(title) == "string" and title ~= "" then title else "会话预览"
end
-- One transcript request per panel: while it runs, only the newest wanted chat is remembered and
-- fetched when the answer lands. The drawer keeps the chat it shows until a new transcript arrives.
local function fetch_preview(s: any)
	local p = s.preview
	if s.preview_busy or not p.pending then return end
	local chat = p.pending
	p.pending = nil
	-- The panel owns the slot: an answer for a drawer closed meanwhile still frees it.
	s.preview_busy = true
	p.seq += 1
	local seq = p.seq
	cli.request({op = "transcript", uid = chat.uid}, function(data, err)
		if not live(s) then return end
		s.preview_busy = false
		-- A cleared drawer or a newer wanted chat drops this answer; seq also drops reopened ones.
		if s.preview == p and p.seq == seq and p.want == chat.uid then
			local ok = err == nil and type(data) == "table" and type(data.turns) == "table"
			p.agent = chat.agent
			p.title = if ok and type(data.title) == "string" and data.title ~= "" then data.title else preview_title(chat.title)
			p.data = if ok then data else nil
			p.error = if ok then nil else (err or "后端没有返回会话记录。")
			p.hint = nil
			s.cx:render()
		end
		if s.preview and s.preview.pending then fetch_preview(s) end
	end)
end
local function load_preview(s: any, chat: any, delay: number?)
	local p = s.preview
	p.pending = chat
	p.want = chat.uid
	p.hint = nil
	if delay then
		tern.timer(delay, function()
			if not live(s) or s.preview ~= p or p.pending ~= chat then return end
			fetch_preview(s)
		end)
	else
		fetch_preview(s)
	end
end
local function close_preview(s: any)
	s.preview = nil
end
-- The drawer no longer shows a chat: drop what it shows and anything still on its way.
local function clear_preview(s: any)
	local p = s.preview
	if not p or (p.want == nil and p.pending == nil and p.data == nil and p.error == nil) then return end
	p.seq += 1
	p.want = nil
	p.pending = nil
	p.data = nil
	p.error = nil
	p.agent = nil
	p.title = preview_title(nil)
	p.hint = "没有选中会话。"
end
-- Space, the dock button and the menu open the drawer on `chat`, or close it when it already shows that chat.
local function toggle_preview(s: any, chat: any)
	if s.preview and s.preview.want == chat.uid then close_preview(s); return end
	if not previewable(chat) then toast(s, "info", "只有 OMP 和 Claude Code 会话可以预览"); return end
	if not s.preview then
		-- Opening shrinks the list; bring the selected row back into view above the drawer.
		s.preview = {seq = 0, title = preview_title(chat.title), agent = chat.agent, reveal = true}
		local p = s.preview
		tern.timer(50, function()
			if not live(s) or s.preview ~= p then return end
			p.reveal = nil
			s.cx:render()
		end)
	end
	load_preview(s, chat)
end
follow_preview = function(s: any)
	if not s.preview then return end
	local row = s.rows[s.sel or ""]
	-- A project row or no selection at all leaves nothing to follow: stale text must not stay.
	if not row or row.kind ~= "session" then clear_preview(s); return end
	-- Other harnesses still replace the shown chat, with the backend's "not available" notice.
	if row.ref.uid == s.preview.want then return end
	load_preview(s, row.ref, PREVIEW_DELAY)
end

-- Project editor -------------------------------------------------------------------------

local function focus_editor_field(s: any)
	local d = s.editor
	if not d then return end
	if d.browser then return end
	s.cx:frame({{"focus", if d.focus == "name" then NAME_FIELD else NULL}})
end
local function open_editor(s: any, p: any?)
	cancel_flow(s)
	s.editor = editor.new(p)
	s.editor.origin_mode = s.mode
	local draft = s.editor
	if not p and tern.runtime.os == "windows" then triage.pick_folder(s, nil)
	elseif not p and s.ctx_cwd ~= "" then
		request(s, {op = "folders", path = s.ctx_cwd, cwd = s.ctx_cwd, offset = 0, limit = 1}, function(data)
			if s.editor == draft and #draft.folders == 0 then editor.add_folder(draft, data.path) end
		end, "prefill", function() end)
	end
	s.cx:render(); focus_editor_field(s)
end
-- Lists `path` (typed text when nil). `opts.filter` keeps a partial name filter; otherwise the
-- field is rewritten to the listed folder followed by "/".
local function browse(s: any, path: string?, opts: any?)
	local d = s.editor
	if not d or not d.browser then return end
	local b = d.browser
	local o = opts or {}
	b.gen += 1
	local gen, text = b.gen, path or b.picker.query.text
	b.busy = true
	editor.sync_browser(d)
	cli.request({op = "folders", path = text, cwd = s.ctx_cwd, offset = 0, limit = 100}, function(data, err)
		if not live(s) or s.editor ~= d or d.browser ~= b or b.gen ~= gen then return end
		b.busy = false
		if err then
			b.error = fmt.error(err)
			b.entries = {}; b.total = 0; b.parent = nil; b.listing = nil
		else
			b.error = nil; b.loaded = true
			b.listing = data.path
			b.parent = if type(data.parent) == "string" then data.parent else nil
			b.entries = data.entries or {}; b.total = data.total or 0
			b.picker.selected = nil
			if o.filter then b.filter = o.filter else
				b.filter = ""
				local shown = fmt.path(data.path)
				tf.set(b.picker.query, if string.sub(shown, -1) == "/" then shown else shown .. "/")
			end
		end
		editor.sync_browser(d)
		s.cx:render()
	end)
	s.cx:render()
end
-- Adds a folder to the open project form: Explorer's own dialog on Windows, the built-in browser
-- elsewhere and when that dialog fails. The dialog is a separate window the form does not block,
-- so its answer goes to the project form open by then.
function triage.pick_folder(s: any, start: string?)
	local from = start or s.ctx_cwd
	local function built_in()
		editor.open_browser(s.editor, from)
		s.cx:frame({{"focus", NULL}})
		browse(s, from)
	end
	if tern.runtime.os ~= "windows" then built_in(); return end
	if s.folder_dialog then toast(s, "info", "目录选择窗口已经打开"); return end
	s.folder_dialog = true
	cli.request({op = "folder-pick", path = from, cwd = s.ctx_cwd}, function(data, err)
		s.folder_dialog = false
		local d = s.editor
		if not live(s) or not d or d.browser then return end
		if err then
			toast(s, "error", "无法用资源管理器选择目录", fmt.error(err))
			built_in()
			return
		end
		if type(data.path) == "string" then editor.add_folder(d, data.path) end
		s.cx:render(); focus_editor_field(s)
	end)
end
local function browse_more(s: any)
	local d = s.editor
	local b = d and d.browser
	if not b or not b.listing or b.busy then return end
	local gen, offset = b.gen, #b.entries
	b.busy = true
	cli.request({op = "folders", path = b.listing, cwd = s.ctx_cwd, offset = offset, limit = 100}, function(data, err)
		if not live(s) or s.editor ~= d or d.browser ~= b or b.gen ~= gen then return end
		b.busy = false
		if err then b.error = err else
			for _, e in data.entries or {} do table.insert(b.entries, e) end
			b.total = data.total or b.total
		end
		editor.sync_browser(d)
		s.cx:render()
	end)
end
-- The field changed: filter the listed folder, or list the folder the text now names.
local function browser_query(s: any)
	local d = s.editor
	local b = d and d.browser
	if not b then return end
	local dir, base = editor.split(b.picker.query.text)
	b.error = nil
	if dir == nil or editor.is_listing(b, dir) then
		b.filter = base
		b.gen += 1; b.busy = false
		editor.sync_browser(d)
		return
	end
	b.filter = base
	b.gen += 1
	-- The text now names a different folder: no old row may authorize acceptance.
	b.busy = true; b.target = nil
	editor.sync_browser(d)
	local gen = b.gen
	tern.timer(140, function()
		if live(s) and s.editor == d and d.browser == b and b.gen == gen then browse(s, dir, {filter = base}) end
	end)
end
local launch_plan: (any, string, boolean) -> ()
local harness_picker: (any, string) -> ()
local start_launch: (any, boolean) -> ()
local function confirm_relink(s: any, group: any, target: string)
	local from = group.root or ""
	local omp = tonumber(group.omp_count) or 0
	local other = (tonumber(group.count) or 0) - omp
	s.confirm = {
		kind = "relink",
		title = "重新关联目录？",
		body = {
			c.note("原路径：" .. fmt.path(from)),
			c.note("新位置：" .. fmt.path(target)),
			c.note(tostring(omp) .. " 个 OMP 会话会移到新位置。其他工具的 " .. tostring(other) .. " 个会话保持原样。文件不会移动。"),
		},
		buttons = {{id = "cancel", label = "取消"}, {id = "relink-confirm", label = "重新关联", variant = "primary"}},
		focus = 2,
		data = {from = from, to = target},
	}
end
local function browser_intent(s: any, intent: string?, value: string?)
	local d = s.editor
	if not d or not d.browser or not intent then return end
	local b = d.browser
	if intent == "close" then
		d.browser = nil
		if d.launch_only or d.relink then s.editor = nil end
		s.cx:render(); focus_editor_field(s)
	elseif intent == "open" or intent == "complete" then browse(s, value)
	elseif intent == "browse" then browse(s, nil)
	elseif intent == "query" then browser_query(s)
	elseif intent == "more" then browse_more(s)
	elseif intent == "add" then
		local target = b.target
		if not target or b.busy then return end
		if d.relink then
			s.editor = nil
			confirm_relink(s, d.relink, target)
			s.cx:render()
			return
		end
		if d.launch_only then
			s.launch_target = {cwd = target, label = fmt.basename(fmt.path(target))}
			s.editor = nil
			start_launch(s, d.choose_harness == true)
			return
		end
		if table.find(d.folders, target) then return end
		editor.add_folder(d, target)
		d.browser = nil; d.focus = "add-folder"
		s.cx:render(); focus_editor_field(s)
	end
end
local function editor_intent(s: any, intent: string?, value: string?)
	local d = s.editor
	if not d or not intent then return end
	if intent == "focus" then focus_editor_field(s); return end
	if intent == "cancel" then s.editor = nil; s.tokens.prefill = (s.tokens.prefill or 0) + 1; s.cx:frame({{"focus", NULL}}); return end
	if intent == "browse" then
		-- Start beside the primary folder: related folders usually share its parent.
		local parent = if tern.runtime.os == "windows" then "^(.+\\)[^\\]+$" else "^(.+)/[^/]+/?$"
		triage.pick_folder(s, if d.folders[1] then (string.match(d.folders[1], parent) or d.folders[1]) else nil)
		return
	end
	if intent == "model" then
		if editor.action(d, "model") == "model" then
			s.cx:open("tern-projects-zh://prompt?kind=model&key=" .. fmt.pct(d.token) .. "&value=" .. fmt.pct(d.default_model or ""))
		end
		return
	end
	if intent == "save" then
		if s.busy then return end
		d.attempted = true
		if not editor.valid(d) then focus_editor_field(s); return end
		s.busy = true; s.busy_label = "正在保存…"; d.error = nil
		local default_harness = if type(d.default_harness) == "string" then d.default_harness else NULL
		local default_model = if type(d.default_harness) == "string" and type(d.default_model) == "string" and d.default_model ~= "" then d.default_model else NULL
		cli.request({op = "project-save", id = d.id, name = d.name.text, icon = d.icon, folders = (tern.json :: any).array(d.folders), cwd = s.ctx_cwd, default_harness = default_harness, default_model = default_model}, function(data, err)
			if not live(s) then return end
			s.busy = false; s.busy_label = nil
			if s.editor ~= d then
				if err then toast(s, "error", "无法保存项目", fmt.error(err))
				else toast(s, "success", "已保存 " .. d.name.text, if data and data.project and data.project.hidden then "已被忽略的源目录隐藏。在 设置 → 忽略的源目录 中恢复。" else nil) end
				reload(s); return
			end
			if err then d.error = fmt.error(err) else
				s.editor = nil; s.view = "mine"
				s.mode = if d.origin_mode == "workspaces" and s.workspaces.available then "workspaces" else "projects"
				local p = data and data.project
				if p and not p.hidden then
					local key = "project:" .. tostring(p.id); s.sel = key; s.expanded[key] = true; persist_expanded(s)
					if s.mode == "workspaces" then s.workspaces.selected = key end
				else s.sel = nil end
				toast(s, "success", if d.id then "已保存 " .. d.name.text else "已创建 " .. d.name.text,
					if p and p.hidden then "已被忽略的源目录隐藏。在 设置 → 忽略的源目录 中恢复。" else nil)
				s.cx:frame({{"focus", NULL}})
				reload(s)
			end
			s.cx:render()
		end)
		return
	end
	-- Form controls ("icon", "primary", "remove-folder", "add-folder", ...)
	local next = editor.action(d, intent, value)
	if next then editor_intent(s, next, nil) else focus_editor_field(s) end
end

-- Pickers --------------------------------------------------------------------------------

local function open_picker(s: any, spec: any)
	cancel_flow(s)
	s.picker = picker.new(spec)
	s.cx:frame({{"focus", NULL}})
end
local function relink_picker(s: any)
	local items = {}
	for _, g in s.missing or {} do
		local omp = tonumber(g.omp_count) or 0
		local root = g.root or ""
		local reason = if omp == 0 then "只有 OMP 会话可以移动" else nil
		table.insert(items, {
			id = root,
			label = g.label or fmt.basename(root),
			detail = fmt.path(root) .. " · " .. tostring(omp) .. " 个 OMP 会话" .. (if reason then " · " .. reason else ""),
			icon = "folder",
			disabled = reason,
			title = reason or root,
			data = g,
		})
	end
	open_picker(s, {
		kind = "relink",
		title = "重新关联目录",
		subtitle = "选择原目录已不存在的分组",
		icon = "folder",
		noun = "目录",
		state = "ready",
		items = items,
		empty = "没有目录已不存在。",
		actions = {
			{id = "close", label = "取消", keys = {"esc"}},
			{id = "choose", label = "重新关联", keys = {"enter"}, primary = true},
		},
	})
end
local function pr_picker(s: any, key: string)
	local row = s.rows[key]
	if not row or row.kind ~= "project" then return end
	local rows = pr_list(s, row.ref)
	if #rows == 0 then return end
	local items = {}
	for _, item in rows do
		local p = item.pr
		local id = if type(p.url) == "string" then p.url else "pr:" .. tostring(p.number)
		table.insert(items, {
			id = id,
			label = pr_label(p),
			detail = if item.current then "当前分支" else nil,
			icon = "branch",
			title = pr_label(p),
		})
	end
	open_picker(s, {
		kind = "prs",
		title = "拉取请求",
		subtitle = project_name(row.ref),
		icon = "branch",
		noun = "拉取请求",
		state = "ready",
		items = items,
		empty = "没有拉取请求。",
		actions = {
			{id = "close", label = "取消", keys = {"esc"}},
			{id = "choose", label = "打开", keys = {"enter"}, primary = true},
		},
	})
end
local function project_items(projects: any, current: string?): {any}
	local names: {[string]: number} = {}
	for _, p in projects do names[p.name] = (names[p.name] or 0) + 1 end
	local out = {}
	for _, p in projects do
		local folders = p.folders or {}
		local detail = if names[p.name] > 1 and folders[1] then fmt.path(folders[1]) else fmt.plural(p.count or 0, "chat")
		table.insert(out, {id = tostring(p.id), label = p.name, detail = detail, icon = p.icon or "folder", group = "项目"})
	end
	return out
end
local function load_projects(s: any, p: any, prefix: {any})
	request(s, {op = "snapshot", view = "mine", per = 0, recent = 0}, function(data)
		if s.picker ~= p then return end
		s.project_list = data.projects or {}
		local items = table.clone(prefix)
		for _, it in project_items(s.project_list, nil) do table.insert(items, it) end
		p.items = items; p.state = "ready"
		picker.settle(p)
	end, "choices", function(err) if s.picker == p then p.state = "error"; p.message = fmt.error(err) end end)
end
local function move_picker(s: any, chats: {any})
	if #chats == 0 then return end
	local chat = chats[1]
	local single = #chats == 1
	local current = if single then (if chat.assignment and chat.assignment.mode == "project" then tostring(chat.assignment.project_id) else (chat.assignment and chat.assignment.mode or "automatic")) else "automatic"
	local matches = {}
	if single and current == "automatic" then
		for _, p in s.projects do
			for _, session in p.sessions or {} do if session.uid == chat.uid then table.insert(matches, project_name(p)); break end end
		end
	end
	local prefix = {
		{id = "automatic", label = "自动", detail = if #matches > 0 then table.concat(matches, " · ") else "按目录匹配", title = if #matches > 0 then "匹配 " .. table.concat(matches, ", ") else "使用会话的原目录", icon = "folder"},
		{id = "none", label = "无项目", detail = "仅最近", icon = "slash-circle"},
	}
	local uids = {}
	for _, c in chats do table.insert(uids, c.uid) end
	open_picker(s, {kind = "move", title = "移到项目", subtitle = if single then (chat.title or chat.uid) else tostring(#chats) .. " 个会话", icon = "folder-go", noun = "项目", search = true, placeholder = "筛选项目", state = "loading", items = prefix, current = if single then {current} else {}, selected = if single then current else nil, data = {uids = uids, bulk = not single},
		actions = {{id = "close", label = "取消", keys = {"esc"}}, {id = "choose", label = "移动", keys = {"enter"}, primary = true}}})
	load_projects(s, s.picker, prefix)
end
function triage.snooze_picker(s: any, chats: {any})
	if #chats == 0 then return end
	local uids = {}
	local any_time, unread_count = false, 0
	for _, c in chats do
		table.insert(uids, c.uid)
		if type(c.snooze_until_ms) == "number" then any_time = true end
		if c.unread == true then unread_count += 1 end
	end
	-- Undo only when one payload restores every chat's prior reminder and unread state.
	local undo_mode = if any_time then "none" elseif unread_count == #chats then "unread" elseif unread_count == 0 then "clear" else "none"
	local items = {}
	for _, t in fmt.reminder_times(os.time()) do
		-- Narrow sheets have ~60 px for detail: relative labels get clock only, 下周一 gets date only.
		local clock = fmt.clock(t.at * 1000)
		local detail = nil
		if t.label == "1 小时后" or t.label == "3 小时后" then
			detail = string.sub(clock, -5)
		elseif t.label == "下周一 09:00" then
			detail = string.match(clock, "^(%d+月%d+日)")
		end
		table.insert(items, {id = tostring(t.at), label = t.label, detail = detail, title = clock, icon = "clock", data = {at = t.at}})
	end
	open_picker(s, {kind = "snooze", title = "稍后提醒", subtitle = if #chats == 1 then (chats[1].title or chats[1].uid) else tostring(#chats) .. " 个会话", icon = "clock", noun = "时间", state = "ready", items = items, data = {uids = uids, bulk = #chats > 1, undo = undo_mode},
		actions = {{id = "close", label = "取消", keys = {"esc"}}, {id = "choose", label = "提醒", keys = {"enter"}, primary = true}}})
end
-- Ending idle chats: the window half ends them (`sweep_idle` in window.luau); the panel owns the
-- threshold in tern.kv, in minutes, with no key while it is off.
function triage.idle_minutes(): number
	local ok, minutes = pcall(tern.kv.get, "tpzh-idle-minutes")
	return if ok and type(minutes) == "number" then minutes else 0
end
function triage.idle_label(minutes: number): string
	return if minutes == 0 then "关" elseif minutes < 60 then tostring(minutes) .. " 分钟" else tostring(minutes // 60) .. " 小时"
end
function triage.idle_picker(s: any)
	local items = {}
	for _, minutes in {0, 30, 60, 120, 240, 480, 1440} do
		table.insert(items, {id = tostring(minutes), label = triage.idle_label(minutes), data = {minutes = minutes}})
	end
	local current = tostring(triage.idle_minutes())
	open_picker(s, {kind = "idle", title = "结束空闲会话", subtitle = "OMP 会话空闲多久后结束", icon = "clock", noun = "时间", state = "ready", items = items, selected = current, current = {current},
		actions = {{id = "close", label = "取消", keys = {"esc"}}, {id = "choose", label = "确定", keys = {"enter"}, primary = true}}})
end
function triage.save_idle(s: any, minutes: number)
	local ok, err = pcall(tern.kv.set, "tpzh-idle-minutes", if minutes > 0 then minutes else nil)
	if not ok then toast(s, "error", "无法保存设置", tostring(err)); return end
	toast(s, "success", if minutes > 0 then "空闲超过 " .. triage.idle_label(minutes) .. "的会话会自动结束" else "不再自动结束空闲会话")
end
-- A threshold can end chats at once, so the window first says which (`idle-preview`).
function triage.ask_idle(s: any, minutes: number)
	if minutes == triage.idle_minutes() then return end
	if minutes == 0 then triage.save_idle(s, 0); return end
	s.idle_ask = minutes
	s.cx:open("tern-projects-zh://idle?minutes=" .. tostring(minutes))
	tern.timer(3000, function()
		if s.idle_ask ~= minutes or not live(s) then return end
		s.idle_ask = nil
		toast(s, "error", "设置没有保存", "Tern 窗口没有回应，请在侧栏里重试。")
	end)
end
function triage.idle_answer(s: any, data: any)
	local minutes = s.idle_ask
	if minutes == nil or data.minutes ~= minutes then return end
	s.idle_ask = nil
	if type(data.error) == "string" then toast(s, "error", "设置没有保存", data.error); return end
	local titles = data.titles or {}
	if #titles == 0 then triage.save_idle(s, minutes); return end
	cancel_flow(s)
	s.confirm = {kind = "idle", title = "结束空闲会话？", body = {
		c.note("OMP 会话空闲超过 " .. triage.idle_label(minutes) .. "会自动结束。对话记录保留，在侧栏点会话可以恢复。"),
		c.note("开启后一分钟内会结束这 " .. tostring(#titles) .. " 个会话："),
		triage.lines(titles),
		c.note("正在显示、工作中、等待输入、结果还没看过、有后台任务或有未发送文字的会话不会结束。", "muted"),
	}, buttons = {{id = "cancel", label = "取消"}, {id = "idle-confirm", label = "开启", variant = "primary"}}, focus = 1, data = {minutes = minutes}}
end
local function filter_picker(s: any)
	local prefix = {{id = "all", label = "全部项目", detail = "不按项目筛选", icon = "layers"}}
	local current = s.project_id or "all"
	open_picker(s, {kind = "filter", title = "按项目筛选", subtitle = "在指定项目内搜索", icon = "funnel", noun = "项目", search = true, placeholder = "筛选项目", state = "loading", items = prefix, current = {current}, selected = current,
		actions = {{id = "close", label = "取消", keys = {"esc"}}, {id = "choose", label = "筛选", keys = {"enter"}, primary = true}}})
	load_projects(s, s.picker, prefix)
end
local function launch_label(s: any): string?
	local t = s.launch_target
	return t and t.label
end
harness_picker = function(s: any, purpose: string)
	local default = s.settings.default_harness
	local is_default = purpose == "default"
	local where = launch_label(s)
	local seeds = {}
	if is_default then table.insert(seeds, {id = "ask", label = "每次询问", icon = "help", disabled = true}) end
	for _, id in {"omp", "claude", "codex", "pi", "opencode", "cursor"} do table.insert(seeds, {id = id, label = fmt.agent_label(id), icon = fmt.agent_icon(id), disabled = true}) end
	local actions = {{id = "close", label = "取消", keys = {"esc"}}, {id = "retry-harnesses", label = "重新检查工具", keys = {"ctrl+r"}, disabled = true}, {id = "choose", label = if is_default then "设为默认" else "开始会话", keys = {"enter"}, primary = true}}
	if not is_default then table.insert(actions, {id = "choose-default", label = "启动并设为默认", keys = {if tern.runtime.os == "macos" then "cmd+enter" else "ctrl+enter"}, disabled = true, ["end"] = true}) end
	open_picker(s, {
		kind = if is_default then "default-harness" else "harness",
		title = if is_default then "默认工具" else "新会话",
		subtitle = if is_default then "新会话启动时使用" elseif where then "在以下位置启动：" .. where else "选择工具",
		icon = if is_default then "sliders" else "pen",
		noun = "工具",
		state = "loading",
		message = nil,
		items = seeds,
		current = if is_default then {if type(default) == "string" then default else "ask"} else {},
		actions = actions,
		data = {purpose = purpose, verified = false},
	})
	local p = s.picker
	if not is_default and s.default_unavailable then p.subtitle = s.default_unavailable end
	if not is_default then begin_launch_wait(s, "harnesses") end
	request(s, {op = "harnesses"}, function(data)
		if s.picker ~= p then return end
		end_launch_wait(s)
		local items = {}
		local installed = false
		if is_default then table.insert(items, {id = "ask", label = "每次询问", detail = "每次新会话都要选择工具", icon = "help"}) end
		local folders = s.launch_target and s.launch_target.folders or 1
		for _, h in data.harnesses or {} do
			if h.installed then installed = true end
			local badges = {}
			if h.id == default then table.insert(badges, {text = "默认", tone = "accent"}) end
			local capability = if h.multi_root then fmt.plural(folders, "folder") else "仅主目录"
			local reason = if type(h.reason) == "string" and h.reason ~= "" then h.reason else "未安装"
			local lower_reason = string.lower(reason)
			local short_reason = if string.find(lower_reason, "not found", 1, true) then "未安装" elseif h.id == "cursor" then "不是 Cursor Agent" elseif string.find(lower_reason, "updat", 1, true) then "需要更新" else "不可用"
			table.insert(items, {
				id = h.id, label = h.label, icon = fmt.agent_icon(h.id), tone = fmt.agent_tone(h.id, s.settings.icon_style),
				detail = if h.installed then (if is_default then nil else capability) else short_reason,
				disabled = if h.installed then nil else reason,
				title = if h.installed then h.path else reason,
				badges = badges,
			})
		end
		p.items = items; p.state = "ready"; p.data.verified = true
		for _, a in p.actions do if a.id == "choose-default" then a.disabled = not installed end end
		if is_default then
			p.selected = if type(default) == "string" then default else "ask"
		else
			-- A missing or unavailable default must not stay selected; settle picks the first usable tool.
			p.selected = nil
			if type(default) == "string" then
				for _, it in items do if it.id == default and not it.disabled then p.selected = default end end
			end
		end
		picker.settle(p)
	end, "harnesses", function(err)
		if s.picker == p then
			end_launch_wait(s)
			p.state = "error"; p.message = fmt.error(err)
			for _, a in p.actions do if a.id == "retry-harnesses" then a.disabled = false end end
		end
	end)
end
local function load_archived_page(s: any, p: any, offset: number)
	p.state = "loading"
	request(s, {op = "archived", offset = offset, limit = 50}, function(data)
		if s.picker ~= p then return end
		s.archived = data.sessions or {}; s.archived_total = data.total or 0
		p.data.offset = offset
		local items = {}
		for _, chat in s.archived do
			local where = fmt.agent_label(chat.agent) .. " · " .. fmt.basename(chat.cwd or "")
			local remind = if type(chat.snooze_until_ms) == "number" and chat.snooze_until_ms > os.time() * 1000 then " · 稍后提醒：" .. fmt.clock(chat.snooze_until_ms) else ""
			table.insert(items, {id = chat.uid, label = chat.title or chat.uid, detail = where .. " · " .. fmt.age(chat.updated_ms or 0), title = fmt.agent_label(chat.agent) .. " · " .. fmt.path(chat.cwd or "") .. remind, icon = fmt.agent_icon(chat.agent), tone = fmt.agent_tone(chat.agent, s.settings.icon_style)})
		end
		p.items = items; p.total = s.archived_total; p.state = "ready"
		p.subtitle = if s.archived_total == 0 then "已从列表和搜索中隐藏" else "第 " .. tostring(offset + 1) .. "–" .. tostring(offset + #items) .. " 个，共 " .. tostring(s.archived_total) .. " 个 · 已从列表和搜索中隐藏"
		for _, a in p.actions do
			if a.id == "archived-prev" then a.disabled = offset == 0
			elseif a.id == "archived-next" then a.disabled = offset + 50 >= s.archived_total end
		end
		picker.settle(p)
	end, "archived", function(err) if s.picker == p then p.state = "error"; p.message = fmt.error(err) end end)
end
local function archived_picker(s: any)
	open_picker(s, {kind = "archived", title = "已归档会话", subtitle = "已从列表和搜索中隐藏", icon = "inbox", noun = "已归档会话", search = true, placeholder = "筛选本页", state = "loading", items = {}, empty = "没有已归档会话", data = {offset = 0},
		layout = "cards",
		actions = {{id = "close", label = "关闭", keys = {"esc"}}, {id = "archived-prev", label = "上一个", keys = {"ctrl+p"}, disabled = true}, {id = "archived-next", label = "下一个", keys = {"ctrl+n"}, disabled = true}, {id = "archived-delete", label = "永久删除…", keys = {if tern.runtime.os == "macos" then "cmd+backspace" else "ctrl+backspace"}, danger = true, ["end"] = true}, {id = "archived-restore", label = "恢复", keys = {"enter"}, primary = true}}})
	load_archived_page(s, s.picker, 0)
end
-- Exact persisted paths are the removal identity; the backend owns path matching.
local function set_ignored_items(s: any, p: any, list: {any})
	s.ignored_sources = list
	local items = {}
	for _, rule in list do
		table.insert(items, {id = rule.path, label = rule.path, title = rule.path, mono = true, icon = "folder", detail = "包括子目录和工作树"})
	end
	p.items = items; p.state = "ready"; p.message = nil
	picker.settle(p)
end
local function load_ignored(s: any, p: any)
	p.state = "loading"; p.message = nil
	for _, a in p.actions do if a.id == "ignored-retry" then a.disabled = true end end
	request(s, {op = "source-ignores"}, function(data)
		if s.picker == p then set_ignored_items(s, p, data.ignored_sources or {}) end
	end, "ignored", function(err)
		if s.picker ~= p then return end
		p.state = "error"; p.message = fmt.error(err)
		for _, a in p.actions do if a.id == "ignored-retry" then a.disabled = false end end
	end)
end
local function ignored_picker(s: any)
	open_picker(s, {kind = "ignored", title = "忽略的源目录", subtitle = "每条规则隐藏一个目录及其子目录。规则互相独立：取消忽略一个目录后，只要它的上级目录仍被忽略，它就仍然隐藏。",
		icon = "slash-circle", noun = "忽略的源目录", search = true, placeholder = "筛选目录", state = "loading", items = {}, empty = "没有忽略的源目录。在发现的目录上用「忽略源目录…」添加。",
		actions = {{id = "close", label = "关闭", keys = {"esc"}}, {id = "ignored-retry", label = "重试", keys = {"ctrl+r"}, disabled = true}, {id = "unignore", label = "取消忽略", keys = {"enter"}, primary = true}}})
	load_ignored(s, s.picker)
end

-- Launching ------------------------------------------------------------------------------

local function launch_route(s: any, plan: any)
	if not live(s) then return end
	if type(plan.cwd) ~= "string" or plan.cwd == "" or type(plan.command) ~= "string" or plan.command == "" or string.find(plan.cwd, "[%z\r\n]") or string.find(plan.command, "[%z\r\n]") then s.error = "启动方案不完整。"; return end
	clear_launch_claim(s)
	launch_nonce += 1
	local created = os.time()
	local nonce = tostring(created) .. "-" .. tostring(tern.now()) .. "-" .. tostring(s.cx.pane) .. "-" .. tostring(launch_nonce)
	local key = "launch:" .. nonce
	local name = s.launch_target and s.launch_target.label or ""
	local ok, err = pcall(tern.kv.set, key, {pane = s.cx.pane, cwd = plan.cwd, command = plan.command, name = name, created = created})
	if not ok then s.error = "无法授权启动会话：" .. tostring(err); return end
	-- Each request owns its own short-lived, payload-bound key. A different window cannot
	-- overwrite it, and the route must consume it before creating a tab.
	local claim: any = {key = key}
	s.launch_claim = claim
	claim.timer = tern.timer(LAUNCH_CLAIM_LIFETIME * 1000, function()
		if s.launch_claim == claim then clear_launch_claim(s) end
	end)
	s.picker = nil; s.confirm = nil; s.pending_plan = nil
	local opened, failure = pcall(function()
		s.cx:open("tern-projects-zh://launch?n=" .. fmt.pct(nonce) .. "&cwd=" .. fmt.pct(plan.cwd) .. "&cmd=" .. fmt.pct(plan.command) .. "&name=" .. fmt.pct(name))
	end)
	if not opened then clear_launch_claim(s); s.error = "无法打开会话启动：" .. tostring(failure) end
end
launch_plan = function(s: any, harness: string, from_default: boolean)
	local target = s.launch_target
	if not target then return end
	s.launch_harness = harness
	begin_launch_wait(s, "launch-plan")
	if s.picker then s.picker.state = "loading"; s.picker.message = "正在准备启动…" end
	local payload = {op = "launch-plan", harness = harness, project_id = target.project_id, cwd = target.cwd}
	request(s, payload, function(plan)
		end_launch_wait(s)
		if #(plan.warnings or {}) == 0 then launch_route(s, plan); return end
		s.pending_plan = plan
		s.picker = nil
		-- Backend warnings name each omitted folder; group them instead of repeating sentences.
		local unsupported, missing, notes = {}, {}, {}
		for _, w in plan.warnings do
			local gone, why = string.match(w, "^Additional source folder was not added because it is missing or unreadable: (.-) %((.*)%)$")
			local omitted = string.match(w, "^Additional source folder was not added: (.+)$")
			if gone then table.insert(missing, {path = gone, why = why})
			elseif omitted then table.insert(unsupported, {path = omitted})
			elseif not string.match(w, " will open the primary folder only%.") then table.insert(notes, w) end
		end
		local label = fmt.agent_label(harness)
		local function folder_row(path: string, icon: string, tag: any?, title: string?): any
			local kids: {any} = {ui.node("icon", {name = icon, tone = if icon == "warn" then "warning" else nil}), ui.node("text", {text = display_path(path, math.max(18, (s.cols or 44) - 20)), truncate = "start", grow = 1, title = title or path, role = "tern-projects.path"})}
			if tag then table.insert(kids, tag) end
			return ui.el("div", {class = "tp-folder" .. (if icon == "folder-open" then " primary" else " omitted")}, kids)
		end
		local body: {any} = {}
		if #unsupported > 0 then
			table.insert(body, c.note(label .. " 每个会话只能打开一个目录，所以本会话在主目录启动。"))
		else
			table.insert(body, c.note("部分目录无法打开。会话将在不带它们的情况下启动。"))
		end
		table.insert(body, ui.el("div", {class = "tp-folders"}, {folder_row(plan.cwd, "folder-open", ui.el("span", {class = "tp-tag", text = "主目录"}))}))
		local left_out = {}
		for _, f in unsupported do table.insert(left_out, folder_row(f.path, "slash-circle")) end
		for _, f in missing do table.insert(left_out, folder_row(f.path, "warn", ui.el("span", {class = "tp-tag warn", text = "不可用"}), f.why)) end
		if #left_out > 0 then
			table.insert(body, c.label("未包含"))
			table.insert(body, ui.el("div", {class = "tp-folders"}, left_out))
		end
		for _, n in notes do table.insert(body, c.note(n)) end
		if #unsupported > 0 and #(plan.manual_commands or {}) == 0 then
			table.insert(body, c.note(label .. " 没有在会话启动后添加目录的命令。", "muted"))
		end
		for i, cmd in plan.manual_commands or {} do
			table.insert(body, ui.el("div", {class = "tp-cmd"}, {ui.node("text", {text = cmd, truncate = "end", grow = 1, role = "tern-projects.command"}), c.button("复制", "confirm=copy-manual-" .. tostring(i), {size = "xs"})}))
		end
		local where = target.label or "本项目"
		s.confirm = {kind = "launch", title = if #unsupported > 0 then "只在 " .. where .. " 的主目录启动 " .. label .. "？" else "在 " .. where .. " 启动 " .. label .. "，不含不可用目录？", body = body,
			buttons = {{id = "cancel", label = "取消"}, {id = "launch-accept", label = "在以下位置启动：" .. fmt.basename(plan.cwd), variant = "primary"}}, focus = 2, data = plan}
	end, "launch", function(err)
		end_launch_wait(s)
		local message = fmt.error(err)
		if target.project_id and string.find(err, "主目录缺失或无法读取", 1, true) then
			s.picker = nil
			s.confirm = {kind = "missing-primary", title = "主目录不可用", body = {c.note(message), c.note("编辑项目以选择另一个主目录。")},
				buttons = {{id = "cancel", label = "取消"}, {id = "edit-launch-project", label = "编辑项目…", variant = "primary"}}, focus = 1, data = target}
		elseif from_default and (string.find(err, " CLI is not installed", 1, true) or string.find(err, " is unavailable:", 1, true)) then
			-- The default tool is gone: say why and hand over to the picker instead of failing quietly.
			s.default_unavailable = fmt.agent_label(harness) .. " 不可用。" .. message
			toast(s, "error", "无法准备新会话", message)
			harness_picker(s, "launch")
		elseif s.picker then s.picker.state = "ready"; s.picker.message = message; toast(s, "error", "无法准备新会话", message)
		else s.error = err; s.error_reload = false; toast(s, "error", "无法准备新会话", message) end
	end)
end
local function launch_target_for(s: any, key: string?): boolean
	local row = s.rows[key or s.sel or ""]
	if row and row.kind == "session" then
		while row.tree_parent do row = s.rows[row.tree_parent] or row end
		row = s.rows[row.parent] or row
	elseif row and row.parent then row = s.rows[row.parent] end
	if row and row.kind == "project" then
		local p = row.ref
		s.launch_target = if (p._kind or "project") == "project" then {project_id = tostring(p.id), label = project_name(p), folders = #(p.folders or {}), default_harness = if type(p.default_harness) == "string" then p.default_harness else nil} else {cwd = p.root, label = project_name(p), folders = 1}
		return true
	end
	if row and row.kind == "session" and type(row.ref.cwd) == "string" and row.ref.cwd ~= "" then
		s.launch_target = {cwd = row.ref.cwd, label = session_name(s, row.ref), folders = 1}; return true
	end
	if s.ctx_cwd ~= "" then s.launch_target = {cwd = s.ctx_cwd, label = fmt.basename(fmt.path(s.ctx_cwd)), folders = 1}; return true end
	return false
end
start_launch = function(s: any, choose: boolean)
	local target = s.launch_target
	local project_tool = if target and type(target.default_harness) == "string" then target.default_harness else nil
	local default = s.settings.default_harness
	s.default_unavailable = nil
	-- Choosing a tool asks; otherwise the project's tool, then the global default, then the picker.
	if not choose then
		local harness = if type(project_tool) == "string" then project_tool elseif type(default) == "string" then default else nil
		if harness then launch_plan(s, harness, true); return end
	end
	harness_picker(s, "launch")
end
local function new_chat(s: any, key: string?, choose: boolean)
	if s.launch_pending then return end
	cancel_flow(s)
	if not launch_target_for(s, key) then
		s.editor = editor.new({name = "", folders = {}})
		s.editor.launch_only = true; s.editor.choose_harness = choose
		editor.open_browser(s.editor, nil)
		s.editor.browser.picker.title = "新会话"
		s.editor.browser.picker.subtitle = "选择起始目录"
		browse(s, nil)
		return
	end
	start_launch(s, choose)
end

-- Manual order -------------------------------------------------------------------------------

-- The project row next to `key` in its section: pinned rows and the others sort apart.
local function project_beside(s: any, key: string?, dir: number): string?
	local row = s.rows[key or ""]
	if not row or row.kind ~= "project" then return nil end
	local i = table.find(s.projects, row.ref)
	local other = if i then s.projects[i + dir] else nil
	return if other and (other._pin ~= nil) == (row.ref._pin ~= nil) then project_key(s, other) else nil
end
-- Puts one project row before or after another and saves its section's order.
local function move_project(s: any, key: string, target: string, side: string)
	local from, to = s.rows[key], s.rows[target]
	if s.busy or key == target or not from or not to or from.kind ~= "project" or to.kind ~= "project" then return end
	local pinned = from.ref._pin ~= nil
	if (to.ref._pin ~= nil) ~= pinned then
		toast(s, "info", "置顶项目和其他项目分开排序", if pinned then "取消置顶后再拖到下面。" else "置顶后再拖到上面。")
		return
	end
	local list = table.clone(s.projects)
	local old = table.find(list, from.ref)
	if not old then return end
	table.remove(list, old)
	local at = (table.find(list, to.ref) or #list) + (if side == "after" then 1 else 0)
	if at == old then return end
	table.insert(list, at, from.ref)
	local keys = {}
	for _, p in list do if (p._pin ~= nil) == pinned then table.insert(keys, project_key(s, p)) end end
	local first = not pinned and #(s.settings.project_order or {}) == 0
	-- Show the move now; a snapshot already on its way still has the old order.
	s.gen += 1
	s.projects = list
	rebuild(s)
	mutate(s, {op = "project-order", keys = keys, pinned = pinned}, function()
		if first then toast(s, "info", "已改为手动排序", "面板选项里可以恢复自动排序。") end
	end, function() reload(s) end)
end
-- Moves a project row one place, for the keyboard and the menu, and keeps it in view.
local function step_project(s: any, key: string, dir: number)
	local target = project_beside(s, key, dir)
	if not target or s.busy then return end
	s.sel = key
	move_project(s, key, target, if dir < 0 then "before" else "after")
	s.reveal = true
	tern.timer(50, function() if live(s) then s.reveal = nil; s.cx:render() end end)
end

-- One notice at a time: the last archive, hide or reminder can be taken back for five seconds.
function triage.offer_undo(s: any, text: string, payload: any)
	local notice = {text = text, payload = payload}
	s.undo = notice
	tern.timer(5000, function()
		if not live(s) or s.undo ~= notice then return end
		s.undo = nil
		s.cx:render()
	end)
end
function triage.run_undo(s: any)
	local notice = s.undo
	if not notice or s.busy then return end
	s.undo = nil
	mutate(s, notice.payload, function() toast(s, "success", "已撤销") end, function() if not s.undo then triage.offer_undo(s, notice.text, notice.payload) end end)
end

-- Multi-select of chats by uid; one chat can sit in several sections.
function triage.clear_picks(s: any)
	s.picked = {}
	s.pick_anchor = nil
end
function triage.picked_chats(s: any): {any}
	local out, seen = {}, {}
	for _, key in s.order do
		local row = s.rows[key]
		if row and row.kind == "session" and s.picked and s.picked[row.ref.uid] and not seen[row.ref.uid] then
			seen[row.ref.uid] = true
			table.insert(out, row.ref)
		end
	end
	return out
end
function triage.pick(s: any, key: string, mode: string)
	local row = s.rows[key]
	if not row then return end
	s.picked = s.picked or {}
	if mode == "toggle" and row.kind == "session" then
		s.picked[row.ref.uid] = not s.picked[row.ref.uid] or nil
		s.pick_anchor = key
	elseif mode == "range" then
		local anchor_idx = s.pick_anchor and table.find(s.order, s.pick_anchor)
		local anchor_key = s.pick_anchor
		if not anchor_idx or not s.rows[s.pick_anchor] or s.rows[s.pick_anchor].kind ~= "session" then
			anchor_key, anchor_idx = nil, nil
		end
		if not anchor_idx and s.sel and s.rows[s.sel] and s.rows[s.sel].kind == "session" then
			anchor_key, anchor_idx = s.sel, table.find(s.order, s.sel)
		end
		local end_idx = table.find(s.order, key)
		if not anchor_idx and row.kind ~= "session" then return end
		if not anchor_idx or not anchor_key then anchor_key, anchor_idx = key, end_idx end
		if not anchor_idx or not end_idx then return end
		s.pick_anchor = anchor_key
		local next_picked = {}
		for i = math.min(anchor_idx, end_idx), math.max(anchor_idx, end_idx) do
			local r = s.rows[s.order[i]]
			if r and r.kind == "session" then next_picked[r.ref.uid] = true end
		end
		s.picked = next_picked
	end
	if next(s.picked) ~= nil then close_preview(s) end
end
function triage.picks_action(s: any, act: string)
	s.menu = nil
	if act == "picks-clear" then triage.clear_picks(s); return end
	if s.busy then return end
	local chats = triage.picked_chats(s)
	if #chats == 0 then return end
	if #chats > 200 then toast(s, "info", "一次最多处理 200 个会话"); return end
	if act == "picks-archive" then
		local uids = {}
		for _, chat in chats do table.insert(uids, chat.uid) end
		mutate(s, {op = "chats-update", uids = uids, archived = true}, function()
			triage.clear_picks(s)
			triage.offer_undo(s, "已归档 " .. tostring(#uids) .. " 个会话", {op = "chats-update", uids = uids, archived = false})
		end)
	elseif act == "picks-delete…" then
		triage.confirm_deletes(s, chats)
	elseif act == "picks-move" then
		move_picker(s, chats)
	elseif act == "picks-snooze" then
		triage.snooze_picker(s, chats)
	end
end

-- Menus and confirmations -------------------------------------------------------------------

-- One action list per row kind; "-" marks a separator in both the keyboard and the right-click menu.
local function menu_entries(s: any, key: string): {string}
	local row = s.rows[key]
	if not row then return {} end
	if row.kind == "session" then
		if s.picked and s.picked[row.ref.uid] and next(s.picked, (next(s.picked))) ~= nil then
			return {"picks-archive", "picks-move", "picks-snooze", "-", "picks-delete…", "-", "picks-clear"}
		end
		-- mark-read covers an unseen turn too (it opens the seen route): 失败 / 完成 / 已到时间 / 未读.
		local _, _, m_unread, m_failed = live_state(s, row.ref)
		local has_mark_read = m_unread or m_failed or row.ref.unread == true or triage.is_due(row.ref)
		local future_reminder = type(row.ref.snooze_until_ms) == "number" and row.ref.snooze_until_ms > os.time() * 1000
		local ids = {"resume", "copy-resume-command", "copy-chat-id", "-", if row.ref.pinned then "unpin" else "pin", "move-to-project…", if has_mark_read then "mark-read" else "mark-unread", if future_reminder then "unsnooze" else "snooze…", if row.ref.archived then "restore" else "archive", "-", if s.mode == "search" then "search-options" else "panel-options", "-", "delete-permanently…"}
		if previewable(row.ref) then table.insert(ids, 2, "preview") end
		if row.subs then table.insert(ids, 4, "toggle-subs") end
		local copy_at = (table.find(ids, "copy-chat-id") or 3) + 1
		table.insert(ids, copy_at, "copy-path")
		if type(row.ref.branch) == "string" and row.ref.branch ~= "" then table.insert(ids, copy_at + 1, "copy-branch") end
		-- New actions go before the separator so preview and toggle-subs keep their slots.
		local resume_info = row.ref.resume
		local restore_cmd = if type(resume_info) == "table" then resume_info.restore_command else nil
		local fork_cmd = if type(resume_info) == "table" then resume_info.fork_command else nil
		local sep = table.find(ids, "-") or (#ids + 1)
		if row.ref.interrupted == true and not live_state(s, row.ref) and type(restore_cmd) == "string" and restore_cmd ~= "" then
			table.insert(ids, sep, "restore-run")
			sep += 1
		end
		if type(fork_cmd) == "string" and fork_cmd ~= "" then table.insert(ids, sep, "fork"); sep += 1 end
		table.insert(ids, sep, "rename"); sep += 1
		local state = live_state(s, row.ref)
		if state ~= nil and state ~= "exited" and row.ref.agent == "omp" then table.insert(ids, sep, "ask"); sep += 1 end
		if state == "working" then table.insert(ids, sep, "interrupt") end
		return ids
	elseif row.kind == "project" then
		local pin = if row.ref._pin then "unpin-project" else "pin-project"
		local entries = {"new-chat", "new-chat-with…"}
		if #pr_list(s, row.ref) > 0 then table.insert(entries, "open-pr…") end
		local repo = s.git[first_folder(row.ref) or ""]
		if repo and type(repo.dirty) == "number" and repo.dirty > 0 then table.insert(entries, "ai-commit…") end
		table.insert(entries, "-")
		table.insert(entries, pin)
		if project_beside(s, key, -1) then table.insert(entries, "move-up") end
		if project_beside(s, key, 1) then table.insert(entries, "move-down") end
		if (row.ref._kind or "project") == "project" then
			table.insert(entries, "edit-project…")
			table.insert(entries, "remove-project…")
		else
			table.insert(entries, "save-as-project…")
			-- Chats without a working directory group under an empty root; there is no folder to ignore.
			if (row.ref.root or "") ~= "" then table.insert(entries, "ignore-source-folder…") end
			table.insert(entries, "hide-dir")
			if type(row.ref.junk) == "string" then table.insert(entries, "recycle-dir") end
		end
		if first_folder(row.ref) then
			table.insert(entries, "copy-path")
			local branch = s.git[first_folder(row.ref)] and s.git[first_folder(row.ref)].branch
			if type(branch) == "string" and branch ~= "" then table.insert(entries, "copy-branch") end
		end
		table.insert(entries, "-")
		table.insert(entries, "panel-options")
		return entries
	end
	return {}
end
local function menu_ids(s: any, key: string): {string}
	local out = {}
	for _, id in menu_entries(s, key) do if id ~= "-" then table.insert(out, id) end end
	return out
end
local MENU_META: {[string]: any} = {
	["resume"] = {label = "恢复", icon = "play", hint = {"enter"}},
	["restore-run"] = {label = "续跑", icon = "play"},
	["fork"] = {label = "分叉会话", icon = "branch"},
	["rename"] = {label = "重命名…", icon = "pen"},
	["ask"] = {label = "追问…", icon = "message"},
	["interrupt"] = {label = "中断", icon = "stop"},
	["preview"] = {label = "预览", icon = "eye"},
	["copy-resume-command"] = {label = "复制恢复命令", icon = "copy", hint = {"ctrl", "y"}},
	["copy-chat-id"] = {label = "复制会话 ID", icon = "hash"},
	["copy-path"] = {label = "复制目录路径", icon = "folder"},
	["copy-branch"] = {label = "复制分支名", icon = "branch"},
	["toggle-subs"] = {label = "展开/收起子代理", icon = "tree", hint = {"left", "right"}},
	["pin"] = {label = "置顶", icon = "pin"},
	["unpin"] = {label = "取消置顶", icon = "pin"},
	["move-to-project…"] = {label = "移到项目…", icon = "folder-go"},
	["mark-read"] = {label = "标为已读", icon = "check"},
	["mark-unread"] = {label = "标为未读", icon = "message"},
	["snooze…"] = {label = "稍后提醒…", icon = "clock"},
	["unsnooze"] = {label = "取消稍后提醒", icon = "clock"},
	["show-snoozed"] = {label = "显示稍后提醒的会话", icon = "clock"},
	["hide-snoozed"] = {label = "收起稍后提醒的会话", icon = "clock"},
	["picks-snooze"] = {label = "所选会话稍后提醒…", icon = "clock"},
	["show-working"] = {label = "显示工作中的会话", icon = "play"},
	["hide-working"] = {label = "收起工作中的会话", icon = "play"},
	["archive"] = {label = "归档", icon = "inbox"},
	["restore"] = {label = "恢复", icon = "undo"},
	["delete-permanently…"] = {label = "永久删除…", icon = "trash", tone = "error"},
	["new-chat"] = {label = "新会话", icon = "pen", hint = {if tern.runtime.os == "macos" then "cmd" else "ctrl", "n"}},
	["search-options"] = {label = "搜索选项…", icon = "sliders", hint = {"shift", "f10"}},
	["panel-options"] = {label = "面板选项…", icon = "sliders"},
	["new-chat-with…"] = {label = "新建会话，指定工具…", icon = "sparkle", hint = {"shift", if tern.runtime.os == "macos" then "cmd" else "ctrl", "n"}},
	["ai-commit…"] = {label = "AI 提交…", icon = "wand"},
	["open-pr…"] = {label = "打开拉取请求…", icon = "branch"},
	["pin-project"] = {label = "置顶项目", icon = "pin"},
	["unpin-project"] = {label = "取消置顶", icon = "pin"},
	["move-up"] = {label = "上移", icon = "arrow-up", hint = {"alt", "up"}},
	["move-down"] = {label = "下移", icon = "arrow-down", hint = {"alt", "down"}},
	["auto-order"] = {label = "恢复自动排序", icon = "clock"},
	["edit-project…"] = {label = "编辑项目…", icon = "sliders"},
	["remove-project…"] = {label = "删除项目…", icon = "trash", tone = "error"},
	["save-as-project…"] = {label = "保存为项目…", icon = "folder-plus"},
	["hide-dir"] = {label = "从列表隐藏", icon = "slash-circle"},
	["recycle-dir"] = {label = "移到回收站…", icon = "trash", tone = "error"},
	["ignore-source-folder…"] = {label = "忽略源目录…", icon = "slash-circle"},
	["create"] = {label = "新建项目…", icon = "plus"},
	["refresh"] = {label = "刷新", icon = "redo", hint = {"ctrl", "r"}},
	["scope=workspace"] = {label = "当前工作树", icon = "folder"},
	["scope=repository"] = {label = "当前仓库", icon = "code"},
	["scope=all"] = {label = "全部会话", icon = "layers"},
	["filter"] = {label = "按项目筛选…", icon = "funnel"},
	["filter-project=all"] = {label = "清除项目筛选", icon = "x"},
	["sort=updated"] = {label = "排序：最近", icon = "clock"},
	["sort=relevance"] = {label = "排序：相关度", icon = "sparkle"},
	["recent=folder"] = {label = "最近：此目录", icon = "folder"},
	["recent=all"] = {label = "最近：全部会话", icon = "layers"},
	["picks-archive"] = {label = "归档所选会话", icon = "inbox"},
	["picks-move"] = {label = "移动所选会话…", icon = "folder-go"},
	["picks-delete…"] = {label = "永久删除所选会话…", icon = "trash", tone = "error"},
	["picks-clear"] = {label = "取消选择", icon = "x", hint = {"esc"}},
}
-- The right-click menu Tern draws natively. A bare id would be labelled from itself in English
-- ("copy-chat-id" → "Copy chat id"), so every row carries the keyboard menu's Chinese label.
local function native_menu(s: any, key: string): {any}
	local out: {any} = {}
	for _, id in menu_entries(s, key) do
		local meta = MENU_META[id]
		table.insert(out, if meta then {id = id, label = meta.label, icon = meta.icon, keys = meta.hint, danger = meta.tone == "error"} else id)
	end
	-- Tern appends its own Copy row; naming it here keeps it last and in Chinese.
	table.insert(out, "-")
	table.insert(out, {id = "copy", label = "复制"})
	return out
end
local function open_menu(s: any, key: string?)
	key = key or s.sel
	cancel_flow(s)
	if not key or not s.rows[key] or (s.rows[key].kind ~= "session" and s.rows[key].kind ~= "project") then
		local ids = if s.mode == "search" then {"scope=workspace", "scope=repository", "scope=all", "-", "filter", "filter-project=all", "-", "sort=updated", "sort=relevance"} else {"new-chat", "new-chat-with…", "create", "-", "recent=folder", "recent=all", "-", "refresh"}
		local refresh_at = table.find(ids, "refresh")
		if s.mode ~= "search" and refresh_at then
			if #(s.settings.project_order or {}) > 0 then table.insert(ids, refresh_at, "auto-order"); refresh_at += 1 end
			if s.show_working then
				table.insert(ids, refresh_at, "hide-working")
				refresh_at += 1
			elseif s.stat_shown and s.stat_shown[3] ~= "0" then
				table.insert(ids, refresh_at, "show-working")
				refresh_at += 1
			end
			if #(s.snoozed or {}) > 0 then table.insert(ids, refresh_at, if s.show_snoozed then "hide-snoozed" else "show-snoozed") end
		end
		s.menu = {ids = ids, selected = ids[1], title = if s.mode == "search" then "搜索选项" else "项目"}
		return
	end
	local row = s.rows[key]
	if not row or (row.kind ~= "session" and row.kind ~= "project") then return end
	local ids = menu_entries(s, key)
	s.sel = key
	s.menu = {target = key, ids = ids, selected = ids[1]}
end
local function confirm_remove(s: any, p: any)
	cancel_flow(s)
	s.remove_id = tostring(p.id)
	s.confirm = {kind = "remove", title = "删除「" .. project_name(p) .. "”?", body = {
		c.note("项目已从侧栏移除。会话与目录不会被删除。手动移入的会话会回到按目录匹配。"),
	}, buttons = {{id = "cancel", label = "取消"}, {id = "remove-confirm", label = "删除项目", variant = "danger"}}, focus = 1}
end
local function confirm_ignore(s: any, p: any)
	cancel_flow(s)
	local path = p.root or ""
	s.confirm = {kind = "ignore", title = "忽略源目录？", body = {
		ui.el("div", {class = "tp-subject"}, {
			ui.node("icon", {name = "folder"}),
			ui.el("div", {class = "tp-subject-t"}, {ui.node("text", {text = path, lines = 3, title = path, role = "tern-projects.path"})}),
		}),
		c.note("在此目录及其任何子目录（包括工作树）中启动的会话，会从项目、最近、已置顶、搜索和计数中隐藏，现在和以后都是。"),
		c.note("不删除也不移动任何内容。会话、项目、置顶和归档状态保持不变。"),
		c.note("可以随时在 设置 → 忽略的源目录 中撤销。", "muted"),
	}, buttons = {{id = "cancel", label = "取消"}, {id = "ignore-confirm", label = "忽略目录", variant = "primary"}}, focus = 1, data = {path = path}}
end
local RECYCLE_KIND = {empty = "空目录", name = "名字像临时目录", scratch = "工具的临时位置"}
local function path_key(path: string): string
	local key = string.lower((string.gsub(path, "\\", "/")))
	while #key > 1 and string.sub(key, -1) == "/" do key = string.sub(key, 1, -2) end
	return key
end
local function path_at_or_under(path: string, root: string): boolean
	local inner, outer = path_key(path), path_key(root)
	if outer == "" then return false end
	if inner == outer then return true end
	if outer == "/" then return string.sub(inner, 1, 1) == "/" end
	return string.sub(inner, 1, #outer + 1) == outer .. "/"
end
local function size_text(bytes: number): string
	if bytes < 1024 then return tostring(math.floor(bytes)) .. " B" end
	if bytes < 1024 * 1024 then return string.format("%.1f KB", bytes / 1024) end
	return string.format("%.1f MB", bytes / (1024 * 1024))
end
-- A pane whose cwd is at or under the folder, or a listed chat of the group that is live, blocks recycling.
local function group_in_use(s: any, p: any): boolean
	if type(p) ~= "table" then return false end
	local root = if type(p.root) == "string" then p.root else ""
	if root == "" then return false end
	for _, pane in tern.pane.list() do
		if type(pane) == "table" and type(pane.cwd) == "string" and pane.cwd ~= "" and path_at_or_under(pane.cwd, root) then return true end
	end
	for _, chat in p.sessions or {} do
		local state = live_state(s, chat)
		if state ~= nil and state ~= "exited" then return true end
	end
	return false
end
local function confirm_recycle(s: any, p: any)
	if type(p) ~= "table" or type(p.root) ~= "string" or p.root == "" then return end
	local root = p.root
	if group_in_use(s, p) then
		toast(s, "error", "有终端或会话正在使用这个目录")
		return
	end
	cancel_flow(s)
	local function subject(): any
		return ui.el("div", {class = "tp-subject"}, {
			ui.node("icon", {name = "trash", tone = "error"}),
			-- Every line of it: this is the last look before the folder goes (a Windows path here is under 260 characters).
			ui.el("div", {class = "tp-subject-t"}, {ui.node("text", {text = root, lines = 20, title = root, role = "tern-projects.path"})}),
		})
	end
	s.confirm = {kind = "recycle", title = "移到回收站？", body = {subject(), ui.el("div", {class = "tp-loading"}, {ui.node("spinner", {style = "ring"}), ui.el("span", {text = "正在检查目录内容…"})})},
		buttons = {{id = "cancel", label = "取消"}}, focus = 1, data = {root = root, group = p}}
	local conf = s.confirm
	request(s, {op = "junk-check", root = root}, function(data)
		if s.confirm ~= conf then return end
		local body: {any} = {subject()}
		if type(data) == "table" and type(data.blocked_reason) == "string" then
			table.insert(body, c.banner("recycle-blocked", "warning", "warn", data.blocked_reason))
			conf.buttons = {{id = "cancel", label = "取消"}}
		elseif type(data) == "table" and type(data.token) == "string" and data.token ~= "" then
			local files = tonumber(data.files) or 0
			local bytes = tonumber(data.bytes) or 0
			table.insert(body, c.note(tostring(files) .. " 个文件，共 " .. size_text(bytes)))
			local reason = RECYCLE_KIND[data.kind]
			if type(reason) == "string" then table.insert(body, c.note(reason .. "。")) end
			table.insert(body, c.note("会话记录不会删除。可以从回收站恢复。"))
			conf.data.token = data.token
			conf.buttons = {{id = "cancel", label = "取消"}, {id = "recycle-confirm", label = "移到回收站", variant = "danger"}}
		else
			table.insert(body, c.banner("recycle-error", "error", "warn", "无法检查目录内容"))
			conf.buttons = {{id = "cancel", label = "取消"}}
		end
		conf.body = body
		conf.focus = 1
	end, "junk-check", function(err)
		if s.confirm ~= conf then return end
		conf.body = {subject(), c.banner("recycle-error", "error", "warn", fmt.error(err))}
		conf.buttons = {{id = "cancel", label = "取消"}}
		conf.focus = 1
	end)
end
-- Runs Tern's CLI, which reaches every pane of this Tern whichever tab or session shows it.
function triage.tern(argv: {string}, done: (string?, string?) -> ())
	local full = table.move(argv, 1, #argv, 2, {"tern"})
	local ok, err = pcall((tern :: any).process.run, full, {timeout_ms = 5000}, function(result: any)
		if result.status == 0 then done(result.stdout or "", nil) else done(nil, if (result.stderr or "") ~= "" then result.stderr else "tern " .. argv[1] .. " 失败") end
	end)
	if not ok then done(nil, tostring(err)) end
end
-- Read now, not from the polled `s.live`: that is seconds old and names no panes.
function triage.inspect(done: (any?, string?) -> ())
	triage.tern({"inspect", "--json"}, function(out, err)
		local ok, listing = pcall(tern.json.decode, out or "")
		if out and ok and type(listing) == "table" then done(listing, nil) else done(nil, err or "tern inspect 没有返回窗格列表") end
	end)
end
-- The panes that run a chat this preview removes. OMP's transcript is matched whole: a subagent opened on
-- its own writes inside its parent's folder, so its path names the parent's id and never its own.
-- Codex and OpenCode only name the chat on their command line.
function triage.chat_panes(p: any, listing: any): {string}
	local id = string.match(p.uid or "", "^[^:]+:(.+)$") or ""
	local source = string.match(p.source or "", "^omp:(.+)$") or ""
	local folder = string.gsub(source, "%.jsonl$", "")
	local out = {}
	for _, pane in listing.panes or {} do
		local runs = false
		if p.agent == "omp" then
			local file = pane.omp_session_file
			runs = source ~= "" and type(file) == "string" and (path_key(file) == path_key(source) or path_at_or_under(file, folder))
		elseif p.agent == "claude" then
			runs = p.pane == tostring(pane.pane)
		elseif id ~= "" and type(pane.exited) ~= "number" then
			for _, arg in pane.args or {} do if string.find(tostring(arg), id, 1, true) then runs = true end end
		end
		if runs then table.insert(out, tostring(pane.pane)) end
	end
	return out
end
-- Counts each preview's panes. A chat open in one can still go; one open where no pane shows it cannot.
function triage.find_open(previews: {[number]: any}, done: () -> ())
	triage.inspect(function(listing, err)
		if err then tern.log.warn("tern-projects-zh: cannot list panes: " .. err) end
		for _, p in previews do
			p.panes = if listing then #triage.chat_panes(p, listing) else 0
			if p.open == true then
				p.blocked_reason = if p.panes > 0 then nil else tostring(p.blocked_reason) .. "。没有找到运行它的 Tern 窗格：它可能由上级会话占用，或在 Tern 之外打开。"
			end
		end
		done()
	end)
end
-- Closes the chat's panes and answers the tabs they were in.
function triage.close_panes(p: any, done: ({[number]: boolean}, string?) -> ())
	triage.inspect(function(listing, err)
		if not listing then done({}, err); return end
		local tabs: {[number]: boolean}, panes = {}, triage.chat_panes(p, listing)
		for _, session in listing.sessions or {} do
			for _, tab in session.tabs or {} do
				for _, block in tab.blocks or {} do if table.find(panes, tostring(block.id)) then tabs[tab.id] = true end end
			end
		end
		local left, failed = #panes, nil
		if left == 0 then done(tabs, nil); return end
		for _, pane in panes do
			triage.tern({"close", pane}, function(_, why)
				failed = failed or why
				left -= 1
				if left == 0 then done(tabs, failed) end
			end)
		end
	end)
end
-- A tab left with only its sidebar still stands for the deleted chat: close it, so Tern shows the next tab.
-- A session's last tab stays, with the sidebar as its empty state. This panel's own tab goes last.
function triage.leave_tabs(s: any, tabs: {[number]: boolean})
	if next(tabs) == nil then return end
	triage.inspect(function(listing, err)
		if not listing then tern.log.warn("tern-projects-zh: cannot close the emptied tabs: " .. tostring(err)); return end
		local own, others = {}, {}
		for _, session in listing.sessions or {} do
			local left = #(session.tabs or {})
			for _, tab in session.tabs or {} do
				local only, mine = #(tab.blocks or {}) > 0, false
				for _, block in tab.blocks or {} do
					if block.program ~= "tern-projects-zh.panel" then only = false end
					if block.id == s.cx.pane then mine = true end
				end
				if tabs[tab.id] and only and left > 1 then
					left -= 1
					for _, block in tab.blocks do table.insert(if mine then own else others, tostring(block.id)) end
				end
			end
		end
		for _, pane in table.move(own, 1, #own, #others + 1, others) do
			triage.tern({"close", pane}, function(_, why) if why then tern.log.warn("tern-projects-zh: cannot close an emptied tab: " .. why) end end)
		end
	end)
end
-- Every sidebar drops the deleted chats at once, with any answer it asked for earlier: the tab that comes
-- into view next must not list or select them.
function triage.forget(s: any, gone: {[string]: boolean})
	if next(gone) == nil then return end
	local function keep(list: any): {any}
		local out = {}
		for _, chat in list or {} do if not gone[chat.uid] then table.insert(out, chat) end end
		return out
	end
	for other in panels do
		if not live(other) then panels[other] = nil; continue end
		for _, field in {"pinned", "recent", "marked", "snoozed", "results", "archived"} do other[field] = keep(other[field]) end
		for _, p in other.projects do p.sessions = keep(p.sessions) end
		other.heat = {} -- the activity figures counted them
		for uid in gone do
			other.expanded["subs:" .. uid] = nil
			local id = string.match(uid, "^[^:]+:(.+)$") or uid
			if type(other.pending_follow) == "string" and string.find(other.pending_follow, id, 1, true) then other.pending_follow = nil end
		end
		if other.mode == "projects" or other.mode == "search" then rebuild(other); follow_preview(other) end
		if other ~= s then
			if other.resting then other.gen += 1; other.refresh_due = true else reload(other) end
			if not pcall(function() other.cx:render() end) then panels[other] = nil end
		end
	end
end
-- Other chats keep writing to what a deletion shares with them (folders, prompt history), and that
-- voids a preview within seconds. So look again right before each delete, and go on only when it
-- removes exactly what was confirmed. A chat whose panes were just closed wrote until then, as the
-- dialog said, and its harness needs a moment to let go of it.
function triage.delete_one(seen: any, tries: number, done: (any?, string?) -> ())
	local closed = (seen.panes or 0) > 0
	local function again() tern.timer(400, function() triage.delete_one(seen, tries - 1, done) end) end
	cli.request({op = "delete-preview", uid = seen.uid}, function(p, err)
		if err or not p then done(nil, err or "没有收到检查结果"); return end
		if type(p.blocked_reason) == "string" then
			if closed and tries > 1 then again() else done(nil, p.blocked_reason) end
			return
		end
		if p.source ~= seen.source or not closed and (p.source_version ~= seen.source_version or table.concat(p.targets or {}, "\n") ~= table.concat(seen.targets or {}, "\n")) then
			done(nil, "确认后会话内容有变化，已保留。"); return
		end
		cli.request({op = "delete", uid = p.uid, expected_source = p.source, expected_version = p.version}, function(data, failed)
			if failed and tries > 1 and (string.find(failed, "obtain a fresh", 1, true) or string.find(failed, "index operation busy", 1, true)) then again(); return end
			done(data, failed)
		end)
	end)
end
-- Up to four lines of a list, then how many more there are.
function triage.lines(items: {string}): any
	local out = {}
	for i, text in items do
		if i > 4 then table.insert(out, ui.node("text", {text = "另有 " .. tostring(#items - 4) .. " 项", role = "tern-projects.more-line"})); break end
		table.insert(out, ui.node("text", {text = text, truncate = "end", title = text, role = "tern-projects.item-line"}))
	end
	return ui.el("div", {class = "tp-targets"}, out)
end
function triage.delete_confirmed(s: any, conf: any)
	local previews = conf.previews or {}
	if #previews == 0 or s.busy then return end
	s.busy = true; conf.error = nil
	local gone: {[string]: boolean}, kept: {string}, emptied: {[number]: boolean} = {}, {}, {}
	local reason = ""
	local function finish()
		s.busy = false; s.busy_label = nil; s.undo = nil
		local shown, removed = s.confirm == conf, #previews - #kept
		if #kept == 0 then
			if shown then s.confirm = nil end
			toast(s, "success", if #previews == 1 then "会话已永久删除" else "已永久删除 " .. tostring(removed) .. " 个会话")
			if s.archived_picker then
				local archived = s.archived_picker; s.archived_picker = nil
				s.picker = archived
				load_archived_page(s, archived, if archived.data.offset >= (archived.total or 1) - 1 then math.max(0, archived.data.offset - 50) else archived.data.offset)
			end
		elseif #previews == 1 then
			if shown then conf.error = reason end
			toast(s, "error", "没有删除这个会话", reason)
		else
			if shown then
				conf.title = tostring(#kept) .. " 个会话没有删除"
				conf.body = {c.note("已永久删除 " .. tostring(removed) .. " 个会话。下面的会话已保留："), triage.lines(kept)}
				conf.buttons = {{id = "cancel", label = "关闭"}}
				conf.focus = 1
			end
			toast(s, "error", tostring(#kept) .. " 个会话没有删除", "已永久删除 " .. tostring(removed) .. " 个。")
		end
		triage.forget(s, gone)
		reload(s)
		-- The dialog that names the kept chats lives in this tab.
		if #kept == 0 then triage.leave_tabs(s, emptied) end
		s.cx:render()
	end
	local function step(i: number)
		local p = previews[i]
		if not p then finish(); return end
		s.busy_label = if #previews == 1 then "正在删除…" else "正在删除 " .. tostring(i) .. "/" .. tostring(#previews) .. "…"
		s.cx:render()
		if gone[p.uid] then step(i + 1); return end
		local function settle(data: any, err: string?, tabs: {[number]: boolean})
			if not live(s) then return end
			if err then
				reason = fmt.error(err)
				table.insert(kept, p.title .. "：" .. reason)
			else
				for _, uid in (data or {}).deleted_uids or {} do gone[uid] = true end
				for tab in tabs do emptied[tab] = true end
			end
			step(i + 1)
		end
		if (p.panes or 0) == 0 then triage.delete_one(p, 5, function(data, err) settle(data, err, {}) end); return end
		triage.close_panes(p, function(tabs, failed)
			if failed then settle(nil, "无法关闭运行它的窗格：" .. failed, {}); return end
			triage.delete_one(p, 20, function(data, err) settle(data, err, tabs) end)
		end)
	end
	step(1)
end
function triage.confirm_deletes(s: any, chats: {any})
	cancel_flow(s)
	local conf: any = {kind = "delete", title = "永久删除所选的 " .. tostring(#chats) .. " 个会话？", focus = 1,
		buttons = {{id = "cancel", label = "取消"}, {id = "delete-confirm", label = "永久删除", variant = "danger", disabled = true}}}
	s.confirm = conf
	local sent, checked = 0, 0
	local found: {[number]: any}, kept: {string} = {}, {}
	local function progress()
		conf.body = {ui.el("div", {class = "tp-loading"}, {ui.node("spinner", {style = "ring"}), ui.el("span", {text = "正在检查将删除的内容… " .. tostring(checked) .. "/" .. tostring(#chats)})})}
	end
	local function show()
		-- A chat that goes with another selected one is not deleted twice.
		local owned: {[string]: boolean}, previews, titles, deps, open = {}, {}, {}, 0, 0
		for i = 1, #chats do
			local p = found[i]
			if p and type(p.blocked_reason) == "string" then table.insert(kept, p.title .. "：" .. fmt.error(p.blocked_reason)); found[i] = nil end
		end
		for _, p in found do for _, id in p.dependent_ids or {} do owned[p.agent .. ":" .. id] = true end end
		for i = 1, #chats do
			local p = found[i]
			if p and not owned[p.uid] then
				table.insert(previews, p); table.insert(titles, p.title); deps += #(p.dependent_ids or {})
				if p.panes > 0 then open += 1 end
			end
		end
		local body: {any} = {}
		if #previews > 0 then
			conf.title = "永久删除 " .. tostring(#previews) .. " 个会话？"
			table.insert(body, c.note("这会删除它们的原始记录，无法撤销。只想隐藏它们时，改用归档。"))
			if deps > 0 then table.insert(body, c.note("还会删除 " .. tostring(deps) .. " 个子代理或派生会话。", "warning")) end
			if open > 0 then table.insert(body, c.note("其中 " .. tostring(open) .. " 个正在打开。会先关闭它们的窗格，进行中的工作会中断，关闭前写入的内容也一起删除。", "warning")) end
			table.insert(body, c.label("将删除", tostring(#previews)))
			table.insert(body, triage.lines(titles))
		else
			conf.title = "所选会话都不能删除"
		end
		if #kept > 0 then
			table.insert(body, c.label("不能删除，会保留", tostring(#kept)))
			table.insert(body, triage.lines(kept))
		end
		conf.body = body
		conf.previews = previews
		conf.buttons = if #previews > 0
			then {{id = "cancel", label = "取消"}, {id = "delete-confirm", label = "永久删除 " .. tostring(#previews) .. " 个", variant = "danger"}}
			else {{id = "cancel", label = "关闭"}}
	end
	local function ask()
		sent += 1
		local i = sent
		local chat = chats[i]
		if not chat then return end
		cli.request({op = "delete-preview", uid = chat.uid}, function(p, err)
			if not live(s) or s.confirm ~= conf then return end
			checked += 1
			local title = chat.title or chat.uid
			local why = if not p then err or "没有收到检查结果" elseif type(p.blocked_reason) == "string" and p.open ~= true then p.blocked_reason else nil
			if why then table.insert(kept, title .. "：" .. fmt.error(why)) else p.title = title; found[i] = p end
			if checked == #chats then
				triage.find_open(found, function()
					if not live(s) or s.confirm ~= conf then return end
					show()
					s.cx:render()
				end)
			else progress(); ask() end
			s.cx:render()
		end)
	end
	progress()
	for _ = 1, 4 do ask() end
end
local function confirm_delete(s: any, chat: any)
	cancel_flow(s)
	local function header(): any
		return ui.el("div", {class = "tp-subject"}, {
			ui.node("icon", {name = fmt.agent_icon(chat.agent), tone = fmt.agent_tone(chat.agent, s.settings.icon_style)}),
			ui.el("div", {class = "tp-subject-t"}, {
				ui.node("text", {text = chat.title or chat.uid, lines = 2, role = "tern-projects.subject-title"}),
				ui.node("text", {text = fmt.agent_label(chat.agent) .. " · " .. fmt.path(chat.cwd or "") .. " · " .. fmt.age(chat.updated_ms or 0), truncate = "middle", role = "tern-projects.subject-meta"}),
			}),
		})
	end
	s.confirm = {kind = "delete", title = "永久删除该会话？", body = {header(), ui.el("div", {class = "tp-loading"}, {ui.node("spinner", {style = "ring"}), ui.el("span", {text = "正在检查将删除的内容…"})})},
		buttons = {{id = "cancel", label = "取消"}, {id = "delete-confirm", label = "永久删除", variant = "danger", disabled = true}}, focus = 1}
	local conf = s.confirm
	local function show(data: any)
		if not live(s) or s.confirm ~= conf then return end
		data.title = chat.title or chat.uid
		local body: {any} = {header()}
		local blocked = type(data.blocked_reason) == "string"
		if blocked then
			table.insert(body, c.banner("blocked", "warning", "warn", data.blocked_reason))
		else
			conf.previews = {data}
			table.insert(body, c.note("这会从 " .. fmt.agent_label(data.agent or chat.agent) .. " 删除原始会话，无法撤销。只想隐藏它时，改用归档。"))
			local open = data.panes or 0
			if open > 0 then table.insert(body, c.note("这个会话正在打开。会先关闭它所在的" .. (if open > 1 then " " .. tostring(open) .. " 个" else "") .. "窗格，进行中的工作会中断，关闭前写入的内容也一起删除。", "warning")) end
			local deps = #(data.dependent_ids or {})
			local relation = if chat.agent == "omp" or chat.agent == "claude" then "子代理会话" elseif chat.agent == "opencode" then "派生会话" else "相关会话"
			if deps > 0 then table.insert(body, c.note("还会删除 " .. tostring(deps) .. " 个" .. relation .. "。", "warning")) end
			local targets = data.targets or {}
			if #targets > 0 then
				table.insert(body, c.label("文件与记录", tostring(#targets)))
				local lines = {}
				for i, t in targets do
					if i > 4 then table.insert(lines, ui.node("text", {text = "另有 " .. tostring(#targets - 4) .. " 项", role = "tern-projects.more-line"})); break end
					table.insert(lines, ui.node("text", {text = fmt.path(t), truncate = "start", title = t, role = "tern-projects.path"}))
				end
				table.insert(body, ui.el("div", {class = "tp-targets"}, lines))
			end
		end
		conf.body = body
		conf.buttons = if blocked
			then {{id = "cancel", label = "取消"}, {id = "archive-instead", label = "改为归档", variant = "primary", disabled = chat.archived}}
			else {{id = "cancel", label = "取消"}, {id = "delete-confirm", label = if (data.panes or 0) > 0 then "关闭并永久删除" else "永久删除", variant = "danger"}}
		conf.focus = 1
		conf.chat = chat
		s.cx:render()
	end
	request(s, {op = "delete-preview", uid = chat.uid}, function(data)
		if s.confirm == conf then triage.find_open({data}, function() show(data) end) end
	end, "delete-preview", function(err)
		if s.confirm ~= conf then return end
		conf.body = {header(), c.banner("preview-error", "error", "warn", fmt.error(err))}
	end)
end

-- Row activation ---------------------------------------------------------------------------

local function find_chat(s: any, key: string): any
	local row = s.rows[key]
	if row and row.kind == "session" then return row.ref end
	for _, chat in s.archived or {} do if chat.uid == key then return chat end end
	return nil
end
local function enter_search(s: any)
	cancel_flow(s)
	triage.clear_picks(s)
	if s.mode == "workspaces" then workspaces.leave(s) end
	s.mode = "search"; s.page = 0; s.offset = 0; s.sel = nil; s.loaded = false
	rebuild(s); reload(s)
	s.cx:frame({{"focus", SEARCH_FIELD}})
end
local function toggle_subs(s: any, key: string, open: boolean?)
	local row = s.rows[key]
	if not row or not row.subs then return end
	local flag = "subs:" .. (row.ref and row.ref.uid or key)
	if open == nil then open = not s.expanded[flag] end
	s.expanded[flag] = open or nil
	s.sel = key
	persist_expanded(s)
	rebuild(s)
end

local function activate(s: any, key: string?)
	local row = s.rows[key or ""]
	if not row then return end
	if row.kind == "cardbtn" then
		local a, v = string.match(row.ref.act, "^([^=]+)=(.*)$")
		action(s, a or row.ref.act, v)
		return
	end
	s.sel = key
	if row.kind == "session" then resume(s, row.ref)
	elseif row.kind == "project" then s.expanded[key] = not s.expanded[key]; persist_expanded(s); rebuild(s)
	elseif row.kind == "more" then s.more[row.parent] = true; rebuild(s)
	elseif row.kind == "fewer" then s.more[row.parent] = nil; rebuild(s)
	elseif row.kind == "start" then new_chat(s, row.parent, false)
	elseif row.kind == "older" then
		local p = row.ref
		s.search_cwd = nil; s.project_label = nil
		if (p._kind or "project") == "project" then s.scope = "all"; s.project_id = tostring(p.id); s.project_label = p.name
		else s.scope = "repository"; s.search_cwd = p.root; s.project_id = nil end
		enter_search(s)
	end
	request_prs(s)
end

-- Row keys of the first nine distinct root chats on the current page, in display order.
function triage.jump_keys(s: any): {string}
	local keys, seen = {}, {}
	local last = math.min(#s.order, (s.page + 1) * PAGE)
	for i = s.page * PAGE + 1, last do
		local key = s.order[i]
		local row = s.rows[key]
		if row and row.kind == "session" and row.parent ~= "snoozed" and (row.depth or 0) == 0 and not seen[row.ref.uid] then
			seen[row.ref.uid] = true
			table.insert(keys, key)
			if #keys == 9 then break end
		end
	end
	return keys
end

-- Validate dropped folders on the backend, then select an existing project or open the editor once.
function triage.drop_folders(s: any, text: string): boolean
	local paths = input.dropped_paths(text)
	if #paths == 0 then return false end
	s.drop_seq = (s.drop_seq or 0) + 1
	local seq, mode, flow = s.drop_seq, s.mode, s.flow or 0
	local folders: {string?} = table.create(#paths, nil)
	local remaining, saw_dialog = #paths, false
	local function finish()
		if not live(s) or s.drop_seq ~= seq or s.mode ~= mode or (s.flow or 0) ~= flow or saw_dialog then return end
		if s.confirm or s.picker or s.menu or s.editor then return end
		local list = {}
		for _, path in folders do if path then table.insert(list, path) end end
		if #list == 0 then toast(s, "info", "只能用文件夹新建项目"); s.cx:render(); return end
		if #list == 1 then
			local wanted = triage.same_folder(list[1])
			for _, p in s.projects do
				if (p._kind or "project") == "project" then
					for _, root in p.folders or {} do
						if triage.same_folder(root) == wanted then
							local key = project_key(s, p)
							s.sel = key
							local idx = table.find(s.order, key)
							if idx then s.page = math.floor((idx - 1) / PAGE) end
							toast(s, "info", "已有项目包含这个目录")
							request_prs(s); s.cx:render(); return
						end
					end
				end
			end
		end
		open_editor(s, {name = fmt.basename(list[1]), folders = list})
	end
	for i, path in paths do
		cli.request({op = "folders", path = path, cwd = s.ctx_cwd, offset = 0, limit = 1}, function(data, err)
			if s.confirm or s.picker or s.menu then saw_dialog = true end
			if err == nil and type(data) == "table" and type(data.path) == "string" then folders[i] = data.path end
			remaining -= 1
			if remaining == 0 then finish() end
		end)
	end
	return true
end

-- Keymaps live in the window, not the host. Refresh only while Settings is
-- open; responses are read-only and identical snapshots do not redraw.
local function watch_shortcuts(s: any)
	s.shortcut_watch = (s.shortcut_watch or 0) + 1
	local generation = s.shortcut_watch
	local function tick()
		if not live(s) or s.mode ~= "settings" or s.shortcut_watch ~= generation then return end
		s.cx:open("tern-projects-zh://shortcuts?")
		tern.timer(1000, tick)
	end
	tick()
end

local function change_mode(s: any, mode: string)
	if mode == "workspaces" and not s.workspaces.available then mode = "projects" end
	if mode == "search" then
		if s.search_cwd then s.search_cwd = nil end
		enter_search(s)
		return
	end
	cancel_flow(s)
	triage.clear_picks(s)
	if s.mode == "workspaces" then workspaces.leave(s) end
	s.mode = mode; s.page = 0; s.settings_focus = nil
	if mode == "settings" then watch_shortcuts(s) end
	rebuild(s); reload(s)
	s.cx:frame({{"focus", NULL}})
end
local function search_changed(s: any)
	s.offset = 0; s.page = 0; s.gen += 1
	local gen = s.gen
	tern.timer(150, function() if live(s) and s.gen == gen then reload(s) end end)
end

-- Actions ------------------------------------------------------------------------------------

local SETTINGS = {"default", "sort", "icons", "ascii", "idle", "archived", "hidden", "missing", "ignored", "refresh", "prs", "shortcut-projects", "shortcut-search", "shortcut-settings", "shortcut-recent", "keyboard", "keyconfig"}
local function hide_busy(s: any)
	cancel_flow(s)
	s.editor = nil; s.archived_picker = nil
	toast(s, "info", s.busy_label or "修改进行中", "已隐藏，未取消。完成后会通知你。")
end
local function picker_action(s: any, act: string?)
	local p = s.picker
	if not p or not act then return end
	if act == "close" then if s.busy then hide_busy(s) else cancel_flow(s) end; return end
	if s.busy then return end
	for _, a in p.actions do if a.id == act and a.disabled then return end end
	if act == "query" then return end
	if act == "clear" then
		if p.query then tf.set(p.query, ""); p.query_all = false; picker.settle(p) end
		return
	end
	if act == "retry-harnesses" and (p.kind == "harness" or p.kind == "default-harness") then
		harness_picker(s, p.data.purpose)
		return
	end
	local it = picker.selected_item(p)
	if p.kind == "harness" then
		if (act == "choose" or act == "choose-default") and it and not it.disabled and p.state == "ready" then
			if act == "choose-default" then
				mutate(s, {op = "settings-update", default_harness = it.id}, function()
					s.settings.default_harness = it.id
					toast(s, "success", "默认工具已设为 " .. it.label)
					if s.picker == p then launch_plan(s, it.id, false) end
				end)
			else launch_plan(s, it.id, false) end
		end
	elseif p.kind == "default-harness" then
		if act == "choose" and it and not it.disabled and p.state == "ready" then
			if table.find(p.current, it.id) then cancel_flow(s); return end
			local value = if it.id == "ask" then NULL else it.id
			mutate(s, {op = "settings-update", default_harness = value}, function() s.picker = nil; toast(s, "success", if it.id == "ask" then "新会话会询问工具" else "新会话使用 " .. it.label) end)
		end
	elseif p.kind == "move" then
		if act == "choose" and it then
			if table.find(p.current, it.id) then cancel_flow(s); return end
			local assignment = if it.id == "automatic" or it.id == "none" then {mode = it.id} else {mode = "project", project_id = it.id}
			local label = it.label
			local uids = p.data.uids
			local bulk = p.data.bulk == true
			mutate(s, {op = "chats-update", uids = uids, assignment = assignment}, function()
				s.picker = nil
				if bulk then triage.clear_picks(s) end
				toast(s, "success", if it.id == "automatic" then "项目已设为自动" elseif it.id == "none" then "已从项目移除" else "已移到 " .. label)
			end)
		end
	elseif p.kind == "snooze" then
		if act == "choose" and it and p.state == "ready" then
			local at = it.data.at
			local uids = p.data.uids
			local bulk = p.data.bulk == true
			local undo_mode = p.data.undo
			mutate(s, {op = "chats-update", uids = uids, snooze_until_ms = at * 1000}, function()
				s.picker = nil
				if bulk then triage.clear_picks(s) end
				local text = "已设为" .. fmt.clock(at * 1000) .. "提醒"
				if undo_mode == "clear" then
					triage.offer_undo(s, text, {op = "chats-update", uids = uids, snooze_until_ms = NULL})
				elseif undo_mode == "unread" then
					triage.offer_undo(s, text, {op = "chats-update", uids = uids, unread = true, snooze_until_ms = NULL})
				else
					toast(s, "success", text)
				end
			end)
		end
	elseif p.kind == "idle" then
		if act == "choose" and it then
			cancel_flow(s)
			triage.ask_idle(s, it.data.minutes)
		end
	elseif p.kind == "relink" then
		if act == "choose" and it and not it.disabled and p.state == "ready" then
			local group = it.data
			cancel_flow(s)
			local d = editor.new({name = "", folders = {}})
			d.relink = group
			s.editor = d
			local start = if s.ctx_cwd ~= "" then s.ctx_cwd else nil
			editor.open_browser(d, start)
			d.browser.picker.subtitle = "选择 " .. fmt.path(group.root or "") .. " 的新位置"
			browse(s, start)
		end
	elseif p.kind == "prs" then
		if act == "choose" and it and p.state == "ready" then
			if open_pr_url(s, it.id) then cancel_flow(s) end
		end
	elseif p.kind == "filter" then
		if act == "choose" and it then action(s, "filter-project", it.id); s.picker = nil end
	elseif p.kind == "archived" then
		if act == "archived-prev" or act == "archived-next" then
			if p.state == "loading" then return end
			load_archived_page(s, p, math.max(0, p.data.offset + (if act == "archived-next" then 50 else -50))); return
		end
		if not it then return end
		local chat = find_chat(s, it.id)
		if not chat then return end
		if act == "archived-restore" then
			mutate(s, {op = "chat-update", uid = chat.uid, archived = false}, function()
				toast(s, "success", "已恢复", chat.title)
				if s.picker == p then load_archived_page(s, p, if p.data.offset >= (p.total or 1) - 1 then math.max(0, p.data.offset - 50) else p.data.offset) end
			end)
		elseif act == "archived-delete" then
			s.archived_picker = p
			confirm_delete(s, chat)
		end
	elseif p.kind == "ignored" then
		if act == "ignored-retry" then load_ignored(s, p); return end
		if act ~= "unignore" or not it or p.state ~= "ready" then return end
		local path = it.id
		mutate(s, {op = "source-unignore", path = path}, function(data)
			toast(s, "success", "已取消忽略该目录", "重叠的其他规则仍然生效。")
			if s.picker == p then
				if data and data.ignored_sources then set_ignored_items(s, p, data.ignored_sources) else load_ignored(s, p) end
			end
		end, function() if s.picker == p then load_ignored(s, p) end end)
	end
end
local function confirm_action(s: any, id: string)
	local conf = s.confirm
	if not conf then return end
	for _, b in conf.buttons do if b.id == id and b.disabled then return end end
	if id == "cancel" then
		if s.busy then hide_busy(s); return end
		cancel_flow(s)
		if s.archived_picker then s.picker = s.archived_picker; s.archived_picker = nil end
		return
	end
	if s.busy then return end
	if id == "edit-launch-project" then
		local pid = conf.data.project_id
		for _, p in s.projects do if tostring(p.id) == pid then open_editor(s, p); return end end
		request(s, {op = "snapshot", view = "mine", per = 0, recent = 0}, function(data)
			for _, p in data.projects or {} do if tostring(p.id) == pid then open_editor(s, p); return end end
		end, "edit-launch")
		return
	end
	if id == "launch-accept" then if s.pending_plan then launch_route(s, s.pending_plan) end; return end
	local manual = string.match(id, "^copy%-manual%-(%d+)$")
	if manual then local cmd = (conf.data.manual_commands or {})[tonumber(manual)]; if cmd then copy(s, cmd, "command") end; return end
	if id == "remove-confirm" then
		local pid = s.remove_id
		if pid then mutate(s, {op = "project-remove", id = pid}, function()
			s.confirm = nil
			toast(s, "success", "项目已删除", "会话与目录没有被改动。")
			if s.project_id == pid then s.project_id = nil; s.project_label = nil; s.search_cwd = nil; s.offset = 0 end
		end) end
	elseif id == "ignore-confirm" then
		local path = conf.data.path
		if path ~= "" then mutate(s, {op = "source-ignore", path = path}, function()
			if s.confirm == conf then s.confirm = nil end
			toast(s, "success", "已忽略该目录", "可以在 设置 → 忽略的源目录 中撤销。")
		end) end
	elseif id == "idle-confirm" then
		cancel_flow(s)
		triage.save_idle(s, conf.data.minutes)
	elseif id == "commit-confirm" then
		local d = conf.data
		mutate(s, {op = "commit-apply", root = d.root, token = d.token, commits = d.commits}, function(data)
			s.git_at[d.root] = nil -- the badge counts what was just committed
			if type(data.error) ~= "string" then
				if s.confirm == conf then s.confirm = nil end
				toast(s, "success", "已提交 " .. tostring(data.done) .. " 个", if #d.commits == 1 then d.commits[1].subject else nil)
				return
			end
			local title = "只提交了 " .. tostring(data.done) .. " 个"
			if s.confirm == conf then
				local rest = {}
				for i = data.done + 1, #d.commits do table.insert(rest, d.commits[i].subject) end
				conf.title = title
				conf.body = {c.label("没有提交", tostring(#rest)), triage.lines(rest), c.note(data.error, "error")}
				conf.buttons = {{id = "cancel", label = "关闭"}}; conf.focus = 1
			end
			toast(s, "error", title, data.error)
		end)
	elseif id == "delete-confirm" then
		triage.delete_confirmed(s, conf)
	elseif id == "relink-confirm" then
		local d = conf.data or {}
		if type(d.from) == "string" and type(d.to) == "string" then
			mutate(s, {op = "relocate", from = d.from, to = d.to}, function(data)
				if s.confirm == conf then s.confirm = nil end
				local left = if type(data) == "table" and type(data.left) == "number" then data.left else 0
				toast(s, "success", "已重新关联目录" .. (if left > 0 then "，" .. tostring(left) .. " 个会话没有移动" else ""), fmt.path(d.to))
				refresh(s)
			end)
		end
	elseif id == "recycle-confirm" then
		local d = conf.data or {}
		if type(d.root) == "string" and type(d.token) == "string" then
			if group_in_use(s, d.group) then
				cancel_flow(s)
				toast(s, "error", "有终端或会话正在使用这个目录")
				return
			end
			mutate(s, {op = "junk-delete", root = d.root, token = d.token}, function()
				if s.confirm == conf then s.confirm = nil end
				toast(s, "success", "已移到回收站")
			end)
		end
	elseif id == "archive-instead" then
		local chat = conf.chat
		if chat then mutate(s, {op = "chat-update", uid = chat.uid, archived = true}, function() s.confirm = nil; triage.offer_undo(s, "已归档「" .. (chat.title or chat.uid) .. "」", {op = "chats-update", uids = {chat.uid}, archived = false}) end) end
	end
end
local function chat_action(s: any, act: string, chat: any)
	if act == "resume" then resume(s, chat)
	elseif act == "restore-run" then
		local r = chat.resume
		if type(r) == "table" and type(r.restore_command) == "string" and r.restore_command ~= "" then resume(s, chat, r.restore_command) end
	elseif act == "fork" then
		local r = chat.resume
		if type(r) == "table" and type(r.fork_command) == "string" and r.fork_command ~= "" then resume(s, chat, r.fork_command, false) end
	elseif act == "rename" then
		s.cx:open("tern-projects-zh://prompt?kind=rename&key=" .. fmt.pct(chat.uid or "") .. "&value=" .. fmt.pct(chat.title or ""))
	elseif act == "ask" then
		local id = string.match(chat.uid or "", "^[^:]+:(.+)$") or ""
		if id ~= "" then s.cx:open("tern-projects-zh://ask?id=" .. fmt.pct(id)) end
	elseif act == "interrupt" then
		local id = string.match(chat.uid or "", "^[^:]+:(.+)$") or ""
		if id ~= "" then s.cx:open("tern-projects-zh://interrupt?id=" .. fmt.pct(id)) end
	elseif act == "preview" then toggle_preview(s, chat)
	elseif act == "copy-resume-command" then
		local cmd = chat.resume and chat.resume.command or ""
		copy(s, cmd, "恢复命令")
		if cmd ~= "" then mark_copied(s, chat) end
	elseif act == "copy-chat-id" then copy(s, chat.id or chat.uid, "会话 ID")
	elseif act == "copy-path" then
		local cwd = if type(chat.cwd) == "string" and chat.cwd ~= "" then chat.cwd else (chat.project_root or "")
		copy(s, cwd, "目录路径")
	elseif act == "copy-branch" then copy(s, chat.branch or "", "分支名")
	elseif act == "pin" or act == "unpin" then
		mutate(s, {op = "chat-update", uid = chat.uid, pinned = act == "pin"}, function() toast(s, "success", if act == "pin" then "已置顶" else "已取消置顶") end)
	elseif act == "archive" or act == "restore" then
		mutate(s, {op = "chat-update", uid = chat.uid, archived = act == "archive"}, function()
			if act == "archive" then triage.offer_undo(s, "已归档「" .. (chat.title or chat.uid) .. "」", {op = "chats-update", uids = {chat.uid}, archived = false}) else toast(s, "success", "已恢复") end
		end)
	elseif act == "move-to-project…" then move_picker(s, {chat})
	elseif act == "snooze…" then triage.snooze_picker(s, {chat})
	elseif act == "unsnooze" then
		mutate(s, {op = "chats-update", uids = {chat.uid}, snooze_until_ms = NULL}, function() toast(s, "success", "已取消稍后提醒") end)
	elseif act == "mark-unread" then
		mutate(s, {op = "chats-update", uids = {chat.uid}, unread = true}, function() toast(s, "success", "已标为未读") end)
	elseif act == "mark-read" then
		local _, _, unread = live_state(s, chat)
		local stored = chat.unread == true or triage.is_due(chat)
		if unread then
			local id = string.match(chat.uid or "", "^[^:]+:(.+)$") or ""
			if id ~= "" then s.cx:open("tern-projects-zh://seen?id=" .. fmt.pct(id)) end
			if stored then
				mutate(s, {op = "chats-update", uids = {chat.uid}, unread = false, snooze_until_ms = NULL}, function() toast(s, "success", "已标为已读") end)
			else
				toast(s, "success", "已标为已读")
			end
		else
			mutate(s, {op = "chats-update", uids = {chat.uid}, unread = false, snooze_until_ms = NULL}, function() toast(s, "success", "已标为已读") end)
		end
	elseif act == "delete-permanently…" then confirm_delete(s, chat) end
end
-- 「AI 提交…」 goes through no chat: the backend hands the diff to OMP's commit role, this dialog shows the
-- plan, and only its button commits. The project's OMP chat in this tab must be there and idle, so that no
-- half-finished edit is committed.
function triage.ai_commit(s: any, p: any)
	local root, found, busy = first_folder(p) or "", false, false
	for _, entry in s.live :: {any} do
		if type(entry.cwd) == "string" and entry.state ~= "exited" and path_at_or_under(entry.cwd, root) then
			found = true
			busy = busy or (entry.state or "idle") ~= "idle"
		end
	end
	if not found then toast(s, "info", "当前标签页没有这个项目的 OMP 会话", "先打开做这些改动的会话，再选「AI 提交…」。"); return end
	if busy then toast(s, "info", "这个会话还在忙", "等它空闲后，再选「AI 提交…」。"); return end
	cancel_flow(s)
	local conf: any = {kind = "commit", title = "AI 提交", focus = 1,
		body = {ui.el("div", {class = "tp-loading"}, {ui.node("spinner", {style = "ring"}), ui.el("span", {text = "commit 模型正在写提交方案…"})})},
		buttons = {{id = "cancel", label = "取消"}, {id = "commit-confirm", label = "提交", variant = "primary", disabled = true}}}
	s.confirm = conf
	request(s, {op = "commit-plan", root = root}, function(plan) triage.show_plan(conf, root, plan) end, "commit-plan", function(err)
		conf.body = {c.note(fmt.error(err), "error")}
		conf.buttons = {{id = "cancel", label = "关闭"}}
	end)
end
function triage.show_plan(conf: any, root: string, plan: any)
	local commits, left_out = plan.commits or {}, plan.left_out or {}
	local body: {any} = {}
	for i, commit in commits do
		local files = {}
		for _, path in commit.files do table.insert(files, ui.node("text", {text = path, truncate = "start", title = path, role = "tern-projects.path"})) end
		table.insert(body, c.label("提交 " .. tostring(i), tostring(#files) .. " 个文件"))
		table.insert(body, ui.node("text", {text = commit.subject, lines = 10, role = "tern-projects.subject-title"}))
		if commit.body ~= "" then table.insert(body, c.note(commit.body)) end
		table.insert(body, ui.el("div", {class = "tp-targets"}, files))
	end
	if #left_out > 0 then
		local lines = {}
		for _, left in left_out do table.insert(lines, c.note(left.path .. "：" .. left.reason)) end
		table.insert(body, c.label("不提交", tostring(#left_out) .. " 个文件"))
		table.insert(body, ui.el("div", {class = "tp-targets"}, lines))
	end
	conf.body = body
	if #commits == 0 then
		conf.title = "没有改动可提交"
		conf.buttons = {{id = "cancel", label = "关闭"}}
		return
	end
	table.insert(body, c.note("由 commit 模型 " .. plan.model .. " 生成。只在本地提交，不推送。", "muted"))
	conf.title = "提交到 " .. (if type(plan.branch) == "string" then plan.branch else "游离的 HEAD") .. "？"
	conf.data = {root = root, token = plan.token, commits = commits}
	conf.buttons = {{id = "cancel", label = "取消"}, {id = "commit-confirm", label = if #commits == 1 then "提交" else "提交 " .. tostring(#commits) .. " 个", variant = "primary"}}
end
local function row_action(s: any, act: string, key: string)
	if string.sub(act, 1, 6) == "picks-" then triage.picks_action(s, act); return end
	if act == "search-options" or act == "panel-options" then open_menu(s, ""); return end
	local row = s.rows[key]
	if not row then return end
	s.menu = nil
	if act == "toggle-subs" then toggle_subs(s, key, nil); return end
	if row.kind == "session" then chat_action(s, act, row.ref); return end
	if row.kind ~= "project" then return end
	local p = row.ref
	if act == "new-chat" or act == "new-chat-with…" then new_chat(s, key, act == "new-chat-with…")
	elseif act == "open-pr…" then pr_picker(s, key)
	elseif act == "ai-commit…" then triage.ai_commit(s, p)
	elseif act == "edit-project…" then open_editor(s, p)
	elseif act == "pin-project" or act == "unpin-project" then
		local on = act == "pin-project"
		mutate(s, {op = "project-pin", key = key, pinned = on}, function() toast(s, "success", (if on then "已置顶 " else "已取消置顶 ") .. project_name(p)) end)
	elseif act == "move-up" or act == "move-down" then step_project(s, key, if act == "move-up" then -1 else 1)
	elseif act == "save-as-project…" then open_editor(s, {name = project_name(p), folders = {p.root}})
	elseif act == "ignore-source-folder…" and (p._kind or "project") ~= "project" and (p.root or "") ~= "" then confirm_ignore(s, p)
	elseif act == "remove-project…" then confirm_remove(s, p)
	elseif act == "copy-path" then copy(s, first_folder(p) or p.root or "", "目录路径")
	elseif act == "copy-branch" then copy(s, (s.git[first_folder(p) or ""] and s.git[first_folder(p) or ""].branch) or "", "分支名")
	elseif act == "hide-dir" then mutate(s, {op = "root-hide", root = p.root}, function() triage.offer_undo(s, "已隐藏「" .. project_name(p) .. "」", {op = "root-unhide", root = p.root}) end)
	elseif act == "recycle-dir" and (p._kind or "project") ~= "project" and type(p.junk) == "string" then confirm_recycle(s, p) end
end
action = function(s: any, act: string, value: string?)
	if act == "dismiss-error" then s.error = nil; return end
	if act == "preview-close" then close_preview(s); return end
	if act == "cancel-launch" then
		if not s.launch_pending then return end
		cancel_flow(s)
		toast(s, "info", "新会话已取消")
		return
	end
	if act == "keyboard" or act == "keyconfig" then
		s.settings_focus = act
		s.cx:open("tern-projects-zh://" .. act .. "?")
		return
	elseif act == "shortcut-copy" and (value == "projects" or value == "search" or value == "settings" or value == "recent") then
		s.settings_focus = "shortcut-" .. value
		copy(s, "plugin.tern-projects-zh." .. value, "快捷键动作 ID")
		return
	end
	if string.sub(act, 1, 6) == "picks-" then triage.picks_action(s, act); return end
	if s.busy then return end
	if act == "relink" then
		s.settings_focus = "missing"
		if #(s.missing or {}) > 0 then relink_picker(s) end
		return
	end
	if act == "editor" then local a, v = string.match(fmt.unpct(value or ""), "^([^=]+)=(.*)$"); editor_intent(s, a or fmt.unpct(value or ""), v); return end
	if act == "mode" then change_mode(s, value or "projects")
	elseif act == "view" then
		if value == s.view then return end
		-- The other view's groups have a different shape; never render them under the new view.
		cancel_flow(s); s.view = value; s.projects = {}; s.page = 0; s.sel = nil; s.loaded = false; rebuild(s); reload(s)
	elseif act == "recent" then
		local filter = if value == "folder" then "folder" else "all"
		if filter == s.recent_filter then return end
		s.recent_filter = filter
		remember_filter(filter)
		reload(s)
		-- The toggle lives in the Recents header: follow it instead of jumping to the list top.
		reveal_recents(s)
	elseif act == "create" then open_editor(s, nil)
	elseif act == "refresh" then refresh(s)
	elseif act == "collapse-all" then
		-- Folds every project; each chat's own subagent fold is kept for when its project reopens.
		for _, p in s.projects do s.expanded[project_key(s, p)] = nil end
		persist_expanded(s); rebuild(s)
	elseif act == "working" or act == "show-working" or act == "hide-working" then
		local opening = if act == "show-working" then true elseif act == "hide-working" then false else not s.show_working
		s.show_working = opening
		pcall(tern.kv.set, "tpzh-show-working", opening)
		rebuild(s)
		s.page = 0
		s.menu = nil
		if opening then
			for _, k in s.order do if string.sub(k, 1, 5) == "work:" and s.rows[k].kind == "session" then s.sel = k; break end end
			local idx = s.sel and table.find(s.order, s.sel)
			if idx then s.page = math.floor((idx - 1) / PAGE) end
		end
	elseif act == "snoozed" or act == "show-snoozed" or act == "hide-snoozed" then
		local opening = if act == "show-snoozed" then true elseif act == "hide-snoozed" then false else not s.show_snoozed
		s.show_snoozed = opening
		pcall(tern.kv.set, "tpzh-show-snoozed", opening)
		s.menu = nil
		rebuild(s)
	elseif act == "auto-order" then
		mutate(s, {op = "project-order", keys = tern.json.array({}), pinned = false}, function() toast(s, "success", "已恢复自动排序") end)
	elseif act == "reload" then reload(s)
	elseif act == "search-options" or act == "panel-options" then open_menu(s, "")
	elseif act == "scope" then s.scope = value; s.search_cwd = nil; s.offset = 0; s.page = 0; reload(s)
	elseif act == "sort" then
		if s.query.text == "" then return end
		s.sort = value or (if s.sort == "updated" then "relevance" else "updated"); s.offset = 0; reload(s)
	elseif act == "filter" then filter_picker(s)
	elseif act == "filter-project" then
		s.project_id = if value ~= "all" then value else nil; s.project_label = nil; s.search_cwd = nil
		if s.project_id then
			s.scope = "all"
			for _, p in s.project_list or {} do if tostring(p.id) == s.project_id then s.project_label = p.name end end
		end
		s.offset = 0; reload(s)
	elseif act == "page" then
		local pages = math.max(1, math.ceil(#s.order / PAGE))
		s.page = math.clamp(s.page + (if value == "next" then 1 else -1), 0, pages - 1)
	elseif act == "search-page" then
		if s.loading or (value == "next" and s.offset + SEARCH_PAGE >= s.total) or (value ~= "next" and s.offset == 0) then return end
		s.offset = math.max(0, s.offset + (if value == "next" then SEARCH_PAGE else -SEARCH_PAGE))
		s.sel = nil; s.search_edge = if value == "next" then "first" else "last"; reload(s)
	elseif act == "clear-query" then tf.set(s.query, ""); s.query_all = false; search_changed(s)
	elseif act == "activate" then activate(s, fmt.unpct(value or ""))
	elseif act == "subtoggle" then
		local key = fmt.unpct(value or "")
		if s.rows[key] then s.sel = key end
		toggle_subs(s, key, nil)
	elseif act == "actions" then open_menu(s, if value then fmt.unpct(value) else nil)
	elseif act == "new-chat" or act == "new-chat-with…" then new_chat(s, if value then fmt.unpct(value) else nil, act == "new-chat-with…")
	elseif act == "default-picker" then s.settings_focus = "default"; harness_picker(s, "default")
	elseif act == "idle-picker" then s.settings_focus = "idle"; triage.idle_picker(s)
	elseif act == "icon-style" then
		s.settings_focus = "icons"
		local style = value or (if s.settings.icon_style == "monochrome" then "color" else "monochrome")
		if style ~= s.settings.icon_style then
			local previous = s.settings.icon_style
			s.settings.icon_style = style
			mutate(s, {op = "settings-update", icon_style = style}, nil, function() s.settings.icon_style = previous end)
		end
	elseif act == "ascii-anim" then
		s.settings_focus = "ascii"
		local on = if value then value == "on" else not ascii_on(s)
		if on ~= ascii_on(s) then
			s.ascii = on
			local ok, err = pcall(tern.kv.set, ASCII_KEY, on)
			if not ok then toast(s, "error", "无法保存设置", tostring(err)) end
			if on then fig_wake(s) end
		end
	elseif act == "project-sort" then
		s.settings_focus = "sort"
		local previous = if s.settings.project_sort == "created" then "created" else "updated"
		local sort = if value == "updated" or value == "created" then value else (if previous == "created" then "updated" else "created")
		if sort ~= previous then
			s.settings.project_sort = sort
			mutate(s, {op = "settings-update", project_sort = sort}, nil, function() s.settings.project_sort = previous end)
		end
	elseif act == "undo" then
		triage.run_undo(s)
	elseif act == "pr-status" then
		s.settings_focus = "prs"
		local previous = s.settings.pr_status ~= false
		local on = if value == "on" then true elseif value == "off" then false else not previous
		if on ~= previous then
			s.settings.pr_status = on
			mutate(s, {op = "settings-update", pr_status = on}, nil, function() s.settings.pr_status = previous end)
		end
	elseif act == "pr-open" then
		open_pr_url(s, fmt.unpct(value or ""))
	elseif act == "unhide-roots" then s.settings_focus = "hidden"; mutate(s, {op = "roots-unhide"}, function() toast(s, "success", "已恢复手动隐藏的目录") end)
	elseif act == "archived" then s.settings_focus = "archived"; archived_picker(s)
	elseif act == "ignored" then s.settings_focus = "ignored"; ignored_picker(s)
	elseif act == "resume" or act == "preview" or act == "restore-run" or act == "fork" or act == "rename" or act == "ask" or act == "interrupt" or act == "copy-resume-command" or act == "copy-chat-id" or act == "mark-read" or act == "mark-unread" or act == "snooze…" or act == "unsnooze" then
		-- Native menus name the clicked row; the dock and shortcuts act on the selection.
		local key = if value then fmt.unpct(value) else (s.sel or "")
		-- A preview follows the selection, so previewing a clicked row selects it.
		if act == "preview" and s.rows[key] then s.sel = key end
		local chat = find_chat(s, key)
		if chat then chat_action(s, act, chat) end
	elseif act == "edit-selected" then
		local row = s.rows[s.sel or ""]
		if row and row.kind == "project" then row_action(s, if (row.ref._kind or "project") == "project" then "edit-project…" else "save-as-project…", s.sel) end
	elseif value and s.rows[fmt.unpct(value)] then
		row_action(s, act, fmt.unpct(value))
	end
end
local function menu_activate(s: any, id: string)
	local m = s.menu
	if not m then return end
	if id == "search-options" or id == "panel-options" then
		open_menu(s, "")
		return
	end
	if m.target then row_action(s, id, m.target); return end
	s.menu = nil
	local act, value = string.match(id, "^([^=]+)=(.*)$")
	action(s, act or id, value)
end

-- Keyboard -------------------------------------------------------------------------------------

local function nav(s: any, dir: number)
	if s.loading and s.mode == "search" then return end
	local idx = table.find(s.order, s.sel) or (if dir < 0 then #s.order + 1 else 0)
	idx += dir
	while idx >= 1 and idx <= #s.order do
		if navigable(s.rows[s.order[idx]]) then s.sel = s.order[idx]; s.page = math.floor((idx - 1) / PAGE); request_prs(s); return end
		idx += dir
	end
	if s.mode == "search" and s.sel then action(s, "search-page", if dir > 0 then "next" else "prev") end
end
local function settings_key(s: any, k: Key): boolean
	local name = k.name
	local idx = table.find(SETTINGS, s.settings_focus) or 0
	if name == "up" or name == "down" then
		idx = if idx == 0 then (if name == "up" then #SETTINGS else 1) else math.clamp(idx + (if name == "up" then -1 else 1), 1, #SETTINGS)
		s.settings_focus = SETTINGS[idx]
		return true
	end
	local f = s.settings_focus
	if f == "icons" and (name == "left" or name == "right") then action(s, "icon-style", if name == "left" then "color" else "monochrome"); return true end
	if f == "ascii" and (name == "left" or name == "right") then action(s, "ascii-anim", if name == "left" then "on" else "off"); return true end
	if f == "prs" and (name == "left" or name == "right") then action(s, "pr-status", if name == "left" then "on" else "off"); return true end
	if f == "sort" and (name == "left" or name == "right") then action(s, "project-sort", if name == "left" then "updated" else "created"); return true end
	if (name == "enter" or name == "space") and f then
		if f == "default" then action(s, "default-picker", nil)
		elseif f == "idle" then action(s, "idle-picker", nil)
		elseif f == "icons" then action(s, "icon-style", nil)
		elseif f == "ascii" then action(s, "ascii-anim", nil)
		elseif f == "archived" then action(s, "archived", nil)
		elseif f == "hidden" then action(s, "unhide-roots", nil)
		elseif f == "missing" then action(s, "relink", nil)
		elseif f == "ignored" then action(s, "ignored", nil)
		elseif f == "refresh" then refresh(s)
		elseif f == "prs" then action(s, "pr-status", nil)
		elseif f == "sort" then action(s, "project-sort", nil)
		elseif f == "keyboard" or f == "keyconfig" then action(s, f, nil)
		elseif string.sub(f, 1, 9) == "shortcut-" then action(s, "shortcut-copy", string.sub(f, 10)) end
		return true
	end
	return false
end
local function menu_key(s: any, k: Key): boolean
	local m = s.menu
	local items = {}
	for _, id in m.ids do if id ~= "-" then table.insert(items, id) end end
	local idx = table.find(items, m.selected) or 1
	if k.name == "escape" then s.menu = nil
	elseif k.name == "up" or k.name == "down" then m.selected = items[math.clamp(idx + (if k.name == "up" then -1 else 1), 1, #items)]
	elseif k.name == "home" then m.selected = items[1]
	elseif k.name == "end" then m.selected = items[#items]
	elseif k.name == "enter" or k.name == "space" then menu_activate(s, m.selected) end
	return true
end
local function confirm_key(s: any, k: Key): boolean
	local conf = s.confirm
	local n = #conf.buttons
	if k.name == "escape" then confirm_action(s, "cancel")
	elseif k.name == "tab" or k.name == "left" or k.name == "right" then
		local dir = if k.name == "left" or (k.name == "tab" and k.shift) then -1 else 1
		conf.focus = (conf.focus - 1 + dir) % n + 1
	elseif k.name == "enter" or k.name == "space" then
		local b = conf.buttons[conf.focus]
		if b then confirm_action(s, b.id) end
	end
	return true
end

-- Views ------------------------------------------------------------------------------------------

local function harness_icon(s: any, agent: string): any
	return ui.node("icon", {name = fmt.agent_icon(agent), tone = fmt.agent_tone(agent, s.settings.icon_style), title = fmt.agent_label(agent)})
end
local function nav_view(s: any, narrow: boolean): any
	local tabs = {{id = "projects", label = "项目", icon = "folder", title = "项目（Tab）"}}
	if s.workspaces.available then table.insert(tabs, {id = "workspaces", label = "工作区", icon = "branch", title = "OVNFS 工作区（Tab）"}) end
	table.insert(tabs, {id = "search", label = "搜索", icon = "search", title = "搜索会话（/）"})
	table.insert(tabs, {id = "settings", label = "设置", icon = "gear", title = "设置"})
	return ui.el("div", {key = "nav", class = "tp-top"}, {
		c.seg(tabs, s.mode, "mode", {key = "tabs", class = "tp-nav", icons_only = narrow}),
	})
end
local function launch_hint(s: any): string
	local row = s.rows[s.sel or ""]
	if row and row.kind == "session" then
		while row.tree_parent do row = s.rows[row.tree_parent] or row end
		row = s.rows[row.parent] or row
	elseif row and row.parent then row = s.rows[row.parent] end
	if row and row.kind == "project" then return "新会话位于 " .. project_name(row.ref) end
	if row and row.kind == "session" and row.ref.cwd and row.ref.cwd ~= "" then return "新会话位于 " .. fmt.basename(row.ref.cwd) end
	if s.ctx_cwd ~= "" then return "新会话位于 " .. fmt.path(s.ctx_cwd) end
	return "新会话"
end
local function projects_bar(s: any, cols: number): any
	local shortcut = if tern.runtime.os == "macos" then "⌘N" else "Ctrl+N"
	local kids: {any} = {
		c.button("新建会话", "new-chat", {key = "new-chat", icon = "plus", size = "sm", grow = 1, class = "tp-newchat", title = launch_hint(s) .. " (" .. shortcut .. ")", disabled = s.launch_pending}),
	}
	if s.indexing then table.insert(kids, ui.el("span", {class = "tp-spin", title = "正在索引会话历史…"}, {ui.node("spinner", {style = "ring"})})) end
	return ui.el("div", {key = "bar", class = "tp-bar"}, kids)
end
local function search_bar(s: any): {any}
	local field = ui.node("input", {
		key = "query",
		text = s.query.text,
		cursor = tf.utf16(s.query),
		anchor = if s.query_all then 0 else nil,
		placeholder = "搜索会话标题与消息",
		aria = "搜索会话",
		prompt = {ui.span("\u{f002}", "icon")},
		role = "tern-projects.search-field",
	})
	-- Scope, project filter and sort live in one menu; the caption names the current choice.
	local scope = if s.scope == "workspace" then "工作树" elseif s.scope == "repository" then "仓库" else "全部会话"
	if s.project_id then scope = (s.project_label or "项目") .. (if s.scope ~= "all" then " · " .. scope else "") end
	local count = if s.loading and not s.loaded then "正在搜索…" else fmt.plural(s.total, "chat")
	local where = fmt.path(s.search_cwd or s.ctx_cwd)
	local controls: {any} = {
		c.button(scope .. " · " .. count, "search-options", {key = "scope", variant = "ghost", size = "xs", trailing = "chev", title = if s.scope == "all" then "全部已索引会话" else "会话启动于 " .. where}),
	}
	if s.loading and s.loaded then table.insert(controls, ui.el("span", {class = "tp-spin"}, {ui.node("spinner", {style = "ring"})})) end
	table.insert(controls, c.grow())
	if s.project_id then table.insert(controls, c.icon_button("x", "filter-project=all", "清除项目筛选", {variant = "ghost", size = "xs"})) end
	table.insert(controls, c.button(if s.sort == "updated" or s.query.text == "" then "最近" else "相关度", "sort", {key = "sort", size = "xs", variant = "ghost", trailing = "chev", disabled = s.query.text == "", title = "搜索结果排序"}))
	return {
		ui.el("div", {key = "searchbox", class = "tp-searchbox"}, {field}),
		ui.el("div", {key = "search-controls", class = "tp-bar"}, controls),
	}
end
-- Recents scope: This folder (default; chats started where Search's Worktree scope looks) or All chats.
local function recent_filter_seg(s: any): any
	return c.seg({
		{id = "folder", label = "此目录", title = "在 " .. fmt.path(s.ctx_cwd) .. " 启动的最近会话"},
		{id = "all", label = "全部", title = "所有目录的最近会话"},
	}, s.recent_filter, "recent", {size = "sm", key = "recent-filter"})
end
local function list_view(s: any): any
	local items = {}
	local rendered: {[string]: boolean} = {}
	local jump_at: {[string]: number} = {}
	if s.mode == "projects" then
		for n, k in triage.jump_keys(s) do jump_at[k] = n end
	end
	local first, last = s.page * PAGE + 1, math.min(#s.order, (s.page + 1) * PAGE)
	for i = first, last do
		local key = s.order[i]
		local row = s.rows[key]
		local r = row.ref
		if row.kind == "card" or row.kind == "cardbtn" then
			local card_key = if row.kind == "card" then key else row.parent :: string
			if not rendered[card_key] then
				rendered[card_key] = true
				local cref = s.rows[card_key].ref
				local buttons = {}
				for _, b in cref.buttons or {} do
					table.insert(buttons, c.button(b.label, b.act, {key = b.row, variant = b.variant, size = "sm", icon = b.icon, focused = s.sel == b.row}))
				end
				table.insert(items, c.empty(card_key, cref.icon, cref.title, cref.body, buttons))
			end
		elseif row.kind == "header" then
			if key == "h:projects" then
				local acts = {
					c.icon_button("search", "mode=search", "搜索会话（/）", {variant = "ghost", size = "xs", key = "to-search"}),
					c.icon_button("gear", "mode=settings", "设置", {variant = "ghost", size = "xs", key = "to-settings"}),
					c.icon_button("plus", "create", "新建项目", {variant = "ghost", size = "xs", key = "create"}),
					c.icon_button("redo", "refresh", if s.indexing then "正在索引…" else "刷新会话历史（Ctrl+R）", {variant = "ghost", size = "xs", key = "refresh", disabled = s.indexing}),
				}
				for _, p in s.projects do
					if s.expanded[project_key(s, p)] then
						table.insert(acts, 1, c.icon_button("shrink", "collapse-all", "全部收起", {variant = "ghost", size = "xs", key = "collapse-all"}))
						break
					end
				end
				table.insert(items, c.header(key, r.label, r.value, ui.el("div", {class = "tp-sec-a"}, acts)))
			elseif key == "h:recent" then
				table.insert(items, c.header(key, r.label, r.value, recent_filter_seg(s)))
			elseif key == "h:snoozed" then
				local tb = c.icon_button("chev", "snoozed", if s.show_snoozed then "收起" else "展开", {variant = "ghost", size = "xs", key = "snoozed-toggle", pressed = s.show_snoozed, expanded = s.show_snoozed == true})
				table.insert(items, c.header(key, r.label, r.value, tb))
			else
				table.insert(items, c.header(key, r.label, r.value))
			end
		else
			local props: any = {key = key, motionKey = key}
			local kids: {any}? = nil
			local child = row.parent ~= nil
			if row.kind == "session" then
				local sub = (row.depth or 0) > 0
				-- Orphans outside their project card (pinned rows, search results)
				-- keep the plain chat look: there is no parent row to nest under.
				-- Subagents get a muted tree icon and smaller text so they read as
				-- children of the chat above instead of root conversations.
				props.icon = if sub then "tree" else fmt.agent_icon(r.agent or "")
				props.tone = if sub then nil else fmt.agent_tone(r.agent, s.settings.icon_style)
				-- Tree connector: └─ closes the group, ├─ continues it; each
				-- depth indents two spaces.
				if sub then
					local glyph = if row.tail then "└─ " else "├─ "
					props.label = string.rep("  ", row.depth - 1) .. glyph .. (r.title or r.uid)
				else
					props.label = r.title or r.uid
				end
				-- A chat waiting for input, or whose turn ended unseen, says so in words beside its age,
				-- so the state never rests on the LED's colour or blink alone (reduced motion stops the blink).
				local snippet = s.mode == "search" and s.query.text ~= "" and type(r.snippet) == "string" and r.snippet ~= ""
				local state, here, unread, is_failed = nil, false, false, false
				if not snippet then state, here, unread, is_failed = live_state(s, r) end
				local mark, mark_tone = triage.chat_mark(r, state, unread, is_failed)
				local jump_n = jump_at[key]
				local age_text = fmt.age(r.updated_ms or 0)
				if row.parent == "snoozed" and type(r.snooze_until_ms) == "number" then
					local clock = fmt.clock(r.snooze_until_ms)
					age_text = string.match(clock, "^今天 (%d+:%d+)$") or string.match(clock, "^(明天 %d+:%d+)$") or string.match(clock, "^(%d+月%d+日)") or clock
				end
				local value: any = age_text
				if r.pinned or row.subs or mark or jump_n then
					value = {}
					if jump_n then table.insert(value, ui.span(tostring(jump_n), "key")) end
					if mark then table.insert(value, ui.span(mark .. " ", mark_tone)) end
					if row.subs then table.insert(value, ui.span("子代理 " .. tostring(row.subs) .. "\u{2003}", "muted")) end
					if r.pinned then table.insert(value, ui.span("\u{f08d} ", "icon")) end
					table.insert(value, ui.span(age_text, "muted"))
				end
				props.value = value
				props.title = fmt.agent_label(r.agent or "") .. (if sub then " · 子代理会话" else "") .. " · " .. fmt.path(r.cwd or "") .. (if r.pinned then " · 已置顶" else "")
				if r.interrupted == true then props.title ..= " · 上一轮中断" end
				if row.subs then
					local open = s.expanded["subs:" .. r.uid] == true
					props.title = props.title .. " · " .. tostring(row.subs) .. " 个子代理会话（" .. (if open then "点击收起" else "点击展开") .. "）"
				end
				-- A project's own chats, and their subagents, nest under its row: styles.css indents `in-` roles.
				local holder = row.parent and s.rows[row.parent]
				local base = (if holder and holder.kind == "project" then "tern-projects.in-" else "tern-projects.")
					.. (if sub then "child"
						elseif row.subs then (if s.expanded["subs:" .. r.uid] then "chat-parent-open" else "chat-parent")
						else "chat")
				if snippet then
					props.detail = fmt.snippet_spans(r.snippet, r.title)
					props.role = "tern-projects.result"
				elseif state then
					-- `-live` tints a chat running in this tab; `-away` marks one running in another tab or session.
					local suffix = if state == "working" then "-working" elseif state == "waiting_input" then "-waiting" else ""
					props.role = base .. (if here then "-live" else "-away") .. suffix
					props.title = props.title .. " · " .. (if here then "正在此标签页运行" else "正在其他标签页运行") .. "（" .. (LIVE_LABEL[state] or state) .. "）" .. (if unread and not is_failed then " · 完成：这一轮结束后还没看过" else "")
				else
					props.role = base
				end
				if is_failed then props.title ..= " · 失败：这一轮出错后还没看过" end
				if r.unread == true then props.title ..= " · 已标为未读" end
				if triage.is_due(r) then props.title ..= " · 提醒时间已到" elseif type(r.snooze_until_ms) == "number" and r.snooze_until_ms > os.time() * 1000 then props.title ..= " · 稍后提醒：" .. fmt.clock(r.snooze_until_ms) end
				if s.picked and s.picked[r.uid] then
					props.icon = "check"
					props.title = props.title .. " · 已选择"
				end
				props.actions = {menu = native_menu(s, key)}
				-- A parent row's plain click folds or reveals its subagent rows; ctrl/shift pick it.
				if row.subs then
					props.actions.click = "subtoggle=" .. fmt.pct(key)
					props.actions.dblclick = "activate=" .. fmt.pct(key)
				else
					props.actions.click = "row=" .. fmt.pct(key)
				end
			elseif row.kind == "project" then
				local open = s.expanded[key] == true
				props.icon = if (r._kind or "project") == "project" then (r.icon or "folder") else (if open then "folder-open" else "folder")
				props.label = project_name(r)
				props.title = if (r._kind or "project") == "project" then table.concat(r.folders or {}, "\n") else r.root
				props.role = if open then "tern-projects.project-open" else "tern-projects.project"
				props.actions = {click = "activate=" .. fmt.pct(key), dblclick = "ignore", menu = native_menu(s, key)}
				-- The chat count marks the row as a group of chats; a chat row shows its age there instead.
				local count = tostring(r.count or 0)
				props.title ..= "\n" .. count .. " 个会话"
				local root = first_folder(r)
				local repo = if root then s.git[root] else nil
				local sentence = fmt.git_summary(repo)
				if sentence ~= "" then props.title ..= "\n" .. sentence end
				local pr_line = pr_current_tooltip(s, root)
				if pr_line ~= "" then props.title ..= "\n" .. pr_line end
				-- The state that needs you most stands in for the count.
				local mark_label, mark_tone, mark_n = group_attention(s, r, open)
				if mark_label then props.title ..= "\n" .. mark_label .. "：" .. tostring(mark_n) .. " 个会话" end
				if r._pin then props.title ..= "\n已置顶" end
				local badge = git_badge(repo)
				if not r._pin and badge == "" and mark_label == nil then
					props.value = count
				else
					local spans: {any} = {}
					if r._pin then table.insert(spans, ui.span("\u{f08d} ", "icon")) end
					-- An em space: with a plain one `±2 9` reads as one number.
					if badge ~= "" then table.insert(spans, ui.span(badge .. "\u{2003}", "muted")) end
					if mark_label then
						table.insert(spans, ui.span(mark_label .. (if mark_n > 1 then " " .. tostring(mark_n) else ""), mark_tone))
					else
						table.insert(spans, ui.span(count, "muted"))
					end
					props.value = spans
				end
				-- The name is the grip: Tern lifts it and marks the gap it would land in. The row's own button
				-- starts a chat here, folded or not; a row without a folder has nowhere to start one.
				local name: {any} = {ui.el("span", {class = if mark_label == "完成" then "tp-name-t done" else "tp-name-t", text = props.label})}
				if root then
					local tip = "在「" .. props.label .. "」中新建会话"
					if s.sel == key then tip ..= if tern.runtime.os == "macos" then "（⌘N）" else "（Ctrl+N）" end
					table.insert(name, c.icon_button("plus", "new-chat=" .. fmt.pct(key), tip, {variant = "ghost", size = "xs", key = "new", class = "tp-row-new", disabled = s.launch_pending}))
				end
				kids = {ui.el("div", {key = "name" .. tostring(s.drops), class = "tp-name"}, name)}
				props.drag = "project-drag"
				props.drop = "project-drop"
			elseif row.kind == "more" then
				props.icon = "chev"; props.label = "再显示 " .. tostring(r.count) .. " 个"; props.role = "tern-projects.more"
				props.actions = {click = "activate=" .. fmt.pct(key)}
			elseif row.kind == "fewer" then
				props.icon = "chev"; props.label = "显示更少"; props.role = "tern-projects.more"
				props.actions = {click = "activate=" .. fmt.pct(key)}
			elseif row.kind == "start" then
				props.icon = "pen"; props.label = "在以下位置开始会话：" .. project_name(r); props.role = "tern-projects.more"
				props.actions = {click = "activate=" .. fmt.pct(key)}
			elseif row.kind == "older" then
				props.icon = "search"; props.label = "在 " .. project_name(r) .. " 中搜索全部 " .. tostring(r.count or 0) .. " 个会话"; props.role = "tern-projects.more"
				props.actions = {click = "activate=" .. fmt.pct(key)}
			elseif row.kind == "note" then
				props.label = r.label; props.disabled = true; props.role = if child then "tern-projects.child-note" else "tern-projects.note"
			end
			table.insert(items, ui.node("item", props, kids))
		end
	end
	local sel_row = s.rows[s.sel or ""]
	-- `reveal` drops the selection for one frame: the list scrolls a row into view only when `selected` changes.
	local selected = if sel_row and sel_row.kind ~= "cardbtn" and not s.reveal and not (s.preview and s.preview.reveal) then "main.rows." .. s.sel else nil
	local empty = if not s.loaded then {ui.span(if s.mode == "search" then "正在搜索…" else "正在加载会话…", "muted")} else nil
	-- Rows that arrive fade in, rows pushed aside glide, rows that leave fade out: Tern tracks them by `motionKey`.
	return ui.node("list", {key = "rows", role = "tern-projects.rows", max = 1, selected = selected, empty = empty, transition = "layout", transitionMs = 220}, items)
end
local function pager(s: any): any?
	if s.mode == "search" then
		if s.total <= SEARCH_PAGE then return nil end
		local from, to = s.offset + 1, math.min(s.total, s.offset + #s.results)
		return ui.el("div", {key = "pager", class = "tp-pager"}, {
			c.icon_button("chev-r", "search-page=prev", "上一页", {variant = "ghost", size = "xs", class = "flip", disabled = s.loading or s.offset == 0}),
			ui.el("span", {class = "tp-pager-t", text = tostring(from) .. "–" .. tostring(to) .. " / 共 " .. tostring(s.total)}),
			c.icon_button("chev-r", "search-page=next", "下一页", {variant = "ghost", size = "xs", disabled = s.loading or s.offset + SEARCH_PAGE >= s.total}),
		})
	end
	if #s.order <= PAGE then return nil end
	local pages = math.ceil(#s.order / PAGE)
	return ui.el("div", {key = "pager", class = "tp-pager"}, {
		c.icon_button("chev-r", "page=prev", "上一页", {variant = "ghost", size = "xs", class = "flip", disabled = s.page == 0}),
		ui.el("span", {class = "tp-pager-t", text = "第 " .. tostring(s.page + 1) .. " / " .. tostring(pages) .. " 页"}),
		c.icon_button("chev-r", "page=next", "下一页", {variant = "ghost", size = "xs", disabled = s.page + 1 >= pages}),
	})
end
local function setting_row(key: string, focused: boolean, label: string, desc: string, control: any): any
	return ui.el("div", {key = key, class = "tp-set" .. (if focused then " kfocus" else "")}, {
		ui.el("div", {class = "tp-set-l"}, {ui.el("div", {class = "tp-set-t", text = label}), ui.el("div", {class = "tp-set-d", text = desc})}),
		ui.el("div", {class = "tp-set-c"}, {control}),
	})
end
local function shortcut_keys(chords: {string}?): any
	if not chords then return c.note("加载中…") end
	if #chords == 0 then return c.note("未绑定") end
	local keys = {}
	for i, chord in chords do
		if i > 1 then table.insert(keys, ui.el("span", {text = "或", class = "tp-note"})) end
		for j, step in string.split(chord, ">") do
			if j > 1 then table.insert(keys, ui.el("span", {text = "然后", class = "tp-note"})) end
			table.insert(keys, ui.node("kbd", {keys = string.split(step, "+")}))
		end
	end
	return ui.el("div", {class = "tp-shortcut-keys"}, keys)
end

local function settings_view(s: any): any
	local f = s.settings_focus
	local default = s.settings.default_harness
	local harness = if type(default) == "string" then fmt.agent_label(default) else "每次询问"
	local index_desc = if s.indexing then "正在索引会话历史…" elseif s.indexed_at then "已更新 " .. fmt.ago(s.indexed_at * 1000) .. " · 每 2 分钟" else "自动更新 · 每 2 分钟"
	local archived = s.archived_total
	local missing = s.missing or {}
	local missing_chats = 0
	for _, g in missing do missing_chats += tonumber(g.count) or 0 end
	local mod = if tern.runtime.os == "macos" then "cmd" else "ctrl"
	local global_keys = {}
	for _, sc in {{"projects", "打开项目"}, {"search", "全局搜索"}, {"settings", "项目设置"}, {"recent", "最近的会话"}} do
		table.insert(global_keys, ui.el("div", {key = sc[1], class = "tp-kbd-row"}, {
			ui.el("span", {text = sc[2]}),
			ui.el("div", {class = "tp-shortcut-controls"}, {
				if s.shortcut_error then c.note("不可用")
					else shortcut_keys(s.shortcut_bindings and s.shortcut_bindings[sc[1]]),
				c.icon_button("copy", "shortcut-copy=" .. sc[1], "复制动作 ID：" .. sc[2], {size = "xs", variant = "ghost", focused = f == "shortcut-" .. sc[1]}),
			}),
		}))
	end
	local shortcuts = {
		{if s.workspaces.available then "从 项目 / 工作区 / 设置 中搜索" else "从 项目 / 设置 中搜索", {"/"}},
		{if s.workspaces.available then "切换 项目 / 工作区 / 搜索 / 设置" else "切换 项目 / 搜索 / 设置", {"tab"}},
		{"反向切换视图", {"shift", "tab"}},
		{"移动选择", {"up", "down"}},
		{"移动 10 行 / 跨结果页", {"page_up", "page_down"}},
		{"上移或下移项目", {"alt", "up", "down"}},
		{"展开或收起项目 / 子代理会话", {"left", "right"}},
		{"恢复会话 / 展开项目", {"enter"}},
		{"打开编号 1–9 的会话", {"1", "9"}},
		{"选中或取消选中会话", {"x"}},
		{"扩大选择范围", {"shift", "up", "down"}},
		{"预览会话（项目页）", {"space"}},
		{"操作 / 搜索或面板选项", {"shift", "f10"}},
		{"新会话", {mod, "n"}},
		{"新建会话，指定工具…", {"shift", mod, "n"}},
		{"复制恢复命令", {"ctrl", "y"}},
		{"刷新", {"ctrl", "r"}},
		{"关闭预览，清除选择，清空或退出搜索", {"esc"}},
	}
	local keys = {}
	for _, sc in shortcuts do
		table.insert(keys, ui.el("div", {class = "tp-kbd-row"}, {ui.el("span", {text = sc[1]}), ui.node("kbd", {keys = sc[2]})}))
	end
	return ui.el("div", {key = "settings", class = "tp-settings"}, {
		ui.el("div", {class = "tp-sec-t", text = "新会话"}),
		ui.el("div", {class = "tp-card"}, {
			setting_row("default", f == "default", "默认工具", "新会话启动时使用。",
				c.button(harness, "default-picker", {size = "sm", trailing = "chev", icon = if type(default) == "string" then fmt.agent_icon(default) else nil, focused = f == "default"})),
		}),
		ui.el("div", {class = "tp-sec-t", text = "项目列表"}),
		ui.el("div", {class = "tp-card"}, {
			setting_row("sort", f == "sort", "自动排序", if #(s.settings.project_order or {}) > 0 then "已手动排序。在面板选项里恢复自动排序后生效。" else "没有手动拖动时，项目按这个顺序排列。",
				c.seg({{id = "updated", label = "最近消息"}, {id = "created", label = "创建时间"}}, if s.settings.project_sort == "created" then "created" else "updated", "project-sort", {size = "sm", focused = if f == "sort" then (if s.settings.project_sort == "created" then "created" else "updated") else nil})),
		}),
		ui.el("div", {class = "tp-sec-t", text = "外观"}),
		ui.el("div", {class = "tp-card"}, {
			setting_row("icons", f == "icons", "工具图标", "为每个工具的图标着色。",
				c.seg({{id = "color", label = "彩色"}, {id = "monochrome", label = if (s.cols or 44) < 48 then "中性" else "单色", title = "单色"}}, s.settings.icon_style or "color", "icon-style", {size = "sm", focused = if f == "icons" then s.settings.icon_style or "color" else nil})),
			setting_row("ascii", f == "ascii", "ASCII 动画", "索引环面、代理状态条带、活动点阵。",
				c.seg({{id = "on", label = "开"}, {id = "off", label = "关"}}, if ascii_on(s) then "on" else "off", "ascii-anim", {size = "sm", focused = if f == "ascii" then (if ascii_on(s) then "on" else "off") else nil})),
		}),
		ui.el("div", {class = "tp-sec-t", text = "会话"}),
		ui.el("div", {class = "tp-card"}, {
			setting_row("idle", f == "idle", "结束空闲会话", "OMP 会话空闲太久就结束，记录保留。",
				c.button(triage.idle_label(triage.idle_minutes()), "idle-picker", {size = "sm", trailing = "chev", focused = f == "idle"})),
			setting_row("archived", f == "archived", "已归档会话", if archived and archived > 0 then fmt.plural(archived, "chat") .. " 已从列表与搜索中隐藏。" else "已归档会话不出现在列表和搜索里。",
				c.button("查看", "archived", {size = "sm", focused = f == "archived"})),
			setting_row("hidden", f == "hidden", "未显示的目录", if (s.hidden_total or 0) > 0 then tostring(s.hidden_total) .. " 个目录已手动隐藏。" else "右键目录可将它从项目列表隐藏。",
				c.button("恢复手动隐藏", "unhide-roots", {size = "sm", disabled = (s.hidden_total or 0) == 0, focused = f == "hidden"})),
			setting_row("missing", f == "missing", "目录已不存在",
				if #missing > 0 then tostring(#missing) .. " 个目录、共 " .. tostring(missing_chats) .. " 个会话已不在磁盘上。" else "发现的目录都在原位置。",
				c.button("重新关联", "relink", {size = "sm", disabled = #missing == 0, focused = f == "missing"})),
			setting_row("ignored", f == "ignored", "忽略的源目录",
				if s.ignored_sources and #s.ignored_sources > 0 then fmt.plural(#s.ignored_sources, "folder") .. " 及其子目录已从列表与搜索中隐藏。"
				else "在发现的目录上用 忽略源目录… 来隐藏它。",
				c.button("管理", "ignored", {size = "sm", focused = f == "ignored"})),
			setting_row("refresh", f == "refresh", "会话索引", index_desc,
				c.button(if s.indexing then "正在刷新…" else "刷新", "refresh", {size = "sm", icon = "redo", disabled = s.indexing, focused = f == "refresh"})),
		}),
		ui.el("div", {class = "tp-sec-t", text = "Git 与 PR"}),
		ui.el("div", {class = "tp-card"}, {
			setting_row("prs", f == "prs", "拉取请求", pr_setting_desc(s),
				c.seg({{id = "on", label = "开"}, {id = "off", label = "关"}}, if s.settings.pr_status == false then "off" else "on", "pr-status", {size = "sm", focused = if f == "prs" then (if s.settings.pr_status == false then "off" else "on") else nil})),
		}),
		ui.el("div", {class = "tp-sec-t", text = "全局快捷键"}),
		ui.el("div", {class = "tp-card tp-keys"}, global_keys),
		ui.el("div", {class = "tp-card"}, {
			setting_row("keyboard", f == "keyboard", "自定义快捷键", "在 Tern 设置里打开键盘，搜索「项目」。",
				c.button("在 Tern 中编辑", "keyboard", {size = "sm", focused = f == "keyboard"})),
			setting_row("keyconfig", f == "keyconfig", "未绑定的命令", "Tern 可能不会在键盘设置里列出这些动作。复制上方的动作 ID，加到 settings.json 的 keybinds。",
				c.button("打开 settings.json", "keyconfig", {size = "sm", focused = f == "keyconfig"})),
		}),
		c.note(if s.shortcut_error then "无法读取 Tern 快捷键：" .. s.shortcut_error
			else "显示 Tern 实际生效的快捷键，包含预设与你的覆盖。"),
		ui.el("div", {class = "tp-sec-t", text = "面板操作"}),
		c.note("这些操作只在项目面板内生效，不会改动 Tern 的快捷键。"),
		ui.el("div", {class = "tp-card tp-keys"}, keys),
	})
end
-- Dock figures ---------------------------------------------------------------------------------
local STRIP_CELLS, STRIP_SECONDS = 40, 120
local STATE_GLYPH = {working = "█", waiting_input = "▓", idle = "░", exited = "·"}
local STATE_CLASS = {working = "w", waiting_input = "q", idle = "i", exited = "i"}
-- Figure cells (6.5px) that fit the panel's columns (8px) less the dock's and the figure's 48px of padding.
local function fig_cells(s: any): number
	return math.floor(((s.cols or 44) * 8 - 48) / 6.5)
end
-- The selected live chat's agent states over the last two minutes; blank before the panel first
-- saw the pane. At full width one cell is three seconds; the window polls every 2.5 s.
local function agent_fig(s: any, chat: any): any?
	if not ascii_on(s) then return nil end
	local id = string.match(chat.uid or "", "^[^:]+:(.+)$") or ""
	if id == "" then return nil end
	local hist: any, state: string? = nil, nil
	for _, entry in s.live :: {any} do
		if type(entry.key) == "string" and string.find(entry.key, id, 1, true) then hist = s.live_hist[entry.key]; state = entry.state or "idle"; break end
	end
	if not hist then return nil end
	local now = os.time()
	-- A narrow sidebar gets fewer, longer cells: past its edge the newest state would be the part cut off.
	local cells = math.clamp(fig_cells(s), 16, STRIP_CELLS)
	local step = STRIP_SECONDS / cells
	local runs: {{text: string, class: string}} = {}
	for i = 0, cells - 1 do
		local at = now - STRIP_SECONDS + (i + 0.5) * step
		local st: string? = nil
		for _, h in hist do if h.t <= at then st = h.state else break end end
		table.insert(runs, if st then {text = STATE_GLYPH[st] or "░", class = STATE_CLASS[st] or "i"} else {text = ascii.BLANK, class = "n"})
	end
	local axis = "-2m" .. string.rep(ascii.BLANK, cells - 6) .. "now"
	return ascii.fig("agent-fig", "代理状态", LIVE_LABEL[state or ""] or state, {ascii.row("strip", runs), axis})
end
-- Chats started per day (`created_ms`) for the selected project over up to HEAT_WEEKS weeks, Monday rows, one query per
-- project cached for the panel's life; the peak day is the accent. The query is issued from the
-- view, guarded by the cache entry, because selection changes land in many places.
local HEAT_DAYS = {"一", "", "三", "", "五", "", ""}
local function heat_fig(s: any, r: any): any?
	if not ascii_on(s) then return nil end
	local mine = (r._kind or "project") == "project"
	local key = if mine then "p:" .. tostring(r.id) else "d:" .. tostring(r.root or "")
	local h = s.heat[key]
	if not h then
		h = {loading = true}; s.heat[key] = h
		local args = if mine then {"query", "--scope", "all", "--cwd", (r.folders or {})[1] or ".", "--sort", "updated", "--limit", "1000", "--offset", "0", "--q", "", "--project-id", tostring(r.id)}
			else {"query", "--scope", "repository", "--cwd", r.root or ".", "--sort", "updated", "--limit", "1000", "--offset", "0", "--q", ""}
		cli.run(args, cli.TIMEOUT_QUERY, function(data, err)
			if not live(s) then return end
			if err or type(data) ~= "table" then s.heat[key] = nil; return end
			local days, total, peak = {}, 0, 0
			for _, chat in data.sessions or {} do
				local day = os.date("%Y-%m-%d", math.floor((chat.created_ms or 0) / 1000))
				days[day] = (days[day] or 0) + 1; total += 1
				if days[day] > peak then peak = days[day] end
			end
			h.loading = false; h.days = days; h.total = total; h.peak = peak
			s.cx:render()
		end)
	end
	-- Keyed by project: another project's figure is uncovered afresh, a repaint of this one is not.
	if h.loading then return ascii.fig("heat:" .. key, "活动", "读取中", {}, "heat") end
	-- Two cells a week beside a three-cell day label; the last week needs only its dot.
	local weeks = math.clamp((fig_cells(s) - 2) // 2, 4, HEAT_WEEKS)
	local d = os.date("*t")
	local noon = os.time({year = d.year, month = d.month, day = d.day, hour = 12, min = 0, sec = 0})
	local first = noon - ((d.wday + 5) % 7) * 86400 - (weeks - 1) * 7 * 86400
	local rows: {any} = {}
	for wd = 0, 6 do
		local label = HEAT_DAYS[wd + 1]
		local runs: {{text: string, class: string}} = {{text = if label ~= "" then label .. ascii.BLANK else string.rep(ascii.BLANK, 3), class = "i"}}
		for w = 0, weeks - 1 do
			local ts = first + (w * 7 + wd) * 86400
			if ts > noon then table.insert(runs, {text = string.rep(ascii.BLANK, 2), class = "n"})
			else
				local n = h.days[os.date("%Y-%m-%d", ts)] or 0
				local cls, ch = "i", "·"
				if n >= 2 and n >= h.peak then cls, ch = "w", "●" elseif n >= 2 then cls, ch = "q", "●" elseif n == 1 then cls, ch = "q", "•" end
				table.insert(runs, {text = ch .. ascii.BLANK, class = cls})
			end
		end
		table.insert(rows, ascii.row("h" .. tostring(wd), runs))
	end
	local axis, last_month: number? = string.rep(ascii.BLANK, 3), nil
	for w = 0, weeks - 1 do
		local m = tonumber(os.date("%m", first + w * 7 * 86400))
		if m ~= last_month then axis ..= (string.gsub(string.format("%-2d", m), " ", ascii.BLANK)) else axis ..= string.rep(ascii.BLANK, 2) end
		last_month = m
	end
	table.insert(rows, axis)
	return ascii.fig("heat:" .. key, "活动", string.format("%d 会话 · %d 周", h.total, weeks), rows, "heat")
end
local USAGE_NOTE = "按标价估算，不是账单"
local function dock_view(s: any): any?
	local picked = triage.picked_chats(s)
	if #picked > 0 then
		return ui.col({ui.el("div", {key = "inspector", class = "tp-dock"}, {ui.el("div", {key = "picks", class = "tp-dock-in"}, {
			ui.el("div", {class = "tp-dock-h"}, {ui.node("icon", {name = "check"}), ui.node("text", {text = "已选 " .. tostring(#picked) .. " 个会话", role = "tern-projects.dock-title"})}),
			ui.el("div", {class = "tp-dock-a"}, {
				c.button("归档", "picks-archive", {variant = "primary", size = "sm", icon = "inbox"}),
				c.button("移到项目…", "picks-move", {size = "sm", icon = "folder-go"}),
				c.button("稍后提醒…", "picks-snooze", {size = "sm", icon = "clock"}),
				c.button("永久删除…", "picks-delete…", {size = "sm", icon = "trash"}),
				c.button("取消选择", "picks-clear", {size = "sm", icon = "x", title = "取消选择（Esc）"}),
			}),
		})})})
	end
	local row = s.rows[s.sel or ""]
	if not row or (row.kind ~= "session" and row.kind ~= "project") then return nil end
	local r = row.ref
	local kids: {any} = {}
	local narrow = (s.cols or 44) < 48
	if row.kind == "session" then
		local state = live_state(s, r)
		local tokens = if type(r.tokens) == "number" then r.tokens else 0
		local cost = if type(r.cost) == "number" then r.cost else 0
		local usage = fmt.usage(tokens, cost)
		local meta = fmt.plural(r.messages or 0, "message") .. " · " .. fmt.age(r.updated_ms or 0)
		if usage ~= "" then meta ..= " · " .. usage end
		local full = fmt.agent_label(r.agent or "") .. " · " .. meta
		local heading = {harness_icon(s, r.agent or ""), ui.node("text", {text = r.title or r.uid, lines = if narrow then 1 else 2, grow = 1, role = "tern-projects.dock-title"})}
		if r.pinned then table.insert(heading, ui.el("span", {class = "tp-pin", title = "已置顶", aria = "已置顶"}, {ui.node("icon", {name = "pin"})})) end
		table.insert(kids, ui.el("div", {class = "tp-dock-h"}, heading))
		-- A narrow sidebar has no room for the tool's name; its icon stands beside the title.
		table.insert(kids, ui.node("text", {text = if narrow then meta else full, truncate = "end", role = "tern-projects.dock-meta", title = full .. (if usage ~= "" then "\n" .. USAGE_NOTE else "")}))
		local where = {ui.node("text", {text = display_path(r.cwd or "", math.max(18, (s.cols or 44) - 12)), truncate = "start", grow = 1, title = r.cwd, role = "tern-projects.dock-path"})}
		if type(r.branch) == "string" and r.branch ~= "" then table.insert(where, ui.node("text", {text = "⎇ " .. r.branch, title = r.branch, truncate = "end", role = "tern-projects.dock-branch"})) end
		table.insert(kids, ui.el("div", {class = "tp-dock-where"}, where))
		if type(r.recap) == "string" and r.recap ~= "" then
			table.insert(kids, ui.node("text", {text = r.recap, lines = 3, role = "tern-projects.dock-recap"}))
		elseif type(r.last_assistant) == "string" and r.last_assistant ~= "" then
			table.insert(kids, ui.node("text", {text = r.last_assistant, lines = 2, role = "tern-projects.dock-preview"}))
		end
		local af = agent_fig(s, r)
		if af then table.insert(kids, af) end
		local buttons = {if state then c.button("切换", "resume", {variant = "primary", size = "sm", icon = "play", title = "切换到正在运行的会话（⏎）"}) else c.button("恢复", "resume", {variant = "primary", size = "sm", icon = "play", title = "恢复（⏎）"})}
		local restore_info = r.resume
		local restore_cmd = if type(restore_info) == "table" then restore_info.restore_command else nil
		if not state and r.interrupted == true and type(restore_cmd) == "string" and restore_cmd ~= "" then
			table.insert(buttons, c.button("续跑", "restore-run", {size = "sm", icon = "play", title = "继续上一轮未完成的内容"}))
		end
		if previewable(r) then
			local hint = if s.mode == "projects" then "预览（Space）" else "预览"
			table.insert(buttons, if narrow then c.icon_button("eye", "preview", hint, {size = "sm"}) else c.button("预览", "preview", {size = "sm", icon = "eye", title = hint}))
		end
		local copied = s.copied ~= nil and s.copied.sel == s.sel
		local copy_opts = {size = "sm", icon = if copied then "check" else "copy", class = if copied then "done" else nil, title = "复制恢复命令（Ctrl+Y）"}
		table.insert(buttons, if narrow then c.icon_button(copy_opts.icon, "copy-resume-command", copy_opts.title, copy_opts) else c.button("复制命令", "copy-resume-command", copy_opts))
		table.insert(buttons, c.icon_button("more", "actions", "更多操作（⇧F10）", {size = "sm"}))
		table.insert(kids, ui.el("div", {class = "tp-dock-a"}, buttons))
	else
		local mine = (r._kind or "project") == "project"
		local folders = if mine then (r.folders or {}) else {r.root}
		table.insert(kids, ui.el("div", {class = "tp-dock-h"}, {ui.node("icon", {name = if mine then (r.icon or "folder") else "folder"}), ui.node("text", {text = project_name(r), lines = 1, role = "tern-projects.dock-title"})}))
		local usage_info = if type(r.usage) == "table" then r.usage else nil
		local tokens = if usage_info and type(usage_info.tokens) == "number" then usage_info.tokens else 0
		local cost = if usage_info and type(usage_info.cost) == "number" then usage_info.cost else 0
		local usage = fmt.usage(tokens, cost)
		local meta = fmt.plural(r.count or 0, "chat")
		if mine then meta ..= " · " .. fmt.plural(#folders, "folder") end
		if r.updated_ms and (r.count or 0) > 0 then meta ..= " · " .. fmt.age(r.updated_ms) end
		if usage ~= "" then meta ..= " · " .. usage end
		table.insert(kids, ui.node("text", {text = meta, truncate = "end", role = "tern-projects.dock-meta", title = meta .. (if usage ~= "" then "\n" .. USAGE_NOTE else "")}))
		if folders[1] then
			local paths = {ui.node("text", {text = display_path(folders[1], math.max(18, (s.cols or 44) - 12)), truncate = "start", grow = 1, title = table.concat(folders, "\n"), role = "tern-projects.dock-path"})}
			if #folders > 1 then table.insert(paths, ui.node("text", {text = "另有 " .. tostring(#folders - 1) .. " 个", role = "tern-projects.dock-more"})) end
			table.insert(kids, ui.el("div", {class = "tp-dock-where"}, paths))
		end
		local git_line = fmt.git_summary(if type(folders[1]) == "string" then s.git[folders[1]] else nil)
		if git_line ~= "" then table.insert(kids, ui.node("text", {text = git_line, truncate = "end", title = git_line, role = "tern-projects.dock-git"})) end
		local prs_view = pr_block(s, r)
		if prs_view then table.insert(kids, prs_view) end
		local hf = heat_fig(s, r)
		if hf then table.insert(kids, hf) end
		table.insert(kids, ui.el("div", {class = "tp-dock-a"}, {
			c.button("新会话", "new-chat=" .. fmt.pct(s.sel), {variant = "primary", size = "sm", icon = "pen", title = "新会话位于 " .. project_name(r), disabled = s.launch_pending}),
			c.button(if mine then "编辑" else "保存为项目…", "edit-selected", {size = "sm", icon = if mine then "sliders" else "folder-plus"}),
			c.icon_button("more", "actions", "更多操作（⇧F10）", {size = "sm"}),
		}))
	end
	-- Keyed by the selection, so its entrance plays once per choice and not on a repaint.
	return ui.col({ui.el("div", {key = "inspector", class = "tp-dock"}, {ui.el("div", {key = "on:" .. s.sel, class = "tp-dock-in"}, kids)})})
end
local function confirm_view(s: any): any
	local conf = s.confirm
	local busy = s.busy
	local buttons = {}
	for i, b in conf.buttons do
		if i == 2 then table.insert(buttons, c.grow()) end
		table.insert(buttons, c.button(if busy then (if b.id == "cancel" then "隐藏" else s.busy_label or "处理中…") else b.label, "confirm=" .. b.id, {key = b.id, variant = if b.id == "cancel" then "ghost" else b.variant, focused = conf.focus == i, disabled = b.disabled or (busy and b.id ~= "cancel")}))
	end
	local body = table.clone(conf.body)
	if busy then table.insert(body, ui.el("div", {class = "tp-loading"}, {ui.node("spinner", {style = "ring"}), ui.el("span", {text = (s.busy_label or "处理中…") .. " 可以隐藏此对话框，改动会继续进行。"})})) end
	if conf.error then table.insert(body, c.banner("op-error", "error", "warn", conf.error)) end
	return ui.node("overlay", {key = "confirm:" .. conf.kind, modal = true, size = "sm", head = conf.title, role = "tern-projects.dialog"}, {
		ui.el("div", {key = "body", class = "tp-form"}, body),
		c.footer(buttons),
	})
end
local function menu_view(s: any): any
	local m = s.menu
	local kids = {}
	local n = 0
	for _, id in m.ids do
		if id == "-" then
			n += 1
			table.insert(kids, ui.node("rule", {key = "sep" .. tostring(n)}))
		else
			local meta = MENU_META[id] or {label = id}
			local checked = id == "scope=" .. s.scope or id == "sort=" .. s.sort or id == "recent=" .. s.recent_filter
			local icon = if checked then "check" else meta.icon
			table.insert(kids, ui.node("item", {key = id, label = meta.label, icon = icon, tone = meta.tone, hint = meta.hint, role = if meta.tone == "error" then "tern-projects.menu-danger" else "tern-projects.menu-item", actions = {click = "menu=" .. id}}))
		end
	end
	local anchor: any = "center"
	local idx = table.find(s.order, m.target)
	if idx and math.floor((idx - 1) / PAGE) == s.page then anchor = {node = "main.rows." .. m.target, side = "below"} end
	-- Non-modal like a native context menu: a click elsewhere dismisses it and still lands.
	local modal = anchor == "center"
	return ui.node("overlay", {key = "menu", modal = modal, anchor = anchor, size = "sm", head = m.title, aria = m.title or "操作", role = "tern-projects.menu"}, {
		ui.node("list", {key = "list", selected = "layer.menu.list." .. m.selected}, kids),
	})
end
-- Your turns on the right, the agent's on the left.
local function preview_view(s: any): any
	local p = s.preview
	local data = p.data
	local kids: {any} = {}
	if p.error then
		table.insert(kids, ui.el("div", {key = "error", class = "tp-chat-msg agent", text = fmt.error(p.error)}))
	elseif not data then
		table.insert(kids, ui.el("div", {key = "loading", class = "tp-chat-meta", text = p.hint or "正在加载…"}))
	else
		local label = if type(data.label) == "string" then data.label else "Agent"
		table.insert(kids, ui.el("div", {key = "meta", class = "tp-chat-meta", text = label .. " · " .. fmt.path(tostring(data.cwd or ""))}))
		local hidden = tonumber(data.hidden) or 0
		if hidden > 0 then
			table.insert(kids, ui.el("div", {key = "hidden", class = "tp-chat-meta", text = string.format("前面 %d 条消息未显示", hidden)}))
		end
		for i, turn in data.turns do
			local user = turn.role == "user"
			table.insert(kids, ui.el("div", {key = "t" .. tostring(i), class = "tp-chat-msg " .. (if user then "user" else "agent")}, {
				ui.el("div", {class = "tp-chat-who", text = if user then "你" else label}),
				ui.md(turn.markdown),
			}))
		end
		if #data.turns == 0 then table.insert(kids, ui.el("div", {key = "empty", class = "tp-chat-meta", text = "没有可显示的消息。"})) end
	end
	-- Non-modal: the list above stays clickable, and keys still reach the panel.
	return ui.node("overlay", {key = "preview", side = "bottom", size = 0.6, head = p.title, icon = fmt.agent_icon(p.agent or ""), ["end"] = "layer.preview.close", aria = "会话预览", role = "tern-projects.preview"}, {
		c.icon_button("x", "preview-close", "关闭预览（Esc）", {key = "close", variant = "ghost", size = "xs"}),
		ui.el("div", {key = "chat", class = "tp-chat"}, kids),
	})
end
local function layer_view(s: any): any?
	if s.editor then
		local d = s.editor
		if d.browser then return ui.col({picker.view(d.browser.picker, s.busy)}) end
		return ui.col({editor.view(d, s.busy)})
	end
	if s.picker then return ui.col({picker.view(s.picker, s.busy)}) end
	local kids: {any} = {}
	-- Workspaces hides the drawer like Settings: its own dialogs keep the layer.
	if s.preview and s.mode ~= "settings" and s.mode ~= "workspaces" then table.insert(kids, preview_view(s)) end
	if s.confirm then table.insert(kids, confirm_view(s)) elseif s.menu then table.insert(kids, menu_view(s)) end
	-- The layer's root node is never drawn, so a bare overlay would lose its sheet and spill its body over the page.
	if #kids == 0 and s.mode == "workspaces" then
		local dialog = workspaces.layer(s)
		if dialog then table.insert(kids, dialog) end
	end
	if #kids > 0 then return ui.col(kids) end
	return nil
end

-- Block --------------------------------------------------------------------------------------------

local panel: BlockDef<any> = {
	font = "sans", -- the UI face; without it Tern draws the whole panel in the terminal font
	init = function(cx, args, saved)
		-- A reopened pane keeps the folder it was retargeted to, and the last Recents scope.
		local carried_cwd = if type(saved) == "table" and type(saved.ctx_cwd) == "string" then saved.ctx_cwd else nil
		local function initial_filter(): string
			if type(saved) == "table" and (saved.recents == "all" or saved.recents == "folder") then return saved.recents end
			return stored_filter() or "folder"
		end
		local s: any = {cx = cx, mode = args and args[1] or "projects", ctx_cwd = carried_cwd or (args and args[2] or ""), want_repo = true, view = "mine", recent_filter = initial_filter(), recent_scope = nil, recent_pending = nil, recent_error = nil, projects = {}, pinned = {}, recent = {}, marked = {}, snoozed = {}, expanded = {}, more = {}, settings = {icon_style = "color"}, query = tf.new(""), query_all = false, scope = "all", sort = "updated", results = {}, total = 0, offset = 0, page = 0, rows = {}, order = {}, gen = 0, tokens = {}, alive = true, busy = false, indexing = false, loaded = false, archived = {}, live = {}, launch_pending = false, launch_slow = false, launch_wait_seq = 0, git = {}, git_at = {}, git_ver = {}, git_seq = 0, prs = {}, prs_at = {}, prs_gh = nil, prs_message = nil, prs_seq = 0, prs_ver = {}}
		workspaces.init(s, live, function(state: any, cwd: string, choose: boolean?)
			if state.launch_pending then return end
			cancel_flow(state)
			state.launch_target = {cwd = cwd, label = fmt.basename(cwd), folders = 1}
			start_launch(state, choose == true)
		end, function(state: any, source: string)
			open_editor(state, {name = fmt.basename(source), folders = {source}})
		end, function(state: any)
			change_mode(state, "projects")
		end)
		s.live_hist = {}; s.heat = {}; s.drops = 0; s.clearing = {}; s.picked = {}; s.pick_anchor = nil; s.viewers = {}
		panels[s] = true
		-- Tern calls `resize` only when the size changes, so a reloaded panel never hears of its width again.
		s.cols = cx.cols
		local ok_ascii, kv_ascii = pcall(tern.kv.get, ASCII_KEY)
		s.ascii = not (ok_ascii and kv_ascii == false)
		local ok_work, kv_work = pcall(tern.kv.get, "tpzh-show-working")
		s.show_working = ok_work and kv_work == true
		local ok_snz, kv_snz = pcall(tern.kv.get, "tpzh-show-snoozed")
		s.show_snoozed = ok_snz and kv_snz == true
		if saved then
			if saved.mode == "workspaces" then s.mode = "workspaces" end
			if saved.view == "mine" or saved.view == "discovered" then s.view = saved.view end
			if saved.scope == "workspace" or saved.scope == "repository" or saved.scope == "all" then s.scope = saved.scope end
			if saved.sort == "updated" or saved.sort == "relevance" then s.sort = saved.sort end
			if type(saved.query) == "string" then tf.set(s.query, saved.query) end
			if type(saved.expanded) == "table" then
				for _, key in saved.expanded do if type(key) == "string" then s.expanded[key] = true end end
			end
		end
		local ok_exp, kv_exp = pcall(tern.kv.get, EXPANDED_KEY)
		if ok_exp and type(kv_exp) == "table" then
			for key, open in kv_exp do if open then s.expanded[key] = true end end
		end
		if s.mode == "workspaces" and not s.workspaces.available then s.mode = "projects" end
		pcall(tern.fs.write, tern.plugin.data .. "/panel-cols", tostring(cx.cols))
		rebuild(s)
		if s.mode == "settings" then watch_shortcuts(s) end
		refresh(s)
		local function tick()
			tern.timer(120000, function()
				if not live(s) then s.alive = false; return end
				if s.resting then s.refresh_due = true else refresh(s, true) end
				tick()
			end)
		end
		tick()
		fig_wake(s)
		return s
	end,
	save = function(s)
		local expanded = {}
		for key, open in s.expanded do if open then table.insert(expanded, key) end end
		return {mode = s.mode, view = s.view, query = s.query.text, scope = s.scope, sort = s.sort, recents = s.recent_filter, ctx_cwd = s.ctx_cwd, expanded = expanded}
	end,
	-- Width-dependent layout (row previews, icon-only controls) must follow pane resizes.
	resize = function(s, cols, _rows, _cx) s.cols = cols end,
	title = function(s) return if s.mode == "projects" then "项目" elseif s.mode == "search" then "项目 · 搜索" elseif s.mode == "workspaces" then "项目 · 工作区" else "项目 · 设置" end,
	view = function(s, cx)
		local cols = s.cols or 44
		local children: {any} = {nav_view(s, cols < 48)}
		local building = cli.status()
		if building then
			table.insert(children, c.banner("building", "info", nil, building .. " 安装或更新后只运行一次，可能需要几分钟。", nil, true))
		end
		if s.launch_pending then
			table.insert(children, c.banner("launch-wait", "info", nil, wait_text(s, false), {c.button("取消", "cancel-launch", {size = "xs"})}, true))
		end
		if s.error then
			local buttons = {}
			if s.error_reload then table.insert(buttons, c.button("重新加载", "reload", {size = "xs"})) end
			table.insert(buttons, c.icon_button("x", "dismiss-error", "忽略", {variant = "ghost", size = "xs"}))
			table.insert(children, c.banner("error", "error", "warn", fmt.error(s.error), buttons))
		end
		if s.busy and s.busy_label and not s.editor and not s.picker and not s.confirm then table.insert(children, c.banner("busy", "info", nil, s.busy_label .. " 改动在继续进行。", nil, true)) end
		if s.mode == "settings" then
			table.insert(children, settings_view(s))
		elseif s.mode == "workspaces" then
			for _, node in workspaces.view(s) do table.insert(children, node) end
		else
			if s.mode == "projects" then table.insert(children, projects_bar(s, cols)); if s.loaded then table.insert(children, stat_row(s)) end; if index_shown(s) then table.insert(children, index_fig(s)) end
			else for _, n in search_bar(s) do table.insert(children, n) end end
			table.insert(children, list_view(s))
			local pg = pager(s)
			if pg then table.insert(children, pg) end
			if s.undo then
				table.insert(children, ui.el("div", {key = "undo", class = "tp-undo", attrs = {role = "status"}}, {
					ui.el("span", {class = "tp-undo-t", text = s.undo.text}),
					c.button("撤销", "undo", {size = "xs", variant = "ghost", title = "撤销（Ctrl+Z）"}),
				}))
			end
			-- The drawer covers the lower part: the list keeps the selection above it.
			if s.preview then table.insert(children, ui.el("div", {key = "preview-space", class = "tp-preview-space"})) end
		end
		local result: any = {main = ui.col(children)}
		-- The drawer shows the selected chat, so the dock it would cover is left out.
		if s.mode ~= "settings" and s.mode ~= "workspaces" and not s.preview then result.dock = dock_view(s) end
		result.layer = layer_view(s)
		return result
	end,
	key = function(s, k, _cx)
		triage.rest(s, false)
		if k.name == "escape" and s.launch_pending then action(s, "cancel-launch", nil); return true end
		if s.busy then
			if k.name == "escape" then
				-- Once the busy dialog is hidden, Esc closes the drawer that is still on screen.
				if s.preview and not (s.confirm or s.picker or s.editor or s.menu) then close_preview(s) else hide_busy(s) end
			end
			return true
		end
		if s.editor then
			local d = s.editor
			if d.browser then
				local handled, intent, value = editor.browser_key(d, k)
				browser_intent(s, intent, value)
				return handled
			end
			local handled, intent, value = editor.key(d, k)
			editor_intent(s, intent, value)
			return handled
		end
		if s.picker then
			local _, intent = picker.key(s.picker, k)
			picker_action(s, intent)
			return true
		end
		if s.confirm then return confirm_key(s, k) end
		if s.menu then return menu_key(s, k) end
		if (k.name == "z" and (k.ctrl or k.meta) and not k.shift) and s.undo then triage.run_undo(s); return true end
		local name = k.name
		if name == "escape" and s.preview and s.mode ~= "settings" and s.mode ~= "workspaces" then close_preview(s); return true end
		if name == "escape" and s.picked and next(s.picked) ~= nil then triage.clear_picks(s); return true end
		if s.mode == "workspaces" and workspaces.key(s, k) then return true end
		if name == "tab" then
			local stops = {"projects", "search", "settings"}
			if s.workspaces.available then table.insert(stops, 2, "workspaces") end
			local i = table.find(stops, s.mode) or 1
			change_mode(s, stops[(i - 1 + (if k.shift then -1 else 1)) % #stops + 1])
			return true
		end
		if name == "r" and k.ctrl then refresh(s); return true end
		if name == "n" and (k.meta or (k.ctrl and tern.runtime.os ~= "macos")) then new_chat(s, nil, k.shift == true); return true end
		if name == "/" and s.mode ~= "search" then change_mode(s, "search"); return true end
		if name == "escape" and s.mode ~= "search" then
			s.sel = nil; s.settings_focus = nil; return true
		end
		if name == "paste" and s.mode == "projects" then return triage.drop_folders(s, k.text or "") end
		if s.mode == "settings" then return settings_key(s, k) end
		if name == "f10" and k.shift then open_menu(s, nil); return true end
		if k.alt and (name == "up" or name == "down") and s.mode == "projects" then
			local row = s.rows[s.sel or ""]
			if row and row.kind == "project" then step_project(s, s.sel, if name == "up" then -1 else 1); return true end
		end
		if name == "up" or name == "down" then
			if k.shift and s.mode == "projects" and not (k.ctrl or k.alt or k.meta) then
				if not (s.pick_anchor and s.rows[s.pick_anchor]) and s.sel and s.rows[s.sel] and s.rows[s.sel].kind == "session" then s.pick_anchor = s.sel end
				nav(s, if name == "up" then -1 else 1)
				if s.sel then triage.pick(s, s.sel, "range") end
				return true
			end
			nav(s, if name == "up" then -1 else 1); return true
		end
		if name == "page_up" or name == "page_down" then for _ = 1, 10 do nav(s, if name == "page_up" then -1 else 1); if s.loading then break end end; return true end
		if name == "enter" then activate(s, s.sel); return true end
		if name == "y" and k.ctrl then action(s, "copy-resume-command", nil); return true end
		if s.mode == "projects" then
			-- Space previews here only: in Search it types into the query.
			if name == "space" then action(s, "preview", nil); return true end
			if name == "x" and not (k.ctrl or k.alt or k.meta or k.shift) then
				local row = s.rows[s.sel or ""]
				if row and row.kind == "session" then triage.pick(s, s.sel, "toggle") end
				return true
			end
			if not (k.ctrl or k.alt or k.meta) and string.match(name, "^[1-9]$") then
				local key = triage.jump_keys(s)[tonumber(name)]
				if key then activate(s, key) end
				return true
			end
			if name == "left" or name == "right" then
				local row = s.rows[s.sel or ""]
				if row and row.kind == "project" then
					s.expanded[s.sel] = name == "right"; persist_expanded(s); rebuild(s)
				elseif row and row.kind == "session" then
					local flag = "subs:" .. row.ref.uid
					if row.subs and name == "right" and not s.expanded[flag] then toggle_subs(s, s.sel, true)
					elseif row.subs and name == "left" and s.expanded[flag] then toggle_subs(s, s.sel, false)
					elseif name == "left" and row.tree_parent then s.sel = row.tree_parent
					elseif name == "left" and row.parent and s.rows[row.parent] then s.sel = row.parent end
				end
				if s.sel then local idx = table.find(s.order, s.sel); if idx then s.page = math.floor((idx - 1) / PAGE) end end
				request_prs(s)
				return true
			end
		elseif s.mode == "search" then
			if name == "left" or name == "right" then
				local row = s.rows[s.sel or ""]
				if row and row.kind == "session" then
					local flag = "subs:" .. row.ref.uid
					if row.subs and name == "right" and not s.expanded[flag] then toggle_subs(s, s.sel, true)
					elseif row.subs and name == "left" and s.expanded[flag] then toggle_subs(s, s.sel, false)
					elseif name == "left" and row.tree_parent then s.sel = row.tree_parent end
				end
				return true
			end
			local before = s.query.text
			if name == "escape" and s.sel then s.sel = nil; return true end
			if name == "escape" then
				if before == "" then change_mode(s, "projects"); return true end
				tf.set(s.query, ""); s.query_all = false
			else
				local handled, all = input.key(s.query, s.query_all, k, tern.runtime.os)
				s.query_all = all
				if not handled then return false end
			end
			if before ~= s.query.text then search_changed(s) end
			return true
		end
		return false
	end,
	event = function(s, ev, cx)
		local id, name = ev.id or "", ev.ev
		if name == "action" and ev.act == "live-state" then
			if s.live_payload == ev.value then return end
			local ok, data = pcall(tern.json.decode, ev.value or "")
			if ok and type(data) == "table" then
				s.live_payload = ev.value
				local ended = record_live(s, data)
				s.live = data
				-- The index learns of a finished turn now, not at the next timed refresh: its chat may be new, and its project moves up.
				if s.resting then s.refresh_due = s.refresh_due or ended
				else
					triage.show_live(s)
					if ended then refresh(s, true) end
				end
			end
			return
		end
		if name == "action" and ev.act == "shown" then
			local on, window = string.match(ev.value or "", "^([01]) (.+)$")
			if window then
				s.viewers[window] = if on == "1" then true else nil
				triage.rest(s, next(s.viewers) == nil)
			end
			return
		end
		if name ~= "action" then triage.rest(s, false) end
		if name == "action" and ev.act == "project-drop" then
			-- Tern hides a dropped name until its row changes: a new key shows it at once, moved or refused.
			s.drops += 1
			local from, to = string.match(ev.item or "", "^main%.rows%.(.+)%.name%d+$"), string.match(id, "^main%.rows%.(.+)$")
			if from and to then move_project(s, from, to, ev.value) end
			cx:render()
			return
		end
		if name == "action" and ev.act == "follow-chat" then
			if type(ev.value) == "string" then
				for _, chat in s.marked or {} do
					if type(chat) == "table" and live_chat_matches(chat, ev.value) then triage.clear_marks(s, chat) end
				end
			end
			if follow_chat(s, ev.value) then s.pending_follow = nil
			else
				s.pending_follow = ev.value
				-- Every focus sends this, plain shells too: only a transcript not asked about before moves the selection.
				if ev.value ~= s.asked_chat and string.find(ev.value or "", "%.jsonl$") then s.asked_chat = ev.value; s.want_repo = true; select_repo(s) end
			end
			cx:render()
			return
		end
		if name == "action" and ev.act == "follow-cwd" then
			if follow_cwd(s, ev.value) then s.want_repo = true; select_repo(s); cx:render() end
			return
		end
		if name == "action" and ev.act == "idle-preview" then
			local ok, data = pcall(tern.json.decode, ev.value or "")
			if ok and type(data) == "table" then triage.idle_answer(s, data); cx:render() end
			return
		end
		if name == "action" and ev.act == "prompt-answer" then
			local ok, data = pcall(tern.json.decode, ev.value or "")
			if ok and type(data) == "table" and type(data.key) == "string" and data.key ~= "" and type(data.text) == "string" then
				if data.kind == "rename" then
					local uid, text = data.key, data.text
					mutate(s, {op = "chat-update", uid = uid, title = text}, function()
						toast(s, "success", if string.match(text, "^%s*$") then "已恢复原标题" else "已重命名")
					end)
				elseif data.kind == "model" then
					local d = s.editor
					if d and d.token == data.key then
						local text = string.match(data.text, "^%s*(.-)%s*$") or ""
						d.default_model = if text == "" then nil else text
						s.cx:render()
					end
				end
			end
			return
		end
		if workspaces.event(s, ev) then
			if ev.act ~= "workspace-agents" or (s.mode == "workspaces" and s.workspaces.visible) then cx:render() end
			return
		end
		if name == "action" and ev.act == "shortcut-state" then
			if s.mode ~= "settings" or s.shortcut_payload == ev.value then return end
			local ok, data = pcall(tern.json.decode, ev.value or "")
			if ok and type(data) == "table" then
				s.shortcut_payload = ev.value
				s.shortcut_bindings = data.bindings
				s.shortcut_error = data.error
				cx:render()
			end
			return
		end
		if s.menu and string.sub(id, 1, 11) ~= "layer.menu." and id ~= "layer.menu" then s.menu = nil end
		if name == "focus" or name == "edit" then
			if s.busy then return end
			local field
			if s.editor and not s.editor.browser then
				if id ~= NAME_FIELD then return end
				if name == "focus" then s.editor.focus = "name" end
				if s.editor.focus ~= "name" then return end
				field = s.editor.name
			elseif not s.editor and not s.picker and not s.confirm and not s.menu and s.mode == "search" and id == SEARCH_FIELD then field = s.query end
			if not field then return end
			if name == "focus" then cx:frame({{"focus", id}})
			else
				local before = field.text
				if input.edit(field, ev) then
					if field == s.query then
						s.query_all = false
						if before ~= field.text then search_changed(s) end
					else s.editor.selected_all = false; s.editor.name_touched = true end
				end
			end
		elseif name == "select" or name == "activate" then
			local item = ev.item or ""
			if s.editor and s.editor.browser then
				local p = s.editor.browser.picker
				p.selected = item
				editor.sync_browser(s.editor)
				if name == "activate" then local _, intent, value = editor.browser_key(s.editor, {name = "enter"} :: any); browser_intent(s, intent, value) end
			elseif s.picker then
				s.picker.selected = item
				if name == "activate" then local a = picker.primary(s.picker); if a then picker_action(s, a.id) end end
			elseif not s.editor and not s.confirm and not s.menu and id == "main.rows" then
				local key = string.match(item, "^main%.rows%.(.+)$") or item
				local row = s.rows[key]
				if row and navigable(row) then triage.clear_picks(s); s.sel = key; if name == "activate" then activate(s, key) else request_prs(s) end end
			end
		elseif name == "action" then
			local act, value = ev.act or "", ev.value
			if act == "cancel-launch" then action(s, act, value)
			elseif string.sub(act, 1, 5) == "open=" then
				local payload = string.sub(act, 6)
				local mode, cwd = string.match(payload, "^([^:]+):?(.*)")
				if mode then s.editor = nil; cancel_flow(s); if cwd ~= "" then s.ctx_cwd = cwd end; change_mode(s, mode) end
			elseif s.editor then
				if s.editor.browser then
					if act == "close" or act == "add" then browser_intent(s, act, nil)
					elseif act == "go" then local _, intent, v = editor.browser_key(s.editor, {name = "enter"} :: any); browser_intent(s, intent, v)
					elseif act == "clear" then
						tf.set(s.editor.browser.picker.query, "")
						s.editor.browser.picker.query_all = false
						browser_query(s)
					end
				elseif act == "editor" then action(s, act, value) end
			elseif s.picker then picker_action(s, act)
			elseif s.confirm then
				if act == "confirm" and value then confirm_action(s, value) end
			elseif s.menu then
				if act == "menu" and value then menu_activate(s, value) end
			elseif not s.busy and (act == "row" or act == "subtoggle") then
				local key = fmt.unpct(type(value) == "string" and value or (string.match(id, "^main%.rows%.(.+)$") or ""))
				local row = s.rows[key]
				local handled = false
				if row and row.kind == "session" then
					handled = true
					local mods = type(ev.mods) == "table" and ev.mods or {}
					local function has_mod(name: string): boolean
						for _, m in mods do if m == name then return true end end
						return false
					end
					if has_mod("shift") then
						triage.pick(s, key, "range")
						s.sel = key
					elseif has_mod("ctrl") or has_mod("meta") then
						triage.pick(s, key, "toggle")
						s.sel = key
					elseif act == "row" then
						triage.clear_picks(s)
						s.sel = key
						request_prs(s)
					else
						triage.clear_picks(s)
						action(s, "subtoggle", fmt.pct(key))
					end
				end
				if not handled then
					if value == nil then
						local target = string.match(id, "^main%.rows%.(.+)$")
						if target and s.rows[target] and table.find(menu_ids(s, target), act) then value = fmt.pct(target) end
					end
					action(s, act, value)
				end
			else
				if value == nil then
					local target = string.match(id, "^main%.rows%.(.+)$")
					if target and s.rows[target] and table.find(menu_ids(s, target), act) then value = fmt.pct(target) end
				end
				action(s, act, value)
			end
		end
		cx:render()
	end,
}

-- An open preview follows the selection, whichever input moved it.
local handle_key, handle_event = panel.key, panel.event
panel.key = function(s, k, cx)
	local handled = handle_key(s, k, cx)
	follow_preview(s)
	return handled
end
panel.event = function(s, ev, cx)
	handle_event(s, ev, cx)
	follow_preview(s)
end
return panel
