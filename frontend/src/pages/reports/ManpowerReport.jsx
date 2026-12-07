import ReportPage from './AllProjects'

/** Outsourced manpower report: chosen projects, one block per date, in the Sample DSR layout (screen + Excel).
 *  (The week-at-a-time entry sheet lives under Daily entry → Weekly manpower.) */
export default function ManpowerReport() {
  return <ReportPage kind="manpower" />
}
