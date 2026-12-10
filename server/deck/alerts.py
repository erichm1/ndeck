"""Price alerts of the Markets tab: "tell me when NVDA falls to 120" (a buy alert) or "rises to 140"
(a sell alert). The panel checks them with Market Watch's prices while Markets is open and shows a
window when one is reached; the manager records that it fired, so it fires once (in one tab).
The level is the user's own choice (the panel suggests some from the chart); it is not advice."""
import re
import uuid

from django.db import transaction
from django.utils import timezone

from .models import PriceAlert

MAX_ACTIVE = 50
FIRED_SHOWN = 20


class AlertError(Exception):
    pass


def _row(a):
    return {"uid": str(a.uid), "symbol": a.symbol, "side": a.side, "price": a.price, "note": a.note,
            "price_then": a.price_then, "created": int(a.created.timestamp()),
            "fired": int(a.fired_at.timestamp()) if a.fired_at else None, "fired_price": a.fired_price}


def listing(user):
    """The alerts waiting, and the last ones that fired."""
    mine = PriceAlert.objects.filter(user=user)
    return {"active": [_row(a) for a in mine.filter(fired_at__isnull=True)],
            "fired": [_row(a) for a in mine.filter(fired_at__isnull=False).order_by("-fired_at")[:FIRED_SHOWN]],
            "max": MAX_ACTIVE}


def _price(v, name):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise AlertError(f"{name} must be a number")
    if not (v > 0) or v > 1e12:
        raise AlertError(f"{name} must be above 0")
    return v


def add(user, symbol, side, price, note="", price_then=None):
    symbol = (symbol or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9^.=\-]{1,20}", symbol):
        raise AlertError("Not a symbol")
    if side not in ("buy", "sell"):
        raise AlertError("An alert is to buy or to sell")
    price = _price(price, "Price")
    then = _price(price_then, "Price now") if price_then not in (None, "") else None
    if then is not None and (price >= then if side == "buy" else price <= then):
        raise AlertError("A buy alert goes below the price now, a sell alert above it")
    if PriceAlert.objects.filter(user=user, fired_at__isnull=True).count() >= MAX_ACTIVE:
        raise AlertError(f"{MAX_ACTIVE} alerts at most: delete one first")
    return _row(PriceAlert.objects.create(user=user, symbol=symbol, side=side, price=price,
                                          note=(note or "").strip()[:80], price_then=then))


def _uid(v):
    try:
        return uuid.UUID(str(v))
    except ValueError:
        raise AlertError("No such alert")


def delete(user, uid):
    n, _ = PriceAlert.objects.filter(user=user, uid=_uid(uid)).delete()
    if not n:
        raise AlertError("No such alert")


def fire(user, uid, price):
    """The panel saw the price reach the alert. True for the first tab to say so (it shows the window)."""
    price = _price(price, "Price")
    with transaction.atomic():
        a = PriceAlert.objects.select_for_update().filter(user=user, uid=_uid(uid)).first()
        if a is None:
            raise AlertError("No such alert")
        if a.fired_at:
            return False, _row(a)
        if (price > a.price) if a.side == "buy" else (price < a.price):
            raise AlertError("The price has not reached the alert")
        a.fired_at, a.fired_price = timezone.now(), price
        a.save(update_fields=["fired_at", "fired_price"])
    return True, _row(a)
