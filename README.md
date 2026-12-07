# wash-sale-check

Recheck the wash-sale results your software or broker statement claims against the rule text, across every account in a made-up ledger.

[![Checks](https://github.com/bde-labs/wash-sale-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/wash-sale-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

An engineering demo on made-up data. It is not tax, legal or investment advice. Whether two securities are substantially identical is an input, never inferred. Dealers, section 475 traders, options and short sales are not modeled. It only reads files: no real trades, accounts, securities or tax data.

`wash-sale-check` reads a made-up multi-account trade ledger and the wash-sale results some software or statement says apply, and rechecks them against the rule text (26 U.S.C. 1091 and 26 CFR 1.1091-1, 1.1091-2, 1.1223-1, 1.6045-1). Prior calculators were not copied.

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/wash-sale-check wash-sale-check LEDGER.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/wash-sale-check
wash-sale-check LEDGER.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/wash-sale-check.git && cd wash-sale-check
python3 -B -m wash_sale_check samples/valid.json
bash check
```

Output of `python3 -B -m wash_sale_check samples/fail.json` (exit code 1):

```text
samples/fail.json:u-s2 window-match error: disallowed stated 1000.00, expected 0.00
samples/fail.json:p-a basis-carry error: adjusted_basis stated 2750.00, expected 3250.00
samples/fail.json:e-1 basis-carry error: adjusted_basis stated 2250.00, expected 2500.00
samples/fail.json:e-2 basis-carry error: adjusted_basis stated 2250.00, expected 2500.00
samples/fail.json:e-3 basis-carry error: adjusted_basis stated 2250.00, expected 2000.00
samples/fail.json:e-4 basis-carry error: adjusted_basis stated 2250.00, expected 2000.00
samples/fail.json:i-ira basis-carry error: adjusted_basis stated 1100.00, expected 700.00; a retirement account lot gets no added basis
samples/fail.json:ledger basis-carry error: net_gain stated 2200.00, expected 6050.00
samples/fail.json:t-new holding-tack error: term on 2026-02-15 stated short, expected long
samples/fail.json:r-s report-scope error: form8949_code stated N, expected W
samples/fail.json:q-s report-scope error: column_g stated -250.00, expected 250.00
samples/fail.json:i-s report-scope warning: not reported on 1099-B: replacement lot i-ira is in account ira with cusip AAAA00001, sold lot is in account t1 with cusip AAAA00001
files: 1, sales: 12, wash sales: 8, errors: 11, warnings: 1
```

## Use

```
python3 -B -m wash_sale_check [--json] FILE...
```

Each file is a JSON object with `accounts` (`id`, `kind` taxable, ira or roth_ira, `owner` self or spouse), `lots` (`id`, `account`, `group`, `cusip`, `acquired`, `shares`, `cost`), `sales` (`id`, `account`, `lot`, `date`, `shares`, `proceeds`) and an optional `stated` object (`sales`, `lots`, `net_gain`). Dates are `YYYY-MM-DD`; February 29 is rejected. Money is compared to the cent. `cost` is the basis before any wash-sale adjustment, and sales are judged on that cost.

Exit 1 if any finding is an `error`, else 0, and 2 for invalid input.

## Checks

- `window-match`: the 61-day window is 30 days before to 30 days after the sale. Loss sales go in order of sale date (same day: order of original acquisition) and take replacement shares of the same declared `group` in order of acquisition from any account in the file, except the lot being sold. When fewer shares were bought than sold, only that share of the loss is disallowed, and a replacement share is used once.
- `basis-carry`: the disallowed loss is added to the replacement lots in proportion to the shares matched. A replacement in an ira or roth_ira account disallows the loss but adds no basis. The stated net gain is the sales' gains plus all disallowed losses.
- `holding-tack`: adjusted acquisition date = replacement date minus the days the sold lot was held; the term on a date is long when that date is after the first anniversary (February 29 counts as March 1).
- `report-scope`: a wash sale needs Form 8949 code W and a column (g) equal to the disallowed amount; a replacement in another account or with another cusip is listed as not reported on a 1099-B.

## Limits

A lot matched by more than one loss sale gets a warning and the first match sets its date. Not modeled: short sales, options, futures, average-basis funds, digital assets, capital-loss limits and any tax computation.

## Contributing

Bug reports, false positives and new synthetic sample files are welcome. Open an issue at
https://github.com/bde-labs/wash-sale-check/issues or start a thread at
https://github.com/bde-labs/wash-sale-check/discussions. Run `bash check` before you send a pull request.
