#!/usr/bin/env node
// Feature dump for retrain.py.
//
// Loads the FightLab model (src/model.js) and a history file exactly
// the way the repo's own scripts/train.mjs does, walks history with
// Model.build's onBefore callback, and emits the same rows train.mjs
// collected for its sklearn fit:
//
//   {date, x (24 win features), y (1 if fighter a won),
//    m (method class: 0 KO, 1 SUB, 2 DEC, -1 other/none),
//    mx (19 method features, from the WINNER's perspective),
//    experience, id}
//
// Rows are split at 2024-01-01 into train / test, exactly like
// train.mjs. onBefore only fires when both fighters already have
// stat-bearing bouts and the fight has a winner, also like train.mjs.
//
//   node dump_features.mjs --history <history.json> --out <rows.json>
//                          [--repo ../ufc-fightlab]
//
// No dependencies, no network. Read-only against the repo.

import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

function parseArgs(argv) {
  const args = {repo: path.resolve(HERE, '..', 'ufc-fightlab')}
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i]
    if (k === '--history') args.history = path.resolve(argv[++i])
    else if (k === '--out') args.out = argv[++i]
    else if (k === '--repo') args.repo = path.resolve(argv[++i])
    else throw new Error(`unknown argument: ${k}`)
  }
  if (!args.out) throw new Error('usage: node dump_features.mjs --history <history.json> --out <rows.json> [--repo <path>]')
  if (!args.history) args.history = path.join(args.repo, 'src', 'history.json')
  return args
}

function main() {
  const args = parseArgs(process.argv)
  const Model = Function(fs.readFileSync(path.join(args.repo, 'src', 'model.js'), 'utf8') + ';return Model')()
  const db = JSON.parse(fs.readFileSync(args.history, 'utf8'))

  // --- begin: collection logic copied in spirit 1:1 from scripts/train.mjs
  const train = [], test = []
  Model.build(db, (a, b, f, date, m) => {
    const z = f.w === 1 ? a : b, q = z === a ? b : a
    ;(date < '2024-01-01' ? train : test).push({
      date,
      x: Model.features(a, b, date),
      y: +(f.w === 1),
      m,
      mx: Model.methodFeatures(z, q, f.n, f.div, date),
      experience: Math.min(a.s.n, b.s.n),
      id: f.id,
    })
  })
  // --- end: train.mjs collection logic

  fs.writeFileSync(args.out, JSON.stringify({train, test}))
  console.log(`dump_features: ${train.length} train rows, ${test.length} test rows -> ${args.out}`)
  console.log(`history: ${args.history}`)
}

main()
