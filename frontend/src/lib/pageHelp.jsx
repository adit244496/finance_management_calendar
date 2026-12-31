import { defaultScheduleView } from './ppmView'

/**
 * Help for each page, shown when help mode is on (the "?" button at the top right).
 * Each entry: when it applies (path prefix, optional ?view=), a title, the steps, "good to know" points and
 * the glossary words used on the page (lib/glossary.js – the same meanings as the small "?" marks).
 */
const DAY_STRIP = <>Tick the days you want in the day strip – green with ✓ = submitted, amber with ! = not filled, violet with a half circle = half filled, dashed = upcoming (the legend is under the strip); ticked days have a blue outline. <b>This week</b>, <b>Whole month</b>, <b>Today only</b> and <b>Clear</b> tick days quickly; ‹ › beside This week go to the previous / next week and tick it.</>
const KEYS = <>On a keyboard, <b>Enter</b> moves down a row, <b>Tab</b> or <b>→</b> to the next box, and the arrow keys move around like Excel.</>
const LOCK = <>Days with a lock are outside your role's back-dating window and cannot be changed.</>
const SHEETS = <><b>Download sheet</b> gives an Excel copy of the ticked days to fill offline; <b>Upload sheet</b> reads it back and shows a preview before anything is saved.</>
const DRAFT = <>Typed figures are kept as a draft in this browser if you leave the page or the power goes – you are offered <b>Restore</b> next time.</>
const ENTER_EDIT = <><b>Enter</b> opens the ticked days that are not filled (or half filled); <b>Edit</b> opens the days already filled. The button shows how many days it will open.</>
const STRIP = <>The live strip under the menu shows today's state for each project – F footfall, M manpower, E equipment (green done, amber not filled, violet half filled). Click a letter to open that form.</>
const REPORT_FILTER = <>Choose the projects in the project filter (all, a segment, or single projects – untick <b>All projects</b> to start from none, or use <b>only</b>) and the range – Yesterday, Last 7 days, This month … or From–To up to one year.</>

export const PAGE_HELP = [
  {
    path: '/calendar', title: 'Calendar',
    steps: [
      <>If you have more than one project, pick it at the top.</>,
      <>Each day shows its reports – green = submitted, amber = not filled, violet = half filled. A red chip means a maintenance job is due.</>,
      <>Click a day to see its reports and jobs, then click a report to open it for that day. <b>Open today</b> does the same for today.</>,
    ],
    more: [
      <>The cards at the top show how much of the month is filled and how many days are pending.</>,
      <>‹ › beside the month name change the month. The faded days before the 1st and after the last day belong to the previous / next month – click one to go there.</>,
      <>On a phone, <b>Month</b> shows one dot per report for each day (a red square = maintenance) and <b>List</b> shows each day as a card with every report written out.</>,
      STRIP,
      <><b>+ New entry</b> at the top right opens today's forms from any page.</>,
    ],
    terms: ['DSR', 'half_filled', 'PPM'],
  },
  {
    path: '/entry/footfall', title: 'Footfall & parking entry',
    steps: [
      DAY_STRIP,
      ENTER_EDIT,
      <>Type the figures in the white boxes. TOTAL and DATA RATIO columns fill in by themselves.</>,
      <>Press <b>Save</b>. If a box is left blank you are asked first – fill it, or save it as 0.</>,
    ],
    more: [
      <>Write anything unusual (festival, rain, system down) in the anomaly note.</>,
      <>Dates left completely blank are not saved. The 2- or 4-wheeler free count cannot be more than the vehicles parked.</>,
      KEYS, LOCK, SHEETS, DRAFT,
    ],
    terms: ['DSR', 'mall_ff', 'inox_ff', 'tw', 'fw', 'nos', 'collection', 'free', 'total_vehicles', 'total_collection', 'total_free',
      'ff_to_collection', 'ff_to_vehicle', 'tw_to_fw', 'ff_to_inox', 'inox_collection_impact', 'backdating'],
  },
  {
    path: '/entry/manpower', title: 'Outsourced manpower entry',
    steps: [
      DAY_STRIP,
      <>{ENTER_EDIT} One day opens at a time – click another day's column to open it.</>,
      <>For each post type <b>Actual</b> – how many people were on duty. <b>Copy yesterday</b> or <b>Actual = Plan</b> can fill the blank posts for you.</>,
      <>Split Actual into shifts <b>G / A / B / C</b> and <b>Abs</b> (absent) – they must add up to Actual. Then press <b>Save</b>.</>,
    ],
    more: [
      <>Amber boxes: the shifts add up to less than Actual; red: more. Save stays off until every post adds up, and the message names the posts.</>,
      <>Blank shift boxes count as 0. The fill buttons only fill posts that are still blank – they never change what you typed.</>,
      <>Plan comes from the master; you do not type it. Short fall shows how many people were missing against the plan.</>,
      KEYS, LOCK, SHEETS, DRAFT,
    ],
    terms: ['DSR', 'mp', 'g', 'a', 'b', 'c', 'absent', 'planned', 'actual', 'short_fall', 'half_filled', 'backdating'],
  },
  {
    path: '/entry/equipment', title: 'Equipment status entry',
    steps: [
      DAY_STRIP,
      <>{ENTER_EDIT} One day opens with all its boxes – click another day's column to open it.</>,
      <>For each equipment type <b>Total No's</b>, how many are working (<b>S</b>) and how many are not (<b>U/S</b>).</>,
      <>When Total No's is more than S, <b>U/S from</b> opens and must be filled before Save. Add a <b>target date</b> and the reason too. Then press <b>Save</b>.</>,
    ],
    more: [
      <>Total No's starts with the number set for the project and can be changed. S + U/S cannot be more than Total No's – it is highlighted and blocks Save.</>,
      <>Rows you leave blank stay blank (never saved as 0). Save warns when equipment is left blank – that day then shows as half filled. A row you start needs Total No's, S and U/S.</>,
      <><b>Show only unserviceable</b> hides the working equipment. The reasons and target dates of what is down are listed under the sheet.</>,
      <>NA = the equipment is not set up for this project.</>,
      <>The <b>i</b> beside an equipment lists its units with their actual names (the Title of their PPM schedules), one per line.</>,
      KEYS, LOCK, SHEETS, DRAFT,
    ],
    terms: ['DSR', 'total_nos', 'serviceable', 'unserviceable', 'us_from', 'target_date', 'na', 'half_filled', 'backdating'],
  },
  {
    path: '/dashboard', title: 'Dashboard',
    steps: [
      <>Choose the project (or all your projects) and the period – 7, 30 or 90 days, Month to date or Custom.</>,
      <>The top cards give the headline figures; the bar under them shows how many reports were submitted.</>,
      <>Pick a tab – Footfall & parking, Outsourced manpower, Equipment status, Project comparison, AMC / PPM maintenance or Legal compliance – for its figures and charts.</>,
    ],
    more: [
      <>Green = good, amber = keep an eye on it, red = needs attention. Hover a card to see how it is worked out.</>,
      <>Click a KPI card to open its records, filtered – the module's report for the same projects and dates, the schedule list, the monthly PPM sheet or the compliance register. A card about one day or one project opens just that day or project.</>,
      <>Hover or tap a chart for that day's values; <b>Table</b> shows the same numbers as a table.</>,
      <><b>Project comparison</b> (top right) puts your projects side by side.</>,
      STRIP,
    ],
    terms: ['availability', 'attendance', 'AMC', 'PPM', 'compliance_pct'],
  },
  {
    path: '/compare', title: 'Project comparison',
    steps: [
      <>Choose the projects and the period to compare: click a segment (e.g. <b>Malls</b>) to add all its projects – click it again to remove them – or open its list (▾) to tick single projects. <b>Selected</b> shows each chosen project in its chart colour; × removes it.</>,
      <>Read the side-by-side table and the charts for each module.</>,
      <>Switch a trend to “indexed” to compare projects of different size by their pattern (each project's own average = 100).</>,
    ],
    more: [<>Up to 8 projects from different segments, or all the projects of one segment however many (then no other segment can be added).</>, <>Gaps in a line mean no report that day.</>, <>Hover or tap a chart for the values; <b>Table</b> shows the numbers.</>],
    terms: ['availability', 'attendance', 'unserviceable'],
  },
  {
    path: '/maintenance/schedules', view: 'planner', title: 'PPM year planner',
    steps: [
      <>Pick a frequency for each asset (or <b>No PPM</b>).</>,
      <>Click one week in every period – one per month, quarter, half-year or year; weekly jobs run every week by themselves. Periods still missing a week are shaded amber.</>,
      <>When every asset is planned, press <b>Submit plan</b>.</>,
    ],
    more: [
      <><b>Repeat</b> fills the missing periods with the same week; <b>Copy FY</b> copies last year's plan; <b>last yr</b> on a row copies that asset only.</>,
      <>Planning opens on 1 Jan, the plan is due on 1 Apr and it locks after 30 Jun (changes after that need a special right and a reason).</>,
      <>A planned job is dated the Monday of its week and turns red if not done by that Sunday.</>,
      <>The <b>i</b> beside an equipment shows its actual name (the Title of its PPM schedule, e.g. Cummins 500 kVA); a printout shows it under the equipment.</>,
      <><b>Download sheet</b> gives this project's plan in this layout as Excel; <b>Blank template</b> gives the same layout with only the headers, for any project – fill one row per equipment with its project code. Pick the frequency and person and type the frequency's first letter (Y, H, Q, M) in one week per period, then <b>Upload sheet</b> (only for next year's plan, from 1 Jan to 31 Mar; administrators any time, current year too): you see what changes for each equipment before saving.</>,
      DRAFT,
    ],
    terms: ['PPM', 'AMC', 'freq'],
  },
  {
    path: '/maintenance/schedules', view: 'month', title: 'Monthly PPM sheet',
    steps: [
      <>Pick the month – its jobs are listed week by week.</>,
      <>Click a row to open its PPM form; fill it and press <b>Mark as done</b>.</>,
      <>Done jobs turn green. Photos are optional (up to 6).</>,
      <><b>Excel</b> downloads the month in the same week blocks, with every photo inside its own cell (Photo 1, Photo 2 …).</>,
    ],
    more: [<>Only the person a job is assigned to, or an administrator, can complete a scheduled job.</>],
    terms: ['PPM', 'AMC', 'freq'],
  },
  {
    path: '/maintenance/schedules', view: 'list', title: 'PPM schedules',
    steps: [
      <>Each row is one equipment unit – how often it is serviced, who does it, the AMC vendor, when it was last done and when it is next due.</>,
      <>Find schedules with the search box, the project filter (all your projects to start with), system, assigned person, status and the frequency tabs. <b>+ New PPM schedule</b> adds one, the pencil edits it.</>,
      <>Use <b>Year planner</b> to plan the year's weeks and <b>Monthly PPM sheet</b> to fill the month's jobs.</>,
    ],
    more: [
      <>Due dates: weekly – Sunday; monthly – last day of the month; quarterly – 30 Jun / 30 Sep / 31 Dec / 31 Mar; half-yearly – 30 Sep / 31 Mar; yearly – 31 Mar. A job can be done any time in its period.</>,
      <>Due jobs also show in red on the Calendar and the Daily entry pages for that date.</>,
      <><b>Actual asset name</b> (the Title column in bulk upload) is the real name of the unit, e.g. Cummins 500 kVA – shown behind the <b>i</b> beside the asset here, on the year planner, the equipment entry sheet and the equipment report. Schedules and their jobs are named by frequency, e.g. Monthly PPM.</>,
    ],
    terms: ['PPM', 'AMC', 'freq'],
  },
  {
    path: '/maintenance/requests', title: 'Breakdowns & extra servicing',
    steps: [
      <><b>Report breakdown</b>: find the equipment (type e.g. “dg 2”), describe the problem, set the target date and priority.</>,
      <><b>Schedule extra servicing</b>: book a one-off service outside the PPM plan for today or a later date.</>,
      <>Click a job to open it, fill the service form and press <b>Mark as done</b> (or <b>Cancel job</b>).</>,
    ],
    more: [
      <>The tabs Open / Done / Cancelled / All filter the list.</>,
      <>Leave <b>Assign to</b> blank so anyone with maintenance rights at the project can complete the job.</>,
      <>Open jobs also show in red on the Calendar on their date.</>,
    ],
    terms: ['breakdown', 'extra_servicing', 'PPM'],
  },
  {
    path: '/reports/footfall', title: 'Footfall & parking report',
    steps: [REPORT_FILTER, <>Read the date-wise sheet – one row per project under each date, with period totals.</>, <><b>Download Excel</b> saves the whole range in the DSR layout; <b>Print</b> prints it.</>],
    more: [<>The screen shows a month at a time – use Earlier / Later or the page list.</>],
    terms: ['DSR', 'mall_ff', 'inox_ff', 'nos', 'collection', 'free', 'ff_to_collection', 'ff_to_vehicle', 'tw_to_fw', 'ff_to_inox', 'inox_collection_impact'],
  },
  {
    path: '/reports/manpower', title: 'Outsourced manpower report',
    steps: [REPORT_FILTER, <>Read one block per date – posts down the side, projects across with G / A / B / C / Abs.</>, <><b>Download Excel</b> saves the whole range; <b>Print</b> prints it.</>],
    more: [<>The screen shows a week at a time – use Earlier / Later or the page list.</>, <>“Not reported” = no report that day.</>, <>To enter manpower go to Outsourced manpower → Daily entry.</>],
    terms: ['DSR', 'g', 'a', 'b', 'c', 'absent', 'planned', 'actual', 'na'],
  },
  {
    path: '/reports/equipment', title: 'Equipment status report',
    steps: [
      REPORT_FILTER,
      <>Pick a view: <b>Date-wise sheet</b>, <b>Status on date</b> (KPIs and project status), <b>History</b> (trends) or <b>Period report</b> (weekly … yearly).</>,
      <>Download Excel, CSV or Print to share it.</>,
    ],
    more: [<>Figures are never added across days – each column is that day's report as entered.</>, <>▲ / ▼ mark more or fewer units down than the previous column; hover a cell for the reason and target date.</>, <>The <b>i</b> beside an equipment lists its units with their actual names (the Title of their PPM schedules), one per line.</>],
    terms: ['DSR', 'total_nos', 'serviceable', 'unserviceable', 'us_from', 'availability', 'na'],
  },
  {
    path: '/compliance/escalation', title: 'Escalation matrix',
    steps: [
      <>For each project choose the people for Level 1 to Level 4 (Level 2 can be set per category).</>,
      <>Set <b>Who updates</b> the register – Level 1 or 2, Level 1 only, or Level 2 only (per project, or per category).</>,
      <>Press <b>Save</b>. The <b>Reminder ladder</b> sets how many days before expiry each level is told.</>,
      <>Many projects at once: <b>Excel template</b> (current matrix or blank) – one row per person – then <b>Upload matrix</b>, check the changes per project and <b>Save</b>.</>,
    ],
    more: [
      <>Only people who have the project on the Users page can be chosen.</>,
      <>Changing a project's matrix needs <b>Manage legal compliance</b> (or <b>Projects, masters and project configuration</b>) – and only for your own projects. The reminder ladder is one setting for every project, so only <b>Projects, masters and project configuration</b> can change it.</>,
      <>After a renewal is applied for, the before-expiry reminders stop; after expiry only Levels 1 and 2 keep getting repeats.</>,
    ],
    terms: ['levels', 'due_renewal', 'renewal_applied'],
  },
  {
    path: '/compliance', title: 'Legal compliance register',
    steps: [
      <>Each row is one licence, approval, NOC or insurance policy of a project. Use the search, filters and status tabs to find records.</>,
      <>Click a record to see it; use <b>Renewal applied…</b> when you apply and <b>Renewed</b> when the new licence comes.</>,
      <><b>+ New record</b> adds one; <b>Add from checklist</b> adds several requirements to a project at once.</>,
    ],
    more: [
      <>Status is worked out from the dates: Valid, Due for renewal, Expired, Renewal applied, Not obtained, Not applicable.</>,
      <>Upload the licence copy and other documents on the record (PDF, Word, Excel or photos) – or choose them under <b>Licence copy &amp; documents</b> in the New record / Edit form; they upload when you press Save.</>,
      <>On the record, <b>Preview</b> opens a PDF or photo in a new browser tab; <b>Download</b> saves the file.</>,
      <>When you press <b>Renewed</b>, attach the new licence copy in the same window: it replaces the record's current documents (they are deleted). Attach nothing and the documents stay.</>,
      <><b>Legal requirement matrix</b> downloads the Excel matrix; <b>CSV</b> exports the list.</>,
      <><b>Delete</b> on a record needs the <b>Delete legal compliance records</b> right (only for your own projects). To keep a record but stop tracking it, set its status to <b>Not applicable</b> instead.</>,
    ],
    terms: ['compliance_pct', 'due_renewal', 'renewal_applied', 'levels'],
  },
  {
    path: '/account', title: 'My account',
    steps: [<>See your projects and what you can do in each form.</>, <>Keep your email address up to date so reminders and reports reach you.</>, <>Choose how compliance reminder emails come to you.</>],
    more: [<>Passwords are set and reset only by a user manager (Users right, Administration → Users). After a reset you choose your own password once, at the next sign-in.</>, <>Passwords need 8+ characters with letters and numbers, and must not contain your username.</>],
  },
  {
    path: '/admin/users', title: 'Users',
    steps: [
      <><b>Add user</b>: username, name, email, role and the projects they work on.</>,
      <>People see only the projects ticked for them here – administrators too.</>,
      <>On a row: <b>Edit</b> (role, projects, Active), <b>Reset password</b>, and <b>Unlock</b> for someone locked out after wrong passwords.</>,
    ],
    more: [<>A password set by an administrator is temporary – the user must change it at the next sign-in. Users cannot change their password at any other time; resetting it here is the only way.</>, <>Extra rights can be given to one person on top of their role, and rights of the role can be taken away from one person: open <b>Extra / removed rights</b> and untick a right tagged <i>role</i> (rights that need it go too).</>, <>Users with the Administrator role can be edited, deleted or unlocked only by an administrator; others see <b>Administrators only</b> on that row and cannot give the Administrator role.</>, <>At least one active administrator must always remain – the last one cannot be deactivated, deleted or moved to another role.</>, <>System &amp; data, AI assistant settings and Alert control centre can be given or taken away only by an administrator (also by choosing a role that has them).</>],
  },
  {
    path: '/admin/roles', title: 'Roles & permissions',
    steps: [<>Pick a role, or add one.</>, <>Tick the rights it should have – view / enter per form, reports, maintenance, compliance and admin.</>, <>Save. Everyone with that role gets the change.</>],
    more: [<>You cannot hand out a right you do not hold yourself.</>, <>Only an administrator can edit or delete the Administrator role. The only administrator role cannot be deleted or have its Administrator tick cleared, and no role can lose the tick if its users are the only active administrators.</>, <>System &amp; data, AI assistant settings and Alert control centre are locked for non-administrators.</>,
      <><b>Bulk upload roles</b> creates many new roles from one Excel file: one row per role, one Yes / No column per right. Existing roles are changed here, not by upload.</>],
  },
  {
    path: '/admin/malls', title: 'Projects',
    steps: [<>Add a project with its code, name, city and segment.</>, <>Edit or deactivate projects from the list.</>, <>Set its posts and equipment in <b>Project configuration</b>.</>],
    more: [<>A project you create is given to you. A project with saved reports is deactivated instead of deleted.</>, <>Footfall & parking is kept only for segments ticked in Masters → Segments.</>],
  },
  { path: '/admin/segments', title: 'Segments', steps: [<>Add, rename or reorder segments (Malls, Business Parks …).</>, <>Tick <b>Footfall & parking</b> for segments whose projects keep it.</>, <>The order here is the order in emailed and Excel reports.</>], more: [<>A segment in use cannot be deleted – deactivate it instead.</>] },
  { path: '/admin/manpower-master', title: 'Manpower master', steps: [<>Add services (e.g. Security) and the posts under them.</>, <>Give each project its posts and planned manpower in <b>Project configuration</b>.</>], more: [<>Items already used in reports are deactivated rather than deleted.</>], terms: ['mp'] },
  { path: '/admin/equipment-master', title: 'Equipment master', steps: [<>Add services (e.g. Electrical) and the equipment under them.</>, <>Give each project its equipment and quantities in <b>Project configuration</b>.</>], more: [<>Items already used in reports are deactivated rather than deleted.</>], terms: ['total_nos'] },
  { path: '/admin/mall-config', title: 'Project configuration', steps: [<>Pick a project.</>, <>Tick the posts (with planned manpower) and equipment (with quantities) that apply to it.</>, <>Save – or copy the set-up of another project.</>], more: [<>Equipment quantities create the units (DG #1, DG #2 …) used for PPM schedules.</>, <>Lowering a quantity (or unticking the equipment) switches the extra units off: they leave the PPM planner, schedules and calendar; done jobs stay in history and they come back if the quantity is raised again. A day's Total No's in the daily entry or past data upload never changes the units.</>], terms: ['mp', 'total_nos'] },
  { path: '/admin/audit', title: 'Audit log', steps: [<>Search or filter by person, action and date.</>, <>Open <b>Details</b> to see what changed (before / after).</>, <><b>Export CSV</b> if needed.</>] },
  { path: '/admin/system', title: 'System & data', steps: [<>See record counts and the environment.</>, <><b>Download full backup</b> – everything in the app as one Excel workbook (a sheet per table) plus the documents and photos, in a .zip.</>, <><b>Restore from backup</b> – upload that .zip, press <b>Check file</b>, then type RESTORE and your password: all current data is replaced by the backup.</>, <><b>Clear report entries</b> or <b>Full reset</b> – both ask for a typed phrase and your password.</>], more: [<>Before a restore, a safety copy of the current data is saved automatically (the last 5 are listed for download).</>, <>Backups include password hashes and all company data – keep them safe. Saved mail / AI keys work only with the same SECRET_KEY.</>, <>A full reset removes reports, projects, masters and other users; roles and the audit log are kept.</>] },
  { path: '/admin/ai-assistant', title: 'AI assistant', steps: [<>Paste the Claude or Gemini API key, pick the model and press <b>Test connection</b>.</>, <>Choose which one is used, whether the AI may read report figures, and the questions per person per day.</>, <>Switch the online AI <b>On</b> and press <b>Save</b>.</>], more: [<>Project names, the company name, e-mails and phone numbers are hidden from the AI; chats are not stored.</>, <>The Offline tab of the assistant (page help, help search, report builder) always works without a key.</>] },
  { path: '/admin/email-reports', title: 'Email reports', steps: [<>Add an email report: when (daily, weekly, monthly, yearly and the time), which reports and projects, and To / CC.</>, <><b>Send now</b> or send a test to check it.</>, <>See the delivery history of every email.</>], more: [<>Tick Excel to attach the workbook in the DSR layout.</>] },
  { path: '/admin/entry-alerts', title: 'Alert control centre', steps: [<>Switch the daily alerts on or off and choose bell, email or both and the time.</>, <>Choose how many days late before alerting, the look-back and which forms.</>, <><b>Due today</b> previews what the next run sends and to whom.</>] },
  { path: '/past-data', title: 'Past data from Excel', steps: [<>Choose the dates (default <b>1 April – yesterday</b>) and <b>Download template</b> for Footfall & parking, Outsourced manpower, Equipment status or the Monthly PPM sheet. Only the dates are filled in.</>, <>Send the same file to every project: each types its <b>project code</b> on the rows it fills (insert rows if needed – a blank Date takes the date above). Monthly PPM rows name each job's photos (file name or path).</>, <><b>Upload filled file</b> – for PPM also choose the photos folder – check the preview, then save.</>], more: [<>Needs the <b>Past data (Excel)</b> right (under Masters on Roles &amp; permissions; administrators have it) and covers only your own projects. Days already saved and PPM jobs already done are left as they are. If any row has a mistake – unknown project, footfall for a project that keeps no footfall & parking, a post or equipment not set up, G + A + B + C + Abs ≠ Actual MP, a photo not in the folder – nothing is saved.</>] },
  { path: '/admin/bulk-upload', title: 'Bulk upload', steps: [<>Download the blank template or <b>Export current data</b>.</>, <>Fill or change the sheets (segments, projects, manpower / equipment masters, companies, compliance requirements, allocations, roles, users, PPM schedules). The Bulk upload right covers every master; Roles also needs the Roles & permissions right, Users the Users right.</>, <>Upload – check the preview – then save. If any row has a problem, nothing is saved.</>], more: [<>New rows are added. A row matching an existing segment, project, master item, allocation, role, user or schedule is skipped with a warning; if its values differ, the preview lists them (Differences filter) and the app keeps its values unless you click <b>Update</b> on that row (or <b>Update all</b> on a sheet). Blank cells are not compared.</>, <>Updates follow the same rules as the entry&apos;s own page – e.g. only an administrator can change an administrator or the administrator role, and at least one active administrator always remains.</>, <>Sheets can use what earlier sheets add: e.g. a post added on Manpower master can be allocated on Manpower allocation in the same file. If the master row has an error, the allocation row says which row to fix.</>] },
  { path: '/admin/companies', title: 'Companies', steps: [<>Add the companies / legal entities that hold licences (name and short code).</>, <>They are chosen from a list when a compliance record is added or edited.</>], more: [<>A company in use can only be made inactive.</>] },
  { path: '/admin/compliance-requirements', title: 'Compliance requirements', steps: [<>Add categories (e.g. Fire, Lifts, Insurance).</>, <>Under each, add the licences a project may need – issuing authority, Rules / Act and validity.</>, <>They form the checklist used by <b>Add from checklist</b> in the register.</>] },
]

const GENERAL = {
  title: 'Using the app',
  steps: [
    <>The menu at the top runs Calendar, Dashboard, Footfall &amp; parking, Outsourced manpower, Equipment status, PPM and Compliance. Each module's menu holds its Daily entry, Dashboard and Reports (PPM: PPM schedules, Breakdowns &amp; servicing, Dashboard).</>,
    <><b>+ New entry</b> at the top right opens today's forms.</>,
    <>Press the <b>?</b> at the top right again to hide help.</>,
  ],
  more: [STRIP],
}

/** Help for a page: the most specific matching entry, else the general help. */
// The view a page shows when the address names none (PPM schedules: Year planner, or the Schedule list on phones)
const DEFAULT_VIEW = { '/maintenance/schedules': () => defaultScheduleView() }

export function helpFor(pathname, search = '') {
  const view = new URLSearchParams(search).get('view') || DEFAULT_VIEW[pathname]?.() || null
  const hits = PAGE_HELP.filter((h) => pathname.startsWith(h.path) && (!h.view || h.view === view))
  hits.sort((a, b) => (b.view ? 1 : 0) - (a.view ? 1 : 0) || b.path.length - a.path.length)
  return hits[0] || GENERAL
}
