// Deploy to stable GenLayer Studionet (61999). Free: no real funds.
// Usage: GENLAYER_PRIVATE_KEY=0x... node scripts/deploy.mjs
// Without a key, a throwaway Studio account is created for the deploy.
import { readFileSync } from "node:fs";
import { createClient, createAccount, generatePrivateKey, isSuccessful } from "genlayer-js";
import { studionet } from "genlayer-js/chains";

const account = createAccount(process.env.GENLAYER_PRIVATE_KEY || generatePrivateKey());
const client = createClient({ chain: studionet, account });
const code = new Uint8Array(
  readFileSync(new URL("../contracts/commitment_drift_circuit_breaker.py", import.meta.url)),
);
console.log("deployer", account.address);
console.log("schema methods", Object.keys((await client.getContractSchemaForCode(code)).methods));
// Current Studionet requires fee fields; Studio credits any shortfall,
// so this is still free testnet GEN, never real funds.
const estimate = await client.estimateTransactionFees();
const fees = { distribution: estimate.distribution, feeValue: estimate.feeValue };
const hash = await client.deployContract({ code, args: [], fees });
console.log("deploy tx", hash);
const tx = await client.waitForFinalization({ hash });
if (!isSuccessful(tx)) throw new Error(`deploy failed: ${tx.statusName} ${tx.txExecutionResultName}`);
const address = tx.txDataDecoded?.contractAddress ?? tx.recipient;
console.log("contract", address);
console.log("studio", `https://studio.genlayer.com/?import-contract=${address}`);
console.log("explorer", `https://explorer-studio.genlayer.com/address/${address}`);
