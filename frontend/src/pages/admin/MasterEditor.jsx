import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

const TEXT = {
  manpower: { title: 'Manpower master', sub: 'Services and posts used on the Outsourced Manpower form ("Planned" column)', cat: 'Service', item: 'Post' },
  equipment: { title: 'Equipment master', sub: 'Services and equipment used on the Equipment Status form ("Inventory" column)', cat: 'Service', item: 'Equipment' },
}

function InlineEdit({ value, onSave, className = '' }) {
  const [v, setV] = useState(value)
  const [editing, setEditing] = useState(false)
  if (!editing) return <button className={`inline-edit ${className}`} onClick={() => { setV(value); setEditing(true) }} title="Click to rename">{value}</button>
  const commit = () => { setEditing(false); if (v.trim() && v.trim() !== value) onSave(v.trim()) }
  return (
    <input autoFocus className="inline-input" value={v} onChange={(e) => setV(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') setEditing(false) }} />
  )
}

export default function MasterEditor({ kind }) {
  const t = TEXT[kind]
  const base = `/admin/master/${kind}`
  const { notify } = useApp()
  const { data, error, loading, reload } = useFetch(base)
  const [newCat, setNewCat] = useState('')
  const [newItem, setNewItem] = useState({})

  const run = async (fn, msg) => {
    try {
      const r = await fn()
      notify(r?.message || msg)
      reload()
    } catch (e) {
      notify(e.message, 'error')
    }
  }
  const addCat = (e) => {
    e.preventDefault()
    if (!newCat.trim()) return
    const sort_order = ((data?.at(-1)?.sort_order) ?? 0) + 10
    run(() => api(`${base}/categories`, { method: 'POST', body: { name: newCat, sort_order } }), 'Service added')
    setNewCat('')
  }
  const addItem = (cat) => (e) => {
    e.preventDefault()
    const name = (newItem[cat.id] || '').trim()
    if (!name) return
    run(() => api(`${base}/items`, { method: 'POST', body: { category_id: cat.id, name } }), `${t.item} added`)
    setNewItem((s) => ({ ...s, [cat.id]: '' }))
  }
  const putCat = (c, body, msg = 'Saved') => run(() => api(`${base}/categories/${c.id}`, { method: 'PUT', body }), msg)
  const putItem = (i, body, msg = 'Saved') => run(() => api(`${base}/items/${i.id}`, { method: 'PUT', body }), msg)
  const move = (list, idx, dir, path) => {
    const a = list[idx]
    const other = list[idx + dir]
    if (!other) return
    const sa = a.sort_order
    const sb = other.sort_order === sa ? sa + dir : other.sort_order
    run(async () => {
      await api(`${base}/${path}/${a.id}`, { method: 'PUT', body: { sort_order: sb } })
      await api(`${base}/${path}/${other.id}`, { method: 'PUT', body: { sort_order: sa } })
    }, 'Reordered')
  }

  return (
    <>
      <PageHeader eyebrow="Masters" title={t.title} subtitle={t.sub}>
        <Link className="btn" to="/admin/mall-config">Assign to projects →</Link>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <>
          <form className="card inline-form" onSubmit={addCat}>
            <input placeholder={`New ${t.cat.toLowerCase()} name (e.g. Security)`} value={newCat} onChange={(e) => setNewCat(e.target.value)} />
            <button className="btn btn-primary">+ Add {t.cat.toLowerCase()}</button>
          </form>
          <div className="master-grid">
            {data.map((c, ci) => (
              <section key={c.id} className={`card master-cat ${c.is_active ? '' : 'inactive'}`}>
                <div className="master-cat-head">
                  <InlineEdit value={c.name} className="cat-name" onSave={(name) => putCat(c, { name }, 'Renamed')} />
                  <div className="row-actions">
                    <button className="icon-btn" title="Move up" onClick={() => move(data, ci, -1, 'categories')}>↑</button>
                    <button className="icon-btn" title="Move down" onClick={() => move(data, ci, 1, 'categories')}>↓</button>
                    <button className="btn btn-sm btn-ghost" onClick={() => putCat(c, { is_active: !c.is_active }, c.is_active ? 'Deactivated' : 'Activated')}>
                      {c.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                    <button className="btn btn-sm btn-danger-ghost" onClick={() => window.confirm(`Delete "${c.name}" and all its ${t.item.toLowerCase()}s?`) && run(() => api(`${base}/categories/${c.id}`, { method: 'DELETE' }))}>Delete</button>
                  </div>
                </div>
                <ul className="master-items">
                  {c.items.map((i, ii) => (
                    <li key={i.id} className={i.is_active ? '' : 'inactive'}>
                      <InlineEdit value={i.name} onSave={(name) => putItem(i, { name }, 'Renamed')} />
                      {!i.is_active && <span className="pill small">Inactive</span>}
                      <span className="row-actions">
                        <button className="icon-btn" title="Move up" onClick={() => move(c.items, ii, -1, 'items')}>↑</button>
                        <button className="icon-btn" title="Move down" onClick={() => move(c.items, ii, 1, 'items')}>↓</button>
                        <button className="icon-btn" title={i.is_active ? 'Deactivate' : 'Activate'} onClick={() => putItem(i, { is_active: !i.is_active }, i.is_active ? 'Deactivated' : 'Activated')}>{i.is_active ? '⏸' : '▶'}</button>
                        <button className="icon-btn danger" title="Delete" onClick={() => window.confirm(`Delete "${i.name}"?`) && run(() => api(`${base}/items/${i.id}`, { method: 'DELETE' }))}>×</button>
                      </span>
                    </li>
                  ))}
                  {!c.items.length && <li className="muted">No {t.item.toLowerCase()}s yet</li>}
                </ul>
                <form className="inline-form" onSubmit={addItem(c)}>
                  <input placeholder={`Add ${t.item.toLowerCase()}…`} value={newItem[c.id] || ''} onChange={(e) => setNewItem((s) => ({ ...s, [c.id]: e.target.value }))} />
                  <button className="btn btn-sm">Add</button>
                </form>
              </section>
            ))}
          </div>
          <div className="muted small">Items already used in saved reports are deactivated instead of deleted, so history stays intact.</div>
        </>
      )}
    </>
  )
}
