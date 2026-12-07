/** Plain-language meanings of the short forms used on the report sheets (shown by the "?" tips). */
export const GLOSSARY = {
  DSR: 'DSR – Daily Status Report: the day’s figures for a project',
  mall_ff: 'Mall footfall – number of visitors who entered the mall that day',
  inox_ff: 'INOX footfall – number of visitors to the INOX cinema that day',
  nos: "NO's – number of vehicles parked that day",
  collection: 'Collection – parking money collected that day, in ₹',
  free: 'Free no – vehicles that parked without paying',
  total_vehicles: 'Total vehicles – 2-wheelers + 4-wheelers (worked out for you)',
  total_collection: 'Total parking collection – 2-wheelers + 4-wheelers, in ₹ (worked out for you)',
  total_free: 'Total free vehicles – 2-wheelers + 4-wheelers (worked out for you)',
  ff_to_collection: 'FF to Clctn – mall footfall ÷ total parking collection (worked out for you)',
  ff_to_vehicle: 'FF to vehicle – mall footfall ÷ total vehicles: visitors per vehicle (worked out for you)',
  tw_to_fw: '2W to 4W – 2-wheelers ÷ 4-wheelers (worked out for you)',
  ff_to_inox: 'TFF to FF Inx – mall footfall ÷ INOX footfall (worked out for you)',
  inox_collection_impact: 'Inx Clctn impct – share of the parking collection linked to INOX visitors, in ₹ (worked out for you)',
  tw: '2 Wheeler – bikes and scooters',
  fw: '4 Wheeler – cars',
  g: 'G – General shift (day / office hours)',
  a: 'A – first shift (usually morning)',
  b: 'B – second shift (usually evening)',
  c: 'C – third shift (usually night)',
  absent: 'Abs – absent: on the roll for the day but did not come',
  planned: 'Plan – planned manpower for the post, from the master (you do not type it)',
  actual: 'Actual – people on duty for the post that day. G + A + B + C + Abs must add up to it',
  mp: 'MP – planned manpower (number of people) for the post',
  short_fall: 'Short fall – how many people were missing against the plan',
  total_nos: "Total No's – how many units of this equipment the project has",
  serviceable: 'S – serviceable: units working',
  unserviceable: 'U/S – unserviceable: units not working',
  us_from: 'U/S from – the date the unit stopped working',
  target_date: 'Target date – when the unit should be working again',
  PPM: 'PPM – Planned Preventive Maintenance: routine servicing done on a fixed schedule',
  AMC: 'AMC – Annual Maintenance Contract with a vendor',
  availability: 'Equipment availability – units working (S) ÷ all units',
  attendance: 'Manpower attendance – people present ÷ planned manpower',
  half_filled: 'Half filled (violet) – saved, but some posts or equipment have no figures yet',
  backdating: 'Back-dating window – how many past days your role may still enter or change; older days show a lock',
  freq: 'W / M / Q / H / Y – weekly, monthly, quarterly, half-yearly, yearly servicing',
  breakdown: 'Breakdown – a repair job for equipment that has failed',
  extra_servicing: 'Extra servicing – a one-off service booked outside the PPM plan',
  due_renewal: 'Due for renewal – the licence expires within the due window (normally 45 days)',
  renewal_applied: 'Renewal applied – the renewal has been applied for; the new licence has not come yet',
  compliance_pct: 'Compliance % – valid + due + renewal applied (before expiry) ÷ all records that apply',
  levels: 'Levels 1–4 – the escalation ladder: Level 1 unit head, Level 2 compliance team, Level 3 segment head, Level 4 business head',
  na: 'NA – not applicable / not installed at that project',
}

/** Short label and meaning of a glossary entry (split at the first " – "). */
export function term(k) {
  const t = GLOSSARY[k]
  if (!t) return null
  const i = t.indexOf(' – ')
  return i < 0 ? { label: k, text: t } : { label: t.slice(0, i), text: t.slice(i + 3) }
}
