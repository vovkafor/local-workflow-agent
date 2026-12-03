# Architecture and guarantees

## A bounded agent with an explicit execution contract

The planner interprets natural language and selects a supported workflow and record scope. A deterministic compiler turns that intent into a typed DAG. Each selected record has observe → extract → propose → write → verify dependencies; independent records form separate branches. This release does not ask a model to invent executable code or arbitrary tool sequences.

`contracts.py` validates model output, unique node IDs, references, acyclicity and complete tool chains. `workflows.py` contains business-specific extraction and policies. Both workflow packs use the same lifecycle and executor in `engine.py`. A new integration needs a pack, typed schema, permitted tool implementation and independent evaluation cases; the site connector is specific to the synthetic Northstar app.

LangGraph manages the durable lifecycle:

```mermaid
stateDiagram-v2
    [*] --> ReviewPlan
    ReviewPlan --> Prepare: approve plan hash
    ReviewPlan --> Rejected: reject
    Prepare --> ReviewChanges
    ReviewChanges --> Execute: approve proposal hash
    ReviewChanges --> Rejected: reject
    Execute --> Verify
    Verify --> Completed
    Execute --> Blocked: stale or uncertain outcome
    Blocked --> Execute: operator resumes after resolution
```

The diagram simplifies error paths: planning can fail, preparation and verification can block, and a retry may fail again. Errors never count as completed work.

## Persistence boundaries

| State | Storage | Purpose |
| --- | --- | --- |
| Workflow checkpoints | `checkpoints.sqlite` | LangGraph node state and review interrupts; synchronous durability |
| Agent evidence | `agent.sqlite` | Run metadata, node outputs, approval hashes, ordered events and operation ledger |
| Website records | `site.sqlite` | Synthetic business records, versions and durable write receipts |
| Authorization key | `site.key`, mode 0600 | Bind a fixture write to its approved payload |
| Model weights and adapter | Local model directory | Inference, separate from workflow state |

SQLite transactions and a process-level POSIX file lock serialize workers and operator decisions. This is a single-host, single-active-worker implementation. It is not a distributed queue or a multi-user hosted service. Reads and branches are represented independently, but execution is serial in v0.1 to keep resource use and recovery behavior explicit.

## Two approvals

The first approval binds the compiled plan hash and permits preparation. The second binds the plan hash plus all exact proposals: targets, expected record versions, previous field values, proposed field values and evidence. A changed plan or proposal cannot reuse an old approval. The synthetic website verifies an HMAC authorization bound to each operation payload and checks record versions inside the same transaction that writes the record.

The console runs on loopback, rejects unrecognized hosts and cross-origin writes, and requires a custom operator header for decision endpoints. This prevents ordinary cross-site request submission and DNS rebinding; it is not user authentication. Other local processes and anyone with access to the state directory are inside the trust boundary. Do not expose this server to an untrusted network.

## Crash after a website write

1. Persist the exact operation payload in the agent ledger before dispatch.
2. Apply it through the browser. The fixture site atomically updates the versioned record and saves a receipt keyed by operation ID.
3. Persist the receipt in the agent ledger, then save the completed write node.
4. Verify record state through the read-only inspection API, independently of model assertions and browser feedback.

If the worker dies between steps 2 and 3, its next execution checks the site's receipt. A matching receipt means reconcile, not submit again. Reusing an operation ID with another payload is rejected. The integration test uses an actual subprocess exit with code 86, not an exception caught in the same process.

The strong duplicate guarantee depends on the fixture app's idempotency and record-version contract. It does not transfer automatically to other websites. For a target without reliable receipts, an unknown write outcome must stop for operator reconciliation. External changes after a write may cause final verification to fail; they are never overwritten merely to make the report green. This release offers no multi-record atomic transaction or automatic compensation: earlier approved writes may remain if a later step blocks.

## Model behavior and limits

The local planner calls a loopback Ollama endpoint with a JSON schema. Routed request extraction uses an isolated MLX process, optionally loading the trained adapter. `single` strategy uses the planner model for extraction too. Failed, timed-out and invalid outputs stop the affected run; there is no silent fixture fallback and no automatic model failover in v0.1. At most 30 model attempts are admitted per run, with bounded output and request timeouts.

Each role's calls, model configuration, duration, available token counts and errors are recorded. The routed extractor reports MLX allocation counters; its subprocess exits after each call. Ollama calls use `keep_alive=0` to bound idle residency. This trades repeated load overhead for predictable memory lifecycle and is included in cold-run timings.

Grounding checks reject extracted postcodes not present in source and service types without a supported English cue. These narrow checks are not general semantic verification. The service policy and drafts are deterministic; a generative model does not decide permissions or eligibility. The catalog pack uses deterministic normalization because that task does not need a second LLM call.

Page content is untrusted data. The model cannot add tools, targets or permission scopes. Adversarial fixture tests check these boundaries, not universal resistance of a real model to prompt injection. All demo records are synthetic. Drafts are saved locally and never sent to customers.

## Verification modes

- **Fixture + HTTP:** quick engine and failure tests; model calls and browser behavior are simulated/replaced explicitly.
- **Fixture + Playwright:** real browser reads/writes and process recovery, deterministic model responses. Tests runtime reliability, not LLM quality.
- **Local + Playwright:** real local models and browser actions. Required before claiming a model-backed agent demonstration.
- **MLX extraction evaluation:** component comparison on a frozen synthetic test subset. It does not measure unrestricted website automation or customer-data generalization.

The report's mode and transport are part of its identity. No metric from a fixture run should be presented as LLM task success.
