import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Alert, Empty, ErrorBox, NumInput, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { n0 } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const KIND = {
  manpower: { label: 'Manpower posts', qty: 'Planned MP', hint: 'Tick the posts this project uses and enter the planned manpower (MP). Only ticked posts appear on the project\'s manpower form.' },
  equipment: { label: 'Equipment', qty: "Total No's", hint: 'Tick the equipment installed at this project and enter total numbers. Only ticked equipment appears on the project\'s equipment form.' },
}

export default function MallConfig() {
  const { notify } = useApp()
  const [sp, setSp] = useSearchParams()
  const { data: malls } = useFetch('/admin/malls')
  const mallId = Number(sp.get('mall')) || malls?.[0]?.id
  const kind = sp.get('kind') === 'equipment' ? 'equipment' : 'manpower'
  const { data, error, loading, reload } = useFetch(mallId ? `/admin/malls/${mallId}/config/${kind}` : null)
  const [cats, setCats] = useState([])
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [copyFrom, setCopyFrom] = useState('')

  useEffect(() => { if (data) { setCats(data.categories); setDirty(false) } }, [data])

  const nav = (patch) => {
    if (dirty && !window.confirm('Discard unsaved changes?')) return
    setSp({ mall: mallId, kind, ...patch })
  }
  const update = (itemId, patch) => {
    setCats((cs) => cs.map((c) => ({ ...c, items: c.items.map((i) => (i.id === itemId ? { ...i, ...patch } : i)) })))
    setDirty(true)
  }
  const setAll = (catId, assigned) => {
    setCats((cs) => cs.map((c) => (c.id !== catId ? c : { ...c, items: c.items.map((i) => (i.is_active ? { ...i, assigned } : i)) })))
    setDirty(true)
  }
  const totals = useMemo(() => {
    const items = cats.flatMap((c) => c.items).filter((i) => i.assigned)
    return { count: items.length, qty: items.reduce((s, i) => s + n0(i.qty), 0) }
  }, [cats])

  const save = async () => {
    setBusy(true)
    try {
      const items = cats.flatMap((c) => c.items).map((i) => ({ id: i.id, assigned: i.assigned, qty: n0(i.qty) }))
      await api(`/admin/malls/${mallId}/config/${kind}`, { method: 'PUT', body: { items } })
      notify('Configuration saved')
      reload()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const copy = async () => {
    const src = malls.find((m) => m.id === Number(copyFrom))
    if (!src || !window.confirm(`Replace this project's ${KIND[kind].label.toLowerCase()} with the configuration of ${src.name}?`)) return
    try {
      const r = await api(`/admin/malls/${mallId}/copy-config`, { method: 'POST', body: { from_mall_id: src.id, kinds: [kind] } })
      notify(r.message)
      setCopyFrom('')
      reload()
    } catch (e) {
      notify(e.message, 'error')
    }
  }

  if (malls && !malls.length) return <Empty title="Create a project first" />
  return (
    <>
      <PageHeader eyebrow="Masters" title="Project configuration" subtitle="Choose which master items apply to each project">
        {(malls || []).length > 1 ? (
          <select value={mallId || ''} onChange={(e) => nav({ mall: e.target.value })} aria-label="Project">
            {(malls || []).map((m) => <option key={m.id} value={m.id}>{m.name} ({m.code})</option>)}
          </select>
        ) : malls?.length === 1 && <span className="mall-picker is-single"><strong>{malls[0].name} ({malls[0].code})</strong></span>}
      </PageHeader>

      <div className="tabs">
        {Object.entries(KIND).map(([k, v]) => (
          <button key={k} className={`tab ${kind === k ? 'active' : ''}`} onClick={() => kind !== k && nav({ kind: k })}>{v.label}</button>
        ))}
      </div>

      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <>
          <Alert type="info">{KIND[kind].hint}</Alert>
          <div className="toolbar card">
            <span><strong>{totals.count}</strong> selected · total {KIND[kind].qty.toLowerCase()} <strong>{totals.qty}</strong></span>
            <span className="toolbar-right">
              <select value={copyFrom} onChange={(e) => setCopyFrom(e.target.value)} aria-label="Copy from project">
                <option value="">Copy from another project…</option>
                {(malls || []).filter((m) => m.id !== mallId).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
              <button className="btn" disabled={!copyFrom} onClick={copy}>Copy</button>
              <button className="btn btn-primary" disabled={!dirty || busy} onClick={save}>{busy ? 'Saving…' : 'Save configuration'}</button>
            </span>
          </div>
          <div className="master-grid">
            {cats.map((c) => {
              const assigned = c.items.filter((i) => i.assigned).length
              return (
                <section key={c.id} className={`card master-cat ${c.is_active ? '' : 'inactive'}`}>
                  <div className="master-cat-head">
                    <strong className="cat-name">{c.name}</strong>
                    {!c.is_active && <span className="pill small">Inactive</span>}
                    <span className="row-actions">
                      <span className="muted small">{assigned}/{c.items.length}</span>
                      <button className="btn btn-sm btn-ghost" onClick={() => setAll(c.id, true)}>All</button>
                      <button className="btn btn-sm btn-ghost" onClick={() => setAll(c.id, false)}>None</button>
                    </span>
                  </div>
                  <table className="table table-compact">
                    <thead><tr><th></th><th>{kind === 'manpower' ? 'Post' : 'Equipment'}</th><th className="num">{KIND[kind].qty}</th></tr></thead>
                    <tbody>
                      {c.items.map((i) => (
                        <tr key={i.id} className={i.assigned ? 'row-selected' : ''}>
                          <td className="w-check">
                            <input type="checkbox" checked={i.assigned} disabled={!i.is_active && !i.assigned}
                              onChange={(e) => update(i.id, { assigned: e.target.checked })} aria-label={`Assign ${i.name}`} />
                          </td>
                          <td>{i.name} {!i.is_active && <span className="pill small">Inactive</span>}</td>
                          <td className="cell-input w-qty">
                            <NumInput value={i.qty} disabled={!i.assigned} onChange={(v) => update(i.id, { qty: v })} aria-label={`${i.name} ${KIND[kind].qty}`} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}
