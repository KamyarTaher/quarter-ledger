"""Small FIP-0118 reference functions. Integer arithmetic, no RPC or write path."""

from dataclasses import dataclass

D = 10**18
ZERO = "0x" + "00" * 20
BURN = "0xff" + "00" * 11 + "0000000000000063"
MASK = bytes.fromhex("ff" + "00" * 11)
HEX = frozenset("0123456789abcdef")


class EvidenceError(ValueError):
    """Cannot justify a map with these inputs."""


def check(test, reason):
    if not test:
        raise EvidenceError(reason)


def natural(value):
    check(type(value) is int and value >= 0, "expected nonnegative integer")
    return value


def digits(text):
    check(isinstance(text, str) and text.isascii() and text.isdigit(), "expected decimal string")
    check(str(int(text)) == text, "noncanonical decimal")
    return int(text)


def address(value):
    check(isinstance(value, str) and len(value) == 42 and value.startswith("0x"), "address width")
    check(HEX.issuperset(value[2:]), "lowercase hex address")
    return value


@dataclass(frozen=True)
class Calendar:
    activation: int
    length: int
    posting: int
    verification: int

    def start(self, q):
        check(natural(q) > 0, "quarter numbers start at 1")
        return self.activation + (q - 1) * self.length

    def quarter(self, epoch):
        check(natural(epoch) >= self.activation, "pre-activation")
        return 1 + (epoch - self.activation) // self.length

    def binds(self, q):
        return self.start(q + 1) + self.posting + self.verification

    def latest_bound(self, epoch):
        return max(
            0, (natural(epoch) - self.activation - self.posting - self.verification) // self.length
        )


NETWORKS = {314: Calendar(6470280, 262974, 8640, 20160), 314159: Calendar(4109134, 2880, 240, 480)}


@dataclass(frozen=True)
class Change:
    at: tuple  # epoch, message position, log position
    kind: str  # declare, release, move or remove
    owner: str
    inherit: bool = False


def ownership(
    calendar, quarter, cutoff, changes, events, opening=None, *, reserved=False, back_cover=True
):
    """Resolve ONE pair within a quarter. Return credited events, closing holder and 'reserved'.

    Opening is the effective holder at the start. A declaration in the cutoff only reserves the
    pair. Pass the returned flag on, so the next quarter knows that its opening claim is new.
    A removal excludes the seat's whole quarter so far. Once readmitted, it is a new identity.
    back_cover=False is a research counterfactual for declarations, not FIP-0118.
    """
    first, stop = calendar.start(quarter), calendar.start(quarter + 1)
    check(natural(cutoff) <= calendar.length, "bad cutoff")
    events, changes = list(events), list(changes)
    positions = events + [c.at for c in changes]
    check(len(set(positions)) == len(positions), "ambiguous order")
    for pos in positions:
        check(
            len(pos) == 3
            and all(type(n) is int and n >= 0 for n in pos)
            and first <= pos[0] < stop,
            "position outside quarter",
        )
    start, end = (first, -1, -1), (stop, -1, -1)
    spans, holder, begin, free = [], opening, start, start
    # Where an inherit=true successor starts. None protects a claim from an earlier quarter.
    adopt = start if reserved else None

    def covered(pos):
        """First position that a registration executed at pos counts (section 2.2)."""
        if pos[0] >= stop - cutoff:
            return end
        return free if back_cover else pos

    for change in sorted(changes, key=lambda c: c.at):
        pos, who = change.at, change.owner
        check(who, "missing seat")
        if change.kind == "declare":
            check(holder is None, "pair already claimed")
            holder, begin = who, covered(pos)
            adopt = begin
        elif change.kind == "release":
            check(holder == who, "wrong releasing holder")
            spans.append((begin, pos, holder))
            holder, free = None, pos
        elif change.kind == "remove":
            spans = [span for span in spans if span[2] != who]
            if holder == who:
                holder, free = None, pos
        else:
            check(change.kind == "move", "invalid binding event")
            if holder and change.inherit and adopt:
                begin = adopt
            else:
                if holder:
                    spans.append((begin, pos, holder))
                    free = pos
                begin, adopt = pos, covered(pos)
            holder = who
    if holder:
        spans.append((begin, end, holder))
    credited = {p: who for p in events for a, b, who in spans if a <= p < b}
    return credited, holder, holder is not None and begin == end


def convert_period(amounts, lot_atto_usd, claim_atto_fil):
    """FIP §2.3. Call once per orchestrator and qualifying pricing period."""
    check(natural(lot_atto_usd) > 0 and natural(claim_atto_fil) > 0, "invalid auction")
    return sum(map(natural, amounts)) * lot_atto_usd // claim_atto_fil


def service_step(q, previous, bound_atto_usd):
    """Read-only gate counterfactual. The split never supplies this input."""
    check(natural(q) >= 1 and natural(previous) <= 8, "bad gate")
    check(q != 1 or previous == 0, "bootstrap has no previous step")
    natural(bound_atto_usd)
    if q == 1 or previous == 8:
        return previous
    return previous + int(bound_atto_usd * 10**previous >= 3500 * D * 27**previous)


def apportion(rows):
    """Largest remainders in units of 10^-18. Earlier rows win ties. Zero shares drop out."""
    rows = list(rows)
    check(len({k for k, _ in rows}) == len(rows), "duplicate seats")
    total = sum(natural(n) for _, n in rows)
    if total == 0:
        return None
    parts = [divmod(n * D, total) for _, n in rows]
    units = [x[0] for x in parts]
    for i in sorted(range(len(parts)), key=lambda j: -parts[j][1])[: D - sum(units)]:
        units[i] += 1
    return {k: n for (k, _), n in zip(rows, units) if n}


def shares(rows):
    """Solstice _computeShares. Preserve CURRENT registry array order for ties.

    Like f02, count only the recipients that keep a share.
    """
    result = apportion(rows)
    check(result is None or len(result) <= 64, "more than 64 recipients")
    return result


def late_to_burn(rows):
    """Weights of the proposed split. Route only the late-declared fraction to f099.

    Each entry is (seat, gross, gross backed by a subsequent declaration).
    Keep the gross denominator. Never silently drop a 64th seat.
    """
    rows = list(rows)
    check(
        len(rows) <= 64
        and len({w for w, _, _ in rows}) == len(rows)
        and all(w != BURN for w, _, _ in rows),
        "seat limit",
    )
    check(all(natural(late) <= natural(gross) for _, gross, late in rows), "bad late amount")
    supported = [(w, gross - late) for w, gross, late in rows]
    return [*supported, (BURN, sum(late for _, _, late in rows))]


def prospective(rows):
    """The proposed split as an installable map."""
    return shares(late_to_burn(rows))


def interpolate(old, new, order, step):
    """Prospective shadow installation. A zero quarter leaves the prior map."""
    check(natural(step) <= 4, "bad transition")
    for m in [old, new]:
        if m is not None:
            check(
                set(m) <= set(order) and sum(map(natural, m.values())) == D and all(m.values()),
                "invalid map",
            )
    if new is None or old is None:
        return old
    return shares((w, (4 - step) * old.get(w, 0) + step * new.get(w, 0)) for w in order)


def filing(calendar, q, now, bound, registry, *, submitted=0, complete=True, disputed=False):
    """Historical decision at 'now'. Caller supplies bound postings and ordered seats.

    registry maps seat to current (EVM payout address, resolved actor ID).
    A dry-run hold is a research policy. Only the SRA can write to f02.
    """
    calendar.start(q)
    last = calendar.latest_bound(now)
    if q > last:
        return "not_bound", None
    if q < last or q <= natural(submitted):
        return "stale_or_submitted", None
    if not complete or disputed:
        return "hold", None
    check(len(registry) <= 64, "seat limit")
    wallets, actors = set(), set()
    for w, actor in registry.values():
        check(address(w) not in wallets | {ZERO, BURN}, "invalid payout wallet")
        check(0 < natural(actor) < 2**64 and actor not in actors | {99}, "invalid or aliased actor")
        if bytes.fromhex(w[2:]).startswith(MASK):
            check(int(w[-16:], 16) == actor, "masked ID mismatch")
        wallets.add(w)
        actors.add(actor)
    for v in bound.values():
        check(natural(v) <= 10**30, "per-seat volume exceeds SRA ceiling")
    # A lag-window removal can leave a larger immutable gate counter.
    result = shares((w, bound.get(k, 0)) for k, (w, _) in registry.items())
    return ("set_shares", result) if result else ("carry_forward", None)


def _head(major, value):
    if value < 24:
        return bytes([(major << 5) + value])
    code = next(i for i in range(4) if value < 1 << (8 << i))
    return bytes([(major << 5) + 24 + code]) + value.to_bytes(1 << code, "big")


def _wire_address(wallet):
    raw = bytes.fromhex(address(wallet)[2:])
    check(wallet != ZERO, "missing recipient")
    if raw.startswith(MASK):
        n = int.from_bytes(raw[12:], "big")
        check(n != 0, "zero actor")
        buf = bytearray([0])
        while n >= 128:
            buf.append((n & 127) | 128)
            n >>= 7
        buf.append(n)
        payload = bytes(buf)
    else:
        payload = b"\x04\x0a" + raw
    return _head(2, len(payload)) + payload


def encode_shares(value):
    """CBOR parameter bytes, [2, [[Filecoin address, u64 share], ...]]."""
    if value is None:
        return None
    check(
        len(value) <= 64 and all(value.values()) and sum(map(natural, value.values())) == D,
        "invalid wire shares",
    )
    return (
        b"\x82\x02"
        + _head(4, len(value))
        + b"".join(b"\x82" + _wire_address(w) + _head(0, n) for w, n in value.items())
    )
