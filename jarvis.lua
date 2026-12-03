-- J.A.R.V.I.S.-style HUD for conky-ai-usage. Draws with Cairo; data comes
-- from `usage.py --kv`, refreshed in the background so animation never stalls.
require 'cairo'
pcall(require, 'cairo_xlib')

local DIR = debug.getinfo(1, 'S').source:sub(2):match('(.*/)') or './'
local CACHE = DIR .. 'hud-cache.txt'
local FETCH_EVERY, READ_EVERY = 60, 3          -- seconds
local FONT = 'Ubuntu Sans Mono'

local CYAN, ICE, DIM = 0x00E5FF, 0xCFF8FF, 0x4FA3B5
local AMBER, RED, CLAUDE = 0xFFB000, 0xFF3B3B, 0xF0B35A
local TAU = 2 * math.pi

local data, last_fetch, last_read = {}, -1e9, -1e9

-- ── data ────────────────────────────────────────────────────────────────
local function fetch()
  os.execute(string.format("(%q --kv > %q.tmp 2>/dev/null && mv %q.tmp %q) &",
    DIR .. 'usage.py', CACHE, CACHE, CACHE))
end

local function read_cache()
  local f = io.open(CACHE)
  if not f then return end
  local d = {}
  for line in f:lines() do
    local k, v = line:match('^([^=]+)=(.*)$')
    if k then d[k] = v end
  end
  f:close()
  if next(d) then data = d end
end

local function num(k) return tonumber(data[k]) end

local function rates(prov)
  local pre = prov .. '.live.rate_limits.'
  local pat = '^' .. (pre:gsub('%.', '%%.')) .. '([%w_]+)%.used_percent$'
  local keys, out = {}, {}
  for k in pairs(data) do
    local w = k:match(pat)
    if w then keys[#keys + 1] = w end
  end
  table.sort(keys)  -- five_hour < seven_day, primary < secondary
  for _, w in ipairs(keys) do
    local b = pre .. w .. '.'
    out[#out + 1] = { label = data[b .. 'label'] or w:upper(),
                      pct = tonumber(data[b .. 'used_percent']), resets = data[b .. 'resets'] }
  end
  return out
end

local function compact(n)
  n = tonumber(n)
  if not n then return '--' end
  if n >= 1e6 then return string.format('%.1fM', n / 1e6) end
  if n >= 1e3 then return string.format('%.1fK', n / 1e3) end
  return tostring(math.floor(n))
end

-- ── drawing primitives ──────────────────────────────────────────────────
local function rgba(cr, c, a)
  cairo_set_source_rgba(cr, math.floor(c / 65536) % 256 / 255,
    math.floor(c / 256) % 256 / 255, c % 256 / 255, a)
end

local function level(p)
  if not p then return DIM elseif p >= 90 then return RED elseif p >= 70 then return AMBER end
  return CYAN
end

local function text(cr, x, y, s, size, c, a, align, bold)
  cairo_select_font_face(cr, FONT, CAIRO_FONT_SLANT_NORMAL,
    bold and CAIRO_FONT_WEIGHT_BOLD or CAIRO_FONT_WEIGHT_NORMAL)
  cairo_set_font_size(cr, size)
  if align then
    local ext = cairo_text_extents_t:create()
    tolua.takeownership(ext)
    cairo_text_extents(cr, s, ext)
    x = x - (align == 'c' and ext.x_advance / 2 or ext.x_advance)
  end
  rgba(cr, c, (a or 1) * 0.25)                 -- soft glow pass
  cairo_move_to(cr, x + 0.6, y + 0.6); cairo_show_text(cr, s)
  rgba(cr, c, a or 1)
  cairo_move_to(cr, x, y); cairo_show_text(cr, s)
  cairo_new_path(cr)  -- drop the current point so the next arc doesn't connect to it
end

-- Segmented gauge arc with a glow under the lit part.
local function seg_arc(cr, cx, cy, r, w, start, sweep, n, pct, c)
  local step = sweep / n
  local lit = pct and math.floor(n * math.min(pct, 100) / 100 + 0.5) or 0
  if lit > 0 then
    cairo_set_line_width(cr, w * 2.4); rgba(cr, c, 0.12)
    cairo_new_path(cr); cairo_arc(cr, cx, cy, r, start, start + lit * step); cairo_stroke(cr)
  end
  cairo_set_line_width(cr, w)
  for i = 0, n - 1 do
    local a0 = start + i * step
    cairo_new_sub_path(cr)
    cairo_arc(cr, cx, cy, r, a0, a0 + step * 0.72)
    rgba(cr, i < lit and c or CYAN, i < lit and 0.95 or 0.07)
    cairo_stroke(cr)
  end
end

local function hbar(cr, x, y, w, pct, c)
  local n = 36
  local cell = w / n
  local lit = pct and math.floor(n * math.min(pct, 100) / 100 + 0.5) or 0
  for i = 0, n - 1 do
    rgba(cr, i < lit and c or CYAN, i < lit and 0.9 or 0.10)
    cairo_rectangle(cr, x + i * cell, y, cell * 0.7, 5); cairo_fill(cr)
  end
end

-- Angular panel with cut corners, the HUD "frame".
local function panel(cr, x, y, w, h, cut)
  cairo_move_to(cr, x + cut, y); cairo_line_to(cr, x + w - cut, y)
  cairo_line_to(cr, x + w, y + cut); cairo_line_to(cr, x + w, y + h - cut)
  cairo_line_to(cr, x + w - cut, y + h); cairo_line_to(cr, x + cut, y + h)
  cairo_line_to(cr, x, y + h - cut); cairo_line_to(cr, x, y + cut); cairo_close_path(cr)
  rgba(cr, 0x02090D, 0.82); cairo_fill_preserve(cr)
  cairo_set_line_width(cr, 1); rgba(cr, CYAN, 0.45); cairo_stroke(cr)
  -- bright corner brackets
  cairo_set_line_width(cr, 2.5); rgba(cr, CYAN, 0.95)
  for _, p in ipairs({ { x, y + cut + 22, x, y + cut, x + cut, y, x + cut + 22, y },
                       { x + w - cut - 22, y, x + w - cut, y, x + w, y + cut, x + w, y + cut + 22 },
                       { x, y + h - cut - 22, x, y + h - cut, x + cut, y + h, x + cut + 22, y + h },
                       { x + w - cut - 22, y + h, x + w - cut, y + h, x + w, y + h - cut, x + w, y + h - cut - 22 } }) do
    cairo_move_to(cr, p[1], p[2])
    for i = 3, #p, 2 do cairo_line_to(cr, p[i], p[i + 1]) end
    cairo_stroke(cr)
  end
end

-- ── arc reactor dial ────────────────────────────────────────────────────
local function reactor(cr, cx, cy, rs, ctx, accent, t)
  -- rotating outer tick ring
  local rot = t * math.rad(8)
  cairo_set_line_width(cr, 1); rgba(cr, CYAN, 0.30)
  cairo_new_sub_path(cr); cairo_arc(cr, cx, cy, 112, 0, TAU); cairo_stroke(cr)
  for i = 0, 71 do
    local a = rot + i * TAU / 72
    local len = (i % 6 == 0) and 9 or 3
    cairo_move_to(cr, cx + math.cos(a) * 112, cy + math.sin(a) * 112)
    cairo_line_to(cr, cx + math.cos(a) * (112 - len), cy + math.sin(a) * (112 - len))
  end
  rgba(cr, CYAN, 0.55); cairo_stroke(cr)

  -- counter-rotating bracket arcs
  cairo_set_line_width(cr, 2.5)
  for k = 0, 2 do
    local a = -t * math.rad(14) + k * TAU / 3
    cairo_new_sub_path(cr)
    rgba(cr, accent, 0.85); cairo_arc(cr, cx, cy, 120, a, a + math.rad(38)); cairo_stroke(cr)
  end

  -- gauges: rate-limit rings, then context ring
  local START, SWEEP = math.rad(135), math.rad(270)
  local r = 96
  for i = 1, math.min(#rs, 2) do
    seg_arc(cr, cx, cy, r, 9, START, SWEEP, 45, rs[i].pct, level(rs[i].pct))
    text(cr, cx, cy + r + 4, rs[i].label, 9, ICE, 0.8, 'c', true)
    r = r - 16
  end
  if #rs == 0 then
    seg_arc(cr, cx, cy, r, 9, START, SWEEP, 45, nil, DIM)
    r = r - 16
  end
  seg_arc(cr, cx, cy, r, 5, START, SWEEP, 60, ctx, CYAN)
  text(cr, cx, cy + r + 4, 'CTX', 8, ICE, 0.7, 'c', true)

  -- inner spinning dashes
  cairo_set_line_width(cr, 1.5)
  for k = 0, 5 do
    local a = t * math.rad(30) + k * TAU / 6
    cairo_new_sub_path(cr)
    rgba(cr, CYAN, 0.6); cairo_arc(cr, cx, cy, r - 12, a, a + math.rad(35)); cairo_stroke(cr)
  end

  -- pulsing core
  local pulse = 0.5 + 0.5 * math.sin(t * 2.2)
  local pat = cairo_pattern_create_radial(cx, cy, 0, cx, cy, r - 16)
  cairo_pattern_add_color_stop_rgba(pat, 0, 0.75, 0.97, 1, 0.35 + 0.2 * pulse)
  cairo_pattern_add_color_stop_rgba(pat, 0.6, 0, 0.9, 1, 0.12)
  cairo_pattern_add_color_stop_rgba(pat, 1, 0, 0.9, 1, 0)
  cairo_set_source(cr, pat); cairo_new_sub_path(cr); cairo_arc(cr, cx, cy, r - 16, 0, TAU); cairo_fill(cr)
  cairo_pattern_destroy(pat)
  cairo_set_line_width(cr, 1); rgba(cr, CYAN, 0.5 + 0.3 * pulse)
  cairo_new_sub_path(cr); cairo_arc(cr, cx, cy, r - 18, 0, TAU); cairo_stroke(cr)

  -- headline number: the tightest limit
  local top
  for _, rate in ipairs(rs) do
    if rate.pct and (not top or rate.pct > top.pct) then top = rate end
  end
  if top then
    text(cr, cx, cy + 8, string.format('%d%%', math.floor(top.pct + 0.5)), 26, level(top.pct), 1, 'c', true)
    text(cr, cx, cy + 24, top.label .. ' USED', 9, ICE, 0.75, 'c')
  else
    text(cr, cx, cy + 6, '--', 26, DIM, 1, 'c', true)
    text(cr, cx, cy + 22, 'NO SIGNAL', 9, DIM, 0.9, 'c')
  end
end

-- ── readout column ──────────────────────────────────────────────────────
local function readout(cr, x, y, w, prov, name, accent, rs)
  text(cr, x, y, name, 17, accent, 1, nil, true)
  text(cr, x + w, y, (data[prov .. '.live.model'] or 'MODEL UNKNOWN'):upper(), 10, ICE, 0.7, 'r')
  cairo_set_line_width(cr, 1); rgba(cr, accent, 0.6)
  cairo_move_to(cr, x, y + 8); cairo_line_to(cr, x + w * 0.35, y + 8)
  cairo_line_to(cr, x + w * 0.35 + 6, y + 12); cairo_line_to(cr, x + w, y + 12); cairo_stroke(cr)
  y = y + 34

  local function row(label, detail, pct)
    text(cr, x, y, label, 11, ICE, 0.85, nil, true)
    if detail then text(cr, x + 92, y, detail, 10, ICE, 0.55) end
    text(cr, x + w, y, pct and string.format('%d%%', math.floor(pct + 0.5)) or '--', 13, level(pct), 1, 'r', true)
    hbar(cr, x, y + 6, w, pct, level(pct))
    y = y + 31
  end

  if #rs == 0 then
    text(cr, x, y, 'LIMITS', 11, ICE, 0.85, nil, true)
    text(cr, x + 92, y, 'awaiting provider telemetry', 10, DIM, 0.9)
    y = y + 31
  end
  for i = 1, math.min(#rs, 2) do
    row(rs[i].label .. ' LIMIT', rs[i].resets and ('resets ' .. rs[i].resets) or nil, rs[i].pct)
  end
  local ctx = num(prov .. '.live.context_used_percent')
  row('CONTEXT', compact(data[prov .. '.live.context_tokens']) .. ' / ' ..
      compact(data[prov .. '.live.context_window']), ctx)

  y = y + 2
  text(cr, x, y, 'TOKENS', 10, DIM, 1, nil, true)
  text(cr, x + 62, y, string.format('5H %s   7D %s', compact(data[prov .. '.used_5h']),
    compact(data[prov .. '.used_7d'])), 11, ICE, 0.9)
  text(cr, x, y + 17, 'TODAY', 10, DIM, 1, nil, true)
  text(cr, x + 62, y + 17, string.format('%s   REQ %s / %s', compact(data[prov .. '.tokens_today']),
    data[prov .. '.requests_5h'] or '--', data[prov .. '.requests_7d'] or '--'), 11, ICE, 0.9)
end

-- ── conky entry point ───────────────────────────────────────────────────
function conky_jarvis()
  if conky_window == nil then return end
  local now = os.time()
  if now - last_fetch >= FETCH_EVERY then fetch(); last_fetch = now end
  if now - last_read >= READ_EVERY then read_cache(); last_read = now end

  local W, H = conky_window.width, conky_window.height
  local cs = cairo_xlib_surface_create(conky_window.display, conky_window.drawable,
    conky_window.visual, W, H)
  local cr = cairo_create(cs)
  local t = (tonumber(conky_parse('${updates}')) or 0) * 0.5   -- update_interval

  panel(cr, 4, 4, W - 8, H - 8, 18)

  -- scan line sweeping down the panel
  local sy = 30 + (t * 45) % (H - 50)
  local scan = cairo_pattern_create_linear(0, sy - 18, 0, sy)
  cairo_pattern_add_color_stop_rgba(scan, 0, 0, 0.9, 1, 0)
  cairo_pattern_add_color_stop_rgba(scan, 1, 0, 0.9, 1, 0.07)
  cairo_set_source(cr, scan); cairo_rectangle(cr, 10, sy - 18, W - 20, 18); cairo_fill(cr)
  cairo_pattern_destroy(scan)

  -- header
  text(cr, 28, 42, 'J . A . R . V . I . S', 22, CYAN, 1, nil, true)
  text(cr, 28, 60, 'AI USAGE TELEMETRY  //  CLAUDE + CODEX', 10, ICE, 0.6)
  text(cr, W - 28, 42, os.date('%H:%M:%S'), 20, ICE, 1, 'r', true)
  text(cr, W - 28, 60, os.date('%a %d %b'):upper(), 10, ICE, 0.6, 'r')
  cairo_set_line_width(cr, 1); rgba(cr, CYAN, 0.35)
  cairo_move_to(cr, 24, 72); cairo_line_to(cr, W - 24, 72); cairo_stroke(cr)
  rgba(cr, CYAN, 0.9); cairo_rectangle(cr, 24, 70, 60, 3); cairo_fill(cr)

  if not next(data) then
    text(cr, W / 2, H / 2, 'INITIALIZING SYSTEMS...', 14, CYAN, 0.5 + 0.5 * math.sin(t * 4), 'c', true)
  else
    local cx, rx = 152, 300
    local rw = W - rx - 30
    local claude_rs, codex_rs = rates('claude'), rates('codex')
    reactor(cr, cx, 215, claude_rs, num('claude.live.context_used_percent'), CLAUDE, t)
    readout(cr, rx, 128, rw, 'claude', 'CLAUDE CODE', CLAUDE, claude_rs)
    reactor(cr, cx, 490, codex_rs, num('codex.live.context_used_percent'), CYAN, t + 7)
    readout(cr, rx, 403, rw, 'codex', 'CODEX', CYAN, codex_rs)
  end

  -- footer
  rgba(cr, CYAN, 0.35); cairo_set_line_width(cr, 1)
  cairo_move_to(cr, 24, H - 42); cairo_line_to(cr, W - 24, H - 42); cairo_stroke(cr)
  rgba(cr, CYAN, 0.4 + 0.6 * math.abs(math.sin(t * 3)))
  cairo_new_sub_path(cr); cairo_arc(cr, 30, H - 25, 3, 0, TAU); cairo_fill(cr)
  text(cr, 40, H - 21, 'SYNC ' .. (data.updated or '--:--') .. '  ·  REFRESH 60s  ·  LOCAL LOGS + PROVIDER TELEMETRY',
    10, ICE, 0.55)

  cairo_destroy(cr)
  cairo_surface_destroy(cs)
end
