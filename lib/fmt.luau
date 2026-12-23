--!strict
-- Formatting helpers: ages, agent labels/icons, percent-encoding, snippet spans.

local fmt = {}

local MONTHS = {"1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"}

-- Compact age from a millisecond timestamp: 刚刚, 5分, 3时, 2天, then a calendar date.
function fmt.age(ms: number): string
	local now = os.time()
	local diff = now * 1000 - ms
	if diff < 60000 then
		return "刚刚"
	elseif diff < 3600000 then
		return math.floor(diff / 60000) .. "分"
	elseif diff < 86400000 then
		return math.floor(diff / 3600000) .. "时"
	elseif diff < 604800000 then
		return math.floor(diff / 86400000) .. "天"
	end
	local t = os.date("*t", math.floor(ms / 1000)) :: any
	local this_year = (os.date("*t", now) :: any).year
	if t.year == this_year then return MONTHS[t.month] .. " " .. t.day end
	return MONTHS[t.month] .. " " .. t.year
end

-- Epoch (seconds) of a local wall-clock time: os.time reads a table as UTC in Luau, os.date gives local time.
-- Re-measures the offset at the corrected instant so DST change days use that day's offset; os.time normalises day overflow.
local function wall_at(y: number, m: number, day: number, hour: number): number
	local raw = os.time({year = y, month = m, day = day, hour = hour, min = 0, sec = 0})
	local d1 = os.date("*t", raw) :: any
	local off1 = os.time({year = d1.year, month = d1.month, day = d1.day, hour = d1.hour, min = d1.min, sec = d1.sec}) - raw
	local corrected = raw - off1
	local d2 = os.date("*t", corrected) :: any
	local off2 = os.time({year = d2.year, month = d2.month, day = d2.day, hour = d2.hour, min = d2.min, sec = d2.sec}) - corrected
	return raw - off2
end

-- Clock time of a millisecond timestamp: 今天 15:30, 明天 09:00, or 12月28日 09:00.
function fmt.clock(ms: number, now: number?): string
	local t = os.date("*t", math.floor(ms / 1000)) :: any
	local d0 = os.date("*t", now or os.time()) :: any
	local hm = string.format("%02d:%02d", t.hour, t.min)
	if t.year == d0.year and t.month == d0.month and t.day == d0.day then return "今天 " .. hm end
	local d1 = os.date("*t", wall_at(d0.year, d0.month, d0.day + 1, 12)) :: any
	if t.year == d1.year and t.month == d1.month and t.day == d1.day then return "明天 " .. hm end
	return string.format("%d月%d日 %s", t.month, t.day, hm)
end

-- Reminder presets for `now` (seconds); every result is in the future on a whole minute.
function fmt.reminder_times(now: number): {{label: string, at: number}}
	local out = {{label = "1 小时后", at = math.floor(now / 60) * 60 + 3600}, {label = "3 小时后", at = math.floor(now / 60) * 60 + 10800}}
	local d = os.date("*t", now) :: any
	if d.hour < 17 then
		table.insert(out, {label = "今天 18:00", at = wall_at(d.year, d.month, d.day, 18)})
	end
	table.insert(out, {label = "明天 09:00", at = wall_at(d.year, d.month, d.day + 1, 9)})
	local days = (9 - d.wday) % 7
	if days == 0 then days = 7 end
	-- Sunday's Monday is tomorrow (days == 1), already covered by 明天 09:00.
	if days > 1 then
		table.insert(out, {label = "下周一 09:00", at = wall_at(d.year, d.month, d.day + days, 9)})
	end
	return out
end

-- Long relative time for sentences: "刚刚", "5 分钟前", "3 月 2 日".
function fmt.ago(ms: number): string
	local diff = os.time() * 1000 - ms
	if diff < 60000 then return "刚刚" end
	if diff < 3600000 then return math.floor(diff / 60000) .. " 分钟前" end
	if diff < 86400000 then return math.floor(diff / 3600000) .. " 小时前" end
	if diff < 604800000 then return math.floor(diff / 86400000) .. " 天前" end
	return "于 " .. fmt.age(ms)
end

local NOUNS = { chat = "会话", chats = "会话", message = "消息", messages = "消息", folder = "目录", folders = "目录" }

function fmt.plural(n: number, one: string): string
	return tostring(n) .. " " .. ((NOUNS :: {[string]: string})[one] or one)
end

-- One-line Git summary: branch and nonzero change counts. Returns "" without a repository.
function fmt.git_summary(repo: any?): string
	if type(repo) ~= "table" then return "" end
	local parts: {string} = {}
	if type(repo.branch) == "string" and repo.branch ~= "" then table.insert(parts, "分支 " .. repo.branch) end
	local dirty = if type(repo.dirty) == "number" then repo.dirty else 0
	local ahead = if type(repo.ahead) == "number" then repo.ahead else 0
	local behind = if type(repo.behind) == "number" then repo.behind else 0
	if dirty > 0 then table.insert(parts, fmt.plural(dirty, "个文件") .. "未提交") end
	if ahead > 0 then table.insert(parts, fmt.plural(ahead, "个提交") .. "未推送") end
	if behind > 0 then table.insert(parts, "落后 " .. fmt.plural(behind, "个提交")) end
	return table.concat(parts, " · ")
end

local home_dir: string? = nil
-- A path as people type it: the home directory as ~, macOS /private/{tmp,var} aliases unwrapped.
function fmt.path(p: string): string
	if home_dir == nil then home_dir = tern.getenv("HOME") or "" end
	local h = home_dir :: string
	local out = p
	for _, alias in {"/tmp", "/var"} do
		local real = "/private" .. alias
		if out == real or string.sub(out, 1, #real + 1) == real .. "/" then out = string.sub(out, 9); break end
	end
	if h ~= "" and h ~= "/" then
		if out == h then return "~" end
		if string.sub(out, 1, #h + 1) == h .. "/" then return "~" .. string.sub(out, #h + 1) end
	end
	return out
end

function fmt.basename(p: string): string
	local trimmed = string.gsub(p, "[/\\]+$", "")
	return string.match(trimmed, "([^/\\]+)$") or p
end

-- Agent display label.
function fmt.agent_label(agent: string): string
	if agent == "codex" then return "Codex"
	elseif agent == "claude" then return "Claude Code"
	elseif agent == "omp" then return "OMP"
	elseif agent == "pi" then return "Pi"
	elseif agent == "opencode" then return "OpenCode"
	elseif agent == "cursor" then return "Cursor"
	else return agent end
end

-- Agent icon name for ui.node icon prop.
function fmt.agent_icon(agent: string): string
	if agent == "codex" then return "app-codex"
	elseif agent == "claude" then return "app-claude"
	elseif agent == "omp" then return "app-omp"
	elseif agent == "pi" then return "pi-mark"
	elseif agent == "opencode" then return "terminal"
	elseif agent == "cursor" then return "cursor"
	else return "history" end
end

function fmt.agent_tone(agent: string, style: string?): string?
	if style == "monochrome" then return nil end
	local tones = { omp = "accent", claude = "warning", codex = "success", pi = "info", opencode = "user", cursor = "accent" }
	return (tones :: {[string]: string})[agent]
end

-- Percent-encode every byte outside [A-Za-z0-9-_.~].
function fmt.pct(s: string): string
	return (string.gsub(s, "[^A-Za-z0-9%-_.~]", function(c)
		return string.format("%%%02X", string.byte(c))
	end))
end

-- Percent-decode a string.
function fmt.unpct(s: string): string
	return (string.gsub(s, "%%(%x%x)", function(h)
		return string.char(tonumber(h, 16) :: number)
	end))
end

-- Backend stderr as a sentence: no "error:" prefix, trimmed, capitalized.
function fmt.error(err: string): string
	local msg = string.gsub((string.gsub(err, "^%s*[Ee]rror:%s*", "")), "%s+$", "")
	return string.upper(string.sub(msg, 1, 1)) .. string.sub(msg, 2)
end

-- Compact usage: plain under 1,000, whole K, M with one decimal from 999,500; cost shown from half a cent.
function fmt.usage(tokens: number, cost: number): string
	if tokens <= 0 then return "" end
	local text
	if tokens >= 999500 then
		text = string.format("%.1fM token", tokens / 1000000)
	elseif tokens >= 1000 then
		text = tostring(math.floor(tokens / 1000)) .. "K token"
	else
		text = tostring(math.floor(tokens)) .. " token"
	end
	if cost >= 0.005 then text ..= string.format(" · 约 $%.2f", cost) end
	return text
end

-- Removes `prefix` (compared without highlight markers) from the start of a marked snippet.
local function strip_prefix(s: string, prefix: string): string
	local plain = string.gsub(s, "[\1\2]", "")
	local p = string.gsub(prefix, "%s+", " ")
	if p == "" or #plain <= #p or string.sub(plain, 1, #p) ~= p then return s end
	local out, seen, i = {}, 0, 1
	while i <= #s and seen < #p do
		local ch = string.sub(s, i, i)
		if ch == "\1" or ch == "\2" then table.insert(out, ch) else seen += 1 end
		i += 1
	end
	local rest = string.gsub(string.sub(s, i), "^[%s%p]*%s", "")
	-- Keep marker balance: an opened mark that was cut stays open into the rest.
	local text = table.concat(out) .. rest
	text = string.gsub(text, "\1\2", "")
	return if string.match(string.gsub(text, "[\1\2]", ""), "%S") then text else s
end

-- Parse snippet text (chars \1 … \2 mark highlighted spans) into a list of ui.span nodes.
-- `title` is dropped from the start of the snippet when the indexed body repeats it.
function fmt.snippet_spans(s: string, title: string?): { any }
	local ui = tern.ui
	s = string.gsub(s, "%s+", " ")
	if title then s = strip_prefix(s, title) end
	local parts: { any } = {}
	local i = 1
	local n = #s
	while i <= n do
		local a = string.find(s, "\1", i, true)
		if not a then
			-- No more marks; append the rest as plain muted text.
			local tail = string.sub(s, i)
			if tail ~= "" then
				table.insert(parts, ui.span(tail, "muted"))
			end
			break
		end
		-- Plain text before the mark.
		if a > i then
			table.insert(parts, ui.span(string.sub(s, i, a - 1), "muted"))
		end
		local b = string.find(s, "\2", a + 1, true)
		if not b then
			-- Unclosed mark; treat rest as highlighted.
			table.insert(parts, ui.span(string.sub(s, a + 1), "mark"))
			break
		end
		table.insert(parts, ui.span(string.sub(s, a + 1, b - 1), "mark"))
		i = b + 1
	end
	return parts
end

return fmt
