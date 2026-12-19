# Live deployment — GenLayer Studionet

- **Network:** stable Studionet, chain 61999
- **Contract:** `0xB65B6741fd27546De6556fA88B416e42291A6cDC`
- **Studio:** https://studio.genlayer.com/?import-contract=0xB65B6741fd27546De6556fA88B416e42291A6cDC
- **Explorer:** https://explorer-studio.genlayer.com/address/0xB65B6741fd27546De6556fA88B416e42291A6cDC
- **Deployer:** `0x991554867784252e8fB49D253a6C58752c185178` (Studio testnet account)

## Exercised end to end (19 Dec 2026)

| Step | Transaction | Result |
|---|---|---|
| Deploy | `0x22aec5d23f80e16871b000dbde50b6c578ed7dfb2d405f1723822bec44c6882f` | finalized, `FINISHED_WITH_RETURN` |
| `register_source` on `fixtures/live-terms.txt` (v1 terms) | `0x70f385cabd7bd66eb3007abb437b2e3538826c81359c8c741508c997403578db` | all five commitments fingerprinted with verbatim quotes, status `ACTIVE`, `is_safe = true` |
| `check_source` (page still identical) | `0x828fae338e792088d1fa477c921203f2c0ceeb3cc216cd24ed76dfd5d18cb11f` | every category `UNCHANGED` |
| Live fixture changed to the v3 terms: price $0.01 -> $0.04 per 1,000 requests, 60-day notice removed | (git commit) | — |
| `check_source` after the drift | `0x393a88ecdb7c9b4205d286e95c63c5e620aad175460dc240a2914af4ef24776a` | `fees: MATERIAL_ADVERSE`, other four categories `UNCHANGED`, status **`PAUSED`**, `is_safe = false` |

The consensus reason stored on-chain for fees: "The price increased from
$0.01 to $0.04 per 1,000 requests, and the 60-day price-increase notice
protection was removed."

Note: web fetches can be cached upstream for a few minutes, which is why the
first check after the fixture change still saw the old page. That is visible
in the audit trail rather than hidden.
