import { useEffect, useMemo, useRef, useState } from 'react'
import Chart from 'chart.js/auto'
import { pageZoom } from '../lib/fitScreen'
import { useTheme } from '../lib/theme'

// Fit to screen (lib/fitScreen.js) zooms the page; Chart.js reads the mouse position on screen but works in
// page px, so hover and tooltips would pick the wrong point. Convert each mouse event once (replays reuse it).
Chart.register({
  id: 'pageZoomFix',
  beforeEvent(chart, args) {
    const e = args.event
    const z = pageZoom()
    if (z === 1 || !e || e.x == null || e._zoomFixed) return
    e.x /= z
    e.y /= z
    e._zoomFixed = true
    args.inChartArea = chart.isPointInArea(e)
  },
})

// Validated categorical order (blue, orange, aqua) + reserved status colours.
export const COLORS = {
  s1: '#2a78d6', s2: '#eb6834', s3: '#1baf7a',
  good: '#0ca30c', warning: '#fab219', critical: '#d03b3b',
  surface: '#ffffff', grid: '#e8ecf2', axis: '#cfd5df', muted: '#7a8599', ink2: '#3f4b5f',
}
export const SERIES = [COLORS.s1, COLORS.s2, COLORS.s3]
// Full validated categorical order (8 slots) – used when each series is an entity such as a mall.
export const CATEGORICAL = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948']
// The same eight hues stepped for the dark surface (validated against #121a2c: all checks pass).
export const CATEGORICAL_DARK = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9', '#e66767']
const TO_DARK = Object.fromEntries(CATEGORICAL.map((c, i) => [c, CATEGORICAL_DARK[i]]))
const darkStep = (c) => TO_DARK[c] || c // status colours are mode-invariant
/** Categorical palette for the current theme (for swatches / chips drawn outside the chart). */
export function usePalette() {
  return useTheme().resolved === 'dark' ? CATEGORICAL_DARK : CATEGORICAL
}

const CHROME = {
  light: { surface: '#ffffff', grid: '#e8ecf2', axis: '#cfd5df', muted: '#7a8599', ink2: '#3f4b5f',
           tipBg: '#0f172a', tipBorder: 'rgba(0,0,0,0)', tipBody: '#e2e8f0' },
  dark: { surface: '#121a2c', grid: '#202b42', axis: '#33415f', muted: '#8593ab', ink2: '#b3bfd4',
          tipBg: '#0a0f1c', tipBorder: 'rgba(255,255,255,0.12)', tipBody: '#cbd5e1' },
}

const FONT = '"Inter Variable", system-ui, -apple-system, "Segoe UI", sans-serif'
Chart.defaults.font.family = FONT
Chart.defaults.font.size = 12
Chart.defaults.color = COLORS.ink2
Chart.defaults.borderColor = COLORS.grid

/** Draw the series name at the last point of each line, nudged apart so labels never overlap. */
const endLabels = {
  id: 'endLabels',
  afterDatasetsDraw(chart, _args, opts) {
    if (!opts?.enabled) return
    const { ctx, chartArea } = chart
    const labels = []
    chart.data.datasets.forEach((ds, i) => {
      const meta = chart.getDatasetMeta(i)
      if (meta.hidden || meta.type !== 'line') return
      let idx = -1
      for (let j = ds.data.length - 1; j >= 0; j--) if (ds.data[j] != null) { idx = j; break }
      if (idx < 0) return
      const pt = meta.data[idx]
      labels.push({ text: ds.shortLabel || ds.label, x: pt.x + 8, y: pt.y })
    })
    labels.sort((a, b) => a.y - b.y)
    for (let i = 1; i < labels.length; i++) {
      if (labels[i].y - labels[i - 1].y < 14) labels[i].y = labels[i - 1].y + 14
    }
    ctx.save()
    ctx.font = `600 11px ${FONT}`
    ctx.fillStyle = opts.color || COLORS.ink2
    ctx.textBaseline = 'middle'
    labels.forEach((l) => ctx.fillText(l.text, Math.max(l.x, chartArea.right + 6), l.y))
    ctx.restore()
  },
}

function buildConfig({ type, labels, datasets, horizontal, stacked, valueFormat, yMax, yMin, endLabel, dark, integer }) {
  const K = dark ? CHROME.dark : CHROME.light
  const fmt = valueFormat || ((v) => v)
  const isLine = type === 'line'
  const multi = datasets.length > 1
  const styled = datasets.map((ds, i) => {
    const base = ds.color || SERIES[i % SERIES.length]
    const color = dark ? darkStep(base) : base
    return isLine
      ? { borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 12, tension: 0.25,
          spanGaps: false, borderColor: color, backgroundColor: color,
          pointHoverBorderColor: K.surface, pointHoverBorderWidth: 2, ...ds, borderColor: color, backgroundColor: color }
      : { borderRadius: stacked ? 2 : 4, borderSkipped: 'start', maxBarThickness: horizontal ? 18 : 26,
          borderColor: K.surface, borderWidth: stacked ? 1 : 0,
          ...ds, backgroundColor: color, hoverBackgroundColor: color }
  })
  const valueAxis = {
    beginAtZero: yMin == null, stacked, max: yMax, min: yMin,
    grid: { color: K.grid, drawTicks: false }, border: { display: false },
    ticks: { color: K.muted, padding: 6, callback: (v) => fmt(v), maxTicksLimit: 6, ...(integer ? { precision: 0 } : {}) },  // integer: whole numbers only (counts)
  }
  const catAxis = {
    stacked, grid: { display: false }, border: { color: K.axis },
    ticks: { color: K.muted, autoSkip: !horizontal, maxRotation: 0, autoSkipPadding: 12 },
  }
  return {
    type,
    data: { labels, datasets: styled },
    plugins: [endLabels],
    options: {
      responsive: true, maintainAspectRatio: false, animation: { duration: 250 },
      indexAxis: horizontal ? 'y' : 'x',
      interaction: { mode: 'index', intersect: false, axis: horizontal ? 'y' : 'x' },
      layout: { padding: { right: isLine && endLabel !== false && multi ? 72 : 8, top: 4 } },
      scales: horizontal ? { x: valueAxis, y: catAxis } : { x: catAxis, y: valueAxis },
      plugins: {
        legend: {
          display: multi, position: 'top', align: 'start',
          labels: { usePointStyle: true, pointStyle: isLine ? 'line' : 'rectRounded', boxWidth: 14,
                    boxHeight: 8, color: K.ink2, padding: 14 },
        },
        tooltip: {
          backgroundColor: K.tipBg, borderColor: K.tipBorder, borderWidth: dark ? 1 : 0, titleColor: '#fff', bodyColor: K.tipBody, padding: 11,
          cornerRadius: 9, boxPadding: 4, usePointStyle: true,
          callbacks: { label: (c) => ` ${c.dataset.label}: ${c.raw == null ? 'no report' : fmt(c.raw)}` },
        },
        endLabels: { enabled: isLine && endLabel !== false && multi, color: K.ink2 },
      },
    },
  }
}

export function ChartCanvas(props) {
  const ref = useRef(null)
  const { type, labels, datasets, horizontal, stacked, valueFormat, yMax, yMin, endLabel, integer, height = 260 } = props
  const dark = useTheme().resolved === 'dark'
  useEffect(() => {
    const chart = new Chart(ref.current, buildConfig({ type, labels, datasets, horizontal, stacked, valueFormat, yMax, yMin, endLabel, dark, integer }))
    return () => chart.destroy()
  }, [type, labels, datasets, horizontal, stacked, valueFormat, yMax, yMin, endLabel, dark, integer])
  return <div className="chart-box" style={{ height }}><canvas ref={ref} role="img" aria-label={props.title} /></div>
}

/** Card with a chart and a table view of the same data (for accessibility and exact numbers). */
export function ChartCard({ title, subtitle, empty, emptyText = 'No data for this period', className = '', actions, ...chart }) {
  const [view, setView] = useState('chart')
  const fmt = chart.valueFormat || ((v) => v)
  const hasData = useMemo(() => chart.datasets?.some((d) => d.data.some((v) => v != null && v !== 0)), [chart.datasets])
  const isEmpty = empty ?? !hasData
  return (
    <section className={`card chart-card ${className}`}>
      <div className="card-head">
        <div>
          <h3>{title}</h3>
          {subtitle && <div className="card-sub">{subtitle}</div>}
        </div>
        <div className="card-actions">
        {actions}
        {!isEmpty && (
          <div className="seg" role="tablist" aria-label="View">
            <button className={view === 'chart' ? 'active' : ''} onClick={() => setView('chart')}>Chart</button>
            <button className={view === 'table' ? 'active' : ''} onClick={() => setView('table')}>Table</button>
          </div>
        )}
        </div>
      </div>
      {isEmpty ? <div className="chart-empty">{emptyText}</div>
        : view === 'chart' ? <ChartCanvas title={title} {...chart} />
          : (
            <div className="table-scroll" style={{ maxHeight: chart.height || 260 }}>
              <table className="table table-compact">
                <thead><tr><th></th>{chart.datasets.map((d) => <th key={d.label} className="num">{d.label}</th>)}</tr></thead>
                <tbody>
                  {chart.labels.map((l, i) => (
                    <tr key={`${l}-${i}`}>
                      <td>{l}</td>
                      {chart.datasets.map((d) => <td key={d.label} className="num">{d.data[i] == null ? '—' : fmt(d.data[i])}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
    </section>
  )
}
