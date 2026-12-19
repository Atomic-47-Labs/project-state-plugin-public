#!/usr/bin/env node
// ---------------------------------------------------------------------------
// build-sred-dashboard — renders the SR&ED capture status of a project-state
// facility as a single self-contained HTML page.
//
//   node build-sred-dashboard.mjs <facility-dir> [options]
//
//   --out, -o <path>     output file (default: <facility>/reports/adhoc/sred-dashboard.html)
//   --artifact           emit body-only HTML for the Claude Artifact publisher
//   --as-of <YYYY-MM-DD> compute deadline countdowns from this date (default: today)
//   --json <path>        also write the derived data as JSON (for other consumers)
//
// Reads (all optional except sred/):
//   sred/uncertainties/*.yaml   sred/experiments/*.yaml   sred/advancements/*.yaml
//   sred/evidence-log.ndjson    sred/inbox/*.yaml         sred/cost-tracking/*.yaml
//   sred/criteria.yaml          state/sred.json           manifest.yaml
//   milestones/*.yaml
//
// Writes nothing back into the substrate. Read-only by design: this is a lens,
// not a writer. Nothing here asserts eligibility — it reports what is captured
// and what is missing. Eligibility is the advisor's call.
// ---------------------------------------------------------------------------

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { parseYaml } from './lib-yaml.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const GENERATOR = 'capabilities/sred/views/build-sred-dashboard.mjs';

// ── args ───────────────────────────────────────────────────────────────────
const argv = process.argv.slice(2);
const opt = { artifact: false, asOf: null, out: null, json: null, facility: null };
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '--artifact') opt.artifact = true;
  else if (a === '--as-of') opt.asOf = argv[++i];
  else if (a === '--out' || a === '-o') opt.out = argv[++i];
  else if (a === '--json') opt.json = argv[++i];
  else if (a.startsWith('-')) { console.error('unknown option ' + a); process.exit(2); }
  else opt.facility = a;
}
if (!opt.facility) {
  console.error('usage: node build-sred-dashboard.mjs <facility-dir> [--out FILE] [--artifact] [--as-of YYYY-MM-DD]');
  process.exit(2);
}
const FAC = path.resolve(opt.facility);
if (!fs.existsSync(path.join(FAC, 'sred'))) {
  console.error(`no sred/ directory under ${FAC} — is the sred capability enabled on this facility?`);
  process.exit(1);
}

// ── small helpers ──────────────────────────────────────────────────────────
const readText = (p) => { try { return fs.readFileSync(p, 'utf8'); } catch { return null; } };
// A file the reader cannot parse is reported, never dropped quietly: a missing
// record makes the gap checks read cleaner than the facility is (FB-036).
const unreadable = [];
const readYaml = (p) => {
  const t = readText(p);
  if (t === null) return null;
  try { return parseYaml(t); } catch (err) {
    unreadable.push({ file: path.relative(FAC, p), error: err.message });
    return null;
  }
};
const listYaml = (dir) => {
  let files;
  try { files = fs.readdirSync(dir); } catch { return []; }
  return files.filter((f) => /\.ya?ml$/.test(f) && !f.startsWith('.')).sort()
    .map((f) => ({ file: f, data: readYaml(path.join(dir, f)) })).filter((x) => x.data);
};
const s = (v) => (v === null || v === undefined ? '' : String(v)).trim();
const arr = (v) => (Array.isArray(v) ? v : v === null || v === undefined || v === '' ? [] : [v]);
const dayMs = 86400000;
const asOf = opt.asOf || new Date().toISOString().slice(0, 10);
const daysBetween = (a, b) => {
  const x = Date.parse(String(a).slice(0, 10) + 'T00:00:00Z');
  const y = Date.parse(String(b).slice(0, 10) + 'T00:00:00Z');
  return Number.isNaN(x) || Number.isNaN(y) ? null : Math.round((y - x) / dayMs);
};
const sinceAsOf = (d) => (d ? daysBetween(d, asOf) : null);
const shortId = (m) => s(m).split('-')[0];

// Block scalars in the substrate are hard-wrapped at ~80 columns for the sake of
// `git diff`. Rewrap them for the screen: join wrapped lines, keep list items and
// paragraph breaks as the author wrote them.
const reflow = (t) => String(t || '').split(/\n{2,}/).map((par) =>
  par.split('\n').reduce((acc, raw) => {
    const line = raw.trim();
    if (!line) return acc;
    if (!acc.length || /^(\d+[.)]|[-*\u2022])\s/.test(line) || /^[A-Z][A-Z0-9 \/&-]{3,}[:\u2014]/.test(line)) acc.push(line);
    else acc[acc.length - 1] += ' ' + line;
    return acc;
  }, []).join('\n')
).join('\n\n').trim();

// ── load ───────────────────────────────────────────────────────────────────
const SRED = path.join(FAC, 'sred');
const manifestRaw = readText(path.join(FAC, 'manifest.yaml')) || '';
const manifest = (manifestRaw && readYaml(path.join(FAC, 'manifest.yaml'))) || {};
const capSred = manifest?.capabilities?.sred || {};
const stateSred = (() => { const t = readText(path.join(FAC, 'state', 'sred.json')); try { return t ? JSON.parse(t) : null; } catch { return null; } })();
const criteria = readYaml(path.join(SRED, 'criteria.yaml'));

const tus = listYaml(path.join(SRED, 'uncertainties')).map((x) => x.data);
const exs = listYaml(path.join(SRED, 'experiments')).map((x) => x.data);
const advs = listYaml(path.join(SRED, 'advancements')).map((x) => x.data);
const inbox = listYaml(path.join(SRED, 'inbox')).map((x) => ({ ...x.data, _file: x.file }));

const costFiles = listYaml(path.join(SRED, 'cost-tracking'));
const effortBasis = costFiles.map((x) => x.data).find((d) => d && (d.entity === 'cost_effort_basis' || d.figures)) || null;

const evidence = (readText(path.join(SRED, 'evidence-log.ndjson')) || '')
  .split('\n').map((l) => l.trim()).filter(Boolean)
  .map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean)
  .sort((a, b) => s(b.date).localeCompare(s(a.date)));

const milestones = {};
for (const { data } of listYaml(path.join(FAC, 'milestones'))) {
  if (data && data.id) milestones[shortId(data.id)] = data;
}

// ── themes on the evolution map (docs/SRED-CAPABILITY-SPEC.md Addendum D) ──────
// A theme is a candidate uncertainty area. Its history is the log: every sred.criteria.updated event that
// carries `placements` is one confirmed monthly review. Bigger themes are the objectives that list an area's
// milestones. Nothing here is written; nothing is reconstructed for months before placements began.
const STAGES = ['genesis', 'custom', 'product', 'commodity'];
const POSITIONS = ['early', 'mid', 'late'];
const monthOf = (d) => s(d).slice(0, 7);
const activity = (readText(path.join(FAC, 'logs', 'activity.ndjson')) || '')
  .split('\n').map((l) => l.trim()).filter(Boolean)
  .map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
const objectives = listYaml(path.join(FAC, 'objectives')).map((x) => x.data).filter((o) => o && o.id);
const themes = (() => {
  const areas = arr(criteria?.candidate_uncertainty_areas).filter((a) => a && typeof a === 'object');
  if (!areas.length) return null;
  const asOfMonth = monthOf(asOf);
  const reviews = activity
    .filter((e) => s(e.event) === 'sred.criteria.updated' && Array.isArray(e.placements) && s(e.ts || e.timestamp).slice(0, 10) <= asOf)
    .map((e) => ({ month: s(e.review) || monthOf(e.ts || e.timestamp), at: s(e.ts || e.timestamp).slice(0, 10), placements: e.placements }))
    .sort((a, b) => a.at.localeCompare(b.at));
  const out = areas.map((a) => {
    const id = s(a.id) || s(a.label) || s(a.area);
    const tusHere = arr(a.linked_tus).map(s);
    const msHere = arr(a.linked_milestones).map(s);
    const history = [];
    for (const r of reviews) {
      const p = r.placements.find((x) => s(x?.area) === id);
      if (p && STAGES.includes(s(p.evolution))) history.push({ month: r.month, at: r.at, evolution: s(p.evolution), position: POSITIONS.includes(s(p.stage_position)) ? s(p.stage_position) : 'mid', status: s(p.theme_status) || 'active', why: s(p.why), verdict: s(p.verdict) || null });
    }
    // placed in the file but never logged (hand-edited, or placed before Addendum D): one point, at placed_on
    if (!history.length && STAGES.includes(s(a.evolution)) && s(a.placed_on)) {
      history.push({ month: monthOf(a.placed_on), at: s(a.placed_on).slice(0, 10), evolution: s(a.evolution), position: POSITIONS.includes(s(a.stage_position)) ? s(a.stage_position) : 'mid', status: s(a.theme_status) || 'active', why: s(a.evolution_why), verdict: null, unlogged: true });
    }
    const advsHere = advs.filter((x) => tusHere.includes(s(x.linked_tu)) || arr(x.linked_tus).some((t) => tusHere.includes(s(t))));
    const evByMonth = {};
    for (const e of evidence) if (tusHere.includes(s(e.tu_id))) evByMonth[monthOf(e.date)] = (evByMonth[monthOf(e.date)] || 0) + 1;
    const objs = objectives.filter((o) => arr(o.milestones).some((m) => msHere.some((x) => shortId(x) === shortId(m)))).map((o) => s(o.id));
    const openTus = tusHere.filter((t) => { const r = tus.find((x) => s(x.id) === t); return r && !['resolved', 'abandoned', 'closed'].includes(s(r.status)); });
    const crossings = history.map((h, i) => (i && STAGES.indexOf(history[i - 1].evolution) <= 1 && STAGES.indexOf(h.evolution) >= 2 ? { month: h.month, at: h.at } : null)).filter(Boolean);
    return {
      id, label: s(a.label) || s(a.area) || id, tus: tusHere, milestones: msHere, objectives: objs, openTus,
      current: history.length ? history[history.length - 1] : null, history,
      advancements: advsHere.map((x) => ({ id: s(x.id), title: s(x.advancement_statement), date: s(x.established_date), month: monthOf(x.established_date) })),
      evidenceByMonth: evByMonth, evidenceTotal: Object.values(evByMonth).reduce((n, v) => n + v, 0), crossings,
    };
  });
  const first = [...out.flatMap((t) => t.history.map((h) => h.month))].sort()[0] || null;
  const months = [];
  if (first) { let [y, m] = first.split('-').map(Number); const [ey, em] = asOfMonth.split('-').map(Number); while (y < ey || (y === ey && m <= em)) { months.push(`${y}-${String(m).padStart(2, '0')}`); m += 1; if (m > 12) { m = 1; y += 1; } } }
  return {
    stages: STAGES, positions: POSITIONS, months, reviews: reviews.map((r) => ({ month: r.month, at: r.at, count: r.placements.length })),
    objectives: objectives.filter((o) => out.some((t) => t.objectives.includes(s(o.id)))).map((o) => ({ id: s(o.id), title: s(o.title) || s(o.id) })),
    areas: out, placed: out.filter((t) => t.history.length).length,
  };
})();

// ── index ──────────────────────────────────────────────────────────────────
const byId = {};
[...tus, ...exs, ...advs].forEach((e) => { if (e && e.id) byId[e.id] = e; });

const exsForTu = (tuId) => exs.filter((e) => s(e.linked_tu) === tuId || arr(e.linked_tus).includes(tuId))
  .concat(arr(byId[tuId]?.linked_experiments).map((id) => byId[id]).filter((e) => e && s(e.linked_tu) !== tuId))
  .filter((e, i, a) => a.indexOf(e) === i);
const advsForEx = (exId) => advs.filter((a) => arr(a.linked_experiments).includes(exId));
const evidenceFor = (id, key) => evidence.filter((e) => s(e[key]) === id);
const lastEvidenceDate = (exId) => {
  const d = evidenceFor(exId, 'ex_id').map((e) => s(e.date)).filter(Boolean).sort();
  return d.length ? d[d.length - 1] : null;
};
const effortFigure = (exId) => arr(effortBasis?.figures).find((f) => s(f.ex) === exId) || null;
const exDays = (e) => arr(e.people_involved).reduce((n, p) => n + (Number(p?.eligible_days) || 0), 0);

// ── findings (the gap analysis from project-sred-tracker) ───────────────────
const findings = [];
const finding = (severity, code, title, entity, detail, action) =>
  findings.push({ severity, code, title, entity, detail, action, rule: `finding.${code}`, ids: String(entity).match(/\b(TU|EX|ADV)-\d+/g) || [] });

for (const tu of tus) {
  const linked = exsForTu(tu.id);
  if (linked.length === 0) {
    finding('high', 'tu-no-ex', 'Uncertainty with no experiment', tu.id,
      'No experiment record investigates this uncertainty. Section E without a Section F counterpart.',
      'Record the experimental work as an EX this fiscal year, or exclude this TU from the claim.');
  }
  for (const ex of linked) {
    const lag = daysBetween(s(ex.start_date), s(tu.identified_date));
    if (lag !== null && lag > 0) {
      const where = s(ex.capture_note) ? ex.id : s(tu.capture_note) ? tu.id : null;
      finding(where ? 'low' : 'medium', 'tu-after-ex',
        'Uncertainty identified after the work began', `${tu.id} ← ${ex.id}`,
        `${tu.id} identified ${s(tu.identified_date)}, ${lag} days after ${ex.id} started ${s(ex.start_date)}.` +
        (where ? ` The capture note on ${where} explains when the record was written.` : ' No capture note explains the gap.'),
        where ? 'Keep the disclosure visible at T661 drafting — an assessor will read the dates before the prose.'
              : 'Add a capture_note stating when the record was written and which contemporaneous evidence it draws on.');
    }
  }
  for (const mid of arr(tu.linked_milestones)) {
    const m = milestones[shortId(mid)];
    if (m && (s(m.status) === 'planned' || Number(m.percent_complete) === 0)) {
      finding('medium', 'anchor-mismatch', 'Anchored to a milestone that has not started', `${tu.id} → ${shortId(mid)}`,
        `${shortId(mid)} is ${s(m.status) || 'planned'} at ${Number(m.percent_complete) || 0}% while the uncertainty is ${s(tu.status)}.`,
        'Re-anchor to the milestone where the work actually landed, or update the milestone record.');
    }
  }
}

for (const ex of exs) {
  if (!s(ex.linked_tu) && arr(ex.linked_tus).length === 0) {
    finding('high', 'ex-no-tu', 'Experiment with no uncertainty', ex.id,
      'Work recorded without a declared technological uncertainty behind it.',
      'Link an existing TU or record the uncertainty this work was investigating.');
  }
  // Spec §validator: warn only when the EX cites no records AND no evidence-log entry references it.
  if (arr(ex.evidence_records).length === 0 && evidenceFor(s(ex.id), 'ex_id').length === 0) {
    finding('medium', 'ex-no-evidence', 'Experiment with no evidence', ex.id,
      'No records cited and no evidence-log entry references it. This is the first thing an audit asks for.',
      'Cite commits, test output, design docs or meeting notes dated at the time of the work.');
  }
  if (!s(ex.observations_and_results)) {
    finding('high', 'ex-no-results', 'Experiment with no documented outcome', ex.id,
      'Section F needs what was found — including failures, limits and iterations.',
      'Record observations and results, or mark the experiment abandoned with a reason.');
  }
  const linkedAdv = advsForEx(ex.id);
  const done = s(ex.status) === 'complete';
  const age = done ? sinceAsOf(s(ex.end_date) || s(ex.start_date)) : null;
  if (done && linkedAdv.length === 0) {
    const stale = age !== null && age > 90;
    finding(stale ? 'medium' : 'low', 'ex-no-adv', 'Completed experiment with no advancement', ex.id,
      `Complete${age !== null ? ` for ${age} days` : ''} with nothing recorded in Section G.`,
      'Record a narrow advancement proportionate to the observed results, or state why no knowledge gain is claimed.');
  }
  if (!done) {
    const last = lastEvidenceDate(ex.id);
    const gap = last ? sinceAsOf(last) : null;
    if (gap === null) {
      finding('medium', 'ex-no-log', 'Active experiment absent from the evidence log', ex.id,
        'No evidence-log entry references this experiment.',
        'Append a log entry — one line per session is enough to keep the record contemporaneous.');
    } else if (gap > 30) {
      finding('medium', 'ex-stale', 'Evidence capture going stale', ex.id,
        `Last evidence-log entry ${last} — ${gap} days ago.`,
        'Log what has happened since, or move the experiment to complete/abandoned.');
    } else if (gap > 14) {
      finding('low', 'ex-stale', 'Evidence capture slowing', ex.id,
        `Last evidence-log entry ${last} — ${gap} days ago.`,
        'Append an entry this week to stay inside the 14-day capture rhythm.');
    }
  }
  for (const mid of arr(ex.linked_milestones)) {
    const m = milestones[shortId(mid)];
    if (m && (s(m.status) === 'planned' || Number(m.percent_complete) === 0)) {
      finding('medium', 'anchor-mismatch', 'Anchored to a milestone that has not started', `${ex.id} → ${shortId(mid)}`,
        `${shortId(mid)} is ${s(m.status) || 'planned'} at ${Number(m.percent_complete) || 0}% while ${ex.id} cites dated work.`,
        'Update the milestone to reflect the work, or re-point the experiment.');
    }
  }
}

for (const a of advs) {
  if (arr(a.linked_experiments).length === 0) {
    finding('high', 'adv-no-ex', 'Advancement with no experimental basis', a.id,
      'Section G claim with nothing in Section F beneath it.', 'Link the experiments whose results support this advancement.');
  }
  if (!s(a.linked_tu)) {
    finding('high', 'adv-no-tu', 'Advancement with no uncertainty', a.id,
      'The chain does not reach back to a declared uncertainty.', 'Link the TU this advancement resolves.');
  }
}

if (exs.length > 0 && advs.length === 0) {
  finding('high', 'no-adv-at-all', 'Section G is empty', '—',
    `${exs.length} experiments recorded, no technological advancement claimed anywhere.`,
    'Either record advancements proportionate to the results already observed, or note deliberately that none is yet claimable.');
}

// The checks above run over records, so an empty facility trips none of them.
// That is "nothing to review yet", not an all-clear (FB-039).
if (tus.length === 0 && exs.length === 0) {
  finding('medium', 'nothing-recorded', 'Nothing recorded yet — not reviewable', 'sred/',
    'No uncertainty or experiment is recorded. The gap checks run over records, so an empty facility has nothing to fail them — this is not an all-clear.',
    inbox.length
      ? `Confirm the ${inbox.length} candidate${inbox.length === 1 ? '' : 's'} waiting in sred/inbox/, then record the uncertainty and experiment they evidence.`
      : 'Record the first uncertainty and the experiment investigating it with project-sred-tracker.');
}

for (const u of unreadable) {
  finding('high', 'yaml-unreadable', 'Record could not be read', u.file, u.error,
    'Fix the YAML in this file. The dashboard leaves the record out until it parses, so every other check here is incomplete.');
}

// counter drift between state/sred.json and the files on disk
const declared = stateSred?.counters || null;
const actual = { tu: tus.length, ex: exs.length, adv: advs.length };
const drift = declared
  ? Object.keys(actual).filter((k) => Number(declared[k] ?? -1) !== actual[k])
  : [];
if (drift.length) {
  finding('medium', 'counter-drift', 'State counters drifted from the files on disk', 'state/sred.json',
    drift.map((k) => `${k}: declared ${declared[k]} · on disk ${actual[k]}`).join(' · '),
    'Reconcile state/sred.json — downstream deadline and digest logic reads these counters.');
}

const sevRank = { high: 0, medium: 1, low: 2 };
findings.sort((a, b) => sevRank[a.severity] - sevRank[b.severity] || a.code.localeCompare(b.code));

// ── advisor-handoff gates ──────────────────────────────────────────────────
const gates = [];
const gate = (label, clear, detail, blocking = [], action = null) => gates.push({ label, clear, detail, blocking: clear ? [] : blocking, action: clear ? null : action, rule: `gate.${label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}` });

gate('Innovation criteria reviewed', s(criteria?.status) === 'reviewed',
  criteria ? `sred/criteria.yaml is ${s(criteria.status) || 'unset'}${s(criteria.reviewed_by) ? ` · reviewed by ${s(criteria.reviewed_by)}` : ''}` : 'No sred/criteria.yaml found',
  ['sred/criteria.yaml'], 'The project lead reviews the criteria (ideally with the advisor) and signs them off: status reviewed.');
gate('SR&ED advisor engaged', capSred?.advisor?.engaged === true,
  capSred?.advisor?.engaged === true ? s(capSred.advisor.contact) || 'engaged' : 'No qualified advisor named in the manifest — nothing here is an eligibility determination',
  ['manifest.yaml'], 'Engage a qualified SR&ED advisor and record them in the manifest (capabilities.sred.advisor).');
gate('Every uncertainty has an experiment', tus.length > 0 && tus.every((t) => exsForTu(t.id).length > 0),
  `${tus.filter((t) => exsForTu(t.id).length > 0).length} of ${tus.length} uncertainties have at least one linked experiment`,
  tus.filter((t) => exsForTu(t.id).length === 0).map((t) => s(t.id)), 'Record the experiment that investigates each, or exclude the uncertainty from the claim.');
const hasEvidence = (e) => arr(e.evidence_records).length > 0 || evidenceFor(s(e.id), 'ex_id').length > 0;
gate('Every experiment has evidence', exs.length > 0 && exs.every(hasEvidence),
  `${exs.filter(hasEvidence).length} of ${exs.length} experiments cite records or appear in the evidence log`,
  exs.filter((e) => !hasEvidence(e)).map((e) => s(e.id)), 'Cite commits, test output or meeting notes dated at the time of the work, or log an evidence entry.');
gate('Section G has a claim', advs.length > 0,
  advs.length ? `${advs.length} advancement${advs.length === 1 ? '' : 's'} recorded` : 'No advancement recorded — correct only while the core hypotheses stay untested',
  [], 'Record advancements proportionate to the results already observed, or note deliberately that none is claimable yet.');
gate('Effort from prospective time records', !effortBasis,
  effortBasis ? `Current figures are reconstruction: ${s(effortBasis.title)}` : 'No reconstruction basis on file',
  ['sred/cost-tracking/'], 'Move effort onto prospective records: eligible days kept on each experiment as the work happens.');
const clusterCount = inbox.filter((r) => Array.isArray(r.records)).length;
gate('Evidence candidates all confirmed', inbox.length === 0,
  inbox.length ? `${inbox.length} unconfirmed candidate${inbox.length === 1 ? '' : 's'} in sred/inbox/` +
    (clusterCount ? ` (${clusterCount} cluster${clusterCount === 1 ? '' : 's'} of correlated records)` : '') : 'sred/inbox/ is empty',
  inbox.map((r) => `sred/inbox/${s(r._file)}`), 'Go through the inbox with project-sred-tracker: confirm each candidate into the evidence log, or reject it with a reason.');

// unresolved annotations the manifest itself carries on the claim identity
const manifestFlags = [];
{
  // A trailing `#` note plus any pure-comment lines that continue it form one
  // block belonging to the key on the first line. Flag blocks that still carry
  // an unresolved annotation — the claim identity is not the substrate's to settle.
  const lines = manifestRaw.split(/\r?\n/);
  let inSred = false, sredIndent = 0, cur = null;
  const flush = () => {
    if (cur && /\b(ASSUMED|CONFIRM|TODO|UNCONFIRMED)\b/i.test(cur.note)) manifestFlags.push(cur);
    cur = null;
  };
  for (const line of lines) {
    const ind = line.match(/^(\s*)/)[1].length;
    if (/^\s*sred:\s*$/.test(line)) { inSred = true; sredIndent = ind; continue; }
    if (inSred && line.trim() && ind <= sredIndent && !/^\s*#/.test(line)) { flush(); inSred = false; }
    if (!inSred) continue;
    if (/^\s*#/.test(line)) { if (cur) cur.note += ' ' + line.replace(/^\s*#\s?/, '').trim(); continue; }
    const hash = line.indexOf('#');
    const key = (line.match(/^\s*([\w.-]+)\s*:/) || [])[1] || null;
    flush();
    if (hash !== -1) cur = { key, note: line.slice(hash + 1).trim() };
  }
  flush();
}
if (manifestFlags.length) {
  gate('Claim identity confirmed', false,
    manifestFlags.map((f) => (f.key ? f.key + ': ' : '') + f.note).join(' · '));
}

// ── deadlines ──────────────────────────────────────────────────────────────
// d + n months; a month-end stays a month-end (2026-12-31 + 18 → 2028-06-30), as sred-state.mjs and check.py add_months
const addMonthsEom = (d, n) => {
  const x = new Date(Date.parse(d + 'T00:00:00Z'));
  if (Number.isNaN(x.getTime())) return null;
  const last = (y, mo) => new Date(Date.UTC(y, mo + 1, 0)).getUTCDate();
  const y0 = x.getUTCFullYear(), m0 = x.getUTCMonth(), day = x.getUTCDate();
  const tot = m0 + n, y = y0 + Math.floor(tot / 12), mo = ((tot % 12) + 12) % 12;
  return new Date(Date.UTC(y, mo, day === last(y0, m0) ? last(y, mo) : Math.min(day, last(y, mo)))).toISOString().slice(0, 10);
};
// A year opened after setup ("open FY2025 at capturing") used to be written with its year end alone. The two dates are
// law, not schedule: FY end + 15 months (target) and + 18 months (hard). Derive them here so no screen is without them.
const withDeadlines = (v) => {
  const fyEnd = s(v?.fy_end);
  if (!fyEnd || (v.hard_deadline && v.target_date)) return v || {};
  return { ...v, target_date: s(v.target_date) || addMonthsEom(fyEnd, 15), hard_deadline: s(v.hard_deadline) || addMonthsEom(fyEnd, 18), deadlinesDerived: true };
};
const fiscalYearsDated = Object.fromEntries(Object.entries(stateSred?.fiscal_years || {}).map(([fy, v]) => [fy, withDeadlines(v)]));
const fyEntries = Object.entries(fiscalYearsDated).map(([fy, v]) => {
  const toHard = v.hard_deadline ? daysBetween(asOf, v.hard_deadline) : null;
  const toTarget = v.target_date ? daysBetween(asOf, v.target_date) : null;
  const deadlineLine = toHard === null ? 'No fiscal year end on file, so no deadline can be computed'
    : toHard < 0 ? `The hard deadline passed ${-toHard} day${toHard === -1 ? '' : 's'} ago`
      : toHard === 0 ? 'The hard deadline is today' : `${toHard} day${toHard === 1 ? '' : 's'} to the hard deadline`;
  const tier = toHard === null ? 'none' : toHard < 0 ? 'forfeit' : toHard <= 90 ? 'crit' : toHard <= 180 ? 'warn' : 'ok';
  // The rail runs the whole life of the claim: first day of the fiscal year to the
  // statutory deadline, so "where are we" is legible before the year has even closed.
  let railStart = null;
  if (v.fy_end) {
    const d = new Date(Date.parse(v.fy_end + 'T00:00:00Z'));
    d.setUTCFullYear(d.getUTCFullYear() - 1);
    d.setUTCDate(d.getUTCDate() + 1);
    railStart = d.toISOString().slice(0, 10);
  }
  const span = railStart && v.hard_deadline ? daysBetween(railStart, v.hard_deadline) : null;
  const pct = (d) => (span && d ? Math.max(0, Math.min(100, (daysBetween(railStart, d) / span) * 100)) : null);
  const gone = v.fy_end ? daysBetween(v.fy_end, asOf) : null;
  return {
    fy, ...v, daysToHard: toHard, daysToTarget: toTarget, deadlineLine, tier, railStart,
    pctToday: pct(asOf), pctFyEnd: pct(v.fy_end), pctTarget: pct(v.target_date),
    fyEnded: gone !== null && gone >= 0,
    escalation: arr(v.escalation_tiers_fired),
  };
}).filter((f) => !['filed', 'waived', 'forfeited'].includes(s(f.claim_status)));

// ── chains, entities, effort ───────────────────────────────────────────────
const chains = tus.map((tu) => {
  const links = exsForTu(tu.id).map((ex) => ({ ex: ex.id, advs: advsForEx(ex.id).map((a) => a.id) }));
  const state = links.length === 0 ? 'broken'
    : links.every((l) => l.advs.length > 0) ? 'complete' : 'partial';
  return { tu: tu.id, links, state };
});

// review_notes (docs/SRED-CAPABILITY-SPEC.md §4.2): a plain string, or
// {date, by, finding, severity, status, resolution}. Either form renders; an
// object with none of the known fields still shows its fields, never [object Object].
const reviewNote = (n) => {
  if (n === null || n === undefined) return null;
  if (typeof n !== 'object' || Array.isArray(n)) {
    const text = Array.isArray(n) ? n.map(s).join('; ') : s(n);
    if (!text) return null;
    const sev = (text.match(/\b(HIGH|MEDIUM|LOW):/) || [])[1];
    return { text, date: null, by: null, severity: sev ? sev.toLowerCase() : null, resolved: /^RESOLVED/.test(text), resolution: null };
  }
  const known = ['finding', 'note', 'text', 'date', 'by', 'severity', 'status', 'resolved', 'resolution'];
  const text = s(n.finding) || s(n.note) || s(n.text) ||
    Object.entries(n).filter(([k]) => !known.includes(k)).map(([k, v]) => `${k}: ${typeof v === 'object' && v !== null ? JSON.stringify(v) : s(v)}`).join(' · ');
  return {
    text: reflow(text), date: s(n.date) || null, by: s(n.by) || null,
    severity: s(n.severity).toLowerCase() || null,
    resolved: n.resolved === true || /^resolved$/i.test(s(n.status)),
    resolution: reflow(n.resolution) || null,
  };
};

// A cluster stub from the harvester's correlation pass (skills/project-harvester,
// schema evidence_correlation.cluster_stub): one proposal, several records.
const inboxWindow = (w) => {
  if (w === null || w === undefined) return null;
  if (Array.isArray(w)) return w.map(s).filter(Boolean).join(' → ') || null;
  if (typeof w === 'object') return [s(w.from ?? w.start), s(w.to ?? w.end)].filter(Boolean).join(' → ') || null;
  return s(w) || null;
};
const inboxRecord = (r) => (r && typeof r === 'object' ? {
  date: s(r.date), tier: r.tier ?? null,
  source: s(r?.source?.surface) || s(r.surface) || s(r.record_type) || s(r.type),
  ref: s(r?.source?.ref) || s(r.ref) || s(r.reference),
  description: reflow(r.description_draft || r.description || r.title || r.excerpt),
} : { date: '', tier: null, source: '', ref: s(r), description: '' });

// the candidate area (theme, Addendum D) a record sits under: a TU directly, an EX or ADV through its TU
const areaForTu = (tuId) => arr(criteria?.candidate_uncertainty_areas).find((a) => a && arr(a.linked_tus).map(s).includes(tuId));
const themeOf = (e, kind) => {
  const tuId = kind === 'tu' ? s(e.id) : s(e.linked_tu) || s(arr(e.linked_tus)[0]);
  const a = tuId ? areaForTu(tuId) : null;
  return a ? { id: s(a.id), label: s(a.label) || s(a.area) || s(a.id), evolution: s(a.evolution) || null, position: s(a.stage_position) || null, status: s(a.theme_status) || 'active' } : null;
};

// ── the claim year: stages and the annual chain (pack matrix defaults, overridden by the project's matrix) ──
const CLAIM_STAGES = [
  { id: 'capturing', label: 'Capturing', what: 'Record uncertainties, experiments, advancements and evidence while the work happens. Runs until the fiscal year ends.' },
  { id: 'costing', label: 'Costing', what: 'Roll up eligible days per person per experiment and reconcile the cost worksheet.', entry: 'sred.annual-cost-categorization' },
  { id: 'drafting', label: 'Drafting', what: 'Draft T661 Sections E, F and G from the records, for review.', entry: 'sred.t661-narrative-draft' },
  { id: 'in-review', label: 'In review', what: 'Audit-risk review of the draft. A weak verdict blocks the handoff until re-reviewed.', entry: 'sred.t661-review' },
  { id: 'advisor-handoff', label: 'Advisor handoff', what: 'The package goes to your SR&ED advisor as a Gmail draft. A person sends it.', entry: 'sred.advisor-handoff' },
  { id: 'filed', label: 'Filed', what: 'Recorded by a person once the claim is filed. The system never files.' },
];
const chainEntries = (() => {
  const packId = s(capSred.pack) || 'sred-canada';
  // read quietly: neither file is an SR&ED record, so a parse failure must not become a 'could not be read' finding
  const quiet = (p) => { const t = readText(p); try { return t ? parseYaml(t) : null; } catch { return null; } };
  const pack = quiet(path.join(HERE, '..', 'packs', packId, 'reporting-matrix-defaults.yaml'));
  const local = quiet(path.join(FAC, 'reporting-matrix.yaml'));
  const byId = {};
  for (const e of arr(pack?.defaults || pack?.entries)) if (e && e.id) byId[s(e.id)] = e;
  for (const e of arr(local?.entries)) if (e && e.id && byId[s(e.id)]) byId[s(e.id)] = e;
  return byId;
})();
const addMonthsIso = (d, n) => { if (!d) return null; const x = new Date(Date.parse(d + 'T00:00:00Z')); const day = x.getUTCDate(); x.setUTCDate(1); x.setUTCMonth(x.getUTCMonth() + n); const last = new Date(Date.UTC(x.getUTCFullYear(), x.getUTCMonth() + 1, 0)).getUTCDate(); x.setUTCDate(Math.min(day, last)); return x.toISOString().slice(0, 10); };
const addDaysIso = (d, n) => (d ? new Date(Date.parse(d + 'T00:00:00Z') + n * dayMs).toISOString().slice(0, 10) : null);
const claimLog = activity.filter((e) => /^sred\.(claim\.status-changed|deadline\.|costs\.rolled-up|review\.completed|fiscal-year\.opened)/.test(s(e.event)) && s(e.ts || e.timestamp).slice(0, 10) <= asOf)
  .map((e) => ({ at: s(e.ts || e.timestamp).slice(0, 10), event: s(e.event), fy: s(e.fy) || null, from: s(e.from) || null, to: s(e.to) || null, verdict: s(e.verdict) || null, summary: s(e.summary) || null }));
const claimYear = (fy) => {
  const cur = Math.max(0, CLAIM_STAGES.findIndex((st) => st.id === s(fy.claim_status)));
  return CLAIM_STAGES.map((st, i) => {
    const e = st.entry ? chainEntries[st.entry] : null;
    const c = e?.cadence || {};
    const due = e && c.kind === 'deadline' ? addMonthsIso(fy.fy_end, Number(c.offset_months) || 0) : st.id === 'capturing' ? fy.fy_end : st.id === 'filed' ? fy.hard_deadline : null;
    const opens = due && c.lead_time_days ? addDaysIso(due, -Number(c.lead_time_days)) : null;
    return {
      ...st, state: i < cur ? 'done' : i === cur ? 'current' : 'upcoming', due, opens,
      daysToDue: due ? daysBetween(asOf, due) : null,
      escalation: arr(c.escalation_days).map(Number), after: s(e?.after) || null,
      generator: s(e?.generator) || null, surface: s(e?.surface) || null, gate: e?.review_gate ? arr(e.review_gate.pass_on).map(s) : null,
      events: claimLog.filter((x) => (!x.fy || x.fy === fy.fy) && ((st.id === 'costing' && x.event === 'sred.costs.rolled-up') || (st.id === 'in-review' && x.event === 'sred.review.completed') || (x.event === 'sred.claim.status-changed' && x.to === st.id))),
    };
  });
};

// ── how each number is made: the rules the views link to ──
const RULES = {
  'deadline.dates': { label: 'Target and hard deadline', rule: 'Target date = fiscal year end + 15 months (a 3-month buffer). Hard deadline = fiscal year end + 18 months: statutory; missing it forfeits the year\'s claim.' },
  'deadline.tier': { label: 'Escalation tier', rule: 'More than 180 days to the hard deadline: on track. 180 or fewer: warning. 90 or fewer: critical. Past it: forfeited. Tiers fired are recorded in state/sred.json.' },
  'tile.tu': { label: 'Section E · uncertainties', rule: 'One per file in sred/uncertainties/. "With no experiment" counts uncertainties no experiment links to (an experiment\'s linked_tu, or the uncertainty\'s linked_experiments).' },
  'tile.ex': { label: 'Section F · experiments', rule: 'One per file in sred/experiments/. "Cite evidence" counts experiments with evidence_records on the record; "going stale" counts active experiments whose last evidence-log entry is more than 30 days old.' },
  'tile.adv': { label: 'Section G · advancements', rule: 'One per file in sred/advancements/. Each must link at least one uncertainty and one experiment.' },
  'tile.evidence': { label: 'Evidence entries', rule: 'Lines in sred/evidence-log.ndjson, append-only. Back-filled: logged more than 7 days after the work date, flagged backfilled: true, and disclosed rather than hidden.' },
  'tile.effort': { label: 'Recorded effort', rule: 'The sum of people_involved[].eligible_days across experiments. A floor estimate from the records, not timesheets.' },
  'tile.findings': { label: 'Open findings', rule: 'Gap checks run by this view over the records (below). Severity is audit risk to the record, never eligibility. The validator (check.py) runs a further rule set.' },
  'evidence.fresh': { label: 'Evidence freshness', rule: 'An active experiment with no evidence-log entry for more than 14 days is slowing (low); more than 30 days, going stale (medium).' },
  'evidence.backfill': { label: 'Back-filled entry', rule: 'An entry whose logged_at is more than 7 days after its work date. It must carry backfilled: true; the validator fails one that does not.' },
  'chain.state': { label: 'Chain state', rule: 'Complete: every experiment under the uncertainty has an advancement. Partial: some do. Broken: no experiment at all.' },
  'tu.identified': { label: 'Identified before the work', rule: 'An uncertainty should be recorded before the experiments that test it. A gap is flagged; a capture_note explaining when the record was written lowers it to low.' },
  'finding.tu-no-ex': { label: 'Uncertainty with no experiment', rule: 'High: no experiment record links to the uncertainty.' },
  'finding.tu-after-ex': { label: 'Uncertainty identified after the work began', rule: 'Medium, or low with a capture note: identified_date is after a linked experiment\'s start_date.' },
  'finding.anchor-mismatch': { label: 'Anchored to a milestone that has not started', rule: 'Medium: a linked milestone is planned or at 0% while the record is active or cites dated work.' },
  'finding.ex-no-tu': { label: 'Experiment with no uncertainty', rule: 'High: no linked_tu.' },
  'finding.ex-no-evidence': { label: 'Experiment with no evidence', rule: 'Medium: no evidence_records and no evidence-log entry names it.' },
  'finding.ex-no-results': { label: 'Experiment with no documented outcome', rule: 'High: observations_and_results is empty.' },
  'finding.ex-no-adv': { label: 'Completed experiment with no advancement', rule: 'Low; medium once complete for more than 90 days.' },
  'finding.ex-no-log': { label: 'Active experiment absent from the evidence log', rule: 'Medium: active, and no evidence-log entry names it.' },
  'finding.ex-stale': { label: 'Evidence capture slowing or stale', rule: 'Low after 14 days without an evidence entry; medium after 30.' },
  'finding.adv-no-ex': { label: 'Advancement with no experimental basis', rule: 'High: linked_experiments is empty.' },
  'finding.adv-no-tu': { label: 'Advancement with no uncertainty', rule: 'High: linked_tu is empty.' },
  'finding.no-adv-at-all': { label: 'Section G is empty', rule: 'High: experiments recorded, no advancement anywhere.' },
  'finding.nothing-recorded': { label: 'Nothing recorded yet', rule: 'Medium: no uncertainty and no experiment. An empty facility passes every check, so this says it is not reviewable.' },
  'finding.yaml-unreadable': { label: 'Record could not be read', rule: 'High: the file does not parse; every other check is incomplete until it does.' },
  'finding.counter-drift': { label: 'State counters drifted', rule: 'Medium: state/sred.json counters differ from the files on disk.' },
  'gate.innovation-criteria-reviewed': { label: 'Innovation criteria reviewed', rule: 'Clear when sred/criteria.yaml has status: reviewed (the project lead signed it off).' },
  'gate.sr-ed-advisor-engaged': { label: 'SR&ED advisor engaged', rule: 'Clear when the manifest names an engaged advisor (capabilities.sred.advisor.engaged: true).' },
  'gate.every-uncertainty-has-an-experiment': { label: 'Every uncertainty has an experiment', rule: 'Clear when each uncertainty has at least one linked experiment.' },
  'gate.every-experiment-has-evidence': { label: 'Every experiment has evidence', rule: 'Clear when each experiment cites records or appears in the evidence log.' },
  'gate.section-g-has-a-claim': { label: 'Section G has a claim', rule: 'Clear when at least one advancement is recorded.' },
  'gate.effort-from-prospective-time-records': { label: 'Effort from prospective time records', rule: 'Clear when no reconstruction basis (cost_effort_basis) is on file: the effort figures come from records kept at the time.' },
  'gate.evidence-candidates-all-confirmed': { label: 'Evidence candidates all confirmed', rule: 'Clear when sred/inbox/ is empty: every harvested proposal confirmed or rejected by a person.' },
  'inbox.confirm': { label: 'Proposed, never appended', rule: 'The harvester drops candidates into sred/inbox/. None reaches the evidence log until a person confirms it (confirm_evidence); a rejection is logged with its reason. The work date comes from the source, not the day of confirming.' },
  'inbox.tier': { label: 'Source tiers', rule: 'Tier 1 (commits, builds, Jira, Confluence versions) carries server-side timestamps and stands as primary evidence. Tier 2 (Slack, Docs, email, notes) is author-editable: it must keep a verbatim excerpt and permalink, and corroborates rather than stands alone.' },
  'inbox.corroboration': { label: 'Corroboration', rule: 'For a cluster: the number of distinct tier-1 source types in it (an issue, a commit and a build make 3). Tier-2 members join a cluster but never raise the count.' },
  'cost.rollup': { label: 'Cost roll-up', rule: 'rollup_costs sums people_involved[].eligible_days per person per experiment into the fiscal year\'s worksheet rollup block. It never overwrites the lines a person entered; it writes beside them and lists the differences.' },
  'cost.categories': { label: 'Cost categories', rule: 'Three, from the pack: eligible experimental, partially eligible support, non-eligible routine. Which line belongs where is settled with the advisor.' },
  'criteria.layers': { label: 'Three layers', rule: 'Layer 0 is CRA\'s test, shipped with the capability and not editable. Layer 1 is the company lens (sred/company-criteria.yaml, or a filled pack profile). Layer 2 is this project\'s criteria (sred/criteria.yaml). Each narrows what gets captured; none may contradict Layer 0, and none is an eligibility argument.' },
  'criteria.clarify': { label: 'Clarifications', rule: 'Added, never rewritten: each is dated, tied to the part it clarifies and logged as sred.criteria.clarified. Changing an area, a placement or the routine list is a criteria change instead: it goes through the monthly theme review or define_criteria and is logged as sred.criteria.updated. Criteria drift is audit-relevant.' },
  'criteria.signoff': { label: 'Sign-off', rule: 'The criteria are a draft until the project lead reviews them (status: reviewed). The handoff gate "Innovation criteria reviewed" reads this.' },
  'validator.run': { label: 'The validator', rule: 'capabilities/sred/validator/scripts/check.py: pass/fail/warn rules over the sred records (traceability, schema, evidence, criteria, inbox). A fail blocks nothing by itself; it names a record an assessor would question.' },
  'trace.ladder': { label: 'The chain ladder', rule: 'Six facts about the record, in order. Identified: the uncertainty exists. Under test: an experiment links to it. Evidenced: the experiment has at least one evidence-log entry. Advanced: an advancement lists the experiment. Reviewed: a review is logged for the claim year (sred.review.completed) and no high finding is open on the chain. In the package: the claim year has reached advisor handoff. The furthest step is the last one true with every step before it true. None of this is an eligibility determination.' },
  'trace.caution': { label: 'A step with a caution', rule: 'Evidenced carries a caution when every entry is back-filled, when some are, or when no entry names a source record (a commit, build or issue with its own timestamp). A caution never stops the next step from showing.' },
  'trace.todo': { label: 'What to do next', rule: 'One row per open finding on the chain (this view\'s gap checks and the validator\'s), per evidence candidate waiting in the inbox for the experiment, per caution on the ladder, and for the first ladder step not yet true. Each carries a request to hand to Claude; nothing is changed from this view.' },
  'trace.replay': { label: 'Replay by month', rule: 'Each month shows the record as it stood at that month\'s end. A record appears from its sred.*.created event, or from its own date when the log has none. An evidence entry appears from the day it was logged, not the day of the work, so back-filled entries arrive late, as they did. The months start at the first claim year\'s first month and are read against the claim years: each claim year runs from the day after its year end a year earlier to its year end (FY2026 with a 30 June year end is 1 July 2025 to 30 June 2026), not the calendar year. Months outside the selected claim year are dimmed.' },
  'gate.claim-identity-confirmed': { label: 'Claim identity confirmed', rule: 'Shown when the manifest\'s sred block still carries ASSUMED, CONFIRM, TODO or UNCONFIRMED notes.' },
};

const entity = (e, kind) => ({
  kind, id: s(e.id), slug: s(e.slug), status: s(e.status) || null,
  claim_fy: s(e.claim_fy) || (s(e.fiscal_year) ? 'FY' + s(e.fiscal_year) : null),
  title: s(e.slug).replace(/-/g, ' '),
  narrative: [
    ['Uncertainty', s(e.uncertainty_statement)],
    ['Standard-practice gap', s(e.standard_practice_gap)],
    ['Hypothesis', s(e.hypothesis)],
    ['Method and trials', s(e.method_and_trials)],
    ['Observations and results', s(e.observations_and_results)],
    ['Advancement', s(e.advancement_statement)],
    ['Knowledge gained', s(e.knowledge_gained)],
    ['Limitations', s(e.limitations)],
    ['Resolution', s(e.resolution)],
    ['Capture note', s(e.capture_note)],
  ].filter(([, v]) => v).map(([k, v]) => [k, reflow(v)]),
  dates: [
    ['Identified', s(e.identified_date)], ['Work start', s(e.work_start_date)],
    ['Start', s(e.start_date)], ['End', s(e.end_date)], ['Established', s(e.established_date)],
  ].filter(([, v]) => v),
  linked_tu: s(e.linked_tu) || null,
  linked_experiments: arr(e.linked_experiments).map(s),
  linked_milestones: arr(e.linked_milestones).map(shortId).map((m) => ({
    id: m, status: s(milestones[m]?.status) || null,
    percent: milestones[m] ? Number(milestones[m].percent_complete) || 0 : null,
    title: s(milestones[m]?.title) || null,
  })),
  evidence_records: arr(e.evidence_records).map((r) => ({
    type: s(r?.type), reference: s(r?.reference), date: s(r?.date), description: s(r?.description),
  })),
  people: arr(e.people_involved).map((p) => ({ name: s(p?.name), role: s(p?.role), days: Number(p?.eligible_days) || 0 })),
  review_notes: arr(e.review_notes).map(reviewNote).filter(Boolean),
  days: kind === 'ex' ? exDays(e) : null,
  lastEvidence: kind === 'ex' ? lastEvidenceDate(e.id) : null,
  evidenceGap: kind === 'ex' ? (lastEvidenceDate(e.id) ? sinceAsOf(lastEvidenceDate(e.id)) : null) : null,
  logCount: evidenceFor(s(e.id), kind === 'tu' ? 'tu_id' : kind === 'ex' ? 'ex_id' : 'adv_id').length,
  figure: kind === 'ex' ? effortFigure(s(e.id)) : null,
  // drill-down (read-only views): the theme it sits under, its chain, its revisions and its findings
  theme: themeOf(e, kind),
  experiments: kind === 'tu' ? exsForTu(s(e.id)).map((x) => s(x.id)) : kind === 'adv' ? arr(e.linked_experiments).map(s) : [],
  advancements: kind === 'tu' ? [...new Set(exsForTu(s(e.id)).flatMap((x) => advsForEx(x.id).map((a) => s(a.id))))] : kind === 'ex' ? advsForEx(s(e.id)).map((a) => s(a.id)) : [],
  identifiedLagDays: kind === 'tu' ? (() => { const firstEx = exsForTu(s(e.id)).map((x) => s(x.start_date)).filter(Boolean).sort()[0]; const d = firstEx ? daysBetween(firstEx, s(e.identified_date)) : null; return d; })() : null,
  revisions: arr(e.revisions).map((r) => ({ date: s(r?.date || r?.at), by: s(r?.by), reason: s(r?.reason), fields: Array.isArray(r?.fields) ? r.fields.map(s) : Object.keys(r?.changes || r?.prior || {}) })),
  evidenceKey: kind === 'tu' ? 'tu' : kind === 'ex' ? 'ex' : 'adv',
});

// ── criteria and setup (Addendum F): what the project is looking for, the strategy in play, and how it changed ──
const setup = (() => {
  const quiet = (p) => { const t = readText(p); try { return t ? parseYaml(t) : null; } catch { return null; } };
  const blank = (v) => !s(v) || /^<.*>$/.test(s(v)) || /^\[.*\]$/.test(s(v).replace(/\s+/g, ' ').trim());
  const list = (v) => arr(v).map((x) => (typeof x === 'string' ? x : s(x?.label || x?.text || x?.id || JSON.stringify(x)))).filter((x) => !blank(x));
  const baseline = quiet(path.join(HERE, '..', 'schema', 'eligibility-baseline.yaml')) || {};
  // Layer 1 resolution (pack profile innovation-criteria.yaml): the substrate's company file, else a filled profile, else none
  const packId = s(capSred.pack) || 'sred-canada';
  const companyFile = path.join(SRED, 'company-criteria.yaml');
  const profile = quiet(path.join(HERE, '..', 'packs', packId, 'profiles', 'innovation-criteria.yaml'));
  const companyRaw = fs.existsSync(companyFile) ? quiet(companyFile) : (profile && !blank(profile.company) ? profile : null);
  const company = companyRaw && !blank(companyRaw.company) ? {
    source: fs.existsSync(companyFile) ? 'sred/company-criteria.yaml' : `pack ${packId} · profiles/innovation-criteria.yaml`,
    company: s(companyRaw.company),
    fields: arr(companyRaw.fields_of_science).filter((f) => f && !blank(f.code)).map((f) => ({ code: s(f.code), label: s(f.label) })),
    baseline: list(companyRaw.technology_baseline),
    accepted: list(companyRaw?.exemplars?.accepted), withdrawn: list(companyRaw?.exemplars?.withdrawn_or_rejected),
    riskyPatterns: list(companyRaw?.house_language?.additional_risky_patterns),
    advisorGuidance: blank(companyRaw.advisor_guidance) ? null : reflow(companyRaw.advisor_guidance),
  } : null;
  const c = criteria || {};
  const hints = c.harvester_hints && typeof c.harvester_hints === 'object' ? c.harvester_hints : {};
  const hintRows = [];
  for (const [k, v] of Object.entries(hints)) {
    if (Array.isArray(v)) { if (list(v).length) hintRows.push({ where: k, what: list(v) }); }
    else if (v && typeof v === 'object') for (const [kk, vv] of Object.entries(v)) { const vals = Array.isArray(vv) ? list(vv) : blank(vv) ? [] : [s(vv)]; if (vals.length) hintRows.push({ where: `${k} · ${kk}`, what: vals }); }
  }
  // the latest confirmed verdict per theme, from the monthly reviews' placements
  const verdicts = {};
  for (const e of activity) if (s(e.event) === 'sred.criteria.updated' && Array.isArray(e.placements) && s(e.ts || e.timestamp).slice(0, 10) <= asOf) for (const pl of e.placements) if (pl?.verdict) verdicts[s(pl.area)] = { verdict: s(pl.verdict), at: s(e.ts || e.timestamp).slice(0, 10), why: s(pl.why) };
  const clar = arr(c.clarifications).filter((x) => x && typeof x === 'object').map((x) => ({ date: s(x.date), by: s(x.by) || null, about: s(x.about) || 'lens', text: reflow(x.text) }));
  const areas = arr(c.candidate_uncertainty_areas).filter((a) => a && typeof a === 'object').map((a) => {
    const id = s(a.id) || s(a.label) || s(a.area);
    return {
      id, label: s(a.label) || s(a.area) || id, description: blank(a.description) ? null : reflow(a.description),
      tus: arr(a.linked_tus).map(s), milestones: arr(a.linked_milestones).map(shortId),
      evolution: s(a.evolution) || null, position: s(a.stage_position) || null, status: s(a.theme_status) || 'active',
      why: s(a.evolution_why) || null, placedOn: s(a.placed_on) || null, placedBy: s(a.placed_by) || null,
      strategy: verdicts[id] || null, clarifications: clar.filter((x) => x.about === `area:${id}`),
    };
  });
  const history = activity.filter((e) => /^sred\.criteria\.(updated|clarified)$/.test(s(e.event)) && s(e.ts || e.timestamp).slice(0, 10) <= asOf)
    .map((e) => ({
      at: s(e.ts || e.timestamp).slice(0, 10), by: s(e.actor) || null, event: s(e.event), review: s(e.review) || null, status: s(e.status) || null,
      added: arr(e.areas_added).map(s), removed: arr(e.areas_removed).map(s),
      placements: arr(e.placements).map((pl) => ({ area: s(pl?.area), evolution: s(pl?.evolution), position: s(pl?.stage_position), verdict: s(pl?.verdict) || null })),
      about: s(e.about || e?.fields?.about) || null, text: s(e.text || e?.fields?.text) || null, summary: s(e.summary) || null,
    })).sort((a, b) => b.at.localeCompare(a.at));
  const cadences = (() => {
    const pack = quiet(path.join(HERE, '..', 'packs', packId, 'reporting-matrix-defaults.yaml'));
    const local = quiet(path.join(FAC, 'reporting-matrix.yaml'));
    const byId = {};
    for (const e of arr(pack?.defaults || pack?.entries)) if (e && e.id) byId[s(e.id)] = { ...e, _from: 'pack default' };
    for (const e of arr(local?.entries)) if (e && e.id && /^sred\./.test(s(e.id))) byId[s(e.id)] = { ...e, _from: 'this project' };
    const say = (cad) => { const k = s(cad?.kind); if (k === 'deadline') return `${s(cad.offset_months) || 0} months after the fiscal year end`; if (cad?.on_event || cad?.on) return `when ${s(cad.on_event || cad.on)} happens`; return [k, s(cad?.day || cad?.alignment)].filter(Boolean).join(' · ') || '—'; };
    return Object.values(byId).map((e) => ({ id: s(e.id), report: s(e.report), when: say(e.cadence || {}), description: s(e.description).split('\n')[0] || null, generator: s(e.generator), surface: s(e.surface), from: e._from }));
  })();
  return {
    path: 'sred/criteria.yaml', exists: !!criteria,
    claim: {
      claimant: s(capSred.claimant_org) || null, bn: s(capSred.claimant_bn) || null, fiscalYearEnd: s(capSred.fiscal_year_end).replace(/^--/, '') || null,
      fieldOfScience: s(capSred.field_of_science_default) || null, pack: packId, version: s(capSred.version) || null,
      advisor: capSred?.advisor?.engaged === true ? (s(capSred.advisor.contact) || 'engaged') : null,
    },
    status: s(c.status) || null, reviewedBy: s(c.reviewed_by) || null, reviewedOn: s(c.reviewed_on || c.reviewed_date) || null,
    refresh: s(c?.review?.refresh_cadence) || null, lastRefreshed: s(c?.review?.last_refreshed) || null,
    lens: blank(c.capture_lens) ? null : reflow(c.capture_lens), standardPractice: blank(c.standard_practice) ? null : reflow(c.standard_practice),
    evidenceExpected: list(c.evidence_expected), routine: list(c.declared_routine), hints: hintRows, areas, clarifications: clar,
    company, cadences,
    layer0: { questions: arr(baseline.five_questions).map((q) => ({ id: s(q.id), question: s(q.question) })), fieldRule: reflow(baseline.field_level_rule), neverEligible: list(baseline.not_eligible_regardless_of_criteria) },
    history,
  };
})();

// ── the validator's verdict (check.py), when Python is on hand; the view says so when it is not ──
const validator = (() => {
  const script = path.join(HERE, '..', 'validator', 'scripts', 'check.py');
  if (!fs.existsSync(script)) return { available: false, reason: 'check.py is not installed beside this builder' };
  const py = process.env.PROJECT_STATE_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  const env = { ...process.env, PYTHONUTF8: '1' };
  const run = (args) => spawnSync(py, [script, ...args], { encoding: 'utf8', timeout: 30000, env, maxBuffer: 8 << 20 });
  const r = run([FAC, '--as-of', asOf, '--json']);
  if (r.error || ![0, 1].includes(r.status)) return { available: false, reason: r.error ? `${py} could not run (${r.error.code || r.error.message})` : `check.py exited ${r.status}: ${s(r.stderr).split('\n').filter(Boolean).slice(-1)[0] || ''}` };
  let res, catalogue = [];
  try { res = JSON.parse(r.stdout); } catch { return { available: false, reason: 'check.py did not return JSON' }; }
  try { catalogue = JSON.parse(run(['--rules', '--json']).stdout); } catch { catalogue = []; }
  return {
    available: true, fails: res.fails, warns: res.warns, notChecked: arr(res.not_checked).map((x) => (typeof x === 'string' ? x : s(x.rule || x.name) + (x.why ? ` — ${s(x.why)}` : ''))),
    findings: arr(res.findings).map((f) => ({ severity: s(f.severity), rule: s(f.rule), path: s(f.path), entity: s(f.entity), message: s(f.message), ids: [...new Set((s(f.entity) + ' ' + s(f.path)).match(/\b(TU|EX|ADV)-\d+/g) || [])] })),
    rules: arr(catalogue).filter((x) => x && x.rule).map((x) => ({ rule: s(x.rule), severity: s(x.severity), source: s(x.source), checks: s(x.checks) })),
  };
})();

// ── effort and costs: eligible days by person and experiment, and each fiscal year's worksheet ──
const costs = (() => {
  const byEx = exs.map((e) => ({ ex: s(e.id), title: s(e.slug).replace(/-/g, ' '), fy: s(e.claim_fy) || null, days: exDays(e), people: arr(e.people_involved).map((p) => ({ name: s(p?.name), days: Number(p?.eligible_days) || 0 })) }));
  const people = {};
  for (const x of byEx) for (const p of x.people) { const k = p.name || '—'; people[k] = people[k] || { name: k, days: 0, experiments: {} }; people[k].days += p.days; people[k].experiments[x.ex] = (people[k].experiments[x.ex] || 0) + p.days; }
  const worksheets = costFiles.filter((x) => x.data && (x.data.categories || x.data.rollup || x.data.fiscal_year)).map((x) => {
    const cats = x.data.categories && typeof x.data.categories === 'object' ? x.data.categories : {};
    return {
      file: `sred/cost-tracking/${x.file}`, fy: s(x.data.fiscal_year) || x.file.replace(/-costs\.ya?ml$/, ''),
      categories: Object.entries(cats).map(([k, v]) => ({ id: k, label: k.replace(/_/g, ' '), lines: arr(v).map((l) => ({ person: s(l?.person || l?.name), role: s(l?.role), days: l?.days ?? null, amount: l?.amount ?? null, experiments: arr(l?.linked_ex || l?.experiments || l?.linked_experiments).map(s), basis: s(l?.basis || l?.basis_note) })) })),
      rollup: x.data.rollup && typeof x.data.rollup === 'object' ? { computedAt: s(x.data.rollup.computed_at) || null, totals: x.data.rollup.totals || null, discrepancies: arr(x.data.rollup.discrepancies).map((d) => (typeof d === 'string' ? d : JSON.stringify(d))) } : null,
    };
  });
  return { byEx, byPerson: Object.values(people).sort((a, b) => b.days - a.days), worksheets, totalDays: byEx.reduce((n, x) => n + x.days, 0) };
})();

// ── the trace (docs/SRED-TRACE-GRAPH-SPEC.md): each line of work, uncertainty → experiment → evidence →
// advancement → claim record, one row per experiment, with how far the record has come. Compiled from what
// exists; nothing is written, and nothing here says whether the work is eligible.
const trace = (() => {
  const TIER1 = /^(code_commit|commit|ci_build|build|jira_issue|issue|confluence_version|pull_request|test_output)$/;
  const fys = fiscalYearsDated;
  const projectName = s(manifest?.project?.name) || path.basename(FAC);
  const isBack = (e) => e.backfilled === true || /BACK-?FILL/i.test(s(e.description)) || /back-?fill/i.test(s(e.logged_by));
  const existsAt = (e) => s(e.logged_at || e.timestamp).slice(0, 10) || s(e.date);
  const created = (id, fallback) => {
    const ev = activity.find((x) => /^sred\.(tu|ex|adv)\.created$/.test(s(x.event)) && [x.id, x.entity, x.entity_id, x.record].some((v) => s(v) === id));
    return (ev && s(ev.ts || ev.timestamp).slice(0, 10)) || s(fallback) || null;
  };
  const since = {};
  for (const t of tus) since[s(t.id)] = created(s(t.id), t.identified_date);
  for (const e of exs) since[s(e.id)] = created(s(e.id), e.start_date);
  for (const a of advs) since[s(a.id)] = created(s(a.id), a.established_date);
  const title = (e) => s(e.slug).replace(/-/g, ' ');
  const fyName = (e) => (e ? s(e.claim_fy) || (s(e.fiscal_year) ? (/^FY/i.test(s(e.fiscal_year)) ? s(e.fiscal_year) : 'FY' + s(e.fiscal_year)) : '') : '');
  const fyOf = (...es) => es.map(fyName).find(Boolean) || null;
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + 's'}`;

  // rows: one per experiment; an uncertainty with none still gets a row, and so does an experiment with no uncertainty
  const pairs = [];
  for (const tu of tus) {
    const l = exsForTu(tu.id).slice().sort((a, b) => s(a.start_date).localeCompare(s(b.start_date)) || s(a.id).localeCompare(s(b.id)));
    if (l.length) for (const ex of l) pairs.push({ tu, ex }); else pairs.push({ tu, ex: null });
  }
  for (const ex of exs) if (!pairs.some((r) => r.ex === ex)) pairs.push({ tu: null, ex });
  const areas = arr(criteria?.candidate_uncertainty_areas).filter((a) => a && typeof a === 'object');
  const bandOf = (tu) => { const a = tu ? areaForTu(s(tu.id)) : null; return a ? s(a.id) || s(a.label) || s(a.area) : '~none'; };
  const bandRank = (id) => { const i = areas.findIndex((a) => (s(a.id) || s(a.label) || s(a.area)) === id); return i === -1 ? areas.length : i; };
  pairs.sort((a, b) => bandRank(bandOf(a.tu)) - bandRank(bandOf(b.tu)) || s(a.tu?.identified_date).localeCompare(s(b.tu?.identified_date)) || s(a.tu?.id).localeCompare(s(b.tu?.id)));

  const evOf = (exId, cutoff) => evidence.filter((e) => s(e.ex_id) === exId && existsAt(e) <= cutoff);
  const evFacts = (exId, cutoff) => {
    const ev = evOf(exId, cutoff), d = ev.map((e) => s(e.date)).filter(Boolean).sort();
    return {
      count: ev.length, first: d[0] || null, last: d[d.length - 1] || null,
      failed: ev.filter((e) => s(e.entry_type) === 'failure').length, backfilled: ev.filter(isBack).length,
      named: ev.filter((e) => s(e.record_reference)).length,
      sources: [...new Set(ev.filter((e) => s(e.record_reference) && (Number(e.tier) === 1 || TIER1.test(s(e.record_type)))).map((e) => s(e.record_type)))],
    };
  };
  const statusAt = (fy, cutoff) => {
    const ch = claimLog.filter((x) => x.event === 'sred.claim.status-changed' && x.to && (!x.fy || x.fy === fy));
    if (!ch.length) return s(fys[fy]?.claim_status) || null;
    const past = ch.filter((x) => x.at <= cutoff);
    return past.length ? past[past.length - 1].to : 'capturing';
  };
  const ladder = (r, cutoff) => {
    const tuId = r.tu ? s(r.tu.id) : null, exId = r.ex ? s(r.ex.id) : null;
    const on = (id) => !!id && !!since[id] && since[id] <= cutoff;
    const f = exId ? evFacts(exId, cutoff) : { count: 0 };
    const adv = exId ? advsForEx(exId).filter((a) => on(s(a.id))) : [];
    const fy = fyOf(r.ex, r.tu);
    const ids = [tuId, exId, ...adv.map((a) => s(a.id))].filter(Boolean);
    const review = claimLog.filter((x) => x.event === 'sred.review.completed' && (!x.fy || x.fy === fy) && x.at <= cutoff).slice(-1)[0] || null;
    const highOpen = findings.some((x) => x.severity === 'high' && x.ids.some((i) => ids.includes(i)));
    const st = statusAt(fy, cutoff);
    const packed = claimLog.find((x) => x.event === 'sred.claim.status-changed' && ['advisor-handoff', 'filed'].includes(x.to) && (!x.fy || x.fy === fy) && x.at <= cutoff) || null;
    const cautions = [];
    if (f.count && f.backfilled === f.count) cautions.push(f.count === 1 ? 'the entry is back-filled' : 'every entry is back-filled');
    else if (f.backfilled) cautions.push(`${f.backfilled} of ${f.count} back-filled`);
    if (f.count && !f.named) cautions.push(f.count === 1 ? 'the entry names no source record' : 'no entry names a source record');
    const advDates = adv.map((a) => s(a.established_date)).filter(Boolean).sort();
    const steps = [
      { id: 'identified', label: 'Identified', done: on(tuId), date: r.tu ? s(r.tu.identified_date) || null : null, note: tuId ? `${tuId}${s(r.tu.capture_note) ? ', ' + s(r.tu.capture_note) : ''}` : 'no uncertainty linked' },
      { id: 'under-test', label: 'Under test', done: on(exId), date: r.ex ? s(r.ex.start_date) || null : null, note: exId ? `${exId} opened` : 'no experiment recorded' },
      { id: 'evidenced', label: 'Evidenced', done: f.count > 0, date: f.first || null, note: f.count ? plural(f.count, 'entry', 'entries') : 'no evidence entry yet', caution: cautions.join('; ') || null },
      { id: 'advanced', label: 'Advanced', done: adv.length > 0, date: advDates[0] || null, note: adv.length ? `${adv.map((a) => s(a.id)).join(', ')} established` : 'no advancement recorded' },
      { id: 'reviewed', label: 'Reviewed', done: !!review && !highOpen, date: review ? review.at : null, note: review ? (highOpen ? 'reviewed, with a high finding still open on this chain' : `review recorded${review.verdict ? ': ' + review.verdict : ''}`) : `no reviewer verdict for ${fy || 'the claim year'}` },
      { id: 'packaged', label: 'In the package', done: ['advisor-handoff', 'filed'].includes(s(st)), date: packed ? packed.at : null, note: ['advisor-handoff', 'filed'].includes(s(st)) ? `the claim is at ${s(st).replace(/-/g, ' ')}` : `the claim is ${st ? 'still ' + s(st).replace(/-/g, ' ') : 'not opened'}` },
    ];
    let reached = 0;
    while (reached < steps.length && steps[reached].done) reached += 1;
    return { steps, reached };
  };

  const NEXT = {
    identified: ['Link the uncertainty this work tests', 'Link an existing TU, or record the uncertainty the work was investigating.', ['ex-no-tu']],
    'under-test': ['Record the experiment', 'Record the experimental work as an EX, or leave this uncertainty out of the claim.', ['tu-no-ex']],
    evidenced: ['Log the first evidence entry', 'Append an evidence-log entry for the work, dated when it happened.', ['ex-no-evidence', 'ex-no-log']],
    advanced: ['No advancement yet', 'When the results support one, record a narrow advancement proportionate to what was observed.', ['ex-no-adv']],
    reviewed: ['Ask for a review', 'Run the audit-risk review for the claim year so this chain has a reviewer verdict.', []],
    packaged: ['Not in the package yet', 'The claim year moves to advisor handoff once it is reviewed; a person records that.', []],
  };
  const sevRank2 = { high: 0, medium: 1, low: 2 };
  const rows = pairs.map((r) => {
    const tuId = r.tu ? s(r.tu.id) : null, exId = r.ex ? s(r.ex.id) : null;
    const adv = exId ? advsForEx(exId) : [];
    const ids = [tuId, exId, ...adv.map((a) => s(a.id))].filter(Boolean);
    const fy = fyOf(r.ex, r.tu);
    const L = ladder(r, asOf);
    const running = r.ex && !['complete', 'abandoned'].includes(s(r.ex.status));
    const f = exId ? evFacts(exId, asOf) : null;
    const gap = running && f && f.last ? sinceAsOf(f.last) : null;
    const waiting = exId ? inbox.filter((x) => s(x.suggested_ex) === exId) : [];
    const notes = r.tu ? arr(r.tu.review_notes).map(reviewNote).filter((n) => n && !n.resolved) : [];
    const who = exId || tuId;
    const ask = (what, skill = 'project-sred-tracker') => `SR&ED on ${projectName}, ${who}: ${what} Use ${skill}.`;
    const todo = [];
    const mine = findings.filter((x) => x.ids.some((i) => ids.includes(i)));
    for (const x of mine) todo.push({ source: 'finding', severity: x.severity, title: x.title, detail: x.detail, action: x.action, rule: x.rule, request: ask(`${x.title}. ${x.detail} ${x.action}`) });
    if (validator.available) for (const x of validator.findings.filter((v) => v.ids.some((i) => ids.includes(i)) && !(v.rule === 'ex.evidence-gap' && mine.some((m) => m.code === 'ex-stale')))) {   // the same gap, already reported above
      todo.push({ source: 'validator', severity: x.severity === 'fail' ? 'high' : 'medium', title: `Validator: ${x.rule}`, detail: x.message, action: 'Correct the record so the rule passes.', rule: 'validator.run', request: ask(`the validator reports ${x.rule} on ${x.entity || x.path}: ${x.message} Correct the record.`) });
    }
    if (waiting.length) {
      const refs = waiting.flatMap((x) => (Array.isArray(x.records) ? x.records.map((y) => s(y?.reference || y?.ref)) : [s(x?.source?.ref)])).filter(Boolean);
      todo.push({ source: 'inbox', severity: 'medium', title: `${plural(waiting.length, 'evidence candidate')} waiting for ${exId}`, detail: refs.length ? `Proposed by the harvester: ${refs.slice(0, 4).join(', ')}${refs.length > 4 ? ` and ${refs.length - 4} more` : ''}.` : 'Proposed by the harvester, not yet confirmed.', action: 'Confirm each into the evidence log, or reject it with a reason.', rule: 'inbox.confirm', request: ask(`go through the ${plural(waiting.length, 'candidate')} in sred/inbox/ suggested for ${exId} (${waiting.map((x) => s(x._file)).join(', ')}); confirm each into the evidence log or reject it with a reason.`) });
    }
    const evStep = L.steps[2];
    if (evStep.caution) todo.push({ source: 'ladder', severity: 'low', title: 'The evidence carries a caution', detail: `For ${exId}: ${evStep.caution}.`, action: 'Name the commit, build or issue behind each entry, and note where a back-filled date comes from.', rule: 'trace.caution', request: ask(`the evidence carries a caution (${evStep.caution}). For each entry, name the commit, build or issue behind it, and add a note saying where any back-filled date comes from.`) });
    const next = L.steps[L.reached];
    if (next && !(s(r.ex?.status) === 'abandoned' && next.id === 'advanced')) {
      const [t, action, codes] = NEXT[next.id];
      if (!mine.some((x) => codes.includes(x.code))) {
        const skill = next.id === 'reviewed' ? 'project-sred-reviewer' : 'project-sred-tracker';
        todo.push({ source: 'ladder', severity: 'low', title: t, detail: `${next.label}: ${next.note}${next.id === 'advanced' && running ? `; ${exId} is still running` : ''}.`, action, rule: 'trace.ladder', request: ask(`${t.toLowerCase()} (${next.note}). ${action}`, skill) });
      }
    }
    todo.sort((a, b) => sevRank2[a.severity] - sevRank2[b.severity]);
    const mismatch = !!(r.tu && r.ex && s(r.ex.linked_tu) && s(r.ex.linked_tu) !== tuId);
    return {
      key: `${tuId || '-'}:${exId || '-'}`, band: bandOf(r.tu), fy,
      tu: r.tu ? { id: tuId, title: title(r.tu), status: s(r.tu.status) || null, identified: s(r.tu.identified_date) || null, since: since[tuId], notes: notes.length, noteSeverity: notes.map((n) => n.severity).sort((a, b) => (sevRank2[a] ?? 3) - (sevRank2[b] ?? 3))[0] || null, loose: evidence.filter((e) => s(e.tu_id) === tuId && !s(e.ex_id)).length } : null,
      ex: r.ex ? { id: exId, title: title(r.ex), status: s(r.ex.status) || null, start: s(r.ex.start_date) || null, end: s(r.ex.end_date) || null, days: exDays(r.ex), since: since[exId], abandoned: s(r.ex.status) === 'abandoned', running } : null,
      evidence: r.ex ? { ...f, gapDays: gap, tone: gap === null ? null : gap <= 14 ? 'g' : gap <= 30 ? 'a' : 'r', waiting: { candidates: waiting.filter((x) => !Array.isArray(x.records)).length, clusters: waiting.filter((x) => Array.isArray(x.records)).length, files: waiting.map((x) => s(x._file)) } } : null,
      adv: adv.map((a) => ({ id: s(a.id), title: title(a), status: s(a.status) || null, established: s(a.established_date) || null, fy: fyName(a) || null, since: since[s(a.id)], loose: evidence.filter((e) => s(e.adv_id) === s(a.id) && !s(e.ex_id)).length })),
      slot: !r.ex || adv.length ? null : { reason: s(r.ex.status) === 'abandoned' ? `${exId} was abandoned` : s(r.ex.status) === 'complete' ? `${exId} is complete with none recorded` : `${exId} is still running` },
      edges: { tuEx: r.tu && r.ex ? (mismatch ? 'finding' : 'solid') : 'none', exEv: f && f.count ? 'solid' : 'none', evAdv: adv.length ? 'solid' : r.ex ? 'dashed' : 'none', advClaim: adv.some((a) => fyName(a)) ? 'solid' : 'none' },
      ladder: L.steps, reached: L.reached, reachedLabel: L.reached ? L.steps[L.reached - 1].label : null,
      todo, gaps: L.reached < 4 || todo.some((t) => t.source !== 'ladder'),
    };
  });

  const usedBands = [...new Set(rows.map((r) => r.band))];
  const bands = usedBands.map((id) => { const a = areas.find((x) => (s(x.id) || s(x.label) || s(x.area)) === id); return a ? { id, label: s(a.label) || s(a.area) || id, evolution: s(a.evolution) || null, position: s(a.stage_position) || null } : { id, label: 'No theme', evolution: null, position: null }; });
  const fyIds = [...new Set([...Object.keys(fys), ...rows.map((r) => r.fy).filter(Boolean)])].sort();
  // a claim year's own months: the day after (fy_end - 12 months) to fy_end. Not the calendar year unless the year end is 31 Dec.
  const bounds = (fy) => { const end = s(fys[fy]?.fy_end); const prev = end ? addMonthsEom(end, -12) : null; if (!prev) return { from: null, to: null };
    const d = new Date(Date.parse(prev + 'T00:00:00Z') + 864e5).toISOString().slice(0, 10); return { from: d, to: end }; };
  const claims = fyIds.map((fy) => {
    const mineRows = rows.filter((r) => r.fy === fy);
    const st = s(fys[fy]?.claim_status) || null;
    const noAdv = mineRows.filter((r) => r.ex && !r.adv.length && !r.ex.abandoned).length;
    const reviewed = claimLog.some((x) => x.event === 'sred.review.completed' && (!x.fy || x.fy === fy));
    const waiting = mineRows.reduce((n, r) => n + (r.evidence ? r.evidence.waiting.files.length : 0), 0);
    const ask = (what, skill = 'project-sred-tracker') => `SR&ED on ${projectName}, ${fy}: ${what} Use ${skill}.`;
    const open = mineRows.filter((r) => r.ex && !r.adv.length && !r.ex.abandoned).map((r) => r.ex.id);
    const todo = [
      noAdv ? { source: 'ladder', severity: 'low', title: `${plural(noAdv, 'experiment')} without an advancement`, detail: `${open.join(', ')}.`, action: 'Record an advancement where the results support one, or note why none is claimed.', rule: 'trace.ladder', request: ask(`${open.join(', ')} ${noAdv === 1 ? 'has' : 'have'} no advancement. Where the results support one, record a narrow advancement; otherwise note why none is claimed.`) } : null,
      reviewed ? null : { source: 'ladder', severity: 'low', title: 'No reviewer verdict', detail: `No review is logged for ${fy}.`, action: 'Run the audit-risk review for the claim year.', rule: 'trace.ladder', request: ask('run the audit-risk review for the claim year.', 'project-sred-reviewer') },
      waiting ? { source: 'inbox', severity: 'medium', title: `${plural(waiting, 'evidence candidate')} waiting in the inbox`, detail: 'Proposed by the harvester, not yet confirmed.', action: 'Confirm each into the evidence log, or reject it with a reason.', rule: 'inbox.confirm', request: ask('go through sred/inbox/; confirm each candidate into the evidence log or reject it with a reason.') } : null,
    ].filter(Boolean).sort((x, y) => sevRank2[x.severity] - sevRank2[y.severity]);
    return {
      fy, status: st, stage: Math.max(0, CLAIM_STAGES.findIndex((x) => x.id === st)), stages: CLAIM_STAGES.map((x) => ({ id: x.id, label: x.label })),
      counts: { tu: new Set(mineRows.map((r) => r.tu?.id).filter(Boolean)).size, ex: new Set(mineRows.map((r) => r.ex?.id).filter(Boolean)).size, adv: new Set(mineRows.flatMap((r) => r.adv.filter((a) => !a.fy || a.fy === fy).map((a) => a.id))).size },
      missing: [noAdv ? `${plural(noAdv, 'experiment')} without an advancement` : null, reviewed ? null : 'No reviewer verdict', waiting ? `${plural(waiting, 'evidence candidate')} waiting in the inbox` : null].filter(Boolean), todo,
      target: s(fys[fy]?.target_date) || null, hard: s(fys[fy]?.hard_deadline) || null, opened: !!fys[fy], ...bounds(fy),
    };
  });

  // replay: the record as it stood at each month's end
  const firsts = [...Object.values(since), ...evidence.map(existsAt), ...claims.map((c) => c.from)].filter(Boolean).map(monthOf).filter((m) => m <= monthOf(asOf)).sort();
  const months = [];
  if (firsts.length) { let [y, m] = firsts[0].split('-').map(Number); const [ey, em] = monthOf(asOf).split('-').map(Number); while ((y < ey || (y === ey && m <= em)) && months.length < 240) { months.push(`${y}-${String(m).padStart(2, '0')}`); m += 1; if (m > 12) { m = 1; y += 1; } } }
  const frames = {};
  for (const mth of months) {
    const cutoff = mth === monthOf(asOf) ? asOf : `${mth}-31`;
    const ev = {};
    for (const e of exs) { const x = evFacts(s(e.id), cutoff); ev[s(e.id)] = { count: x.count, backfilled: x.backfilled, failed: x.failed, last: x.last }; }
    frames[mth] = {
      present: Object.keys(since).filter((id) => since[id] && since[id] <= cutoff),
      evidence: ev,
      reached: Object.fromEntries(pairs.map((r, i) => [rows[i].key, ladder(r, cutoff).reached])),
      claim: Object.fromEntries(fyIds.map((fy) => [fy, statusAt(fy, cutoff)])),
    };
  }
  return { columns: ['tu', 'ex', 'evidence', 'adv', 'claim'], steps: ['Identified', 'Under test', 'Evidenced', 'Advanced', 'Reviewed', 'In the package'], bands, rows, claims, months, frames };
})();

const DATA = {
  meta: {
    generatedAt: new Date().toISOString(),
    asOf,
    generator: GENERATOR,
    facility: path.basename(FAC),
    projectName: s(manifest?.project?.name) || path.basename(FAC),
    projectLongName: s(manifest?.project?.long_name),
    claimant: s(capSred.claimant_org) || null,
    bn: s(capSred.claimant_bn) || null,
    fiscalYearEnd: s(capSred.fiscal_year_end) || null,
    capabilityVersion: s(capSred.version) || null,
    pack: s(capSred.pack) || null,
    fieldOfScience: s(capSred.field_of_science_default) || null,
    advisorEngaged: capSred?.advisor?.engaged === true,
    sredLead: (arr(manifest?.stakeholders).find((x) => /sred-lead/.test(s(x?.id)))?.contacts?.lead) || null,
    manifestFlags,
  },
  fiscalYears: fyEntries.map((fy) => ({ ...fy, stages: claimYear(fy) })),
  claimLog,
  rules: RULES,
  validator,
  costs,
  setup,
  counters: { declared, actual, drift },
  reviewable: tus.length + exs.length > 0,
  unreadable,
  entities: {
    tu: tus.map((e) => entity(e, 'tu')),
    ex: exs.map((e) => entity(e, 'ex')),
    adv: advs.map((e) => entity(e, 'adv')),
  },
  chains,
  findings,
  gates,
  effort: effortBasis ? {
    id: s(effortBasis.id), title: s(effortBasis.title), created: s(effortBasis.created),
    method: reflow(effortBasis.method), limitations: reflow(effortBasis.limitations),
    supersession: reflow(effortBasis.supersession_policy),
    source: effortBasis.source || null,
    figures: arr(effortBasis.figures).map((f) => ({
      ex: s(f.ex), proportional_h: f.proportional_h ?? null, session_inclusive_h: f.session_inclusive_h ?? null,
      days: Number(f.eligible_days_recorded) || 0, note: s(f.note),
    })),
    advisorHeld: arr(effortBasis.advisor_held_candidates).map((c) => ({
      cluster: s(c.cluster), proportional_h: c.proportional_h ?? null, session_inclusive_h: c.session_inclusive_h ?? null,
    })),
  } : null,
  totals: {
    recordedDays: exs.reduce((n, e) => n + exDays(e), 0),
    evidenceEntries: evidence.length,
    backfilled: evidence.filter((e) => e.backfilled === true || /BACK-?FILL/i.test(s(e.description)) || /back-?fill/i.test(s(e.logged_by))).length,
  },
  evidence: evidence.map((e) => ({
    date: s(e.date), type: s(e.entry_type), tu: s(e.tu_id) || null, ex: s(e.ex_id) || null,
    adv: s(e.adv_id) || null, description: s(e.description), record: s(e.record_reference),
    recordType: s(e.record_type), milestone: s(e.milestone_id) || null, people: arr(e.people).map(s),
    backfilled: e.backfilled === true || /BACK-?FILL/i.test(s(e.description)) || /back-?fill/i.test(s(e.logged_by)),
    loggedAt: s(e.logged_at || e.timestamp).slice(0, 10) || null,
    lagDays: s(e.date) && s(e.logged_at || e.timestamp) ? daysBetween(s(e.date), s(e.logged_at || e.timestamp).slice(0, 10)) : null,
    tier: e.tier ?? null, excerpt: s(e.excerpt) || null, corrects: s(e.corrects) || null,
  })),
  inbox: inbox.map((r) => {
    const records = Array.isArray(r.records) ? r.records.map(inboxRecord) : null;
    const window = inboxWindow(r.window);
    return {
      file: s(r._file), kind: records ? 'cluster' : 'single',
      date: s(r.date) || (window ? window.split(' → ')[0] : '') || (records ? records.map((x) => x.date).filter(Boolean).sort()[0] || '' : ''),
      description: reflow(r.description_draft || r.description),
      suggested: s(r.suggested_ex) || s(r.suggested_tu) || null, people: arr(r.people).map(s),
      source: s(r?.source?.surface), ref: s(r?.source?.ref), proposedBy: s(r.proposed_by),
      records, window,
      waitingDays: (() => { const d0 = (s(r._file).match(/^(\d{4}-\d{2}-\d{2})/) || [])[1] || s(r.date); return d0 ? daysBetween(d0, asOf) : null; })(),
      tier: r.tier ?? null, excerpt: s(r.excerpt) || null,
      corroboration: r.corroboration === undefined || r.corroboration === null ? null : Number(r.corroboration),
    };
  }),
  criteria: criteria ? {
    status: s(criteria.status), reviewedBy: s(criteria.reviewed_by) || null, lastRefreshed: s(criteria?.review?.last_refreshed) || null,
    areas: arr(criteria.candidate_uncertainty_areas).map((a) => ({
      // `area` is the older name for `label`; the validator accepts either (check.py, criteria shape)
      id: s(a.id), label: s(a.label) || s(a.area), tus: arr(a.linked_tus).map(s), milestones: arr(a.linked_milestones).map(s),
    })),
    routine: arr(criteria.declared_routine).map(s),
  } : null,
  themes,
  trace,
};

// ── render ─────────────────────────────────────────────────────────────────
const template = readText(path.join(HERE, 'dashboard.template.html'));
if (template === null) { console.error('dashboard.template.html not found next to the generator'); process.exit(1); }

const payload = JSON.stringify(DATA).replace(/</g, '\\u003c').replace(/[\u2028\u2029]/g, (c) => '\\u202' + (c.charCodeAt(0) === 0x2028 ? '8' : '9'));
const titleText = `${DATA.meta.projectName} SR&ED Status`;
let body = template
  .replace('<!--SRED_DATA-->', payload)
  .replace(/<!--SRED_TITLE-->/g, titleText.replace(/&/g, '&amp;'));

const out = opt.artifact ? body : [
  '<!doctype html>',
  '<html lang="en">',
  '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
  '<style>*,*::before,*::after{box-sizing:border-box}body{margin:0}</style>',
  '</head>',
  '<body>',
  body,
  '</body></html>',
].join('\n');

const outPath = path.resolve(opt.out || path.join(FAC, 'reports', 'adhoc', 'sred-dashboard.html'));
fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, out);
if (opt.json) { fs.mkdirSync(path.dirname(path.resolve(opt.json)), { recursive: true }); fs.writeFileSync(path.resolve(opt.json), JSON.stringify(DATA, null, 2)); }

const sev = (k) => findings.filter((f) => f.severity === k).length;
for (const u of unreadable) console.error(`warning: ${u.file} could not be read and is left out — ${u.error}`);
console.log(`sred-dashboard → ${outPath}`);
console.log(`  as of ${asOf} · ${tus.length} TU · ${exs.length} EX · ${advs.length} ADV · ${evidence.length} evidence entries`);
console.log(`  findings: ${sev('high')} high · ${sev('medium')} medium · ${sev('low')} low · gates clear ${gates.filter((g) => g.clear).length}/${gates.length}`);
