"""Fetch pinned public E5 files once. KnowledgeQL itself does not download models."""

import hashlib
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
FILES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
}


def download(directory: Path):
    for name, expected in FILES.items():
        path = directory / name
        if path.exists():
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                    continue
            raise ValueError(f"Unexpected contents at {path}. Choose a fresh directory.")
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{REVISION}/{name}"
        digest = hashlib.sha256()
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
            with urlopen(url, timeout=120) as response:
                while chunk := response.read(1024 * 1024):
                    digest.update(chunk)
                    tmp.write(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f"Checksum mismatch for {name}")
            tmp.close()
            Path(tmp.name).replace(path)


if __name__ == "__main__":
    download(Path(sys.argv[1] if len(sys.argv) > 1 else ".venv/e5"))
