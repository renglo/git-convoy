import json
from pathlib import Path

import pytest

from gitconvoy.state import TrainRepo
from gitconvoy.adopt import _python_package_names
from gitconvoy.versions import (
    bump,
    cmp_stable,
    drop_rc,
    next_rc,
    parse,
    read_npm_package_name,
    read_python_package_name,
    with_rc,
)


def test_cmp_stable_ignores_rc() -> None:
    assert cmp_stable("1.2.3rc1", "1.2.3") == 0
    assert cmp_stable("1.2.4", "1.2.3") == 1
    assert cmp_stable("1.2.3", "1.3.0") == -1


def test_bump_patch() -> None:
    assert bump("1.2.3", "patch") == "1.2.4"


def test_bump_minor_resets_patch() -> None:
    assert bump("1.2.3", "minor") == "1.3.0"


def test_rc_formats() -> None:
    pep, npm = with_rc("1.2.4", 1)
    assert pep == "1.2.4rc1"
    assert npm == "1.2.4-rc.1"


def test_next_rc() -> None:
    pep, npm = next_rc("1.2.4rc1")
    assert pep == "1.2.4rc2"
    assert npm == "1.2.4-rc.2"


def test_drop_rc_does_not_increment() -> None:
    pep, npm = drop_rc("1.2.4rc2")
    assert pep == "1.2.4"
    assert npm == "1.2.4"


def test_parse_npm_rc() -> None:
    assert parse("1.2.4-rc.3") == (1, 2, 4, 3)


def test_read_npm_package_name_prefers_ui(tmp_path: Path) -> None:
    repo = tmp_path / "ext"
    (repo / "ui").mkdir(parents=True)
    (repo / "ui" / "package.json").write_text('{"name":"@renglo/schd","version":"1.0.0"}\n')
    (repo / "package.json").write_text('{"name":"ignored","version":"0.0.1"}\n')
    assert read_npm_package_name(repo) == "@renglo/schd"


def test_read_npm_package_name_root(tmp_path: Path) -> None:
    repo = tmp_path / "wl"
    repo.mkdir()
    (repo / "package.json").write_text('{"name":"@acme/wl","version":"0.0.1"}\n')
    assert read_npm_package_name(repo) == "@acme/wl"


def test_read_python_package_name_root(tmp_path: Path) -> None:
    repo = tmp_path / "lib"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "renglo-lib"\nversion = "1.0.0"\n'
        'authors = [{name = "Team"}]\n'
    )
    assert read_python_package_name(repo) == "renglo-lib"


def test_read_python_package_name_under_package(tmp_path: Path) -> None:
    repo = tmp_path / "lab"
    (repo / "package").mkdir(parents=True)
    (repo / "package" / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools"]\n\n'
        '[project]\nname = "arbitium-lab"\nversion = "0.0.4rc1"\n'
    )
    assert read_python_package_name(repo) == "arbitium-lab"


LOCKFILE = """{
  "name": "@renglo/console",
  "version": "0.0.24",
  "lockfileVersion": 3,
  "requires": true,
  "packages": {
    "": {
      "name": "@renglo/console",
      "version": "0.0.24",
      "dependencies": {
        "vite": "^6.0.0"
      }
    },
    "node_modules/vite": {
      "version": "0.0.24"
    }
  }
}
"""


def test_write_version_updates_package_lock_root_only(tmp_path: Path) -> None:
    from gitconvoy.versions import write_version

    repo = tmp_path / "console"
    repo.mkdir()
    (repo / "package.json").write_text(
        '{\n  "name": "@renglo/console",\n  "version": "0.0.24"\n}\n'
    )
    (repo / "package-lock.json").write_text(LOCKFILE)
    changed = write_version(repo, "0.0.25", "0.0.25")
    assert changed == ["package.json", "package-lock.json"]
    lock = json.loads((repo / "package-lock.json").read_text())
    assert lock["version"] == "0.0.25"
    assert lock["packages"][""]["version"] == "0.0.25"
    assert lock["packages"]["node_modules/vite"]["version"] == "0.0.24"
    assert '"lockfileVersion": 3' in (repo / "package-lock.json").read_text()


def test_write_version_updates_ui_lockfile(tmp_path: Path) -> None:
    from gitconvoy.versions import write_version

    repo = tmp_path / "schd"
    ui = repo / "ui"
    ui.mkdir(parents=True)
    (ui / "package.json").write_text('{"name":"@renglo/schd","version":"1.0.0"}\n')
    (ui / "package-lock.json").write_text(LOCKFILE)
    (repo / "package-lock.json").write_text(LOCKFILE)
    changed = write_version(repo, "1.0.1", "1.0.1")
    assert "ui/package-lock.json" in changed
    assert "package-lock.json" not in changed
    ui_lock = json.loads((ui / "package-lock.json").read_text())
    assert ui_lock["version"] == "1.0.1"
    assert json.loads((repo / "package-lock.json").read_text())["version"] == "0.0.24"


def test_write_version_leaves_a_matching_lockfile_byte_for_byte(tmp_path: Path) -> None:
    from gitconvoy.versions import write_version

    repo = tmp_path / "console"
    repo.mkdir()
    (repo / "package.json").write_text('{"name":"@renglo/console","version":"0.0.25"}\n')
    locked = LOCKFILE.replace("0.0.24", "0.0.25")
    (repo / "package-lock.json").write_text(locked)
    changed = write_version(repo, "0.0.25", "0.0.25")
    assert "package-lock.json" not in changed
    assert (repo / "package-lock.json").read_text() == locked


def test_write_version_leaves_a_broken_lockfile_untouched(tmp_path: Path) -> None:
    from gitconvoy.versions import write_version

    repo = tmp_path / "console"
    repo.mkdir()
    (repo / "package.json").write_text('{"name":"@renglo/console","version":"0.0.24"}\n')
    (repo / "package-lock.json").write_text("{ not json\n")
    changed = write_version(repo, "0.0.25", "0.0.25")
    assert changed == ["package.json"]
    assert (repo / "package-lock.json").read_text() == "{ not json\n"


def test_write_version_aligns_platform(tmp_path: Path) -> None:
    from gitconvoy.versions import read_version, write_version

    repo = tmp_path / "renglo-api"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "renglo-api"\nversion = "0.0.9"\n\n'
        '[tool.renglo]\nplatform = "0.1.4"\n'
    )
    (repo / "package.json").write_text(
        '{\n  "name": "@renglo/console",\n  "version": "0.0.11",\n'
        '  "renglo": {\n    "platform": "0.1.4"\n  }\n}\n'
    )
    write_version(repo, "0.0.10rc1", "0.0.10-rc.1", platform="0.1.5rc1")
    text = (repo / "pyproject.toml").read_text()
    assert 'version = "0.0.10rc1"' in text
    assert 'platform = "0.1.5"' in text
    npm = (repo / "package.json").read_text()
    assert '"version": "0.0.10-rc.1"' in npm
    assert '"platform": "0.1.5"' in npm
    assert read_version(repo)["python"] == "0.0.10rc1"


def test_clear_platform_roundtrip() -> None:
    from gitconvoy.versions import (
        clear_package_json_platform,
        clear_pyproject_platform,
        set_package_json_platform,
        set_pyproject_platform,
    )

    pyproject = '[project]\nname = "renglo-api"\nversion = "0.0.9"\n'
    assert clear_pyproject_platform(set_pyproject_platform(pyproject, "0.1.6")) == pyproject
    replaced = set_pyproject_platform(
        '[project]\nversion = "0.0.9"\n\n[tool.renglo]\nplatform = "0.1.5"\n',
        "0.1.4",
    )
    assert 'platform = "0.1.4"' in replaced
    assert 'platform = "0.1.5"' not in replaced
    assert 'version = "0.0.9"' in replaced

    package = (
        '{\n  "name": "@renglo/schd",\n  "version": "1.0.0",\n'
        '  "license": "MIT"\n}\n'
    )
    assert clear_package_json_platform(set_package_json_platform(package, "0.1.6")) == package
    declared = (
        '{\n  "name": "@renglo/schd",\n  "version": "1.0.0",\n'
        '  "renglo": {\n    "platform": "0.1.6",\n    "extra": true\n  }\n}\n'
    )
    cleared = clear_package_json_platform(declared)
    assert '"platform"' not in cleared
    assert '"extra": true' in cleared
    json.loads(cleared)


def test_sibling_cli_and_lib_pyprojects(tmp_path: Path) -> None:
    from gitconvoy.versions import read_version, write_version

    repo = tmp_path / "renglo-ops"
    (repo / "lib").mkdir(parents=True)
    (repo / "cli").mkdir(parents=True)
    (repo / "lib" / "pyproject.toml").write_text(
        '[project]\nname = "renglo-ops"\nversion = "0.1.0"\n'
    )
    (repo / "cli" / "pyproject.toml").write_text(
        '[project]\nname = "renglo"\nversion = "0.1.1"\n'
    )
    assert read_python_package_name(repo) == "renglo-ops"
    info = read_version(repo)
    assert info["python"] == "0.1.0"
    assert info["python_file"] == "lib/pyproject.toml"
    write_version(repo, "0.1.2", "0.1.2")
    assert 'version = "0.1.2"' in (repo / "lib" / "pyproject.toml").read_text()
    assert 'version = "0.1.2"' in (repo / "cli" / "pyproject.toml").read_text()


def test_python_package_names_prefers_pyproject(tmp_path: Path) -> None:
    workspace = tmp_path
    root = workspace / "extensions" / "arbitiumlab"
    (root / "package").mkdir(parents=True)
    (root / "package" / "pyproject.toml").write_text(
        '[project]\nname = "arbitium-lab"\nversion = "0.0.4rc1"\n'
    )
    repo = TrainRepo(id="arbitiumlab", path="extensions/arbitiumlab")
    assert _python_package_names(repo, workspace) == ["arbitium-lab"]


def test_python_package_names_requires_name(tmp_path: Path) -> None:
    from gitconvoy.errors import GitConvoyError

    workspace = tmp_path
    root = workspace / "extensions" / "orphan"
    root.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    repo = TrainRepo(id="orphan", path="extensions/orphan")
    with pytest.raises(GitConvoyError, match="missing \\[project\\] name"):
        _python_package_names(repo, workspace)
    assert _python_package_names(repo, workspace, required=False) == []
