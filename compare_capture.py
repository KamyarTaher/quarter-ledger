"""Compare the published Q1 calibration sample with the corresponding journal prefix."""

import argparse
import csv
from collections import Counter
from pathlib import Path


def rows(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def compare(sample, journal):
    cutoff = 6_667_046
    earlier = Counter((int(r["epoch"]), int(r["log_index"]), int(r["volume_micro"]),
                       int(r["fee_micro"])) for r in sample)
    main = [r for r in journal if r["chain"] == "314" and r["measurement_quarter"] == "1"]
    if {r["decimals"] for r in main} != {"6"} or len({r["token"] for r in main}) != 1:
        raise ValueError("expected one six-decimal token")
    prefix = Counter((int(r["epoch"]), int(r["log_index"]), int(r["gross_base_units"]),
                      int(r["fee_base_units"])) for r in main if int(r["epoch"]) <= cutoff)
    if len(sample) != 514 or len(main) != 598 or earlier != prefix:
        raise ValueError("Q1 row counts or amounts differ from the published comparison")
    base = sum(int(r["volume_micro"]) for r in sample)
    extra = sum(int(r["gross_base_units"]) for r in main if int(r["epoch"]) > cutoff)
    if (base, extra) != (103341786519, 154496265):
        raise ValueError("Q1 subtotals differ from the published comparison")
    print(f"{len(sample)} matching rows + {len(main) - len(sample)} later rows = {len(main)}")
    print(f"{base} + {extra} = {base + extra} micro-axlUSDC")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration_csv", type=Path)
    args = parser.parse_args()
    compare(rows(args.calibration_csv), rows(Path(__file__).parent / "results" / "journal.csv"))
