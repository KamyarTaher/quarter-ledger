"""Decode the pinned Filecoin Pay and SRA events without a network client."""

import json
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from protocol import HEX, NETWORKS, ZERO, Change, address, check, digits, ownership

ROOT = Path(__file__).resolve().parent
SRA = "0x0339f205314c8210af7cb075d1a96d012e7896a9"
PAY = {
    314: "0x23b1e018f08bb982348b15a86ee926eebf7f4daa",
    314159: "0x09a0fdc2723fad1a7b8e3e00ee5df73841df55a0",
}
# ABI topics from the signatures listed in README.md.
CREATE = "0xb9f4f448b1c10a427fd0df9553b65fbd49cea0137977ce50f8deb47864b4754f"
SETTLE = "0x14e2efd598f2db6bfe762fcf9a830ffdfcba170d263d4a4956f36176ba82d3f3"
ONCE = "0x70358589bc618854360f545817cd39ae53b440c5c6ef7bb83db1c86f3496f723"
DECLARE = "0xab1e5847d862c8574e05f63df2d6790a108511601fa8e6baffda37ada8af7be0"
CANCEL = "0x89dc1ad4c19382993d7273ad36c482b8507b1764f52b0a6a699dcc591a1b1110"
MOVE = "0x110d3c02b5801f445234c2d770ad379a17358667663dfdd753e5e32a1c0a08bf"
KINDS = {DECLARE: "declare", CANCEL: "release", MOVE: "move"}
REPLACED = "0x0a7846ce94d0194a3e2eeaa302fcf7e9fa784f63077cb08e3f34bf96c3d9cac2"
REMOVED = "0xf43b5a4338c3885b9a0472860e7018779fb25c5852ad2fa47e6665a5cc056808"
ADMITTED = "0xcbbe1789b161d1c0856ac6ba656100dc3091f4e65ef818fdc5bd4bf193ca6973"
POSTED = "0x4f506ba80e8746ec3024e2746924093398c388987387123c8896dc15e55e1c62"
CORRECTED = "0x450fa92751c697ecee1e0a4c5f65bb3f1fa1b79706db3565c817cfc4b0b5a68b"
LISTS = "0x38a0fb7b9ff141f59030c264647ccc475ecf0977df0e2247d57a2c10fd72602f"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def load(directory=ROOT / "fixtures"):
    entries = json.loads((directory / "manifest.json").read_bytes())["files"]
    data = {}
    for name, spec in entries.items():
        check(Path(name).name == name and name.endswith(".json"), "bad fixture path")
        raw = (directory / name).read_bytes()
        check(
            len(raw) == spec["bytes"] and sha256(raw).hexdigest() == spec["sha256"],
            f"fixture changed: {name}",
        )
        # Display-only approximations are strings. All accounting uses base units.
        data[name[:-5]] = json.loads(raw, parse_float=str)
    return data


def uint(value, width=None):
    check(
        isinstance(value, str)
        and value.startswith("0x")
        and len(value) > 2
        and HEX.issuperset(value[2:]),
        "invalid hex",
    )
    if width is not None:
        check(len(value) == 2 + 2 * width, "wrong hex width")
    return int(value, 16)


def account(word):
    check(uint(word, 32) < 2**160, "invalid address padding")
    return address("0x" + word[-40:])


def words(data, count):
    check(data.startswith("0x") and len(data) == count * 64 + 2, "wrong ABI length")
    chunks = ["0x" + data[i : i + 64] for i in range(2, len(data), 64)]
    for word in chunks:
        uint(word, 32)
    return chunks


def key(log):
    uint(log["transactionHash"], 32)
    return log["transactionHash"], uint(log["logIndex"])


def position(log):
    return tuple(uint(log[k]) for k in ("blockNumber", "transactionIndex", "logIndex"))


def windows(series, start, stop, emitter):
    cursor, result = start, []
    for section in series:
        end = section["last"]
        check(section["first"] == cursor <= end <= stop, "missing or overlapping RPC window")
        for log in section["logs"]:
            check(
                log["removed"] is False and log["address"] == emitter and bool(log["topics"]),
                "removed, foreign or anonymous log",
            )
            check(cursor <= position(log)[0] <= end, "out-of-range log")
            result.append(log)
        cursor = end + 1
    check(cursor == stop + 1, "incomplete RPC history")
    return result


@dataclass(frozen=True)
class Rail:
    token: str
    payer: str
    payee: str
    operator: str

    @property
    def pair(self):
        return self.payer, self.operator


@dataclass(frozen=True)
class Payment:
    at: tuple
    rail_id: int
    rail: Rail
    kind: str
    gross: int
    net: int
    commission: int
    fee: int


def decode(log, rails):
    topics = log["topics"]
    event = topics[0]
    check(
        event in (CREATE, SETTLE, ONCE) and len(topics) == (4 if event == CREATE else 2),
        "unexpected payment event",
    )
    number = uint(topics[1], 32)
    if event == CREATE:
        check(number not in rails, "duplicate rail")
        token, operator, *_ = words(log["data"], 5)
        rails[number] = Rail(
            account(token), account(topics[2]), account(topics[3]), account(operator)
        )
        return None
    check(number in rails, "missing rail provenance")
    if event == SETTLE:
        gross, net, commission, fee, _ = map(uint, words(log["data"], 5))
        check(gross == net + commission + fee, "rail accounting mismatch")
    else:
        net, commission, fee = map(uint, words(log["data"], 3))
        gross = net + commission + fee
    return Payment(
        position(log),
        number,
        rails[number],
        "rail" if event == SETTLE else "one_time",
        gross,
        net,
        commission,
        fee,
    )


def verify_receipt(receipt, log):
    check(
        uint(receipt["status"]) == 1
        and receipt["transactionHash"] == log["transactionHash"]
        and receipt["blockHash"] == log["blockHash"]
        and receipt["blockNumber"] == log["blockNumber"]
        and receipt["transactionIndex"] == log["transactionIndex"]
        and receipt["logs"].count(log) == 1,
        "receipt mismatch",
    )


def decode_chain(bundle, chain_id, first, last, registry_end):
    check(
        uint(bundle["chainId"]) == chain_id
        and bundle["payAddress"] == PAY[chain_id]
        and bundle["sraAddress"] == SRA,
        "network mismatch",
    )
    check(uint(bundle["anchor"]["number"]) == last, "wrong anchor")
    uint(bundle["anchor"]["hash"], 32)
    check(bundle["topics"] == [CREATE, SETTLE, ONCE], "unexpected event selection")
    events = windows(bundle["paymentWindows"], first, last, PAY[chain_id])
    registry = windows(bundle["registryWindows"], first, registry_end, SRA)
    seen, occupied, blocks = set(), set(), {last: bundle["anchor"]["hash"]}
    for log in events + registry:
        pos = position(log)
        uint(log["blockHash"], 32)
        check(blocks.setdefault(pos[0], log["blockHash"]) == log["blockHash"], "inconsistent block")
        check(key(log) not in seen and pos not in occupied, "duplicate chain event")
        seen.add(key(log))
        occupied.add(pos)
    rails = {}
    for rail, value in bundle["openingRail"].items():
        rails[digits(rail)] = Rail(*map(account, words(value, 12)[:4]))
    payments = {}
    for log in sorted(events, key=position):
        payment = decode(log, rails)
        if payment:
            payments[key(log)] = payment
    check(set(rails) == {uint(x, 32) for x in bundle["railFilter"]}, "unexpected rail set")
    if chain_id == 314159:
        receipts = bundle["paymentReceipts"]
        by_hash = {r["transactionHash"]: r for r in receipts}
        check(
            len(by_hash) == len(receipts) and set(by_hash) == {h for h, _ in payments},
            "receipt coverage",
        )
        for log in events:
            if key(log) in payments:
                verify_receipt(by_hash[log["transactionHash"]], log)
    return payments, registry


def bindings(chain_id, bundle, registry, payments, cutoffs, admissions):
    """Owner of each payment, None where the pair was unbound, and the back-covered subset."""
    cal = NETWORKS[chain_id]
    first, stop = cal.start(min(cutoffs)), cal.start(max(cutoffs) + 1)
    evidence = {(address(r["payer"]), address(r["operator"])): r for r in bundle["bindings"]}
    check(len(evidence) == len(bundle["bindings"]), "duplicate binding view")
    # Leave the wallet out. The indexer overwrites it when a seat changes wallet later.
    admitted = {
        (a["id"], digits(r["admissionEpoch"]), r["admissionTxHash"], r["admissionLogIndex"])
        for a in admissions
        for r in a["admissionPeriods"]
    }
    grouped, actions = defaultdict(dict), defaultdict(list)
    for event, p in payments.items():
        check(p.rail.pair in evidence, "unverified payer/operator")
        grouped[p.rail.pair, cal.quarter(p.at[0])][p.at] = event
    for e in registry:
        name, *topics = e["topics"]
        at = position(e)
        if name == ADMITTED:
            check(len(topics) == 1, "unexpected admission topics")
            check((account(topics[0]), at[0], *key(e)) in admitted, "admission mismatch")
        # No such events occur in the pinned ranges. Do not silently extend the replay.
        check(
            name not in (POSTED, CORRECTED, REMOVED, REPLACED),
            "requires explicit posting, removal or wallet reconciliation",
        )
        # A later binding event cannot reach back into a closed quarter.
        if name not in KINDS or at[0] >= stop:
            continue
        check(at[0] > first, "opening view already includes this epoch")
        check(len(topics) == 3, "unexpected binding topics")
        payer, operator, orchestrator = map(account, topics)
        pair = payer, operator
        check(pair in evidence, "missing binding state")
        data = words(e["data"], int(name == MOVE))
        # An opening view does not date its claim, so it cannot settle an inherit=true move.
        check(not data or uint(data[0]) == 0, "requires explicit inheritance reconciliation")
        actions[pair, cal.quarter(at[0])].append(Change(at, KINDS[name], orchestrator))
    owners, retro = {}, set()
    for pair, row in evidence.items():
        holder = account(row["opening"])
        holder = None if holder == ZERO else holder
        for q in sorted(cutoffs):
            points = grouped[pair, q]
            case = cal, q, cutoffs[q], actions[pair, q], points, holder
            timely = ownership(*case, back_cover=False)[0]
            results, holder, _ = ownership(*case)
            for pos, event in points.items():
                owners[event] = results.get(pos)
                if pos in results and pos not in timely:
                    retro.add(event)
        check((holder or ZERO) == account(row["closing"]), "closing binding mismatch")
    check(set(owners) == set(payments), "unprocessed quarter")
    check(all(q in cutoffs for _, q in actions), "change outside sampled quarters")
    return owners, retro


def check_lists(calendar, registry, params):
    """Match the indexer's admitted lists with the last list event before each quarter, if any."""
    events = sorted((e for e in registry if e["topics"][0] == LISTS), key=position)
    for q, supplied in params.items():
        earlier = [e for e in events if position(e)[0] < calendar.start(q)]
        if not earlier:
            continue
        data = earlier[-1]["data"]
        chunks = words(data, (len(data) - 2) // 64)
        for i, name in enumerate(("admittedStablecoins", "admittedFilecoinPayContractAddresses")):
            head = uint(chunks[i]) // 32
            listed = chunks[head + 1 : head + 1 + uint(chunks[head])]
            check(set(map(account, listed)) == set(supplied[name]), "admitted list mismatch")


def check_print(bundle, period, parameters):
    """The fixture contains a direct burnForFees call. Seed/band eligibility is supplied."""
    tx, receipt = bundle["auctionTx"], bundle["auctionReceipt"]
    check(
        tx["chainId"] == bundle["chainId"]
        and tx["hash"] == period["auctionTransactionHash"]
        and tx["hash"] == receipt["transactionHash"]
        and tx["blockHash"] == receipt["blockHash"]
        and tx["blockNumber"] == receipt["blockNumber"]
        and tx["transactionIndex"] == receipt["transactionIndex"]
        and tx["to"] == receipt["to"] == bundle["payAddress"]
        and tx["input"].startswith("0x1a257300"),
        "auction identity",
    )
    check(
        uint(tx["blockNumber"]) == digits(period["endEpoch"])
        and uint(tx["transactionIndex"]) == period["endTxPosition"]
        and period["endCallIndex"] == 0,
        "auction position",
    )
    token, recipient, lot = words("0x" + tx["input"][10:], 3)
    token_addr = account(token)
    account(recipient)
    check(
        token_addr in parameters["admittedStablecoins"]
        and bundle["payAddress"] in parameters["admittedFilecoinPayContractAddresses"],
        "unadmitted auction",
    )
    scale = uint(bundle["decimals"][token_addr], 32)
    check(
        scale <= 18
        and uint(lot) * 10 ** (18 - scale) == digits(period["lotAttoUsd"])
        and uint(tx["value"]) == digits(period["claimAttoFil"])
        and digits(period["lotAttoUsd"]) >= digits(parameters["minLotAttoUsd"]),
        "auction units",
    )
    matches = [
        x
        for x in receipt["logs"]
        if x["address"] == token_addr
        and x["topics"] == [TRANSFER, "0x" + bundle["payAddress"][2:].rjust(64, "0"), recipient]
        and x["data"] == lot
        and x["removed"] is False
    ]
    check(len(matches) == 1, "auction transfer")
    verify_receipt(receipt, matches[0])
