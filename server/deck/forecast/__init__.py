"""Markets forecasts (web panel only, nothing runs on the deck).

sources: the free data (Yahoo daily prices, SEC reports, GDELT news attention, RSS headlines).
sentiment: the mood of a headline. features: one row per trading day, known at its close.
model: one model per stock and horizon, tested walk-forward. simulate: possible futures and targets.
engine: ingest, train, keep score, the background round that retrains the tracked stocks.
"""
