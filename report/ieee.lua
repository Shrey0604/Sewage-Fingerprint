-- Pandoc Lua filter for the IEEEtran (two-column) build of report.md.
--   * tables  -> booktabs `table` (one column) or `table*` (inside a ::: wide div), widths from content
--   * the audit table (inside ::: auditlong) -> one-column `longtable`, so it can run over several pages
--   * figures -> full-width `figure*`, so the 300 dpi figures stay readable
--   * the ::: {#appendix} div is moved after the references (template variable `appendix`), one column
-- Image paths in report.md are relative to report/; the LaTeX build runs in report/_build/.

-- Fragment writer options: no template (PANDOC_WRITER_OPTIONS carries the standalone template),
-- but keep the natbib citation method so [@key] becomes \citep{key}.
local FRAG = pandoc.WriterOptions({ cite_method = PANDOC_WRITER_OPTIONS.cite_method })

local function to_latex(blocks)
  local s = pandoc.write(pandoc.Pandoc(blocks), 'latex', FRAG)
  s = s:gsub('%s+$', '')
  s = s:gsub('\n\n+', ' \\newline ')
  s = s:gsub('\n', ' ')
  return s
end

local function rows_of(tbl)
  local rows = {}
  for _, r in ipairs(tbl.head.rows) do rows[#rows + 1] = { head = true, cells = r.cells } end
  for _, body in ipairs(tbl.bodies) do
    for _, r in ipairs(body.body) do rows[#rows + 1] = { head = false, cells = r.cells } end
  end
  return rows
end

-- Column spec with p{} widths proportional to sqrt(longest cell), summing to the available width.
local function colspec(tbl, rows, avail)
  local n = #tbl.colspecs
  local maxlen, w, total = {}, {}, 0
  for j = 1, n do maxlen[j] = 3 end
  for _, r in ipairs(rows) do
    for j, c in ipairs(r.cells) do
      local l = #pandoc.utils.stringify(c.contents)
      if r.head then l = math.min(l, 14) end
      if l > maxlen[j] then maxlen[j] = l end
    end
  end
  for j = 1, n do w[j] = math.sqrt(math.min(maxlen[j], 140)); total = total + w[j] end
  local parts = {}
  for j = 1, n do
    local frac = w[j] / total
    local kind = (tbl.colspecs[j][1] == 'AlignRight') and 'R' or 'L'
    parts[#parts + 1] = string.format('%s{\\dimexpr %.4f%s-2\\tabcolsep\\relax}', kind, frac, avail)
  end
  return table.concat(parts, '')
end

local function row_tex(r)
  local cells = {}
  for _, c in ipairs(r.cells) do
    local t = to_latex(c.contents)
    if r.head then t = '\\textbf{' .. t .. '}' end
    cells[#cells + 1] = t
  end
  return table.concat(cells, ' & ') .. ' \\\\'
end

local function float_table(tbl, wide)
  local rows = rows_of(tbl)
  local env = wide and 'table*' or 'table'
  local avail = wide and '\\textwidth' or '\\columnwidth'
  local out = { '\\begin{' .. env .. '}[!t]', '\\centering' }
  local cap = to_latex(tbl.caption.long)
  if cap ~= '' then out[#out + 1] = '\\caption{' .. cap .. '}' end
  if tbl.identifier ~= '' then out[#out + 1] = '\\label{' .. tbl.identifier .. '}' end
  out[#out + 1] = '\\footnotesize'
  out[#out + 1] = '\\begin{tabular}{' .. colspec(tbl, rows, avail) .. '}'
  out[#out + 1] = '\\toprule'
  for i, r in ipairs(rows) do
    out[#out + 1] = row_tex(r)
    if r.head and (rows[i + 1] == nil or not rows[i + 1].head) then out[#out + 1] = '\\midrule' end
  end
  out[#out + 1] = '\\bottomrule'
  out[#out + 1] = '\\end{tabular}'
  out[#out + 1] = '\\end{' .. env .. '}'
  return pandoc.RawBlock('latex', table.concat(out, '\n'))
end

local function long_table(tbl)
  local rows = rows_of(tbl)
  local head = {}
  for _, r in ipairs(rows) do if r.head then head[#head + 1] = row_tex(r) end end
  -- Fixed widths for the audit table (#, quantity, reported, recomputed, source, match); one line per row.
  local spec = colspec(tbl, rows, '\\textwidth')
  if #tbl.colspecs == 6 then
    local fr, kinds, parts = { 0.035, 0.36, 0.13, 0.13, 0.295, 0.05 }, { 'R', 'L', 'L', 'L', 'L', 'L' }, {}
    for j = 1, 6 do
      parts[j] = string.format('%s{\\dimexpr %.3f\\textwidth-2\\tabcolsep\\relax}', kinds[j], fr[j])
    end
    spec = table.concat(parts, '')
  end
  local out = { '{\\tiny', '\\setlength{\\tabcolsep}{2.5pt}', '\\renewcommand{\\arraystretch}{0.84}',
                '\\begin{longtable}{' .. spec .. '}' }
  local cap = to_latex(tbl.caption.long)
  if cap ~= '' then out[#out + 1] = '\\caption{' .. cap .. '}\\\\' end
  out[#out + 1] = '\\toprule'
  for _, h in ipairs(head) do out[#out + 1] = h end
  out[#out + 1] = '\\midrule\\endfirsthead'
  out[#out + 1] = '\\toprule'
  for _, h in ipairs(head) do out[#out + 1] = h end
  out[#out + 1] = '\\midrule\\endhead'
  out[#out + 1] = '\\bottomrule\\endfoot'
  for _, r in ipairs(rows) do if not r.head then out[#out + 1] = row_tex(r) end end
  out[#out + 1] = '\\end{longtable}}'
  return pandoc.RawBlock('latex', table.concat(out, '\n'))
end

-- Pass 1: tables inside marked divs (must run before the generic Table rule).
local pass1 = {
  Div = function(div)
    local long, wide = div.classes:includes('auditlong'), div.classes:includes('wide')
    if not (long or wide) then return nil end
    local out = {}
    for _, b in ipairs(div.content) do
      if b.t == 'Table' then
        out[#out + 1] = long and long_table(b) or float_table(b, true)
      else
        out[#out + 1] = b
      end
    end
    return out
  end,
}

-- Pass 2: remaining tables and all figures.
local pass2 = {
  Table = function(tbl) return float_table(tbl, false) end,
  Figure = function(fig)
    local img
    fig:walk({ Image = function(i) img = i end })
    if not img then return nil end
    local frac = 1.0
    local w = img.attributes['width']
    if w and w:match('(%d+)%%') then frac = tonumber(w:match('(%d+)%%')) / 100 end
    local src = img.src:gsub('^%.%./', '../../')
    local tex = string.format('\\begin{figure*}[!t]\n\\centering\n\\includegraphics[width=%.2f\\textwidth]{%s}\n\\caption{%s}%s\n\\end{figure*}',
      frac, src, to_latex(fig.caption.long), fig.identifier ~= '' and ('\\label{' .. fig.identifier .. '}') or '')
    return pandoc.RawBlock('latex', tex)
  end,
}

-- Pass 3: move the appendix after the bibliography.
local pass3 = {
  Pandoc = function(doc)
    local body, app = {}, nil
    for _, b in ipairs(doc.blocks) do
      if b.t == 'Div' and b.identifier == 'appendix' then app = b else body[#body + 1] = b end
    end
    if app then
      local tex = pandoc.write(pandoc.Pandoc(app.content), 'latex', FRAG)
      doc.meta.appendix = pandoc.MetaBlocks({ pandoc.RawBlock('latex', '\\onecolumn\n\\appendices\n' .. tex) })
    end
    doc.blocks = body
    return doc
  end,
}

return { pass1, pass2, pass3 }
