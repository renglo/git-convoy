from pathlib import Path

from gitconvoy.locks import renglo_ops_python


def test_renglo_ops_python_uses_the_sibling_checkout(tmp_path: Path) -> None:
    bom = tmp_path / "ops" / "acme-bom"
    checkout = tmp_path / "ops" / "renglo-ops"
    (checkout / "lib" / "renglo_ops").mkdir(parents=True)
    python = checkout / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    bom.mkdir()
    assert renglo_ops_python(bom) == python
