# Permissionless service rewards | Research note

## Decision

**Keep the current split while testing alternatives in shadow mode.** Registration can establish who owns a payer/operator claim. Payment data alone cannot establish who ultimately benefits from it. A prospective declaration rule loses real credited volume. A ceiling based on observed fees can leave very little support for legitimate operators. The comparison below measures both losses.

FIP-0118 plans permissionless admission. Changing the split requires a further FIP. Everything below that changes admission, scoring, incentives or transition is a proposal. The [replay](README.md) follows existing rules for the sampled history. It makes no change to the SWA, its gate inputs, f02 or custody.

## Two different decisions

1. **Gate.** Keep the current aggregate of bound FPV. The bootstrap quarter has no step. Later quarters can advance at most one step, up to eight. Compare integers by cross multiplication against 3,500 USD times 2.7 raised to the number of completed steps.
2. **Split.** The SRA takes the latest eligible quarter, collects positive entries from the current admitted array, and uses each seat's current wallet. The gate counter can outlive a removal. It is unsafe to use that counter as the split denominator after the roster changes. The existing split leaves the map in place on zero input. Incomplete evidence gets a separate hold decision in this research model.

For any ordinary split, multiply each nonnegative amount by 10^18 and divide by the sum. Give the leftover units to the largest integer remainders, breaking ties by order in the current registry array. Drop zero shares. A wire map has at most 64 entries and totals exactly 10^18. Check wallet addresses and resolved actor IDs for aliases before encoding. The reference functions in [protocol.py](protocol.py) encode only CBOR parameters for f02 method 2414422607, stream 2. Masked IDs use protocol 0 and unsigned LEB128. Delegated addresses use protocol 4, namespace 10. Resolution of a real address to an actor ID still requires chain state.

## Candidate admission and attribution

Anyone could queue a resolved payout actor with a 100 FIL refundable deposit held by a separate registry. Compare 25, 100 and 400 FIL. A seat activates at the next boundary in execution order, within the remaining capacity. A split that can burn needs one of the 64 rows for f099, so admission then stops at 63 seats. With 64, a single late declaration would hold the new map for everyone. A duplicate payout actor or occupied pair is ineligible. The queue protects seated operators during migration. One bond per actor prices extra seats but cannot enforce one seat per person. At 10% annual opportunity cost, a 100 FIL deposit held for half a year costs approximately 5 FIL. Exit releases pairs prospectively and returns the bond after the last applicable dispute window and one further quarter. Only an objectively verified conflicting declaration under the same sequence can forfeit the bond. Suspicion, inactivity and late onboarding are insufficient.

**One bad payout actor can stop every payout.** f02 refuses a whole `SetShares` call if a new recipient is a payment channel or no longer resolves to an actor (FIP section 2.4.4). The pinned SRA's wallet check lets payment channels pass and lists this as a known issue. It also blocks a removal while an ended quarter awaits its map. Today two multisigs screen each seat. Under open admission anyone could cause the failure with a refundable deposit. The candidate rule checks the payout actor at activation, at each wallet change and again before each map. A seat that fails the last check keeps its volume in the denominator, and its share goes to f099. The other seats then keep the share they would have had, so no forfeiture is needed. This comes from reading the pinned text and contract. The prototype does not model actor types.

Proposed service metadata for a future FRC uses a read method and a corresponding event. These signatures are illustrative.

```text
orchestratorOf(address payer, address operator)
    returns (address orchestrator, uint64 since, uint64 sequence)
AttributionChanged(address indexed payer, address indexed operator,
                   address indexed orchestrator, uint64 sequence, uint8 action, bool inherit)
```

Bind the evidence to chain ID, service contract, Pay contract, effective SRA registry, epoch, canonical message index and call position. The service can assert a pair only for its authorized operator with payer consent. The canonical registry enforces global uniqueness of the pair. An event alone grants no right to it. An empty result uses the zero address. An explicit sequence and action distinguish a release from a new claim. A chain rollback rewinds the affected intervals to the last finalized checkpoint. Wallet replacement preserves the seat's identity and pair history.

Apply current-quarter back-cover, cutoff, release, inherited and prospective moves in canonical order. Keep settlement ownership when FIL waits for a later qualifying price. A post-cutoff declaration reserves the pair for the next quarter. Removal excludes that seat's measured FPV where the FIP requires it. A separate counterfactual asks which payments already had a declaration when they settled. This is measurable without labeling a buyer.

The prototype exercises these account transitions on synthetic sequences. It reads the observed declarations, cancellation, admitted periods and historical binding views. It does not implement the proposed payer-consent method, escrow or an exhaustive multi-quarter registry.

### Where the FIP text and the pinned indexer differ

A line-by-line port of the indexer's binding logic, run against the FIP rules over random histories, differs in two sequences. Neither occurs in the sampled ranges. Both come from reading source code and need confirmation from the maintainers.

| Sequence within one quarter | FIP text | Pinned indexer |
|---|---|---|
| A pair is reassigned, then reassigned again with `inherit=true` | Section 3.2 computes the new claim as a registration at the first reassignment, so back-cover and the cutoff apply | Keeps the start of the first reassignment |
| A seat releases or loses a pair and is removed later | Section 2.2 excludes the removed seat's whole quarter | Keeps the span that ended before the removal |

The reference function follows the FIP text in both cases. `test_inherited_move_over_a_reassignment` and `test_removed_seat_gets_no_credit` hold minimal cases. The port is not part of this package.

Two smaller points matter once several seats share a print. The volume endpoint rounds each print's subtotal once for all seats, while FPV rounds per seat, so its total can exceed the sum of FPV by a few atto-USD. The payments endpoint reports every pricing period as starting at activation. The replay therefore identifies a print by its transaction, position, lot and claim.

## Score comparison

Each history aggregates once per payer/operator pair. Let V be measured gross, F the recorded fee, L the gross relying on a later declaration, and P the previous quarter's amount for the same pair and seat. Let B be a **reference** dollar value for the future service pool, and h an assumed recoverable fraction of the fee. The observed data do not identify h. Use the following six rules on identical inputs.

| Rule | Allocation |
|---|---|
| Volume | Split by total V per seat |
| Fees | Split by total F. Uniform fees reproduce the gross split |
| Continuity | Split by the sum of min(V,P) per seat. A new pair starts with zero |
| Prospective | Allocate V minus L per seat and the sum of L to f099, retaining the gross denominator |
| Fee ceiling | Cap each volume share at floor(10^18 × F × (1 − h) / B). Send all withheld units to f099 |
| Combined | Use the prospective map, then the same ceiling. All observed fees enter the estimate, including those on late claims |

The two ceiling rules assign a nonnegative share s in units of 10^18. For a realized pool R, the modeled value satisfies `R × s / 10^18 ≤ (R/B) × F × (1 − h)`. At R = B this constrains the modeled value to the assumed fee cost. It gives no unconditional financial guarantee. A price change, delayed crank, incorrect h or unusually long payment period changes the result. A real design would need a verifiable reference, exposure horizon and expiry. A skipped installation can leave the preceding map in force. The synthetic comparison assumes a single payment interval.

### What the experiment shows

[study.py](study.py) uses seven histories (new, repeat, late binding, growth, waiver, small, single business), reference pools of 50, 500 and 5,000 USD, realized values of 50%, 100% and 200% of reference, three recovery assumptions and six rules. This gives 1,134 deterministic rows, 189 per rule. It uses equal grid weights for coverage only. They are neither market frequencies nor independent observations. The waiver history is hypothetical: Filecoin Pay V1 charges 0.5% on every settlement. It alone accounts for the 27 zero rows under Fees and for 27 of the 81 under each ceiling. Every row also gives the ceiling the true recovery rate. If the rule assumes no recovery and a service gets half its fees back, the ceiling pays twice the real cost at R = B. The grid does not test that error. The funded study must. The second service is evaluated both as an independent customer relationship and under common control with all principal recoverable. Only the latter interpretation makes payout less modeled fee an economic margin. No judgment is made about actual accounts.

| Method | Rows where service B gets zero | Rows with B reward above its assumed irrecoverable fees | Rows with more than half the pool burned |
|---|---:|---:|---:|
| Volume | 0 | 171 | 0 |
| Fees | 27 | 144 | 0 |
| Continuity | 54 | 121 | 0 |
| Prospective | 0 | 169 | 0 |
| Fee ceiling | 81 | 35 | 153 |
| Combined | 81 | 34 | 153 |

For the new service with 1,000 USD of gross and 5 USD of fees against 9,000 USD from an incumbent, gross gives it 10%. Continuity gives it zero. With no recovery and a 500 USD reference, both ceiling methods give it 1%. Actual pool values of 250, 500 and 1,000 USD pay it 2.50, 5 and 10 USD. In the late-binding case with half its volume declared later, a 50 USD reference and zero recovery, the prospective and combined rules give it 5%. A timely, legitimate newcomer does best under the simple baseline. An identically observed self-funded history receives the same treatment.

The grid's gross totals clear the first gate under every rule by design. It does not test gate discrimination. Separate unit vectors cover all eight exact thresholds. A service split alone cannot prevent self-funded volume from changing the gate. The model's sum of squared recipient shares excludes burn and uses the full pool as denominator. Compare recipient concentration after normalization separately when some of the pool burns.

## Scorers, challenge and governance

Proposed scorers are permissionless bonded submitters. The first complete, correct submission at a fixed reporting checkpoint earns a fixed fee independent of the map. An illustrative 10 FIL deposit and 0.1 FIL fee are starting values for simulation. A separate registry, funded by participant charges, would pay this fee. A successful challenger receives a defined portion of a forfeited deposit. No finance or bond is handled by the SRA. Two incompatible submissions with the same sequence, duplicate assignments, an invalid interval or arithmetic contradictions can be checked against an authenticated record. A missing event cannot be ruled out by comparing two matching maps.

The proposed registry would bind ordered event counts, per-pair cumulative gross and fee checkpoints, and the final quarter roster. A scorer must identify the exact checkpoint, input ranges, prices, totals and proposed map. The SRA would recompute bounded share arithmetic from verified amounts. A disputed amount needs a checkable discrepancy against the ordered source. A quorum cannot override a discrepancy. Without a complete source, a reachable challenger or an implementable bound on verification work, recommend holding Phase 2. The local decision table assumes an independent expected answer. It supplies no on-chain proof of completeness.

Stress the proposal economically for common control, multiple seats, coordinated scorers, absent challengers and stale maps. Measure the cost per additional seat, foregone rewards of a legitimate entrant, operating costs and loss if an incorrect award persists. Governance would set future parameters and pause new admissions under published conditions. It could not choose a winner or rewrite recorded earnings.

## Migration and acceptance

1. Replay two prior quarters in shadow mode. Keep the existing registry, claims, SWA denominators and payment path in use. Publish all discrepancies.
2. Require a new FIP covering registry authority, escrow, timing, attribution FRC, evidence availability, withdrawal, pause conditions and the new split. No production contract or vote is in scope.
3. Rehearse four prospective installations with candidate weights of 25%, 50%, 75% and 100% against each quarter's baseline. Test removal and wallet replacement separately. When a new burn row would overflow 64 entries, hold that change. Never evict an incumbent for the simulation. Pause if the payout loss exceeds the preregistered tolerance. The worked example deliberately shows a large loss.
4. Each real installation would fold the old period first. Preserve accrued claims and use `ReplaceAddress` only under its existing semantics. Roll back prospectively to the most recent valid baseline at the next permitted installation. Carry forward on zero, record a hold on incomplete inputs and publish the cost of delay.

The funded study should freeze the admissible parameters and evaluation criteria before opening the reserved histories. Reject any candidate with an unexplained reconciliation difference, unsupported on-chain evidence, an unresolvable 64-seat transition, or an unacceptable loss for legitimate entrants. The current examples justify further measurement. They do not justify changing live payouts.
