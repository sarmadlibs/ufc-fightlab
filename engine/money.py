"""Money math: odds conversion, de-vigging, and Kelly staking.

All odds inside the engine are DECIMAL odds (e.g. 2.50). American odds only
exist at the edges (fixtures, book feeds). Every function here is pure.

Conventions (matching src/dk-model.js in the FightLab repo):
  - A bet is only staked when the model's calibrated probability beats the
    de-vigged market probability.
  - Stakes use fractional Kelly (default 1/4 Kelly), hard-capped at a fixed
    fraction of bankroll (default 2%), and never rounded UP to a minimum.
"""
from __future__ import annotations


def american_to_decimal(american: float) -> float:
    """Convert American odds (-150, +130) to decimal odds (1.667, 2.30)."""
    a = float(american)
    if a == 0:
        raise ValueError("American odds of 0 are invalid")
    if a > 0:
        return 1.0 + a / 100.0
    return 1.0 + 100.0 / abs(a)


def decimal_to_american(decimal_odds: float) -> float:
    """Convert decimal odds back to American odds."""
    d = float(decimal_odds)
    if d <= 1.0:
        raise ValueError("Decimal odds must be > 1.0")
    if d >= 2.0:
        return (d - 1.0) * 100.0
    return -100.0 / (d - 1.0)


def implied_prob(decimal_odds: float) -> float:
    """Raw (vig-included) implied probability of decimal odds."""
    return 1.0 / float(decimal_odds)


def devig_two_way(decimal_a: float, decimal_b: float) -> tuple[float, float]:
    """Remove the bookmaker's margin from a two-way market.

    Raw implied probabilities sum to > 1 (the overround / vig). Normalising
    them to sum to 1 gives the market's best public estimate of each side's
    true probability. This de-vigged probability is the baseline every lane
    is scored against.

    Returns (prob_a, prob_b) with prob_a + prob_b == 1.
    """
    pa, pb = implied_prob(decimal_a), implied_prob(decimal_b)
    total = pa + pb
    if total <= 0:
        raise ValueError("Invalid odds for de-vig")
    return pa / total, pb / total


def kelly_fraction(prob: float, decimal_odds: float) -> float:
    """Full-Kelly fraction of bankroll for a bet. <= 0 means no edge."""
    d = float(decimal_odds)
    if d <= 1.0:
        return 0.0
    # f* = (p*d - 1) / (d - 1); negative when the bet is -EV.
    return (prob * d - 1.0) / (d - 1.0)


def kelly_stake(
    prob: float,
    decimal_odds: float,
    bankroll: float,
    kelly_multiplier: float = 0.25,
    cap_fraction: float = 0.02,
) -> float:
    """Stake in dollars: fractional Kelly, hard-capped, floored to cents.

    Returns 0.0 when there is no edge. The stake is never lifted to a
    bookmaker minimum (the FightLab DK logic refuses sub-minimum stakes
    rather than rounding up); the paper ledger simply skips 0-stake picks.
    """
    f = kelly_fraction(prob, decimal_odds)
    if f <= 0 or bankroll <= 0:
        return 0.0
    fraction = min(f * kelly_multiplier, cap_fraction)
    stake = bankroll * fraction
    # Floor to whole cents so the ledger never stakes fractional pennies.
    return int(stake * 100) / 100.0
