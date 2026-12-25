#!/usr/bin/env node
// Walk-forward pricing dump for training.py (HISTORICAL TRAINING mode).
//
// For every historical fight that carries a recorded market price in
// src/weights.json `cases`, this emits the FightLab model's win
// probability for fighter A computed with Model.build's onBefore
// callback — the same walk-forward machinery scripts/train.mjs and
// dump_features.mjs use. onBefore fires BEFORE that date's results are
// folded into the fighter profiles, and same-date fights are grouped,
// so a fight's price can only ever see fights from strictly earlier
// dates. That is the no-leakage guarantee, and it is the repo's own
// (scripts/verify-lab.mjs asserts forecast parity on this path).
//
// Where the odds live (found 2026-12-24, documented in TRAINING.md):
//   src/weights.json -> cases: [fightId, storedProb, oddsA, oddsB, dk]
//   oddsA/oddsB are AMERICAN OPENING odds for fighters A and B;
//   dk = 1 when the source was DraftKings, 0 when BestFightOdds
//   (see src/profit.js returnTest(), which reads the same table).
//   The storedProb at index 1 is NOT used here: prices are recomputed
//   walk-forward from the model itself, never copied from a column
//   whose provenance we cannot verify. No closing prices exist in the
//   repo, so no CLV can be computed from this data — training.py
//   reports CLV as unavailable rather than inventing it.
//
// The champion weights (src/weights.json) were trained on fights
// before 2024-01-01 (scripts/train.mjs split; weights.stats.trained).
// Every case is dated on/after 2024-01-13, i.e. inside the held-out
// test period the weights never trained on. training.py still enforces
// the >= 2024-01-01 cutoff on its side and reports anything excluded.
//
//   node training_dump.mjs --out <rows.json>
//                          [--history <history.json>]
//                          [--repo ../ufc-fightlab]
//
// History: --history wins; otherwise data/history_merged.json when it
// exists (the group's refreshed history), else the repo's
// src/history.json. The repo is read-only to this script.
//
// Output rows (one per priced fight, date-ascending):
//   {id, date, event, a, b, rounds, div, winner_side, winner,
//    model_p, odds_a, odds_b, dk}
// model_p is P(fighter A wins). Fights whose forecast is null
// (insufficient prior stat-bearing bouts) are counted as unpriced and
// emitted in `unpriced`, never given an invented probability.

import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

function parseArgs(argv) {
  const args = {repo: path.resolve(HERE, '..', 'ufc-fightlab')}
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i]
    if (k === '--out') args.out = path.resolve(argv[++i])
    else if (k === '--history') args.history = path.resolve(argv[++i])
    else if (k === '--repo') args.repo = path.resolve(argv[++i])
    else throw new Error(`unknown argument: ${k}`)
  }
  if (!args.out) {
    throw new Error('usage: node training_dump.mjs --out <rows.json> ' +
                    '[--history <history.json>] [--repo <path>]')
  }
  if (!args.history) {
    const merged = path.join(HERE, 'data', 'history_merged.json')
    args.history = fs.existsSync(merged)
      ? merged
      : path.join(args.repo, 'src', 'history.json')
  }
  return args
}

function main() {
  const args = parseArgs(process.argv)
  const Model = Function(
    fs.readFileSync(path.join(args.repo, 'src', 'model.js'), 'utf8') +
    ';return Model')()
  const weights = JSON.parse(
    fs.readFileSync(path.join(args.repo, 'src', 'weights.json'), 'utf8'))
  const db = JSON.parse(fs.readFileSync(args.history, 'utf8'))

  // Recorded market prices: fightId -> [oddsA, oddsB, dkFlag].
  const quotes = new Map(
    weights.cases.map(([id, , oa, ob, dk]) => [id, [oa, ob, dk]]))

  const rows = []
  const unpriced = []
  let quotedSeen = 0
  Model.build(db, (a, b, f, date) => {
    const q = quotes.get(f.id)
    if (!q) return
    quotedSeen++
    const fc = Model.forecast(a, b, f.n, f.div, date, weights)
    if (!fc) {
      unpriced.push({id: f.id, date,
                     reason: 'forecast null: insufficient prior history'})
      return
    }
    const ev = db.events[f.e]
    const winnerSide = f.w === 1 ? 'a' : 'b'
    rows.push({
      id: f.id,
      date,
      event: ev ? ev.name : '',
      a: db.fighters[f.a].name,
      b: db.fighters[f.b].name,
      rounds: f.n,
      div: f.div,
      winner_side: winnerSide,
      winner: winnerSide === 'a' ? db.fighters[f.a].name
                                 : db.fighters[f.b].name,
      model_p: fc.p,
      odds_a: q[0],
      odds_b: q[1],
      dk: !!q[2],
    })
  })

  rows.sort((x, y) => x.date.localeCompare(y.date) ||
                      x.id.localeCompare(y.id))
  const out = {
    model_version: `fightlab-weights-${weights.stats.through}`,
    weights_trained_through: '2023-12-31',
    weights_train_rows: weights.stats.trained,
    history_file: args.history,
    history_fights: db.fights.length,
    cases_total: weights.cases.length,
    quoted_with_winner_and_history: quotedSeen,
    priced: rows.length,
    unpriced,
    rows,
  }
  fs.writeFileSync(args.out, JSON.stringify(out))
  console.log(`training_dump: ${rows.length} priced walk-forward rows, ` +
              `${unpriced.length} unpriced of ${weights.cases.length} cases ` +
              `-> ${args.out}`)
  console.log(`history: ${args.history} (${db.fights.length} fights)`)
}

main()
