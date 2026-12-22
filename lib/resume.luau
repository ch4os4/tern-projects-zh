--!strict
-- Chats opened by this plugin do not run the interactive shell wrappers that
-- select ACP: the route spawns the harness command directly in a new tab.
-- Rewrite codex/claude launches and resumes into `tern acp …` so they render
-- as Tern chats, matching what typing the bare command in a Tern shell does.
local resume = {}

type AgentSettings = {auto_acp: boolean?, keep_tui: {string}?}

-- Of the indexed harnesses, Tern's automatic ACP wrappers support these two.
-- OMP already renders natively; Pi, OpenCode, and Cursor keep their own paths.
local prefixes = {codex = "codex resume ", claude = "claude --resume "}

-- Inverse of indexer text::shell_join: bare chars are [A-Za-z0-9_@%+=:,./-],
-- anything else is single-quoted, embedded quotes become '\'' . The closing
-- quote is replaced with \1 while scanning so it cannot re-enter quote state,
-- then stripped when the token is assembled.
local function lex_shell(command: string): {string}?
	local args: {string} = {}
	local i, n = 1, #command
	while i <= n do
		while i <= n and string.match(string.sub(command, i, i), "%s") do i += 1 end
		if i > n then break end
		local parts: {string} = {}
		while i <= n and not string.match(string.sub(command, i, i), "%s") do
			local ch = string.sub(command, i, i)
			if ch == "'" then
				local closed = false
				i += 1
				while i <= n do
					local c = string.sub(command, i, i)
					if c == "'" then
						if string.sub(command, i + 1, i + 3) == "\\''" then
							table.insert(parts, "'")
							i += 4
						else
							table.insert(parts, "\1")
							i += 1
							closed = true
							break
						end
					else
						table.insert(parts, c)
						i += 1
					end
				end
				if not closed then return nil end
			elseif ch == "\\" then
				-- shell_join never emits a bare backslash; accept it as literal anyway.
				local nxt = string.sub(command, i + 1, i + 1)
				table.insert(parts, if nxt ~= "" then nxt else "\\")
				i += 2
			else
				table.insert(parts, ch)
				i += 1
			end
		end
		table.insert(args, (string.gsub(table.concat(parts), "\1", "")))
	end
	if #args == 0 then return nil end
	return args
end

-- Decode `powershell.exe -NoProfile -EncodedCommand <b64>` (also pwsh.exe):
-- the payload is UTF-16LE base64 of `& '<arg>' '<arg>'…; exit $LASTEXITCODE`.
local function decode_powershell(command: string): string?
	local b64 = string.match(command, "^%s*powershell%.exe%s+%-NoProfile%s+%-EncodedCommand%s+(%S+)%s*$")
		or string.match(command, "^%s*pwsh%.exe%s+%-NoProfile%s+%-EncodedCommand%s+(%S+)%s*$")
		or string.match(command, "%-EncodedCommand%s+(%S+)%s*$")
	if not b64 then return nil end
	local ok, bytes = pcall((tern :: any).base64.decode, b64)
	if not ok or type(bytes) ~= "string" then return nil end
	local chars: {string} = {}
	local high = 0
	for j = 1, #bytes - 1, 2 do
		local unit = string.byte(bytes, j) + string.byte(bytes, j + 1) * 256
		if unit >= 0xD800 and unit < 0xDC00 then
			high = unit -- first half of a character above U+FFFF
		elseif unit >= 0xDC00 and unit < 0xE000 then
			table.insert(chars, utf8.char(0x10000 + (high - 0xD800) * 0x400 + unit - 0xDC00))
		else
			table.insert(chars, utf8.char(unit))
		end
	end
	return table.concat(chars)
end

-- Lex `& 'arg' 'arg'…; exit …` PowerShell literal quoting: '' is an embedded quote.
local function lex_powershell(script: string): {string}?
	local body = string.match(script, "^%s*&%s*(.-)%s*;%s*exit%s+%$LASTEXITCODE%s*$")
	if not body then return nil end
	local args: {string} = {}
	local i, n = 1, #body
	while i <= n do
		while i <= n and string.match(string.sub(body, i, i), "%s") do i += 1 end
		if i > n then break end
		if string.sub(body, i, i) ~= "'" then return nil end
		i += 1
		local parts: {string} = {}
		local closed = false
		while i <= n do
			local c = string.sub(body, i, i)
			if c == "'" then
				if string.sub(body, i + 1, i + 1) == "'" then
					table.insert(parts, "'")
					i += 2
				else
					i += 1
					closed = true
					break
				end
			else
				table.insert(parts, c)
				i += 1
			end
		end
		if not closed then return nil end
		table.insert(args, table.concat(parts))
	end
	if #args == 0 then return nil end
	return args
end

local function basename(path: string): string
	local name = string.match(path, "[^/\\]+$") or path
	return string.lower((string.gsub(name, "%.[^.]+$", "")))
end

-- Parse a launch command produced by the indexer backend into its argv:
-- shell_join text on Unix, a PowerShell EncodedCommand wrapper on Windows.
local function parse_argv(command: string): {string}?
	local script = decode_powershell(command)
	if script then return lex_powershell(script) end
	if string.match(command, "%-EncodedCommand") then return nil end
	return lex_shell(command)
end

-- Quote one argument with double quotes. nil when it holds a character that
-- stays live inside them: folders and the model name are the user's own text.
-- PowerShell, which runs the tab's command on Windows, also ends at “ ” „.
local function quote_arg(value: string): string?
	if string.match(value, "^[%w@%%+=%:,%.%/%-%\\]+$") then return value end
	if string.match(value, '["$`]') or string.match(value, "\226\128[\156-\158]") then return nil end
	return '"' .. value .. '"'
end

-- Fresh launches and resumes both bypass the interactive shell wrappers that
-- select ACP (#6 upstream). Rebuild them as `tern acp <agent>` invocations.
-- Only `--cd`/`--cwd` is dropped: the tab's own cwd carries the primary folder.
-- An argument `tern acp` cannot take keeps the original command, so the chat
-- opens in the agent's own interface instead of losing the argument.
function resume.command(command: string, agents: AgentSettings): string
	if agents.auto_acp ~= true then return command end
	for agent, prefix in prefixes do
		if string.sub(command, 1, #prefix) == prefix and not table.find(agents.keep_tui or {}, agent) then
			-- Keep the backend's already-quoted session argument intact. Only the
			-- launch command changes; the panel's copy command does not.
			return "tern acp " .. agent .. " --resume " .. string.sub(command, #prefix + 1)
		end
	end
	if string.sub(command, 1, 9) == "tern acp " then return command end
	local argv = parse_argv(command)
	if not argv then return command end
	local agent = basename(argv[1])
	if not prefixes[agent] or table.find(agents.keep_tui or {}, agent) then return command end
	local out = { "tern", "acp", agent }
	local function add(flag: string, value: string?): boolean
		local quoted = if value then quote_arg(value) else nil
		if not quoted then return false end
		table.insert(out, flag)
		table.insert(out, quoted)
		return true
	end
	local i = 2
	while i <= #argv do
		local arg = argv[i]
		if arg == "--cd" or arg == "--cwd" then
			i += 2
		elseif arg == "--model" then
			if not add(arg, argv[i + 1]) then return command end
			i += 2
		elseif arg == "--add-dir" then
			-- Claude lists every folder after one flag; `tern acp` takes one per flag.
			i += 1
			repeat
				if not add(arg, argv[i]) then return command end
				i += 1
			until i > #argv or string.sub(argv[i], 1, 2) == "--"
		elseif (agent == "codex" and arg == "resume") or (agent == "claude" and arg == "--resume") then
			if not add("--resume", argv[i + 1]) then return command end
			i += 2
		else
			return command
		end
	end
	return table.concat(out, " ")
end

return resume
