from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from gitconvoy import adopt as adopt_cmd
from gitconvoy.cli import main
from gitconvoy.errors import GitConvoyError
from gitconvoy.state import State, Train, TrainRepo, save


@pytest.fixture(autouse=True)
def _disable_adopt_verify(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("gitconvoy.ghutil.gh_available", lambda: False)


def _bom_repo(root: Path) -> Path:
    bom_repo = root / "ops" / "acme-bom"
    (bom_repo / "bom").mkdir(parents=True)
    (bom_repo / "bom" / "v1.4.0.json").write_text(
        json.dumps(
            {
                "version": "v1.4.0",
                "python": {
                    "renglo-lib": "1.2.3",
                    "renglo-api": "2.3.0",
                    "renglo-schd": "1.1.0",
                },
                "npm": {"@renglo/console": "0.8.0", "@renglo/schd": "1.1.0"},
            },
            indent=2,
        )
        + "\n"
    )
    (bom_repo / "deploy_targets.yml").write_text(
        "bom: 1.4.0\n\ntenants:\n  acme:\n    stages:\n"
        "      staging:\n        enabled: true\n"
        "      production:\n        enabled: true\n"
    )
    return bom_repo


def _write_tag_workflow(repo: Path) -> None:
    wf = repo / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "publish.yml").write_text("on:\n  push:\n    tags:\n      - 'v*'\n")


def _seed_train_packages(root: Path) -> None:
    """Local package metadata so adopt can resolve real distribution names."""
    lib = root / "dev" / "renglo-lib"
    if not (lib / "pyproject.toml").is_file():
        lib.mkdir(parents=True, exist_ok=True)
        (lib / "pyproject.toml").write_text(
            '[project]\nname = "renglo-lib"\nversion = "1.2.4"\n'
        )
    _write_tag_workflow(lib)

    schd = root / "extensions" / "schd"
    if not (schd / "pyproject.toml").is_file():
        schd.mkdir(parents=True, exist_ok=True)
        (schd / "pyproject.toml").write_text(
            '[project]\nname = "renglo-schd"\nversion = "1.2.0"\n'
        )
    ui = schd / "ui"
    if not (ui / "package.json").is_file():
        ui.mkdir(parents=True, exist_ok=True)
        (ui / "package.json").write_text(
            '{"name":"@renglo/schd","version":"1.2.0"}\n'
        )
    _write_tag_workflow(schd)

    # Console: known package name for clear/self-heal, but no tag-publish
    # workflow → not registry-ready (npm pin is cleared on adopt).
    console = root / "console"
    if not (console / "package.json").is_file():
        console.mkdir(parents=True, exist_ok=True)
        (console / "package.json").write_text(
            '{"name":"@renglo/console","version":"0.8.1"}\n'
        )



def _train(status: str = "published") -> State:
    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status=status)
    train.add_repo(
        TrainRepo(
            id="renglo-lib",
            path="dev/renglo-lib",
            from_version="1.2.3",
            to="1.2.4",
            stable_tag="v1.2.4",
        )
    )
    train.add_repo(
        TrainRepo(
            id="schd",
            path="extensions/schd",
            from_version="1.1.0",
            to="1.2.0",
            stable_tag="v1.2.0",
        )
    )
    train.add_repo(
        TrainRepo(
            id="console",
            path="console",
            from_version="0.8.0",
            to="0.8.1",
            stable_tag="v0.8.1",
        )
    )
    state.trains["2026-W34"] = train
    return state


def test_draft_and_pin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bom_repo = _bom_repo(tmp_path)
    state = State()
    monkeypatch.setattr(adopt_cmd, "_utc_now_iso", lambda: "2026-09-14T04:22:00Z")
    adopt_cmd.draft(tmp_path, state, "1.4.0", "1.5.0", bom=str(bom_repo), train="2026-W34")
    dest = bom_repo / "bom" / "v1.5.0.json"
    data = json.loads(dest.read_text())
    assert data["version"] == "v1.5.0"
    assert data["created_at"] == "2026-09-14T04:22:00Z"
    assert data["train"] == "2026-W34"
    adopt_cmd.pin(tmp_path, "1.5.0", "renglo-lib", "1.2.4", bom=str(bom_repo))
    data = json.loads(dest.read_text())
    assert data["python"]["renglo-lib"] == "1.2.4"
    adopt_cmd.point(tmp_path, "1.5.0", bom=str(bom_repo), production=False)
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "bom: 1.5.0" in text
    assert "enabled: false" in text


def test_take_drafts_pins_train_and_points(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert data["version"] == "v1.4.1"
    assert data["train"] == "2026-W34"
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert dest["python"]["renglo-schd"] == "1.2.0"
    assert dest["python"]["renglo-api"] == "2.3.0"
    assert dest["npm"]["@renglo/schd"] == "1.2.0"
    assert "@renglo/console" not in dest.get("npm", {})
    files = {row["path"]: row for row in data["files"]}
    assert "bom/v1.4.1.json" in files
    assert files["bom/v1.4.1.json"]["python"]["renglo-lib"] == "1.2.4"
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "bom: 1.4.1" in text
    assert "enabled: false" in text


def test_take_asks_renglo_to_rewrite_the_dependency_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def refresh(root: Path, version: str) -> list[str]:
        calls.append(version)
        assert root == bom_repo
        return ["wrote constraints/v1.4.1.txt"]

    monkeypatch.setattr("gitconvoy.locks.refresh_written_locks", refresh)
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    data = adopt_cmd.take(tmp_path, _train(), bom=str(bom_repo))
    assert calls == ["1.4.1"]
    assert data["locks"] == ["wrote constraints/v1.4.1.txt"]
    assert "wrote constraints/v1.4.1.txt" in data["note"]


def test_take_pins_rc_in_both_ecosystems(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    state.trains["2026-W34"].repos[1].to = "1.2.0rc1"
    state.trains["2026-W34"].repos[1].stable_tag = None
    state.trains["2026-W34"].repos[1].rc_tag = "v1.2.0-rc.1"
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-schd"] == "1.2.0rc1"
    assert dest["npm"]["@renglo/schd"] == "1.2.0-rc.1"


def test_take_refuses_train_without_versions(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="cut")
    for repo in state.trains["2026-W34"].repos:
        repo.to = None
    with pytest.raises(GitConvoyError, match="no versions to pin"):
        adopt_cmd.take(tmp_path, state, bom=str(bom_repo))


def test_take_updates_bom_repo_shas(tmp_path: Path) -> None:
    from conftest import git, init_repo

    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["repos"] = {
        "renglo/pes": {
            "url": "git@github.com:renglo/pes.git",
            "commit": "oldsha0000000000000000000000000000000000",
            "branch": "main",
        }
    }
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    (tmp_path / "extensions").mkdir(exist_ok=True)
    pes = init_repo(tmp_path / "extensions" / "pes")
    git(pes, "checkout", "-b", "release/2026-W34")
    git(pes, "commit", "--allow-empty", "-m", "train cut")
    tagged = git(pes, "rev-parse", "HEAD").stdout.strip()
    git(pes, "tag", "v1.2.0-rc.1")
    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="stabilizing")
    train.add_repo(
        TrainRepo(
            id="pes",
            path="extensions/pes",
            from_version="1.1.0",
            to="1.2.0rc1",
            rc_tag="v1.2.0-rc.1",
        )
    )
    state.trains["2026-W34"] = train
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["repos"]["renglo/pes"]["commit"] == tagged


def test_take_refresh_same_train_updates_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    monkeypatch.setattr(adopt_cmd, "_utc_now_iso", lambda: "2026-09-14T04:22:00Z")
    first = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert first["mode"] == "draft"
    assert first["version"] == "v1.4.1"
    state.trains["2026-W34"].repos[1].to = "1.2.0rc2"
    state.trains["2026-W34"].repos[1].rc_tag = "v1.2.0-rc.2"
    monkeypatch.setattr(adopt_cmd, "_utc_now_iso", lambda: "2026-09-14T05:00:00Z")
    second = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert second["mode"] == "refresh"
    assert second["version"] == "v1.4.1"
    assert not (bom_repo / "bom" / "v1.4.2.json").exists()
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["created_at"] == "2026-09-14T04:22:00Z"
    assert dest["python"]["renglo-schd"] == "1.2.0rc2"
    assert "Release B" in dest["description"]
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "bom: 1.4.1" in text


def test_take_refreshes_draft_when_pin_still_names_previous(
    tmp_path: Path,
) -> None:
    """A draft for this train is updated even if the pin was not moved forward."""
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    first = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert first["mode"] == "draft"
    assert first["version"] == "v1.4.1"
    targets = bom_repo / "deploy_targets.yml"
    targets.write_text(targets.read_text().replace("bom: 1.4.1", "bom: 1.4.0", 1))
    state.trains["2026-W34"].repos[0].to = "1.2.5"
    second = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert second["mode"] == "refresh"
    assert second["version"] == "v1.4.1"
    assert not (bom_repo / "bom" / "v1.4.2.json").exists()
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.5"
    assert "bom: 1.4.1" in targets.read_text()


def test_take_refuses_to_rewrite_published_bom_from_old_pin(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="published")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    targets = bom_repo / "deploy_targets.yml"
    targets.write_text(targets.read_text().replace("bom: 1.4.1", "bom: 1.4.0", 1))
    state.trains["2026-W34"].repos[0].to = "1.2.5"
    with pytest.raises(GitConvoyError, match="not changed after production"):
        adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert dest["description"].startswith("Production.")


def test_take_after_production_bumps_new_version(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="published")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    next_train = Train(name="2026-W35", branch="release/2026-W35", status="published")
    next_train.add_repo(
        TrainRepo(
            id="renglo-lib",
            path="dev/renglo-lib",
            from_version="1.2.4",
            to="1.2.5",
            stable_tag="v1.2.5",
        )
    )
    state.trains["2026-W35"] = next_train
    state.current_train = "2026-W35"
    again = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert again["mode"] == "draft"
    assert again["version"] == "v1.4.2"
    assert (bom_repo / "bom" / "v1.4.2.json").exists()


def test_take_same_train_refreshes_after_production(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="published")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    state.trains["2026-W34"].repos[0].to = "1.2.5"
    again = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert again["mode"] == "refresh"
    assert again["version"] == "v1.4.1"
    assert not (bom_repo / "bom" / "v1.4.2.json").exists()
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.5"


def test_promote_refuses_stabilizing_train(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    state.trains["2026-W34"].repos[1].to = "1.2.0rc1"
    state.trains["2026-W34"].repos[1].stable_tag = None
    state.trains["2026-W34"].repos[1].rc_tag = "v1.2.0-rc.1"
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    with pytest.raises(GitConvoyError, match="train publish"):
        adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "enabled: false" in text


def test_promote_refreshes_rc_bom_and_enables_production(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    state.trains["2026-W34"].repos[1].to = "1.2.0rc1"
    state.trains["2026-W34"].repos[1].stable_tag = None
    state.trains["2026-W34"].repos[1].rc_tag = "v1.2.0-rc.1"
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    train = state.trains["2026-W34"]
    train.status = "published"
    train.repos[1].to = "1.2.0"
    train.repos[1].stable_tag = "v1.2.0"
    data = adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    assert data["mode"] == "refresh"
    assert data["description"] == "Production. Release 2026-W34."
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-schd"] == "1.2.0"
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "enabled: true" in text


def test_take_cli_uses_current_train(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    save(tmp_path, state)
    assert main(["--workspace", str(tmp_path), "--json", "bom", "--bom", str(bom_repo)]) == 0
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert dest["train"] == "2026-W34"


def test_take_named_subcommand(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    save(tmp_path, state)
    assert (
        main(
            [
                "--workspace",
                str(tmp_path),
                "--json",
                "bom",
                "take",
                "--bom",
                str(bom_repo),
            ]
        )
        == 0
    )
    assert (bom_repo / "bom" / "v1.4.1.json").exists()


def test_adopt_cli_prints_wrote_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    save(tmp_path, state)
    assert main(["--workspace", str(tmp_path), "bom", "--bom", str(bom_repo)]) == 0
    out = capsys.readouterr().out
    assert "adopted v1.4.1 from train 2026-W34 (draft)" in out
    assert "wrote:" in out
    assert "bom/v1.4.1.json" in out
    assert "renglo-lib=1.2.4" in out
    assert "verify:" not in out
    assert "  console\n    registry" not in out


def test_adopt_text_names_publish_ci_and_bom_files() -> None:
    from gitconvoy.cli import _adopt_text

    text = _adopt_text(
        {
            "version": "v0.1.8",
            "train": "2026-09-17",
            "mode": "draft",
            "verify": {
                "ran": True,
                "verified_count": 2,
                "repo_count": 4,
                "skipped_count": 0,
                "pending_count": 0,
                "failed_count": 0,
                "succeeded": ["console", "renglo-lib"],
                "pending": ["arbitiumlab", "arbitiumtriage"],
                "skipped": [],
                "failed": [],
            },
            "files": [
                {
                    "path": "bom/v0.1.8.json",
                    "python": {"renglo-lib": "0.0.5rc2", "renglo-api": "0.0.6"},
                    "npm": {},
                    "repos": {},
                },
                {
                    "path": "console_bom/v0.1.8.json",
                    "python": {},
                    "npm": {"@renglo/console": "0.0.9-rc.1", "@arbitium/lab": "0.0.7-rc.2"},
                    "repos": {},
                },
                {
                    "path": "peers_bom/lab/v0.1.8.json",
                    "python": {"arbitium-lab": "0.0.7rc2", "arbitium-triage": "0.0.7rc1"},
                    "npm": {},
                    "repos": {},
                },
            ],
            "note": "commit and push this repo to deploy. git-convoy does not push *-bom.",
        }
    )
    assert "publish CI: 2/4 succeeded (console, renglo-lib); pending: arbitiumlab, arbitiumtriage" in text
    assert "fallback to git" not in text
    assert "wrote:" in text
    assert "    bom/v0.1.8.json" in text
    assert "      python: renglo-lib=0.0.5rc2, renglo-api=0.0.6" in text
    assert "    console_bom/v0.1.8.json" in text
    assert "    peers_bom/lab/v0.1.8.json" in text
    assert "      python: arbitium-lab=0.0.7rc2, arbitium-triage=0.0.7rc1" in text
    assert "    registry" not in text


def test_written_bom_summaries_lists_split_files(tmp_path: Path) -> None:
    root = tmp_path / "ops" / "acme-bom"
    (root / "bom").mkdir(parents=True)
    (root / "console_bom").mkdir()
    (root / "peers_bom" / "lab").mkdir(parents=True)
    (root / "bom" / "v0.1.8.json").write_text(
        json.dumps({"python": {"renglo-lib": "0.0.5rc2"}}, indent=2) + "\n"
    )
    (root / "console_bom" / "v0.1.8.json").write_text(
        json.dumps({"npm": {"@renglo/console": "0.0.9-rc.1"}}, indent=2) + "\n"
    )
    (root / "peers_bom" / "lab" / "v0.1.8.json").write_text(
        json.dumps({"python": {"arbitium-lab": "0.0.7rc2"}}, indent=2) + "\n"
    )
    rows = {row["path"]: row for row in adopt_cmd._written_bom_summaries(root, "0.1.8")}
    assert rows["bom/v0.1.8.json"]["python"]["renglo-lib"] == "0.0.5rc2"
    assert rows["console_bom/v0.1.8.json"]["npm"]["@renglo/console"] == "0.0.9-rc.1"
    assert rows["peers_bom/lab/v0.1.8.json"]["python"]["arbitium-lab"] == "0.0.7rc2"


def _empty_renglo_bom(root: Path) -> Path:
    bom_repo = root / "ops" / "acme-bom"
    bom_repo.mkdir(parents=True)
    (bom_repo / "renglo.yaml").write_text(
        "name: acme\n"
        "platform: 0.1.4\n"
        "accounts:\n"
        "  staging:\n"
        "    id: '1'\n"
        "    region: us-east-1\n"
        "    enabled: true\n"
        "  production:\n"
        "    id: '1'\n"
        "    region: us-east-1\n"
        "    enabled: false\n"
        "release:\n"
        "  bom: 0.0.1\n"
        "  console: 0.0.1\n"
    )
    return bom_repo


def test_promote_seeds_first_bom_when_no_manifest_exists(tmp_path: Path) -> None:
    bom_repo = _empty_renglo_bom(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    data = adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    assert data["version"] == "v0.0.1"
    assert data["seeded"] is True
    assert data["description"] == "Production. Release 2026-W34."
    assert "Created the first BOM at 0.0.1." in data["note"]
    assert not (bom_repo / "bom" / "v0.0.2.json").exists()
    dest = json.loads((bom_repo / "bom" / "v0.0.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert dest["python"]["renglo-schd"] == "1.2.0"
    assert dest["train"] == "2026-W34"
    text = (bom_repo / "renglo.yaml").read_text()
    assert "bom: 0.0.1" in text
    assert "enabled: false" not in text


def test_seed_writes_split_files_when_console_layout_is_already_present(
    tmp_path: Path,
) -> None:
    bom_repo = _empty_renglo_bom(tmp_path)
    (bom_repo / "console_bom").mkdir()
    _seed_train_packages(tmp_path)
    state = _train()
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    assert data["version"] == "v0.0.1"
    assert data["seeded"] is True
    assert (bom_repo / "bom" / "v0.0.1.json").is_file()
    assert (bom_repo / "console_bom" / "v0.0.1.json").is_file()
    assert not (bom_repo / "bom" / "v0.0.2.json").exists()


def test_take_still_requires_the_pointed_manifest_when_another_exists(
    tmp_path: Path,
) -> None:
    bom_repo = _bom_repo(tmp_path)
    text = (bom_repo / "deploy_targets.yml").read_text().replace(
        "bom: 1.4.0", "bom: 9.9.9", 1
    )
    (bom_repo / "deploy_targets.yml").write_text(text)
    _seed_train_packages(tmp_path)
    with pytest.raises(GitConvoyError, match="missing"):
        adopt_cmd.take(tmp_path, _train(), bom=str(bom_repo))


def test_promote_enables_production_on_current_bom(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    data = adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    assert data["version"] == "v1.4.1"
    assert data["mode"] in ("draft", "refresh")
    assert data["description"] == "Production. Release 2026-W34."
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "bom: 1.4.1" in text
    assert "enabled: true" in text
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["description"] == "Production. Release 2026-W34."


def test_refresh_after_publish_sets_staging_description(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    state.trains["2026-W34"].status = "published"
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["description"] == "Staging. Release 2026-W34."


def test_refresh_returns_catalog_to_staging(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train(status="published")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    adopt_cmd.promote(tmp_path, state, bom=str(bom_repo))
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "production:\n        enabled: false" in text
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["description"] == "Staging. Release 2026-W34."


def test_refresh_stages_when_production_flag_is_already_on(tmp_path: Path) -> None:
    """A platform-only staging block must not promote a refresh."""
    bom_repo = _bom_repo(tmp_path)
    (bom_repo / "renglo.yaml").write_text(
        """
name: acme
platform: 0.1.4
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: true
staging:
  platform: 0.1.5rc1
release:
  bom: 1.4.0
  console: 1.4.0
packages:
  renglo-lib:
    python: renglo-lib
  schd:
    python: renglo-schd
    npm: "@renglo/schd"
  console:
    npm: "@renglo/console"
""".lstrip(),
        encoding="utf-8",
    )
    _seed_train_packages(tmp_path)
    state = _train(status="stabilizing")
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    (bom_repo / "renglo.yaml").write_text(
        """
name: acme
platform: 0.1.4
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: true
staging:
  platform: 0.1.5rc1
release:
  bom: 1.4.0
  console: 1.4.0
packages:
  renglo-lib:
    python: renglo-lib
  schd:
    python: renglo-schd
    npm: "@renglo/schd"
  console:
    npm: "@renglo/console"
""".lstrip(),
        encoding="utf-8",
    )
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    text = (bom_repo / "renglo.yaml").read_text()
    assert data["point"]["production_enabled"] is False
    assert "staging pins updated" in data["note"]
    assert "production:\n    id: \"1\"\n    region: us-east-1\n    enabled: false\n" in text
    assert "staging:\n  platform: 0.1.5rc1\n  bom: 1.4.1\n  console: 1.4.1\n" in text
    assert "release:\n  bom: 1.4.0\n" in text


def test_enabling_production_copies_a_blank_account_id(tmp_path: Path) -> None:
    bom_repo = tmp_path / "acme-bom"
    bom_repo.mkdir()
    (bom_repo / "renglo.yaml").write_text(
        """
name: acme
accounts:
  staging:
    id: '339713094352'
    region: us-east-1
    enabled: true
  production:
    id: ''
    region: us-east-1
    enabled: false
""".lstrip(),
        encoding="utf-8",
    )
    adopt_cmd._set_production_enabled(bom_repo, True)
    text = (bom_repo / "renglo.yaml").read_text()
    assert "production:\n    id: '339713094352'\n" in text
    assert "enabled: true" in text


def test_promote_cli_flag(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    save(tmp_path, state)
    assert (
        main(
            [
                "--workspace",
                str(tmp_path),
                "--json",
                "bom",
                "--production",
                "--bom",
                str(bom_repo),
            ]
        )
        == 0
    )
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "bom: 1.4.1" in text
    assert "enabled: true" in text


def test_promote_named_subcommand(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    save(tmp_path, state)
    assert (
        main(
            [
                "--workspace",
                str(tmp_path),
                "--json",
                "bom",
                "production",
                "--bom",
                str(bom_repo),
            ]
        )
        == 0
    )
    text = (bom_repo / "deploy_targets.yml").read_text()
    assert "enabled: true" in text


def test_discovers_bom_outside_ops(tmp_path: Path) -> None:
    bom = tmp_path / "tenants" / "acme-bom"
    bom.mkdir(parents=True)
    found = adopt_cmd.find_bom_repo(tmp_path)
    assert found.resolve() == bom.resolve()


def test_discovers_nested_bom_and_skips_vendor_dirs(tmp_path: Path) -> None:
    real = tmp_path / "customers" / "west" / "acme-bom"
    real.mkdir(parents=True)
    decoy = tmp_path / "node_modules" / "other-bom"
    decoy.mkdir(parents=True)
    found = adopt_cmd.find_bom_repo(tmp_path)
    assert found.resolve() == real.resolve()


def test_refuses_when_several_bom_repos(tmp_path: Path) -> None:
    (tmp_path / "ops" / "acme-bom").mkdir(parents=True)
    (tmp_path / "other-bom").mkdir()
    with pytest.raises(GitConvoyError, match="multiple BOM repos"):
        adopt_cmd.find_bom_repo(tmp_path)


def test_discovers_bom_from_ops_toml_without_suffix(tmp_path: Path) -> None:
    from gitconvoy import membership

    bom = tmp_path / "ops" / "arbitium_bill_of_materials"
    bom.mkdir(parents=True)
    membership.write_membership(
        tmp_path, ops=[], bom=["arbitium_bill_of_materials"]
    )
    found = adopt_cmd.find_bom_repo(tmp_path)
    assert found.resolve() == bom.resolve()


def test_ops_toml_bom_wins_over_suffix_walk(tmp_path: Path) -> None:
    from gitconvoy import membership

    listed = tmp_path / "ops" / "arbitium_bill_of_materials"
    listed.mkdir(parents=True)
    (tmp_path / "ops" / "example-bom").mkdir(parents=True)
    membership.write_membership(
        tmp_path, ops=[], bom=["arbitium_bill_of_materials"]
    )
    found = adopt_cmd.find_bom_repo(tmp_path)
    assert found.resolve() == listed.resolve()


def test_explicit_bom_overrides_ops_toml(tmp_path: Path) -> None:
    from gitconvoy import membership

    listed = tmp_path / "ops" / "arbitium_bill_of_materials"
    listed.mkdir(parents=True)
    other = tmp_path / "ops" / "other-materials"
    other.mkdir(parents=True)
    membership.write_membership(
        tmp_path, ops=[], bom=["arbitium_bill_of_materials"]
    )
    found = adopt_cmd.find_bom_repo(tmp_path, explicit="ops/other-materials")
    assert found.resolve() == other.resolve()


def test_console_clears_npm_pin_without_tag_publish_workflow(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()
    console = tmp_path / "console"
    console.mkdir(parents=True, exist_ok=True)
    (console / "package.json").write_text(
        '{"name":"@renglo/console","version":"0.8.1"}\n'
    )
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert "@renglo/console" not in dest.get("npm", {})
    assert dest["python"]["renglo-lib"] == "1.2.4"
    cleared = [row for row in data["pins"] if row.get("action") == "cleared"]
    assert any(row["package"] == "@renglo/console" for row in cleared)


def test_take_prunes_pins_not_in_catalog(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["npm"]["@stanley/wl"] = "0.0.1"
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    targets = (bom_repo / "deploy_targets.yml").read_text()
    (bom_repo / "deploy_targets.yml").write_text(
        targets
        + "\npackages:\n"
        + "  renglo-lib:\n    python: renglo-lib\n"
        + "  renglo-api:\n    python: renglo-api\n"
        + "  schd:\n    python: renglo-schd\n    npm: \"@renglo/schd\"\n"
        + "  skbrk-wl:\n    npm: \"@skbrk/wl\"\n"
        + "registries:\n"
        + "- domain: skbrk\n"
        + "  scopes:\n"
        + "  - \"@skbrk\"\n"
        + "  - \"@renglo\"\n"
    )
    wl = tmp_path / "dev" / "skbrk-wl"
    wl.mkdir(parents=True)
    (wl / "package.json").write_text('{"name":"@skbrk/wl","version":"0.0.2"}\n')
    wf = wl / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "publish-npm.yml").write_text("on:\n  push:\n    tags:\n      - 'v*'\n")
    state = _train()
    state.trains["2026-W34"].add_repo(
        TrainRepo(
            id="skbrk-wl",
            path="dev/skbrk-wl",
            from_version="0.0.1",
            to="0.0.2",
            stable_tag="v0.0.2",
        )
    )
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["npm"]["@skbrk/wl"] == "0.0.2"
    assert "@stanley/wl" not in dest.get("npm", {})
    assert "@renglo/console" not in dest.get("npm", {})
    assert any(row.get("action") == "pruned" and row["package"] == "@stanley/wl" for row in data["pins"])


def test_take_catalog_keeps_console_pin(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    targets = (bom_repo / "deploy_targets.yml").read_text()
    (bom_repo / "deploy_targets.yml").write_text(
        targets
        + "\npackages:\n"
        + "  renglo-lib:\n    python: renglo-lib\n"
        + "  renglo-api:\n    python: renglo-api\n"
        + "  schd:\n    python: renglo-schd\n    npm: \"@renglo/schd\"\n"
        + "  console:\n    npm: \"@renglo/console\"\n"
    )
    adopt_cmd.take(tmp_path, _train(), bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["npm"]["@renglo/console"] == "0.8.0"


def test_placement_carries_hub_package_not_on_train(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["python"]["renglo-gro"] = "9.9.9"
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    (bom_repo / "renglo.yaml").write_text(
        """
name: acme
github:
  repo: acme/acme-bom
email:
  from: a@b.c
  identity: email
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: false
placement:
  hub:
  - renglo-gro
packages:
  renglo-lib:
    python: renglo-lib
  gro:
    python: renglo-gro
release:
  bom: 1.4.0
""",
        encoding="utf-8",
    )
    _seed_train_packages(tmp_path)
    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="published")
    train.add_repo(
        TrainRepo(
            id="renglo-lib",
            path="dev/renglo-lib",
            from_version="1.2.3",
            to="1.2.4",
            stable_tag="v1.2.4",
        )
    )
    state.trains["2026-W34"] = train
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-gro"] == "9.9.9"
    assert dest["python"]["renglo-lib"] == "1.2.4"


def test_placement_pins_off_train_package_from_local_stable_tag(tmp_path: Path) -> None:
    """A repo that sat out of the train still publishes its local stable version."""
    from conftest import git, init_repo

    bom_repo = _bom_repo(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["python"]["renglo-gro"] = "0.0.8"
    src["npm"]["@renglo/gro"] = "0.0.8"
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    (bom_repo / "renglo.yaml").write_text(
        """
name: acme
github:
  repo: acme/acme-bom
email:
  from: a@b.c
  identity: email
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: false
placement:
  hub:
  - renglo-gro
packages:
  renglo-lib:
    python: renglo-lib
  gro:
    python: renglo-gro
    npm: "@renglo/gro"
release:
  bom: 1.4.0
""",
        encoding="utf-8",
    )
    _seed_train_packages(tmp_path)
    lib = tmp_path / "dev" / "renglo-lib"
    (lib / "pyproject.toml").write_text(
        '[project]\nname = "renglo-lib"\nversion = "0.0.1"\n'
    )
    subprocess.run(["git", "init", "-b", "main", str(lib)], check=True, capture_output=True)
    git(lib, "config", "user.email", "test@example.com")
    git(lib, "config", "user.name", "Test")
    git(lib, "add", "-A")
    git(lib, "commit", "-m", "init")
    git(lib, "tag", "v0.0.1")

    gro = init_repo(tmp_path / "extensions" / "gro")
    (gro / "pyproject.toml").write_text(
        '[project]\nname = "renglo-gro"\nversion = "0.0.12"\n'
    )
    (gro / "package.json").write_text('{"name":"@renglo/gro","version":"0.0.12"}\n')
    git(gro, "add", "-A")
    git(gro, "commit", "-m", "release 0.0.12")
    git(gro, "tag", "v0.0.12")

    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="published")
    train.add_repo(
        TrainRepo(
            id="renglo-lib",
            path="dev/renglo-lib",
            from_version="1.2.3",
            to="1.2.4",
            stable_tag="v1.2.4",
        )
    )
    state.trains["2026-W34"] = train
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    console = json.loads((bom_repo / "console_bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-gro"] == "0.0.12"
    assert console["npm"]["@renglo/gro"] == "0.0.12"
    assert dest["python"]["renglo-lib"] == "1.2.4"
    gro_pins = [
        row for row in data["pins"]
        if row.get("package") in {"renglo-gro", "@renglo/gro"} and row.get("kind") == "stable"
    ]
    assert len(gro_pins) == 2


def test_take_without_catalog_keeps_copy_forward(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["npm"]["@stanley/wl"] = "0.0.1"
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    adopt_cmd.take(tmp_path, _train(), bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["npm"]["@stanley/wl"] == "0.0.1"


def test_take_pins_tenant_wl_from_package_json(tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["repos"] = {
        "acme/acme-wl": {
            "url": "git@github.com:acme/acme-wl.git",
            "commit": "oldsha0000000000000000000000000000000000",
            "branch": "main",
        }
    }
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    wl = tmp_path / "dev" / "acme-wl"
    wl.mkdir(parents=True)
    (wl / "package.json").write_text('{"name":"@acme/wl","version":"0.0.1"}\n')
    wf = wl / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "publish-npm.yml").write_text("on:\n  push:\n    tags:\n      - 'v*'\n")
    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="published")
    train.add_repo(
        TrainRepo(
            id="acme-wl",
            path="dev/acme-wl",
            from_version="0.0.1",
            to="0.0.1",
            stable_tag="v0.0.1",
        )
    )
    state.trains["2026-W34"] = train
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["npm"]["@acme/wl"] == "0.0.1"
    assert "@renglo/acme-wl" not in dest.get("npm", {})
    assert "renglo-acme-wl" not in dest.get("python", {})
    assert "acme/acme-wl" not in dest.get("repos", {})


def _fake_verify_result(repos: list[dict], *, train: str = "2026-W34") -> dict:
    verified = [row for row in repos if row.get("status") == "success"]
    skipped = [row for row in repos if row.get("status") == "skip"]
    pending = [
        row for row in repos if row.get("status") in {"pending", "missing"}
    ]
    failed = [
        row
        for row in repos
        if row.get("status") not in {"success", "skip", "pending", "missing"}
    ]
    return {
        "ok": not pending and not failed,
        "train": train,
        "tag_kind": "stable",
        "verified_count": len(verified),
        "skipped_count": len(skipped),
        "pending_count": len(pending),
        "failed_count": len(failed),
        "repo_count": len(repos),
        "repos": repos,
    }


def test_adopt_verify_failure_self_heals_to_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from conftest import git, init_repo

    bom_repo = _bom_repo(tmp_path)
    src = json.loads((bom_repo / "bom" / "v1.4.0.json").read_text())
    src["repos"] = {
        "renglo/schd": {
            "url": "git@github.com:renglo/schd.git",
            "commit": "oldsha0000000000000000000000000000000000",
            "branch": "main",
        }
    }
    (bom_repo / "bom" / "v1.4.0.json").write_text(json.dumps(src, indent=2) + "\n")
    schd = init_repo(tmp_path / "extensions" / "schd")
    subprocess.run(
        ["git", "-C", str(schd), "remote", "add", "origin", "git@github.com:renglo/schd.git"],
        check=True,
        capture_output=True,
    )
    git(schd, "tag", "v1.2.0")
    _seed_train_packages(tmp_path)
    state = _train()

    def fake_verify(workspace, state, name, **kwargs):
        return _fake_verify_result(
            [
                {"id": "renglo-lib", "status": "success"},
                {"id": "schd", "status": "failure"},
                {"id": "console", "status": "skip"},
            ]
        )

    monkeypatch.setattr("gitconvoy.ghutil.gh_available", lambda: True)
    monkeypatch.setattr("gitconvoy.train.verify", fake_verify)

    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert "renglo-schd" not in dest.get("python", {})
    assert "@renglo/schd" not in dest.get("npm", {})
    assert data["verify"]["failed_count"] == 1
    cleared = [row for row in data["pins"] if row.get("action") == "cleared" and row["id"] == "schd"]
    assert len(cleared) >= 1
    fallback = [row for row in data["pins"] if row.get("kind") == "fallback" and row["id"] == "schd"]
    assert fallback
    assert dest["repos"]["renglo/schd"]["commit"] != "oldsha0000000000000000000000000000000000"


def test_adopt_require_verify_refuses_on_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()

    def fake_verify(workspace, state, name, **kwargs):
        return _fake_verify_result([{"id": "renglo-lib", "status": "failure"}])

    monkeypatch.setattr("gitconvoy.ghutil.gh_available", lambda: True)
    monkeypatch.setattr("gitconvoy.train.verify", fake_verify)

    with pytest.raises(GitConvoyError, match="verified"):
        adopt_cmd.take(tmp_path, state, bom=str(bom_repo), require_verify=True)
    assert not (bom_repo / "bom" / "v1.4.1.json").exists()


def test_adopt_no_verify_skips_gh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bom_repo = _bom_repo(tmp_path)
    _seed_train_packages(tmp_path)
    state = _train()

    def boom(*args, **kwargs):
        raise AssertionError("verify should not run")

    monkeypatch.setattr("gitconvoy.ghutil.gh_available", lambda: True)
    monkeypatch.setattr("gitconvoy.train.verify", boom)

    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo), no_verify=True)
    dest = json.loads((bom_repo / "bom" / "v1.4.1.json").read_text())
    assert dest["python"]["renglo-lib"] == "1.2.4"
    assert "verify" not in data


def test_take_renglo_yaml_keeps_console_host_and_wl_python(tmp_path: Path) -> None:
    """Adopt must not rewrite packages.console or drop hub/console pins."""
    bom_repo = tmp_path / "ops" / "apollo-bom"
    (bom_repo / "bom").mkdir(parents=True)
    (bom_repo / "console_bom").mkdir()
    (bom_repo / "bom" / "v0.1.1.json").write_text(
        json.dumps(
            {
                "version": "v0.1.1",
                "train": "2026-W34",
                "python": {
                    "renglo-lib": "0.0.7rc1",
                    "renglo-api": "0.0.9rc1",
                    "apollo-wl": "0.0.2rc1",
                },
            },
            indent=2,
        )
        + "\n"
    )
    (bom_repo / "console_bom" / "v0.1.1.json").write_text(
        json.dumps(
            {
                "version": "v0.1.1",
                "train": "2026-W34",
                "npm": {
                    "@renglo/console": "0.0.11-rc.1",
                    "@apollo/wl": "0.0.2-rc.1",
                },
            },
            indent=2,
        )
        + "\n"
    )
    (bom_repo / "renglo.yaml").write_text(
        """
name: apollo1
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: false
placement:
  hub: []
  peers: {}
registries:
- domain: apollo
  scopes:
  - '@apollo'
  - '@renglo'
packages:
  renglo-lib:
    python: renglo-lib
  renglo-api:
    python: renglo-api
  console:
    npm: '@renglo/console'
  apollo-wl:
    python: apollo-wl
    npm: '@apollo/wl'
release:
  bom: 0.1.1
  console: 0.1.1
""",
        encoding="utf-8",
    )
    lib = tmp_path / "dev" / "renglo-lib"
    lib.mkdir(parents=True)
    (lib / "pyproject.toml").write_text(
        '[project]\nname = "renglo-lib"\nversion = "0.0.8rc1"\n'
    )
    _write_tag_workflow(lib)
    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="stabilizing")
    train.add_repo(
        TrainRepo(
            id="renglo-lib",
            path="dev/renglo-lib",
            from_version="0.0.7rc1",
            to="0.0.8rc1",
            stable_tag="v0.0.8-rc.1",
        )
    )
    state.trains["2026-W34"] = train
    adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    hub = json.loads((bom_repo / "bom" / "v0.1.1.json").read_text())
    console = json.loads((bom_repo / "console_bom" / "v0.1.1.json").read_text())
    yaml_text = (bom_repo / "renglo.yaml").read_text()
    assert hub["python"]["apollo-wl"] == "0.0.2rc1"
    assert hub["python"]["renglo-lib"] == "0.0.8rc1"
    assert console["npm"]["@renglo/console"] == "0.0.11-rc.1"
    assert console["npm"]["@apollo/wl"] == "0.0.2-rc.1"
    assert "  console:\n    npm: '@renglo/console'" in yaml_text
    assert "release:\n  bom: 0.1.1\n  console: 0.1.1" in yaml_text


def test_unregistered_wl_is_pinned_by_stable_commit(tmp_path: Path) -> None:
    """A -wl pack whose scope is not in registries is pinned by commit, not version."""
    from conftest import git, init_repo

    bom_repo = tmp_path / "ops" / "liga-bom"
    (bom_repo / "bom").mkdir(parents=True)
    (bom_repo / "console_bom").mkdir()
    (bom_repo / "bom" / "v0.0.1.json").write_text(
        json.dumps(
            {
                "version": "v0.0.1",
                "train": "2026-W34",
                "python": {"renglo-lib": "0.0.16", "renglo-api": "0.0.17"},
                "npm": {},
                "repos": {},
            }
        )
        + "\n"
    )
    (bom_repo / "console_bom" / "v0.0.1.json").write_text(
        json.dumps(
            {
                "version": "v0.0.1",
                "train": "2026-W34",
                "npm": {"@renglo/console": "0.0.21"},
                "repos": {},
            }
        )
        + "\n"
    )
    (bom_repo / "renglo.yaml").write_text(
        """
name: liga
accounts:
  staging:
    id: "1"
    region: us-east-1
    enabled: true
  production:
    id: "1"
    region: us-east-1
    enabled: false
placement:
  hub:
  - renglo-lib
  peers: {}
registries:
- domain: renglo
  scopes:
  - '@renglo'
packages:
  renglo-lib:
    python: renglo-lib
  renglo-api:
    python: renglo-api
  console:
    npm: '@renglo/console'
  liga-wl:
    python: liga-wl
    npm: '@liga/wl'
release:
  bom: 0.0.1
  console: 0.0.1
""",
        encoding="utf-8",
    )
    lib = tmp_path / "dev" / "renglo-lib"
    lib.mkdir(parents=True)
    (lib / "pyproject.toml").write_text(
        '[project]\nname = "renglo-lib"\nversion = "0.0.16"\n'
    )
    _write_tag_workflow(lib)
    wl = init_repo(tmp_path / "dev" / "liga-wl", develop=False)
    (wl / "package.json").write_text('{"name":"@liga/wl","version":"0.0.2"}\n')
    (wl / "pyproject.toml").write_text(
        '[project]\nname = "liga-wl"\nversion = "0.0.2"\n'
    )
    wf = wl / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "publish-npm.yml").write_text("on:\n  push:\n    tags:\n      - 'v*'\n")
    git(wl, "add", "-A")
    git(wl, "commit", "-m", "Release 0.0.2")
    git(wl, "tag", "v0.0.2")
    git(wl, "remote", "add", "origin", "https://github.com/Ligaajusco/liga-wl.git")
    sha = git(wl, "rev-parse", "v0.0.2").stdout.strip()

    state = State(current_train="2026-W34")
    train = Train(name="2026-W34", branch="release/2026-W34", status="published")
    train.add_repo(
        TrainRepo(
            id="liga-wl",
            path="dev/liga-wl",
            from_version="0.0.1",
            to="0.0.2",
            stable_tag="v0.0.2",
        )
    )
    state.trains["2026-W34"] = train
    data = adopt_cmd.take(tmp_path, state, bom=str(bom_repo))
    hub = json.loads((bom_repo / "bom" / "v0.0.1.json").read_text())
    console = json.loads((bom_repo / "console_bom" / "v0.0.1.json").read_text())
    assert "liga-wl" not in hub.get("python", {})
    assert "@liga/wl" not in console.get("npm", {})
    assert hub["repos"]["Ligaajusco/liga-wl"]["commit"] == sha
    assert hub["repos"]["Ligaajusco/liga-wl"]["pipelines"] == ["backend"]
    assert hub["repos"]["Ligaajusco/liga-wl"]["path"] == "dev/liga-wl"
    assert console["repos"]["Ligaajusco/liga-wl"]["commit"] == sha
    assert console["repos"]["Ligaajusco/liga-wl"]["pipelines"] == ["console"]
    assert console["npm"]["@renglo/console"] == "0.0.21"
    git_rows = [
        row
        for row in data["pins"]
        if row.get("kind") == "git" and row.get("package") == "Ligaajusco/liga-wl"
    ]
    assert git_rows and git_rows[0]["pin"] == sha
