import contextlib
import io
import json
import os
import unittest
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from wash_sale_check import cli
from wash_sale_check.checks import audit
from wash_sale_check.engine import match_sales
from wash_sale_check.load import load_ledger
from wash_sale_check.model import Finding, InputError, parse_date, term_on

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
NL = chr(10)
ACCOUNTS = [
    {"id": "t1", "kind": "taxable", "owner": "self"},
    {"id": "t2", "kind": "taxable", "owner": "self"},
    {"id": "sp", "kind": "taxable", "owner": "spouse"},
    {"id": "ira", "kind": "ira", "owner": "self"},
]


def lot(lid: str, acquired: str, shares: str, cost: str, account: str = "t1", group: str = "g", cusip: str = "AAAA00001") -> Dict[str, Any]:
    return {"id": lid, "account": account, "group": group, "cusip": cusip, "acquired": acquired, "shares": shares, "cost": cost}


def sale(sid: str, lid: str, day: str, shares: str, proceeds: str, account: str = "t1") -> Dict[str, Any]:
    return {"id": sid, "account": account, "lot": lid, "date": day, "shares": shares, "proceeds": proceeds}


def ledger(lots: List[Dict[str, Any]], sales: List[Dict[str, Any]], stated: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    doc: Dict[str, Any] = {"accounts": ACCOUNTS, "lots": lots, "sales": sales}
    if stated is not None:
        doc["stated"] = stated
    return doc


def result(doc: Dict[str, Any]) -> Dict[str, Any]:
    return match_sales(load_ledger(json.dumps(doc)))


def finds(doc: Dict[str, Any]) -> List[Finding]:
    return audit(load_ledger(json.dumps(doc)))


def pairs(doc: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    return [(f.where, f.check, f.severity) for f in finds(doc)]


def msgs(doc: Dict[str, Any]) -> str:
    return " | ".join(f.message for f in finds(doc))


def run(argv: List[str], data: Optional[Dict[str, bytes]] = None) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> bytes:
        if data is None or path not in data:
            raise OSError(path)
        return data[path]

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, reader if data is not None else None)
    return code, out.getvalue(), err.getvalue()


def run_doc(doc: Dict[str, Any], flags: Optional[List[str]] = None) -> Tuple[int, str, str]:
    return run((flags or []) + ["t.json"], {"t.json": json.dumps(doc).encode()})


def sample(name: str) -> Tuple[int, str, str]:
    return run([os.path.join(SAMPLES, name)])


def edge(buy: str) -> Dict[str, Any]:
    return ledger([lot("old", "2025-06-01", "1", "100"), lot("new", buy, "1", "90")], [sale("s", "old", "2026-01-15", "1", "80")])


def partial() -> Dict[str, Any]:
    lots = [lot("old", "2025-09-20", "100", "5000"), lot("a", "2025-12-12", "50", "2750"), lot("b", "2025-12-19", "25", "1125")]
    return ledger(lots, [sale("s", "old", "2026-01-02", "100", "4000")])


def example_three(stated: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    lots = [lot("old", "2025-06-01", "100", "5000")] + [lot("r" + str(i), "2026-02-" + str(15 + i), "50", "2000") for i in (1, 2, 3, 4)]
    return ledger(lots, [sale("s", "old", "2026-02-02", "100", "4000")], stated)


class WindowTests(unittest.TestCase):
    def test_window_edges(self) -> None:
        for buy in ("2025-12-16", "2026-02-14"):
            self.assertEqual(list(result(edge(buy))["wash"]), ["s"], buy)
        for buy in ("2025-12-15", "2026-02-15"):
            self.assertEqual(result(edge(buy))["wash"], {}, buy)

    def test_partial_match(self) -> None:
        res = result(partial())
        self.assertEqual((res["wash"]["s"]["disallowed"], res["wash"]["s"]["shares"]), (750, 75))
        self.assertEqual((res["carry"]["a"], res["carry"]["b"]), (500, 250))
        self.assertEqual(finds(partial()), [])

    def test_more_replacements_than_shares(self) -> None:
        res = result(example_three())
        self.assertEqual(res["carry"], {"r1": 500, "r2": 500})
        self.assertEqual([m["lot"] for m in res["wash"]["s"]["matches"]], ["r1", "r2"])

    def test_replacement_shares_are_used_once(self) -> None:
        lots = [lot("o1", "2025-05-01", "100", "5000"), lot("o2", "2025-06-01", "100", "5000"), lot("r", "2026-03-05", "100", "4100")]
        doc = ledger(lots, [sale("s1", "o1", "2026-03-02", "100", "4000"), sale("s2", "o2", "2026-03-10", "100", "4000")])
        res = result(doc)
        self.assertEqual((list(res["wash"]), res["carry"]), (["s1"], {"r": 1000}))
        doc["stated"] = {"sales": [{"sale": "s1", "disallowed": "1000"}, {"sale": "s2", "disallowed": "1000"}]}
        self.assertEqual(pairs(doc), [("s2", "window-match", "error")])

    def test_same_day_losses_go_in_order_of_acquisition(self) -> None:
        lots = [lot("o1", "2025-04-01", "100", "5000"), lot("o2", "2025-05-01", "100", "6000"), lot("r", "2026-03-10", "100", "4000")]
        doc = ledger(lots, [sale("second", "o2", "2026-03-02", "100", "4000"), sale("first", "o1", "2026-03-02", "100", "4000")])
        self.assertEqual(list(result(doc)["wash"]), ["first"])

    def test_gains_and_other_groups_do_not_match(self) -> None:
        gain = ledger([lot("old", "2025-06-01", "1", "100"), lot("new", "2025-12-20", "1", "90")], [sale("s", "old", "2026-01-15", "1", "150")])
        self.assertEqual(result(gain)["wash"], {})
        other = edge("2025-12-20")
        other["lots"][1]["group"] = "other"
        self.assertEqual(result(other)["wash"], {})

    def test_sold_lot_is_not_its_own_replacement(self) -> None:
        doc = ledger([lot("only", "2026-01-10", "10", "1000")], [sale("s", "only", "2026-01-20", "10", "800")])
        self.assertEqual(result(doc)["wash"], {})

    def test_stated_disallowed_is_compared_to_the_cent(self) -> None:
        doc = partial()
        doc["stated"] = {"sales": [{"sale": "s", "disallowed": "750.004"}]}
        self.assertEqual(finds(doc), [])
        doc["stated"] = {"sales": [{"sale": "s", "disallowed": "1000"}]}
        self.assertIn("disallowed stated 1000.00, expected 750.00", msgs(doc))
        doc["stated"] = {"sales": [{"sale": "s", "disallowed": "0"}]}
        self.assertEqual(pairs(doc), [("s", "window-match", "error")])


class BasisTests(unittest.TestCase):
    def test_basis_is_carried_in_a_taxable_account(self) -> None:
        doc = ledger([lot("old", "2025-06-01", "10", "1000"), lot("new", "2025-12-01", "10", "800")], [sale("s", "old", "2025-11-20", "10", "750")], {"lots": [{"lot": "new", "adjusted_basis": "1050"}]})
        self.assertEqual(finds(doc), [])

    def test_retirement_account_gets_no_basis(self) -> None:
        lots = [lot("old", "2025-06-01", "100", "1000"), lot("new", "2025-12-22", "100", "700", account="ira")]
        doc = ledger(lots, [sale("s", "old", "2025-12-19", "100", "600")], {"lots": [{"lot": "new", "adjusted_basis": "700"}], "sales": [{"sale": "s", "disallowed": "400"}]})
        self.assertEqual(result(doc)["wash"]["s"]["disallowed"], 400)
        self.assertEqual(result(doc)["carry"], {})
        self.assertEqual([f.check for f in finds(doc)], ["report-scope"])
        doc["stated"]["lots"][0]["adjusted_basis"] = "1100"
        self.assertIn("adjusted_basis stated 1100.00, expected 700.00; a retirement account lot gets no added basis", msgs(doc))

    def test_spouse_account_carries_basis(self) -> None:
        lots = [lot("old", "2025-06-01", "100", "1000"), lot("new", "2025-12-22", "100", "700", account="sp")]
        doc = ledger(lots, [sale("s", "old", "2025-12-19", "100", "600")], {"lots": [{"lot": "new", "adjusted_basis": "1100"}]})
        self.assertEqual([f.check for f in finds(doc)], ["report-scope"])

    def same_day(self, net: str) -> Dict[str, Any]:
        lots = [lot("o1", "2025-03-01", "100", "15800"), lot("o2", "2025-04-01", "100", "10000"), lot("o3", "2025-05-01", "100", "9500"), lot("r", "2026-01-09", "250", "25000")]
        sales = [sale("s" + str(i), "o" + str(i), "2025-12-26", "100", "12500") for i in (1, 2, 3)]
        return ledger(lots, sales, {"net_gain": net, "lots": [{"lot": "r", "adjusted_basis": "28300"}]})

    def test_same_day_blocks(self) -> None:
        res = result(self.same_day("5500"))
        self.assertEqual((list(res["wash"]), res["wash"]["s1"]["disallowed"], res["carry"]["r"] / 100), (["s1"], 3300, 33))
        self.assertEqual(finds(self.same_day("5500")), [])

    def test_netted_gain_is_an_error(self) -> None:
        got = [f for f in finds(self.same_day("2200")) if f.severity == "error"]
        self.assertEqual([(f.where, f.check) for f in got], [("ledger", "basis-carry")])
        self.assertIn("net_gain stated 2200.00, expected 5500.00; the stated value nets", got[0].message)

    def test_stated_basis_errors(self) -> None:
        doc = partial()
        doc["stated"] = {"lots": [{"lot": "a", "adjusted_basis": "2750"}, {"lot": "b", "adjusted_basis": "1375"}]}
        self.assertEqual(pairs(doc), [("a", "basis-carry", "error")])
        stated = {"lots": [{"lot": "r" + str(i), "adjusted_basis": "2250"} for i in (1, 2, 3, 4)]}
        self.assertEqual(sorted(f.where for f in finds(example_three(stated)) if f.severity == "error"), ["r1", "r2", "r3", "r4"])
        ok = {"lots": [{"lot": "r1", "adjusted_basis": "2500"}, {"lot": "r2", "adjusted_basis": "2500"}, {"lot": "r3", "adjusted_basis": "2000"}, {"lot": "r4", "adjusted_basis": "2000"}]}
        self.assertEqual([f for f in finds(example_three(ok)) if f.severity == "error"], [])


class HoldingTests(unittest.TestCase):
    def tack(self, stated: Dict[str, Any]) -> Dict[str, Any]:
        lots = [lot("old", "2025-01-10", "100", "5000"), lot("new", "2025-11-20", "100", "4200")]
        sales = [sale("s1", "old", "2025-11-03", "100", "4000"), sale("s2", "new", "2026-02-15", "100", "6000")]
        return ledger(lots, sales, stated)

    def test_tacked_date_and_long_term(self) -> None:
        stated = {"lots": [{"lot": "new", "adjusted_acquired": "2025-01-27", "term_at": {"date": "2026-02-15", "term": "long"}, "adjusted_basis": "5200"}]}
        self.assertEqual(result(self.tack(stated))["tack"]["new"], date(2025, 1, 27))
        self.assertEqual([f for f in finds(self.tack(stated)) if f.severity == "error"], [])

    def test_stated_term_and_date_errors(self) -> None:
        got = finds(self.tack({"lots": [{"lot": "new", "adjusted_acquired": "2025-11-20", "term_at": {"date": "2026-02-15", "term": "short"}}]}))
        self.assertEqual([(f.check, f.severity) for f in got if f.severity == "error"], [("holding-tack", "error"), ("holding-tack", "error")])
        self.assertIn("adjusted_acquired stated 2025-11-20, expected 2025-01-27", got[0].message)
        self.assertIn("term on 2026-02-15 stated short, expected long", got[1].message)

    def test_untouched_lot_keeps_its_date(self) -> None:
        stated = {"lots": [{"lot": "old", "adjusted_acquired": "2025-01-10", "term_at": {"date": "2026-01-10", "term": "short"}}]}
        self.assertEqual([f for f in finds(self.tack(stated)) if f.check == "holding-tack"], [])

    def test_term_boundary(self) -> None:
        self.assertEqual(term_on(date(2025, 1, 27), date(2026, 1, 27)), "short")
        self.assertEqual(term_on(date(2025, 1, 27), date(2026, 1, 28)), "long")
        self.assertEqual((term_on(date(2028, 2, 29), date(2029, 3, 1)), term_on(date(2028, 2, 29), date(2029, 3, 2))), ("short", "long"))

    def test_lot_matched_twice_warns(self) -> None:
        lots = [lot("o1", "2025-05-01", "100", "5000"), lot("o2", "2025-06-01", "100", "5000"), lot("r", "2026-03-05", "200", "8000")]
        doc = ledger(lots, [sale("s1", "o1", "2026-03-02", "100", "4000"), sale("s2", "o2", "2026-03-10", "100", "4000")])
        self.assertEqual(pairs(doc), [("r", "window-match", "warning")])
        self.assertEqual(result(doc)["tack"]["r"], date(2026, 3, 5) - (date(2026, 3, 2) - date(2025, 5, 1)))


class ReportTests(unittest.TestCase):
    def pair(self, new_account: str = "t1", new_cusip: str = "AAAA00001", stated: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        lots = [lot("old", "2025-06-01", "10", "1000"), lot("new", "2025-12-01", "10", "800", account=new_account, cusip=new_cusip)]
        return ledger(lots, [sale("s", "old", "2025-11-20", "10", "750")], stated)

    def test_same_account_and_cusip_is_quiet(self) -> None:
        self.assertEqual(finds(self.pair()), [])

    def test_other_account_warns(self) -> None:
        self.assertEqual(pairs(self.pair("t2")), [("s", "report-scope", "warning")])
        self.assertIn("not reported on 1099-B: replacement lot new is in account t2", msgs(self.pair("t2")))

    def test_other_cusip_warns(self) -> None:
        self.assertEqual(pairs(self.pair(new_cusip="BBBB00002")), [("s", "report-scope", "warning")])

    def test_form_8949_fields(self) -> None:
        good = {"sales": [{"sale": "s", "form8949_code": "W", "column_g": "250"}]}
        self.assertEqual(finds(self.pair(stated=good)), [])
        self.assertIn("form8949_code stated none, expected W", msgs(self.pair(stated={"sales": [{"sale": "s", "column_g": "250"}]})))
        self.assertIn("column_g stated -250.00, expected 250.00", msgs(self.pair(stated={"sales": [{"sale": "s", "form8949_code": "W", "column_g": "-250"}]})))
        self.assertIn("column_g stated none, expected 250.00", msgs(self.pair(stated={"sales": [{"sale": "s", "form8949_code": "W"}]})))
        self.assertEqual(finds(self.pair(stated={"sales": [{"sale": "s"}]})), [])


class SampleTests(unittest.TestCase):
    def test_valid_sample(self) -> None:
        code, out, err = sample("valid.json")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("errors: 0, warnings: 3", out)

    def test_fail_sample(self) -> None:
        code, out, err = sample("fail.json")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("errors: 11, warnings: 1", out)

    def test_json_output(self) -> None:
        doc = partial()
        doc["stated"] = {"sales": [{"sale": "s", "disallowed": "1"}]}
        code, out, err = run_doc(doc, ["--json"])
        data = json.loads(out)
        self.assertEqual((code, data["errors"], data["wash_sales"], data["findings"][0]["check"]), (1, 1, 1, "window-match"))


class InputTests(unittest.TestCase):
    def bad(self, doc: Any) -> str:
        with self.assertRaises(InputError) as ctx:
            load_ledger(doc if isinstance(doc, str) else json.dumps(doc))
        return str(ctx.exception)

    def test_invalid_json_exits_2(self) -> None:
        self.assertEqual(run(["a"], {"a": b"{"}), (2, "", "error: a: invalid JSON" + NL))

    def test_oversold_lot_exits_2(self) -> None:
        doc = ledger([lot("l", "2025-01-02", "10", "100")], [sale("a", "l", "2025-03-01", "6", "50"), sale("b", "l", "2025-03-02", "6", "50")])
        self.assertEqual(run_doc(doc), (2, "", "error: t.json: sales[1]: sells more shares than the lot holds" + NL))

    def test_february_29_exits_2(self) -> None:
        doc = ledger([lot("l", "2028-02-29", "10", "100")], [])
        self.assertEqual(run_doc(doc), (2, "", "error: t.json: lots[0].acquired: February 29 is not supported" + NL))

    def test_bad_references(self) -> None:
        base = [lot("l", "2025-01-02", "10", "100")]
        self.assertIn("unknown account", self.bad(ledger([lot("l", "2025-01-02", "10", "100", account="zz")], [])))
        self.assertIn("unknown lot", self.bad(ledger(base, [sale("s", "zz", "2025-03-01", "1", "1")])))
        self.assertIn("lot is in another account", self.bad(ledger(base, [sale("s", "l", "2025-03-01", "1", "1", account="t2")])))
        self.assertIn("retirement account", self.bad(ledger([lot("l", "2025-01-02", "10", "100", account="ira")], [sale("s", "l", "2025-03-01", "1", "1", account="ira")])))
        self.assertIn("sold before it was acquired", self.bad(ledger(base, [sale("s", "l", "2025-01-01", "1", "1")])))
        self.assertIn("unknown sale", self.bad(ledger(base, [], {"sales": [{"sale": "zz"}]})))
        self.assertIn("unknown lot", self.bad(ledger(base, [], {"lots": [{"lot": "zz"}]})))

    def test_bad_values(self) -> None:
        self.assertIn("shares: must be above 0", self.bad(ledger([lot("l", "2025-01-02", "0", "100")], [])))
        self.assertIn("cost: must not be negative", self.bad(ledger([lot("l", "2025-01-02", "1", "-1")], [])))
        self.assertIn("must be a date as YYYY-MM-DD", self.bad(ledger([lot("l", "2025-1-2", "1", "1")], [])))
        self.assertIn("must be a real date", self.bad(ledger([lot("l", "2025-02-30", "1", "1")], [])))
        self.assertIn("year must be", self.bad(ledger([lot("l", "1800-01-01", "1", "1")], [])))
        self.assertIn("must be one of taxable", self.bad({"accounts": [{"id": "a", "kind": "x", "owner": "self"}], "lots": [], "sales": []}))
        self.assertIn("duplicate id", self.bad(ledger([lot("l", "2025-01-02", "1", "1"), lot("l", "2025-01-02", "1", "1")], [])))
        self.assertIn("missing key sales", self.bad({"accounts": [], "lots": []}))
        self.assertIn("unknown key zzz", self.bad({"accounts": [], "lots": [], "sales": [], "zzz": 1}))
        self.assertIn("must be a number", self.bad(ledger([lot("l", "2025-01-02", True, "1")], [])))
        self.assertIn("above 10^12", self.bad(ledger([lot("l", "2025-01-02", "1", "1e13")], [])))
        self.assertEqual(self.bad("[1]"), "file: must be an object")

    def test_date_parsing_is_strict(self) -> None:
        self.assertEqual(parse_date("2026-01-15", "d"), date(2026, 1, 15))
        for text in ("20260115", "2026-01-15 ", "2026/01/15", "+026-01-15", "2026-01-1x"):
            with self.assertRaises(InputError):
                parse_date(text, "d")

    def test_file_errors(self) -> None:
        self.assertEqual(run(["a"], {"a": bytes([255, 254])}), (2, "", "error: a: not valid UTF-8" + NL))
        self.assertEqual(run(["a"], {"a": b"x" * 1000001}), (2, "", "error: a: larger than 1000000 bytes" + NL))
        self.assertEqual(run(["b"], {"a": b"{}"}), (2, "", "error: b: cannot read file" + NL))
        empty = json.dumps({"accounts": [], "lots": [], "sales": []}).encode()
        self.assertEqual(run(["a"], {"a": empty}), (0, "files: 1, sales: 0, wash sales: 0, errors: 0, warnings: 0" + NL, ""))

    def test_usage_errors(self) -> None:
        for argv in ([], ["--bogus"], [""], ["--json"], ["--json", "--json", "a"]):
            self.assertEqual(run(argv, {"a": b"{}"}), (2, "", "error: expected [--json] FILE..." + NL))
