# Local Workflow Agent

**English** · [Українська](README.uk.md) · [Русский](README.ru.md)

**Approve exact website changes, then watch a local agent recover from an interrupted write.**

[**Interactive demo →**](https://vovkafor.github.io/routine-studio/showcase/?project=local-workflow-agent&lang=en) · [Video walkthrough](docs/media/recovery.webm) · [Run locally](#run-locally)

## Why I built it

I was interested in the point where an agent stops suggesting actions and starts changing records. A useful operator needs to see the exact edits first and know what happened if the worker stops halfway through. I built a local workflow with two approvals, versioned writes and receipts so I could demonstrate both points.

| **4 verified** | **1 reconciled** | **2 approvals** |
| --- | --- | --- |
| Records in recovery demo | Interrupted write | Plan and exact changes |

[![Annotated recovery sequence from the approved plan to the verified write](docs/images/recovery.svg)](https://vovkafor.github.io/routine-studio/showcase/?project=local-workflow-agent&lang=en)

[Measurement evidence](reports/memory.svg)

## Results at a glance

![Ollama model memory](docs/portfolio-evidence.en.svg)

## What to look for

Give the agent a batch of service requests. Approve the plan, review the exact before/after values, and approve the writes. In the demo, the worker stops just after the website saves an update. A new worker checks the site’s receipt and continues without writing the same change again.

## How it works

Task → validated plan → approve scope → review proposed changes → apply → reconcile and verify.

```mermaid
flowchart LR
    A[Task + permitted workflows] --> B[Local planner]
    B --> C[Compile and validate DAG]
    C --> D[Approve scope]
    D --> E[Extract facts and propose changes]
    E --> F[Approve exact diff]
    F --> G[Browser actions]
    G <--> H[Operation ledger + site receipts]
    H --> I[Reconcile after interruption]
    G --> J[Independent state verification]
    I --> J
```

## Where it helps

Use this pattern for internal tools where an operator must see what will change and be able to verify what actually happened.

## What I verified

The recorded two-model run verified **4 records** and reconciled **1 write** after a crash. This guarantee relies on the demo site’s receipt and version contract. The deterministic walkthrough runs without model weights.

[Architecture](docs/architecture.md) · [Memory profile](reports/memory.svg)

## Project walkthrough

[Video walkthrough](docs/media/recovery.webm) · [Interactive demo](https://vovkafor.github.io/routine-studio/showcase/?project=local-workflow-agent&lang=en)

## Run locally

Python 3.12+, macOS or Linux. Open http://127.0.0.1:8765. The fixture mode uses the full executor and synthetic site without LLM weights. The reproduction guide explains the local planner, extractor and LoRA training.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
python -m playwright install chromium
python -m workflow_agent serve
```

## Reproduce the checks

```sh
python -m pytest -q
python scripts/run_demo.py --out reports/local/demo.json
```

## How to interpret the results

The executor supports two registered workflows, one local operator and one active worker. Recovery uses the target’s version and receipt. Rules and LoRA matched 40/40 on the synthetic extraction set; the local model comparison showed no end-to-end accuracy gain.

[Technical guide](docs/reproduction.md)
