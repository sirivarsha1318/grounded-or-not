"""Loading the small JSON case files in examples/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def load_case(path: str | Path) -> Dict:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if "reference_file" in data:
        data["reference"] = (path.parent / data["reference_file"]).read_text(encoding="utf-8")
    for key in ("name", "reference", "answer"):
        if key not in data:
            raise ValueError(f"{path}: case file is missing '{key}'")
    data.setdefault("expected", [])
    data.setdefault("aliases", {})
    data["path"] = str(path)
    return data


def load_all(directory: str | Path = EXAMPLES_DIR) -> List[Dict]:
    return [load_case(p) for p in sorted(Path(directory).glob("*.json"))]
