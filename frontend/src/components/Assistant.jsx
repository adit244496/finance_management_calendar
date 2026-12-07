import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  Bot, ChevronLeft, CircleHelp, Download, Eye, FileSpreadsheet, FileText, Lock, Maximize2, Minimize2, Search,
  Send, Sparkles, Trash2, WifiOff, X,
} from 'lucide-react'
import { api, apiDownload } from '../lib/api'
import { useApp } from '../lib/context'
import { addDaysISO, todayISO } from '../lib/format'
import { setHelp } from '../lib/help'
import { pageHelpText, searchHelp } from '../lib/helpText'
import { helpFor } from '../lib/pageHelp'

/**
 * The assistant at the bottom-right corner of every page.
 *  Offline – help for this page, help search and the report builder (works without any AI service).
 *  Online AI – questions in your own words, answered by Claude or Gemini when an administrator has set it up.
 * Downloads follow the user's rights and assigned projects (checked again on the server).
 * The chat is kept only in this browser tab's memory – it is gone after a refresh or sign-out.
 */
export default function Assistant() {
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState('offline')
  const [wide, setWide] = useState(false)
  const [chat, setChat] = useState([])
  const [cat, setCat] = useState(null)
  const [catErr, setCatErr] = useState('')
  const loadCat = () => api('/assistant/catalog').then((d) => { setCat(d); setCatErr('') }).catch((e) => setCatErr(e.message))
  useEffect(() => { if (open && !cat) loadCat() }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    if (open) window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  return (
    <>
      {!open && (
        <button type="button" className="asst-fab no-print" onClick={() => setOpen(true)} aria-label="Open the assistant" title="Assistant – help and custom reports">
          <Sparkles size={22} aria-hidden />
        </button>
      )}
      {open && (
        <section className={`asst-panel no-print ${wide ? 'is-wide' : ''}`} role="dialog" aria-label="Assistant">
          <header className="asst-head">
            <span className="asst-logo"><Sparkles size={17} aria-hidden /></span>
            <strong>Assistant</strong>
            <div className="asst-tabs" role="tablist">
              <button type="button" role="tab" aria-selected={tab === 'offline'} className={tab === 'offline' ? 'active' : ''} onClick={() => setTab('offline')}>
                <WifiOff size={14} aria-hidden /> Offline
              </button>
              <button type="button" role="tab" aria-selected={tab === 'online'} className={tab === 'online' ? 'active' : ''} onClick={() => setTab('online')}>
                <Bot size={14} aria-hidden /> Online AI
              </button>
            </div>
            <button type="button" className="icon-btn asst-wide" onClick={() => setWide((w) => !w)} aria-label={wide ? 'Smaller' : 'Larger'} title={wide ? 'Smaller' : 'Larger'}>
              {wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
            </button>
            <button type="button" className="icon-btn" onClick={() => setOpen(false)} aria-label="Close the assistant" title="Close"><X size={17} /></button>
          </header>
          <div className="asst-body">
            {catErr && <div className="asst-error">{catErr} <button type="button" className="btn btn-sm" onClick={loadCat}>Try again</button></div>}
            {tab === 'offline'
              ? <Offline cat={cat} onWide={setWide} />
              : <Online cat={cat} chat={chat} setChat={setChat} reload={loadCat} />}
          </div>
        </section>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ offline */
function Offline({ cat, onWide }) {
  const [view, setView] = useState('page')
  const go = (v) => { setView(v); onWide(v === 'report') }
  if (view === 'search') return <HelpSearch onBack={() => go('page')} />
  if (view === 'report') return <ReportBuilder cat={cat} onBack={() => go('page')} />
  return <PageHelp onSearch={() => go('search')} onReport={() => go('report')} />
}

function PageHelp({ onSearch, onReport }) {
  const loc = useLocation()
  const h = helpFor(loc.pathname, loc.search)
  return (
    <div className="asst-stack">
      <div className="asst-cards">
        <button type="button" className="asst-card" onClick={onReport}><FileSpreadsheet size={18} aria-hidden /><span><b>Build a report</b><em>Excel or PDF of the projects and sections you choose</em></span></button>
        <button type="button" className="asst-card" onClick={onSearch}><Search size={18} aria-hidden /><span><b>Search help</b><em>Find how to do something anywhere in the app</em></span></button>
      </div>
      <div className="asst-section">
        <div className="asst-sec-title"><CircleHelp size={15} aria-hidden /> How to use: {h.title}</div>
        <ol className="asst-steps">{h.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        {h.more?.length > 0 && (
          <details className="asst-more"><summary>Good to know</summary><ul>{h.more.map((s, i) => <li key={i}>{s}</li>)}</ul></details>
        )}
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => { window.scrollTo({ top: 0, behavior: 'smooth' }); setHelp(true) }}>Show the help on the page</button>
      </div>
    </div>
  )
}

function HelpSearch({ onBack }) {
  const [q, setQ] = useState('')
  const hits = useMemo(() => searchHelp(q), [q])
  const nav = useNavigate()
  return (
    <div className="asst-stack">
      <BackBar title="Search help" onBack={onBack} />
      <label className="asst-search"><Search size={15} aria-hidden />
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. save footfall, back-date, upload sheet" aria-label="Search help" />
      </label>
      {q && !hits.length && <p className="muted small">Nothing found. Try other words, or ask the Online AI.</p>}
      <ul className="asst-hits">
        {hits.map((h, i) => (
          <li key={i}>
            <div className="asst-hit-page">{h.page}</div>
            <div>{h.text}</div>
            {h.path && <button type="button" className="btn btn-sm btn-ghost" onClick={() => nav(h.path)}>Open {h.page} →</button>}
          </li>
        ))}
      </ul>
    </div>
  )
}

function BackBar({ title, onBack }) {
  return (
    <div className="asst-back">
      <button type="button" className="icon-btn" onClick={onBack} aria-label="Back"><ChevronLeft size={17} /></button>
      <strong>{title}</strong>
    </div>
  )
}

/* ------------------------------------------------------------------ report builder */
const fyStart = (iso) => { const [y, m] = iso.split('-').map(Number); return `${m >= 4 ? y : y - 1}-04-01` }
function presets() {
  const t = todayISO()
  const first = `${t.slice(0, 7)}-01`
  const lastMonthEnd = addDaysISO(first, -1)
  const fy = fyStart(t)
  const prevFy = `${Number(fy.slice(0, 4)) - 1}-04-01`
  return [
    ['yesterday', 'Yesterday', addDaysISO(t, -1), addDaysISO(t, -1)],
    ['7d', 'Last 7 days', addDaysISO(t, -7), addDaysISO(t, -1)],
    ['month', 'This month', first, t],
    ['lastmonth', 'Last month', `${lastMonthEnd.slice(0, 7)}-01`, lastMonthEnd],
    ['fy', 'This financial year', fy, t],
    ['lastfy', 'Last financial year', prevFy, addDaysISO(fy, -1)],
  ]
}

function sectionDraft(s) {
  return { on: false, time: s.default.time, by: s.default.by, columns: s.default.time === 'list' ? s.list_default : s.default.columns, only_issues: false }
}

function ReportBuilder({ cat, onBack }) {
  const { notify } = useApp()
  const P = useMemo(presets, [])
  const [title, setTitle] = useState('')
  const [range, setRange] = useState('lastmonth')
  const [from, setFrom] = useState(P[3][2])
  const [to, setTo] = useState(P[3][3])
  const [mallIds, setMallIds] = useState(null)
  const [secs, setSecs] = useState({})
  const [format, setFormat] = useState('xlsx')
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => {
    if (!cat) return
    setMallIds((m) => m || cat.projects.map((p) => p.id))
    setSecs((cur) => (Object.keys(cur).length ? cur : Object.fromEntries(cat.sections.map((s, i) => [s.key, { ...sectionDraft(s), on: i === 0 }]))))
  }, [cat])
  if (!cat || !mallIds) return <div className="asst-stack"><BackBar title="Build a report" onBack={onBack} /><p className="muted">Loading…</p></div>
  if (!cat.sections.length) return <div className="asst-stack"><BackBar title="Build a report" onBack={onBack} /><p className="muted">Your role does not include any report sections.</p></div>

  const pick = (key) => { setRange(key); const p = P.find((x) => x[0] === key); if (p) { setFrom(p[2]); setTo(p[3]) } setPreview(null) }
  const setSec = (key, patch) => { setSecs((s) => ({ ...s, [key]: { ...s[key], ...patch } })); setPreview(null) }
  const toggleIn = (list, v) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v])
  const chosen = cat.sections.filter((s) => secs[s.key]?.on)
  const spec = () => ({
    title: title.trim() || 'Custom report', from, to, mall_ids: mallIds, format,
    sections: chosen.map((s) => ({ key: s.key, ...secs[s.key] })),
  })
  const check = () => {
    if (!chosen.length) return 'Tick at least one section'
    if (!mallIds.length) return 'Tick at least one project'
    if (!from || !to || to < from) return 'Choose the dates (From before To)'
    return ''
  }
  const runPreview = async () => {
    const c = check(); setErr(c); if (c) return
    setBusy('preview')
    try { setPreview((await api('/assistant/preview', { method: 'POST', body: { spec: spec() } })).tables) } catch (e) { setErr(e.message) } finally { setBusy('') }
  }
  const download = async () => {
    const c = check(); setErr(c); if (c) return
    setBusy('download')
    const sp = spec()
    try {
      await apiDownload('/assistant/report', { spec: JSON.stringify(sp) }, `${sp.title.replace(/[^\w-]+/g, '_')}_${from}${from === to ? '' : `_${to}`}.${format}`)
      notify('Report downloaded')
    } catch (e) { setErr(e.message) } finally { setBusy('') }
  }

  return (
    <div className="asst-stack asst-builder">
      <BackBar title="Build a report" onBack={onBack} />
      <label className="asst-field"><span>Title</span><input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Custom report" maxLength={120} /></label>

      <div className="asst-field"><span>Dates</span>
        <div className="asst-chips">
          {P.map(([k, l]) => <button type="button" key={k} className={range === k ? 'active' : ''} onClick={() => pick(k)}>{l}</button>)}
          <button type="button" className={range === 'custom' ? 'active' : ''} onClick={() => setRange('custom')}>From – To</button>
        </div>
        {range === 'custom' && (
          <div className="asst-dates">
            <input type="date" value={from} max={to} onChange={(e) => { setFrom(e.target.value); setPreview(null) }} aria-label="From" />
            <span>to</span>
            <input type="date" value={to} min={from} onChange={(e) => { setTo(e.target.value); setPreview(null) }} aria-label="To" />
          </div>
        )}
        <em className="muted small">Up to one year. Legal compliance always shows today's status.</em>
      </div>

      <div className="asst-field"><span>Projects <button type="button" className="link-btn" onClick={() => { setMallIds(mallIds.length === cat.projects.length ? [] : cat.projects.map((p) => p.id)); setPreview(null) }}>{mallIds.length === cat.projects.length ? 'None' : 'All'}</button></span>
        <div className="asst-checks">
          {cat.projects.map((p) => (
            <label key={p.id} className="check" title={p.name}><input type="checkbox" checked={mallIds.includes(p.id)} onChange={() => { setMallIds(toggleIn(mallIds, p.id)); setPreview(null) }} /> {p.code} <span className="muted small">{p.name}</span></label>
          ))}
        </div>
      </div>

      <div className="asst-field"><span>Sections</span>
        {cat.sections.map((s) => {
          const d = secs[s.key] || sectionDraft(s)
          const list = d.time === 'list'
          const opts = list ? s.fields : s.measures
          const notHere = mallIds.filter((id) => !s.projects.includes(id)).length
          return (
            <div key={s.key} className={`asst-sec ${d.on ? 'on' : ''}`}>
              <label className="check asst-sec-head"><input type="checkbox" checked={d.on} onChange={(e) => setSec(s.key, { on: e.target.checked })} /> <b>{s.title}</b></label>
              {d.on && (
                <div className="asst-sec-body">
                  {notHere > 0 && <div className="muted small">{notHere} of the ticked projects are left out here ({s.key === 'footfall' ? 'footfall & parking is not kept there' : 'no access'}).</div>}
                  <div className="asst-row"><span>Rows</span>
                    <select value={d.time} onChange={(e) => {
                      const t = e.target.value
                      const toList = t === 'list'
                      setSec(s.key, { time: t, ...(toList !== list ? { columns: toList ? s.list_default : s.group_default, by: toList ? [] : s.default.by } : {}) })
                    }}>
                      {s.time.map((t) => <option key={t.key} value={t.key}>{t.key === 'list' ? 'Each record (list)' : t.key === 'all' ? 'Totals for the whole period' : `Per ${t.label.toLowerCase()}`}</option>)}
                    </select>
                  </div>
                  {!list && s.by.length > 0 && (
                    <div className="asst-row"><span>Split by</span>
                      <div className="asst-chips">{s.by.map((b) => <button type="button" key={b.key} className={d.by.includes(b.key) ? 'active' : ''} onClick={() => setSec(s.key, { by: toggleIn(d.by, b.key) })}>{b.label}</button>)}</div>
                    </div>
                  )}
                  {s.key === 'equipment' && list && (
                    <label className="check"><input type="checkbox" checked={d.only_issues} onChange={(e) => setSec(s.key, { only_issues: e.target.checked })} /> Only equipment not serviceable</label>
                  )}
                  <div className="asst-row"><span>Columns</span>
                    <div className="asst-chips">{opts.map((o) => <button type="button" key={o.key} className={d.columns.includes(o.key) ? 'active' : ''} onClick={() => setSec(s.key, { columns: toggleIn(d.columns, o.key) })}>{o.label}</button>)}</div>
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>

      <div className="asst-field"><span>File</span>
        <div className="asst-chips">
          <button type="button" className={format === 'xlsx' ? 'active' : ''} onClick={() => setFormat('xlsx')}><FileSpreadsheet size={14} aria-hidden /> Excel</button>
          <button type="button" className={format === 'pdf' ? 'active' : ''} onClick={() => setFormat('pdf')}><FileText size={14} aria-hidden /> PDF</button>
        </div>
      </div>
      {err && <div className="asst-error">{err}</div>}
      <div className="asst-actions">
        <button type="button" className="btn" onClick={runPreview} disabled={!!busy}><Eye size={15} /> {busy === 'preview' ? 'Checking…' : 'Preview'}</button>
        <button type="button" className="btn btn-primary" onClick={download} disabled={!!busy}><Download size={15} /> {busy === 'download' ? 'Preparing…' : `Download ${format === 'xlsx' ? 'Excel' : 'PDF'}`}</button>
      </div>
      {preview && (
        <div className="asst-preview">
          {preview.map((t, i) => (
            <div key={i}>
              <div className="asst-sec-title">{t.title} <span className="muted small">· {t.settings} · {t.count} row{t.count === 1 ? '' : 's'}</span></div>
              {t.notes.map((n, j) => <div key={j} className="muted small">{n}</div>)}
              {t.rows.length > 0 && (
                <div className="table-scroll"><table className="table table-compact">
                  <thead><tr>{t.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                  <tbody>{t.rows.map((r, k) => <tr key={k}>{r.map((v, m) => <td key={m}>{v === null || v === undefined ? '' : typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v)}</td>)}</tr>)}</tbody>
                </table></div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ online AI */
const SUGGEST = ['How do I use this page?', 'Footfall of all projects last month by project', 'PDF of manpower attendance this month by project', 'Which equipment is not serviceable this week?']

/** Minimal, safe rendering of the AI's text: paragraphs, "- " bullets, **bold**. */
function AiText({ text }) {
  const blocks = []
  let list = null
  text.split('\n').forEach((line) => {
    const t = line.trim()
    const bullet = /^([-*•]|\d+[.)])\s+/.test(t)
    if (bullet) {
      if (!list) { list = []; blocks.push({ list }) }
      list.push(t.replace(/^([-*•]|\d+[.)])\s+/, ''))
    } else {
      list = null
      if (t) blocks.push({ p: t })
    }
  })
  const bold = (s) => s.split(/(\*\*[^*]+\*\*)/g).map((x, i) => (x.startsWith('**') && x.endsWith('**') ? <b key={i}>{x.slice(2, -2)}</b> : x))
  return blocks.map((b, i) => (b.list ? <ul key={i}>{b.list.map((x, j) => <li key={j}>{bold(x)}</li>)}</ul> : <p key={i}>{bold(b.p)}</p>))
}

function Online({ cat, chat, setChat, reload }) {
  const { has, notify } = useApp()
  const loc = useLocation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const endRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [chat, busy])
  const ai = cat?.ai
  if (!cat) return <p className="muted">Loading…</p>
  if (!ai?.online) {
    return (
      <div className="asst-stack">
        <div className="asst-off">
          <Bot size={26} aria-hidden />
          <b>The online AI is not switched on</b>
          <p>An administrator can connect Claude or Gemini in Administration → AI assistant. Until then, use the Offline tab – page help, help search and the report builder work without it.</p>
          {has('ai.manage') && <Link className="btn btn-sm" to="/admin/ai-assistant">Set up the online AI →</Link>}
        </div>
      </div>
    )
  }
  const send = async (q) => {
    const question = (q ?? text).trim()
    if (!question || busy) return
    const next = [...chat, { role: 'user', text: question }]
    setChat(next)
    setText('')
    setBusy(true)
    try {
      const help = pageHelpText(loc.pathname, loc.search)
      const r = await api('/assistant/ai/chat', { method: 'POST', body: {
        messages: next.map(({ role, text: t }) => ({ role, text: t })),
        page: { path: loc.pathname, title: help.title, help: help.text },
      } })
      setChat([...next, { role: 'assistant', text: r.reply || '(no answer)', downloads: r.downloads || [] }])
      reload()
    } catch (e) {
      setChat([...next, { role: 'assistant', text: e.message, error: true }])
    } finally {
      setBusy(false)
    }
  }
  const get = async (spec) => {
    try {
      await apiDownload('/assistant/report', { spec: JSON.stringify(spec) }, `${(spec.title || 'Report').replace(/[^\w-]+/g, '_')}_${spec.from}${spec.from === spec.to ? '' : `_${spec.to}`}.${spec.format}`)
    } catch (e) { notify(e.message, 'error') }
  }
  return (
    <div className="asst-chat">
      <div className="asst-privacy"><Lock size={13} aria-hidden />
        <span>{ai.provider_label}. Project names, the company name, e-mails and phone numbers are hidden from the AI{ai.allow_figures ? '; it reads figures only of your projects' : '; it cannot read figures'}. Not saved – cleared on refresh. {ai.left} question{ai.left === 1 ? '' : 's'} left today.</span>
      </div>
      <div className="asst-msgs">
        {!chat.length && (
          <div className="asst-suggest">
            <p className="muted small">Ask in your own words, for example:</p>
            {SUGGEST.map((s) => <button type="button" key={s} onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        {chat.map((m, i) => (
          <div key={i} className={`asst-msg ${m.role} ${m.error ? 'is-error' : ''}`}>
            {m.role === 'assistant' ? <AiText text={m.text} /> : m.text}
            {m.downloads?.map((d, j) => (
              <button type="button" key={j} className="btn btn-sm btn-primary asst-dl" onClick={() => get(d)}>
                {d.format === 'pdf' ? <FileText size={14} /> : <FileSpreadsheet size={14} />} Download {d.format === 'pdf' ? 'PDF' : 'Excel'} – {d.title}
              </button>
            ))}
          </div>
        ))}
        {busy && <div className="asst-msg assistant asst-typing"><span /><span /><span /></div>}
        <div ref={endRef} />
      </div>
      <form className="asst-input" onSubmit={(e) => { e.preventDefault(); send() }}>
        <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} maxLength={1500} placeholder="Ask a question or request a report…"
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }} aria-label="Your question" disabled={!ai.left} />
        <div className="asst-input-row">
          {chat.length > 0 && <button type="button" className="btn btn-sm btn-ghost" onClick={() => setChat([])}><Trash2 size={14} /> Clear</button>}
          <button className="btn btn-primary btn-sm" disabled={busy || !text.trim() || !ai.left}><Send size={14} /> Send</button>
        </div>
      </form>
    </div>
  )
}
