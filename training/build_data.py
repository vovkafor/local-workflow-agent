"""Synthetic extraction data with template-family splits fixed before training."""

import hashlib
import itertools
import json
import random
import sys
from pathlib import Path

from workflow_agent.models import EXTRACTION_SYSTEM

TEMPLATES = {
    "train": [
        "Please {verb} my unit at postcode {postcode}. {priority}",
        "Service: {service}. Postcode: {postcode}. {priority}",
        "I need a {service} visit in {postcode}. {priority}",
        "Can you arrange {service}? My postcode is {postcode}. {priority}",
    ],
    "valid": [
        "The job is {service}; location postcode {postcode}; {priority}",
        "For postcode {postcode}, please book {service}. {priority}",
    ],
    "test": [
        "Location {postcode}. What I require is {service}. {priority}",
        "Regarding my unit: {verb}. The address uses {postcode}. {priority}",
    ],
}


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "training/data")
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(20261202)
    manifests = {}
    seen: set[str] = set()
    for split, templates in TEMPLATES.items():
        examples = []
        # Non-overlapping postcode ranges add content separation to family separation.
        start = {"train": 10000, "valid": 30000, "test": 50000}[split]
        services = [("installation", "install a new unit"), ("repair", "repair the unit"), ("inspection", "inspect the unit"), (None, "help with an unspecified service")]
        count = {"train": 12, "valid": 4, "test": 4}[split]
        for template_index, template in enumerate(templates):
            for service_index, ((service, verb), urgent, i) in enumerate(itertools.product(services, (False, True), range(count))):
                missing = i % 4 == 0
                postcode = None if missing else str(start + template_index * 1000 + service_index)
                text = template.format(verb=verb, service=service or "unspecified service",
                    postcode=postcode or "not provided", priority="This is urgent." if urgent else "Routine priority.")
                expected = {"service": service, "postcode": postcode, "urgency": "urgent" if urgent else "routine",
                            "needs_clarification": service is None or postcode is None}
                if text in seen:
                    continue
                seen.add(text)
                examples.append({"family": f"{split}-{template_index}", "messages": [
                    {"role": "system", "content": EXTRACTION_SYSTEM}, {"role": "user", "content": text},
                    {"role": "assistant", "content": json.dumps(expected, separators=(",", ":"))}]})
        rng.shuffle(examples)
        path = out / f"{split}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in examples))
        manifests[split] = {"count": len(examples), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "families": [f"{split}-{i}" for i in range(len(templates))]}
    manifest = {"version": 1, "seed": 20261202, "source": "Synthetic templates authored for this repository; no customer data",
                "license": "Apache-2.0", "split_policy": "Disjoint template families and postcode ranges; exact duplicates removed globally",
                "limitations": "Shared vocabulary and synthetic grammar; not evidence of performance on real customers", "splits": manifests}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
