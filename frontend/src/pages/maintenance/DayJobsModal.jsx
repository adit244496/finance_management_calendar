import { useState } from 'react'
import { Hammer, Wrench } from 'lucide-react'
import { ErrorBox, Modal, Spinner } from '../../components/ui'
import { useApp } from '../../lib/context'
import { fmtLongDate } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'
import JobRow from './JobRow'
import NewJobModal from './NewJobModal'
import TaskModal from './TaskModal'

/**
 * Maintenance for one date (opened from Overview → Calendar): the jobs due that day, the mall's overdue
 * jobs, and "Schedule servicing" / "Report breakdown". Clicking a job opens it to fill the PPM form.
 */
export default function DayJobsModal({ mallId, date, onClose, onChanged }) {
  const { has } = useApp()
  const [v, setV] = useState(0)
  const { data, error, loading, reload } = useFetch('/maintenance/tasks', { mall_id: mallId, from: date, to: date, v })
  const { data: summary } = useFetch('/maintenance/summary', { mall_id: mallId, v })
  const [task, setTask] = useState(null)
  const [newJob, setNewJob] = useState(null)
  const changed = () => { setV((x) => x + 1); onChanged?.() }

  // one window at a time: the job (or new job) replaces this list and returns to it when closed
  if (task) return <TaskModal task={task} onClose={() => setTask(null)} onChanged={changed} />
  if (newJob) return <NewJobModal kind={newJob} defaultDate={date} mallId={mallId} onClose={() => setNewJob(null)} onCreated={changed} />

  const jobs = (data?.tasks || []).filter((t) => (t.alert_date || t.due_date) === date)
  const open = jobs.filter((t) => !['done', 'cancelled'].includes(t.status)).length
  const overdue = (summary?.overdue || []).filter((t) => !jobs.some((j) => j.key === t.key))
  return (
    <Modal title={`Maintenance · ${fmtLongDate(date)}`} onClose={onClose} wide
      footer={(
        <>
          {has('maintenance.request') && <button type="button" className="btn" onClick={() => setNewJob('adhoc')}><Wrench size={15} /> Schedule servicing</button>}
          {has('maintenance.request') && <button type="button" className="btn" onClick={() => setNewJob('breakdown')}><Hammer size={15} /> Report breakdown</button>}
          <button type="button" className="btn btn-primary" onClick={onClose}>Close</button>
        </>
      )}>
      <ErrorBox error={error} onRetry={reload} />
      {!data && loading && <Spinner />}
      {data && (
        <>
          <p className="muted day-jobs-sub">
            {jobs.length ? `${jobs.length} job(s) on this date${open ? ` · ${open} not done yet.` : ' · all done.'}` : 'No maintenance on this date.'}
            {' '}Red jobs stay red until their PPM form is filled.
          </p>
          <div className="job-list">{jobs.map((t) => <JobRow key={t.key} t={t} onOpen={setTask} />)}</div>
          {overdue.length > 0 && (
            <section className="day-jobs-overdue">
              <h3>Overdue at this project ({overdue.length})</h3>
              <div className="job-list">{overdue.slice(0, 12).map((t) => <JobRow key={t.key} t={t} onOpen={setTask} showDate />)}</div>
            </section>
          )}
        </>
      )}
    </Modal>
  )
}
