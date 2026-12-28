"""Synthetic rule boundaries and finite property checks. No external services."""

import random
import unittest
from fractions import Fraction

from protocol import (
    BURN,
    NETWORKS,
    ZERO,
    Calendar,
    Change,
    D,
    EvidenceError,
    convert_period,
    digits,
    encode_shares,
    filing,
    interpolate,
    ownership,
    prospective,
    service_step,
    shares,
)
from study import (
    RULES,
    A,
    B,
    Flow,
    compare,
    demonstration,
    scenarios,
    seats,
    verify_submission,
)

MAIN = NETWORKS[314]
SMALL = Calendar(100, 20, 2, 3)
WALLETS = ["0x" + format(i, "040x") for i in range(1, 66)]


def fip_table(history, cutoff):
    """Second implementation. Turn the binding table of FIP section 2.2 into credited spans."""
    spans, live, loose = [], None, (0, 0, 0)

    def registered(executed, unbound):
        q = SMALL.quarter(executed[0])
        following = (SMALL.start(q + 1), -1, -1)
        if executed[0] >= following[0] - cutoff:
            return following
        return max((SMALL.start(q), -1, -1), unbound)

    for pos, kind, who, inherit in history:
        opened = (SMALL.start(SMALL.quarter(pos[0])), -1, -1)
        if kind == "declare":
            begin = registered(pos, loose)
            live = who, begin, begin, max(begin, pos)
        elif kind == "remove":
            if live and live[0] == who:
                spans.append((live[1], pos, who))
                live, loose = None, pos
            spans = [(a, min(b, opened) if w == who else b, w) for a, b, w in spans]
        elif kind == "release":
            spans.append((live[1], pos, who))
            live, loose = None, pos
        elif live and inherit and live[3] >= opened:
            live = who, live[2], live[2], max(live[2], opened)
        else:
            if live:
                spans.append((live[1], pos, live[0]))
            live = who, pos, registered(pos, pos if live else loose), pos
    if live:
        spans.append((live[1], (10**9, 0, 0), live[0]))
    return spans, live and live[0]


class Registry(unittest.TestCase):
    def test_calendars_and_boundaries(self):
        self.assertEqual((6470280, 6733254, 6762054), (MAIN.start(1), MAIN.start(2), MAIN.binds(1)))
        self.assertEqual(4225054, NETWORKS[314159].binds(40))
        for c in NETWORKS.values():
            for q in range(1, 101):
                self.assertEqual(q, c.quarter(c.start(q)))
                self.assertEqual(q, c.quarter(c.start(q + 1) - 1))
                self.assertEqual(q - 1, c.latest_bound(c.binds(q) - 1))
                self.assertEqual(q, c.latest_bound(c.binds(q)))

    def test_early_binding_covers_unbound_past(self):
        p = (100, 0, 1)
        claim = [Change((115, 0, 0), "declare", "x")]
        self.assertEqual(({p: "x"}, "x", False), ownership(SMALL, 1, 4, claim, [p]))

    def test_cutoff_reserves_for_next_quarter(self):
        p = (119, 0, 1)
        claim = [Change((116, 0, 0), "declare", "x")]
        self.assertEqual(({}, "x", True), ownership(SMALL, 1, 4, claim, [p]))
        n = (120, 0, 0)
        self.assertEqual({n: "x"}, ownership(SMALL, 2, 4, [], [n], "x", reserved=True)[0])
        # The indexer accepts a cutoff as long as the quarter. It defers every claim.
        early = [Change((101, 0, 0), "declare", "x")]
        self.assertEqual(({}, "x", True), ownership(SMALL, 1, 20, early, [p]))

    def test_release_and_same_epoch_rebinding(self):
        before, after = (104, 0, 1), (104, 0, 3)
        changes = [Change((104, 0, 2), "release", "a"), Change((112, 0, 1), "declare", "b")]
        self.assertEqual(
            {before: "a", after: "b"}, ownership(SMALL, 1, 4, changes, [before, after], "a")[0]
        )

    def test_later_redeclaration_does_not_discount_earlier_valid_binding(self):
        points = [(102, 0, 1), (107, 0, 1), (114, 0, 1)]
        actions = [Change((104, 0, 1), "release", "a"), Change((110, 0, 1), "declare", "a")]
        old = ownership(SMALL, 1, 4, actions, points, "a")[0]
        timely = ownership(SMALL, 1, 4, actions, points, "a", back_cover=False)[0]
        self.assertEqual({points[1]}, set(old) - set(timely))

    def test_removed_seat_gets_no_credit(self):
        before, after = (100, 0, 1), (104, 1, 1)
        changes = [Change((104, 0, 2), "remove", "a"), Change((112, 0, 1), "declare", "b")]
        self.assertEqual({after: "b"}, ownership(SMALL, 1, 4, changes, [before, after], "a")[0])
        # A span that ended before the removal belongs to the excluded quarter too.
        changes = [Change((102, 0, 0), "release", "a"), Change((104, 0, 2), "remove", "a")]
        self.assertEqual(({}, None, False), ownership(SMALL, 1, 4, changes, [before], "a"))

    def test_readmitted_seat_counts_again(self):
        points = [(103, 0, 1), (110, 0, 1)]
        changes = [
            Change((101, 0, 0), "declare", "a"),
            Change((105, 0, 0), "remove", "a"),
            Change((112, 0, 0), "declare", "a"),
        ]
        self.assertEqual(({points[1]: "a"}, "a", False), ownership(SMALL, 1, 4, changes, points))

    def test_inherited_move_over_a_cutoff_claim(self):
        points = [(121, 0, 1), (126, 0, 1)]
        move = [Change((125, 0, 0), "move", "right", True)]
        _, holder, reserved = ownership(SMALL, 1, 4, [Change((117, 0, 0), "declare", "wrong")], [])
        self.assertEqual(
            dict.fromkeys(points, "right"),
            ownership(SMALL, 2, 4, move, points, holder, reserved=reserved)[0],
        )
        # The same move over a claim from an earlier quarter stays prospective.
        self.assertEqual(
            {points[0]: "wrong", points[1]: "right"},
            ownership(SMALL, 2, 4, move, points, holder)[0],
        )

    def test_inherited_move_over_a_reassignment(self):
        # FIP section 3.2 computes the new claim as a registration at the displaced epoch.
        points = [(102, 0, 1), (110, 0, 1), (118, 0, 1)]
        normal = [Change((106, 0, 0), "move", "wrong"), Change((109, 0, 0), "move", "right", True)]
        self.assertEqual(dict.fromkeys(points, "right"), ownership(SMALL, 1, 4, normal, points)[0])
        late = [Change((116, 0, 0), "move", "wrong"), Change((117, 0, 0), "move", "right", True)]
        self.assertEqual(({}, "right", True), ownership(SMALL, 1, 4, late, points))
        self.assertEqual(
            {points[0]: "a", points[1]: "a"}, ownership(SMALL, 1, 4, late, points, "a")[0]
        )

    def test_one_shot_iterables(self):
        p = (110, 0, 1)
        changes = (c for c in [Change((101, 0, 0), "declare", "a")])
        self.assertEqual({p: "a"}, ownership(SMALL, 1, 4, changes, iter([p]))[0])

    def test_random_histories_match_the_fip_table(self):
        rng = random.Random(3118)
        for _ in range(4000):
            cutoff = rng.choice([0, 1, 4, 20])
            spots = [(e, m, 0) for e in range(100, 160) for m in range(2)]
            rng.shuffle(spots)
            size = rng.randrange(1, 9)
            holder, history, events = None, [], sorted(spots[size : size + 12])
            for pos in sorted(spots[:size]):
                kind = rng.choice(["move", "inherit", "remove", "release" if holder else "declare"])
                who = holder if kind == "release" else rng.choice("abcd")
                if kind in ("release", "remove"):
                    holder = None if who == holder else holder
                else:
                    holder = who
                kind, inherit = ("move", True) if kind == "inherit" else (kind, False)
                history.append((pos, kind, who, inherit))
            spans, closing = fip_table(history, cutoff)
            expected = {p: w for p in events for a, b, w in spans if a <= p < b}
            credited, holder, reserved = {}, None, False
            for q in (1, 2, 3):
                part = [Change(*h) for h in history if SMALL.quarter(h[0][0]) == q]
                points = [p for p in events if SMALL.quarter(p[0]) == q]
                found, holder, reserved = ownership(
                    SMALL, q, cutoff, part, points, holder, reserved=reserved
                )
                credited.update(found)
            self.assertEqual((expected, closing), (credited, holder), history)

    def test_inheritance_current_versus_old(self):
        a, b = (101, 0, 1), (110, 1, 0)
        move = Change((109, 1, 0), "move", "new", True)
        bind = Change((104, 0, 0), "declare", "old")
        self.assertEqual({a: "new", b: "new"}, ownership(SMALL, 1, 4, [bind, move], [a, b])[0])
        self.assertEqual({a: "old", b: "new"}, ownership(SMALL, 1, 4, [move], [a, b], "old")[0])

    def test_noninheriting_reassignment(self):
        a, b = (101, 0, 1), (110, 1, 0)
        move = Change((109, 1, 0), "move", "new")
        self.assertEqual({b: "new"}, ownership(SMALL, 1, 4, [move], [a, b])[0])
        self.assertEqual({a: "old", b: "new"}, ownership(SMALL, 1, 4, [move], [a, b], "old")[0])

    def test_conflicting_claim(self):
        with self.assertRaisesRegex(ValueError, "claimed"):
            ownership(SMALL, 1, 4, [Change((103, 2, 1), "declare", "b")], [], "a")

    def test_ambiguous_event_order(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            ownership(SMALL, 1, 4, [Change((103, 2, 1), "release", "a")], [(103, 2, 1)], "a")

    def test_epoch_outside_coverage(self):
        with self.assertRaisesRegex(ValueError, "quarter"):
            ownership(SMALL, 1, 4, [], [(120, 0, 0)], "a")

    def test_registration_queue(self):
        order, queue = seats(
            list(range(101, 164)),
            [
                (4, 201, 99),
                (3, 205, 101),
                (2, 204, 100),
                (1, 103, 101),
                (6, 204, 100),
                (5, 99, 100),
            ],
        )
        self.assertEqual((64, 204, [205]), (len(order), order[-1], queue))
        self.assertEqual([500], seats(range(100, 164), [(1, 500, 100)])[1])
        order, queue = seats(range(100, 162), [(1, 500, 100), (2, 501, 100)], capacity=63)
        self.assertEqual((63, [501]), (len(order), queue))
        edge = [1, 2**64 - 1]
        self.assertEqual((edge, []), seats(edge, [(1, 0, 100), (2, 2**64, 100)]))

    def test_scorer_abstention(self):
        m = {A: D}
        self.assertEqual("hold", verify_submission(m, m, evidence_complete=False))
        self.assertEqual("hold", verify_submission(m, m, disputed=True))
        self.assertEqual("reject", verify_submission(m, {B: D}))
        self.assertEqual("accept", verify_submission(m, m))
        self.assertEqual("carry_forward", verify_submission(None, None))


class ShareMath(unittest.TestCase):
    def test_endpoint_and_latest_bound(self):
        seats1 = {"a": (A, 101)}
        self.assertEqual("not_bound", filing(MAIN, 1, 6762053, {"a": 2}, seats1)[0])
        self.assertEqual(("set_shares", {A: D}), filing(MAIN, 1, 6762054, {"a": 2}, seats1))
        self.assertEqual("stale_or_submitted", filing(MAIN, 1, MAIN.binds(2), {"a": 2}, seats1)[0])
        self.assertEqual(
            "stale_or_submitted", filing(MAIN, 1, 6762054, {"a": 2}, seats1, submitted=1)[0]
        )

    def test_lag_window_removal(self):
        post = {"removed": 8000 * D, "a": 5 * D}
        self.assertEqual(
            ("set_shares", {B: D}), filing(MAIN, 1, MAIN.binds(1), post, {"a": (B, 105)})
        )
        self.assertEqual(("carry_forward", None), filing(MAIN, 1, MAIN.binds(1), post, {}))

    def test_incomplete_is_not_zero(self):
        self.assertEqual(("hold", None), filing(MAIN, 2, MAIN.binds(2), {}, {}, complete=False))
        self.assertEqual(("carry_forward", None), filing(MAIN, 2, MAIN.binds(2), {}, {}))
        self.assertIsNone(encode_shares(None))

    def test_seat_without_a_posting_gets_nothing(self):
        registry, bound = {"a": (A, 101), "b": (B, 102)}, MAIN.binds(1)
        self.assertEqual(("set_shares", {A: D}), filing(MAIN, 1, bound, {"a": 7}, registry))
        self.assertEqual(("carry_forward", None), filing(MAIN, 1, bound, {}, registry))

    def test_full_roster_at_the_volume_ceiling(self):
        registry = {w: (w, i + 200) for i, w in enumerate(WALLETS[:64])}
        bound = dict.fromkeys(registry, 10**30)
        decision, m = filing(MAIN, 1, MAIN.binds(1), bound, registry)
        self.assertEqual(("set_shares", dict.fromkeys(registry, D // 64)), (decision, m))
        self.assertEqual("8202984082", encode_shares(m).hex()[:10])

    def test_registry_tie_order(self):
        self.assertEqual(
            {"z": 333333333333333334, "a": 333333333333333333, "b": 333333333333333333},
            shares([("z", 1), ("a", 1), ("b", 1)]),
        )

    def test_zero_after_floor_compacted(self):
        self.assertEqual({A: D}, shares([(A, 10**30), (B, 1)]))

    def test_fraction_reference_for_1024_rosters(self):
        rng = random.Random(118)
        for k in range(1024):
            rows = [(i, rng.randrange(10**28)) for i in range(1 + k % 64)]
            total = sum(v for _, v in rows)
            q = [Fraction(D * v, total) for _, v in rows]
            left = D - sum(int(x) for x in q)
            ranked = sorted(range(len(q)), key=lambda i: (-(q[i] % 1), i))
            answer = {i: int(v) + (i in ranked[:left]) for i, v in enumerate(q)}
            wanted = {w: n for w, n in answer.items() if n}
            self.assertEqual(wanted, shares(rows))
            self.assertEqual(D, sum(wanted.values()))
            self.assertEqual(wanted, shares((i, 17 * v) for i, v in rows))

    def test_reject_duplicate_and_over_capacity(self):
        self.assertEqual(64, len(shares([(i, 1) for i in range(64)])))
        for rows in ([(i, 1) for i in range(65)], [(A, 2), (A, 3)]):
            with self.assertRaises(ValueError):
                shares(rows)

    def test_alias_and_zero_actor_refused(self):
        for registry in (
            {"a": (A, 104), "b": (B, 104)},
            {"a": (B, 0)},
            {"a": (B, 99)},
            {"a": (B, 2**64)},
            {"a": (BURN, 99)},
        ):
            with self.assertRaises(ValueError):
                filing(MAIN, 1, MAIN.binds(1), {"a": 1}, registry)

    def test_no_float_or_negative_accounting(self):
        for bad in [False, 1.0, -1, "5"]:
            with self.assertRaises(ValueError):
                shares([(A, bad)])
        for bad in ["01", "-1", "1.5", "", True, 1, "２"]:
            with self.assertRaises(ValueError):
                digits(bad)
        with self.assertRaises(ValueError):
            convert_period([1], 1, 0)

    def test_fip_gate_ladder(self):
        # FIP-0118 section 3.1.1, prices in millionths of a dollar.
        targets = [
            3500000000,
            9450000000,
            25515000000,
            68890500000,
            186004350000,
            502211745000,
            1355971711500,
            3661123621050,
        ]
        for i, t in enumerate(targets):
            self.assertEqual(i, service_step(2 + i, i, t * 10**12 - 1))
            self.assertEqual(i + 1, service_step(2 + i, i, t * 10**12))
        self.assertEqual(0, service_step(1, 0, 10000000 * D))
        self.assertEqual(8, service_step(10, 8, 10000000 * D))

    def test_cbor_delegated_wallet(self):
        expected = "8202818256040a" + "11" * 20 + "1b0de0b6b3a7640000"
        self.assertEqual(expected, encode_shares({A: D}).hex())

    def test_cbor_masked_id_and_burn(self):
        actor = "0xff" + "00" * 11 + format(128, "016x")
        self.assertEqual("82028182430080011b0de0b6b3a7640000", encode_shares({actor: D}).hex())
        self.assertEqual("820281824200631b0de0b6b3a7640000", encode_shares({BURN: D}).hex())

    def test_cbor_integer_and_actor_id_widths(self):
        # Shortest heads from RFC 8949, appendix A, and the longest actor ID.
        for share, head in (
            (23, "17"),
            (24, "1818"),
            (255, "18ff"),
            (256, "190100"),
            (65535, "19ffff"),
            (65536, "1a00010000"),
            (2**32 - 1, "1affffffff"),
            (2**32, "1b0000000100000000"),
        ):
            wire = encode_shares({A: share, B: D - share}).hex()
            self.assertTrue(wire.startswith("8202828256040a" + "11" * 20 + head + "8256"), share)
        for actor, payload in ((127, "42007f"), (2**64 - 1, "4b00" + "ff" * 9 + "01")):
            wallet = "0xff" + "00" * 11 + format(actor, "016x")
            self.assertEqual(
                "82028182" + payload + "1b0de0b6b3a7640000", encode_shares({wallet: D}).hex()
            )

    def test_invalid_wire_input(self):
        for value in [{}, {A: D - 1}, {A: D, B: 0}, {A: D + 1, B: -1}]:
            with self.assertRaises(ValueError):
                encode_shares(value)


class Refusals(unittest.TestCase):
    """Every guard names its reason. A missing guard would pass or raise something else."""

    def refuse(self, cases):
        for i, (reason, call) in enumerate(cases):
            with self.subTest(i=i, reason=reason), self.assertRaisesRegex(EvidenceError, reason):
                call()

    def test_values_and_calendar(self):
        self.refuse(
            [
                ("address width", lambda: encode_shares({"0x11": D})),
                ("address width", lambda: encode_shares({"11" * 21: D})),
                ("address width", lambda: encode_shares({7: D})),
                ("lowercase hex", lambda: encode_shares({"0xA" + "1" * 39: D})),
                ("decimal string", lambda: digits("\u00b2")),
                ("start at 1", lambda: SMALL.start(0)),
                ("pre-activation", lambda: SMALL.quarter(99)),
                ("invalid auction", lambda: convert_period([1], 0, 1)),
                ("bad gate", lambda: service_step(0, 0, 0)),
                ("bad gate", lambda: service_step(2, 9, 0)),
                ("bootstrap", lambda: service_step(1, 1, 0)),
            ]
        )

    def test_binding_events(self):
        def one(kind, who="a", at=(101, 0, 0), opening=None, cutoff=4, events=()):
            return lambda: ownership(SMALL, 1, cutoff, [Change(at, kind, who)], events, opening)

        self.refuse(
            [
                ("bad cutoff", one("declare", cutoff=21)),
                ("outside quarter", one("declare", events=[(101, 0)])),
                ("outside quarter", one("declare", events=[(101, 0, True)])),
                ("outside quarter", one("declare", events=[(101, 0, -2)])),
                ("outside quarter", one("declare", at=(120, 0, 0))),
                ("missing seat", one("declare", who="")),
                ("invalid binding event", one("swap")),
                ("wrong releasing holder", one("release", opening="b")),
            ]
        )

    def test_maps(self):
        def install(registry, bound=None):
            return lambda: filing(MAIN, 1, MAIN.binds(1), bound or {"a": 1}, registry)

        masked = "0xff" + "00" * 11
        full = {w: (w, i + 200) for i, w in enumerate(WALLETS)}
        ones = dict.fromkeys(WALLETS[:64], 1)
        self.refuse(
            [
                ("duplicate seats", lambda: shares([(A, 1), (A, 0)])),
                ("64 recipients", lambda: shares((w, 1) for w in WALLETS)),
                ("seat limit", lambda: prospective((w, 0, 0) for w in WALLETS)),
                ("seat limit", lambda: prospective([(BURN, 1, 0)])),
                ("bad transition", lambda: interpolate({A: D}, {A: D}, [A], 5)),
                ("invalid map", lambda: interpolate({A: D}, {B: D}, [A], 1)),
                ("invalid map", lambda: interpolate({A: D - 1}, {A: D}, [A], 1)),
                ("invalid map", lambda: interpolate({A: D, B: 0}, {A: D}, [A, B], 1)),
                ("seat limit", install(full)),
                ("invalid payout wallet", install({"a": (ZERO, 101)})),
                ("invalid payout wallet", install({"a": (A, 101), "b": (A, 102)})),
                ("masked ID", install({"a": (masked + format(128, "016x"), 129)})),
                ("SRA ceiling", install({"a": (A, 101)}, {"a": 10**30 + 1})),
                ("invalid wire shares", lambda: encode_shares({**ones, A: D - 64})),
                ("missing recipient", lambda: encode_shares({ZERO: D})),
                ("zero actor", lambda: encode_shares({masked + "00" * 8: D})),
            ]
        )

    def test_study_inputs(self):
        self.refuse(
            [
                ("invalid roster", lambda: seats([1, 1], [])),
                ("invalid roster", lambda: seats(range(100, 165), [])),
                ("bad incumbent", lambda: seats([99], [])),
                ("bad incumbent", lambda: seats([0], [])),
                ("bad incumbent", lambda: seats([2**64], [])),
                ("application order", lambda: seats([], [(1, 5, 100), (1, 6, 100)])),
                ("scenario", lambda: compare([], [A], "other", D)),
                ("scenario", lambda: compare([], [A], "volume", 0)),
                ("scenario", lambda: compare([], [A], "volume", D, 10001)),
                ("invalid seat order", lambda: compare([], [A, A], "volume", D)),
                ("invalid seat order", lambda: compare([], WALLETS, "volume", D)),
                ("invalid seat order", lambda: compare([], [BURN], "volume", D)),
                ("ineligible wallet", lambda: Flow(BURN, "p", "o", 1, 0, 0)),
                ("fee above gross", lambda: Flow(A, "p", "o", 1, 2, 0)),
                ("late volume above gross", lambda: Flow(A, "p", "o", 1, 0, 0, 2)),
            ]
        )


class Comparison(unittest.TestCase):
    def test_uniform_fee_matches_gross(self):
        rng = random.Random(1505)
        for _ in range(250):
            x, y = rng.randrange(1, 10**9), rng.randrange(1, 10**9)
            f = [Flow(A, "p", "op", x * 200, x, 0), Flow(B, "q", "op", y * 200, y, 0)]
            self.assertEqual(compare(f, [A, B], "volume", D), compare(f, [A, B], "fees", D))

    def test_reference_ceiling_and_rounding(self):
        rng = random.Random(20261228)
        for _ in range(500):
            x, y = rng.randrange(1, 10**24), rng.randrange(1, 10**24)
            f = [Flow(A, "p", "op", x, x // 200, 0), Flow(B, "q", "op", y, y // 100, 0)]
            pool = rng.randrange(1, 10**24)
            recovery = rng.randrange(0, 10001)
            m = compare(f, [A, B], "fee_ceiling", pool, recovery)
            self.assertEqual(D, sum(m.values()))
            for row in f:
                self.assertLessEqual(
                    pool * m.get(row.wallet, 0) * 10000, row.fee * (10000 - recovery) * D
                )

    def test_ceiling_that_does_not_bind_leaves_no_burn_row(self):
        f = [Flow(A, "p", "op", 3, 1, 0), Flow(B, "q", "op", 1, 1, 0, 1)]
        self.assertEqual({A: 3 * D // 4, B: D // 4}, compare(f, [A, B], "fee_ceiling", 1))
        wallets = WALLETS[:63]
        f = [Flow(w, w, "o", D, 1, 0) for w in wallets]
        self.assertEqual(64, len(compare(f, wallets, "fee_ceiling", D)))

    def test_zero_quarter_gives_no_map_under_any_rule(self):
        for rule in RULES:
            self.assertIsNone(compare([], [A, B], rule, D), rule)

    def test_no_fee_recovery_means_no_redistribution(self):
        f = [Flow(A, "p", "op", D, 0, 0), Flow(B, "q", "oo", D, D // 100, 0)]
        self.assertEqual({B: D // 100, BURN: 99 * D // 100}, compare(f, [A, B], "fee_ceiling", D))
        self.assertEqual({BURN: D}, compare(f, [A, B], "fee_ceiling", D, 10000))

    def test_prospective_transition(self):
        maps = demonstration()["transition"]
        self.assertEqual(D // 10, maps[0][B])
        self.assertEqual(D // 100, maps[4][B])
        for i, m in enumerate(maps):
            self.assertEqual(i * 225 * D // 1000, m.get(BURN, 0))
            self.assertEqual(D, sum(m.values()))
        self.assertEqual(maps[0], interpolate(maps[0], None, [A, B], 2))

    def test_burn_capacity_hold(self):
        wallets = WALLETS[:64]
        f = [Flow(w, w, "o", D, 1, 0) for w in wallets]
        with self.assertRaisesRegex(ValueError, "displace"):
            compare(f, wallets, "fee_ceiling", D)

    def test_duplicate_pair_or_inactive_seat(self):
        f = [Flow(A, "p", "op", 1, 1, 0), Flow(B, "p", "op", 1, 1, 0)]
        with self.assertRaisesRegex(ValueError, "aggregate"):
            compare(f, [A, B], "volume", D)
        with self.assertRaisesRegex(ValueError, "inactive"):
            compare(f[:1], [B], "volume", D)

    def test_actual_pool_can_exceed_assumption(self):
        rows = list(scenarios())
        self.assertEqual(1134, len(rows))
        self.assertEqual({1}, {row["gate_step"] for row in rows})
        out = [
            r
            for r in rows
            if r["case"] == "new"
            and r["reference_usd"] == 500
            and r["fee_recovery_bps"] == 0
            and r["rule"] == "fee_ceiling"
        ]
        self.assertEqual([-25 * D // 10, 0, 5 * D], [x["margin_b_atto_usd"] for x in out])

    def test_continuity_excludes_an_honest_newcomer(self):
        m = demonstration()["maps"]
        self.assertEqual(D // 10, m["volume"][B])
        self.assertNotIn(B, m["continuity"])
        self.assertEqual(D // 100, m["fee_ceiling"][B])

    def test_prospective_preserves_denominator(self):
        self.assertEqual(
            {A: 7 * D // 10, B: 2 * D // 10, BURN: D // 10}, prospective([(A, 7, 0), (B, 3, 1)])
        )
        self.assertEqual({BURN: D}, prospective([(A, 1, 1)]))
        with self.assertRaisesRegex(ValueError, "late"):
            prospective([(A, 1, 2)])

    def test_prospective_capacity_and_duplicates(self):
        wallets = WALLETS[:64]
        full = [(w, 100, 10 if i == 0 else 0) for i, w in enumerate(wallets)]
        with self.assertRaisesRegex(ValueError, "64 recipients"):
            prospective(full)
        with_zero = full[:-1] + [(wallets[-1], 0, 0)]
        result = prospective(with_zero)
        self.assertEqual(64, len(result))
        self.assertIn(BURN, result)
        self.assertEqual(D, sum(result.values()))
        with self.assertRaisesRegex(ValueError, "seat limit"):
            prospective([(A, 5, 5), (A, 5, 0)])

    def test_idle_or_capped_seat_leaves_the_burn_row_free(self):
        wallets = WALLETS[:64]
        old = shares((w, 1) for w in wallets[:63])
        new = prospective((w, 100, int(w == wallets[0])) for w in wallets[:63])
        for step in range(5):
            m = interpolate(old, new, wallets + [BURN], step)
            self.assertEqual((63 + (step > 0), D), (len(m), sum(m.values())))
        # Every seat is active, but the ceiling removes the three that paid no fee.
        flows = [
            Flow(w, w, "o", 1000 * D, 5 * D * (i > 2), 0, D * (i == 9))
            for i, w in enumerate(wallets)
        ]
        m = compare(flows, wallets, "combined", 10**6 * D)
        self.assertEqual((62, D), (len(m), sum(m.values())))
        with self.assertRaisesRegex(ValueError, "64 recipients"):
            compare(flows, wallets, "prospective", D)

    def test_delayed_binding_case_is_distinct(self):
        rows = {
            r["rule"]: r
            for r in scenarios()
            if r["case"] == "late_binding"
            and r["reference_usd"] == 50
            and r["realized_pct"] == 100
            and r["fee_recovery_bps"] == 0
        }
        self.assertEqual(D // 20, rows["combined"]["share_b"])
        self.assertEqual(D // 20, rows["prospective"]["burn_share"])
        self.assertEqual(D // 10, rows["volume"]["share_b"])
        self.assertEqual(0, rows["continuity"]["share_b"])

    def test_combined_never_redistributes_exclusions(self):
        rng = random.Random(314159)
        for _ in range(500):
            x, y = rng.randrange(1, 10**22), rng.randrange(1, 10**22)
            f = [
                Flow(A, "p", "op", x, x // 200, 0, rng.randrange(x)),
                Flow(B, "q", "op", y, y // 100, 0, rng.randrange(y)),
            ]
            pool = rng.randrange(1, 10**22)
            old = compare(f, [A, B], "prospective", pool)
            m = compare(f, [A, B], "combined", pool)
            self.assertEqual(D, sum(m.values()))
            for row in f:
                self.assertLessEqual(m.get(row.wallet, 0), old.get(row.wallet, 0))
                self.assertLessEqual(pool * m.get(row.wallet, 0), row.fee * D)
