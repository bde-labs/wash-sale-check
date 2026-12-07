from datetime import date
from decimal import Decimal
from typing import Any, Dict, List

from .model import WINDOW, shift


def sale_cost(sale: Dict[str, Any], lmap: Dict[str, Dict[str, Any]]) -> Decimal:
    lot = lmap[sale["lot"]]
    return lot["cost"] * sale["shares"] / lot["shares"]


def match_sales(data: Dict[str, Any]) -> Dict[str, Any]:
    lmap = data["lmap"]
    room: Dict[str, Decimal] = {c["id"]: c["shares"] for c in data["lots"]}
    wash: Dict[str, Dict[str, Any]] = {}
    carry: Dict[str, Decimal] = {}
    tack: Dict[str, date] = {}
    times: Dict[str, int] = {}
    losses = []
    for s in data["sales"]:
        loss = sale_cost(s, lmap) - s["proceeds"]
        if loss > 0:
            losses.append((s["date"], lmap[s["lot"]]["acquired"], s["id"], s, loss))
    losses.sort(key=lambda t: (t[0], t[1], t[2]))
    for day, _, _, s, loss in losses:
        sold = lmap[s["lot"]]
        pool = [c for c in data["lots"] if c["id"] != sold["id"] and c["group"] == sold["group"] and shift(day, -WINDOW) <= c["acquired"] <= shift(day, WINDOW)]
        pool.sort(key=lambda c: (c["acquired"], c["id"]))
        need = s["shares"]
        matches: List[Dict[str, Any]] = []
        for c in pool:
            take = min(need, room[c["id"]])
            if take > 0:
                matches.append({"lot": c["id"], "shares": take})
                room[c["id"]] -= take
                need -= take
        done = s["shares"] - need
        if done == 0:
            continue
        total = loss * done / s["shares"]
        for m in matches:
            m["amount"] = total * m["shares"] / done
            repl = lmap[m["lot"]]
            if data["accounts"][repl["account"]]["kind"] == "taxable":
                carry[m["lot"]] = carry.get(m["lot"], Decimal(0)) + m["amount"]
                times[m["lot"]] = times.get(m["lot"], 0) + 1
                tack.setdefault(m["lot"], shift(repl["acquired"], -(day - sold["acquired"]).days))
        wash[s["id"]] = {"loss": loss, "disallowed": total, "shares": done, "matches": matches}
    return {"wash": wash, "carry": carry, "tack": tack, "times": times}
