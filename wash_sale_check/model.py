import decimal
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

decimal.getcontext().prec = 60
NL = chr(10)
MAX_BYTES = 1000000
MAX_ITEMS = 1000
BIG = Decimal(10) ** 12
CENT = Decimal("0.01")
WINDOW = 30


class InputError(Exception):
    pass


@dataclass
class Finding:
    where: str
    check: str
    severity: str
    message: str


def cents(d: Decimal) -> Decimal:
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def money(d: Decimal) -> str:
    return "{:.2f}".format(cents(d))


def parse_date(v: object, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v.isascii() and v[4] == "-" and v[7] == "-" and (v[:4] + v[5:7] + v[8:]).isdigit()
    if not ok or not isinstance(v, str):
        raise InputError(where + ": must be a date as YYYY-MM-DD")
    try:
        d = date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + ": must be a real date")
    if d.year < 1990 or d.year > 2099:
        raise InputError(where + ": year must be 1990 to 2099")
    if d.month == 2 and d.day == 29:
        raise InputError(where + ": February 29 is not supported")
    return d


def anniversary(d: date) -> date:
    if d.month == 2 and d.day == 29:
        return date(d.year + 1, 3, 1)
    return date(d.year + 1, d.month, d.day)


def term_on(acquired: date, on: date) -> str:
    return "long" if on > anniversary(acquired) else "short"


def shift(d: date, days: int) -> date:
    return d + timedelta(days=days)
