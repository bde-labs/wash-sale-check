import json
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Sequence

from .model import BIG, MAX_ITEMS, InputError, parse_date

KINDS = ("taxable", "ira", "roth_ira")
OWNERS = ("self", "spouse")


def read_text(raw: bytes, limit: int) -> str:
    if len(raw) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def bad(where: str, why: str) -> InputError:
    return InputError(where + ": " + why)


def obj(v: Any, where: str, required: Sequence[str], optional: Sequence[str] = ()) -> Dict[str, Any]:
    if not isinstance(v, dict):
        raise bad(where, "must be an object")
    for k in required:
        if k not in v:
            raise bad(where, "missing key " + k)
    for k in v:
        if k not in required and k not in optional:
            raise bad(where, "unknown key " + str(k)[:40])
    return dict(v)


def items(v: Any, where: str) -> List[Any]:
    if not isinstance(v, list):
        raise bad(where, "must be a list")
    if len(v) > MAX_ITEMS:
        raise bad(where, "more than " + str(MAX_ITEMS) + " items")
    return v


def dec(v: Any, where: str, low: str = "0", positive: bool = False) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, Decimal, str)):
        raise bad(where, "must be a number")
    if isinstance(v, str) and (v == "" or not v.isascii() or "_" in v or v != v.strip()):
        raise bad(where, "must be a number")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise bad(where, "must be a number")
    if not d.is_finite():
        raise bad(where, "must be a number")
    if abs(d) > BIG:
        raise bad(where, "above 10^12")
    if int(d.as_tuple().exponent) < -8:
        raise bad(where, "more than 8 decimal places")
    if positive and d <= 0:
        raise bad(where, "must be above 0")
    if d < Decimal(low):
        raise bad(where, "must not be negative")
    return d


def name(v: Any, where: str) -> str:
    if not isinstance(v, str) or v == "" or len(v) > 64 or not v.isascii() or not v.isprintable():
        raise bad(where, "must be a short ASCII name")
    return v


def choice(v: Any, where: str, allowed: Sequence[str]) -> str:
    if v not in allowed:
        raise bad(where, "must be one of " + ", ".join(allowed))
    return str(v)


def records(v: Any, where: str, required: Sequence[str], optional: Sequence[str] = ()) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for i, raw in enumerate(items(v, where)):
        w = where + "[" + str(i) + "]"
        o = obj(raw, w, required, optional)
        o["id"] = name(o["id"], w + ".id")
        if o["id"] in seen:
            raise bad(w, "duplicate id")
        seen.add(o["id"])
        o["w"] = w
        out.append(o)
    return out


def load_ledger(text: str) -> Dict[str, Any]:
    try:
        raw = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise InputError("invalid JSON")
    top = obj(raw, "file", ("accounts", "lots", "sales"), ("stated",))
    accounts = records(top["accounts"], "accounts", ("id", "kind", "owner"))
    for a in accounts:
        choice(a["kind"], a["w"] + ".kind", KINDS)
        choice(a["owner"], a["w"] + ".owner", OWNERS)
    amap = {a["id"]: a for a in accounts}
    lots = records(top["lots"], "lots", ("id", "account", "group", "cusip", "acquired", "shares", "cost"))
    lmap = {c["id"]: c for c in lots}
    for c in lots:
        if name(c["account"], c["w"] + ".account") not in amap:
            raise bad(c["w"], "unknown account")
        name(c["group"], c["w"] + ".group")
        name(c["cusip"], c["w"] + ".cusip")
        c["acquired"] = parse_date(c["acquired"], c["w"] + ".acquired")
        c["shares"] = dec(c["shares"], c["w"] + ".shares", positive=True)
        c["cost"] = dec(c["cost"], c["w"] + ".cost")
    sales = records(top["sales"], "sales", ("id", "account", "lot", "date", "shares", "proceeds"))
    sold: Dict[str, Decimal] = {}
    for s in sales:
        if name(s["account"], s["w"] + ".account") not in amap:
            raise bad(s["w"], "unknown account")
        if name(s["lot"], s["w"] + ".lot") not in lmap:
            raise bad(s["w"], "unknown lot")
        if amap[s["account"]]["kind"] != "taxable":
            raise bad(s["w"], "sales in a retirement account are not supported")
        if lmap[s["lot"]]["account"] != s["account"]:
            raise bad(s["w"], "lot is in another account")
        s["date"] = parse_date(s["date"], s["w"] + ".date")
        if s["date"] < lmap[s["lot"]]["acquired"]:
            raise bad(s["w"], "sold before it was acquired")
        s["shares"] = dec(s["shares"], s["w"] + ".shares", positive=True)
        s["proceeds"] = dec(s["proceeds"], s["w"] + ".proceeds")
        sold[s["lot"]] = sold.get(s["lot"], Decimal(0)) + s["shares"]
        if sold[s["lot"]] > lmap[s["lot"]]["shares"]:
            raise bad(s["w"], "sells more shares than the lot holds")
    sraw = obj(top.get("stated", {}), "stated", (), ("sales", "lots", "net_gain"))
    stated_sales: List[Dict[str, Any]] = []
    for i, e in enumerate(items(sraw.get("sales", []), "stated.sales")):
        w = "stated.sales[" + str(i) + "]"
        o = obj(e, w, ("sale",), ("disallowed", "form8949_code", "column_g"))
        if name(o["sale"], w + ".sale") not in {s["id"] for s in sales}:
            raise bad(w, "unknown sale")
        for k in ("disallowed", "column_g"):
            if k in o:
                o[k] = dec(o[k], w + "." + k, "-1000000000000")
        stated_sales.append(o)
    stated_lots: List[Dict[str, Any]] = []
    for i, e in enumerate(items(sraw.get("lots", []), "stated.lots")):
        w = "stated.lots[" + str(i) + "]"
        o = obj(e, w, ("lot",), ("adjusted_basis", "adjusted_acquired", "term_at"))
        if name(o["lot"], w + ".lot") not in lmap:
            raise bad(w, "unknown lot")
        if "adjusted_basis" in o:
            o["adjusted_basis"] = dec(o["adjusted_basis"], w + ".adjusted_basis", "-1000000000000")
        if "adjusted_acquired" in o:
            o["adjusted_acquired"] = parse_date(o["adjusted_acquired"], w + ".adjusted_acquired")
        if "term_at" in o:
            t = obj(o["term_at"], w + ".term_at", ("date", "term"))
            o["term_at"] = {"date": parse_date(t["date"], w + ".term_at.date"), "term": choice(t["term"], w + ".term_at.term", ("short", "long"))}
        stated_lots.append(o)
    net = dec(sraw["net_gain"], "stated.net_gain", "-1000000000000") if "net_gain" in sraw else None
    return {"accounts": amap, "lots": lots, "lmap": lmap, "sales": sales, "stated_sales": stated_sales, "stated_lots": stated_lots, "net_gain": net}
