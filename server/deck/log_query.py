"""A single-line, Grafana/Loki-flavored query over SyncLog (same syntax as the log search in
ante): space-separated terms (quote a value that has spaces), AND-combined.

Recognized fields:
  status:200        status:!=200      status:>=400      status:<500
                        (last HTTP status the deck answered; status:none = no answer at all)
  error:true / error:false   (failed / succeeded syncs)
  device:"ndeck"     (substring match on the device's name)
  host:192.168          (substring match on the address that was used)
  source:web            (web, admin or api)
  client:phone          (the app that called the deck: desktop = the web panel on the PC, phone = the
                        phone remote, none = the admin / a script / the manager by itself)
  action:press          (sync, press, page, brightness, macro, player, claude, idle, flash-test,
                        reset-network, reset-config)
  step:/api/icons       (substring match on the path of any request made to the deck)
  id:91                 (exact log id)
  duration:>5000        (duration_ms, milliseconds)
  pages:4  icons:>40  sent:>0   (pages, icons, icons uploaded in that sync)
  since:1h              (only syncs from the last 1h - also 30m, 2d, 45s)
  json.<dotted.path>:value    e.g. json.pc_url:192.168.1.4, json.steps.0.ms:>1000
      - extracted from the stored result (details + steps). Runs in Python after every
      other, DB-level filter narrows things down, over a capped window of the newest matches.

A bare word with no recognized field prefix free-text searches error, warning, host,
device name and the request paths (OR'd together).
"""
import re
import shlex
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

FIELD_LOOKUPS = {
    ":": "exact", "!=": "exact", ">": "gt", ">=": "gte", "<": "lt", "<=": "lte",
}
TERM_RE = re.compile(r'^([A-Za-z_][\w.]*)\s*(:|>=|<=|!=|>|<)\s*(.+)$')
DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)(s|m|h|d)$")
DURATION_MULTIPLIERS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
JSON_TERM_SCAN_LIMIT = 2000  # rows pulled before a json.* filter is applied in Python
NUMERIC_FIELDS = {          # query key -> (model field, type)
    "status": ("status_code", int), "duration": ("duration_ms", float), "id": ("pk", int),
    "pages": ("pages", int), "icons": ("icons", int), "sent": ("icons_sent", int),
}


def _parse_duration_seconds(raw_value: str):
    match = DURATION_RE.match(raw_value.strip().lower())
    if not match:
        return None
    amount, unit = match.groups()
    return float(amount) * DURATION_MULTIPLIERS[unit]


def _numeric_q(field: str, op: str, raw_value: str, cast, label: str):
    try:
        num = cast(raw_value)
    except ValueError:
        return None, f"{label} must be a number, got '{raw_value}'"
    lookup = FIELD_LOOKUPS[op]
    q = Q(**{f"{field}__{lookup}": num})
    return (~q if op == "!=" else q), None


def _coerce(value_str: str):
    """Best-effort typing so e.g. json.pages:4 compares as a number, not text."""
    if value_str.lower() in ("true", "false"):
        return value_str.lower() == "true"
    try:
        return int(value_str)
    except ValueError:
        pass
    try:
        return float(value_str)
    except ValueError:
        return value_str


def _extract_json_path(data, dotted_path: str):
    """Returns (value, found) - found=False for a path that doesn't exist, so callers
    can tell "wasn't there" from "was null"."""
    value = data
    for part in dotted_path.split("."):
        if isinstance(value, dict):
            if part not in value:
                return None, False
            value = value[part]
        elif isinstance(value, list) and part.lstrip("-").isdigit():
            idx = int(part)
            if not (-len(value) <= idx < len(value)):
                return None, False
            value = value[idx]
        else:
            return None, False
    return value, True


def _json_matches(value, op: str, target) -> bool:
    try:
        if op in (">", ">=", "<", "<="):
            value, target = float(value), float(target)
        if op == ":":
            if isinstance(value, str) and isinstance(target, str):
                return target.lower() in value.lower()
            return value == target
        if op == "!=":
            return value != target
        if op == ">":
            return value > target
        if op == ">=":
            return value >= target
        if op == "<":
            return value < target
        if op == "<=":
            return value <= target
    except (TypeError, ValueError):
        return False
    return False


def filter_logs(queryset, query_string: str):
    """Returns (results, error_message). `results` is a lazy QuerySet when the query has
    no json.* term (so pagination stays a real SQL LIMIT/OFFSET), or a plain list when it
    does (already capped + filtered)."""
    qs = queryset.order_by("-created_at")
    if not query_string or not query_string.strip():
        return qs, None

    try:
        tokens = shlex.split(query_string)
    except ValueError as exc:
        return qs.none(), f"Could not parse query: {exc}"

    db_filters = Q()
    json_terms = []       # [(dotted_path, op, raw_value), ...]
    free_text_terms = []

    for token in tokens:
        match = TERM_RE.match(token)
        if not match:
            free_text_terms.append(token)
            continue
        key, op, raw_value = match.groups()
        key = key.lower()
        # "status:>=400" (a colon *and* a comparison operator) parses as op=":" raw_value=">=400";
        # the colon is just a separator there, so the real operator leads raw_value.
        if op == ":":
            for candidate in (">=", "<=", "!=", ">", "<"):
                if raw_value.startswith(candidate):
                    op, raw_value = candidate, raw_value[len(candidate):]
                    break
        raw_value = raw_value.strip('"\'')

        if key.startswith("json."):
            json_terms.append((key[len("json."):], op, raw_value))
        elif key == "status" and raw_value.lower() in ("none", "null"):
            q = Q(status_code__isnull=True)
            db_filters &= (~q if op == "!=" else q)
        elif key in NUMERIC_FIELDS:
            field, cast = NUMERIC_FIELDS[key]
            q, err = _numeric_q(field, op, raw_value, cast, key)
            if err:
                return qs.none(), err
            db_filters &= q
        elif key == "error":
            wants_error = raw_value.lower() in ("true", "1", "yes")
            db_filters &= Q(ok=not wants_error)
        elif key == "device":
            db_filters &= Q(device__name__icontains=raw_value)
        elif key == "host":
            db_filters &= Q(host__icontains=raw_value)
        elif key == "source":
            db_filters &= Q(source__iexact=raw_value)
        elif key == "client":
            value = raw_value.lower()
            value = {"d": "desktop", "pc": "desktop", "web": "desktop", "p": "phone", "none": ""}.get(value, value)
            db_filters &= Q(client=value)
        elif key == "action":
            db_filters &= Q(action__iexact=raw_value)
        elif key == "step":
            db_filters &= Q(steps__icontains=raw_value)
        elif key == "since":
            seconds = _parse_duration_seconds(raw_value)
            if seconds is None:
                return qs.none(), f"since must look like 1h, 30m, or 2d - got '{raw_value}'"
            db_filters &= Q(created_at__gte=timezone.now() - timedelta(seconds=seconds))
        else:
            # Unrecognized field - don't hard-fail the whole query over a typo,
            # just fall back to treating it as free text.
            free_text_terms.append(token)

    for term in free_text_terms:
        db_filters &= (
            Q(error__icontains=term) | Q(warning__icontains=term) | Q(host__icontains=term)
            | Q(device__name__icontains=term) | Q(steps__icontains=term)
            | Q(action__iexact=term) | Q(client__iexact=term)
        )

    qs = qs.filter(db_filters)
    if not json_terms:
        return qs, None

    matched = []
    for row in qs[:JSON_TERM_SCAN_LIMIT]:
        data = {**(row.details or {}), "steps": row.steps or []}
        ok = True
        for path, op, raw_value in json_terms:
            value, found = _extract_json_path(data, path)
            if not found or not _json_matches(value, op, _coerce(raw_value)):
                ok = False
                break
        if ok:
            matched.append(row)
    return matched, None
