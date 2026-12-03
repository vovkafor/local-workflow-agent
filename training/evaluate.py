"""One frozen test pass. No response repair or discarded invalid samples."""

import argparse
import json
import platform
import statistics
import time
from pathlib import Path

from workflow_agent.contracts import Extraction
from workflow_agent.models import fixture_extract


def interval(success: int, n: int) -> list[float]:
    z = 1.96
    p = success / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** .5) / denominator
    return [round(center - half, 4), round(center + half, 4)]


def main() -> None:
    import mlx.core as mx
    from mlx_lm import generate, load
    from mlx_lm.sample_utils import make_sampler

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="reports/training-evaluation.json")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--split", choices=("valid", "test"), default="test")
    parser.add_argument("--shots", type=int, choices=(4, 8), default=8)
    parser.add_argument("--variants", nargs="+", choices=("rules", "base", "few-shot", "lora"), default=["rules", "base", "few-shot", "lora"])
    args = parser.parse_args()
    test = [json.loads(line) for line in Path(f"training/data/{args.split}.jsonl").read_text().splitlines()][:args.limit]
    train = [json.loads(line) for line in Path("training/data/train.jsonl").read_text().splitlines()]
    # Fixed examples selected by label from training data, never from test errors.
    demos = []
    for service in ("installation", "repair", "inspection", None):
        for missing in ([False, True] if args.shots == 8 else [False]):
            demo = next(r for r in train if json.loads(r["messages"][-1]["content"])["service"] == service
                        and (json.loads(r["messages"][-1]["content"])["postcode"] is None) == missing)
            demos.extend(demo["messages"][1:])
    reports = []
    for variant in args.variants:
        mx.reset_peak_memory()
        if variant != "rules":
            model, tokenizer = load("models/extractor", adapter_path="training/adapters/extractor" if variant == "lora" else None)
        rows = []
        for i, row in enumerate(test):
            messages = row["messages"][:1] + (demos if variant == "few-shot" else []) + row["messages"][1:2]
            start = time.perf_counter()
            if variant == "rules":
                text = fixture_extract(row["messages"][1]["content"]).model_dump_json()
            else:
                prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
                text = generate(model, tokenizer, prompt=prompt, max_tokens=160, sampler=make_sampler(temp=0), verbose=False)
            expected = json.loads(row["messages"][-1]["content"])
            try:
                actual = Extraction.model_validate_json(text).model_dump()
            except ValueError:
                actual = None
            rows.append({"index": i, "family": row["family"], "input": row["messages"][1]["content"],
                "expected": expected, "actual": actual, "raw": text, "valid": actual is not None,
                "correct": actual == expected, "seconds": time.perf_counter() - start})
        correct = sum(r["correct"] for r in rows)
        valid = sum(r["valid"] for r in rows)
        fields = {key: sum(r["actual"] is not None and r["actual"][key] == r["expected"][key] for r in rows) / len(rows) for key in ("service", "postcode", "urgency", "needs_clarification")}
        tp = sum(r["actual"] is not None and r["actual"][key] == r["expected"][key] for r in rows for key in fields)
        predicted = valid * len(fields)
        expected_count = len(rows) * len(fields)
        field_precision = tp / predicted if predicted else 0
        field_recall = tp / expected_count
        field_f1 = 2 * field_precision * field_recall / (field_precision + field_recall) if field_precision + field_recall else 0
        clarify_tp = sum(r["actual"] is not None and r["actual"]["needs_clarification"] and r["expected"]["needs_clarification"] for r in rows)
        clarify_pred = sum(r["actual"] is not None and r["actual"]["needs_clarification"] for r in rows)
        clarify_gold = sum(r["expected"]["needs_clarification"] for r in rows)
        times = sorted(r["seconds"] for r in rows)
        report = {"variant": variant, "backend": "deterministic-rules" if variant == "rules" else "mlx-inference", "count": len(rows), "correct": correct, "schema_valid": valid,
            "exact_match": correct / len(rows), "exact_match_95ci": interval(correct, len(rows)),
            "field_accuracy": fields, "micro_field_f1": field_f1,
            "clarification_precision": clarify_tp / clarify_pred if clarify_pred else 0,
            "clarification_recall": clarify_tp / clarify_gold if clarify_gold else 0,
            "p50_seconds": statistics.median(times), "p95_seconds": times[min(len(times)-1, int(.95*len(times)))],
            "mlx_peak_bytes": mx.get_peak_memory(), "rows": rows}
        reports.append(report)
        if variant != "rules":
            del model, tokenizer
        mx.clear_cache()
        print(json.dumps({k: v for k, v in report.items() if k != "rows"}), flush=True)
    output = {"mode": "live-local-mlx", "hardware": platform.platform(), "model": json.loads(Path("models/extractor/source.json").read_text()),
        "dataset": json.loads(Path("training/data/manifest.json").read_text()), "max_tokens": 160, "temperature": 0,
        "repair_attempts": 0, "evaluation_split": args.split, "few_shot_examples": args.shots,
        "selection": f"First {args.limit} rows after fixed seeded shuffle; no test-based tuning", "variants": reports}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
