# Quarter Ledger | Filecoin service rewards

**Four payments worth 6,933.991302 axlUSDC preceded their binding declaration.** FIP-0118 credits them to the registrant under its back-cover rule. A join that checks only the owner at the instant of payment understates the pinned mainnet sample by 6.69975%. A prospective rule that excludes them and renormalizes still pays the sole orchestrator 100%. Keeping the original denominator instead would reserve 6.69975% for burn. This is a measurable difference in policy. The declaring transaction also cancelled an entry that named the payee instead of the operator, so the record looks more like a correction than a late sign-up. Timing alone says nothing about buyer independence.

This offline research prototype addresses [Filecoin R&D RFP 4](https://www.filpgf.io/rnd/#rfp-4). The [mechanism note](DESIGN.md) separates the current protocol, proposed rules and remaining work.

**Decision for now.** Keep the current split and compare alternatives in shadow mode. The [mainnet journal](results/journal.csv) covers one orchestrator, two payer addresses and part of Q1. Its 598 entries and eight Calibration entries are separate from the 1,134 synthetic comparisons. The [observed report](results/observed.json) contains no payout instruction.

## Why another Q1 sample has 514 entries

[Backed Streams](https://github.com/KamyarTaher/backed-streams/blob/4375de8d5aea09a6eabea7b458f07d22307a8c0e/sim/calibration/q1_counted.csv) uses an earlier cut for stream-level modelling. Through its last observed epoch (6,667,046), all 514 rows match this journal on epoch, log index, gross amount and fee, counting duplicate tuples separately. The 84 later rows add 154.496265 axlUSDC to 103,341.786519, giving 103,496.282784. The earlier file substitutes local transaction numbers, so this check cannot establish transaction identity or completeness.

With both repositories checked out side by side, run this optional check from Quarter Ledger. It reads only the two saved CSV files.

```sh
python3 -B compare_capture.py ../backed-streams/sim/calibration/q1_counted.csv
```

## Reproduce locally

Copy this directory by itself. From its root, use CPython 3.9 or later. The two commands use only the standard library. Neither needs credentials, RPC access or a database.

```sh
python3 -B -m unittest discover -v
python3 -B replay.py
```

Expected result is 118 tests passing, four measured periods, 606 journal rows and 1,134 scenario rows. The second command checks the SHA-256 and byte length of all 27 fixture files and reproduces all four result files byte for byte. It exits nonzero on a mismatch. Use `python3 -B replay.py --write` only to replace the four generated files after an intentional model change.

The tests change one captured value at a time and require the refusal that names it. They also compare the binding rules with a second implementation, written from the FIP table, over 4,000 random three-quarter histories.

- [Transaction journal](results/journal.csv) joins raw and indexed events. Inspect rail 2570, the four rows with `later_declaration=1`, or the row with a nonempty pricing transaction.
- [Observation summary](results/observed.json) reports measured volume, posted volume and the historical decision separately. `uncounted` lists each captured payment that counts for nobody, with the reason. It is empty in all four periods. `hypothetical_stable_only_split` is a research counterfactual over measured volume. `wire_map` is null by design, because the replay never builds a payout map.
- [Synthetic comparison](results/scenarios.csv) varies the history, pool size, realized value, fee recovery and scoring method.
- [Worked example](results/example.json) contains six share maps, five migration states including the baseline and the corresponding CBOR parameter bytes. These are synthetic actor inputs.

## Observations on 27 December 2026 UTC

Amounts below use the indexer's USD conventions. Testnet amounts have no commercial interpretation.

| Network and measurement quarter | Rail settlements | One-time payments | Measured USD | Posted USD at capture | Consequence |
|---|---:|---:|---:|---:|---|
| Mainnet Q1 through epoch 6,670,215 | 593 | 5 | 103,496.282784 | 0 | Quarter open, no bound result |
| Calibration Q31 | 0 | 2 | 10 | 0 | Zero bound input would preserve existing map |
| Calibration Q37 | 0 | 5 | 2,018 | 0 | Same |
| Calibration Q40 | 0 | 1 | 0.822985172659479805 | 0 | Same, settlement occurred in Q37 |

A zero posted total is consistent with an open quarter or a closed quarter without postings. Each has a different consequence. The model does not infer that a keeper called `SubmitShares`, that a transfer occurred or that an old quarter can now be processed. The latest eligible quarter supersedes earlier ones.

### Mainnet

The six pages of 100, 100, 100, 100, 100 and 98 entries reconcile exactly to `103496282784000000000000` atto-USD. There are 68 zero-gross entries. They remain in the journal to check completeness. Two payer addresses, three payer/operator pairs, five rails and one orchestrator account for the sample. The larger payer supplied 102,985.253949 axlUSDC, or 99.50623%. A payer may aggregate many customers. The observed network fees of 517.481679 axlUSDC are gross fees. Every one of the 606 captured payments carries exactly 0.5%, rounded up to the next base unit. The irrecoverable cost to the party paying them is unknown.

Rail 2570 already existed at the opening snapshot. Its original token, payer, payee and operator are read from the pinned `getRail` return. The first observed payment at epoch 6,479,538 has [transaction hash 0xcfc033…](https://filfox.info/en/message/0xcfc033226f77c47e2efe1e9601180adc78cdafe228ec5cec3d58faba97151d71). The [binding declaration](https://filfox.info/en/message/0x5e6ffae89d5cba1d03f9aa9c5efbb5e9d994f5e998d04491b17dd9a0dde2c467) at epoch 6,534,506 precedes the cutoff at 6,713,094. The pair was unbound at the opening snapshot, so its four earlier payments qualify. The declaring transaction also cancelled this payer's older registration against `0xefa4ddbce66b86b821a5a4238552b6f94c61d3fe`, which is the payee of rail 2570 and not its operator. Counting only payments after their declaration yields 96,562.291482. The full measurement interval is [6,470,280, 6,733,254). Posting and verification take another 8,640 and 20,160 epochs. Q1 has no gate step.

### Calibration

The [one-time payment](https://calibration.filfox.info/en/message/0x30a00593fbb6a9a7c2d28bc757508185751fef521335ba476a18c12f65d109a5) at epoch 4,213,948 is 0.995 tFIL net plus 0.005 tFIL fee. The indexer assigns it to the [pricing transaction](https://calibration.filfox.info/en/message/0x62c81044eed3bd9e81146bf907538dc675de62e95257e86dcf1d39d2a835cc99) at epoch 4,222,903. This direct `burnForFees` call and its ERC-20 transfer confirm the lot and claim values. The calculation is `floor(10^18 × 1322898263958426040 / 1607438758202016111) = 822985172659479805` atto-USD. Payment `quarter.q` is 37. The price determines measurement quarter 40. The captured Q40 parameters report no qualifying print in Q39. Nothing captured covers Q38, so for that quarter the indexer's payment row is the only evidence. Dollar rounding takes place once per period and orchestrator. No per-payment FIL dollar value appears in the journal.

## Capture and trust boundaries

The [manifest](fixtures/manifest.json) contains each exact GET URL, RPC provenance, lengths and digests. The [mainnet](fixtures/main-rpc.json) and [Calibration](fixtures/cal-rpc.json) JSON files bundle public RPC result objects with inclusive window metadata. They preserve raw topics, data, block hashes and positions. The headers and the direct auction input contain only the listed fields. The indexer pages preserve the field spelling `operatorComissionBaseUnits`. The computation ignores all rounded display values.

| Evidence | Mainnet | Calibration |
|---|---|---|
| Chain ID and indexer | 314, v2.2.3 | 314159, v2.2.4 |
| Last payment epoch searched | 6,670,215 | 4,224,333 |
| Pinned block hash | `0xf6da714af7a2ca3bf0ac4ac0218629e12a2ef0694b561c8d408449723d2d1911` | `0x89963a6ac3c078eab7f5136a46ce413111d9c34b135d818a4d26f8c09296613d` |
| Filecoin Pay rails | 2570, 3546, 3559, 3572, 3580 | 52697, 54769, 54884 |
| SRA range including both endpoints | 6,470,280 to 6,670,215 | 4,195,534 to 4,225,053 |
| Log windows | 70 Pay and 70 SRA | 10 Pay and 11 SRA |
| Additional evidence | Rail 2570 state, opening and closing pair views | Eight payment receipts, one auction receipt, direct call data and pair views |

To check a window independently, use the node in the manifest, confirm `eth_chainId` and call `eth_getLogs` on its first and last epoch as hexadecimal block numbers. Use the stored Pay address with `topics = [topics, railFilter]` or the SRA address with no topic filter. Windows span at most 2,880 heights. For a view use `eth_call` with the named contract and block in the manifest. The selectors are `0x22e440b3` for getRail(uint256), `0x3b24ceaf` for bindingOf(address,address), and `0x313ce567` for decimals(). Arguments are 32-byte ABI words. Public nodes may prune old history. Live volume, status, completion flags and current registry pages can change.

**Scope of proof.** The five and three rail IDs came from the indexer. The second source verifies event membership and amounts for those rails across the specified intervals, including zero records. It cannot establish that no other rail should have been included. Mainnet uses logs. Only Calibration also checks individual receipts. The RPC snapshots are trusted historical observations. They do not prove canonical inclusion or finality. The indexer supplies the admitted lists, admission periods, cutoff and qualifying print set. For Calibration Q37 and Q40 the replay matches the lists with the on-chain list event at epoch 4,202,105. No list event was captured for the other two quarters. The code verifies the captured print's input and payment ordering. It does not reconstruct all auction claims, seed median or band history. A same-message price/settlement ambiguity requires a trace and stops replay. The sampled intervals contain no removal, wallet change, reassignment or posting. The replay stops on a posting, removal or wallet event. It also stops on a reassignment with `inherit=true`, because an opening view does not date the claim it displaces, and on a binding event in the first captured epoch, which that view already includes. A plain reassignment is applied. Other registry logs, such as governance proposals, are not interpreted. Eligibility transitions and nonzero maps are exercised separately with synthetic inputs.

## Pinned sources

| Source | Used for |
|---|---|
| [FIP-0118, final](https://github.com/filecoin-project/FIPs/blob/20405f4fa481a49cea08da26fb0f8799b234d855/FIPS/fip-0118.md) | §§2.2, 2.3, 2.4.4, 3.1.1 and 3.2. File blob `d08ae99a9c42559af1d53b350af2e853ff6bdb91` |
| [Filecoin Pay V1](https://github.com/FilOzone/filecoin-pay/blob/70aa28a605c956380ff188c41c1111e8a0c50c64/src/FilecoinPayV1.sol) | Event and view layout, direct fee auction. File blob `9831f0d53f93e2b8e8790ed91c243bbb6e4229b3` |
| [FPV response schema](https://github.com/fidlabs/fpv-indexer/blob/4d17a230fc3cf918b2271a905650e32cd077866c/src/lib/schemas/response.ts) and [request schema](https://github.com/fidlabs/fpv-indexer/blob/4d17a230fc3cf918b2271a905650e32cd077866c/src/lib/schemas/request.ts) | Real field names and inclusive filters. Response blob `2c02122e4bc5800cbefee45734d9c2f9cb7b30cb` |
| [Indexer binding logic](https://github.com/fidlabs/fpv-indexer/blob/4d17a230fc3cf918b2271a905650e32cd077866c/src/indexers/service-rewards-actor.indexer.ts) and [volume calculation](https://github.com/fidlabs/fpv-indexer/blob/4d17a230fc3cf918b2271a905650e32cd077866c/src/services/volume-calculation.service.ts) | Comparison with the FIP text in the mechanism note |
| [Solstice deployment values](https://github.com/filecoin-project/solstice/blob/7fb7b4eda6d0718dcad70f0603af5484d144a966/deployments.json) and [SRA source](https://github.com/filecoin-project/solstice/blob/7fb7b4eda6d0718dcad70f0603af5484d144a966/src/ServiceRewardsActor.sol) | Clocks, registry events, latest bound quarter, current registry order and largest remainders. SRA blob `173ff4aa32109dff3ccf7d5a6d7634ae38cba3a0` |
| [Wire encoding](https://github.com/filecoin-project/solstice/blob/7fb7b4eda6d0718dcad70f0603af5484d144a966/src/lib/FVMRewards.sol) and [method numbers](https://github.com/filecoin-project/solstice/blob/7fb7b4eda6d0718dcad70f0603af5484d144a966/src/lib/FVMRewardMethod.sol) | Unsigned fixed-point shares, address encoding and service stream 2. Encoder blob `f66b7bd5a5757a2756326fb253356ba1cb09f1a0` |

The event topics in [chain.py](chain.py) correspond to these canonical ABI signatures.

```text
RailCreated(uint256,address,address,address,address,address,address,uint256)
RailSettled(uint256,uint256,uint256,uint256,uint256,uint256)
RailOneTimePaymentProcessed(uint256,uint256,uint256,uint256)
BindingDeclared(address,address,address)
BindingCanceled(address,address,address)
BindingReassigned(address,address,address,bool)
OrchestratorAdmitted(address,address)
OrchestratorRemoved(address)
OrchestratorWalletReplaced(address,address)
VolumePosted(uint64,address,uint256)
VolumeCorrected(uint64,address,uint256)
Transfer(address,address,uint256)
```

The observations establish arithmetic agreement for the frozen inputs. The prototype neither creates a transaction nor implements a production contract.

## Reuse

The repository includes an [MIT license](LICENSE). The planned specification and reports will carry CC BY 4.0. For captured third-party material, use the [source manifest](fixtures/manifest.json) and check each source’s terms.
