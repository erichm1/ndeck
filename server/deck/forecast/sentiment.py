"""The mood of a headline, from -1 (bad news for the stock) to +1 (good news).

A small financial word list in the spirit of Loughran and McDonald's (the words that mean good or bad
news in company reports, not in everyday English: "liability" is neutral, "beat" is good), with
negation ("not", "no", "fails to" flip the next words) and a few phrases. It runs here, instantly, with
no model to download; it reads headlines, not articles, and it is a hint, not a verdict.
"""
import re

POSITIVE = set("""
beat beats beating surpass surpasses surpassed exceed exceeds exceeded record records soar soars soared
surge surges surged jump jumps jumped rally rallies rallied gain gains gained rise rises rising rose climb climbs
climbed boost boosts boosted upgrade upgrades upgraded outperform outperforms outperformed strong stronger
strongest growth grow grows grew expand expands expanded expansion profit profits profitable profitability
win wins won award awarded approve approves approved approval breakthrough innovative launch launches launched
partnership partners deal deals acquire acquires buyback dividend dividends raise raises raised bullish
optimistic optimism upbeat robust solid momentum demand rebound rebounds rebounded recovery recover recovers
best top leader leading success successful positive improve improves improved improvement accelerate
accelerates accelerating milestone opportunity opportunities favorable benefit benefits tailwind tailwinds
""".split())
NEGATIVE = set("""
miss misses missed fall falls fell falling drop drops dropped plunge plunges plunged sink sinks sank slump
slumps slumped tumble tumbles tumbled crash crashes crashed decline declines declined loss losses lose loses
losing lost downgrade downgrades downgraded underperform underperforms weak weaker weakest cut cuts cutting
layoff layoffs fire fired lawsuit lawsuits sue sues sued probe probes investigation investigate fine fined
penalty penalties fraud scandal recall recalls warning warns warned bearish pessimistic concern concerns
fear fears risk risks risky volatile volatility slowdown slow slows slowing recession bankrupt bankruptcy
default defaults debt delay delays delayed halt halts halted ban bans banned sanction sanctions tariff tariffs
shortage disappoint disappoints disappointing disappointed worst negative crisis trouble struggles struggle
struggling headwind headwinds selloff sell-off downturn shutdown strike strikes war conflict breach hack
""".split())
NEGATORS = {"not", "no", "never", "without", "fails", "failed", "fail", "isn't", "wasn't", "won't", "can't"}
PHRASES = {"price target raised": 1.5, "price target cut": -1.5, "beats estimates": 1.5, "misses estimates": -1.5,
           "all-time high": 1.0, "record high": 1.0, "52-week low": -1.0, "profit warning": -2.0,
           "guidance raised": 1.5, "raises guidance": 1.5, "cuts guidance": -1.5, "guidance cut": -1.5}
WORD = re.compile(r"[a-z][a-z'\-]*")


def score(text: str) -> float:
    """-1 .. +1: the balance of good and bad words in the text (0: neutral or unknown)."""
    t = (text or "").lower()
    total, hits = 0.0, 0
    for p, w in PHRASES.items():
        if p in t:
            total += w
            hits += 1
            t = t.replace(p, " ")
    flip = 0
    for w in WORD.findall(t):
        if w in NEGATORS:
            flip = 3                               # the next three words are negated
            continue
        v = 1.0 if w in POSITIVE else -1.0 if w in NEGATIVE else 0.0
        if v:
            total += -v if flip else v
            hits += 1
        flip = max(0, flip - 1)
    if not hits:
        return 0.0
    return max(-1.0, min(1.0, total / (hits + 1)))


def label(s: float) -> str:
    return "Positive" if s >= 0.2 else "Negative" if s <= -0.2 else "Neutral"
