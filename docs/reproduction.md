# Run and reproduce

Use Python 3.12+ on macOS or Linux. The POSIX worker lock is not supported on native Windows; use WSL or the container. Runtime and browser tests do not require model weights or paid API keys.

## Console and synthetic site

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
python -m playwright install chromium
python -m workflow_agent serve
```

Open `http://127.0.0.1:8765`. The console starts in **Deterministic fixture** mode, visibly labeled as no LLM. Select either workflow, create a plan, approve the scope, inspect Proposed changes, and approve the exact diff. Results link to real records in the local fixture site. Every run needs its own review; nothing is sent to external services.

For a separate workspace, set the global argument before the subcommand:

```sh
python -m workflow_agent --state .runtime/my-workspace serve --port 8770
```

Do not delete state to recover a run. Keep the same directory and site URL. A new state directory is a separate synthetic site, not a migration or recovery.

## Failure demo and tests

```sh
python scripts/run_demo.py --out reports/local/demo-fixture.json
python -m pytest -q
python -m mypy src/workflow_agent
```

The demo starts its own temporary local server, automates approvals on synthetic data, exits a real worker after the site accepts a write, and resumes from the same state. It requires Chromium but no LLM. The JSON report survives; its temporary website is removed on exit.

The recovery suite covers ten failure positions twice with fresh run IDs; these are repeated runs, not different randomized model seeds. The browser test separately covers crash-after-write. CI is defined in `.github/workflows/ci.yml`; local success does not imply the workflow has run on GitHub.

## Local inference

Install Ollama and obtain the planner model:

```sh
ollama pull qwen2.5:1.5b
```

On Apple Silicon, add MLX and obtain the extraction base model:

```sh
pip install -r requirements-training.lock
python training/download_model.py
```

Set `EXTRACTOR_ADAPTER=training/adapters` after training an adapter with the recipe below. An unset value uses the base model. `EXTRACTOR_MODEL` can point to a compatible local directory. Model paths are resolved from the current working directory. The default planner is `qwen2.5:1.5b` and can be overridden with `PLANNER_MODEL`. `OLLAMA_URL` accepts an HTTP loopback IP literal and defaults to `http://127.0.0.1:11434`.

Start `python -m workflow_agent serve --mode local`, or select **Local models** in the console. The routed configuration needs both Ollama and MLX. For a live single-model run on another Ollama-compatible host, use the CLI with `--strategy single`:

```sh
python -m workflow_agent create 'Review requests REQ-1041 only' --mode local --strategy single
```

Its JSON returns a run ID and plan hash. Review the plan before the first approval, then review proposals before approving their hash:

```sh
python -m workflow_agent advance RUN_ID --approve PLAN_HASH
python -m workflow_agent status RUN_ID
python -m workflow_agent advance RUN_ID --approve PROPOSAL_HASH
```

For the routed crash demo with the included checkpoint:

```sh
EXTRACTOR_ADAPTER=training/adapters python scripts/run_demo.py --mode local --out reports/local/routed-recovery.json
```

`--reject HASH` rejects a pending review. `advance RUN_ID` without a decision resumes interrupted work only if no review is pending. A stale approval or changed record blocks the write; create and review a new plan rather than editing the stored hash. `--fault after_write` is an explicit test switch on `advance`, intended only for the synthetic site.

## Train and evaluate the extractor

```sh
python training/build_data.py
mlx_lm.lora --config training/lora.yaml
python training/evaluate.py --split test --limit 40 --shots 8 --out reports/local/extraction.json
```

Training uses 320 synthetic examples, eight adapted layers, rank eight, batch size two, 120 iterations and a fixed seed. The generator writes train/valid/test manifests and hashes; splits use different sentence template families and postcode ranges. The scored subset is the first 40 test rows after a fixed shuffle. It is selected before inference and never used for checkpoint/prompt selection.

The evaluator compares deterministic extraction rules, the base model, eight-example few-shot and the final LoRA checkpoint. MLX inference uses temperature zero, a 160-token cap and no JSON repair. Invalid outputs count as failures. Reports include exact-match counts, Wilson intervals, field scores, clarification precision/recall, raw outputs and timings.

## End-to-end comparison

Start a separate fixture site in a new state directory and matching port, then run the evaluator against it:

```sh
python -m workflow_agent --state .runtime/eval-fixture serve --port 8766
# In another terminal, with the same virtual environment:
python scripts/evaluate_workflows.py --state .runtime/eval-fixture --site http://127.0.0.1:8766 --out reports/local/workflows-fixture.json
```

For real model evaluation, use `--mode local`; compare `--strategy routed` and `--strategy single`. Use a fresh state directory per evaluation: task IDs are fixed, and old receipts intentionally conflict with reused IDs. Set `EXTRACTOR_ADAPTER` before the routed run to measure the trained adapter. Each report records mode, transport, strategy and per-task evidence. The suite contains 20 request tasks and 20 catalog tasks, with predeclared targets of 36/40 overall and 18/20 per workflow.

The evaluator seeds synthetic input records directly into the test application's database, performs changes through Playwright, and scores actual final state and receipt count against independently authored expected outputs. This is not an evaluation against third-party live websites.

## Memory and container

```sh
python scripts/profile_memory.py
docker build -t local-workflow-agent .
docker run --rm local-workflow-agent
```

The memory script needs local Ollama and the planner weights. It records three idle/load/unload trials from `/api/ps` and process RSS separately. Phase snapshots do not measure a continuous execution peak. MLX's own peak allocation is recorded separately in extraction/training outputs; Apple unified memory is not additive to RSS.

The container's default command is the synthetic browser recovery demo. It needs no model or inference network once built. Container build requires network for packages and Chromium. The host console is a separate local process; the container does not expose a public web service.
