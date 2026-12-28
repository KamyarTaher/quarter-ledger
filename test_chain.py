"""Offline public-data integration checks and deliberately inconsistent copies."""

import copy
import csv
import hashlib
import json
import pickle
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chain import (
    CANCEL,
    CORRECTED,
    DECLARE,
    LISTS,
    MOVE,
    ONCE,
    PAY,
    POSTED,
    REMOVED,
    REPLACED,
    ROOT,
    SETTLE,
    SRA,
    TRANSFER,
    Payment,
    check_print,
    decode,
    load,
)
from protocol import NETWORKS, ZERO, D, EvidenceError, convert_period
from reconcile import (
    CASES,
    _summary,
    first_print,
    index_prints,
    page_rows,
    posting_state,
    quarter_pages,
    reconcile,
)
from replay import outputs

PAYER = "0x34cf1e22b8ae0b5ea0afdd4d0a7f120a235b67ce"
OPERATOR = "0x5164c73a1a2db52bebf62f0b126b52eaec69f657"
SEAT = "0x22b1a2668fbfcb38aad33e2d1e0b157216a22421"
OTHER = "0x72ad7c4d27fc9c2bdf8fde34ddd9bcbe34648af3"
FIL_EPOCH = 4213948


def word(value):
    """ABI word of an integer or a hex address."""
    return "0x" + format(int(value, 16) if isinstance(value, str) else value, "064x")


def move_to(record, epoch):
    """Put a log in a block of its own."""
    record.update(blockNumber=hex(epoch), blockHash=word(epoch))


def receipt_for(log):
    return {**log, "status": "0x1", "logs": [log]}


class PublicReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = load()
        cls.pickled = pickle.dumps(cls.original)

    def setUp(self):
        self.data = pickle.loads(self.pickled)

    def test_manifest_and_all_outputs(self):
        manifest = json.loads((ROOT / "fixtures" / "manifest.json").read_text())["files"]
        self.assertEqual(27, len(manifest))
        self.assertEqual(
            set(manifest), {p.name for p in (ROOT / "fixtures").glob("*.json")} - {"manifest.json"}
        )
        for name, spec in manifest.items():
            self.assertEqual(
                hashlib.sha256((ROOT / "fixtures" / name).read_bytes()).hexdigest(), spec["sha256"]
            )
        for name, content in outputs().items():
            self.assertEqual(content.encode(), (ROOT / "results" / name).read_bytes())

    def test_open_mainnet_and_exact_volume(self):
        (r,) = reconcile(self.data, "main")
        self.assertEqual((598, 68, 3, 2), (r["events"], r["zero_gross"], r["pairs"], r["payers"]))
        self.assertEqual({"rail": 593, "one_time": 5}, r["kinds"])
        self.assertEqual(103496282784 * 10**12, r["stable_atto_usd"])
        self.assertEqual(517481679 * 10**12, r["stable_fee_atto_usd"])
        self.assertEqual(102985253949 * 10**12, r["top_stable_payer_atto_usd"])
        self.assertEqual("not_bound", r["state"])
        self.assertIsNone(r["wire_map"])

    def test_mainnet_back_cover(self):
        (r,) = reconcile(self.data, "main")
        self.assertEqual(4, r["back_covered_events"])
        self.assertEqual(6933991302 * 10**12, r["back_covered_stable_atto_usd"])
        self.assertEqual(
            96562291482 * 10**12, r["measured_atto_usd"] - r["back_covered_stable_atto_usd"]
        )

    def test_calibration_receipts_and_deferred_pricing(self):
        a, b, c = reconcile(self.data, "cal")
        self.assertEqual([2, 5, 1], [r["events"] for r in (a, b, c)])
        self.assertEqual(
            [10 * D, 2018 * D, 822985172659479805], [r["measured_atto_usd"] for r in (a, b, c)]
        )
        self.assertEqual([37], c["settlement_quarters"])
        self.assertEqual((40, 0), (c["quarter"], c["stable_atto_usd"]))
        for r in (a, b, c):
            self.assertEqual(0, r["posted_atto_usd"])
            self.assertEqual("zero_posted_carry_forward", r["state"])
            self.assertIsNone(r["wire_map"])

    def test_display_values_never_used(self):
        self.data["main-q1-volume"]["volumeUsd"] = -1
        self.data["main-q1-page1"]["data"][0]["totalAmount"] = 1e75
        self.data["cal-q40-page1"]["data"][0]["pricingPeriod"]["impliedRate"] = None
        self.assertEqual(reconcile(self.data, "main"), reconcile(self.original, "main"))
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))

    def test_split_rpc_windows(self):
        # One-epoch windows, and logs on the first and last epoch of a window.
        windows = self.data["cal-rpc"]["paymentWindows"]
        logs = windows[0]["logs"]
        windows[:1] = [
            {"first": 4195534, "last": 4196639, "logs": logs[:1]},
            {"first": 4196640, "last": 4196681, "logs": []},
            {"first": 4196682, "last": 4196682, "logs": logs[1:2]},
            {"first": 4196683, "last": 4198413, "logs": logs[2:]},
        ]
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))

    def test_unordered_rows_and_logs(self):
        for win in self.data["main-rpc"]["paymentWindows"]:
            win["logs"].reverse()
        self.data["main-q1-page4"]["data"].reverse()
        self.assertEqual(reconcile(self.data, "main"), reconcile(self.original, "main"))

    def test_network_mix_rejected(self):
        self.data["cal-rpc"]["chainId"] = "0x13a"
        with self.assertRaisesRegex(ValueError, "network"):
            reconcile(self.data, "cal")

    def test_incomplete_indexer_rejected(self):
        self.data["main-status"]["indexedUpTo"] = "6670214"
        with self.assertRaisesRegex(ValueError, "coverage"):
            reconcile(self.data, "main")

    def test_page_sequence_must_be_complete(self):
        del self.data["main-q1-page4"]
        with self.assertRaisesRegex(ValueError, "missing page"):
            reconcile(self.data, "main")

    def test_page_count_must_be_consistent(self):
        self.data["main-q1-page2"]["pagination"]["totalCount"] = "599"
        with self.assertRaisesRegex(ValueError, "pagination"):
            reconcile(self.data, "main")

    def test_duplicate_payment_rejected(self):
        page = self.data["cal-q37-page1"]["data"]
        page[0] = page[1]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            reconcile(self.data, "cal")

    def test_missing_zero_gross_record_rejected_even_if_amount_reconciles(self):
        page = self.data["main-q1-page1"]["data"]
        page.pop(next(i for i, r in enumerate(page) if r["totalAmountBaseUnits"] == "0"))
        for i in range(1, 7):
            self.data[f"main-q1-page{i}"]["pagination"]["totalCount"] = "597"
            if i < 6:
                self.data[f"main-q1-page{i}"]["data"].append(
                    self.data[f"main-q1-page{i + 1}"]["data"].pop(0)
                )
        with self.assertRaisesRegex(ValueError, "unreconciled"):
            reconcile(self.data, "main")

    def test_missing_empty_chain_window_rejected(self):
        self.data["main-rpc"]["paymentWindows"].pop(0)
        with self.assertRaisesRegex(ValueError, "window"):
            reconcile(self.data, "main")

    def test_dropped_log_rejected(self):
        self.data["cal-rpc"]["paymentWindows"][0]["logs"][1]["removed"] = True
        with self.assertRaisesRegex(ValueError, "removed"):
            reconcile(self.data, "cal")

    def test_wrong_log_origin(self):
        self.data["cal-rpc"]["paymentWindows"][0]["logs"][1]["address"] = "0x" + "12" * 20
        with self.assertRaisesRegex(ValueError, "foreign"):
            reconcile(self.data, "cal")

    def test_receipt_revert_rejected(self):
        self.data["cal-rpc"]["paymentReceipts"][0]["status"] = "0x0"
        with self.assertRaisesRegex(ValueError, "receipt"):
            reconcile(self.data, "cal")

    def test_rail_provenance_required(self):
        self.data["main-rpc"]["openingRail"].clear()
        with self.assertRaisesRegex(ValueError, "rail provenance"):
            reconcile(self.data, "main")

    def test_payment_and_operator_join(self):
        r = self.data["cal-q31-page1"]["data"][0]
        r["operator"] = r["payer"]
        with self.assertRaisesRegex(ValueError, "metadata"):
            reconcile(self.data, "cal")

    def test_conflicting_assignment(self):
        self.data["main-q1-page1"]["data"][0]["serviceOrchestrator"] = "0x" + "12" * 20
        with self.assertRaisesRegex(ValueError, "registry"):
            reconcile(self.data, "main")

    def test_closing_state(self):
        self.data["cal-rpc"]["bindings"][0]["closing"] = "0x" + "00" * 32
        with self.assertRaisesRegex(ValueError, "closing"):
            reconcile(self.data, "cal")

    def test_wrong_token_precision(self):
        self.data["main-q1-page2"]["data"][2]["tokenDecimals"] = 18
        with self.assertRaisesRegex(ValueError, "decimal"):
            reconcile(self.data, "main")

    def test_unadmitted_token(self):
        self.data["cal-q31-parameters"]["admittedStablecoins"] = []
        with self.assertRaisesRegex(ValueError, "unadmitted"):
            reconcile(self.data, "cal")

    def test_commission_base_units_checked(self):
        self.data["cal-q31-page1"]["data"][0]["operatorComissionBaseUnits"] = "1"
        with self.assertRaisesRegex(ValueError, "base-unit"):
            reconcile(self.data, "cal")

    def test_untrusted_period_amount(self):
        self.data["cal-rpc"]["auctionTx"]["value"] = "0x1"
        with self.assertRaisesRegex(ValueError, "auction units"):
            reconcile(self.data, "cal")

    def test_wrong_auction_recipient(self):
        self.data["cal-rpc"]["auctionReceipt"]["logs"][0]["topics"][2] = "0x" + "11" * 32
        with self.assertRaisesRegex(ValueError, "auction transfer"):
            reconcile(self.data, "cal")

    def test_period_cannot_move_across_quarters(self):
        self.data["cal-q40-page1"]["data"][0]["pricingPeriod"]["endEpoch"] = "4213948"
        with self.assertRaisesRegex(ValueError, "print"):
            reconcile(self.data, "cal")

    def test_declared_volume_not_trusted(self):
        self.data["cal-q37-volume"]["volumeAttoUsd"] = str(2018 * D + 1)
        with self.assertRaisesRegex(ValueError, "FPV total"):
            reconcile(self.data, "cal")

    def test_same_message_order_needs_trace(self):
        (period,) = self.data["cal-q40-volume"]["pricingPeriods"]
        p = Payment((4222903, 35, 1), 1, None, "one_time", 1, 1, 0, 0)
        with self.assertRaisesRegex(ValueError, "trace"):
            first_print(p, index_prints([period]))

    def test_same_epoch_later_transaction_prices(self):
        (period,) = self.data["cal-q40-volume"]["pricingPeriods"]
        p = Payment((4222903, 34, 1), 1, None, "one_time", 1, 1, 0, 0)
        self.assertEqual(period, first_print(p, index_prints([period])))
        self.assertIsNone(
            first_print(Payment((4222903, 36, 1), *[None] * 7), index_prints([period]))
        )

    def test_gross_reconstructed_with_nonzero_commission(self):
        def log(event, amounts):
            return {
                "blockNumber": "0x5",
                "transactionIndex": "0x1",
                "logIndex": "0x2",
                "topics": [event, word(7)],
                "data": "0x" + "".join(format(n, "064x") for n in amounts),
            }

        self.assertEqual(decode(log(ONCE, [96, 3, 1]), {7: None}).gross, 100)
        self.assertEqual(decode(log(SETTLE, [100, 96, 3, 1, 5]), {7: None}).gross, 100)
        with self.assertRaisesRegex(ValueError, "accounting"):
            decode(log(SETTLE, [99, 96, 3, 1, 5]), {7: None})

    def test_rounding_once_per_period(self):
        self.assertEqual(1, convert_period([1, 1], 1, 2))
        self.assertEqual(0, 2 * convert_period([1], 1, 2))

    def test_correction_timing_and_discrepancy(self):
        cal = NETWORKS[314]
        row = {
            "serviceOrchestrator": "orch",
            "volumeAttoUsd": "1",
            "postingEpoch": "6741894",
            "correction": True,
        }
        post = {"quarterNumber": 1, "aggregatedVolumeAttoUsd": "1", "postings": [row]}
        self.assertEqual(
            "review_difference", posting_state(cal, 1, cal.binds(1), post, {"orch": 2})
        )
        self.assertEqual(
            "matched_for_historical_comparison",
            posting_state(cal, 1, cal.binds(1), post, {"orch": 1}),
        )
        row["postingEpoch"] = str(cal.binds(1))
        with self.assertRaisesRegex(ValueError, "outside"):
            posting_state(cal, 1, cal.binds(1), post, {"orch": 1})

    def test_journal_reconciles_without_replay_code(self):
        with (ROOT / "results" / "journal.csv").open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(
            606, len({(r["chain"], r["transaction_hash"], r["log_index"]) for r in rows})
        )
        gross_sum = 0
        for row in rows:
            amount = sum(int(row[k + "_base_units"]) for k in ("net", "fee", "commission"))
            self.assertEqual(int(row["gross_base_units"]), amount)
            if row["chain"] == "314":
                gross_sum += amount
            if row["pricing_transaction"]:
                self.assertEqual("", row["stable_atto_usd"])
                self.assertEqual(
                    ("37", "40"), (row["settlement_quarter"], row["measurement_quarter"])
                )
        self.assertEqual(103496282784, gross_sum)

    def test_tied_seats_do_not_follow_the_page_order(self):
        journal = []
        reconcile(self.data, "main", journal)
        rows = [
            {**journal[0], "orchestrator": w, "stable_atto_usd": 1} for w in (SEAT, PAYER, OTHER)
        ]
        maps = [_summary(x, {})["hypothetical_stable_only_split"] for x in (rows, rows[::-1])]
        self.assertEqual(maps[0], maps[1])
        self.assertEqual(333333333333333334, maps[0][min(maps[0])])

    def test_hypothetical_does_not_touch_actual_map(self):
        from protocol import BURN

        (main,) = reconcile(self.data, "main")
        self.assertEqual(66997491267115923, main["hypothetical_stable_only_split"][BURN])
        self.assertIsNone(main["wire_map"])

    def test_calibration_posting_evidence_covers_verification(self):
        (sra,) = (c for c in self.data["cal-status"]["contracts"] if c["type"] == "SRA")
        sra["indexedUpTo"] = "4225053"
        reconcile(self.data, "cal")
        sra["indexedUpTo"] = "4225052"
        with self.assertRaisesRegex(ValueError, "SRA coverage"):
            reconcile(self.data, "cal")

    def test_multidigit_page_keys_sorted_numerically(self):
        pages = {}
        for i in range(1, 11):
            pages[f"main-q1-page{i}"] = {
                "pagination": {"page": i, "pagesCount": "10", "totalCount": "901"},
                "data": [i] * (100 if i < 10 else 1),
            }
        ordered = quarter_pages(pages, "main-q1-")
        self.assertEqual(list(range(1, 11)), [p["pagination"]["page"] for p in ordered])
        self.assertEqual(901, len(list(page_rows(ordered))))
        for page in ordered:
            page["pagination"]["totalCount"] = "1000"
        ordered[-1]["data"] *= 100
        self.assertEqual(1000, len(list(page_rows(ordered))))

    def test_multicall_pricing_periods_isolated_by_call_index(self):
        p0 = self.data["cal-q40-volume"]["pricingPeriods"][0]
        p1 = copy.deepcopy(p0)
        p1["endCallIndex"] = 1
        p1["volumeAttoFil"] = "0"
        p1["volumeAttoUsd"] = "0"
        self.data["cal-q40-volume"]["pricingPeriods"].append(p1)
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))
        pay = Payment((4222903, 34, 1), 1, None, "one_time", 1, 1, 0, 0)
        self.assertEqual(p0, first_print(pay, index_prints([p1, p0])))

    def test_posting_state_ignores_zero_gross_only_seat(self):
        cal = NETWORKS[314]
        row = {
            "serviceOrchestrator": "orch",
            "volumeAttoUsd": "1",
            "postingEpoch": "6741894",
            "correction": True,
        }
        post = {"quarterNumber": 1, "aggregatedVolumeAttoUsd": "1", "postings": [row]}
        self.assertEqual(
            "matched_for_historical_comparison",
            posting_state(cal, 1, cal.binds(1), post, {"orch": 1, "zero_only": 0}),
        )

    def test_auction_recipient_padding_rejected(self):
        inp = self.data["cal-rpc"]["auctionTx"]["input"]
        dirty = format(2**160, "064x")
        self.data["cal-rpc"]["auctionTx"]["input"] = inp[: 10 + 64] + dirty + inp[10 + 128 :]
        self.data["cal-rpc"]["auctionReceipt"]["logs"][0]["topics"][2] = "0x" + dirty
        with self.assertRaisesRegex(EvidenceError, "padding"):
            reconcile(self.data, "cal")

    # Synthetic changes to the Calibration capture.

    def window_logs(self, kind, epoch):
        (section,) = (w for w in self.data["cal-rpc"][kind] if w["first"] <= epoch <= w["last"])
        return section["logs"]

    def registry_log(self, epoch, topic, addresses=(PAYER, OPERATOR, SEAT), data="0x"):
        log = {
            "address": SRA,
            "transactionHash": "0x" + format(epoch, "x").rjust(64, "a"),
            "transactionIndex": "0x1",
            "logIndex": "0x7",
            "removed": False,
            "topics": [topic, *map(word, addresses)],
            "data": data,
        }
        move_to(log, epoch)
        self.window_logs("registryWindows", epoch).append(log)

    def fil_payment(self, epoch):
        """Repeat the captured tFIL payment, with its receipt, at another epoch."""
        logs = self.window_logs("paymentWindows", FIL_EPOCH)
        (log,) = (x for x in logs if int(x["blockNumber"], 16) == FIL_EPOCH)
        log = {**log, "transactionHash": "0x" + format(epoch, "x").rjust(64, "b")}
        move_to(log, epoch)
        self.window_logs("paymentWindows", epoch).append(log)
        self.data["cal-rpc"]["paymentReceipts"].append(receipt_for(log))
        return log["transactionHash"]

    def drop_row(self, row):
        """Leave a Q37 stablecoin payment out of the counted page and totals. Return its value."""
        units = int(row["totalAmountBaseUnits"]) * 10 ** (18 - row["tokenDecimals"])
        page, volume = self.data["cal-q37-page1"], self.data["cal-q37-volume"]
        page["data"].remove(row)
        page["pagination"]["totalCount"] = str(len(page["data"]))
        for k in ("stablecoinVolumeAttoUsd", "volumeAttoUsd"):
            volume[k] = str(int(volume[k]) - units)
        return units

    def test_bound_mainnet_quarter_needs_its_registry_logs(self):
        status = self.data["main-status"]
        self.data["main-q1-volume"]["quarter"]["completed"] = True
        status["indexedUpTo"] = "6733254"
        self.assertEqual("not_bound", reconcile(self.data, "main")[0]["state"])
        for record in [status, *status["contracts"]]:
            record["indexedUpTo"] = "6762054"
        with self.assertRaisesRegex(EvidenceError, "incomplete RPC history"):
            reconcile(self.data, "main")
        windows = self.data["main-rpc"]["registryWindows"]
        windows.append({"first": 6670216, "last": 6762053, "logs": []})
        (r,) = reconcile(self.data, "main")
        self.assertEqual("zero_posted_carry_forward", r["state"])

    def test_later_binding_events_cannot_change_closed_quarters(self):
        self.registry_log(4224334, DECLARE, (OTHER, OTHER, OTHER))
        self.registry_log(4224500, CANCEL)
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))
        self.registry_log(4224600, REMOVED, (SEAT,))
        with self.assertRaisesRegex(EvidenceError, "explicit posting, removal"):
            reconcile(self.data, "cal")

    def test_wallet_replaced_after_the_sample(self):
        for a in self.data["cal-admission"]:
            for period in a["admissionPeriods"]:
                period["wallet"] = "0x" + "44" * 20
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))

    def test_first_epoch_is_already_in_the_opening_view(self):
        self.registry_log(4195534, CANCEL)
        with self.assertRaisesRegex(EvidenceError, "opening view"):
            reconcile(self.data, "cal")

    def test_reassignment_in_the_replay(self):
        self.registry_log(4213930, MOVE, data=word(0))
        expected = reconcile(self.original, "cal")
        self.assertEqual(reconcile(self.data, "cal"), expected)
        log = self.window_logs("registryWindows", 4213930)[0]
        for flag in (1, 2):
            log["data"] = word(flag)
            with self.assertRaisesRegex(EvidenceError, "inheritance"):
                reconcile(self.data, "cal")

    def test_payment_before_its_seat_was_admitted(self):
        # FIP section 2.2 reaches back to the quarter start for a seat admitted within it.
        admission, declaration = self.window_logs("registryWindows", 4196555)[3:]
        move_to(admission, 4196700)
        move_to(declaration, 4196710)
        (seat,) = (a for a in self.data["cal-admission"] if a["id"] == SEAT)
        seat["admissionPeriods"][-1]["admissionEpoch"] = "4196700"
        q31, *_ = reconcile(self.data, "cal")
        self.assertEqual(
            (2, 2, 10 * D),
            tuple(q31[k] for k in ("events", "back_covered_events", "measured_atto_usd")),
        )
        # A removal in the same quarter excludes the seat. An admission after it comes too late.
        seat["admissionPeriods"][-1]["removalEpoch"] = "4215694"
        self.assertEqual(q31, reconcile(self.data, "cal")[0])
        seat["admissionPeriods"][-1]["removalEpoch"] = "4215693"
        with self.assertRaisesRegex(EvidenceError, "admission period"):
            reconcile(self.data, "cal")
        self.window_logs("registryWindows", 4196700).remove(admission)
        seat["admissionPeriods"][-1].update(admissionEpoch="4198414", removalEpoch=None)
        with self.assertRaisesRegex(EvidenceError, "admission period"):
            reconcile(self.data, "cal")

    def test_waiting_fil_payment_is_listed(self):
        tx = self.fil_payment(4223500)
        *_, q40 = reconcile(self.data, "cal")
        self.assertEqual(
            [{"transaction": tx, "log_index": 58, "reason": "no later print"}], q40.pop("uncounted")
        )
        *_, expected = reconcile(self.original, "cal")
        self.assertEqual({**q40, "uncounted": []}, expected)
        self.fil_payment(4214000)
        with self.assertRaisesRegex(EvidenceError, "unreconciled"):
            reconcile(self.data, "cal")

    def test_unbound_payment_is_listed(self):
        self.registry_log(4213900, CANCEL)
        self.registry_log(4213930, MOVE, data=word(0))
        with self.assertRaisesRegex(EvidenceError, "indexer and registry disagree"):
            reconcile(self.data, "cal")
        (row,) = (r for r in self.data["cal-q37-page1"]["data"] if r["epoch"] == "4213921")
        units = self.drop_row(row)
        _, q37, _ = reconcile(self.data, "cal")
        self.assertEqual((4, 2018 * D - units), (q37["events"], q37["measured_atto_usd"]))
        self.assertEqual(["pair unbound"], [u["reason"] for u in q37["uncounted"]])

    def test_unadmitted_token_payment_is_listed(self):
        rows = [r for r in self.data["cal-q37-page1"]["data"] if r["railId"] == "54769"]
        self.data["cal-q37-parameters"]["admittedStablecoins"].remove(rows[0]["tokenAddress"])
        lists = self.window_logs("registryWindows", 4202105)
        lists[:] = [e for e in lists if e["topics"][0] != LISTS]
        for r in rows:
            self.drop_row(r)
        _, q37, _ = reconcile(self.data, "cal")
        self.assertEqual(["token not admitted"] * 3, [u["reason"] for u in q37["uncounted"]])

    def test_lists_of_the_measured_quarter_apply(self):
        # Pay is admitted from Q38 on. The tFIL payment settled in Q37 and counts in Q40.
        lists = self.window_logs("registryWindows", 4202105)
        lists[:] = [e for e in lists if e["topics"][0] != LISTS]
        self.data["cal-q37-parameters"]["admittedFilecoinPayContractAddresses"] = []
        for r in list(self.data["cal-q37-page1"]["data"]):
            self.drop_row(r)
        _, q37, q40 = reconcile(self.data, "cal")
        self.assertEqual(["contract not admitted"] * 5, [u["reason"] for u in q37["uncounted"]])
        self.assertEqual(822985172659479805, q40["measured_atto_usd"])

    def test_list_event_applies_from_the_next_quarter(self):
        logs = self.window_logs("registryWindows", 4202105)
        event = logs.pop()
        move_to(event, 4221454)
        self.window_logs("registryWindows", 4221454).append(event)
        self.data["cal-q40-parameters"]["admittedStablecoins"] = []
        with self.assertRaisesRegex(EvidenceError, "unadmitted auction"):
            reconcile(self.data, "cal")

    def test_added_quarter_with_an_older_print(self):
        # Capture an empty Q39 as well, and settle the tFIL payment there instead of in Q37.
        start, end = str(NETWORKS[314159].start(39)), str(NETWORKS[314159].start(40) - 1)
        quarter = {"q": 39, "startEpoch": start, "endEpoch": end, "completed": True}
        totals = ("stablecoinVolumeAttoUsd", "filVolumeAttoUsd", "volumeAttoUsd")
        pages = {"page": 1, "pagesCount": "1", "totalCount": "0"}
        self.data["cal-q39-parameters"] = self.data["cal-q40-parameters"]
        self.data["cal-q39-postings"] = {**self.data["cal-q40-postings"], "quarterNumber": 39}
        self.data["cal-q39-volume"] = {"quarter": quarter, "pricingPeriods": []}
        self.data["cal-q39-volume"].update(dict.fromkeys(totals, "0"))
        self.data["cal-q39-page1"] = {"data": [], "pagination": pages}
        tx = self.fil_payment(4220000)
        logs = self.window_logs("paymentWindows", FIL_EPOCH)
        old = next(x for x in logs if int(x["blockNumber"], 16) == FIL_EPOCH)
        logs.remove(old)
        receipts = self.data["cal-rpc"]["paymentReceipts"]
        receipts[:] = [r for r in receipts if r["transactionHash"] != old["transactionHash"]]
        (row,) = self.data["cal-q40-page1"]["data"]
        row.update(epoch="4220000", transactionHash=tx, quarter=quarter)
        self.data["cal-q40-parameters"]["previousQuarterPricePeriodsCount"] = 1
        with mock.patch.dict(CASES, cal=(*CASES["cal"][:3], (31, 37, 39, 40))):
            *_, q39, q40 = reconcile(self.data, "cal")
        self.assertEqual((0, [39]), (q39["events"], q40["settlement_quarters"]))
        self.assertEqual(822985172659479805, q40["measured_atto_usd"])

    def test_two_seats_at_one_print_round_down_separately(self):
        # The second payment comes after a move to another seat. Both wait for the Q40 print.
        self.registry_log(4214000, MOVE, (PAYER, OPERATOR, OTHER), word(0))
        tx = self.fil_payment(4214100)
        self.data["cal-rpc"]["bindings"][0]["closing"] = word(OTHER)
        page, volume = self.data["cal-q40-page1"], self.data["cal-q40-volume"]
        row = {**page["data"][0], "epoch": "4214100", "transactionHash": tx}
        page["data"].append({**row, "serviceOrchestrator": OTHER})
        page["pagination"]["totalCount"] = "2"
        (period,) = volume["pricingPeriods"]
        lot, claim = int(period["lotAttoUsd"]), int(period["claimAttoFil"])
        together = str(2 * D * lot // claim)
        period.update(volumeAttoFil=str(2 * D), volumeAttoUsd=together)
        volume.update(filVolumeAttoUsd=together, volumeAttoUsd=together)
        *_, q40 = reconcile(self.data, "cal")
        each = D * lot // claim
        self.assertEqual({SEAT: each, OTHER: each}, q40["by_orchestrator_atto_usd"])
        self.assertEqual((2 * each, int(together) - 1), (q40["measured_atto_usd"],) * 2)

    def test_print_identity_ignores_the_derived_start(self):
        # /payments restarts each period at activation. /volume starts at the previous print.
        (period,) = self.data["cal-q40-volume"]["pricingPeriods"]
        period.update(startEpoch="4222000", startTxPosition=3, startCallIndex=1)
        self.assertEqual(reconcile(self.data, "cal"), reconcile(self.original, "cal"))
        first, second = self.data["main-q1-volume"]["pricingPeriods"]
        self.assertEqual(
            second,
            first_print(Payment((6550000, 3, 0), *[None] * 7), index_prints([first, second])),
        )

    def test_print_must_match_the_auction_call(self):
        # Change the indexer's two records alike, so that only the chain data can object.
        for key, value, reason in (
            ("auctionTransactionHash", "0x" + "12" * 32, "auction identity"),
            ("endEpoch", "4222904", "auction position"),
            ("endTxPosition", 36, "auction position"),
            ("endCallIndex", 1, "auction position"),
            ("lotAttoUsd", "1322898263958426041", "auction units"),
            ("claimAttoFil", "1607438758202016112", "auction units"),
        ):
            data = pickle.loads(self.pickled)
            (period,) = data["cal-q40-volume"]["pricingPeriods"]
            for record in (period, data["cal-q40-page1"]["data"][0]["pricingPeriod"]):
                record[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(EvidenceError, reason):
                reconcile(data, "cal")

    def test_smallest_lot_and_six_decimals(self):
        rpc, parameters = self.data["cal-rpc"], self.data["cal-q40-parameters"]
        (period,) = self.data["cal-q40-volume"]["pricingPeriods"]
        parameters["minLotAttoUsd"] = period["lotAttoUsd"]
        check_print(rpc, period, parameters)
        for name in ("admittedStablecoins", "admittedFilecoinPayContractAddresses"):
            with self.assertRaisesRegex(EvidenceError, "unadmitted auction"):
                check_print(rpc, period, {**parameters, name: []})
        (log,) = rpc["auctionReceipt"]["logs"]
        rpc["decimals"][log["address"]] = word(6)
        log["data"] = word(1_300_000)
        rpc["auctionTx"]["input"] = rpc["auctionTx"]["input"][:-64] + log["data"][2:]
        period["lotAttoUsd"] = parameters["minLotAttoUsd"] = str(13 * 10**17)
        check_print(rpc, period, parameters)

    def test_no_fractional_scale(self):
        # A token with 19 decimals would need a division. Refuse it in both places.
        rpc, rows = self.data["cal-rpc"], self.data["cal-q31-page1"]["data"]
        token = rows[0]["tokenAddress"]
        rpc["decimals"][token] = word(19)
        for row in rows:
            row["tokenDecimals"] = 19
        with self.assertRaisesRegex(EvidenceError, "decimal mismatch"):
            reconcile(self.data, "cal")
        (period,) = self.data["cal-q40-volume"]["pricingPeriods"]
        lot = 13 * 10**17
        rpc["auctionTx"]["input"] = rpc["auctionTx"]["input"][:-64] + format(lot * 10, "064x")
        period["lotAttoUsd"] = str(lot)
        with self.assertRaisesRegex(EvidenceError, "auction units"):
            check_print(rpc, period, self.data["cal-q40-parameters"])

    def test_changed_fixture_or_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.json").write_bytes(b"{}")
            good = {"bytes": 2, "sha256": hashlib.sha256(b"{}").hexdigest()}
            for name, spec, reason in (
                ("a.json", {**good, "bytes": 3}, "fixture changed"),
                ("a.json", {**good, "sha256": "0" * 64}, "fixture changed"),
                ("../a.json", good, "bad fixture path"),
                ("a.txt", good, "bad fixture path"),
            ):
                (root / "manifest.json").write_text(json.dumps({"files": {name: spec}}))
                with self.assertRaisesRegex(EvidenceError, reason):
                    load(root)
            (root / "manifest.json").write_text(json.dumps({"files": {"a.json": good}}))
            self.assertEqual({"a": {}}, load(root))


# One captured value changed per row, as (reason, path, new value or function of the old one).
FIRST_PAY, FIRST_SRA = "cal-rpc/paymentWindows/0/logs", "cal-rpc/registryWindows/0/logs"
RECEIPT, AUCTION = "cal-rpc/paymentReceipts/0", "cal-rpc/auctionTx"
ROW, META = "cal-q37-page1/data/0", "cal-q31-volume/quarter"
WRONG_HASH = "0x" + "12" * 32
TAMPERED = [
    ("invalid hex", "cal-rpc/chainId", 314159),
    ("invalid hex", "cal-rpc/chainId", "0x"),
    ("invalid hex", "cal-rpc/chainId", "004cb2f"),
    ("invalid hex", "cal-rpc/chainId", "0x4CB2F"),
    ("invalid hex", "cal-rpc/chainId", "0xg4cb2f"),
    ("network mismatch", "cal-rpc/payAddress", PAY[314]),
    ("network mismatch", "cal-rpc/sraAddress", PAY[314]),
    ("wrong anchor", "cal-rpc/anchor/number", "0x40754c"),
    ("wrong hex width", "cal-rpc/anchor/hash", "0x12"),
    ("unexpected event selection", "cal-rpc/topics", lambda t: t[::-1]),
    ("overlapping RPC window", "cal-rpc/paymentWindows/0/last", 4195533),
    ("overlapping RPC window", "cal-rpc/paymentWindows/-1/last", 4224334),
    ("incomplete RPC history", "cal-rpc/registryWindows", lambda w: w[:-1]),
    ("anonymous log", f"{FIRST_PAY}/0/topics", []),
    ("anonymous log", f"{FIRST_SRA}/0/topics", []),
    ("out-of-range log", f"{FIRST_PAY}/0/blockNumber", hex(4195533)),
    ("out-of-range log", f"{FIRST_PAY}/0/blockNumber", hex(4198414)),
    ("unexpected payment event", f"{FIRST_PAY}/1/topics/0", TRANSFER),
    ("unexpected payment event", f"{FIRST_PAY}/1/topics", lambda t: t + t[:1]),
    ("wrong ABI length", f"{FIRST_PAY}/1/data", lambda d: d + "00"),
    ("wrong ABI length", f"{FIRST_PAY}/1/data", lambda d: "00" + d[2:]),
    ("duplicate rail", "cal-rpc/openingRail", {"52697": "0x" + "00" * 384}),
    ("unexpected rail set", "cal-rpc/railFilter", lambda r: r[:-1]),
    ("inconsistent block", f"{FIRST_SRA}/3/blockHash", WRONG_HASH),
    ("duplicate chain event", FIRST_SRA, lambda x: x + [{**x[4], "transactionHash": WRONG_HASH}]),
    ("receipt coverage", "cal-rpc/paymentReceipts", lambda r: r[1:]),
    ("receipt coverage", "cal-rpc/paymentReceipts", lambda r: r + r[:1]),
    ("receipt mismatch", f"{RECEIPT}/blockHash", WRONG_HASH),
    ("receipt mismatch", f"{RECEIPT}/blockNumber", "0x1"),
    ("receipt mismatch", f"{RECEIPT}/transactionIndex", "0x99"),
    ("receipt mismatch", f"{RECEIPT}/logs", lambda x: x + x),
    ("receipt mismatch", "cal-rpc/auctionReceipt/logs/0/transactionHash", WRONG_HASH),
    ("duplicate binding view", "cal-rpc/bindings", lambda b: b + b),
    ("unverified payer/operator", "cal-rpc/bindings", []),
    ("unexpected admission topics", f"{FIRST_SRA}/3/topics", lambda t: t + t[-1:]),
    ("admission mismatch", f"{FIRST_SRA}/3/topics/1", word(OTHER)),
    ("admission mismatch", f"{FIRST_SRA}/3/logIndex", "0x99"),
    ("unexpected binding topics", f"{FIRST_SRA}/4/topics", lambda t: t[:-1]),
    ("missing binding state", f"{FIRST_SRA}/4/topics/1", word(OTHER)),
    ("auction identity", f"{AUCTION}/chainId", "0x13a"),
    ("auction identity", f"{AUCTION}/hash", WRONG_HASH),
    ("auction identity", f"{AUCTION}/blockHash", WRONG_HASH),
    ("auction identity", f"{AUCTION}/blockNumber", "0x1"),
    ("auction identity", f"{AUCTION}/transactionIndex", "0x1"),
    ("auction identity", f"{AUCTION}/to", OTHER),
    ("auction identity", f"{AUCTION}/input", lambda x: "0x00000000" + x[10:]),
    ("auction identity", "cal-rpc/auctionReceipt/transactionHash", WRONG_HASH),
    ("auction transfer", "cal-rpc/auctionReceipt/logs/0/address", OTHER),
    ("auction transfer", "cal-rpc/auctionReceipt/logs/0/data", WRONG_HASH),
    ("auction transfer", "cal-rpc/auctionReceipt/logs/0/removed", True),
    ("auction transfer", "cal-rpc/auctionReceipt/logs", lambda x: x + x),
    ("admitted list mismatch", "cal-q40-parameters/admittedStablecoins", []),
    ("admitted list mismatch", "cal-q40-parameters/admittedFilecoinPayContractAddresses", []),
    ("admitted list mismatch", "cal-rpc/registryWindows/2/logs/3/data", lambda d: d[:-1] + "1"),
    ("auction units", "cal-q40-parameters/minLotAttoUsd", str(10**30)),
    ("no pages", "cal-q31-page1", None),
    ("inconsistent pagination", "cal-q31-page1/pagination/page", 2),
    ("inconsistent pagination", "cal-q31-page1/pagination/pagesCount", "2"),
    ("inconsistent pagination", "cal-q31-page1/pagination/totalCount", "3"),
    ("excluded payment", f"{ROW}/filecoinPayContractWhitelisted", False),
    ("excluded payment", f"{ROW}/tokenWhitelisted", False),
    ("unadmitted contract", f"{ROW}/filecoinPayContract", PAY[314]),
    ("unadmitted contract", "cal-q31-parameters/admittedFilecoinPayContractAddresses", []),
    ("wrong rail metadata", f"{ROW}/tokenAddress", ZERO),
    ("wrong epoch or rail", f"{ROW}/epoch", "4213105"),
    ("wrong epoch or rail", f"{ROW}/railId", "1"),
    ("settlement quarter mismatch", f"{ROW}/quarter/q", 36),
    ("settlement quarter mismatch", f"{ROW}/quarter/startEpoch", "4212813"),
    ("settlement quarter mismatch", f"{ROW}/quarter/endEpoch", "4215694"),
    ("missing chain event", f"{ROW}/transactionHash", WRONG_HASH),
    ("unadmitted or repriced", f"{ROW}/pricingPeriod", {}),
    ("unadmitted or repriced", "cal-rpc/decimals", {}),
    ("unpriced native payment", "cal-q40-page1/data/0/pricingPeriod", None),
    ("print disagrees", "cal-q40-page1/data/0/pricingPeriod/lotAttoUsd", "1"),
    ("print disagrees", "cal-q40-volume/pricingPeriods", []),
    ("ambiguous prints", "cal-q40-volume/pricingPeriods", lambda p: p + p),
    ("earlier print", "cal-q40-parameters/previousQuarterPricePeriodsCount", 1),
    ("pricing-period subtotal", "cal-q40-volume/pricingPeriods/0/volumeAttoFil", "1"),
    ("pricing-period subtotal", "cal-q40-volume/pricingPeriods/0/volumeAttoUsd", "1"),
    ("FPV total", "cal-q40-volume/filVolumeAttoUsd", "1"),
    ("FPV total", "cal-q37-volume/stablecoinVolumeAttoUsd", "1"),
    ("volume calendar", f"{META}/q", 30),
    ("volume calendar", f"{META}/startEpoch", "4195533"),
    ("volume calendar", f"{META}/endEpoch", "4198414"),
    ("volume calendar", f"{META}/completed", False),
    ("network or coverage", "cal-status/chainId", 314),
    ("network or coverage", "cal-status/indexedUpTo", "4224332"),
    ("FilecoinPayV1 coverage", "cal-status/contracts/2/indexedUpTo", "4224332"),
    ("FilecoinPayV1 coverage", "cal-status/contracts/2/address", PAY[314]),
    ("posting quarter", "cal-q31-postings/quarterNumber", 30),
    ("posting aggregate", "cal-q31-postings/aggregatedVolumeAttoUsd", "1"),
]


class TamperedCapture(unittest.TestCase):
    """The replay must stop with the named reason, not with a wrong number or another error."""

    @classmethod
    def setUpClass(cls):
        cls.original = load()

    def changed(self, path, value):
        name, *keys = path.split("/")
        data = dict(self.original)
        if not keys:
            del data[name]
            return data
        node = data[name] = copy.deepcopy(data[name])
        keys = keys[::-1]
        while len(keys) > 1:
            k = keys.pop()
            node = node[int(k) if isinstance(node, list) else k]
        k = int(keys[0]) if isinstance(node, list) else keys[0]
        node[k] = value(node[k]) if callable(value) else value
        return data

    def test_each_changed_value_is_refused(self):
        for i, (reason, path, value) in enumerate(TAMPERED):
            with self.subTest(i=i, path=path), self.assertRaisesRegex(EvidenceError, reason):
                reconcile(self.changed(path, value), "cal")

    def test_repeated_event_identity(self):
        logs = self.original["cal-rpc"]["registryWindows"][0]["logs"]
        again = copy.deepcopy(logs[4])
        move_to(again, 4196800)
        with self.assertRaisesRegex(EvidenceError, "duplicate chain event"):
            reconcile(self.changed(FIRST_SRA, logs + [again]), "cal")

    def test_unsupported_registry_events(self):
        logs = self.original["cal-rpc"]["registryWindows"][0]["logs"]
        for topic in (POSTED, CORRECTED, REMOVED, REPLACED):
            extra = copy.deepcopy(logs[4])
            extra.update(topics=[topic], transactionHash=WRONG_HASH)
            move_to(extra, 4196800)
            with self.assertRaisesRegex(EvidenceError, "explicit posting, removal or wallet"):
                reconcile(self.changed(FIRST_SRA, logs + [extra]), "cal")

    def test_events_between_sampled_quarters(self):
        base = self.original["cal-rpc"]
        for kind, source, reason in (
            ("registryWindows", base["registryWindows"][0]["logs"][4], "outside sampled quarters"),
            ("paymentWindows", base["paymentWindows"][0]["logs"][1], "unprocessed quarter"),
        ):
            log = {**source, "transactionHash": WRONG_HASH}
            move_to(log, 4202000)
            data = self.changed(f"cal-rpc/{kind}/2/logs", lambda logs, log=log: logs + [log])
            if kind == "paymentWindows":
                data["cal-rpc"]["paymentReceipts"].append(receipt_for(log))
            with self.subTest(kind=kind), self.assertRaisesRegex(EvidenceError, reason):
                reconcile(data, "cal")

    def test_rows_and_prints_filed_under_the_wrong_quarter(self):
        for source, target, reason in (
            ("q40", "q37", "wrong pricing quarter"),
            ("q37", "q31", "stablecoin outside measured quarter"),
        ):
            row = self.original[f"cal-{source}-page1"]["data"][0]
            data = self.changed(f"cal-{target}-page1/data", lambda rows, row=row: rows + [row])
            page = data[f"cal-{target}-page1"]
            page["pagination"]["totalCount"] = str(len(page["data"]))
            with self.subTest(reason), self.assertRaisesRegex(EvidenceError, reason):
                reconcile(data, "cal")
        data = dict(self.original)
        source, target = (copy.deepcopy(data[f"cal-q{q}-volume"]) for q in (40, 37))
        (period,) = source["pricingPeriods"]
        target["pricingPeriods"] = [{**period, "volumeAttoFil": "0", "volumeAttoUsd": "0"}]
        source["pricingPeriods"] = []
        data.update({"cal-q40-volume": source, "cal-q37-volume": target})
        with self.assertRaisesRegex(EvidenceError, "unmatched pricing period"):
            reconcile(data, "cal")

    def test_posting_rows(self):
        cal = NETWORKS[314159]
        post = {"serviceOrchestrator": SEAT, "volumeAttoUsd": str(10 * D), "correction": False}
        post["postingEpoch"] = str(cal.start(32))
        body = {"quarterNumber": 31, "aggregatedVolumeAttoUsd": str(10 * D), "postings": [post]}
        amounts, bound = {SEAT: 10 * D}, cal.binds(31)
        state = posting_state(cal, 31, bound, body, amounts)
        self.assertEqual("matched_for_historical_comparison", state)
        for indexed in (bound - 1, cal.start(32)):
            self.assertEqual("not_bound", posting_state(cal, 31, indexed, body, amounts))
        for reason, change in (
            ("expected correction flag", {"correction": 0}),
            ("outside window", {"postingEpoch": str(cal.start(32) + cal.posting)}),
            ("outside window", {"postingEpoch": str(cal.start(32) - 1)}),
            ("outside window", {"correction": True}),
        ):
            bad = {**body, "postings": [{**post, **change}]}
            with self.subTest(change=change), self.assertRaisesRegex(EvidenceError, reason):
                posting_state(cal, 31, bound, bad, amounts)
        with self.assertRaisesRegex(EvidenceError, "outside window"):
            posting_state(cal, 31, cal.start(32) - 1, body, amounts)
        twice = {**body, "aggregatedVolumeAttoUsd": str(20 * D), "postings": [post, post]}
        with self.assertRaisesRegex(EvidenceError, "duplicate final posting"):
            posting_state(cal, 31, bound, twice, amounts)
        with self.assertRaisesRegex(EvidenceError, "needs corresponding SRA log"):
            reconcile({**self.original, "cal-q31-postings": body}, "cal")
