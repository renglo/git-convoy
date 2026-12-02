"""Refresh the BOM dependency lock after git-convoy writes pins."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from gitconvoy.errors import GitConvoyError

_CHILD = """
import json
import sys
from pathlib import Path

from renglo_ops.release.publish_constraints import lock_existing_version

try:
    notes = lock_existing_version(Path(sys.argv[1]), sys.argv[2])
except Exception as exc:
    sys.stdout.write(json.dumps({"error": str(exc)}))
    raise SystemExit(1)
sys.stdout.write(json.dumps({"notes": list(notes)}))
"""


def refresh_written_locks(root: Path, version: str) -> list[str]:
    """Rewrite ``constraints/`` for this BOM version from the pins on disk.

    The git-convoy environment does not carry renglo-ops. The sibling
    ``renglo-ops`` checkout resolves the published packages.
    """
    try:
        from renglo_ops.release.publish_constraints import lock_existing_version
    except ImportError:
        return _refresh_with_checkout(root, version)
    try:
        return list(lock_existing_version(root, version))
    except Exception as exc:
        raise GitConvoyError(
            f"could not write the dependency lock for {version}: {exc}"
        ) from exc


def renglo_ops_python(bom_root: Path) -> Path | None:
    """Python from a renglo-ops checkout next to this BOM."""
    start = Path(bom_root).resolve()
    seen: set[Path] = set()
    candidates: list[Path] = []
    for parent in (start, *start.parents):
        candidates.append(parent / "renglo-ops")
        candidates.append(parent / "ops" / "renglo-ops")
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen or not (path / "lib" / "renglo_ops").is_dir():
            continue
        seen.add(resolved)
        for python in (path / ".venv" / "bin" / "python", path / "venv" / "bin" / "python"):
            if python.is_file():
                return python
    return None


def _refresh_with_checkout(root: Path, version: str) -> list[str]:
    python = renglo_ops_python(root)
    if python is None:
        raise GitConvoyError(
            "Could not find a renglo-ops checkout with its own environment "
            "next to this BOM. The dependency lock was not written."
        )
    completed = subprocess.run(
        [str(python), "-c", _CHILD, str(root), str(version)],
        text=True,
        capture_output=True,
    )
    payload: dict = {}
    if completed.stdout.strip():
        try:
            parsed = json.loads(completed.stdout)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            payload = parsed
    if completed.returncode != 0:
        detail = str(payload.get("error") or completed.stderr or "").strip()
        raise GitConvoyError(
            f"could not write the dependency lock for {version}: {detail or 'renglo-ops failed'}"
        )
    notes = payload.get("notes")
    if not isinstance(notes, list):
        raise GitConvoyError(
            f"could not write the dependency lock for {version}: renglo-ops returned no lock list"
        )
    return [str(item) for item in notes]
