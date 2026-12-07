from decimal import Decimal
from typing import Any, Dict, List

from .engine import match_sales, sale_cost
from .model import Finding, cents, money, term_on


def add(out: List[Finding], where: str, check: str, severity: str, message: str) -> None:
    out.append(Finding(where, check, severity, message))


def audit(data: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    res = match_sales(data)
    wash, lmap = res["wash"], data["lmap"]
    zero = Decimal(0)
    for e in data["stated_sales"]:
        if "disallowed" in e:
            want = wash[e["sale"]]["disallowed"] if e["sale"] in wash else zero
            if cents(e["disallowed"]) != cents(want):
                add(out, e["sale"], "window-match", "error", "disallowed stated " + money(e["disallowed"]) + ", expected " + money(want))
    sold = {s["id"]: s for s in data["sales"]}
    for lot in data["lots"]:
        if res["times"].get(lot["id"], 0) > 1:
            add(out, lot["id"], "window-match", "warning", "replacement lot is matched by more than one loss sale; the holding period uses the first")
    for e in data["stated_lots"]:
        lot = lmap[e["lot"]]
        if "adjusted_basis" in e:
            want = lot["cost"] + res["carry"].get(lot["id"], zero)
            if cents(e["adjusted_basis"]) != cents(want):
                note = ""
                if data["accounts"][lot["account"]]["kind"] != "taxable" and e["adjusted_basis"] > lot["cost"]:
                    note = "; a retirement account lot gets no added basis"
                add(out, lot["id"], "basis-carry", "error", "adjusted_basis stated " + money(e["adjusted_basis"]) + ", expected " + money(want) + note)
    if data["net_gain"] is not None:
        gain = sum((s["proceeds"] - sale_cost(s, lmap) for s in data["sales"]), zero)
        want = gain + sum((w["disallowed"] for w in wash.values()), zero)
        if cents(data["net_gain"]) != cents(want):
            note = "; the stated value nets disallowed losses against gains" if cents(data["net_gain"]) == cents(gain) else ""
            add(out, "ledger", "basis-carry", "error", "net_gain stated " + money(data["net_gain"]) + ", expected " + money(want) + note)
    for e in data["stated_lots"]:
        lot = lmap[e["lot"]]
        base = res["tack"].get(lot["id"], lot["acquired"])
        if "adjusted_acquired" in e and e["adjusted_acquired"] != base:
            add(out, lot["id"], "holding-tack", "error", "adjusted_acquired stated " + e["adjusted_acquired"].isoformat() + ", expected " + base.isoformat())
        if "term_at" in e:
            want_term = term_on(base, e["term_at"]["date"])
            if e["term_at"]["term"] != want_term:
                add(out, lot["id"], "holding-tack", "error", "term on " + e["term_at"]["date"].isoformat() + " stated " + e["term_at"]["term"] + ", expected " + want_term)
    for e in data["stated_sales"]:
        if e["sale"] not in wash or ("form8949_code" not in e and "column_g" not in e):
            continue
        want = wash[e["sale"]]["disallowed"]
        if e.get("form8949_code") != "W":
            add(out, e["sale"], "report-scope", "error", "form8949_code stated " + str(e.get("form8949_code", "none")) + ", expected W")
        col = e.get("column_g")
        if col is None or cents(col) != cents(want):
            add(out, e["sale"], "report-scope", "error", "column_g stated " + ("none" if col is None else money(col)) + ", expected " + money(want))
    for s in data["sales"]:
        if s["id"] not in wash:
            continue
        sold_lot = lmap[sold[s["id"]]["lot"]]
        for m in wash[s["id"]]["matches"]:
            repl = lmap[m["lot"]]
            if repl["account"] != sold_lot["account"] or repl["cusip"] != sold_lot["cusip"]:
                add(out, s["id"], "report-scope", "warning", "not reported on 1099-B: replacement lot " + repl["id"] + " is in account " + repl["account"] + " with cusip " + repl["cusip"] + ", sold lot is in account " + sold_lot["account"] + " with cusip " + sold_lot["cusip"])
    return out
