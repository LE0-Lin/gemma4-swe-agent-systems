"""Static pre-flight validator & deterministic ZIP packager for ADK SequentialAgent bundles.

Catches two subtle runtime traps in `google-adk 1.36.1` before spending 4xL4 GPU quota:
1. Unquoted colons inside `description` fields (`yaml.scanner.ScannerError`) while supporting `!include` tags.
2. Unintended `{identifier}` braces inside Markdown prompts that ADK treats as missing session-state keys.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

import yaml

ALLOWED_STATE_PLACEHOLDERS = {"problem_description", "hints?", "solver_report?"}


class _ADKIncludeLoader(yaml.SafeLoader):
    pass


_ADKIncludeLoader.add_constructor(
    "!include", lambda loader, node: loader.construct_scalar(node)
)


def validate_bundle_dir(bundle_dir: Path) -> dict[str, dict[str, object]]:
    if not (bundle_dir / "agent.yaml").is_file():
        raise FileNotFoundError(f"Missing root agent.yaml in {bundle_dir}")

    manifest: dict[str, dict[str, object]] = {}
    for path in sorted(p for p in bundle_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(bundle_dir).as_posix()
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")

        if rel.endswith((".yaml", ".yml")):
            parsed = yaml.load(text, Loader=_ADKIncludeLoader)
            if not isinstance(parsed, dict):
                raise ValueError(f"YAML file did not parse to mapping: {rel}")

        if rel.endswith(".md"):
            placeholders = set(re.findall(r"\{([^}\n]+)\}", text))
            unexpected = placeholders - ALLOWED_STATE_PLACEHOLDERS
            if unexpected:
                raise ValueError(
                    f"Unexpected ADK state placeholder(s) in {rel}: {sorted(unexpected)}"
                )

        raw = text.encode("utf-8")
        manifest[rel] = {
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    return manifest


def build_deterministic_zip(bundle_dir: Path, out_zip: Path) -> str:
    validate_bundle_dir(bundle_dir)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(p for p in bundle_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(bundle_dir).as_posix()
            raw = path.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
            info = zipfile.ZipInfo(filename=rel, date_time=(2026, 11, 20, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, raw)
    return hashlib.sha256(out_zip.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=Path(__file__).resolve().parent / "two_stage_asym_v3",
        help="Path to declarative ADK bundle directory",
    )
    parser.add_argument(
        "--out-zip",
        type=Path,
        default=None,
        help="Optional output path for deterministic submission.zip",
    )
    args = parser.parse_args()

    manifest = validate_bundle_dir(args.bundle)
    result: dict[str, object] = {
        "bundle": args.bundle.name,
        "file_count": len(manifest),
        "status": "VALID",
        "files": manifest,
    }
    if args.out_zip is not None:
        result["zip_sha256"] = build_deterministic_zip(args.bundle, args.out_zip)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
