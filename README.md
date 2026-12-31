# Facility DSR – calendar-style Daily Status Reports

A web app for the three daily status report (DSR) forms, for multiple malls. All data is entered manually, one date at a time.

1. **DSR – Mall Footfall & Parking Collection**
   - Opens as the paper sheet (UNIT / title / DATE header, then FOOT FALL, 2 WHEELER, 4 WHEELER, TOTAL and DATA RATIO WITH, with ANALYSIS NOTE OF ANOMALY below).
   - The selected date is an entry row. After saving, it joins the month's saved entries as a date-wise report with a month TOTAL row.
   - **Edit entry** reopens a saved row.
   - TOTAL and DATA RATIO columns are calculated from the entered figures.
2. **DSR – Outsourced Manpower**
   - Services and posts come from the **Manpower master** and are assigned per mall with planned MP (*Mall configuration*).
   - A mall's form shows only its own posts.
   - Per-shift counts (G, A, B, C) and absent are entered manually.
3. **DSR – Equipment Status**
   - The rows are the equipment assigned to the mall.
   - Every field is entered for each date: Total No's, S, U/S, U/S from, reason/remarks and target date.
   - Total No's starts with the configured value, and you can change it.
   - Nothing is copied from earlier days.

## AMC / PPM maintenance

The **Maintenance** section of the menu has five pages:

| Page | Purpose |
|---|---|
| **Maintenance jobs (Calendar)** | The daily calendar shows a red maintenance chip on days with jobs not done. Click it, or pick **Maintenance jobs** from a day's menu, to list that day's jobs and the mall's overdue jobs, open a job and fill its PPM form, **Schedule servicing** or **Report breakdown**. The PPM KPI cards (overdue, due this week, waiting for me, done this month, 90-day compliance) and the overdue job list are on the **Dashboard**. |
| **Breakdowns & servicing** | Report a breakdown (priority, target date), or book an extra servicing outside the plan for today or a future date. |
| **PPM schedules** | One schedule per equipment unit (e.g. DG #1 – units are created automatically from each mall's equipment quantities in Masters → Mall configuration): frequency, start/end date, assigned user, AMC vendor, checklist, and the unit's actual name (e.g. Cummins 500 kVA – the bulk upload Title column), shown behind an **i** icon on the schedules list, the year planner (printed under the equipment), the equipment entry sheet and the equipment status report (all units of an equipment, one per line). Schedules and their jobs are named by frequency, e.g. *Monthly PPM*. The units always match the equipment allocation: lowering a quantity (e.g. DX Unit 35 → 31) or removing the equipment from the project switches the extra units (#32–#35) off – they leave the year planner, PPM schedules, PPM calendar and the **i** lists, their done jobs stay in history, and they come back with their schedules if the quantity is raised again. This is re-checked when Project configuration is saved or copied, after a bulk Equipment allocation upload and at every backend start. A day's *Total No's* in the DSR / past data upload is only that day's figure and never creates units. |

**Due dates (financial year):**
- Weekly: Sunday.
- Monthly: last day of the month.
- Quarterly: 30 Jun / 30 Sep / 31 Dec / 31 Mar.
- Half-yearly: 30 Sep / 31 Mar.
- Yearly: 31 Mar.

A service can be done any time within its period and becomes overdue after the due date.

**Daily calendar alerts:** an open job appears as a red maintenance alert on its due date in the daily DSR calendar and on the Daily entry pages for that date. Once the PPM form is filled, the alert disappears.

**PPM form:**
- Fields: date of service, performed by (technician or vendor), result (OK / issue found / partial) and remarks.
- **Photos are optional**, up to 6 per job, and can also be added to a completed job later (**Add photos**). Photos are compressed in the browser and stored under `backend/instance/uploads/` (change with `UPLOAD_DIR`).
- Only the **assigned user or an administrator** can complete a scheduled PPM job.
- Maintenance managers can **skip** an occurrence (with a reason) or **reopen** a completed job.

**Permissions** (Roles page): *View*; *Do jobs* (complete assigned jobs, report breakdowns, book servicing); *Manage* (schedules and the year planner).

**PPM schedules page** has three views: *Schedule list*, *Year planner*, and *Monthly PPM sheet*.

**Schedule list:**
- **Projects:** it shows the schedules of all your projects at once. The header project picker is hidden on this view; a **project filter** (all / a segment / single projects, kept in the address as `?malls=`) takes its place. The year planner and monthly sheet stay one project at a time with the picker.
- **Search:** a search box (every word must match – equipment, system, schedule, vendor, person or project, e.g. "dg 2").
- **Filters:** **System**, **Assigned to** (or Unassigned), **Status** of the oldest outstanding job (Overdue, Due, Scheduled, Done – nothing outstanding, Inactive) and the frequency tabs.
- **Clear filters** and an "n of N schedules" count.
- **Rows:** with several projects, rows are grouped by project and system (e.g. "RVM · Electrical").
- **New PPM schedule:** asks for the project (it starts with the filtered project, or the one picked in the header). The API `GET /api/maintenance/schedules` accepts `mall_id`, `mall_ids=1,2` or neither (all your projects).

**Year planner** looks like the paper PPM calendar:
- 52/53 week columns for the financial year, with month and day numbers across the top.
- Assets are grouped by system.
- Each job is marked with its frequency letter: W, M, Q, H or Y.

**Year planner on phones** (≤ 640 px): the same week grid, filled the same way, in a compact form so the weeks fit the screen.
- **Header:** only the month row and the week row (tap or hover a week number for its dates). The title, logo block and Monday–Sunday day rows are left out.
- **Left columns:** a narrow pinned equipment column (names wrap onto two lines) and the frequency as a letter (W/M/Q/H/Y) on every row. There are no merged frequency cells and no per-row shadows; the grid scrolls in its own layer, so pinned cells draw cleanly while scrolling.
- **Opening position:** the grid opens at the current week.
- **Scrolling:** the grid's scroll area fills the screen above the bottom menu, so rows are not cut off partway down. Rows slide under the header with a soft shadow, and the current system's name (ELECTRICAL, HVAC …) stays pinned under the header.
- **While planning:** the Frequency and Assigned-to pickers scroll with the weeks so they do not cover them.
- **Laptops:** they keep the full paper layout.

**Year plan in Excel** (Year planner → **Download sheet** / **Blank template** / **Upload sheet**, like the Daily entry sheets; `app/ppm_plan_sheet.py`):
- **Download sheet:** gives the FY plan in the planner's own layout: title, AmbujaNeotia block, MONTH & YEAR / WEEK / Monday … Sunday rows, then per system a heading row (its ASSIGNED TO box is the system's default person) and one row per equipment: SL No, SYSTEM (the system heading repeated on each row - information only), EQUIPMENT DETAILS, FREQUENCY, ASSIGNED TO and one column per week. The sheet is filled with the selected project's current plan (planned weeks show the frequency letter Y / H / Q / M); a "How to fill in" sheet explains it. Both downloads are also available while editing the plan.
- **Blank template** (`/maintenance/ppm-plan/template.xlsx?fy=`): one template for **every project** - only the title, the calendar header (months, weeks, days of the FY) and the column titles **PROJECT CODE | SL No | SYSTEM | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | weeks**, with empty yellow rows; no project, equipment, people or plan in it. Users fill one row per equipment (one file can hold several projects; an equipment can have two rows with different frequencies, which adds a second schedule). On upload each row is matched to that project's existing equipment (name as in Masters → Project configuration; spaces and # do not matter); unknown project codes, projects the user is not assigned to, unknown equipment (with close-name suggestions), a SYSTEM that does not fit, a missing frequency or a wrong letter are errors. Equipment not in the file keeps its plan; the template cannot stop a PPM (do that on the planner). All projects in the file are saved together or not at all, one audit entry per project.
- **Filling it in:** type only in the yellow boxes. Pick the Frequency and Assigned to from the drop-downs and type the frequency's **first letter** in one week of every period - **Y** yearly, **H** half-yearly, **Q** quarterly, **M** monthly; a right letter turns blue (in the blank template a letter that does not fit the row's frequency turns red). A letter that does not match the frequency is refused on upload. 0 or blank means not planned; in the project sheet other marks from older files (1, x) still count. Weekly needs no marks. Weeks of jobs already recorded show the frequency letter on green (done) or grey (skipped) and cannot be changed from the sheet; plain grey boxes (weeks before a schedule starts, the weekly W) are information only. Sheets downloaded before the SYSTEM column was added still upload.
- **When:** Download sheet works any time, for any year. **Upload sheet** is only for the **next** financial year's plan. It opens on 1 Jan (when planning for that year opens) and closes when the current year ends on 31 Mar, and the uploaded plan takes effect from that next FY. The server refuses other uploads; outside that time the button is greyed out with the reason. **Administrators** (super admin) can upload any time, for the current financial year or a later one; after the 1 Jul lock a reason is required (audit log) and weeks already done or skipped stay as they are.
- **Upload sheet:** first shows per equipment what saving would do (New / Changes / Removed / Error, with the Excel row), using exactly the same checks as Save plan (one week per period, every period planned, a person to do it …). Nothing is saved while any row has an error. 
- **Saving:** saves through the same code as the planner (audit action `ppm_plan_uploaded`, or `ppm_plan_changed_after_lock`). The sheet only uploads for its own project and FY.
- **Rights:** downloading needs the maintenance view right; uploading needs the right to plan.

**Planning the year** (*Plan the year*):
- Pick a frequency per asset, then click one week in every period:
  - monthly: one week per month;
  - quarterly: one per quarter;
  - half-yearly: one per half-year;
  - yearly: one week in the year;
  - weekly schedules run every week automatically.
- A second week in the same period is refused. Periods still missing a week are shaded amber.
- **Repeat** fills the missing periods with the same week position. **Copy FY** copies last year's weeks.
- Each system can have a default assignee, which you can override per asset.

**Planned job dates:**
- A planned job is dated the week's Monday (1 Apr for the first part-week). It shows on the calendars that day.
- It turns red if not done by that Sunday.
- Years without a plan keep the automatic period-end dates.

**Yearly plan window** (per project):

| Date | What happens |
|---|---|
| 1 Jan | Planning for the next financial year opens. |
| 1 Apr | The plan is due: **Submit plan**, allowed only when every active asset has a frequency (or *No PPM*) and every period has its week. |
| 30 Jun | Last day for changes. From 1 Jul the plan is locked. |

- **After the lock:** only users with *Edit the PPM plan after it is locked* (and administrators) can change it. A reason is required and recorded in the audit log.
- **Late plans:** if a plan is not submitted by 1 Apr, the people responsible are alerted. These are administrators plus users who manage schedules or submit plans for that project. They get:
  - a red banner on the calendar and PPM pages;
  - an email on 1 Apr, then every Monday until it is submitted.
- **Alert start:** `PPM_PLAN_ALERTS_FROM_FY` in `.env` sets the first year to alert for.
- **Copying:** each row has **last yr**, which copies that equipment's frequency and weeks from the previous year. **Copy FY …** copies the whole plan.

**Monthly PPM sheet** lists the month's jobs in week blocks: S.no, Date (day), Equipment, Status, Picture. Clicking a row opens the PPM form. A job turns green when the form is filled (photos optional).
A short part-week at the start or end of the month joins the next or previous week, so every job appears once.

**Excel** (next to Print) downloads the selected project and month as a workbook in the same week blocks. The columns are S.no, Date (day), Equipment, System, Frequency, Assigned to, Status (coloured), Done on, Performed by, Result and Remarks, then **one column per photo** (Photo 1, Photo 2 …, as many as the job with the most photos).
- Each photo is placed **inside its own cell**, shrunk to fit and centred.
- Photos move and resize with their cells; click one in Excel to enlarge it.
- Photos are shrunk to 480 px (Pillow), so the file stays small.
- A photo whose file is missing or unreadable shows a note in its cell instead.
- The workbook prints landscape on A4, fitted to the page width.

## Legal compliance

Replaces the old Contracts & renewals module. It keeps each project's statutory licences, approvals, NOCs and insurance policies (the "Legal Requirement Matrix") with reminders up an escalation ladder. Menu **Compliance → Compliance register / Escalation matrix**; masters **Masters → Companies** and **Masters → Compliance requirements**. Old links (`/renewals`, `/admin/contract-types`) open the new pages. The old contract tables stay in the database untouched, but the app no longer uses them.

- **Companies (master):** the company / legal entity that holds a licence (name and short code). It is chosen from a list when a record is added or edited; it is not a field on projects. A company in use can only be made inactive.
- **Compliance requirements (master):** categories (scope of work, e.g. Fire, Lifts, Insurance) and in each the licences / approvals a project may need, with the usual issuing authority, Rules / Act and validity (one time, N years or N months). Nothing is pre-filled; you add your own.
- **Compliance register:** one record per licence (or per lift, DG set, policy …). Each record has:
  - project, company, category and particulars;
  - location / block, number of units, licence / registration number, issuing authority, Rules / Act;
  - validity, issue date, expiry date (the expiry can be worked out from the issue date + validity);
  - status and remarks, plus licence copies and other documents (PDF, Word, Excel or images, up to 20 MB each, stored under `instance/uploads/compliance`).

  **Add from checklist** adds several requirements to a project at once (with a count, e.g. 12 lift licences numbered Lift 1 … Lift 12), as "Not obtained" until filled in.
- **Status is worked out, not typed:**

  | Status | When |
  |---|---|
  | Valid | licence in hand, expiry more than the due window away (or a one-time licence) |
  | Due for renewal | expiry within the due window (default 45 days) |
  | Expired | expiry date passed and no renewal applied for |
  | Renewal applied | applied for (date + application no.); shown "– expired" once the old licence runs out |
  | Not obtained | not held yet |
  | Not applicable | needs a reason in the remarks; left out of the compliance % |

  **Renewal applied…** records the application. **Renewed / Licence obtained** keeps the old licence under "Earlier licences" and starts the new expiry date. **Compliance %** = (valid + due + renewal applied before expiry) ÷ applicable records.
- **Escalation matrix (per project):**
  - **Level 1** unit head;
  - **Level 2** compliance team, for all categories or per category;
  - **Level 3** segment head;
  - **Level 4** business head.

  Only people who have the project on the Users page can be chosen. **Who updates** is set per project and can be overridden per category: *Level 1 or Level 2*, *Level 1 only* or *Level 2 only*. Users with the "manage" right can always update. People on the matrix see that project's register even without the view right.
- **Escalation matrix in Excel (project-wise bulk upload):** **Excel template** offers the current matrix (all projects or the selected one) or a blank template. **Upload matrix** reads it back. It is for compliance managers and users with *Projects, masters and project configuration* - only for their own projects.
  - **Escalation matrix** sheet: one row per person – *Project code, Level (1–4), Category (Level 2 only; blank = all categories), Username*. The Name column is for reading only.
  - **Who updates** sheet: *Project code, Category (blank = whole project), Level 1 / Level 2 / Both*.
  - The **Lists** sheet (projects, categories, usernames with their projects) feeds the dropdowns.
  - Each sheet **replaces its part of every project listed on it**:
    - a project on the matrix sheet gets exactly the people listed for it;
    - a project on the Who updates sheet gets exactly those settings (no whole-project row = Both);
    - projects not on a sheet keep that part as it is.
  - The upload is checked first, and shows each project's changes as *before → after*. Every row must be correct, or nothing is saved.
  - Rows are refused for: unknown projects, users or categories; inactive users; users without the project; a category on a level other than 2; and duplicates.
  - Each changed project is written to the audit log.
- **Reminder ladder (same for every project):** days before the expiry date per level (default L1 and L2: 45/30/15/0; L3: 45/30/15; L4: 15/0) and a repeat after expiry (default every 7 / 7 / 15 / 30 days).
  - Once a renewal is applied for, the before-expiry reminders stop; after expiry only Levels 1 and 2 keep getting the repeats.
  - If Level 1 or 2 is empty, their reminders go to the project's compliance managers (else its administrators). An empty Level 3 / 4 is logged as "nobody".
  - The scheduler checks every 10 minutes. Each reminder is sent **once**; reminders more than 3 days late when a record is entered are logged as skipped. Each person gets one email per round listing their licences (or the daily digest, at the time set in Email reports → Automatic notifications), plus an in-app notification per licence (the bell).
- **Legal requirement matrix (Excel):** a button on the register downloads a summary sheet plus one "LEGAL REQUIREMENT MATRIX (project)" sheet per project, grouped by category, "Status as on" today. It can also be emailed automatically: tick **Legal Requirement Matrix** in Administration → Email reports (e.g. a monthly schedule to the segment and business heads). The email shows a per-project summary and the expired / due list.
- **Dashboard → Legal compliance:** KPIs, a projects × categories grid (green / amber / red / NA) and the list of what needs attention. The live strip shows "Licences due / expired".
- **Rights (group "Legal compliance"):**
  - *View the legal compliance register of your projects*;
  - *Manage legal compliance of your projects*: add / edit records (add, edit, renew, documents, Excel upload of the register) and the escalation matrix - only for the projects assigned to the user on the Users page. It does **not** include the masters or deleting records.
  - *Delete legal compliance records of your projects*: deleting a whole record (with its history and documents) - only for the user's own projects. Ticking it also ticks Manage and View. Removing a single document from a record stays with whoever can edit the record.
- **Compliance masters** (companies, compliance categories & requirements) and the **reminder ladder** (one setting for every project) need *Projects, masters and project configuration* (group "Setup & administration"); that right also lets a user change the escalation matrix of their own projects. Standard roles: Mall Manager view + manage; Facility Engineer and Management Viewer view.
  - Until Dec 2026 *Manage legal compliance* also gave the compliance masters and the reminder ladder. From the Dec 2026 update it does not; give *Projects, masters and project configuration* to anyone who should still edit them. No rights are added or removed in the database.
  - Until Dec 2026 *Manage legal compliance* also let a user delete records. From the Dec 2026 update only *Delete legal compliance records of your projects* (and administrators) can; nobody is given it automatically - tick it on the roles / users who should delete.
- **Record ID:** every record's number, shown in the register's ID column, in the record's window title and in the CSV; searching "102" or "#102" finds it.
- **Excel upload of the register** (Compliance register → *Excel template* / *Upload register*; right *Manage legal compliance*, your own projects only):
  - *Excel template → With existing records* (the chosen project, or all of yours) or *Blank template*: Instructions, the "Legal compliance register" sheet (dropdowns for project / company / category / validity / stage, date and number checks, a calculated "Status today" preview that is not uploaded) and a Lists sheet with the requirement names.
  - **Record ID filled = that record is updated; Record ID blank = a new record.** On an existing record a blank cell keeps its value; nothing is ever deleted.
  - Unknown projects, companies or categories are rejected (add companies and categories under Masters first). A Record ID used on two rows, a Record ID of another project, or the template's example row is an error.
  - Blank expiry = issue date + validity − 1 day (as in the form). New records take authority, Act and validity from a requirement of the same name.
  - The file is checked first (New / Will update / Unchanged / Error per row, with the changes listed); **Save** stores every row in one go, only when no row has an error. Each added / updated record is in the audit log, plus one "Compliance register uploaded" entry.
  - Not in the sheet: documents, earlier licences, the escalation matrix. The old Excel matrices are not imported (a one-time converter can be added).

## Roles & rights

Rights are feature-level. On **Roles & permissions** each role ticks any of about 25 rights, grouped in the top bar's order (since Dec 2026; only the order and group names changed, so roles keep their rights and older Roles sheets still upload):

| Group | Rights |
|---|---|
| Dashboard & comparison | dashboard, project comparison |
| Footfall & parking · Outsourced manpower · Equipment status | view / enter for each form |
| PPM (AMC / maintenance) | view, fill PPM forms, report breakdowns, skip/reopen, schedules & planner, submit plan, edit plan after lock |
| Legal compliance | view, manage, delete records |
| Masters | projects & masters, bulk upload, past data (Excel) |
| Administration | users, roles, audit log, email reports, alert control centre, AI assistant, system & data |

**How rights work:**
- On **Users**, any person can be given **extra rights** on top of their role.
- The server enforces every right; the menu and buttons follow it.
- Someone who manages users or roles can never hand out rights they do not hold, or change administrators.
- Roles from older versions are converted automatically.

## Data entry aids

**Keyboard** (on every entry sheet: the daily forms, the weekly manpower sheet):

| Key | Moves to |
|---|---|
| **Enter** | next row, same column (Excel-style) |
| **Shift+Enter** / **↑** | row above |
| **↓** | row below |
| **← / →** | previous / next box in the row |
| **Tab** | next box |

Enter no longer saves a form by accident.

**Focus highlight:** the box you are typing in grows. Its row and, on the weekly sheet, its day and shift headers are highlighted.

**Manpower sheet editing (Daily entry):** one day is open with full-size boxes. The other days fold into a single "Present" column; click one to open it.

**Help for new users:**
- **Help mode (the ? button at the top right, next to the theme button):**
  - Pages are clean by default. Pressing **?** opens a help panel at the top of the open page with three parts:
    - **How to use this page** (steps);
    - **Good to know** (keyboard keys, back-dating locks, download / upload sheets, drafts …);
    - **Words on this page** (the meaning of every short form used there).
  - It also shows the small **?** marks next to short forms on the sheets (DSR, NO's, Free no, the ratio columns, G / A / B / C / Abs, Plan, Actual, MP, S, U/S …) and next to PPM / AMC. Hover, tap or click one to see its meaning.
  - Pressing **?** again, or **Hide help**, returns to the clean page.
  - The choice is remembered per browser and follows you from page to page. Help is never printed.
  - Every page has help (entry forms, calendar, dashboard, reports, maintenance views, compliance, account and the admin pages); a page without its own text gets general help.
  - Where the text lives: page help in `frontend/src/lib/pageHelp.jsx`, meanings in `frontend/src/lib/glossary.js`.
- **Footfall blank boxes:** pressing Save on a date that has some figures but also blank boxes lists the blank ones and marks them in amber. You can **Go back and fill** them, or **Save, blanks = 0**. A row with every box filled saves straight away.
- **Manpower fill buttons** (for the open day): **Copy yesterday** (*Copy previous day* when the open day is not today) copies the latest saved day in the 7 days before it. **Actual = Plan** types the planned manpower as Actual. Both fill only posts that are still blank, never what was typed. The usual G + A + B + C + Abs = Actual check still applies before Save.
- **Breakdown / extra servicing form:** a **Find the equipment** search above the asset list. Every word typed must match the name or category (e.g. "dg 2"), and a single match is selected automatically.
- **Login page:** a line tells users who forgot their password, or are locked out, to ask their administrator.
- **Dashboard:** *Equipment availability* is coloured by its own value (95% or more green, 85% or more amber, otherwise red). The number of overdue repair targets is shown on hover.
- **Clickable KPI cards:** every KPI card opens the records behind it, filtered.
  - **Dashboard footfall / manpower / equipment cards** open that module's report for the Dashboard's projects and dates (`?malls=&from=&to=`). A card about one day (busiest, quietest, best collection, lowest attendance, most U/S) opens that day; *Lowest project* opens that project. Equipment cards open *Status on date* for the latest reported day, with `?only=down` (Only unserviceable ticked), `only=overdue` or `only=notarget`. *Lowest service* cards cannot narrow by service, so they open the period (manpower) or the unserviceable list (equipment).
  - **AMC / PPM cards:** Overdue / Due this week open the Schedule list with that status (`?view=list&status=`). *Waiting for me* opens it with the new **Due or overdue** status and the user as Assigned to. *Done this month* / *PPM compliance* open the Monthly PPM sheet (`?show=done`), *Open breakdowns* the breakdown list. When the Dashboard has one project picked, those switch to it.
  - **Legal compliance cards** open the Compliance register with that state (`/compliance?state=expired|due|applied|missing|valid`).
  - **In place:** on the Compliance register and the Monthly PPM sheet the cards filter the page itself (click again, or *Show all*, to clear). The Monthly PPM sheet's Done / Open / Overdue cards show only those jobs.

**Unsaved work:**
- Leaving a page with unsaved entries asks first. This covers menu clicks, the Back button, changing mall or week, and closing the tab.
- The weekly sheet and the PPM planner also keep a **draft in the browser**. The draft survives leaving the page or a power cut, and is offered for *Restore* next time.

## Report entry & period reports

- **Outsourced manpower** (Daily entry): **Enter / edit** makes the G/A/B/C/Abs cells of the ticked days editable.
  - Only days within your role's back-dating window can be edited.
  - Each changed day is saved as that day's DSR, all at once, with the audit trail and stale-data check of the daily form.
- **Equipment status → Period report**: Weekly / Monthly / Quarterly / Half-yearly / Yearly (financial-year periods).
  - Figures are never summed. Each column is a day's DSR exactly as entered: Total / S / U/S per equipment.
  - **Weekly / Monthly:** one block per date.
  - **Quarterly:** one block per week. **Half-yearly / Yearly:** one block per month. Each block uses the last report in that week or month ("as of" date shown).
  - ▲ / ▼ mark more or fewer U/S than the previous column. Hovering a cell shows the reason and target date.
  - Below the table: an availability row per column, the list of equipment unserviceable at period end, charts per date, and system cards. CSV and print are available.

## Scheduled email reports

**Administration → Email reports** sends consolidated DSR reports automatically.

**Each email report sets:**
- **When:**
  - daily (previous day, or same day);
  - weekly (previous Mon–Sun);
  - monthly (previous month);
  - yearly (previous financial year, Apr–Mar);
  - at a chosen time (server local time).
- **Reports:** Footfall & parking, Outsourced manpower, Equipment status, AMC / PPM maintenance.
- **Projects:** all projects (including ones added later), or a chosen set, grouped by segment.
- **To / CC** recipients, an optional subject, and whether to attach Excel.

**Each email contains:**
- An HTML summary per project.
- An **Excel workbook** in the organisation's DSR layout:
  - **DSR-Equipment:** equipment × projects, with Total NO's / S / U/S / U/S Frm and the reasons.
  - **DSR PARKING:** date × project, with ratios and anomaly notes.
  - **DSR OSMP:** posts × projects, with G / A / B / C / Abs. These are daily actuals, or the daily average for a period.
  - **PPM:** compliance and the list of overdue jobs.

Projects are grouped by their **segment**, which you set on the **Masters → Projects** page.

**Masters → Segments** is the segment master. It starts with Malls, Business Parks, Residentials and Outsource, plus any segment a project already uses. There you can:
- add a segment with **+ Add segment** (names are unique, ignoring capitals). You can also pick **+ New segment…** in the Segment dropdown of the Projects form, which creates it when you save the project;
- rename one: its projects move with it, so reports keep grouping them;
- set the order with the ↑ ↓ arrows, which is the order of the groups in the consolidated email and Excel reports;
- tick **Footfall & parking** for segments whose projects keep it. It starts ticked for Malls only. Projects in other segments (business parks, residentials …) have only Outsourced manpower and Equipment status: no footfall entry, register, dashboard module, calendar or ticker item, alerts, or footfall section in the emailed and all-projects reports. Footfall already saved stays in the database and comes back if you tick it again. On the footfall pages the mall switch lists only malls;
- deactivate one, which hides it from the Projects form while projects already in it keep it;
- delete one, which is allowed only when no project uses it.

At least one segment must stay active. Bulk upload accepts any segment in the master (typed in the template; the column note lists the active ones). A factory reset restores the four default segments.

**On the page you can also:**
- **Send now**, to everyone or to one test address;
- download the **Excel** for any schedule;
- **send a test email**;
- see the **delivery history** of every email (automatic, send-now and test). Every send is also in the audit log.

**How sending works:**
- The backend checks for due emails every 30 seconds (`SCHEDULER_INTERVAL`). Each run is claimed in the database, so an email is never sent twice.
- If the server was down at the scheduled time, the missed email is sent once on the next start.
- Alternative for Windows Task Scheduler: `python manage.py send-reports` sends whatever is due. `--id N [--to you@x.com]` sends one schedule now.

**Mail server** is set in the app: **Administration → Email reports → Mail server → Set up / Change**.
- Fields: SMTP host, security (STARTTLS 587 / SSL 465 / none), port, user name, password, sender address and name,
  timeout, and the app address used in email links (blank = `APP_BASE_URL` / the site address).
- The password is stored **encrypted** with the app's secret key (`SECRET_KEY`, or the key kept in the data folder) and
  is never sent back to the browser or written to the audit log. Leave it blank when saving to keep the saved one.
  If the secret key ever changes, enter the password again.
- Changes apply at once – no restart. Use **Send test email** to check.
- Only users with access to every project can change it (it covers every project).
- The old `SMTP_*` lines in `backend/.env` are **not used for sending**. While no mail server is set in the app,
  the page offers **Copy them from .env** (a one-time copy, password included).

**Automatic notifications** (same page) – every email the app sends by itself has its own controls:
on / off, bell / email / both, send time (and weekday for weekly ones), and extra CC addresses.

| Notification | Default (= the earlier behaviour) | Button in the email opens |
|---|---|---|
| Missed & half-filled entry alerts | as set in Alert control centre (off until switched on) | Daily entry with those days ticked, for that project |
| Legal compliance renewal reminders | on, bell + email, from 00:00 | the licence in Legal compliance (several: a table with a link per licence) |
| Legal compliance daily digest | on, email, 08:00 (only while reminders go by email) | Legal compliance, one link per reminder |
| PPM year plan not submitted | on, email, first day after 1 Apr then Mondays, from 00:00 | that project's Year planner for the FY |
| Scheduled DSR reports | per report (Active, time / day, To, CC) | each included report for the same period |

Each email states what it is about (project, report or licence, dates, days late / left, escalation level), what to do,
why the person receives it, and has a button plus the plain link. Links carry `?mall=<id>`, which switches the
project picker to that project (when the user has it); after sign-in the user lands on the linked page.

## Assistant (bottom-right corner)

Every signed-in user has the round **Assistant** button at the bottom-right (above the bottom bar on phones).

**Offline tab** – works without internet or any AI service:
- *How to use this page* – the open page's steps and tips (the same text as the "?" help).
- *Search help* – finds how to do something on any page, plus the meaning of short forms.
- *Build a report* – title; dates (presets or From–To, up to one year); projects; sections; Excel or PDF; **Preview** shows
  the row counts and first rows before **Download**. Per section:
  - **Rows**: each record (equipment, maintenance, compliance), per day / week / month / financial year, or totals for the period;
  - **Split by**: project, category, post / equipment, type, status, assigned person (where it applies);
  - **Columns**: any of the section's figures (e.g. attendance %, availability %, collection, footfall per vehicle).
  Sections and projects follow the user's rights and assigned projects – checked again on the server for every download.
  Footfall leaves out projects whose segment does not keep it (the report says which). Legal compliance shows today's status.
  Excel: an About sheet plus one sheet per section (filters, frozen header, totals row). PDF: landscape, one section per page,
  "Confidential" footer. Every download is in the audit log.

**Online AI tab** – questions in the user's own words ("PDF of manpower attendance last month by project", "Which equipment
is not serviceable this week?"), answered by **Claude** or **Gemini**. Off until set up in **Administration → AI assistant**
(right: *AI assistant settings*; changing it also needs access to every project): API keys (stored encrypted, never shown),
model, which provider is used, whether the AI may read figures, questions per person per day, **Test connection**.

Privacy of company data:
- Project names / codes are replaced by aliases ("Project A") before anything is sent and put back on the server; the company
  name, e-mail addresses, phone numbers and the user's own name are removed.
- The AI reads figures only through two tools that run in the app with the asking user's rights: `get_figures` (totals /
  grouped rows, at most 150) and `make_download` (prepares the download button; the file is built by the app). Never names of
  people, remarks, licence numbers or company names.
- Conversations are not stored on the server (browser memory only, gone after refresh / sign-out); the audit log records who
  asked and which tools ran – not the text.
- Use business API accounts: Anthropic does not train on API data by default; for Gemini use a billing-enabled key.

## Past data from Excel (Masters → Past data, right "Past data (Excel)")

Catch-up of historic data (e.g. 1 April to yesterday) from projects that kept it outside the app. `app/past_data.py`, `routes/past_data.py` (`/api/past-data/<kind>/template.xlsx?from=&to=`, `/check`, `/save`), page `pages/PastData.jsx` (`/past-data`; no project picker - one file for every project).
- **Who:** the right **Past data (Excel)** under Masters on Roles & permissions (since Dec 2026; before that administrators only). It covers all four templates, but only for the user's own projects (Users page); a project code outside them is a mistake. Administrators have it; no other role got it automatically. Someone who manages roles or users can give it only if they hold it.
- **Templates** (kind = `footfall`, `manpower`, `equipment`, `ppm`) are blank: a title, the column titles and yellow rows with only **Date** and **Day** filled in for the chosen range (at most 366 days, not after today). Every row has a **Project code**; one file can hold several projects.
  - Footfall & parking: one row per date - Mall / INOX footfall, 2W / 4W numbers, collection, free, note.
  - Outsourced manpower: per date as many rows as the project with the most posts - Service, Post, G, A, B, C, Abs, Actual MP.
  - Equipment status: per date as many rows as the project with the most equipment - System, Equipment, Total No's (blank = the project's number), S, U/S, U/S from, Target date, Remarks.
  - Monthly PPM sheet: per date a few rows (from the busiest project-week of the last year) - System, Equipment, Frequency, Performed by, Result (OK / Issue found / Partial), Remarks, **Photo 1-6** (file name or path). A row completes that equipment's PPM job of the same planned week / week / month / quarter / half-year / year as its Date; Frequency is needed only when the equipment has several schedules open then.
  - Rows can be inserted; a row with a blank Date takes the date of the row above. Rows with nothing typed are ignored.
- **Upload**: a preview per project + date (PPM: per row) - New / Already saved (skipped) / Mistake. Days already saved and PPM jobs already done or skipped are left as they are. Any mistake blocks the save: unknown or unassigned project code, **footfall typed for a project whose segment keeps no footfall & parking**, a post / equipment not set up for the project, the Daily entry checks (G + A + B + C + Abs = Actual MP, S + U/S ≤ Total, U/S from …), a PPM job that cannot be found or is in the file twice, missing Performed by, a photo not in the chosen folder.
- **Saving**: DSR days in one go through the Daily entry save code (audit entry per day plus one "past data uploaded" entry). PPM: the photos folder is chosen in the browser (or photo files added) and photos are matched by file name (more of the path when two have the same name); jobs and photos are sent in batches of about 35 MB, each batch re-checks the whole file; jobs are completed like the PPM form (done date, performed by, result, remarks, photos). If a batch fails, uploading the same file again saves the rest (saved jobs are skipped).

## Bulk Excel upload (masters & users)

**Masters → Bulk upload** adds new entries from one workbook. A row that already exists is skipped with a warning; when its values differ, you choose per row whether to **update** the app. Nothing is ever deleted.

| Sheet | Matched on |
|---|---|
| Segments | Segment name (footfall & parking Yes / No, order, active) |
| Projects | Code |
| Manpower master | Service + Post |
| Equipment master | Category + Equipment |
| Companies | Company name (code, order, active) – legal compliance |
| Compliance requirements | Category + Requirement (issuing authority, Rules / Act, validity) – legal compliance |
| Manpower allocation | Project code + Service + Post (planned MP) |
| Equipment allocation | Project code + Category + Equipment (total nos) |
| Roles | Role name (description, administrator, backdate days, one Yes / No column per right) |
| Users | Username (role, projects, password) |
| PPM schedules | Project code + Asset name + Frequency (asset name = equipment + unit number, e.g. `DG #1`, made from the equipment allocation; Title = the unit's actual name, e.g. `Cummins 500 kVA`, shown behind the **i** icon; a different Title on an existing schedule shows as Differs with Update. If an asset has two schedules of the same frequency, the Title picks which) |

**Who can use which sheet:**
- The **Bulk upload** right alone covers every master sheet: segments, projects, manpower and equipment masters, companies, compliance requirements and both allocations.
- **Users** also needs the **Users** right; **PPM schedules** also needs the PPM schedules right. The workbook you download only has the sheets you may use.
- Anyone with the **Users** right (with or without Bulk upload) can **bulk upload users**: *Administration → Users → Bulk upload users* opens the same page limited to the Users sheet (other sheets in an uploaded file are ignored). The usual rules apply: only your projects, and no role with rights you do not have.

**Getting the workbook:**
- **Blank template** for new entries. **Export current data** gives the same workbook pre-filled with what exists – change values in it and upload it back, or add rows. Uploading it back unchanged shows every row as *already exists* and saves nothing.
- It includes dropdowns for frequencies, validity and Yes/No, and a column note on every header. **Segment** (Projects sheet) and **Role** (Users sheet) are typed, not picked: their column notes list the current names, and the upload still checks that the typed name exists (any capitals).

**How rows are applied:**
- Rows are matched on the columns above (names in any capitals).
- **No match:** the row is added.
- **Match with the same values:** a warning (*Already in the app with the same values – skipped*); nothing changes. **Blank cells are not compared**, so a row with only the key columns filled always counts as the same.
- **Match with different values:** a warning plus a small table *Column · In the app · In Excel*. The app keeps its values unless you click **Update** on that row (or **Update all N on this sheet**); the preview is re-checked at once, so it shows exactly what the import will save. Click again to keep the app's values.
- Updates use the same rules as the entry's own page, and the Update button only appears when the change is allowed – e.g. only an administrator can change an administrator or the administrator role, the only administrator role keeps its tick, at least one active administrator remains, you cannot deactivate yourself, nobody gives rights they do not have, at least one segment stays active, and changing PPM schedule dates needs the PPM plan to be open for editing. Otherwise the row says why it cannot be updated.
- **Users:** passwords cannot be compared, so a typed password for an existing user counts as a difference – choosing Update resets it (and the preview warns about password resets). Projects that are not yours, and users with projects that are not yours, are skipped.
- **Roles:** only the right columns that are filled are compared; Yes adds a right, No removes it, and rights a right needs come back with it.
- Masters with two levels: a **new** post / equipment / requirement may be added under an **existing** service / category; if the row gives that service / category another order, it is shown as a difference you may update.
- Allocations: an existing allocation is compared on its quantity (planned MP / total nos). **Assigned = No** (a removal) is still an error – use Project configuration.
- Sheets are processed top to bottom, so a project, post, equipment, role or user added in the file can be used on later sheets in the same file; a service / category created by the file can get its order from any of its rows. If a row needs something from an earlier row that has an error, it says so (*… it is on row 5 of the Equipment master sheet, which has an error: fix that row first*).

**Check before saving:**
- Every upload is first checked as a dry run. The preview shows new, updated, unchanged, differing (kept) and error rows per sheet, using Excel row numbers. Filters: Changes, Differences, Errors, All rows.
- The import is **all-or-nothing**: if any row has a problem, nothing is saved.
- Each import is written to the audit log.

## Full backup & restore (Excel)

**Administration → System & data → Backup & restore.** This needs the *System* right and access to every project.
It works the same on SQLite and PostgreSQL, so you don't need `pg_dump`. It can also move data from one database to another (for example a local SQLite copy into Azure PostgreSQL).

- **Download full backup** gives you a `.zip` file containing:
  - `facility-backup-<date>.xlsx`: every table of the app, **one sheet per table**.
    - Row 1 holds the column names; then comes one row per record, with its ID.
    - The **About** sheet shows when and by whom the backup was made, plus the row count of every table.
    - Dates and times are ISO text (`2026-04-01 09:30:00`).
    - Text that a cell cannot hold exactly is stored in parts on the `_long_values` sheet: text over 32,000 characters, text with control characters, and empty text where the column may also be blank.
  - `files/`: the uploaded licence copies and maintenance photos.
  - `README.txt`.
- The backup includes users with their **password hashes**, so everyone signs in as before after a restore. Keep the file safe, because it holds all company data.
- Saved SMTP and AI keys stay encrypted. They only work when the server uses the same `SECRET_KEY`.
- **Restore from backup** works in two steps:
  1. **Check file** reads the whole backup without changing anything. It checks value types, lengths, required values, duplicate IDs and every link between tables (for example user → role or report → project). It then shows the rows per table, in the backup and in the app now.
  2. You type **RESTORE** and your password. The restore then:
     - saves a **safety copy** of the current data and files in `BACKUP_DIR` (default `<data folder>/backups`; the last 5 are kept, listed on the page and downloadable);
     - **replaces everything** in one database transaction: every table is emptied and refilled with the same IDs, and PostgreSQL ID counters are moved past them. If the database refuses anything, nothing is changed;
     - replaces the uploads folder with the `files/` from the ZIP. If you upload only the `.xlsx`, the current files are kept.
- After a restore you stay signed in if your account and password are the same in the backup. Otherwise you are taken to the sign-in page.
- Do not edit a backup workbook. The IDs tie the sheets together, and an edited link is refused at the check.
- A backup from an older app version restores too: missing tables stay empty and missing columns take their defaults. A backup from a newer version is refused.
- The largest restore upload is set by `BACKUP_MAX_MB` (default 2048). Downloads, restores and safety copies are written to the audit log.

## Branding & dark theme

- **Logo:**
  - The Ambuja Neotia logo appears in the sidebar, on the sign-in page and at the top of printouts.
  - It is vector-traced from the official artwork (`frontend/src/components/Brand.jsx`), with the brand-orange "i" (`#F7941D`). The favicon is the orange "i".
- **Theme:**
  - Switch themes with the sun/moon button in the top bar (Light ↔ Dark), or **user menu → Appearance**.
  - The choices are **Light**, **Dark** and **Dim**, a softer blue-grey version of Dark that is easier on the eyes in long sessions. Dim is `data-theme="dark"` plus `data-tone="dim"`, so every dark-theme style applies to it, and only the greys and text are softened.
  - The old **System** choice (follow the computer's setting) has been replaced by Dim. A browser that had System saved, or nothing saved, opens in Light.
  - The choice is remembered per browser and applied before the page paints (`public/theme-init.js`).
  - Charts switch to colours validated for the dark surface. Printouts always use the light sheet.

## Enterprise features

| Area | What's included |
|---|---|
| **Authentication** | Signed bearer tokens with a configurable lifetime. Changing a password invalidates existing sessions. Sign-out is logged. |
| **Password policy** | 8+ characters, letters and numbers, must not contain the username. The default admin and any password set by an administrator are temporary: the user must change them at first sign-in. Apart from that one change, users cannot change their own password – there is no "Change password" on My account and the server refuses it; only users with the **Users** right set or reset passwords (Administration → Users). |
| **Account lockout** | After 5 failed sign-ins (configurable), the account is locked for 15 minutes. Admins can unlock it from **Users**. |
| **Authorisation** | Role-based permissions per form (view / edit), dashboard access, a back-dating window, mall-wise access, and admin-only masters. All of it is enforced on the server. |
| **Mall access** | Every user – Administrators and Super Admins included – works only with the malls ticked for them on the Users page: data, reports, dashboard, legal compliance, maintenance, alerts and the admin pages (users, malls, mall configuration, bulk upload, email reports, audit log). With one mall there is nothing to choose (no mall picker or project filter); with several, the filters list only those. A mall you create is assigned to you. Users with malls outside yours are hidden and can't be changed by you, and you can only give your own malls. Company-wide actions (clearing all malls, full reset, “All projects” email schedules, Alert control centre settings) need access to every mall. |
| **Audit trail** | Records every sign-in and failed attempt, lockout, report submission and edit (field-level before/after), master change, mall configuration change, user and role change, data clear and reset. You can search, filter, page through and export it to CSV (**Audit log**). |
| **Data integrity** | Optimistic locking: if two people edit the same report, the second save is rejected with a "reload latest" prompt instead of silently overwriting. Planned MP is saved with each report. Master items used in reports are deactivated rather than deleted. Validation runs on both client and server. |
| **Data operations** | **System & data** page: record counts and environment. **Clear report entries** (all malls – needs access to every mall – or one of yours). **Full reset** (reports, malls, masters, configuration and all other users; default masters are re-created; roles and the audit log are kept). Both need you to type a phrase and enter your password. |
| **Security headers** | CSP, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy, HSTS (production + HTTPS), and no-store caching on the API. |
| **Operations** | Rotating log files (`backend/instance/logs/app.log`) with a log line per request. `/api/health` checks the database. The Waitress production server (`python main.py`) runs on Windows and Linux. Existing databases are migrated automatically when new columns are added. |
| **Frontend** | Code-split routes, an error boundary per screen, session-expiry handling, and print-friendly reports. |

Other features:
- A calendar with month-completion cards, a "today" shortcut and per-form status on every day.
- **First page:** the Dashboard for people with the Dashboard right, otherwise the Calendar (`/calendar`). Older `/?m=…&jobs=…` calendar links still open the Calendar.
- **Top bar** (since Dec 2026), left to right: **Calendar · Dashboard · Footfall & parking · Outsourced manpower · Equipment status · PPM · Compliance · Masters · Admin**.
  - Footfall & parking, Outsourced manpower and Equipment status each open a menu with **Daily entry · Dashboard · Reports**; PPM has **PPM schedules · Breakdowns & servicing · Dashboard**.
  - A module's **Dashboard** opens the Dashboard on that module (`/dashboard?module=footfall|manpower|equipment|maintenance`) and highlights the module's tab; the **Dashboard** tab opens the module used last and also reaches Project comparison and Legal compliance.
  - **Past data (Excel)** (right *Past data (Excel)*) is under **Masters**, after Bulk upload.
  - Each menu item shows only with its right (a module's Dashboard needs the Dashboard right and that module's right); a menu left with one page opens it straight away.
  - **Phones:** bottom bar **Entry · Calendar · Dashboard · PPM · More** – Entry lists today's forms, More holds every menu in the top bar's order.
  - Mall comparison opens from the **Dashboard | Mall comparison** tabs at the top of the Dashboard (shown with the comparison right and 2+ malls); people without the Dashboard right still find Mall comparison in the menu.
- **Daily entry** forms (in each module's menu, and **+ New entry**): Footfall & parking, Outsourced manpower and Equipment status each open their form directly at `/entry/<form>` (links may add `?date=YYYY-MM-DD`; the page then keeps the open date and ticked days in the browser history, so the address stays clean and Refresh / Back still work). There is no date header: the bar above the day wheel shows the days ticked, "n of m submitted", ‹ This week › (previous / next week; month for footfall), Whole month, Today only and Clear, above a scrolling day wheel for the whole month showing which days are submitted (green), pending (amber) or upcoming (dashed). Scroll the wheel with the mouse wheel, by swiping, with its edge arrows or with ← →; the chosen day (or today) is centred. A month switcher (‹ Month ›, or click the month name to pick one) browses other months without leaving the open date, and "Back to …" returns to it. Each item is shown only to users who have that form's right.
  - All three forms work on several days at once. Clicking a day in the wheel ticks or unticks it (up to 31). The quick buttons are This week, Whole month, Today only and Clear, and the ticked days are kept in the address (`&days=…`).
    - *Outsourced manpower* opens with the week (Mon–Sun) of the open date ticked. It uses the weekly sheet layout, with posts down the side and G / A / B / C / Abs / **Plan** / **Actual** for each ticked day. Plan is the planned manpower from the master (read-only); **Actual** is the manpower on duty that day, typed each day. **Enter / edit** fills several days in one go: one day is open and the others are folded, Excel keys work, and drafts are kept. For every post, G + A + B + C + Abs must **equal** its Actual MP, since each person on duty is either in a shift or absent; blank shift boxes count as 0 and Actual must be typed. Days saved before Actual existed show Actual = Plan. Short fall stays planned − present. The emailed report (table and DSR OSMP sheet) and the all-projects manpower report also show Plan and Actual. More than Actual turns the post's boxes red, fewer turns them amber, an alert names the posts and days, and Save stays off until every post on every day being saved adds up (the server rejects it too). One Save stores everything, all-or-nothing. The ‹ › arrows beside This week move by a week.
    - *Footfall & parking* opens with the month's filled dates plus the open date ticked, one row per date in the Sample DSR parking layout. **Enter / edit** turns every editable ticked date into a row of inputs, including its anomaly note. TOTAL and the ratios calculate live, and one Save stores every changed date, all-or-nothing; dates left blank aren't saved. The header arrows move by a month.
    - *Equipment status* works like manpower. It opens with the week of the open date ticked; equipment runs down the side and each ticked day sits side by side with Total No's / S / U/S / U/S from. Unserviceable items' remarks and target dates are listed under the sheet, and "Show only unserviceable" filters the rows. **Enter / edit** opens one day with all six boxes (Total No's, S, U/S, U/S from, target date, reason / remarks) while the other days fold to their U/S count; click a folded day to open it. S + U/S above Total No's is highlighted and blocks Save. One Save stores every changed day, all-or-nothing, keeping each day's report notes. The header arrows move by a week. NA marks equipment not configured for the mall on a day it wasn't reported.
  - **Download sheet / Upload sheet** (all three forms, above the sheet): Download sheet gives an Excel file for the ticked days in the same layout, already filled with what is saved; type in the yellow boxes (grey ones are information only, e.g. Plan) without adding, removing or moving rows or columns. Upload sheet reads it back and first shows a preview per date: **New**, **Will replace** (already saved – the audit log keeps both), **Unchanged**, **Empty** (nothing typed – skipped), **Locked** (outside the back-dating window or view-only) or **Error** (the reason, e.g. G + A + B + C + Abs not equal to Actual). **Save** then stores the New / Will replace dates in one go with the same rights, checks, version check and audit log as typing them on the screen; if someone saved one of those dates after the preview, nothing is saved and you upload again. A sheet only uploads on its own form and project.
  - **Calendar** opens these pages. Clicking a day shows a small menu of its forms, with submitted or pending state, plus its maintenance jobs. A form chip opens that form for the date directly. Old `/day/<date>` links redirect to Daily entry.
  - **Enter** and **Edit** are separate buttons on all three forms:
    - **Enter** opens only the ticked days that are empty or half filled. Half filled means saved, but some manpower posts or equipment items have no figures. A saved footfall date is always complete.
    - **Edit** opens only the fully entered days.
    - Half-filled days are shown in **violet** – on the day wheel, the calendar chips (“Half filled”), the day menu, the Today tile and the calendar summary cards – so they stand apart from submitted (green) and pending (amber) days.
    - The button shows how many days it will open. Days of the other kind stay visible but read-only (dimmed) until you Cancel or Save.
- **Alert control centre** (Administration → Alert control centre; right *Alert control centre*, held by administrators): daily alerts about Daily entry days that are still not filled or only half filled.
  - **Who:** active users assigned to the mall whose role can enter / edit that form (e.g. a user with “Enter / edit footfall & parking” for CCHD gets CCHD's footfall alert). Optionally administrators too.
  - **What:** one alert per mall and form listing every missed and half-filled date, repeated each day until the dates are filled. Clicking it opens Daily entry for that mall with those dates ticked.
  - **Choices:** on / off; bell, email or both; the send time; how many days late before alerting (default 2); look back over the last N days (default 30) or only the days each person can still enter (their back-dating window); which forms; whether half-filled days count.
  - **Due today** previews exactly what the next run sends and to whom (people without an email address are marked). *Send today's alerts now* sends immediately; the scheduled run then skips today. Settings changes and manual sends are audited.
  - Half filled = saved, but some active manpower posts / equipment configured for the mall have no figures (a saved footfall day is always complete). Days before a mall was created are never alerted.
- A dashboard with trend, comparison and status charts, each with a table view.
- **Reports**: Footfall & parking, Outsourced manpower and Equipment status. Every report covers the projects chosen in the **project filter** next to the dates:
  - all projects, one or more segments (Malls, Business Parks …), or any mix of single projects (tick boxes, grouped by segment, with search and "only");
  - choosing one project shows just that project.

  The choice is kept in the address (`?malls=1,3`). There are no single-mall report pages any more.
  - **Date-wise sheet** (all three reports) is laid out like the "Sample DSR" workbook:
    - **Footfall & parking:** one row per project under each date, the date merged, with period totals per project.
    - **Manpower / equipment:** one block per date, one after another. The date is merged down the block (written vertically in Excel), services and posts or equipment run down the side, and projects run across, grouped by segment:
      - manpower shows G / A / B / C / Abs per project;
      - equipment shows Total NO's / S / U/S / U/S Frm per project.

      Each block ends with a TOTAL row, followed (equipment) by the U/S remarks. The manpower sheets have no training / incident notes (removed). "NA" means not installed at that project; "Not reported" means no report that day.
    - **Ranges:** Yesterday, Last 7 days, This month, Last 3 months, This FY, Last 12 months, or any From–To of up to **one year (366 days)**.
    - **Paging:** the screen shows a week (manpower and equipment) or a month (footfall) at a time, with Earlier / Later and a page list.
    - **Download Excel** saves the whole range in the Sample DSR layout. A year of equipment for 6 projects takes about 20 seconds; footfall takes a second or two. Print is also available.
  - **Equipment status** has a view dropdown. Status on date, History and Period report work for any project selection: units are added up over the chosen projects, plus a project-wise breakdown. Each has CSV export and print.
    - *Status on date (KPIs):* availability KPIs, service cards, a project-wise status table (click a project to narrow to it) and the inventory sheet. The reason column names the project.
    - *History:* 7 days, 14 days, 30 days, 3 months or 1 year of availability and U/S trends, an equipment × day grid of U/S units, and availability by project per day.
    - *Period report:* weekly / monthly / quarterly / half-yearly / yearly date-wise status, availability by project per date (or week / month), and what is down at period end, per project.
  - Entering manpower for several days (the weekly sheet) is in **Outsourced manpower → Daily entry**. The old `/entry/manpower-week` address opens it.

## Running it

### 1. Configure the database (`backend/.env` or environment variables)

Settings are environment variables. On a PC or office server they can sit in an optional `backend/.env` file (`backend/.env.example` is the documented template); on Azure they are App settings (see **Running anywhere** below). Real environment variables win over the file. Give the PostgreSQL details; when any of `DB_HOST` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` is set, PostgreSQL is used, otherwise a local SQLite file:

```ini
DB_ENGINE=postgresql
DB_HOST=localhost
DB_PORT=5432
DB_NAME=facility_dsr
DB_USER=postgres
DB_PASSWORD=your-password
```

**Automatic provisioning:** every time the backend starts, it:
1. creates the database named in `DB_NAME` if it does not exist (the user needs `CREATEDB` rights; set `DB_AUTO_CREATE=0` to turn this off);
2. creates any missing tables;
3. adds any missing columns to existing tables;
4. creates any missing indexes;
5. seeds the default roles, masters and the `admin` user into an empty database.

Changes are additive only; nothing is dropped. Each change is printed at startup and written to the log. If the database can't be reached, the backend stops with a plain explanation (wrong password, server not running, no permission to create the database, and so on).

To use SQLite instead, set `DB_ENGINE=sqlite`. A full `DATABASE_URL=...` overrides all `DB_*` values.

### 2. Start

```bash
# Backend
cd backend
pip install -r requirements.txt
python manage.py db-check      # optional: connect, create anything missing, show row counts
python manage.py demo          # OPTIONAL demo data (re-runnable: adds only what is missing, never overwrites):
                               #   12 demo projects, 3 per segment (Malls: RVM SKM SNM · Business Parks: EBP TTP CBP ·
                               #   Residentials: LVR GHR PGR · Outsource: HOS MFS CPS - made-up names), given to every
                               #   administrator, each with a manpower and equipment list;
                               #   demo users (password Demo@123): manager / bpmanager / resmanager / osmanager (one per
                               #   segment), security, engineer, compliance, viewer;
                               #   daily reports for every active project from the 1st of this month to yesterday
                               #   (footfall & parking for malls only; today is left open; --days N adds older days);
                               #   maintenance history and the complete, submitted PPM plan of the current FY for every
                               #   project (--ppm-skip CODE,CODE to leave some out);
                               #   legal compliance: 3 demo companies, 8 categories / 16 generic requirements, an
                               #   escalation matrix and a register (valid, due, expired, renewal applied, not obtained,
                               #   not applicable) per demo project; reminders already due are logged as skipped.
python manage.py reset-demo    # DELETES all entries and creates fresh, correct demo entries; asks you to type RESET
                               #   keeps malls, masters, mall configuration, assets, PPM schedules & plans, users and roles
                               #   daily reports for the last --days days (default 30) up to yesterday, following every
                               #   save rule (G+A+B+C+Abs = Actual MP, S+U/S = Total, free <= vehicles); a few missed / half-filled
                               #   days 3-8 days ago (--no-gaps to fill all); PPM jobs done since 1 April with a few overdue;
                               #   breakdowns. The legal compliance register is left as it is.
                               #   Back up first: pg_dump -F c -f backup.dump facility_dsr
python manage.py demo-asset-names  # DEMO / TRAINING DATABASES ONLY: gives every PPM schedule with an empty Title a
                               #   made-up actual asset name (e.g. Cummins C500 D5 500 kVA) for the i icons. On every
                               #   start the app clears old auto-made Titles such as 'Quarterly HRW PPM' (exact matches only).
python main.py                 # START THE APP (standard, fastest): http://127.0.0.1:5000 (+ other PCs on the network)
python run.py                  # only for developing the code: auto-reloads on changes, much slower

# Frontend (development, hot reload)
cd frontend
npm ci                         # installs node_modules exactly from package-lock.json (node_modules is not kept)
npm run dev                    # http://localhost:5173 (proxies /api to :5000)
npm run build                  # production build, served by the backend
```

### Moving existing SQLite data to PostgreSQL

Point `.env` at PostgreSQL, then run:

```bash
python manage.py copy-from-sqlite          # default source: backend/instance/facility.db
```

This copies every table (IDs preserved, sequences reset). It refuses to run if the target already contains report data.

### Production

```bash
cd frontend && npm run build
cd ../backend
# in backend/.env: APP_ENV=production, a long random SECRET_KEY, and the DB_* settings
python main.py                           # Waitress, 8 threads, on 0.0.0.0:5000 (HOST / PORT / THREADS to change)
```

Put it behind IIS, nginx or another HTTPS reverse proxy, and set `TRUSTED_PROXY=<proxy ip>` and `TRUST_PROXY=1` so client IPs in the audit log are correct.

### Look, phones and the installed app

- **Command Deck layout:** a navy top band (Ambuja Neotia logo · Facility Management Software · mall chips · theme · bell · user), module tabs below it with menus for multi-page sections and an orange **New entry** button, and a **live status strip** (`/api/status/today`): today's Footfall / Manpower / Equipment state per mall as F M E chips (green done, amber not filled, violet half filled; click one to open that form for that mall), PPM overdue, licences due / expired and open breakdowns. The strip refreshes after every save and every 5 minutes. Light and dark themes.
- **Fit to screen on scaled laptop screens** (`lib/fitScreen.js`):
  - **When it applies:** a 1920-px screen at Windows scaling 150% (or browser zoom 150%) leaves only 1280 px for the page. Without the fix everything is drawn 1.5× and the header subtitle and date button are hidden. On such desktop screens (mouse, real width ≥ 1700 px, page 1152–1535 px wide) the page is zoomed out so it looks like the same screen at 125%.
  - **When it does not apply:** phones, tablets, laptops at 100% and 4K at 200% are not touched.
  - **Per-user choice:** each user can choose **Size on this screen → Fit screen / Larger** in the account menu, saved per browser. The choice appears only on screens where fit to screen applies.
  - **What the fix adjusts:** the 1280 / 1200 px breakpoints are switched off while zoomed (class `fit-zoom`), and chart hover, the "?" tips and the calendar menu correct for the zoom.
- **Day strip (Daily entry):** each day shows its state three ways – colour, a symbol (✓ submitted, ◐ half filled, ! pending) and a coloured bar along the bottom – with stronger colours in the dark theme and a legend under the strip. Ticked days keep a blue outline and tick badge.
- **Calendar on phones (≤ 640 px):** a **Month / List** switch, remembered on the phone; tablets and laptops keep the full calendar with chips.
  - **Neighbouring months (phones and laptops):** like a calendar app, the weeks of the 1st and the last day are filled with the previous / next month's days, faded (laptops label the first one, e.g. "1 DEC"). Click or tap a faded day to switch to that month. On phones, switching keeps the calendar where it was on screen.
  - **Phone Month view:** it also has ‹ Month › buttons just above the grid.
  - **Phone List view:** one month at a time: **Previous month: …** at the bottom, and **Next month: …** at the top for past months.
  - **Code:** the phone views are in `frontend/src/pages/CalendarPhone.jsx`, loaded only on phones.
  - **Month:** a roomy grid where each day shows its date and one dot per report (green submitted, violet half filled, amber pending, hollow upcoming), plus a red square for maintenance jobs (hollow = planned). Tap a day for the usual menu of its reports and jobs.
  - **List:** one card per day, today first and then going back. Each card shows every report with its state; tap a row to open that form. A fully submitted day folds to "All 3 reports submitted" with quick buttons, and maintenance jobs due show as a red row. Days later in the month with jobs are listed under **Coming up**.
- **Phones (≤ 900 px):** the module tabs give way to an app-style **bottom bar** (Entry · Calendar · Dashboard · Maintenance · More, with bottom sheets). List tables (users, jobs, compliance records, audit …) turn into stacked cards (`lib/stackTables.js`); entry sheets and reports keep their grid and scroll sideways. Inputs use 16 px text so iPhones do not zoom.
- **Installed app (PWA):** `manifest.webmanifest` (name, icons, shortcuts to the three Daily entry forms and the Calendar) and `sw.js`. It opens full-screen from the home screen or desktop, with its own icon and navy title bar. Pages load from the cache, so the app opens even without internet: it uses the last signed-in session and shows "You're offline". Saving waits for the connection; typed entries stay as drafts. API data is never cached. Install with the install icon in Chrome / Edge, **Install app** in the user menu, or on iPhone **Share → Add to Home Screen**. Browsers allow installing only over **HTTPS** (or on `localhost`), so it installs on Azure but not from `http://<office-PC-IP>:5000`.

### Running anywhere (local PC, office server, Azure)

The same code runs everywhere; nothing has to be edited per place. Only the settings differ.

| | Local PC / office server | Azure App Service |
|---|---|---|
| Settings | `backend/.env` (optional) or environment variables | App Service → Settings → Environment variables. Don't upload a `.env` |
| Start | `python main.py` in `backend` | Startup command `python backend/main.py` (the root `requirements.txt` installs the packages) |
| Port | 5000 (`PORT`) | Azure's port (`PORT` / `WEBSITES_PORT`, else 8000) |
| Mode | `development` unless `APP_ENV=production` | `production` automatically |
| Files: uploads, logs, secret key | `backend/instance` | `$HOME/facility-dsr` on the persistent `/home` share (a redeploy doesn't wipe them) |
| Links in emails | this PC's network address, e.g. `http://192.168.1.20:5000` | `https://<app>.azurewebsites.net` |
| HTTPS / client IPs | set `TRUSTED_PROXY` / `TRUST_PROXY` behind IIS / nginx | Azure's front end is trusted automatically |
| Database SSL | as configured | `sslmode=require` added automatically for `*.postgres.database.azure.com` |

**Same behaviour on any server:**
- **Time zone:** "today", back-dating windows, alerts and report send times use `APP_TIMEZONE` (default `Asia/Kolkata`), not the server clock. Azure servers run on UTC.
- **Background jobs:** report emails, alerts and reminders run in one copy of the app at a time (a PostgreSQL lock), so scaling out to several copies doesn't send duplicates.
- **Secret key:** if `SECRET_KEY` isn't set, a random key is created once in the data folder and reused.

**Minimum Azure App settings:** `DB_HOST`, `DB_USER`, `DB_PASSWORD` (plus `DB_NAME` if not `facility_dsr`); the mail server is then set in the app (Email reports → Mail server). Keep `SECRET_KEY` fixed – it also encrypts the saved mail password. Optional: `SECRET_KEY`, `APP_BASE_URL` (for a custom domain), `APP_TIMEZONE`.

**What to deploy:** the project folder with `frontend/dist` built (`npm ci && npm run build` in `frontend`). Leave out `node_modules`, `backend/.env` and `backend/instance`. `node_modules` is only needed to build or develop the frontend; `npm ci` recreates it from `package-lock.json`, and `start.bat` does this by itself on first run.

**Moving existing uploads:** copy `backend/instance/uploads` to `/home/facility-dsr/uploads` on the App Service (Kudu / SSH / FTP).

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` (Azure: `production`) | `production` refuses the development secret key and enables HSTS |
| `SECRET_KEY` | generated once in the data folder | Signs login tokens |
| `APP_TIMEZONE` | `Asia/Kolkata` | Business time zone for dates, alerts and report times |
| `DATA_DIR` | `backend/instance` (Azure: `$HOME/facility-dsr`) | Uploads, logs, secret key, SQLite file |
| `APP_BASE_URL` | this PC's address (Azure: the site's https address) | Link placed in emails and notifications |
| `DB_SSLMODE` | *(automatic for Azure PostgreSQL)* | e.g. `require` for an encrypted database connection |
| `DB_ENGINE` | `postgresql` when any `DB_*` server detail is set, else `sqlite` | `postgresql` or `sqlite` |
| `DB_HOST` / `DB_PORT` / `DB_NAME` | `localhost` / `5432` / `facility_dsr` | PostgreSQL server and database |
| `DB_USER` / `DB_PASSWORD` | `postgres` / *(empty)* | PostgreSQL credentials |
| `DB_AUTO_CREATE` | `1` | Create the database if it does not exist |
| `DB_POOL_SIZE` | `10` | Connection pool size |
| `DATABASE_URL` | *(unset)* | Full SQLAlchemy URL; overrides all `DB_*` values |
| `TOKEN_MAX_AGE` | `43200` (12 h) | Session length in seconds |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | `5` / `15` | Lockout policy |
| `LOG_DIR` / `UPLOAD_DIR` | `<data folder>/logs` / `<data folder>/uploads` | Application logs / uploaded files |
| `CORS_ORIGINS` | Vite dev origins | Only needed if the frontend is hosted on another origin |

**Backups:** **Administration → System & data → Download full backup** saves everything (data + uploaded files) as Excel in a .zip, and **Restore from backup** puts it back – see *Full backup & restore*. You can also use `pg_dump` (PostgreSQL) on a schedule (Azure Database for PostgreSQL also keeps automatic backups), plus the uploads folder; or copy `backend/instance/facility.db` if you use SQLite. Always back up before using Clear or Full reset.

### Logins

| User | Password | Notes |
|---|---|---|
| `admin` | `Admin@123` | Must be changed at first sign-in |
| `manager`, `bpmanager`, `resmanager`, `osmanager`, `security`, `engineer`, `compliance`, `viewer` | `Demo@123` | Demo users (only after `python manage.py demo`) |

## Performance with years of data

Built and measured for **10+ years of daily reports for 15+ projects** (tested with 16 projects × 10 years: about 1.2 million manpower rows, 2 million equipment rows and 111,000 maintenance jobs).

**Dashboard totals:** the database adds up manpower (per day, project, shift, category and post) in two grouped passes, instead of loading every entry (`_manpower_section` in `routes/reports.py`).

**Maintenance jobs** (`collect_tasks` in `app/ppm.py`):
- **Stored jobs:** read as plain rows; photos, equipment details, people and checklists are fetched in bulk.
- **Planned weeks:** only the financial years the date range touches are loaded.
- **Date-period maths:** results are cached.

**Live strip:** counts overdue jobs and open breakdowns directly (`ppm_counts`), without building job details.

**Maintenance summary** (Dashboard → AMC / PPM): builds full details only for the open jobs it lists; done and cancelled jobs are read as the few fields the charts need.

**Remembered results** (`app/cache.py`): the AMC / PPM summary and the live strip are worked out once and reused for up to 60 seconds per user. Any successful save anywhere forgets them at once, so figures are never stale after a change. Identical requests that arrive together share one calculation instead of queueing behind each other. In the browser, an identical request that is already on its way is sent only once (`lib/api.js`). Measured on the demo data: AMC / PPM summary 0.8 s the first time, then about 10 ms; 8 simultaneous requests 0.7 s instead of 9.3 s.

**Date-wise reports and their Excel download:** read report entries as plain rows.

**Index:** `maintenance_tasks (mall_id, due_date)` lets every "these projects, this date window" job query jump to the window instead of reading a project's whole history. It is created automatically at the next start of the backend, on SQLite and Postgres alike.

**Checks:** every change returns exactly the same figures as before. The backend tests compare the new dashboard totals and live-strip counts with the old row-by-row versions.

## Calculation rules (footfall)

- FF to Collection = Mall FF ÷ total collection
- FF to Vehicle = Mall FF ÷ total vehicles
- 2W to 4W = 2W ÷ 4W
- TFF to FF INOX = Mall FF ÷ INOX FF
- INOX Collection Impact = total collection × (INOX FF ÷ Mall FF)

## Tests

```bash
cd backend
python tests/test_api.py
```
