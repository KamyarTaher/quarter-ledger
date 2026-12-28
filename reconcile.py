"""Join public FPV pages to chain events and reconcile measured, posted and bound amounts."""

from collections import Counter, defaultdict

from chain import PAY, SRA, bindings, check_lists, check_print, decode_chain, uint
from protocol import NETWORKS, ZERO, check, convert_period, digits, natural, prospective

# Inclusive capture boundaries. The mainnet quarter was still open.
CASES = {"main": (314, 6470280, 6670215, (1,)), "cal": (314159, 4195534, 4224333, (31, 37, 40))}
# The fields that name a print. The two endpoints derive the start of its period differently.
PRINT = (
    "auctionTransactionHash",
    "endEpoch",
    "endTxPosition",
    "endCallIndex",
    "lotAttoUsd",
    "claimAttoFil",
)


def quarter_pages(data, prefix):
    page_prefix = prefix + "page"
    keys = sorted(
        (k for k in data if k.startswith(page_prefix)),
        key=lambda k: digits(k[len(page_prefix) :]),
    )
    return [data[k] for k in keys]


def page_rows(pages):
    check(bool(pages), "no pages")
    total = digits(pages[0]["pagination"]["totalCount"])
    check(len(pages) == max(1, (total + 99) // 100), "missing page")
    for i, page in enumerate(pages):
        info = page["pagination"]
        check(
            natural(info["page"]) == i + 1
            and digits(info["pagesCount"]) == len(pages)
            and digits(info["totalCount"]) == total
            and len(page["data"]) == min(100, total - 100 * i),
            "inconsistent pagination",
        )
        yield from page["data"]


def validate_row(r, cal, p, owner, rpc, params, admissions):
    check(
        r["filecoinPayContractWhitelisted"] is True and r["tokenWhitelisted"] is True,
        "excluded payment in counted page",
    )
    check(
        r["filecoinPayContract"] == rpc["payAddress"]
        and rpc["payAddress"] in params["admittedFilecoinPayContractAddresses"],
        "unadmitted contract",
    )
    check(
        (r["payer"], r["payee"], r["operator"], r["tokenAddress"])
        == (p.rail.payer, p.rail.payee, p.rail.operator, p.rail.token),
        "wrong rail metadata",
    )
    check(digits(r["epoch"]) == p.at[0] and digits(r["railId"]) == p.rail_id, "wrong epoch or rail")
    check(r["serviceOrchestrator"] == owner, "indexer and registry disagree")
    q = cal.quarter(p.at[0])
    # Back-cover reaches the start of the quarter, even for a seat admitted later in it.
    check(
        any(
            digits(s["admissionEpoch"]) < cal.start(q + 1)
            and (s["removalEpoch"] is None or digits(s["removalEpoch"]) >= cal.start(q + 1))
            for a in admissions
            if a["id"] == owner
            for s in a["admissionPeriods"]
        ),
        "outside captured admission period",
    )
    # Preserve the spelling in the public schema.
    check(
        tuple(
            digits(r[k + "BaseUnits"])
            for k in ("totalAmount", "netPayeeAmount", "operatorComission", "networkFee")
        )
        == (p.gross, p.net, p.commission, p.fee),
        "base-unit mismatch",
    )
    record = r["quarter"]
    check(
        natural(record["q"]) == q
        and digits(record["startEpoch"]) == cal.start(q)
        and digits(record["endEpoch"]) == cal.start(q + 1) - 1,
        "settlement quarter mismatch",
    )
    token = p.rail.token
    if token == ZERO:
        decimals = 18
        check(r["pricingPeriod"] is not None, "unpriced native payment")
    else:
        check(
            token in params["admittedStablecoins"]
            and token in rpc["decimals"]
            and r["pricingPeriod"] is None,
            "unadmitted or repriced stablecoin",
        )
        decimals = uint(rpc["decimals"][token], 32)
    check(natural(r["tokenDecimals"]) == decimals <= 18, "decimal mismatch")
    return 10 ** (18 - decimals)


def index_prints(periods):
    """Prints by epoch, transaction and call. One position cannot name two of them."""
    prints = {
        (digits(p["endEpoch"]), natural(p["endTxPosition"]), natural(p["endCallIndex"])): p
        for p in periods
    }
    check(len(prints) == len(periods), "ambiguous prints")
    return prints


def first_print(p, prints):
    """First listed print after a payment, None if it still waits. Refuse same-message ties."""
    first = min((at for at in prints if at[:2] >= p.at[:2]), default=None)
    check(first is None or first[:2] != p.at[:2], "same-message order requires trace")
    return prints.get(first)


def uncounted_reason(p, owner, contract, params, prints):
    """Why a payment belongs to no counted page, None if it should be on one."""
    if owner is None:
        return "pair unbound"
    if p.rail.token == ZERO:
        return None if first_print(p, prints) else "no later print"
    if contract not in params["admittedFilecoinPayContractAddresses"]:
        return "contract not admitted"
    return None if p.rail.token in params["admittedStablecoins"] else "token not admitted"


def posting_state(cal, q, indexed, postings, amounts):
    """Compare to final posting rows from the API. Never infer postings from activity."""
    check(natural(postings["quarterNumber"]) == q, "posting quarter mismatch")
    bound = {}
    for item in postings["postings"]:
        seat = item["serviceOrchestrator"]
        check(seat not in bound, "duplicate final posting")
        epoch = digits(item["postingEpoch"])
        post_start = cal.start(q + 1)
        verify_start = post_start + cal.posting
        check(type(item["correction"]) is bool, "expected correction flag")
        lo, hi = (verify_start, cal.binds(q)) if item["correction"] else (post_start, verify_start)
        check(lo <= epoch < hi and epoch <= indexed, "posting outside window")
        bound[seat] = digits(item["volumeAttoUsd"])
    check(sum(bound.values()) == digits(postings["aggregatedVolumeAttoUsd"]), "posting aggregate")
    if indexed < cal.binds(q):
        return "not_bound"
    if not sum(bound.values()):
        return "zero_posted_carry_forward"
    measured = {k: v for k, v in amounts.items() if v}
    posted = {k: v for k, v in bound.items() if v}
    if measured != posted:
        return "review_difference"
    return "matched_for_historical_comparison"


def _check_coverage(status, net, last, registry_end):
    check(status["chainId"] == net and digits(status["indexedUpTo"]) >= last, "network or coverage")
    for kind, emitter, needed in (("FilecoinPayV1", PAY[net], last), ("SRA", SRA, registry_end)):
        check(
            any(
                c["type"] == kind and c["address"] == emitter and digits(c["indexedUpTo"]) >= needed
                for c in status["contracts"]
            ),
            f"{kind} coverage",
        )


def _journal_row(net, q, from_q, event, p, seat, is_retro, r, scale):
    # Price FIL once per period. No per-payment USD value is invented.
    return {
        "chain": net,
        "measurement_quarter": q,
        "settlement_quarter": from_q,
        "epoch": p.at[0],
        "transaction_hash": event[0],
        "log_index": event[1],
        "rail": p.rail_id,
        "event": p.kind,
        "payer": p.rail.payer,
        "operator": p.rail.operator,
        "orchestrator": seat,
        "later_declaration": int(is_retro),
        "token": p.rail.token,
        "decimals": r["tokenDecimals"],
        "gross_base_units": p.gross,
        "net_base_units": p.net,
        "commission_base_units": p.commission,
        "fee_base_units": p.fee,
        "stable_atto_usd": p.gross * scale if p.rail.token != ZERO else "",
        "pricing_transaction": ""
        if p.rail.token != ZERO
        else r["pricingPeriod"]["auctionTransactionHash"],
    }


def _price_fil(rpc, params, periods, groups):
    """Return atto-USD per seat and the indexer's own total. Consume the matched groups."""
    by_seat, indexed = Counter(), 0
    for pr in periods:
        amounts = groups.pop((pr["auctionTransactionHash"], natural(pr["endCallIndex"])), {})
        if amounts:
            check_print(rpc, pr, params)
        lot, claim = digits(pr["lotAttoUsd"]), digits(pr["claimAttoFil"])
        for seat, values in amounts.items():
            by_seat[seat] += convert_period(values, lot, claim)
        # FPV rounds down per seat. The indexer's subtotal rounds down once for all seats.
        native = sum(map(sum, amounts.values()))
        subtotal = convert_period([native], lot, claim)
        check(
            native == digits(pr["volumeAttoFil"]) and subtotal == digits(pr["volumeAttoUsd"]),
            "pricing-period subtotal",
        )
        indexed += subtotal
    check(not groups, "unmatched pricing period")
    return by_seat, indexed


def _stable_by(rows, field):
    totals = Counter()
    for row in rows:
        totals[row[field]] += row["stable_atto_usd"]
    return totals


def _summary(rows, fil):
    """Derive every count and total from the journal rows and the priced FIL."""
    stable = [x for x in rows if x["token"] != ZERO]
    by_owner = _stable_by(stable, "orchestrator")
    late = _stable_by((x for x in stable if x["later_declaration"]), "orchestrator")
    stable_total, fil_total = sum(by_owner.values()), sum(fil.values())
    by_owner.update(fil)
    return {
        "settlement_quarters": sorted({x["settlement_quarter"] for x in rows}),
        "rails": sorted({x["rail"] for x in rows}),
        "pairs": len({(x["payer"], x["operator"]) for x in rows}),
        "payers": len({x["payer"] for x in rows}),
        "events": len(rows),
        "kinds": dict(Counter(x["event"] for x in rows)),
        "zero_gross": sum(x["gross_base_units"] == 0 for x in rows),
        "stable_atto_usd": stable_total,
        "stable_fee_atto_usd": sum(
            x["fee_base_units"] * 10 ** (18 - x["decimals"]) for x in stable
        ),
        "fil_atto_usd": fil_total,
        "measured_atto_usd": stable_total + fil_total,
        "top_stable_payer_atto_usd": max(_stable_by(stable, "payer").values(), default=0),
        "back_covered_events": sum(x["later_declaration"] for x in rows),
        "back_covered_stable_atto_usd": sum(late.values()),
        "by_orchestrator_atto_usd": dict(by_owner),
        # The capture has no on-chain seat order, so ties follow the address here.
        "hypothetical_stable_only_split": None
        if fil_total
        else prospective((w, by_owner[w], late[w]) for w in sorted(by_owner)),
    }


def reconcile(data, tag, journal=None):
    net, first, last, quarters = CASES[tag]
    cal = NETWORKS[net]
    rpc, admissions, status = (data[tag + "-" + name] for name in ("rpc", "admission", "status"))
    indexed = digits(status["indexedUpTo"])
    # A bound result needs every registry log up to the end of the verification window.
    bound = cal.binds(quarters[-1])
    registry_end = bound - 1 if indexed >= bound else last
    _check_coverage(status, net, last, registry_end)
    params = {q: data[f"{tag}-q{q}-parameters"] for q in quarters}
    payments, registry = decode_chain(rpc, net, first, last, registry_end)
    check_lists(cal, registry, params)
    owners, retro = bindings(
        net,
        rpc,
        registry,
        payments,
        {q: digits(p["registrationCutoff"]) for q, p in params.items()},
        admissions,
    )
    prints = index_prints(
        [t for q in quarters for t in data[f"{tag}-q{q}-volume"]["pricingPeriods"]]
    )
    seen, output = set(), []
    for q in quarters:
        prefix = f"{tag}-q{q}-"
        v = data[prefix + "volume"]
        meta = v["quarter"]
        check(
            natural(meta["q"]) == q
            and digits(meta["startEpoch"]) == cal.start(q)
            and digits(meta["endEpoch"]) == cal.start(q + 1) - 1
            and meta["completed"] is (indexed >= cal.start(q + 1)),
            "volume calendar",
        )
        rows, fil_groups = [], defaultdict(lambda: defaultdict(list))
        for r in page_rows(quarter_pages(data, prefix)):
            event = r["transactionHash"], natural(r["logIndex"])
            check(
                event in payments and event not in seen, "missing chain event or duplicate payment"
            )
            seen.add(event)
            p, seat = payments[event], owners[event]
            from_q = cal.quarter(p.at[0])
            check(p.rail.token == ZERO or q == from_q, "stablecoin outside measured quarter")
            # The lists of the measured quarter apply, also to FIL settled in an earlier one.
            scale = validate_row(r, cal, p, seat, rpc, params[q], admissions)
            if p.rail.token == ZERO:
                period = first_print(p, prints)
                check(
                    period is not None and all(period[k] == r["pricingPeriod"][k] for k in PRINT),
                    "print disagrees with volume history",
                )
                check(q == cal.quarter(digits(period["endEpoch"])), "wrong pricing quarter")
                check(
                    from_q >= q - 1 or params[q]["previousQuarterPricePeriodsCount"] == 0,
                    "earlier print in the previous quarter",
                )
                pr_key = period["auctionTransactionHash"], natural(period["endCallIndex"])
                fil_groups[pr_key][seat].append(p.gross)
            rows.append(_journal_row(net, q, from_q, event, p, seat, event in retro, r, scale))
        if journal is not None:
            journal.extend(rows)
        fil, indexed_fil = _price_fil(rpc, params[q], v["pricingPeriods"], fil_groups)
        summary = _summary(rows, fil)
        stable = summary["stable_atto_usd"]
        check(
            stable == digits(v["stablecoinVolumeAttoUsd"])
            and indexed_fil == digits(v["filVolumeAttoUsd"])
            and stable + indexed_fil == digits(v["volumeAttoUsd"]),
            "FPV total mismatch",
        )
        posted = data[prefix + "postings"]
        decision = posting_state(cal, q, indexed, posted, summary["by_orchestrator_atto_usd"])
        check(not posted["postings"], "posting needs corresponding SRA log")
        output.append(
            {
                "chain": net,
                "quarter": q,
                "completed": meta["completed"],
                **summary,
                "uncounted": [],
                "posted_atto_usd": digits(posted["aggregatedVolumeAttoUsd"]),
                "state": decision,
                "earliest_binding_epoch": cal.binds(q),
                "wire_map": None,
            }
        )
    settled = {report["quarter"]: report["uncounted"] for report in output}
    for event in sorted(set(payments) - seen):
        q = cal.quarter(payments[event].at[0])
        reason = uncounted_reason(payments[event], owners[event], PAY[net], params[q], prints)
        check(reason, "unreconciled raw payments")
        settled[q].append({"transaction": event[0], "log_index": event[1], "reason": reason})
    return output
