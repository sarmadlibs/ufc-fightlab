window.ENGINE_FEED_SNAPSHOT={
 "version": 1,
 "generator": "engine/feed.py",
 "generated_at": "2026-12-25T08:33:54Z",
 "simulation": {
  "lane": "fightlab",
  "computed_by": "engine/simulator.py monte_carlo (server-side, at feed build)",
  "run_at": "2026-12-25T08:33:54Z",
  "seed": 42,
  "sims": 10000,
  "n_picks": 6,
  "starting_bankroll": 1000.0,
  "mean_ending": 1047.21,
  "median_ending": 1051.41,
  "p5_ending": 954.0,
  "p95_ending": 1142.6,
  "min_ending": 880.0,
  "max_ending": 1177.41,
  "p_ruin": 0.0,
  "p_profit": 0.8016
 },
 "book": "DraftKings",
 "odds_checked_at": "2026-12-24T23:48:09Z",
 "bankroll": {
  "headline": {
   "lane": "fightlab",
   "label": "MMA \u00b7 FightLab model",
   "total": 1000.0,
   "staked": 120.0,
   "free": 880.0
  },
  "lanes": [
   {
    "lane": "fightlab",
    "label": "MMA \u00b7 FightLab model",
    "starting": 1000.0,
    "current": 1000.0,
    "staked_open": 120.0,
    "free": 880.0,
    "settled_bets": 0,
    "settled_profit": 0
   },
   {
    "lane": "market",
    "label": "MMA \u00b7 Market baseline",
    "starting": 1000.0,
    "current": 1000.0,
    "staked_open": 0.0,
    "free": 1000.0,
    "settled_bets": 0,
    "settled_profit": 0
   },
   {
    "lane": "chip",
    "label": "MMA \u00b7 Chip challenger",
    "starting": 1000.0,
    "current": 1000.0,
    "staked_open": 0.0,
    "free": 1000.0,
    "settled_bets": 0,
    "settled_profit": 0
   }
  ]
 },
 "picks": [
  {
   "pick_id": 1,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "086f668a953e33488ccbe3902b5d3abb",
   "event": "Yair Rodriguez vs Steve Garcia Jr.",
   "starts_at": "2027-01-16T22:00:00Z",
   "selection": "Steve Garcia Jr.",
   "opponent": "Yair Rodriguez",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 1.7407,
   "odds_american": -135,
   "model_prob": 0.6246,
   "raw_prob": 0.6246,
   "market_prob": 0.5514,
   "edge": 0.0732,
   "stake": 20.0,
   "win_net": 14.81,
   "confidence": 49,
   "segment": "favorite",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": -135,
    "last_american": -135,
    "move_american": 0,
    "high_american": -135,
    "low_american": -135,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.6254,
     "champion": 0.6246,
     "logistic": 0.5138
    },
    "median_prob": 0.6246,
    "spread": 0.1116,
    "market_prob": 0.5514,
    "median_edge": 0.0732,
    "verdict": "cap",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.554
   }
  },
  {
   "pick_id": 2,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "b08c09e345517992e3b0c5aa60469267",
   "event": "Gabriel Bonfim vs Sean Brady",
   "starts_at": "2027-01-24T01:00:00Z",
   "selection": "Sean Brady",
   "opponent": "Gabriel Bonfim",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 2.24,
   "odds_american": 124,
   "model_prob": 0.5208,
   "raw_prob": 0.5208,
   "market_prob": 0.4279,
   "edge": 0.0929,
   "stake": 20.0,
   "win_net": 24.8,
   "confidence": 49,
   "segment": "underdog",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": 124,
    "last_american": 124,
    "move_american": 0,
    "high_american": 124,
    "low_american": 124,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.5211,
     "champion": 0.5208,
     "logistic": 0.3304
    },
    "median_prob": 0.5208,
    "spread": 0.1907,
    "market_prob": 0.4279,
    "median_edge": 0.0929,
    "verdict": "cap",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.237
   }
  },
  {
   "pick_id": 3,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "17bcd84de1b1485471a9d682cfe279ed",
   "event": "Carlos Prates vs Michael Morales",
   "starts_at": "2027-01-31T04:30:00Z",
   "selection": "Michael Morales",
   "opponent": "Carlos Prates",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 2.6,
   "odds_american": 160,
   "model_prob": 0.6497,
   "raw_prob": 0.6497,
   "market_prob": 0.3691,
   "edge": 0.2806,
   "stake": 20.0,
   "win_net": 32.0,
   "confidence": 49,
   "segment": "underdog",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": 160,
    "last_american": 160,
    "move_american": 0,
    "high_american": 160,
    "low_american": 160,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.6499,
     "champion": 0.6497,
     "logistic": 0.5518
    },
    "median_prob": 0.6497,
    "spread": 0.0981,
    "market_prob": 0.3691,
    "median_edge": 0.2806,
    "verdict": "cap",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.608
   }
  },
  {
   "pick_id": 4,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "041f81fb9129cc14bf131d1a4474681c",
   "event": "Quillan Salkilld vs Benoit Saint-Denis",
   "starts_at": "2027-02-06T22:00:00Z",
   "selection": "Benoit Saint-Denis",
   "opponent": "Quillan Salkilld",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 3.7,
   "odds_american": 270,
   "model_prob": 0.4327,
   "raw_prob": 0.4327,
   "market_prob": 0.2591,
   "edge": 0.1735,
   "stake": 20.0,
   "win_net": 54.0,
   "confidence": 49,
   "segment": "underdog",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": 270,
    "last_american": 270,
    "move_american": 0,
    "high_american": 270,
    "low_american": 270,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.4323,
     "champion": 0.4327,
     "logistic": 0.2336
    },
    "median_prob": 0.4323,
    "spread": 0.1991,
    "market_prob": 0.2591,
    "median_edge": 0.1732,
    "verdict": "cap",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.204
   }
  },
  {
   "pick_id": 5,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "65e56e150910d104b34928d07e487c69",
   "event": "Jorge Masvidal vs Mike Perry",
   "starts_at": "2027-02-21T04:30:00Z",
   "selection": "Jorge Masvidal",
   "opponent": "Mike Perry",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 2.54,
   "odds_american": 154,
   "model_prob": 0.5997,
   "raw_prob": 0.5997,
   "market_prob": 0.3775,
   "edge": 0.2222,
   "stake": 20.0,
   "win_net": 30.8,
   "confidence": 49,
   "segment": "underdog",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": 154,
    "last_american": 154,
    "move_american": 0,
    "high_american": 154,
    "low_american": 154,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.598,
     "champion": 0.5997,
     "logistic": 0.6308
    },
    "median_prob": 0.5997,
    "spread": 0.0328,
    "market_prob": 0.3775,
    "median_edge": 0.2222,
    "verdict": "lock",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.869
   }
  },
  {
   "pick_id": 6,
   "lane": "fightlab",
   "lane_label": "MMA \u00b7 FightLab model",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event_id": "271c2f58a43ed251f362d1f456ee4864",
   "event": "Sean Strickland vs Nassourdine Imavov",
   "starts_at": "2027-02-21T05:00:00Z",
   "selection": "Nassourdine Imavov",
   "opponent": "Sean Strickland",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 2.05,
   "odds_american": 105,
   "model_prob": 0.6403,
   "raw_prob": 0.6403,
   "market_prob": 0.4675,
   "edge": 0.1728,
   "stake": 20.0,
   "win_net": 21.0,
   "confidence": 49,
   "segment": "underdog",
   "model_version": "fightlab-weights-2026-12-12",
   "priced_at": "2026-12-24T23:48:20Z",
   "locked_at": "2026-12-24T23:48:20Z",
   "movement": {
    "open_american": 105,
    "last_american": 105,
    "move_american": 0,
    "high_american": 105,
    "low_american": 105,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   },
   "panel": {
    "models": {
     "challenger": 0.6377,
     "champion": 0.6403,
     "logistic": 0.4867
    },
    "median_prob": 0.6377,
    "spread": 0.1536,
    "market_prob": 0.4675,
    "median_edge": 0.1702,
    "verdict": "cap",
    "mode": "gate",
    "tolerance": 0.08,
    "agreement": 0.386
   }
  }
 ],
 "passes": [
  {
   "event_id": "ae2d8dbd5af0e0cb50bad15082c50b71",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event": "Joshua Van vs Manel Kape",
   "starts_at": "2027-01-31T05:00:00Z",
   "selection": "Joshua Van",
   "opponent": "Manel Kape",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 1.6757,
   "odds_american": -148,
   "model_prob": 0.5945,
   "market_prob": 0.5721,
   "edge": 0.0224,
   "target_american": -109,
   "reason": "Edge +2.2% is under the 4% minimum",
   "movement": {
    "open_american": -148,
    "last_american": -148,
    "move_american": 0,
    "high_american": -148,
    "low_american": -148,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   }
  },
  {
   "event_id": "f9372526439f374b4044fe1882c24df9",
   "sport": "MMA (UFC)",
   "sport_key": "mma_mixed_martial_arts",
   "event": "Bogdan Guskov vs Robert Whittaker",
   "starts_at": "2027-02-06T20:00:00Z",
   "selection": "Robert Whittaker",
   "opponent": "Bogdan Guskov",
   "market": "Moneyline",
   "book": "DraftKings",
   "odds_decimal": 1.7042,
   "odds_american": -142,
   "model_prob": 0.5946,
   "market_prob": 0.5635,
   "edge": 0.0311,
   "target_american": -109,
   "reason": "Edge +3.1% is under the 4% minimum",
   "movement": {
    "open_american": -142,
    "last_american": -142,
    "move_american": 0,
    "high_american": -142,
    "low_american": -142,
    "snapshots": 1,
    "first_seen": "2026-12-24T23:48:09Z",
    "last_seen": "2026-12-24T23:48:09Z"
   }
  }
 ],
 "settled": [],
 "gate": {
  "lane": "fightlab",
  "status": "RED",
  "settled": 0,
  "needed": 300,
  "criteria": [
   {
    "name": "300+ bets",
    "ok": false,
    "detail": "0 of 300 settled bets"
   },
   {
    "name": "positive CLV",
    "ok": false,
    "detail": "no closing prices yet"
   },
   {
    "name": "positive ROI",
    "ok": false,
    "detail": "no bets yet"
   },
   {
    "name": "Brier beats market",
    "ok": false,
    "detail": "no settled bets yet"
   },
   {
    "name": "calibration < 5pts",
    "ok": false,
    "detail": "no settled bets yet"
   },
   {
    "name": "drawdown < 25%",
    "ok": true,
    "detail": "max drawdown 0.0%"
   }
  ],
  "failing": [
   "300+ bets",
   "positive CLV",
   "positive ROI",
   "Brier beats market",
   "calibration < 5pts"
  ]
 },
 "training": {
  "mma": {
   "model_version": "fightlab-weights-2026-12-12",
   "status": "LIVE LANE",
   "period": {
    "from": "2024-01-13",
    "to": "2026-12-12",
    "train_start_cutoff": "2024-01-01"
   },
   "priced_fights": 1231,
   "bets_locked": 940,
   "wins": 417,
   "roi": 0.0029,
   "profit": 45.11,
   "brier_model": 0.2167,
   "brier_market": 0.2121,
   "calibration_error": 0.103,
   "max_drawdown": 0.5416,
   "segments": {
    "favorite": {
     "n": 232,
     "roi": 0.1893,
     "brier": 0.1955,
     "market_brier": 0.2131,
     "calibration_error": 0.0574
    },
    "underdog": {
     "n": 708,
     "roi": -0.0564,
     "brier": 0.2244,
     "market_brier": 0.211,
     "calibration_error": 0.1297
    }
   },
   "recalibration": {
    "status": "fitted",
    "fit_n": 465,
    "cutoff": "2025-06-21T23:59:59Z",
    "a": 1.7948,
    "b": -0.5115,
    "eval_n": 470,
    "brier_before": 0.2201,
    "brier_after": 0.2118
   }
  },
  "leagues": [
   {
    "key": "nba",
    "label": "NBA",
    "family": "team",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 2559,
    "accuracy": 0.6365767878077374,
    "brier": 0.2218016798820256,
    "calibration_error": 0.07838835342656456,
    "has_historical_odds": false,
    "roi": null
   },
   {
    "key": "nfl",
    "label": "NFL",
    "family": "team",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 506,
    "accuracy": 0.6343873517786561,
    "brier": 0.22697978367244706,
    "calibration_error": 0.05816671155887533,
    "has_historical_odds": false,
    "roi": null
   },
   {
    "key": "nhl",
    "label": "NHL",
    "family": "team",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 2708,
    "accuracy": 0.5838257016248154,
    "brier": 0.23843834016326085,
    "calibration_error": 0.013971065372386002,
    "has_historical_odds": false,
    "roi": null
   },
   {
    "key": "mlb",
    "label": "MLB",
    "family": "team",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 4864,
    "accuracy": 0.5540707236842105,
    "brier": 0.24489420166918374,
    "calibration_error": 0.02102403340920495,
    "has_historical_odds": false,
    "roi": null
   },
   {
    "key": "soccer_epl",
    "label": "Soccer \u00b7 EPL",
    "family": "soccer",
    "status": "TRAINING ONLY",
    "benched": true,
    "games_counted": 1065,
    "accuracy": 0.5126760563380282,
    "brier": 0.2132893537124302,
    "calibration_error": 0.08048474855870494,
    "has_historical_odds": true,
    "roi": -0.15033342650640896
   },
   {
    "key": "soccer_laliga",
    "label": "Soccer \u00b7 La Liga",
    "family": "soccer",
    "status": "TRAINING ONLY",
    "benched": true,
    "games_counted": 1063,
    "accuracy": 0.51552210724365,
    "brier": 0.2199537440946793,
    "calibration_error": 0.1443215515925689,
    "has_historical_odds": true,
    "roi": -0.46304095163255987
   },
   {
    "key": "soccer_seriea",
    "label": "Soccer \u00b7 Serie A",
    "family": "soccer",
    "status": "TRAINING ONLY",
    "benched": true,
    "games_counted": 1065,
    "accuracy": 0.504225352112676,
    "brier": 0.20867994439502746,
    "calibration_error": 0.09401794669974696,
    "has_historical_odds": true,
    "roi": -0.33099744449768403
   },
   {
    "key": "soccer_bundesliga",
    "label": "Soccer \u00b7 Bundesliga",
    "family": "soccer",
    "status": "TRAINING ONLY",
    "benched": true,
    "games_counted": 858,
    "accuracy": 0.5151515151515151,
    "brier": 0.21061064275766322,
    "calibration_error": 0.08209727753553246,
    "has_historical_odds": true,
    "roi": -0.21352469626230794
   },
   {
    "key": "soccer_ligue1",
    "label": "Soccer \u00b7 Ligue 1",
    "family": "soccer",
    "status": "TRAINING ONLY",
    "benched": true,
    "games_counted": 853,
    "accuracy": 0.5123094958968347,
    "brier": 0.2230561328716069,
    "calibration_error": 0.10277088356455792,
    "has_historical_odds": true,
    "roi": -0.17193977550758557
   },
   {
    "key": "tennis_atp",
    "label": "Tennis ATP",
    "family": "tennis",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 6095,
    "accuracy": 0.6406890894175554,
    "brier": 0.21901393093695065,
    "calibration_error": 0.0082570796016031,
    "has_historical_odds": false,
    "roi": null
   },
   {
    "key": "tennis_wta",
    "label": "Tennis WTA",
    "family": "tennis",
    "status": "PAPER LANE READY",
    "benched": false,
    "games_counted": 5445,
    "accuracy": 0.6317722681359045,
    "brier": 0.22168565010950886,
    "calibration_error": 0.009101845698714398,
    "has_historical_odds": false,
    "roi": null
   }
  ],
  "soccer": {
   "status": "TRAINING ONLY",
   "benched": true,
   "note": "Soccer is benched: the v1 Elo model loses to the market in all five leagues on real historical odds (ROI -15% to -46%). No paper lane until a v2 goal-based model beats the market in training."
  }
 }
};
