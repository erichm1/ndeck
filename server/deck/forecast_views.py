"""The Markets forecasts' API (deck/forecast): the web panel only, while its Trading is open (admins,
this PC, the panel's header, the deck online). Nothing here is sent to the deck.

GET  /api/forecast/?s=NVDA            the stock's forecast, or the build's progress (and starts it)
POST /api/forecast/retrain/ {s}       download what is new and train again now
GET  /api/forecast/simulate/?s=&scenario=&horizon=&target=   possible futures and the odds of a target
GET  /api/forecast/news/?s=           today's headlines with their mood
GET  /api/forecast/context/?s=&d=YYYY-MM-DD(&news=0)   the market's mood and the company's news around a day
GET  /api/forecast/feed/?symbols=NVDA,AMD   the headlines of Market Watch, with what each stock did after them
"""
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .forecast import engine
from .forecast import feed as news_feed
from .stocks import StockError
from .vault_views import trading_guard


def _no_store(r):
    r["Cache-Control"] = "no-store"
    return r


def _guard(request):
    no = trading_guard(request)
    if no is not None:
        return None, _no_store(no)
    engine.start_scheduler()
    try:
        return engine.clean_symbol(request.query_params.get("s") or request.data.get("s")), None
    except StockError as e:
        return None, _no_store(Response({"error": str(e)}, status=400))


@api_view(["GET"])
def forecast(request):
    sym, no = _guard(request)
    if no:
        return no
    res, job = engine.result(sym), engine.job(sym)
    if res is None and not (job and job["state"] == "error"):
        job = engine.start(sym)
    elif res is not None:
        engine.track(sym)
    return _no_store(Response({"result": res, "job": job, "scenarios": engine.SCENARIOS,
                               "horizons": list(engine.SIM_DAYS)}))


@api_view(["POST"])
def retrain(request):
    sym, no = _guard(request)
    if no:
        return no
    return _no_store(Response({"job": engine.start(sym, force=True)}))


@api_view(["GET"])
def simulate(request):
    sym, no = _guard(request)
    if no:
        return no
    q = request.query_params
    try:
        target = float(q.get("target")) if q.get("target") else None
        if target is not None and not 1.01 <= target <= 100:
            raise StockError("the target is a multiple of the price, from 1.01 to 100")
        out = engine.scenario(sym, q.get("scenario") or "base", q.get("horizon") or "1m", target)
    except ValueError:
        return _no_store(Response({"error": "the target is a multiple of the price, from 1.01 to 100"}, status=400))
    except StockError as e:
        return _no_store(Response({"error": str(e)}, status=400))
    return _no_store(Response(out))


@api_view(["GET"])
def news(request):
    sym, no = _guard(request)
    if no:
        return no
    return _no_store(Response(engine.news(sym)))


@api_view(["GET"])
def context(request):
    sym, no = _guard(request)
    if no:
        return no
    try:
        return _no_store(Response(engine.context(sym, request.query_params.get("d") or "",
                                                 with_news=request.query_params.get("news") != "0")))
    except StockError as e:
        return _no_store(Response({"error": str(e)}, status=400))


@api_view(["GET"])
def feed(request):
    """The news feed of Market Watch: ?symbols=NVDA,AMD (12 at most)."""
    no = trading_guard(request)
    if no is not None:
        return _no_store(no)
    syms = []
    for s in (request.query_params.get("symbols") or "").split(","):
        try:
            syms.append(engine.clean_symbol(s))
        except StockError:
            continue
    if not syms:
        return _no_store(Response({"error": "no symbols"}, status=400))
    return _no_store(Response(news_feed.build(syms)))
