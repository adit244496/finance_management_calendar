import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarDays, Grid3x3, List } from 'lucide-react'
import { Empty, PageHeader, Tip } from '../../components/ui'
import { useApp } from '../../lib/context'
import { defaultScheduleView } from '../../lib/ppmView'
import { usePhone } from '../../lib/usePhone'
import MonthSheet from './MonthSheet'
import NewJobModal from './NewJobModal'
import PpmPlanner from './PpmPlanner'
import Requests from './Requests'
import Schedules from './Schedules'

const TABS = {
  requests: { title: 'Breakdowns & extra servicing', sub: 'Repairs and one-off servicing outside the PPM plan' },
  schedules: { title: 'PPM schedules', sub: 'Weekly, monthly, quarterly, half-yearly and yearly maintenance plans per asset' },
}

const SCHEDULE_VIEWS = [
  ['planner', 'Year planner', Grid3x3],
  ['list', 'Schedule list', List],
  ['month', 'Monthly PPM sheet', CalendarDays],
]
// phones keep the original order: Schedule list first
const PHONE_VIEWS = [SCHEDULE_VIEWS[1], SCHEDULE_VIEWS[0], SCHEDULE_VIEWS[2]]

export default function Maintenance({ tab = 'schedules' }) {
  const [params, setParams] = useSearchParams()
  const phone = usePhone()
  const home = defaultScheduleView(phone)
  const views = phone ? PHONE_VIEWS : SCHEDULE_VIEWS
  const view = SCHEDULE_VIEWS.some(([k]) => k === params.get('view')) ? params.get('view') : home
  const { mallId, mall } = useApp()
  const [newJob, setNewJob] = useState(null)
  const [version, setVersion] = useState(0)
  const bump = () => setVersion((v) => v + 1)
  const meta = TABS[tab]

  if (!mallId) return <Empty title="No project assigned" />
  const props = { mallId, mallName: mall?.name, version, bump, onNewJob: (kind, date) => setNewJob({ kind, date }) }
  return (
    <>
      <PageHeader eyebrow={tab === 'schedules' && view === 'list' ? 'Maintenance · your projects' : `Maintenance · ${mall?.name || ''}`} title={tab === 'schedules' ? <>{meta.title} <Tip k="PPM" /></> : meta.title} subtitle={meta.sub} />
      {tab === 'requests' && <Requests {...props} />}
      {tab === 'schedules' && (
        <>
          <div className="view-switch" role="tablist" aria-label="Schedule view">
            {views.map(([k, label, Icon]) => (
              <button key={k} role="tab" aria-selected={view === k} className={view === k ? 'active' : ''}
                onClick={() => setParams(k === home ? {} : { view: k }, { replace: true })}>
                <Icon size={16} aria-hidden /> {label}
              </button>
            ))}
          </div>
          {view === 'list' && <Schedules {...props} />}
          {view === 'planner' && <PpmPlanner {...props} />}
          {view === 'month' && <MonthSheet {...props} />}
        </>
      )}
      {newJob && <NewJobModal kind={newJob.kind} defaultDate={newJob.date} mallId={mallId} onClose={() => setNewJob(null)} onCreated={bump} />}
    </>
  )
}
