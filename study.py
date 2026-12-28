"""Synthetic economic comparison. Values in integer atto-USD unless labeled otherwise."""

from dataclasses import dataclass
from itertools import product

from protocol import (
    BURN,
    ZERO,
    D,
    address,
    apportion,
    check,
    encode_shares,
    interpolate,
    late_to_burn,
    natural,
    service_step,
    shares,
)

A = "0x" + "11" * 20
B = "0x" + "22" * 20
RULES = ("volume", "fees", "continuity", "prospective", "fee_ceiling", "combined")


@dataclass(frozen=True)
class Flow:
    wallet: str
    payer: str
    operator: str
    volume: int
    fee: int
    prior: int  # prior quarter volume for this same seat and pair

    late: int = 0

    def __post_init__(self):
        check(address(self.wallet) not in (BURN, ZERO), "ineligible wallet")
        check(natural(self.fee) <= natural(self.volume), "fee above gross")
        natural(self.prior)
        check(natural(self.late) <= self.volume, "late volume above gross")


def seats(incumbents, requests, bond_fil=100, capacity=64):
    """Illustrative FIFO. A request is (execution ordinal, resolved actor ID, FIL locked).

    A split that can burn needs one of the 64 rows, so it admits up to capacity=63.
    """
    occupied = list(incumbents)
    check(len(set(occupied)) == len(occupied) <= 64, "invalid roster")
    check(all(0 < natural(a) < 2**64 and a != 99 for a in occupied), "bad incumbent")
    natural(bond_fil)
    waiting, seen = [], set(occupied)
    check(len({n for n, _, _ in requests}) == len(requests), "ambiguous application order")
    for n, actor, bond in sorted(requests):
        natural(n)
        if not (
            0 < natural(actor) < 2**64
            and actor != 99
            and actor not in seen
            and natural(bond) >= bond_fil
        ):
            continue
        seen.add(actor)
        (occupied if len(occupied) < capacity else waiting).append(actor)
    return occupied, waiting


def verify_submission(expected, proposed, *, evidence_complete=True, disputed=False):
    """A decision table for an independent replay. No proof of data availability."""
    if not evidence_complete or disputed:
        return "hold"
    if expected != proposed:
        return "reject"
    return "accept" if expected else "carry_forward"


def compare(flows, order, rule, pool, recovery_bps=0):
    """Each flow is already aggregated over a single bound pair and seat.

    A recovery haircut is a scenario assumption. No inference about beneficiaries.
    """
    check(rule in RULES and natural(pool) > 0 and natural(recovery_bps) <= 10000, "scenario")
    check(len(order) == len(set(order)) <= 64 and BURN not in order, "invalid seat order")
    check(len({(x.payer, x.operator) for x in flows}) == len(flows), "aggregate each pair once")
    volume, fees, recurring, late = (dict.fromkeys(order, 0) for _ in range(4))
    for x in flows:
        check(x.wallet in order, "inactive seat")
        volume[x.wallet] += x.volume
        fees[x.wallet] += x.fee
        recurring[x.wallet] += min(x.volume, x.prior)
        late[x.wallet] += x.late
    weights = {
        "volume": volume.items(),
        "fees": fees.items(),
        "continuity": recurring.items(),
        "prospective": late_to_burn((w, volume[w], late[w]) for w in order),
    }
    if rule in weights:
        return shares(weights[rule])
    # The ceiling may still free the row that burn needs. The final check decides.
    baseline = apportion(weights["volume" if rule == "fee_ceiling" else "prospective"])
    if baseline is None:
        return None
    result = {}
    for wallet, gross_share in baseline.items():
        if wallet == BURN:
            continue
        cap = (fees[wallet] * (10000 - recovery_bps) * D) // (10000 * pool)
        if cap:
            result[wallet] = min(gross_share, cap)
    if sum(result.values()) < D:
        result[BURN] = D - sum(result.values())
    check(len(result) <= 64, "burn would displace an incumbent, hold transition")
    return result


def scenarios():
    # A single incumbent and a second service. Only the observable history varies.
    # The second service may be independent or share control. The rule sees no label.
    for name, current, prior, bps in (
        ("new", 1000, 0, 50),
        ("repeat", 1000, 1000, 50),
        ("late_binding", 1000, 0, 50),
        ("growth", 2000, 500, 50),
        ("waiver", 1000, 1000, 0),
        ("small", 100, 100, 50),
        ("single_business", 15000, 15000, 50),
    ):
        flows = [
            Flow(A, "p1", "o1", 9000 * D, 45 * D, 9000 * D),
            Flow(
                B,
                "p2",
                "o2",
                current * D,
                current * D * bps // 10000,
                prior * D,
                500 * D if name == "late_binding" else 0,
            ),
        ]
        for pool, realized_pct, recovery in product(
            (50, 500, 5000), (50, 100, 200), (0, 5000, 10000)
        ):
            actual = pool * D * realized_pct // 100
            cost = flows[1].fee * (10000 - recovery) // 10000
            for rule in RULES:
                m = compare(flows, [A, B], rule, pool * D, recovery)
                payout = actual * m.get(B, 0) // D
                yield {
                    "case": name,
                    "reference_usd": pool,
                    "realized_pct": realized_pct,
                    "fee_recovery_bps": recovery,
                    "rule": rule,
                    "share_b": m.get(B, 0),
                    "burn_share": m.get(BURN, 0),
                    "payout_b_atto_usd": payout,
                    "modeled_cost_b_atto_usd": cost,
                    "margin_b_atto_usd": payout - cost,
                    "recipient_sum_squares_d2": sum(n * n for w, n in m.items() if w != BURN),
                    "gate_step": service_step(2, 0, sum(x.volume for x in flows)),
                }


def demonstration():
    flows = [
        Flow(A, "p1", "o1", 9000 * D, 45 * D, 9000 * D),
        Flow(B, "p2", "o2", 1000 * D, 5 * D, 0),
    ]
    maps = {r: compare(flows, [A, B], r, 500 * D) for r in RULES}
    transition = [
        interpolate(maps["volume"], maps["fee_ceiling"], [A, B, BURN], s) for s in range(5)
    ]
    return {
        "synthetic": True,
        "reference_pool_usd": 500,
        "service_id": 2,
        "method": 2414422607,
        "volume_atto_usd": 10000 * D,
        "gate_step": service_step(2, 0, 10000 * D),
        "maps": maps,
        "transition": transition,
        "cbor_params_hex": [encode_shares(m).hex() for m in transition],
    }
