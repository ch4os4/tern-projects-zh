--!strict
-- ASCII figures: the panel's machine voice, drawn in the terminal mono one text row per line.
-- A grid is cols × rows of single glyphs with a depth buffer; `lines` turns it into row strings
-- whose blanks are no-break spaces, so a row keeps its width without `white-space: pre`.
--
-- `torus` is a port of the `spinning-torus` piece (ramp "soft") from ascii-magic-art 1.0.2,
-- https://github.com/kailashsr38/ascii-magic-art — MIT License, Copyright (c) 2026 ASCII Magic
-- (ascii-magic.com). The notice must stay with any copy of this file.
local ui = tern.ui
local ascii = {}

local BLANK = "\u{00A0}"
-- ramp "soft": blank, then 12 steps of growing ink
local SOFT = {BLANK, ".", ",", "-", "~", ":", ";", "=", "!", "*", "#", "$", "@"}

export type Grid = {cols: number, rows: number, cells: {string}, depth: {number}}

function ascii.grid(cols: number, rows: number): Grid
	local g: Grid = {cols = cols, rows = rows, cells = table.create(cols * rows, BLANK), depth = table.create(cols * rows, 0)}
	return g
end

function ascii.clear(g: Grid)
	for i = 1, g.cols * g.rows do g.cells[i] = BLANK; g.depth[i] = 0 end
end

-- Puts `ch` at integer cell (x, y), both 0-based; outside the grid is ignored.
function ascii.set(g: Grid, x: number, y: number, ch: string)
	if x < 0 or y < 0 or x >= g.cols or y >= g.rows then return end
	g.cells[y * g.cols + x + 1] = ch
end

-- Depth-tested put: the nearest sample (largest `z`) at a cell wins.
local function setz(g: Grid, fx: number, fy: number, z: number, ch: string)
	local x, y = math.floor(fx), math.floor(fy)
	if x < 0 or y < 0 or x >= g.cols or y >= g.rows then return end
	local i = y * g.cols + x + 1
	if z > g.depth[i] then g.depth[i] = z; g.cells[i] = ch end
end

-- Writes a string left to right from cell (x, y); spaces become blanks.
function ascii.text(g: Grid, x: number, y: number, s: string)
	local i = 0
	for _, code in utf8.codes(s) do
		local ch = utf8.char(code)
		ascii.set(g, x + i, y, if ch == " " then BLANK else ch)
		i += 1
	end
end

function ascii.lines(g: Grid): {string}
	local out = table.create(g.rows)
	for y = 0, g.rows - 1 do
		local base = y * g.cols
		out[y + 1] = table.concat(g.cells, "", base + 1, base + g.cols)
	end
	return out
end

local function ramp(v: number): string
	local i = math.floor(v * #SOFT) + 1
	return SOFT[math.max(1, math.min(#SOFT, i))]
end

-- A lit ring turning on two axes at time `t` (seconds), centred on (cx, cy) in cells. `size`
-- is the ring's outer radius in rows; the piece's own 48×24 frame corresponds to size 8.
function ascii.torus(g: Grid, t: number, cx: number, cy: number, size: number)
	local R1, R2, K2 = 1, 2.1, 6
	local scale = size * K2 * 2 / (R1 + R2) -- K1: cells per unit at the centre depth
	local lx, ly, lz = 0, 0.7071, -0.7071
	local a, b = t * 0.9, t * 0.45
	local ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
	local theta = 0
	while theta < 6.2832 do
		local cu, su = math.cos(theta), math.sin(theta)
		local phi = 0
		while phi < 6.2832 do
			local cm, sm = math.cos(phi), math.sin(phi)
			local o = R2 + R1 * cu
			local gx = o * (cb * cm + sa * sb * sm) - R1 * su * ca * sb
			local gy = o * (sb * cm - sa * cb * sm) + R1 * su * ca * cb
			local ooz = 1 / (K2 + ca * o * sm + R1 * su * sa)
			local nx = cu * (cb * cm + sa * sb * sm) - su * ca * sb
			local ny = cu * (sb * cm - sa * cb * sm) + su * ca * cb
			local nz = ca * cu * sm + su * sa
			local lum = math.max(0, nx * lx + ny * ly + nz * lz)
			setz(g, cx + scale * ooz * gx, cy - scale * 0.5 * ooz * gy, ooz, ramp(0.08 + lum * 0.92))
			phi += 0.04
		end
		theta += 0.1
	end
end

-- A row of runs, each `{text, class}`; adjacent runs of one class merge into one span.
-- Classes: `w` accent (working / peak), `q` foreground, `i` dim, `n` blank.
function ascii.row(key: string, runs: {{text: string, class: string}}): any
	local merged: {{text: string, class: string}} = {}
	for _, r in runs do
		local last = merged[#merged]
		if last and last.class == r.class then last.text ..= r.text
		else table.insert(merged, {text = r.text, class = r.class}) end
	end
	local spans: {any} = {}
	for _, r in merged do table.insert(spans, ui.el("span", {class = r.class, text = r.text})) end
	return ui.el("div", {key = key, class = "tp-fig-rs"}, spans)
end

-- A figure: a label row (the name, then its reading) over rows, each a string or a `row` node.
-- `kind` is a class that gives it its own entrance.
function ascii.fig(key: string, label: string, reading: string?, rows: {any}, kind: string?): any
	local head: {any} = {ui.el("span", {text = label})}
	if reading then table.insert(head, ui.el("span", {class = "tp-fig-v", text = reading})) end
	local kids: {any} = {ui.el("div", {class = "tp-fig-l"}, head)}
	for i, row in rows do
		if type(row) == "string" then table.insert(kids, ui.el("div", {key = "r" .. tostring(i), class = "tp-fig-r", text = row}))
		else table.insert(kids, row) end
	end
	return ui.el("div", {key = key, class = if kind then "tp-fig " .. kind else "tp-fig", attrs = {role = "img", ["aria-label"] = label}}, kids)
end

ascii.BLANK = BLANK

return ascii
