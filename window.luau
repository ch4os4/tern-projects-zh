--!strict
-- tern-projects window half: commands, toggle logic, and guarded launch routes.
-- iOS has no tern.process; skip setup on that platform.
if tern.runtime.os == "ios" then
	return
end

local fmt = require("./lib/fmt")
local resume = require("./lib/resume")
require("./lib/workspace-agents").start()
local follow = require("./lib/follow-cwd")
follow.start()
local unpct = fmt.unpct
local pct = fmt.pct

local KIND = "tern-projects-zh.panel"
local WIDTH = 44

local LAUNCH_CLAIM_LIFETIME = 10 -- seconds; must match the panel's one-shot claim lifetime
local DEFAULT_SHARE = 0.16 -- sidebar's share of its split; Tern sizes the first frame from it

-- Panes this window created, so pane_closed can still name their tab afterwards.
local ours: { [number]: number } = {}
-- The live key last pushed to each sidebar, so polling only re-sends on a changed chat.
local follow_sent: { [number]: string } = {}
local follow_warned: { [number]: boolean } = {}
local live_warned: { [number]: boolean } = {}
-- Each tab's sidebar share as last seen. A share that moved since then is a user's drag.
local seen_share: { [number]: number? } = {}
-- Agent panes whose turn ended out of the user's view: unread until the chat comes into view.
-- Each value names how the unseen turn ended: "done" or "failed".
local unread: { [number]: string } = {}
-- A sidebar in a tab this window does not show rests: it stops repainting and refreshing. Each
-- window speaks for itself, so a sidebar another window shows stays awake.
local WINDOW = tostring({}) .. "/" .. tostring(os.clock())
local shown_sent: { [number]: boolean } = {}
-- The sidebar is never dismissable; a closed pane comes back on the next focus.

-- Look a pane up through the window's pane list: cx.session:pane(id) can return nil for a live pane.
local function find_pane(cx: WindowCx, id: number?): PaneInfo?
	if id == nil then return nil end
	for _, p in cx.session:panes() do
		if p.pane == id then return p end
	end
	return nil
end

local function publish_shown(cx: WindowCx, tab: number)
	for _, p in cx.session:panes() do
		if p.block == KIND and p.exited == nil and p.tab ~= nil then
			local shown = p.tab == tab
			if shown_sent[p.pane] ~= shown and pcall(function()
				cx.session:event(p.pane, { ev = "action", id = "main", act = "shown", value = (if shown then "1 " else "0 ") .. WINDOW })
			end) then shown_sent[p.pane] = shown end
		end
	end
end

local function share(): number
	local ok, value = pcall(tern.kv.get, "sidebar-share")
	if ok and type(value) == "number" and value > 0.05 and value < 0.95 then
		return value
	end
	return DEFAULT_SHARE
end

-- A dead pane (exited != nil) still lists, but must be treated as absent so the sidebar rebuilds.
local function pane_of(cx: WindowCx, tab: number): number?
	for _, p in cx.session:panes() do
		if p.block == KIND and p.tab == tab and p.exited == nil then
			return p.pane
		end
	end
	return nil
end

-- The sidebar's share of its tab when its split is the tab's root (the sidebar beside the chat).
-- A nested split measures a share of something smaller, so it is not remembered.
local function root_share(cx: WindowCx, tab: number, pane: number): number?
	local ok, layout = pcall(function() return cx.session:layout(tab) end)
	if not ok or layout == nil then return nil end
	local root: any = layout.root
	if root.split == "right" and type(root.ratio) == "number" and root[1] ~= nil and root[1].pane == pane then return root.ratio end
	return nil
end

-- Keep the width the user dragged a sidebar to, so the next tab's sidebar opens at it. Only a
-- share that moved since the last look is stored: switching to a tab whose sidebar was never
-- resized must not overwrite the drag in another tab. A first look only records the share.
local function remember_share(cx: WindowCx)
	for _, t in cx.session:tabs() do
		local pane = pane_of(cx, t.id)
		local ratio = if pane ~= nil then root_share(cx, t.id, pane) else nil
		local last = seen_share[t.id]
		seen_share[t.id] = ratio
		if ratio ~= nil and last ~= nil and math.abs(ratio - last) >= 0.005 and ratio > 0.05 and ratio < 0.95 then
			pcall(tern.kv.set, "sidebar-share", ratio)
		end
	end
end

local function cwd_of(cx: WindowCx, tab: number): string
	for _, t in cx.session:tabs() do
		if t.id == tab then
			return t.cwd or ""
		end
	end
	return ""
end

-- The pane a new sidebar attaches to. Terminal panes come first: splitting a narrow
-- block pane would make the ratio small in columns and leave the sidebar unreadable.
local function anchor(cx: WindowCx, tab: number): number?
	for _, p in cx.session:panes() do
		if p.tab == tab and p.focused and p.kind == nil and p.block ~= KIND then
			return p.pane
		end
	end
	for _, p in cx.session:panes() do
		if p.tab == tab and p.kind == nil and p.block ~= KIND then
			return p.pane
		end
	end
	for _, p in cx.session:panes() do
		if p.tab == tab and p.block ~= KIND then
			return p.pane
		end
	end
	return nil
end

local create: (WindowCx, number, string, string, boolean?) -> number?
local follow_chat: (WindowCx, number, number?, boolean) -> ()
local publish_again: (WindowCx) -> ()

-- Open the sidebar on a tab, or retarget an existing one. `reveal` moves focus into it.
local function open_panel(cx: WindowCx, mode: string?, cwd: string?, reveal: boolean?): number?
	local fi = find_pane(cx, cx.session:focused())
	local tab = fi ~= nil and fi.tab or nil
	if tab == nil then return nil end

	local panel = pane_of(cx, tab)
	if panel ~= nil then
		if mode ~= nil then
			local target_cwd = cwd or ""
			cx.session:event(panel, {
				ev = "action",
				id = "main",
				act = "open=" .. mode .. ":" .. target_cwd,
				value = mode .. ":" .. target_cwd,
			})
		end
		if reveal then cx.layout:focus(panel) end
		return panel
	end
	local pane = create(cx, tab, mode or "projects", cwd or cwd_of(cx, tab), reveal == true)
	if pane == nil then
		cx:toast("error", "项目面板打不开", "运行 tern plugin list 查看插件状态。")
	end
	return pane
end

-- The always-on rule: every tab gets its sidebar, and a closed one comes back.
local function ensure(cx: WindowCx, tab: number)
	if pane_of(cx, tab) ~= nil then return end
	create(cx, tab, "projects", cwd_of(cx, tab), false)
end

-- Close any dead sidebar pane this tab left behind, then re-measure the anchor.
local function sweep_dead(cx: WindowCx, tab: number)
	for _, p in cx.session:panes() do
		if p.block == KIND and p.tab == tab and p.exited ~= nil then
			ours[p.pane] = nil
			pcall(function() cx.layout:close(p.pane) end)
		end
	end
end

create = function(cx: WindowCx, tab: number, mode: string, cwd: string, reveal: boolean?): number?
	sweep_dead(cx, tab)
	local target = anchor(cx, tab)
	if target == nil then
		-- A tab holding nothing yet (a new session's default tab before its shell appears) gets its
		-- sidebar on the next focus; only a tab with panes and no usable anchor is worth a warning.
		local held = 0
		for _, p in cx.session:panes() do
			if p.tab == tab then held += 1 end
		end
		if held > 0 then
			tern.log.warn("tern-projects-zh: no anchor for tab " .. tostring(tab) .. " (" .. tostring(held) .. " panes in tab)")
		end
		return nil
	end
	local ok, pane = pcall(function()
		return cx:new_block(KIND, { mode, cwd }, "split", { target = target, dir = "left", ratio = share(), focus = reveal == true })
	end)
	if not ok then
		tern.log.warn("tern-projects-zh: new_block failed: " .. tostring(pane))
		return nil
	end
	if type(pane) ~= "number" then
		tern.log.warn("tern-projects-zh: new_block returned " .. type(pane))
		return nil
	end
	ours[pane] = tab
	-- A new sidebar's first look is its baseline, not a drag.
	seen_share[tab] = nil
	return pane
end


-- User overrides take precedence over plugin defaults. Migrate only exact old actions.
local function migrate_keybinds(cx: WindowCx)
	local replacements = {
		["plugin.tern-sessions.sessions"] = "plugin.tern-projects-zh.projects",
		["plugin.tern-sessions.search"] = "plugin.tern-projects-zh.search",
	}
	for chord, value in cx.settings:keybinds() do
		if type(value) == "string" then
			local replacement = replacements[value]
			if replacement ~= nil then cx.settings:bind(chord, replacement) end
		else
			local changed = false
			local actions: { string } = {}
			for _, action in value do
				local replacement = replacements[action]
				table.insert(actions, replacement or action)
				if replacement ~= nil then changed = true end
			end
			if changed then cx.settings:bind(chord, actions) end
		end
	end
end

-- No default keys off macOS: Tern 1.0 binds ctrl+alt+s and ctrl+alt+shift+s itself, so the old
-- defaults were left out of the keymap. Settings › 全局快捷键 shows each action ID to bind.
tern.command({
	id = "projects",
	title = "项目",
	icon = "folder",
	keys = if tern.runtime.os == "macos" then { "cmd+alt+s" } else nil,
	run = function(cx)
		migrate_keybinds(cx)
		open_panel(cx, "projects", nil, true)
	end,
})

tern.command({
	id = "search",
	title = "项目：搜索",
	icon = "search",
	keys = if tern.runtime.os == "macos" then { "ctrl+alt+cmd+s" } else nil,
	run = function(cx)
		migrate_keybinds(cx)
		open_panel(cx, "search", nil, true)
	end,
})

tern.command({
	id = "settings",
	title = "项目：设置",
	icon = "settings",
	run = function(cx) open_panel(cx, "settings", nil, true) end,
})

-- Lifecycle: the sidebar is part of every tab, created when the tab is first seen.
-- Session events may carry a tab's one-based position; pane lists always carry its id.
local function tab_id(cx: WindowCx, tab: number): number
	local tabs = cx.session:tabs()
	for _, t in tabs do
		if t.id == tab then return tab end
	end
	for _, t in tabs do
		if t.position == tab then return t.id end
	end
	return tab
end

-- Event handlers leave their parameters unannotated, as the SDK samples do: tern.d.luau types
-- most events through a `(...any) -> ...any` overload that rejects annotated handlers.
tern.on("window_start", function(cx)
	migrate_keybinds(cx)
	local fi = find_pane(cx, cx.session:focused())
	if fi ~= nil and fi.tab ~= nil then ensure(cx, tab_id(cx, fi.tab)) end
	for _, t in cx.session:tabs() do ensure(cx, t.id) end
end)

-- Panes by last focus, newest first: the order the recent-chats picker lists them in.
local visits: { number } = {}
local function visit(pane: number)
	local at = table.find(visits, pane)
	if at then table.remove(visits, at) end
	table.insert(visits, 1, pane)
	visits[51] = nil
end

-- Whether focus on `focused` puts the chat in `pane` before the user: the chat itself, or the sidebar beside
-- it. A tab left through its sidebar gives the sidebar the focus again when the user comes back.
local function in_view(cx: WindowCx, pane: number, focused: number?): boolean
	if pane == focused then return true end
	local p = find_pane(cx, focused)
	return p ~= nil and p.block == KIND and p.tab ~= nil and p.tab == cx.session:tab_of(pane)
end

tern.on("focus", function(ev, cx)
	local tab = tab_id(cx, ev.tab)
	ensure(cx, tab)
	publish_shown(cx, tab)
	remember_share(cx)
	local p = find_pane(cx, ev.pane)
	if p ~= nil and p.block ~= KIND and p.tab ~= nil then
		visit(p.pane)
		follow_chat(cx, p.tab, p.pane, true)
	end
	local read = false
	for pane in unread do
		if in_view(cx, pane, ev.pane) then
			unread[pane] = nil
			read = true
		end
	end
	if read then publish_again(cx) end
end)

tern.on("tab_created", function(ev, cx)
	ensure(cx, tab_id(cx, ev.tab))
end)

-- The sidebar is never dismissable: whenever any pane closes, every tab is re-checked on
-- the next tick. Restored panes are not in `ours`, so the pane's own id cannot be used.
tern.on("pane_closed", function(ev, _cx)
	ours[ev.pane] = nil
	shown_sent[ev.pane] = nil
	follow_sent[ev.pane] = nil
	follow_warned[ev.pane] = nil
	live_warned[ev.pane] = nil
	unread[ev.pane] = nil
	local at = table.find(visits, ev.pane)
	if at then table.remove(visits, at) end
	-- The event's cx is destructed by the time the timer fires; timers get their own.
	tern.timer(120, function(cx2: WindowCx?)
		if cx2 == nil then return end
		for _, t in cx2.session:tabs() do ensure(cx2, t.id) end
	end)
end)

tern.on("tab_closed", function(ev, _cx)
	local gone = {}
	for pane, tab in ours do
		if tab == ev.tab then table.insert(gone, pane) end
	end
	for _, pane in gone do ours[pane] = nil end
	seen_share[ev.tab] = nil
end)

local function publish_shortcuts(cx: WindowCx, pane: number)
	local ok, keymap = pcall(function() return cx.actions:keys() end)
	local bindings: {[string]: {string}} = {projects = {}, search = {}, settings = {}, recent = {}}
	if ok then
		for chord, actions in keymap do
			for _, id in actions do
				local name = string.match(id, "^plugin%.tern%-projects%-zh%.([a-z]+)$")
				if name and bindings[name] then table.insert(bindings[name], chord) end
			end
		end
		for _, chords in bindings do table.sort(chords) end
	end
	cx.session:event(pane, {
		ev = "action", id = "main", act = "shortcut-state",
		value = tern.json.encode(if ok then {bindings = bindings} else {error = tostring(keymap)}),
	})
end

-- Live chats: the window API lists a pane's program without its arguments, and only the
-- arguments name a session (`claude --resume <id>`, `omp --restore '<path>'`). `tern inspect
-- --json` carries them, plus each pane's `omp_session_file`: the transcript omp writes now,
-- which also covers a fresh `omp` and a pane that switched sessions. `cx.agents:list()` adds
-- each agent pane's state. Every sidebar receives the keys and states of every session's live
-- panes, its own tab's marked `here`; the resume route uses the same listing to focus a chat
-- that already runs instead of starting a second copy.
local LIVE_POLL_MS = 2500
local LIVE_MAX_FAILURES = 3
local live_sent: { [number]: string } = {}
local live_failures = 0
-- Every live non-panel pane of the last listing, keyed by its omp session file, else its
-- command line.
local live_panes: { { pane: number, key: string } } = {}
-- The last listing, so an agent's state change is published without waiting for the next poll.
local last_listing: any = nil
local function live_key_for(pane: number?): string?
	if pane == nil then return nil end
	for _, entry in live_panes do
		if entry.pane == pane then return entry.key end
	end
	return nil
end

-- Follow the chat running in the focused pane: select and reveal its row in the same tab's
-- sidebar. `force` is used on focus so switching away and back re-centers the panel.
follow_chat = function(cx: WindowCx, tab: number, pane: number?, force: boolean)
	local key = live_key_for(pane)
	if key == nil then return end
	for _, p in cx.session:panes() do
		if p.block == KIND and p.exited == nil and p.tab == tab then
			if force or follow_sent[p.pane] ~= key then
				local ok, err = pcall(function()
					cx.session:event(p.pane, { ev = "action", id = "main", act = "follow-chat", value = key })
				end)
				if ok then
					follow_sent[p.pane] = key
					follow_warned[p.pane] = nil
				elseif not follow_warned[p.pane] then
					follow_warned[p.pane] = true
					tern.log.warn("tern-projects-zh: follow-chat to pane " .. tostring(p.pane) .. " failed: " .. tostring(err))
				end
			end
		end
	end
end

local function publish_live(cx: WindowCx, listing: any)
	last_listing = listing
	local state_of: { [number]: string } = {}
	local aok, agents = pcall(function() return cx.agents:list() end)
	if aok then
		for _, a in agents :: { any } do
			if type(a.pane) == "number" and type(a.state) == "string" then state_of[a.pane] = a.state end
		end
	end
	local file_of: { [number]: string } = {}
	local folder_of: { [number]: string } = {} -- of OMP chats
	for _, p in (listing.panes or {}) :: { any } do
		if type(p.pane) == "number" and type(p.omp_session_file) == "string" and p.omp_session_file ~= "" then
			file_of[p.pane] = p.omp_session_file
			if type(p.cwd) == "string" then folder_of[p.pane] = p.cwd end
		end
	end
	local all: { { key: string, state: string?, tab: number?, pane: number } } = {}
	local panes: { { pane: number, key: string } } = {}
	for _, s in (listing.sessions or {}) :: { any } do
		for _, t in (s.tabs or {}) :: { any } do
			for _, b in (t.blocks or {}) :: { any } do
				if b.live == true and type(b.program) == "string" and b.program ~= KIND and type(b.id) == "number" then
					local key = file_of[b.id]
					if key == nil then
						local parts = { b.program }
						for _, a in (b.args or {}) :: { any } do
							if type(a) == "string" then table.insert(parts, a) end
						end
						key = table.concat(parts, " ")
					end
					table.insert(panes, { pane = b.id, key = key })
					table.insert(all, { key = key, state = state_of[b.id], tab = if type(t.id) == "number" then t.id else nil, pane = b.id })
				end
			end
		end
	end
	live_panes = panes
	for _, p in cx.session:panes() do
		if p.block == KIND and p.exited == nil and p.tab ~= nil then
			local entries: { any } = {}
			for _, e in all do
				table.insert(entries, { key = e.key, state = e.state, here = if e.tab == p.tab then true else nil, cwd = if e.tab == p.tab then folder_of[e.pane] else nil, unread = if unread[e.pane] then true else nil, failed = if unread[e.pane] == "failed" then true else nil })
			end
			local value = tern.json.encode(entries)
			if live_sent[p.pane] ~= value then
				local ok, err = pcall(function()
					cx.session:event(p.pane, { ev = "action", id = "main", act = "live-state", value = value })
				end)
				if ok then
					live_sent[p.pane] = value
					live_warned[p.pane] = nil
				elseif not live_warned[p.pane] then
					live_warned[p.pane] = true
					tern.log.warn("tern-projects-zh: live-state to pane " .. tostring(p.pane) .. " failed: " .. tostring(err))
				end
			end
		end
	end
	-- A tab can be focused before its omp session file is known. The poll then becomes the
	-- first moment the sidebar can resolve which chat to follow.
	local focused = find_pane(cx, cx.session:focused())
	if focused ~= nil and focused.tab ~= nil then
		publish_shown(cx, focused.tab)
		if focused.block ~= KIND then follow_chat(cx, focused.tab, focused.pane, false) end
	end
end

-- Re-send the last listing with fresh agent states and unread marks, without polling.
publish_again = function(cx: WindowCx)
	if last_listing ~= nil then publish_live(cx, last_listing) end
end

-- The pane whose key names a chat id, from the last listing.
local function live_pane_for(id: string): number?
	if id == "" then return nil end
	for _, entry in live_panes do
		if string.find(entry.key, id, 1, true) then return entry.pane end
	end
	return nil
end

-- Ending idle chats. Tern hibernates idle panes on macOS and Linux only, so on Windows every chat
-- left open keeps its processes. With a threshold set in Settings, an OMP chat idle that long is
-- closed: its transcript stays, and its row in the sidebar resumes it.
local IDLE_KEY = "tpzh-idle-minutes" -- tern.kv, written by the panel; absent ends nothing
local IDLE_SWEEP_SECONDS = 60
local idle_swept = 0

-- Whether ending a chat would lose something its dock shows. OMP reports `idle` as soon as its own
-- turn ends, even while a background job or a subagent it started still runs.
local function dock_holds(node: any): boolean
	local p = node.p or {}
	if node.more ~= nil -- cut short, so it cannot tell
		or p.role == "omp.hud.job"
		or (p.role == "omp.tray.card" and (p.status == "running" or p.status == "queued"))
		or p.role == "omp.composer.focus" -- a subagent's chat is in view, which hides the job rows
		or (p.role == "omp.composer.chips" and p.hidden ~= true) -- attachments not sent yet
		or (node.k == "editor" and type(p.text) == "string" and p.text ~= "") -- a draft not sent yet
	then
		return true
	end
	for _, child in node.c or {} do
		if dock_holds(child) then return true end
	end
	return false
end

-- The OMP chats without output for `minutes` that can end without losing anything. A chat whose
-- dock cannot be read stays.
local function idle_chats(cx: WindowCx, minutes: number): { { pane: number, title: string } }
	local quiet: { [number]: string } = {}
	for _, p in (last_listing.panes or {}) :: { any } do
		if type(p.omp_session_file) == "string" and type(p.quiet_ms) == "number" and p.quiet_ms >= minutes * 60000 and p.keep_awake ~= true then
			-- A chat nobody has named is just "omp": its folder tells it apart.
			local title = if type(p.title) == "string" then p.title else ""
			quiet[p.pane] = if title == "" or title == "omp" then "omp · " .. fmt.basename(p.cwd or "") else title
		end
	end
	local kept: { [number]: boolean } = {} -- tabs on screen, and those of a locked session
	for _, s in (last_listing.sessions or {}) :: { any } do
		for _, t in (s.tabs or {}) :: { any } do
			if t.shown == true then kept[t.id] = true end
		end
	end
	local focused = find_pane(cx, cx.session:focused())
	if focused ~= nil and focused.tab ~= nil then kept[focused.tab] = true end
	for _, s in cx.session:sessions() do
		if s.locked then
			for _, tab in s.tabs do kept[tab] = true end
		end
	end
	local out = {}
	for _, a in cx.agents:list() :: { any } do
		local title = quiet[a.pane]
		-- Without a command of its own, OMP was typed into the user's shell, which would close with it.
		if title ~= nil and a.state == "idle" and type(a.command) == "string" and unread[a.pane] == nil then
			local tab = cx.session:tab_of(a.pane)
			if tab ~= nil and not kept[tab] then
				-- A tree read from one node carries that node as `main`.
				local ok, tree = pcall(function() return cx.session:surface(a.pane, { root = "dock" }) end)
				local dock = if ok and type(tree) == "table" then tree.main else nil
				if dock ~= nil and dock.id == "dock" and not dock_holds(dock) then
					table.insert(out, { pane = a.pane, title = title })
				end
			end
		end
	end
	return out
end

-- Once a minute, on a fresh listing, end the chats idle past the threshold.
local function sweep_idle(cx: WindowCx)
	local now = os.time()
	if now - idle_swept < IDLE_SWEEP_SECONDS then return end
	idle_swept = now
	local minutes = tern.kv.get(IDLE_KEY)
	if type(minutes) ~= "number" or minutes <= 0 then return end
	local chats = idle_chats(cx, minutes)
	if #chats == 0 then return end
	local panes, sessions = cx.session:panes(), cx.session:sessions()
	local ended: { [number]: boolean } = {}
	local titles: { string } = {}
	for _, chat in chats do
		local ok, err = pcall(function() cx.agents:stop(chat.pane) end)
		if ok then
			ended[chat.pane] = true
			table.insert(titles, chat.title)
		else
			tern.log.warn("tern-projects-zh: cannot end idle chat in pane " .. tostring(chat.pane) .. ": " .. tostring(err))
		end
	end
	if #titles == 0 then return end
	-- A tab left with only its sidebar goes too; a session keeps its last tab, as after a deletion.
	for _, s in sessions do
		local left = #s.tabs
		for _, tab in s.tabs do
			local hit, only, sidebars = false, true, {}
			for _, p in panes do
				if p.tab == tab then
					if ended[p.pane] then hit = true
					elseif p.block == KIND then table.insert(sidebars, p.pane)
					else only = false end
				end
			end
			if hit and only and left > 1 then
				left -= 1
				for _, pane in sidebars do
					ours[pane] = nil
					pcall(function() cx.layout:close(pane) end)
				end
			end
		end
	end
	local names = table.concat(titles, "、", 1, math.min(3, #titles)) .. (if #titles > 3 then " 等" else "")
	tern.log.info("tern-projects-zh: ended " .. tostring(#titles) .. " chats idle for " .. tostring(minutes) .. " min: " .. table.concat(titles, ", "))
	cx:toast("info", "已结束 " .. tostring(#titles) .. " 个空闲会话", names .. "。在侧栏点会话可以恢复。")
end

local function poll_live()
	local ok, err = pcall(tern.process.run, { "tern", "inspect", "--json" }, { timeout_ms = 5000 }, function(result: any, cx: any)
		local pok, perr = pcall(function()
			if result.status ~= 0 then error("tern inspect --json exited " .. tostring(result.status) .. ": " .. tostring(result.stderr)) end
			local listing = tern.json.decode(result.stdout or "")
			if type(listing) ~= "table" or cx == nil then error("tern inspect --json gave no listing") end
			publish_live(cx, listing)
		end)
		if pok then
			live_failures = 0
			local sok, serr = pcall(sweep_idle, cx)
			if not sok then tern.log.warn("tern-projects-zh: idle chats: " .. tostring(serr)) end
		else
			live_failures += 1
			tern.log.warn("tern-projects-zh: live chats (" .. tostring(live_failures) .. "/" .. tostring(LIVE_MAX_FAILURES) .. "): " .. tostring(perr))
			if live_failures >= LIVE_MAX_FAILURES then return end
		end
		tern.timer(LIVE_POLL_MS, poll_live)
	end)
	if not ok then
		tern.log.warn("tern-projects-zh: cannot run tern inspect; live chats off: " .. tostring(err))
	end
end
tern.timer(LIVE_POLL_MS, poll_live)

-- A state change reaches the sidebars at once instead of at the next poll. Keys come from the
-- last listing, so a pane opened since then still waits for the poll.
tern.on("agent_state", function(_ev, cx)
	publish_again(cx)
end)

-- A turn that ends out of view is unread until its chat comes into view; an agent that exits or
-- closes is no longer unread.
tern.on("agent_finished", function(ev, cx)
	if (ev.result == "done" or ev.result == "failed") and not in_view(cx, ev.pane, cx.session:focused()) then
		unread[ev.pane] = ev.result
	else
		unread[ev.pane] = nil
	end
	publish_again(cx)
end)

tern.command({
	id = "recent",
	title = "项目：最近的会话",
	icon = "clock",
	run = function(cx)
		local ok, agents = pcall(function() return cx.agents:list() end)
		if not ok then
			cx:toast("error", "无法列出正在运行的会话")
			return
		end
		local candidates: { any } = {}
		local focused = cx.session:focused()
		for _, a in agents :: { any } do
			if a.state ~= "exited" and a.pane ~= focused then table.insert(candidates, a) end
		end
		local by_pane, ordered, used = {}, {}, {}
		for _, a in candidates do by_pane[a.pane] = a end
		for _, p in visits do
			local a = by_pane[p]
			if a ~= nil and not used[p] then table.insert(ordered, a); used[p] = true end
		end
		for _, a in candidates do
			if not used[a.pane] then table.insert(ordered, a); used[a.pane] = true end
		end
		if #ordered == 0 then
			cx:toast("info", "没有其他正在运行的会话")
			return
		end
		local title_of, sname_of = {}, {}
		for _, s in ((if last_listing ~= nil then last_listing.sessions else nil) or {}) :: { any } do
			for _, t in (s.tabs or {}) :: { any } do
				for _, b in (t.blocks or {}) :: { any } do
					if type(b.id) == "number" then
						title_of[b.id] = b.title
						sname_of[b.id] = s.name
					end
				end
			end
		end
		local items: { any } = {}
		for i = 1, math.min(10, #ordered) do
			local a = ordered[i]
			local label = title_of[a.pane]
			if type(label) ~= "string" or label == "" then label = fmt.basename(a.cwd or "") end
			local word = "空闲"
			if a.state == "waiting_input" then word = "等待输入"
			elseif a.state == "working" then word = "工作中"
			elseif unread[a.pane] == "failed" then word = "失败"
			elseif unread[a.pane] ~= nil then word = "完成" end
			local sname = sname_of[a.pane]
			table.insert(items, { label = label, detail = if type(sname) == "string" and sname ~= "" then sname .. " · " .. word else word, icon = "terminal", pane = a.pane })
		end
		cx:pick({ placeholder = "最近的会话", action = "切换", icon = "clock", items = items }):next(function(item, _err, cx2)
			if item == nil or cx2 == nil then return end
			local fok = pcall(function() cx2.layout:focus(item.pane) end)
			if not fok then cx2:toast("error", "无法切换到这个会话") end
		end)
	end,
})

-- Host-generated commands must execute only on the originating local window.
tern.route.link(function(link: any, cx: WindowCx)
	local route, q = string.match(link.url, "^tern%-projects%-zh://([a-z]+)%?(.*)$")
	if route ~= "resume" and route ~= "launch" and route ~= "shortcuts" and route ~= "keyboard" and route ~= "keyconfig"
		and route ~= "prompt" and route ~= "ask" and route ~= "interrupt" and route ~= "seen" and route ~= "idle" then return nil end
	if link.pane == nil then return { handled = true } end
	local origin = find_pane(cx, link.pane)
	if route == "shortcuts" or route == "keyboard" or route == "keyconfig" then
		if origin == nil or origin.block ~= KIND or cx.session:focused() ~= link.pane then
			return { handled = true }
		end
		if route == "shortcuts" then
			publish_shortcuts(cx, link.pane)
		elseif route == "keyconfig" then
			cx:command("open_config")
		else
			cx:command("preferences")
			cx:toast("info", "自定义项目快捷键", "打开键盘设置，搜索「项目」。")
		end
		return { handled = true }
	end
	if route == "prompt" or route == "ask" or route == "interrupt" or route == "seen" or route == "idle" then
		if origin == nil or origin.block ~= KIND or origin.exited ~= nil or cx.session:focused() ~= link.pane then
			return { handled = true }
		end
		-- Which chats a threshold would end right now, for the panel to confirm before it saves one.
		if route == "idle" then
			local minutes = tonumber(string.match(q, "^minutes=(%d+)$"))
			if minutes == nil then return { handled = true } end
			local answer: any = { minutes = minutes }
			if last_listing == nil or live_failures >= LIVE_MAX_FAILURES then
				answer.error = "读不到正在运行的会话。重新加载插件后再试。"
			else
				answer.titles = {}
				for _, chat in idle_chats(cx, minutes) do table.insert(answer.titles, chat.title) end
			end
			cx.session:event(link.pane, { ev = "action", id = "main", act = "idle-preview", value = tern.json.encode(answer) })
			return { handled = true }
		end
		if route == "seen" then
			local id = unpct(string.match(q, "id=([^&]*)") or "")
			local changed = false
			if id ~= "" then
				for _, entry in live_panes do
					if string.find(entry.key, id, 1, true) and unread[entry.pane] ~= nil then
						unread[entry.pane] = nil
						changed = true
					end
				end
			end
			if changed then publish_again(cx) end
			return { handled = true }
		end
		if route == "prompt" then
			local kind = unpct(string.match(q, "kind=([^&]*)") or "")
			if kind ~= "rename" and kind ~= "model" then return { handled = true } end
			local key = unpct(string.match(q, "key=([^&]*)") or "")
			local value = unpct(string.match(q, "value=([^&]*)") or "")
			local placeholder = if kind == "rename" then "会话标题，留空恢复原标题" else "模型名，留空使用工具默认"
			cx:prompt({ value = value, placeholder = placeholder, icon = if kind == "rename" then "pen" else "sliders", action = if kind == "rename" then "重命名" else "确定" }):next(function(text, _err, cx2)
				if text == nil or cx2 == nil then return end
				local panel = find_pane(cx2, link.pane)
				if panel == nil or panel.block ~= KIND or panel.exited ~= nil then return end
				cx2.session:event(link.pane, {
					ev = "action", id = "main", act = "prompt-answer",
					value = tern.json.encode({ kind = kind, key = key, text = text }),
				})
			end)
			return { handled = true }
		end
		local id = unpct(string.match(q, "id=([^&]*)") or "")
		if route == "interrupt" then
			local target = live_pane_for(id)
			if target == nil then
				cx:toast("error", "这个会话没有在运行")
				return { handled = true }
			end
			local ok, err = pcall(function() cx.agents:interrupt(target) end)
			if ok then cx:toast("success", "已中断") else cx:toast("error", "未能中断", tostring(err)) end
			return { handled = true }
		end
		if live_pane_for(id) == nil then
			cx:toast("error", "这个会话没有在运行")
			return { handled = true }
		end
		cx:prompt({ placeholder = "发给这个会话", icon = "message", action = "发送" }):next(function(text, _err, cx2)
			if text == nil or cx2 == nil or string.match(text, "^%s*$") then return end
			local target = live_pane_for(id)
			if target == nil then
				cx2:toast("error", "这个会话没有在运行")
				return
			end
			local ok, err = pcall(function() cx2.agents:ask(target, text) end)
			if ok then cx2:toast("success", "已发送") else cx2:toast("error", "未能发送", tostring(err)) end
		end)
		return { handled = true }
	end
	local key = ""
	local pending: any = nil
	if route == "launch" then
		local nonce = unpct(string.match(q, "n=([^&]*)") or "")
		if nonce == "" then return { handled = true } end
		key = "launch:" .. nonce
		local ok, claim = pcall(tern.kv.get, key)
		if not ok or type(claim) ~= "table" then return { handled = true } end
		pending = claim
	end
	-- A claim never substitutes for a live Projects panel in this window. In particular,
	-- a link credited to a newly focused pane cannot authorize a different pane's launch.
	if origin == nil or origin.block ~= KIND or (pending and pending.pane ~= link.pane) then
		if pending then cx:toast("error", "会话未启动", "请聚焦项目面板后重试。") end
		return { handled = true }
	end
	if cx.session:focused() ~= link.pane then
		if pending then cx:toast("error", "会话未启动", "请聚焦项目面板后重试。") end
		return { handled = true }
	end
	if cx.hosts:current().kind ~= "local" then
		cx:toast("error", "无法在远程主机上启动本地会话", "请先切换到本地主机。")
		return { handled = true }
	end
	local cwd = unpct(string.match(q, "cwd=([^&]*)") or "")
	local cmd = unpct(string.match(q, "cmd=([^&]*)") or "")
	local name = unpct(string.match(q, "name=([^&]*)") or "")
	if cmd == "" or cwd == "" or string.find(cwd, "[%z\r\n]") or string.find(cmd, "[%z\r\n]") or string.find(name, "[%z\r\n]") then
		cx:toast("error", "启动参数无效", "工作目录或命令缺失或无效。")
		return { handled = true }
	end
	-- A chat that already runs in some pane is shown, not started again: two harness
	-- processes on one transcript would corrupt it. `tern-projects-zh://resume` names the chat.
	if route == "resume" then
		local running = live_pane_for(unpct(string.match(q, "id=([^&]*)") or ""))
		if running ~= nil then
			local focused, ferr = pcall(function() cx.layout:focus(running) end)
			if focused then return { handled = true } end
			tern.log.warn("tern-projects-zh: cannot focus running chat pane " .. tostring(running) .. ": " .. tostring(ferr))
		end
	end
	-- Resumed chats bypass the interactive shell wrappers that select ACP (#6 upstream).
	-- The resume route carries no claim; it is always a resuming chat.
	if route == "resume" then
		cmd = resume.command(cmd, cx.settings:get("agents"))
	end
	if pending then
		local created = pending.created
		local age = if type(created) == "number" then os.time() - created else LAUNCH_CLAIM_LIFETIME
		if age < 0 or age >= LAUNCH_CLAIM_LIFETIME or pending.cwd ~= cwd or pending.command ~= cmd or (pending.name or "") ~= name then
			return { handled = true }
		end
		-- Plugin-opened chats bypass the interactive shell wrappers that select ACP
		-- (#6 upstream): fresh launches and resumes alike are rewritten here, after
		-- the claim check, which always compares the backend's original command.
		cmd = resume.command(cmd, cx.settings:get("agents"))
		-- Only the matching, authorized window consumes this nonce. Reject replay even
		-- when tab creation fails, and fail closed if removing the claim fails.
		local consumed = pcall(tern.kv.set, key, nil)
		if not consumed then
			cx:toast("error", "会话未启动", "无法读取启动授权，请重试。")
			return { handled = true }
		end
	end
	-- One Tern session per project. The panel names it (project name, or the discovered group's
	-- folder, so worktree chats stay with their project); a chat outside every group uses its
	-- own directory name. `sessions:create` opens a default tab; the chat tab replaces it.
	if name == "" then name = fmt.basename(cwd) end
	local function open_tab(cx2: WindowCx, stale: number?)
		local ok, pane = pcall(function() return cx2.layout:new_tab({ cwd = cwd, command = cmd }) end)
		if not ok or pane == nil then
			cx2:toast("error", "无法打开会话标签页", if ok then "Tern 没有创建标签页。" else tostring(pane))
			return
		end
		if stale == nil then return end
		-- Sidebar last, so ensure() cannot rebuild it before the tab is gone.
		local panes = cx2.session:panes()
		for _, p in panes do
			if p.tab == stale and p.block ~= KIND then pcall(function() cx2.layout:close(p.pane) end) end
		end
		for _, p in panes do
			if p.tab == stale and p.block == KIND then ours[p.pane] = nil; pcall(function() cx2.layout:close(p.pane) end) end
		end
	end
	-- Switching and creating settle asynchronously: `cx.session:sessions()` must show the target
	-- current (and, when created here, holding only its default tab) before the chat tab opens.
	local function settle(cx2: WindowCx, target: number, created: boolean, tries: number)
		for _, s in cx2.session:sessions() do
			if s.id == target and s.current and (not created or #s.tabs == 1) then
				open_tab(cx2, if created then s.tabs[1] else nil)
				return
			end
		end
		if tries <= 1 then
			cx2:toast("error", "会话未启动", "Tern 没有切换到会话 " .. name .. "。")
			return
		end
		tern.timer(100, function(cx3: WindowCx?) if cx3 ~= nil then settle(cx3, target, created, tries - 1) end end)
	end
	if cx.sessions:current().name == name then
		open_tab(cx, nil)
		return { handled = true }
	end
	local existing = cx.session:find_session(name)
	local ok, result = pcall(function()
		if existing ~= nil then cx.sessions:switch(existing); return existing end
		return cx.sessions:create({ name = name, cwd = cwd }).id
	end)
	if not ok then
		cx:toast("error", "会话未启动", tostring(result))
		return { handled = true }
	end
	settle(cx, result, existing == nil, 30)
	return { handled = true }
end)

-- Suppress unused warning for pct (used by blocks/panel.luau via lib/fmt.luau).
local _ = pct

-- Module load runs on plugin reload too, when window_start has already fired.
tern.timer(300, function(cx: WindowCx?)
	if cx == nil then return end
	local fi = find_pane(cx, cx.session:focused())
	if fi ~= nil and fi.tab ~= nil then
		ensure(cx, fi.tab)
	end
end)
