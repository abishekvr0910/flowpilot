"""Copy the licence notices of every Python package in the built app into licenses/python/.

Reads PyInstaller's own build records (build/flowpilot/*.toc), so the notices match the
packages that are really bundled. Run it after PyInstaller and before packaging:

    python -X utf8 scripts/collect_license_notices.py          # rewrite the notices
    python -X utf8 scripts/collect_license_notices.py --check  # exit 1 if they are out of date

Native libraries are not covered here; their notices are kept by hand in licenses/native/.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "flowpilot"
OUT = ROOT / "licenses" / "python"
TOC_FILES = ("PYZ-00.toc", "PKG-00.toc", "COLLECT-00.toc")
NOTICE_NAME = re.compile(r"^(licen[cs]e|copying|notice|thirdpartynotices)[^/]*$", re.IGNORECASE)
# Qt for Python is covered by licenses/qt/ (LGPL-3.0); its wheels carry only the commercial terms.
COVERED_ELSEWHERE = re.compile(r"^(pyside6|shiboken6)", re.IGNORECASE)
# These wheels contain no licence file; upstream copies are kept by hand next to the manifest.
KEPT_BY_HAND = {"ctranslate2": "CTranslate2-LICENSE.txt", "tokenizers": "Tokenizers-LICENSE.txt"}

Notices = Dict[str, Tuple[metadata.Distribution, List[Tuple[str, Path]]]]


def toc_sources(node: object) -> Iterator[Path]:
    """Yield the source path of every (name, source, type) entry in a PyInstaller TOC."""
    if not isinstance(node, (list, tuple)):
        return
    if len(node) == 3 and all(isinstance(x, (str, type(None))) for x in node):
        if node[1]:
            yield Path(node[1]).resolve()
        return
    for child in node:
        yield from toc_sources(child)


def bundled_distributions(build: Path) -> List[metadata.Distribution]:
    sources = set()
    for name in TOC_FILES:
        path = build / name
        if not path.is_file():
            raise FileNotFoundError(f"{path} is missing; run PyInstaller first")
        sources.update(toc_sources(ast.literal_eval(path.read_text(encoding="utf-8"))))
    found = {}
    for dist in metadata.distributions():
        if any(Path(dist.locate_file(f)).resolve() in sources for f in dist.files or []):
            found[normalized(dist.metadata["Name"])] = dist
    return [found[k] for k in sorted(found)]


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def notice_files(dist: metadata.Distribution) -> List[Tuple[str, Path]]:
    """(relative output name, source path) for each notice in a wheel, vendored packages included."""
    result: Dict[str, Path] = {}
    for item in dist.files or []:
        source = Path(dist.locate_file(item))
        if not NOTICE_NAME.match(item.name) or item.suffix in (".py", ".pyc") or not source.is_file():
            continue
        parts = list(item.parts)
        if parts[0].endswith(".dist-info"):
            parts = parts[2:] if parts[1] == "licenses" else parts[1:]
        name = "/".join(parts)
        if name in result and result[name].read_bytes() != source.read_bytes():
            raise RuntimeError(f"Two different notices would be written to {name}: {result[name]} and {source}")
        result.setdefault(name, source)
    return sorted(result.items())


def collect(build: Path) -> Notices:
    result: Notices = {}
    missing = []
    for dist in bundled_distributions(build):
        name = normalized(dist.metadata["Name"])
        if COVERED_ELSEWHERE.match(name) or name in KEPT_BY_HAND:
            continue
        files = notice_files(dist)
        if not files:
            missing.append(f"{name} {dist.version}")
        result[f"{name}-{dist.version}"] = (dist, files)
    if missing:
        raise RuntimeError("No licence file in the wheel of: " + ", ".join(missing))
    return result


def license_expression(dist: metadata.Distribution) -> str:
    expression = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
    return expression.strip().splitlines()[0][:120] if expression.strip() else "see notice file"


def manifest_entries(notices: Notices) -> List[dict]:
    return [
        {
            "package": folder[: -len(dist.version) - 1],
            "version": dist.version,
            "license_expression": license_expression(dist),
            "notice_file": f"licenses/python/{folder}/{name}",
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        for folder, (dist, files) in notices.items()
        for name, source in files
    ]


def write(notices: Notices, out: Path) -> None:
    for old in out.iterdir():
        if old.is_dir():
            shutil.rmtree(old)
    for folder, (_, files) in notices.items():
        for name, source in files:
            target = out / folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    text = json.dumps(manifest_entries(notices), indent=2) + "\n"
    (out / "MANIFEST.json").write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare only; change nothing")
    args = parser.parse_args()
    notices = collect(BUILD)
    if args.check:
        current = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
        if current != manifest_entries(notices):
            print("licenses/python/ does not match the built app; run scripts/collect_license_notices.py")
            return 1
        print(f"licenses/python/ matches the built app ({len(notices)} packages)")
        return 0
    write(notices, OUT)
    print(f"Wrote notices for {len(notices)} bundled packages to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
