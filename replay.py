"""Run from any directory. Default mode only reads and checks files."""

import argparse
import csv
import io
import json

from chain import ROOT, load
from reconcile import CASES, reconcile
from study import demonstration, scenarios


def outputs():
    fixtures = load()
    journal = []
    reports = [r for tag in CASES for r in reconcile(fixtures, tag, journal)]
    journal.sort(
        key=lambda row: (row["chain"], row["epoch"], row["transaction_hash"], row["log_index"])
    )
    return {
        "observed.json": json.dumps(reports, indent=2, sort_keys=True) + "\n",
        "example.json": json.dumps(demonstration(), indent=2) + "\n",
        "journal.csv": csv_table(journal),
        "scenarios.csv": csv_table(list(scenarios())),
    }


def csv_table(rows):
    table = io.StringIO()
    writer = csv.DictWriter(table, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return table.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="replace the four local result files")
    args = parser.parse_args()
    results = ROOT / "results"
    for name, output in outputs().items():
        target = results / name
        raw = output.encode()
        if args.write:
            results.mkdir(exist_ok=True)
            target.write_bytes(raw)
        if not target.exists() or target.read_bytes() != raw:
            raise SystemExit("output differs: " + name)
        if name == "observed.json":
            for r in json.loads(output):
                print(
                    f"{r['chain']} Q{r['quarter']} | {r['events']} events | "
                    f"{r['measured_atto_usd']} atto-USD | {r['state']}"
                )
        else:
            print(
                f"{name} matched ({len(output.splitlines()) - 1} rows)"
                if name.endswith(".csv")
                else f"{name} matched"
            )
