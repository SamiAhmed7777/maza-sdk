#!/usr/bin/env python3
"""Check the README's Python snippets and the JavaScript examples.

Run from anywhere:
    python3 scripts/check_readme.py

This is a syntax check, not an integration test. The payment/wallet examples
are exercised separately against local mock MazaPay and a live read-only
indexer; their evidence is not required for this check.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", readme, re.DOTALL)
    if not blocks:
        print("no Python snippets found", file=sys.stderr)
        return 1
    for index, block in enumerate(blocks, 1):
        try:
            ast.parse(block)
        except SyntaxError as exc:
            print(f"Python snippet {index} is invalid: {exc}", file=sys.stderr)
            return 1
        print(f"PYTHON_SNIPPET_{index}_OK")

    examples = sorted((ROOT / "examples").glob("*.mjs"))
    for example in examples:
        result = subprocess.run(
            ["node", "--check", str(example)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(result.stderr, file=sys.stderr)
            return result.returncode
        print(f"JS_EXAMPLE_OK {example.name}")

    print(f"README_SNIPPETS_OK python={len(blocks)} js={len(examples)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
