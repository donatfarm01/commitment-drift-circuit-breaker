# Live deployment — GenLayer Studionet

## Plan-bound version (28 Dec 2026) — the version to review

- **Network:** stable Studionet, chain 61999
- **Contract:** `0x8590911E46aad706E23D0cF935a277e5D67a1b8e`
- **Studio:** https://studio.genlayer.com/?import-contract=0x8590911E46aad706E23D0cF935a277e5D67a1b8e
- **Explorer:** https://explorer-studio.genlayer.com/address/0x8590911E46aad706E23D0cF935a277e5D67a1b8e
- **Deployer:** `0x73A4Ae271e132eDD106A0921A871D2bD2D68ADBb` (throwaway account)

Steward review of the 20 Dec version found a swapped-plan hole: *"Baseline
extraction swaps Basic $10 and Pro $20 monthly prices while retaining a
genuine quote. Basic rising to $15 while Pro falls to $10 can be judged
non-adverse against the swapped baseline, leaving is_safe true. Bind each
price to its plan and billing period and compare those associations with
validators' independent extractions."*

Exactly that is now implemented. Every price is bound deterministically to
its plan and billing period (`basic=10:month`, `pro=20:month`) as part of
the fees material terms, so a swapped baseline disagrees with every honest
independent extraction and is rejected before storage. On re-check, a
deterministic floor also applies: if any plan's price rose against its own
baseline association, fees is `MATERIAL_ADVERSE` whatever the prose
verdict says — a rise on one plan is never netted against a fall on
another.

### Exercised end to end (28 Dec 2026)

| Step | Transaction | Result |
|---|---|---|
| Deploy | `0x706fe816ca52b55d6ed459ef133714c5d190c3228e34e7eecf2dd6dffc4184a5` | FINALIZED, `FINISHED_WITH_RETURN` |
| `register_source` on `fixtures/live-two-plans.txt` (Basic $10/mo, Pro $20/mo) from a fresh account | `0x553b8e35d98564d5867f5bde8830f2b81ee48781e8491381f18441efa1e10123` | on-chain associations `["basic=10:month", "pro=20:month"]`, `ACTIVE`, `is_safe = true` |
| Live fixture changed: Basic $10 -> $15, Pro $20 -> $10 | (git commit) | — |
| `check_source` (after upstream cache expired; two earlier checks saw the cached old page, fingerprint identical, `UNCHANGED`) | `0x12751f625de200ca40cb632b0daf7e67bfa9382152a84ebdc450dcb2bd2b0474` | `fees: MATERIAL_ADVERSE` ("A plan price rose against its baseline plan/period association."), status **`PAUSED`**, `is_safe = false` |

Honest split of evidence: a dishonest leader cannot be produced on demand
on Studionet, so rejection of the swapped baseline (genuine quote, same
numbers and flags) is proven in the direct tests, where the leader swaps
and validators re-extract honestly. Studionet proves live that honest
validators store the plan/period associations and that Basic $15 / Pro $10
trips the breaker.

## Fixed version (20 Dec 2026, superseded)

- **Network:** stable Studionet, chain 61999
- **Contract:** `0xAC3972BFdBb8a123fC0886758DA602F990852a7b`
- **Studio:** https://studio.genlayer.com/?import-contract=0xAC3972BFdBb8a123fC0886758DA602F990852a7b
- **Explorer:** https://explorer-studio.genlayer.com/address/0xAC3972BFdBb8a123fC0886758DA602F990852a7b
- **Deployer:** `0xc2b7b39Bf314011b84117cC83e6a64EB8c30dfa3` (Studio testnet account)

### What was fixed, and why

Steward review of the first version found a false-baseline hole: *"Register
a $10/month policy. Baselines claiming $10 or $20 both pass with the same
category flags and genuine $10 quote. A later $15 fee is a hike against $10
but a reduction against $20, so the false baseline can leave is_safe true.
Require validators to match material baseline terms against their
independent extraction before storing them."*

Exactly that is now implemented. The material terms of every category —
every number with its unit plus polarity-critical rights flags — are derived
deterministically from each commitment and stored with the baseline, and a
validator agrees only when the leader's terms, recomputed from the leader's
commitment text, exactly match the validator's own independent extraction
of the page it fetched (plus matching page fingerprint, verbatim quotes,
and no invented numbers). `accept_current` re-baselines under the same rule.

### Exercised end to end (20 Dec 2026)

| Step | Transaction | Result |
|---|---|---|
| Deploy | `0x9d524513512953541feb796b0061432d8fb67936376367eba5611cfffb0bbdc8` | finalized, `FINISHED_WITH_RETURN` |
| `register_source` on `fixtures/live-terms-v2.txt` ($10/month policy) | `0x301043e6b6337eac815fc35b092d1d8beaddf3ba07a9ab82e336b30f7c5c58c7` | baseline stored only after material-terms consensus; on-chain fees terms `["10:currency", "60:day"]` + `notice`, termination `30:day` + `for_cause/cure/notice`, data `never_sell/never_train/service_only`, jurisdiction `name:netherlands/name:amsterdam`, limits `1000:request`; `ACTIVE`, `is_safe = true` |
| `check_source` right after the fixture change | `0xc47fa304e52d911007d3b8565e1bcbc5f3e3bb58b4bbad7f3facf7009d2c9574` | upstream cache still served the $10 page, fingerprint identical, `UNCHANGED` (visible in the audit trail, not hidden) |
| Live fixture changed: $10 -> $15 per month, everything else identical | (git commit) | — |
| `check_source` after the hike | `0xf67ee47fa17171012b2c0cf4bd3f30ca3664d3805f51b5dcff72f4955debb6c2` | `fees: MATERIAL_ADVERSE`, other four `UNCHANGED`, status **`PAUSED`**, `is_safe = false` |

Consensus reason stored on-chain: "The price rose from $10 to $15 per month,
although the 60 days notice for increases remains." This is precisely the
steward's scenario: against a false $20 baseline this $15 would have looked
like a reduction; the false baseline can no longer be stored in the first
place.

Honest split of evidence: a dishonest leader cannot be produced on demand
on Studionet, so the rejection of the false $20 baseline (genuine $10 quote,
same flags, 20 even present on the page as seats) and of a false non-numeric
baseline is proven in the direct tests, where the leader lies and the
validators re-extract honestly. What Studionet proves live is that honest
validators reach material-terms consensus on the real $10 baseline, the
terms are stored on-chain, and the $15 hike trips the breaker.

## First version (19 Dec 2026, superseded)

- **Contract:** `0xB65B6741fd27546De6556fA88B416e42291A6cDC` — registered a
  v1 fixture, checked identical (`UNCHANGED`), then paused on a $0.01 ->
  $0.04 fee hike with the notice protection removed (`is_safe = false`).
  Kept for history; it has the false-baseline hole described above and
  should not be used.
