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
LLM_MODE = {"mode": "scripted"}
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
        return {
            c: {"present": True, "commitment": _quote_for(page, c),
                "quote": _quote_for(page, c)}
            for c in CATS
        }
    # Scripted classification keyed to the fixture pages.
    verdicts = {c: "UNCHANGED" for c in CATS}
    if "one cent" in page:                                   # v2 cosmetic
        verdicts = {c: "COSMETIC" for c in CATS}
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

    def test_fingerprint_ignores_markup_and_whitespace(self):
        a = cdcb._fingerprint(cdcb._normalize("<p>Fees:  $1</p><script>x()</script>"))
        b = cdcb._fingerprint(cdcb._normalize("Fees: $1"))
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
