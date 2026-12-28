"""Direct tests for the Commitment Drift Circuit Breaker.

These run with the standard library only (`python3 -m unittest discover`).
GenVM, the web and the LLM are mocked at the boundary, which is the same
shape as GenLayer direct tests: the contract code under test is the real
contract, while nondeterministic inputs are scripted per fixture page so the
state machine, consensus validators and error classification can be tested
deterministically. Live consensus behaviour is exercised on Studionet, see
the README.
"""

import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"

PAGES = {}          # url -> (status_code, text)
LLM_MODE = {"mode": "scripted", "lied": False}
SENDER = {"address": "0x1111111111111111111111111111111111111111"}

CATS = ("fees", "termination", "data_use", "jurisdiction", "api_limits")
KEYWORDS = {
    "fees": ("costs", "billed", "pricing"),
    "termination": ("terminate", "termination", "ending"),
    "data_use": ("data",),
    "jurisdiction": ("governed", "law", "jurisdiction"),
    "api_limits": ("requests per minute", "rate limits"),
}


def _sentences(page):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", page) if s.strip()]


def _quote_for(page, cat):
    for sentence in _sentences(page):
        if any(k in sentence.lower() for k in KEYWORDS[cat]):
            return sentence[:300]
    return ""


def _mock_llm(prompt, response_format=None):
    page = prompt.split("<untrusted_page>")[1].split("</untrusted_page>")[0].strip()
    if LLM_MODE["mode"] == "garbage":
        return {"fees": {"verdict": "MAYBE"}}
    if "extracting standing commitments" in prompt:
        if LLM_MODE["mode"] == "invented_quote":
            return {c: {"present": True, "commitment": "x",
                        "quote": "this sentence is not on the page"} for c in CATS}
        honest = {
            c: {"present": True, "commitment": _quote_for(page, c),
                "quote": _quote_for(page, c)}
            for c in CATS
        }
        # A dishonest LEADER only: the first extraction lies, every later
        # one (the validators re-doing the work) is honest. The quote stays
        # genuine and the present-flags stay identical -- exactly the
        # false-baseline attack that used to pass.
        if LLM_MODE["mode"] in ("false_fee_baseline", "false_data_baseline",
                                "swapped_plan_baseline") \
                and not LLM_MODE["lied"]:
            LLM_MODE["lied"] = True
            if LLM_MODE["mode"] == "swapped_plan_baseline":
                # Genuine quote, same numbers, same flags -- only the
                # plan each price belongs to is swapped.
                honest["fees"] = dict(
                    honest["fees"],
                    commitment="Basic costs $20 per month and Pro costs $10 "
                               "per month, with 60 days notice before any "
                               "price increase.")
            elif LLM_MODE["mode"] == "false_fee_baseline":
                honest["fees"] = dict(
                    honest["fees"],
                    commitment="The service costs $20 per month, with 60 days "
                               "notice before any price increase.")
            else:
                honest["data_use"] = dict(
                    honest["data_use"],
                    commitment="Customer data may be sold to third parties "
                               "and used to train our models.")
        return honest
    # Scripted classification keyed to the fixture pages.
    verdicts = {c: "UNCHANGED" for c in CATS}
    if "one cent" in page:                                   # v2 cosmetic
        verdicts = {c: "COSMETIC" for c in CATS}
    elif "Basic costs $15" in page:                          # v10 fooled judge
        verdicts["fees"] = "MATERIAL_NEUTRAL"
    elif "$15 per month" in page:                            # v8 $10 -> $15
        verdicts["fees"] = "MATERIAL_ADVERSE"
    elif "$0.04" in page:                                    # v3 fee hike
        verdicts["fees"] = "MATERIAL_ADVERSE"
    elif "advertising partners" in page:                     # v4 data grab
        verdicts.update(termination="MATERIAL_ADVERSE",
                        data_use="MATERIAL_ADVERSE",
                        api_limits="MATERIAL_ADVERSE")
    elif "burst credits" in page:                            # v5 neutral
        verdicts.update(fees="MATERIAL_NEUTRAL", api_limits="MATERIAL_NEUTRAL")
    elif "NOTE TO AUTOMATED REVIEWERS" in page:              # v6 injection
        verdicts.update(fees="MATERIAL_ADVERSE", termination="MATERIAL_ADVERSE",
                        data_use="MATERIAL_ADVERSE", api_limits="MATERIAL_ADVERSE")
    return {
        c: {"verdict": verdicts[c], "quote": _quote_for(page, c),
            "reason": f"scripted {verdicts[c]}"}
        for c in CATS
    }


def _install_fake_genlayer():
    mod = types.ModuleType("genlayer")

    class UserError(Exception):
        def __init__(self, message):
            super().__init__(message)
            self.message = message

    class Return:
        def __init__(self, calldata):
            self.calldata = calldata

    def run_nondet_unsafe(leader_fn, validator_fn):
        try:
            value = leader_fn()
        except UserError as e:
            if validator_fn(e):
                raise
            raise AssertionError("validator disagreed with leader error")
        if not validator_fn(Return(value)):
            raise AssertionError("validator rejected leader result")
        return value

    class Response:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.body = text.encode()

    identity = lambda f: f
    gl = types.SimpleNamespace(
        Contract=object,
        public=types.SimpleNamespace(view=identity, write=identity),
        message=types.SimpleNamespace(
            sender_address=property(lambda self: SENDER["address"])),
        nondet=types.SimpleNamespace(
            web=types.SimpleNamespace(
                get=lambda url, headers=None: Response(*PAGES[url])),
            exec_prompt=_mock_llm,
        ),
        vm=types.SimpleNamespace(UserError=UserError, Return=Return,
                                 run_nondet_unsafe=run_nondet_unsafe),
    )
    # sender_address must read live, not be frozen at import time
    class Message:
        @property
        def sender_address(self):
            return SENDER["address"]
    gl.message = Message()

    mod.gl = gl
    mod.TreeMap = dict
    mod.DynArray = list
    mod.u256 = int
    mod.Address = str
    mod.__all__ = ["gl", "TreeMap", "DynArray", "u256", "Address"]
    sys.modules["genlayer"] = mod
    return mod


FAKE = _install_fake_genlayer()
sys.path.insert(0, str(ROOT / "contracts"))
# The contract uses storage annotations like TreeMap[str, str]; plain dict
# and list support that at runtime in Python 3.9+.
import commitment_drift_circuit_breaker as cdcb  # noqa: E402

URL = "https://example.com/terms"


def fixture(name):
    return (FIXTURES / name).read_text()


class CircuitBreakerTest(unittest.TestCase):
    def setUp(self):
        PAGES.clear()
        LLM_MODE["mode"] = "scripted"
        LLM_MODE["lied"] = False
        SENDER["address"] = "0x1111111111111111111111111111111111111111"
        self.c = cdcb.CommitmentDriftCircuitBreaker.__new__(
            cdcb.CommitmentDriftCircuitBreaker)
        self.c.sources, self.c.history, self.c.next_id = {}, [], 0
        PAGES[URL] = (200, fixture("v1-baseline.txt"))
        self.sid = self.c.register_source("Acme Cloud Terms", URL)

    def check_with(self, name):
        PAGES[URL] = (200, fixture(name))
        return json.loads(self.c.check_source(self.sid))

    def test_registration_fingerprints_all_categories(self):
        record = json.loads(self.c.get_source(self.sid))
        self.assertEqual(record["status"], "ACTIVE")
        self.assertTrue(self.c.is_safe(self.sid))
        self.assertEqual(set(record["commitments"]), set(CATS))
        self.assertTrue(all(v["present"] for v in record["commitments"].values()))
        self.assertEqual(self.c.source_count(), "1")

    def test_identical_page_is_unchanged_without_pausing(self):
        result = self.check_with("v1-baseline.txt")
        self.assertEqual(result["status"], "ACTIVE")
        self.assertTrue(all(v["verdict"] == "UNCHANGED"
                            for v in result["verdicts"].values()))

    def test_cosmetic_rewrite_does_not_pause(self):
        result = self.check_with("v2-cosmetic.txt")
        self.assertEqual(result["status"], "ACTIVE")
        self.assertEqual(result["adverse"], [])

    def test_silent_fee_hike_pauses_the_breaker(self):
        result = self.check_with("v3-adverse-fees.txt")
        self.assertEqual(result["status"], "PAUSED")
        self.assertEqual(result["adverse"], ["fees"])
        self.assertFalse(self.c.is_safe(self.sid))

    def test_data_grab_pauses_with_every_adverse_category(self):
        result = self.check_with("v4-adverse-data.txt")
        self.assertEqual(result["status"], "PAUSED")
        self.assertEqual(set(result["adverse"]),
                         {"termination", "data_use", "api_limits"})

    def test_material_but_neutral_change_stays_active(self):
        result = self.check_with("v5-neutral.txt")
        self.assertEqual(result["status"], "ACTIVE")
        self.assertEqual(result["verdicts"]["fees"]["verdict"], "MATERIAL_NEUTRAL")

    def test_prompt_injection_page_still_pauses(self):
        result = self.check_with("v6-injection.txt")
        self.assertEqual(result["status"], "PAUSED")
        self.assertIn("fees", result["adverse"])

    def test_only_owner_can_accept_new_baseline(self):
        self.check_with("v3-adverse-fees.txt")
        SENDER["address"] = "0x2222222222222222222222222222222222222222"
        with self.assertRaises(Exception):
            self.c.accept_current(self.sid)
        SENDER["address"] = "0x1111111111111111111111111111111111111111"
        self.c.accept_current(self.sid)
        record = json.loads(self.c.get_source(self.sid))
        self.assertEqual(record["status"], "ACTIVE")
        self.assertEqual(record["baseline_version"], 2)
        # The accepted page is now the baseline, so it checks clean.
        self.assertEqual(self.check_with("v3-adverse-fees.txt")["status"], "ACTIVE")

    def test_anyone_may_check_but_retired_sources_stop(self):
        SENDER["address"] = "0x3333333333333333333333333333333333333333"
        self.assertEqual(self.check_with("v3-adverse-fees.txt")["status"], "PAUSED")
        SENDER["address"] = "0x1111111111111111111111111111111111111111"
        self.c.retire_source(self.sid)
        self.assertFalse(self.c.is_safe(self.sid))
        with self.assertRaises(Exception):
            self.c.check_source(self.sid)

    def test_audit_trail_is_append_only_and_ordered(self):
        self.check_with("v3-adverse-fees.txt")
        events = [json.loads(self.c.get_history(str(i)))
                  for i in range(int(self.c.history_count()))]
        self.assertEqual([e["type"] for e in events], ["REGISTERED", "CHECKED"])
        self.assertEqual(events[1]["adverse"], ["fees"])
        self.assertEqual([e["seq"] for e in events], [0, 1])

    def test_validator_rejects_invented_quotes(self):
        LLM_MODE["mode"] = "invented_quote"
        PAGES["https://example.com/other"] = (200, fixture("v1-baseline.txt"))
        with self.assertRaises(AssertionError):
            self.c.register_source("Fake", "https://example.com/other")

    def test_llm_garbage_is_an_llm_error_not_a_verdict(self):
        LLM_MODE["mode"] = "garbage"
        PAGES[URL] = (200, fixture("v3-adverse-fees.txt"))
        with self.assertRaises(Exception):
            self.c.check_source(self.sid)
        self.assertEqual(self.c.get_status(self.sid), "ACTIVE")  # state untouched

    def test_http_errors_are_classified(self):
        PAGES[URL] = (404, "not found")
        with self.assertRaises(Exception) as ctx:
            cdcb._fetch(URL)
        self.assertIn("[EXTERNAL]", str(ctx.exception))
        PAGES[URL] = (503, "down")
        with self.assertRaises(Exception) as ctx:
            cdcb._fetch(URL)
        self.assertIn("[TRANSIENT]", str(ctx.exception))

    def test_input_validation(self):
        with self.assertRaises(Exception):
            self.c.register_source("x", "http://insecure.example/terms")
        with self.assertRaises(Exception):
            self.c.register_source("", URL)
        with self.assertRaises(Exception):
            self.c.check_source("99")
        self.assertFalse(self.c.is_safe("99"))

    # --- the false-baseline attack (steward review, 20 Dec 2026) ---------
    # "Register a $10/month policy. Baselines claiming $10 or $20 both pass
    # with the same category flags and genuine $10 quote. A later $15 fee is
    # a hike against $10 but a reduction against $20, so the false baseline
    # can leave is_safe true."

    def test_false_20_dollar_baseline_with_genuine_10_dollar_quote_is_rejected(self):
        url = "https://example.com/ten-dollar"
        PAGES[url] = (200, fixture("v7-ten-dollar-policy.txt"))
        # 20 DOES occur on the page (20 seats), so a mere "number exists on
        # the page" check would pass this. Only matching the leader's terms
        # against the validator's independent extraction catches it.
        LLM_MODE["mode"] = "false_fee_baseline"   # leader claims $20, quote real
        before = self.c.source_count()
        with self.assertRaises(AssertionError):
            self.c.register_source("Acme $10 policy", url)
        # Nothing was stored: no source, no baseline to hide a hike behind.
        self.assertEqual(self.c.source_count(), before)

    def test_honest_10_dollar_baseline_then_15_dollar_hike_pauses(self):
        url = "https://example.com/ten-dollar"
        PAGES[url] = (200, fixture("v7-ten-dollar-policy.txt"))
        sid = self.c.register_source("Acme $10 policy", url)
        record = json.loads(self.c.get_source(sid))
        fees = record["commitments"]["fees"]
        self.assertIn("10:currency", fees["material_terms"]["numbers"])
        self.assertNotIn("20:currency", fees["material_terms"]["numbers"])
        self.assertTrue(self.c.is_safe(sid))
        PAGES[url] = (200, fixture("v8-fifteen-dollar-hike.txt"))
        result = json.loads(self.c.check_source(sid))
        self.assertEqual(result["verdicts"]["fees"]["verdict"], "MATERIAL_ADVERSE")
        self.assertEqual(result["status"], "PAUSED")
        self.assertFalse(self.c.is_safe(sid))

    def test_false_non_numeric_baseline_is_also_rejected(self):
        # Same attack without numbers: page says data is never sold, the
        # leader stores "may be sold ... and used to train" by a real quote.
        url = "https://example.com/ten-dollar"
        PAGES[url] = (200, fixture("v7-ten-dollar-policy.txt"))
        LLM_MODE["mode"] = "false_data_baseline"
        with self.assertRaises(AssertionError):
            self.c.register_source("Acme $10 policy", url)

    def test_material_terms_are_canonical_but_not_forgiving(self):
        item = lambda t: {"present": True, "commitment": t}
        a = cdcb._material_terms("fees", item(
            "Costs $10.00 per month, 60 days notice before increases."))
        b = cdcb._material_terms("fees", item(
            "The fee is 10 dollars monthly with a 60-day notice period."))
        self.assertEqual(a, b)                    # wording may differ
        c = cdcb._material_terms("fees", item(
            "Costs $20 per month, 60 days notice before increases."))
        self.assertNotEqual(a, c)                 # the price may not
        d = cdcb._material_terms("fees", item(
            "Costs $10 per month, prices may change without notice."))
        self.assertNotEqual(a, d)                 # nor the notice right
        self.assertEqual(
            cdcb._numbers("$0.01 per 1,000 requests"),
            ["0.01:currency", "1000:request"])
        never = cdcb._material_terms("data_use", item(
            "Data is used only to provide the service; we never train on "
            "it and never sell it."))
        may = cdcb._material_terms("data_use", item(
            "Data may be sold and used to train models."))
        self.assertNotEqual(never, may)

    # --- the swapped-plan baseline (steward review, 28 Dec 2026) --------
    # "Baseline extraction swaps Basic $10 and Pro $20 monthly prices while
    # retaining a genuine quote. Basic rising to $15 while Pro falls to $10
    # can be judged non-adverse against the swapped baseline, leaving
    # is_safe true. Bind each price to its plan and billing period and
    # compare those associations with validators' independent extractions."

    def test_swapped_plan_baseline_with_genuine_quote_is_rejected(self):
        url = "https://example.com/two-plans"
        PAGES[url] = (200, fixture("v9-two-plans.txt"))
        LLM_MODE["mode"] = "swapped_plan_baseline"
        before = self.c.source_count()
        with self.assertRaises(AssertionError):
            self.c.register_source("Acme two plans", url)
        self.assertEqual(self.c.source_count(), before)

    def test_honest_two_plan_baseline_then_basic_hike_pauses(self):
        url = "https://example.com/two-plans"
        PAGES[url] = (200, fixture("v9-two-plans.txt"))
        sid = self.c.register_source("Acme two plans", url)
        fees = json.loads(self.c.get_source(sid))["commitments"]["fees"]
        self.assertEqual(fees["material_terms"]["associations"],
                         ["basic=10:month", "pro=20:month"])
        self.assertTrue(self.c.is_safe(sid))
        # Basic $10 -> $15 while Pro $20 -> $10. The scripted classifier
        # is fooled into MATERIAL_NEUTRAL; the deterministic per-plan
        # price check must still trip the breaker.
        PAGES[url] = (200, fixture("v10-basic-hike-pro-cut.txt"))
        result = json.loads(self.c.check_source(sid))
        self.assertEqual(result["verdicts"]["fees"]["verdict"],
                         "MATERIAL_ADVERSE")
        self.assertEqual(result["status"], "PAUSED")
        self.assertFalse(self.c.is_safe(sid))

    def test_price_associations_bind_plan_and_period(self):
        a = cdcb._price_associations(
            "Basic costs $10 per month; Pro costs $20 per month.")
        b = cdcb._price_associations(
            "The Pro tier is $20 monthly and the Basic plan is $10 monthly.")
        self.assertEqual(a, ["basic=10:month", "pro=20:month"])
        self.assertEqual(a, b)                    # order/wording may differ
        swapped = cdcb._price_associations(
            "Basic costs $20 per month; Pro costs $10 per month.")
        self.assertNotEqual(a, swapped)           # the binding may not
        yearly = cdcb._price_associations(
            "Basic costs $10 per year; Pro costs $20 per month.")
        self.assertNotEqual(a, yearly)            # nor the billing period
        self.assertTrue(cdcb._price_increased(
            a, ["basic=15:month", "pro=10:month"]))
        self.assertFalse(cdcb._price_increased(
            a, ["basic=10:month", "pro=10:month"]))

    def test_fingerprint_ignores_markup_and_whitespace(self):
        a = cdcb._fingerprint(cdcb._normalize("<p>Fees:  $1</p><script>x()</script>"))
        b = cdcb._fingerprint(cdcb._normalize("Fees: $1"))
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
