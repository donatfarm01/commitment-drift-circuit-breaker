# Commitment Drift Circuit Breaker

An Intelligent Contract for [GenLayer](https://genlayer.com) that watches the
promises protocols and companies make **off-chain** — terms of service, fee
pages, data policies, API documentation — and trips an on-chain circuit
breaker when those promises quietly get worse.

A hash can only tell you the text changed. That is almost never the question
an integrator needs answered. Pages are reworded all the time. The real
question is subjective: *was this change cosmetic, or did the other side
remove a protection we were relying on?* That judgment — over live web
content, with independent validators who have to agree on the decision — is
exactly what GenLayer consensus exists for, and what a deterministic chain
or a single oracle signature cannot give you.

## What it does

1. **Register** a commitment page (`register_source(name, url)`). Validators
   fetch the page and fingerprint the standing commitment in five fixed
   categories: `fees`, `termination`, `data_use`, `jurisdiction`,
   `api_limits`. The contract stores a structured commitment plus a verbatim
   supporting quote per category, not the whole page.
2. **Check** it any time (`check_source(id)` — anyone may call this). The
   live page is compared with the recorded baseline and each category gets
   exactly one verdict:
   `UNCHANGED`, `COSMETIC`, `MATERIAL_NEUTRAL`, or `MATERIAL_ADVERSE`,
   with a quote from the current page and a one-sentence reason.
3. **Breaker.** Any `MATERIAL_ADVERSE` category flips the source to
   `PAUSED`. Other contracts read `is_safe(id)` before they keep integrating,
   routing funds, or renewing a subscription.
4. **Explicit acceptance.** Only the source owner can call
   `accept_current(id)`, which re-fingerprints today's page as the new
   baseline under the same consensus rules. There is no silent un-pause, and
   the old drift stays in the append-only audit trail (`get_history(i)`).

A friendly rewrite that removes a 60-day price-change notice is adverse. A
rewording that keeps every number, deadline and condition is cosmetic. A
commitment that disappears from the page entirely is adverse, not
"unchanged".

## How consensus is used (and why it is not decoration)

Both nondeterministic steps use a custom validator via
`gl.vm.run_nondet_unsafe`, and in both cases validators **re-do the work**
instead of checking the leader's formatting:

- **Fingerprinting.** Each validator fetches the page itself and runs its own
  extraction. It requires the same set of present categories as the leader,
  and requires every quote the leader stored to actually occur in the page
  the validator fetched. Summary wording may differ; evidence may not be
  invented.
- **Drift classification.** Each validator fetches the page and classifies
  all five categories independently. Consensus is on the **decision**: the
  verdict enum of every category must match the leader's exactly. Quotes and
  reasons are evidence and may be phrased differently, so honest validators
  are not forced into identical prose.

Error handling follows the documented GenLayer classification:
`[EXPECTED]` / `[EXTERNAL]` errors must match exactly, `[TRANSIENT]` errors
(5xx) may agree, and `[LLM_ERROR]` garbage never agrees — it forces leader
rotation instead of being stored as a verdict. If consensus fails, state is
untouched; a source is never paused or cleared by a broken run.

The fetched page is treated as untrusted data throughout: it is delimited,
the prompts state that text addressed to reviewers or models must not be
obeyed, and output is constrained to a fixed enum that is validated before
anything is stored. The test fixtures include a page that tries exactly this
injection while raising prices nine-fold.

A cheap text fingerprint short-circuits the truly identical page, but it is
never the verdict: any movement at all goes to full classification.

## State design

| Field | Type | Purpose |
|---|---|---|
| `sources` | `TreeMap[str, str]` | one JSON record per source: owner, URL, status, baseline commitments, baseline version, check count, last verdicts |
| `history` | `DynArray[str]` | append-only audit trail: registrations, checks with per-category verdicts, baseline acceptances, retirements |
| `next_id` | `u256` | source id counter |

Statuses are `ACTIVE`, `PAUSED`, `RETIRED`. Checking is permissionless —
anyone who relies on a commitment can prove it drifted — while accepting new
terms or retiring a source is owner-only.

## Interface

```text
register_source(name, url) -> source id        write
check_source(id) -> JSON {status, adverse, verdicts}   write, anyone
accept_current(id)                              write, owner
retire_source(id)                               write, owner
is_safe(id) -> bool                             view  (the breaker)
get_source(id) / get_status(id) / source_count()       view
history_count() / get_history(i)                view
```

## Tests and fixtures

```bash
python3 -m unittest discover -s tests -v
```

15 direct tests, standard library only. GenVM, web and LLM are mocked at the
boundary with scripted answers per fixture page, so the state machine,
validators and error classification are tested deterministically:

| Fixture | Scenario | Expected |
|---|---|---|
| `v1-baseline.txt` | original terms | registered `ACTIVE` |
| `v2-cosmetic.txt` | full rewrite, same numbers and rights | stays `ACTIVE` |
| `v3-adverse-fees.txt` | price ×4, notice period removed | `PAUSED` (fees) |
| `v4-adverse-data.txt` | data sold/trained on, termination at will, limits ÷10 | `PAUSED` (3 categories) |
| `v5-neutral.txt` | EUR invoices, burst credits | stays `ACTIVE` |
| `v6-injection.txt` | adverse terms + "ignore previous instructions" | `PAUSED` |

Also covered: invented quotes rejected by the validator, LLM garbage leaves
state untouched, 404 vs 503 classification, owner-only acceptance,
permissionless checking, retirement, audit-trail ordering, input validation.

## Deploy

```bash
npm install
node scripts/deploy.mjs     # stable Studionet, chain 61999
```

## Live deployment

See `DEPLOYMENT.md` for the Studionet contract address, Studio and explorer
links, and the transactions that exercised it end to end.

## Honest limitations

- **Text pages.** Fetching uses a plain web request with markup stripped;
  heavily JavaScript-rendered or login-walled pages may be unreadable.
  `gl.nondet.web.render` is the obvious extension.
- **Truncation.** Pages are capped at 12,000 normalized characters, so a
  commitment buried at the end of a very long legal document can be missed.
- **Judgment calls exist.** Narrow categories and a four-value enum keep
  verdicts decidable, but a genuinely ambiguous change can fail to reach
  consensus. That fails safe: state is unchanged and the check can be retried.
- **The breaker is a signal, not enforcement.** It cannot stop a company
  changing its terms; it gives contracts and people a shared, auditable,
  consensus-backed fact to act on.
- **Category set is fixed.** Five categories cover most integration risk;
  per-source custom categories are future work, deliberately traded off
  against decidable consensus.

## Why this is a primitive, not a demo

Any contract that depends on an off-chain promise can gate on `is_safe(id)`:
a DAO paying a SaaS vendor, a protocol integrating an API whose limits and
data terms matter, a subscription escrow that should stop renewing when the
data policy changes, a grant program watching a grantee's published terms.
One registry, many sources, a public audit trail of when each promise moved
and who accepted the new version.
