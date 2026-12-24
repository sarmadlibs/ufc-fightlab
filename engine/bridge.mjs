#!/usr/bin/env node
// FightLab model bridge.
//
// Turns a recorded (or live-fetched) Odds API payload into the
// probabilities file runner.py consumes:
//
//   node bridge.mjs --odds sample_odds_mma.json --out probs.json
//                   [--repo ../ufc-fightlab] [--history <history.json>]
//
// History file: --history wins when given. Otherwise, if the group's
// merged history exists at data/history_merged.json (built by
// refresh_data.py from the repo history + the group-owned overlay),
// it is used; if not, the repo's src/history.json is used, as before.
// The file actually used is printed in the summary. The repo history
// is never modified either way.
//
// How it works, in plain terms:
//   - Loads Sarosh's FightLab model (src/model.js) exactly the way the
//     repo's own scripts do, builds fighter profiles from
//     src/history.json, and prices each DraftKings-priced event with
//     the trained weights in src/weights.json.
//   - Fighter names are matched to the roster exactly first, then by a
//     normalized name (case/punctuation/suffixes like Jr. stripped).
//     Every name that cannot be matched is logged by name. Nothing is
//     guessed silently.
//   - Fighters with no UFC bouts get NO probability entry. The model
//     returns null for them and we log "no model price: insufficient
//     history" instead of inventing a number.
//   - forecast() is run both ways (a vs b and b vs a) as a sanity pair
//     and the two outputs are normalized to sum to 1.
//
// Output format (exactly what runner.py --probs reads):
//   {"model_version": "fightlab-weights-<through date>",
//    "probabilities": {event_id: {fighter_name: p, other_name: p}}}
// Probability keys are the ODDS FEED names (e.g. "Steve Garcia Jr."),
// because that is what the runner looks up.
//
// No dependencies, no network, no keys. The FightLab repo is read-only.

import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

function parseArgs(argv) {
  const args = {repo: path.resolve(HERE, '..', 'ufc-fightlab')}
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i]
    if (k === '--odds') args.odds = argv[++i]
    else if (k === '--out') args.out = argv[++i]
    else if (k === '--repo') args.repo = path.resolve(argv[++i])
    else if (k === '--history') args.history = path.resolve(argv[++i])
    else throw new Error(`unknown argument: ${k}`)
  }
  if (!args.odds || !args.out) {
    throw new Error('usage: node bridge.mjs --odds <odds.json> --out <probs.json> [--repo <ufc-fightlab>] [--history <history.json>]')
  }
  return args
}

// "Steve Garcia Jr." -> "steve garcia"; "Benoit Saint-Denis" -> "benoit saint denis"
const SUFFIXES = new Set(['jr', 'sr', 'ii', 'iii', 'iv'])
function normalize(name) {
  const tokens = String(name).toLowerCase()
    .replace(/[.'’-]/g, ' ')
    .replace(/[^a-zà-ÿ0-9 ]/gi, ' ')
    .split(/\s+/).filter(Boolean)
  while (tokens.length > 1 && SUFFIXES.has(tokens[tokens.length - 1])) tokens.pop()
  return tokens.join(' ')
}

function main() {
  const args = parseArgs(process.argv)
  const repo = args.repo

  // Load the model the same way the repo's own scripts/train.mjs does.
  const Model = Function(fs.readFileSync(path.join(repo, 'src', 'model.js'), 'utf8') + ';return Model')()
  // History: explicit --history, else the group's merged file when
  // refresh_data.py has built one, else the repo's frozen history.
  const mergedDefault = path.join(HERE, 'data', 'history_merged.json')
  const historyPath = args.history
    || (fs.existsSync(mergedDefault) ? mergedDefault
        : path.join(repo, 'src', 'history.json'))
  const history = JSON.parse(fs.readFileSync(historyPath, 'utf8'))
  const weights = JSON.parse(fs.readFileSync(path.join(repo, 'src', 'weights.json'), 'utf8'))
  const {list} = Model.build(history)

  // Name indexes: exact first, normalized second. A normalized key that
  // maps to more than one roster fighter is ambiguous and is dropped
  // (exact match can still find those fighters).
  const byExact = new Map()
  const byNorm = new Map()
  const ambiguous = new Set()
  for (const fighter of list) {
    if (!byExact.has(fighter.name)) byExact.set(fighter.name, fighter)
    const key = normalize(fighter.name)
    if (byNorm.has(key) && byNorm.get(key) !== fighter) ambiguous.add(key)
    else byNorm.set(key, fighter)
  }
  for (const key of ambiguous) byNorm.delete(key)

  const match = (name) => byExact.get(name) || byNorm.get(normalize(name)) || null

  // Odds payload: raw Odds API list, or the recorded helper shape.
  const payload = JSON.parse(fs.readFileSync(args.odds, 'utf8'))
  const events = Array.isArray(payload) ? payload : (payload.data || [])

  const probabilities = {}
  const unmatched = []
  const noPrice = []
  let priced = 0, matched = 0, withProbs = 0

  for (const ev of events) {
    const book = (ev.bookmakers || []).find(b => b.key === 'draftkings')
    const market = book && (book.markets || []).find(m => m.key === 'h2h')
    if (!market || (market.outcomes || []).length !== 2) continue
    const byName = Object.fromEntries(market.outcomes.map(o => [o.name, o]))
    const home = ev.home_team, away = ev.away_team
    if (!byName[home] || !byName[away]) continue
    priced++

    const a = match(home), b = match(away)
    if (!a || !b) {
      if (!a && !unmatched.includes(home)) unmatched.push(home)
      if (!b && !unmatched.includes(away)) unmatched.push(away)
      console.log(`unmatched: ${home} vs ${away} — ` +
        [!a && `no roster match for "${home}"`, !b && `no roster match for "${away}"`].filter(Boolean).join('; '))
      continue
    }
    matched++

    const date = ev.commence_time
    const fwd = Model.forecast(a, b, 3, '', date, weights)
    const rev = Model.forecast(b, a, 3, '', date, weights)
    if (!fwd || !rev) {
      const reason = `no model price: insufficient history (${home} vs ${away})`
      noPrice.push(reason)
      console.log(reason)
      continue
    }
    // Sanity pair: p(a beats b) and p(b beats a) should nearly sum to
    // 1 already; normalize so the emitted pair sums to exactly 1.
    const total = fwd.p + rev.p
    let pa = Math.round((fwd.p / total) * 1e6) / 1e6
    let pb = Math.round((1 - pa) * 1e6) / 1e6
    probabilities[ev.id] = {[home]: pa, [away]: pb}
    withProbs++
    console.log(`priced: ${home} ${(pa * 100).toFixed(1)}% / ${away} ${(pb * 100).toFixed(1)}% ` +
      `(raw pair ${(fwd.p * 100).toFixed(1)} + ${(rev.p * 100).toFixed(1)})`)
  }

  const through = weights.stats && weights.stats.through
  const modelVersion = through ? `fightlab-weights-${through}` : 'fightlab-weights'
  const out = {model_version: modelVersion, probabilities}
  fs.writeFileSync(args.out, JSON.stringify(out, null, 1) + '\n')

  console.log('--- bridge summary ---')
  console.log(`events seen: ${events.length}`)
  console.log(`priced (DraftKings h2h): ${priced}`)
  console.log(`matched to roster: ${matched}`)
  console.log(`priced with probabilities: ${withProbs}`)
  console.log(`insufficient history: ${noPrice.length}`)
  console.log(`unmatched fighters: ${unmatched.length ? unmatched.join(', ') : '(none)'}`)
  console.log(`model_version: ${modelVersion}`)
  console.log(`history file: ${historyPath}`)
  console.log(`wrote ${args.out}`)
}

main()
