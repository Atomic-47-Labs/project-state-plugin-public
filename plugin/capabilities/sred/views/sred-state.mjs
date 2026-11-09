#!/usr/bin/env node
// Compute the dated fields of state/sred.json from the manifest — step 6 of the memory layer's
// Enable (skills/project-state/SKILL.md): "any dated fields the capability computes at enable time
// are computed now, from the config supplied". The app runs this after its one-click Enable and
// after every setup field it writes (surfaces.yaml → enablement.state_script), so a project
// onboarded from the app gets the same filing clock as one onboarded through sred-onboarding.
//
//   node capabilities/sred/views/sred-state.mjs <project-state dir> [--as-of YYYY-MM-DD]
//
// Additive only: mirrors fiscal_year_end, and adds the fiscal year containing as-of when it is
// missing. Existing fiscal-year entries are never rewritten — the validator reports any that
// disagree with the manifest (check.py state.fy-end / state.deadline). Without fiscal_year_end it
// writes nothing: a guessed year end produces a confidently wrong filing date.

import fs from 'node:fs';
import path from 'node:path';
import { parseYaml } from './lib-yaml.mjs';

const args = process.argv.slice(2);
const dir = args.find((a) => !a.startsWith('--'));
const asOfArg = args.includes('--as-of') ? args[args.indexOf('--as-of') + 1] : null;
if (!dir) {
  console.error('usage: sred-state.mjs <project-state dir> [--as-of YYYY-MM-DD]');
  process.exit(2);
}

const manifest = parseYaml(fs.readFileSync(path.join(dir, 'manifest.yaml'), 'utf8')) || {};
const block = manifest.capabilities?.sred || {};
const fye = String(block.fiscal_year_end ?? '').trim();
const m = /^--(\d{2})-(\d{2})$/.exec(fye);
if (!m) {
  console.log('sred-state: no fiscal_year_end (--MM-DD) in the manifest yet; nothing computed');
  process.exit(0);
}

const iso = (d) => d.toISOString().slice(0, 10);
const lastDay = (y, mo) => new Date(Date.UTC(y, mo + 1, 0)).getUTCDate();
// d + n months; a month-end date stays a month-end (2026-12-31 + 18 → 2028-06-30), as check.py add_months
function addMonths(d, n) {
  const y0 = d.getUTCFullYear(), m0 = d.getUTCMonth(), day = d.getUTCDate();
  const t = m0 + n, y = y0 + Math.floor(t / 12), mo = ((t % 12) + 12) % 12;
  const eom = day === lastDay(y0, m0);
  return new Date(Date.UTC(y, mo, eom ? lastDay(y, mo) : Math.min(day, lastDay(y, mo))));
}

const asOf = asOfArg ? new Date(asOfArg + 'T00:00:00Z') : new Date(new Date().toISOString().slice(0, 10) + 'T00:00:00Z');
const mo = Number(m[1]) - 1, day = Number(m[2]);
const endIn = (y) => new Date(Date.UTC(y, mo, Math.min(day, lastDay(y, mo))));
// the fiscal year containing as-of ends on the first year end on or after it
let fyEnd = endIn(asOf.getUTCFullYear());
if (fyEnd < asOf) fyEnd = endIn(asOf.getUTCFullYear() + 1);

const statePath = path.join(dir, 'state', 'sred.json');
let state = {};
try { state = JSON.parse(fs.readFileSync(statePath, 'utf8') || '{}'); } catch {}
state.schema_version ??= 1;
state.fiscal_year_end = fye;
state.counters ??= { tu: 0, ex: 0, adv: 0 };
state.fiscal_years ??= {};

const key = `FY${fyEnd.getUTCFullYear()}`;
const opened = !state.fiscal_years[key];
if (!opened) {
  console.log(`sred-state: ${key} already present; left as recorded`);
} else {
  state.fiscal_years[key] = {
    fy_end: iso(fyEnd),
    target_date: iso(addMonths(fyEnd, 15)),
    hard_deadline: iso(addMonths(fyEnd, 18)),
    claim_status: 'capturing',
    last_quarterly_review: null,
    advisor_engaged: block.advisor?.engaged === true,
    escalation_tiers_fired: [],
  };
  console.log(`sred-state: ${key} ends ${iso(fyEnd)} · target ${state.fiscal_years[key].target_date} · hard deadline ${state.fiscal_years[key].hard_deadline}`);
}

fs.mkdirSync(path.dirname(statePath), { recursive: true });
fs.writeFileSync(statePath, JSON.stringify(state, null, 2) + '\n');
if (opened) {
  const fy = state.fiscal_years[key];
  try {
    fs.appendFileSync(path.join(dir, 'logs', 'activity.ndjson'), JSON.stringify({
      ts: new Date().toISOString(), actor: 'sred-state', action: 'sred.fiscal-year.opened',
      entity: 'state/sred.json',
      detail: { fy: key, fy_end: fy.fy_end, target_date: fy.target_date, hard_deadline: fy.hard_deadline },
    }) + '\n');
  } catch {}
}
