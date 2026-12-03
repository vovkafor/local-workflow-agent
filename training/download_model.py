"""Download the licensed base model and record the exact source revision."""

import json
import hashlib
from pathlib import Path


def main() -> None:
    from huggingface_hub import HfApi, snapshot_download

    repo = "mlx-community/Qwen2.5-0.5B-Instruct-4bit"
    revision = "a5339a4131f135d0fdc6a5c8b5bbed2753bbe0f3"
    info = HfApi().model_info(repo, revision=revision, files_metadata=True)
    path = Path("models/extractor")
    snapshot_download(repo, revision=revision, local_dir=str(path),
                      allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "LICENSE", "README.md"])
    expected = next(f.lfs.sha256 for f in info.siblings if f.rfilename == "model.safetensors")
    actual = hashlib.sha256()
    with (path / "model.safetensors").open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            actual.update(block)
    if actual.hexdigest() != expected:
        raise ValueError("Base model weights do not match the pinned source hash")
    (path / "source.json").write_text(json.dumps({"repository": repo, "revision": revision,
        "base_repository": "Qwen/Qwen2.5-0.5B-Instruct", "quantization": "4-bit MLX",
        "weights_sha256": expected, "license": "Apache-2.0"}, indent=2))
    print((path / "source.json").read_text())


if __name__ == "__main__":
    main()
