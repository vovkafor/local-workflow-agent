"""One isolated model lifetime per extraction; stdin/stdout are JSON."""

import json
import sys
import time


def main() -> None:
    import mlx.core as mx
    from mlx_lm import generate, load
    from mlx_lm.sample_utils import make_sampler

    request = json.load(sys.stdin)
    start = time.perf_counter()
    loaded = load(request["model"], adapter_path=request.get("adapter"))
    model, tokenizer = loaded[0], loaded[1]
    prompt = tokenizer.apply_chat_template([
        {"role": "system", "content": request["system"]},
        {"role": "user", "content": request["text"]}], tokenize=False, add_generation_prompt=True)
    result = generate(model, tokenizer, prompt=prompt, max_tokens=160, sampler=make_sampler(temp=0), verbose=False)
    print(json.dumps({"text": result, "metrics": {"worker_seconds": time.perf_counter() - start,
        "mlx_peak_bytes": mx.get_peak_memory(), "mlx_active_bytes": mx.get_active_memory()}}))


if __name__ == "__main__":
    main()
