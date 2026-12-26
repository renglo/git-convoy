from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gitconvoy import gitutil
from gitconvoy import membership
from gitconvoy.errors import GitConvoyError
from gitconvoy.state import State, load, save
from gitconvoy.status import status
from gitconvoy.workspace import (
    bom_repos,
    ignored_repos,
    ops_repos,
    discover_repos,
    feature_repos,
    find_workspace,
    product_repos,
)

from conftest import git, init_repo


def _mark_aux(path: Path) -> None:
    (path / "gitconvoy.toml").write_text('role = "ops"\n')


def _mark_bom(path: Path) -> None:
    (path / "gitconvoy.toml").write_text('role = "bom"\n')


def test_feature_repos_excludes_ops_and_bom_when_membership_refreshed(
    workspace: Path,
) -> None:
    bootstrap = init_repo(workspace / "ops" / "bootstrap")
    bom = init_repo(workspace / "ops" / "example-bom", develop=False)
    init_repo(workspace / "ops" / "example-wl")
    publisher = init_repo(workspace / "ops" / "publisher")
    _mark_aux(bootstrap)
    _mark_aux(publisher)
    _mark_bom(bom)
    membership.refresh_membership(workspace, discover_repos(workspace))

    ids = {repo.id for repo in feature_repos(workspace)}
    assert "bootstrap" not in ids
    assert "example-wl" in ids
    assert "example-bom" not in ids
    assert "publisher" not in ids
    assert "renglo-lib" in ids
    assert "schd" in ids

    aux_ids = {repo.id for repo in ops_repos(workspace)}
    assert aux_ids == {"bootstrap", "publisher"}


def test_registry_role_is_not_product_ops_or_bom(workspace: Path) -> None:
    publisher = init_repo(workspace / "ops" / "example-registry", develop=False)
    (publisher / "gitconvoy.toml").write_text('role = "registry"\n')
    membership.refresh_membership(workspace, discover_repos(workspace))
    assert "example-registry" not in {repo.id for repo in product_repos(workspace)}
    assert "example-registry" not in {repo.id for repo in ops_repos(workspace)}
    assert "example-registry" not in {repo.id for repo in bom_repos(workspace)}
    assert membership.read_repo_role(publisher) == "registry"
    assert membership.is_ops_id(workspace, "example-registry") is False
    assert membership.is_bom_id(workspace, "example-registry") is False


def test_registry_role_beats_bom_suffix(workspace: Path) -> None:
    repo = init_repo(workspace / "ops" / "acme-publisher-bom", develop=False)
    (repo / "gitconvoy.toml").write_text('role = "registry"\n')
    membership.refresh_membership(workspace, discover_repos(workspace))
    assert membership.is_bom_id(workspace, "acme-publisher-bom") is False
    assert "acme-publisher-bom" not in {row.id for row in bom_repos(workspace)}
    assert "acme-publisher-bom" not in {row.id for row in product_repos(workspace)}


def test_aux_role_is_read_as_ops(tmp_path: Path) -> None:
    repo = tmp_path / "publisher"
    repo.mkdir()
    (repo / "gitconvoy.toml").write_text('role = "aux"\n')
    assert membership.read_repo_role(repo) == "ops"


def test_ops_marker_is_read_without_init(workspace: Path) -> None:
    bootstrap = init_repo(workspace / "ops" / "bootstrap")
    (bootstrap / "gitconvoy.toml").write_text('role = "ops"\n')
    assert "bootstrap" not in {repo.id for repo in product_repos(workspace)}
    assert "bootstrap" in {repo.id for repo in ops_repos(workspace)}
    assert membership.is_ops_id(workspace, "bootstrap") is True


def test_invalid_role_repo_is_skipped_without_init(workspace: Path) -> None:
    bootstrap = init_repo(workspace / "ops" / "bootstrap")
    (bootstrap / "gitconvoy.toml").write_text('role = "ops"\n')
    publisher = init_repo(workspace / "ops" / "publisher")
    (publisher / "gitconvoy.toml").write_text('role = "aux"\n')

    assert "bootstrap" in {repo.id for repo in ops_repos(workspace)}
    assert "publisher" not in {repo.id for repo in ops_repos(workspace)}
    assert "publisher" not in {repo.id for repo in product_repos(workspace)}


def test_without_ops_toml_unmarked_ops_are_product(workspace: Path) -> None:
    init_repo(workspace / "ops" / "publisher")
    discovered = {repo.id for repo in discover_repos(workspace)}
    assert "publisher" in discovered
    assert "publisher" in {repo.id for repo in product_repos(workspace)}
    assert "publisher" not in {repo.id for repo in ops_repos(workspace)}


def test_bom_id_fallback_without_membership(workspace: Path) -> None:
    init_repo(workspace / "ops" / "example-bom", develop=False)
    ids = {repo.id for repo in feature_repos(workspace)}
    assert "example-bom" not in ids


def test_discover_root_ops_repo_with_marker(workspace: Path) -> None:
    launcher = init_repo(workspace / "renglo-dev")
    (launcher / "gitconvoy.toml").write_text('role = "ops"\n')
    git(launcher, "add", "gitconvoy.toml")
    git(launcher, "commit", "-m", "marker")
    membership.refresh_membership(workspace, discover_repos(workspace))

    ids = {repo.id for repo in discover_repos(workspace)}
    assert "renglo-dev" in ids
    assert "renglo-dev" in {repo.id for repo in ops_repos(workspace)}
    assert "renglo-dev" not in {repo.id for repo in product_repos(workspace)}


def test_discover_root_repo_without_marker_is_product(workspace: Path) -> None:
    init_repo(workspace / "renglo-dev")
    found = {repo.id: repo.kind for repo in discover_repos(workspace)}
    assert found["renglo-dev"] == "product"
    assert "renglo-dev" in {repo.id for repo in product_repos(workspace)}


def test_flat_workspace_discovers_sibling_repos_not_the_root(tmp_path: Path) -> None:
    root = tmp_path / "azure_poc"
    init_repo(root)
    init_repo(root / "renglo-lib")
    tool = init_repo(root / "git-convoy")
    (tool / "gitconvoy.toml").write_text('role = "ops"\n')
    (root / "app").mkdir()

    found = {repo.id: repo for repo in discover_repos(root)}
    assert set(found) == {"renglo-lib", "git-convoy"}
    assert found["renglo-lib"].kind == "product"
    assert found["git-convoy"].kind == "ops"
    product = {repo.id for repo in product_repos(root)}
    assert product == {"renglo-lib"}
    assert {repo.id for repo in ops_repos(root)} == {"git-convoy"}


def test_find_workspace_from_nested_clone_uses_sibling_parent(tmp_path: Path) -> None:
    root = tmp_path / "azure_poc"
    root.mkdir()
    init_repo(root / "renglo-lib")
    tool = init_repo(root / "git-convoy")
    nested = tool / "gitconvoy"
    nested.mkdir()
    assert find_workspace(nested) == root.resolve()
    assert "renglo-lib" in {repo.id for repo in discover_repos(find_workspace(nested))}


def test_discover_root_product_marker_is_product(workspace: Path) -> None:
    launcher = init_repo(workspace / "renglo-dev")
    (launcher / "gitconvoy.toml").write_text('role = "product"\n')
    git(launcher, "add", "gitconvoy.toml")
    git(launcher, "commit", "-m", "marker")
    assert "renglo-dev" in {repo.id for repo in discover_repos(workspace)}
    assert "renglo-dev" in {repo.id for repo in product_repos(workspace)}


def test_discover_nested_clones_anywhere(workspace: Path) -> None:
    init_repo(workspace / "console")
    init_repo(workspace / "ops" / "publisher")
    init_repo(workspace / "gadgets" / "air")
    init_repo(workspace / "mesh")
    found = {repo.rel: repo.kind for repo in discover_repos(workspace)}
    assert found["console"] == "console"
    assert found["dev/renglo-lib"] == "core"
    assert found["extensions/schd"] == "extension"
    assert found["ops/publisher"] == "ops"
    assert found["gadgets/air"] == "product"
    assert found["mesh"] == "product"
    assert "air" in {repo.id for repo in product_repos(workspace)}


def test_nested_ops_marker_stays_off_the_product_sheet(workspace: Path) -> None:
    tool = init_repo(workspace / "tools" / "launcher")
    _mark_aux(tool)
    membership.refresh_membership(workspace, discover_repos(workspace))
    found = {repo.id: repo.kind for repo in discover_repos(workspace)}
    assert found["launcher"] == "ops"
    assert "launcher" in {repo.id for repo in ops_repos(workspace)}
    assert "launcher" not in {repo.id for repo in product_repos(workspace)}


def test_discover_does_not_enter_a_clone(workspace: Path) -> None:
    mesh = init_repo(workspace / "mesh")
    init_repo(mesh / "nested")
    ids = {repo.id for repo in discover_repos(workspace)}
    assert "mesh" in ids
    assert "nested" not in ids


def test_discover_skips_dependency_directories(workspace: Path) -> None:
    init_repo(workspace / "vendor" / "node_modules" / "leftpad")
    init_repo(workspace / "vendor" / "kept")
    ids = {repo.id for repo in discover_repos(workspace)}
    assert "kept" in ids
    assert "leftpad" not in ids


def test_discover_duplicate_folder_names_use_relative_ids(workspace: Path) -> None:
    init_repo(workspace / "gadgets" / "air")
    init_repo(workspace / "labs" / "air")
    ids = {repo.id for repo in discover_repos(workspace)}
    assert ids >= {"gadgets/air", "labs/air"}
    assert "air" not in ids


def test_discover_skips_ignored_ids_and_paths(workspace: Path) -> None:
    init_repo(workspace / "nrfxlib")
    init_repo(workspace / "test" / "cmock")
    init_repo(workspace / "mesh")
    save(workspace, State(ignore=["nrfxlib", "test/cmock"]))

    ids = {repo.id for repo in discover_repos(workspace)}
    assert "nrfxlib" not in ids
    assert "cmock" not in ids
    assert "mesh" in ids
    assert {repo.id for repo in ignored_repos(workspace)} == {"nrfxlib", "cmock"}
    assert "nrfxlib" not in {repo.id for repo in product_repos(workspace)}
    assert "cmock" not in {repo.id for repo in product_repos(workspace)}


def test_discover_skips_ignored_directory_prefix(workspace: Path) -> None:
    init_repo(workspace / "modules" / "lib" / "picolibc")
    init_repo(workspace / "modules" / "hal" / "nordic")
    init_repo(workspace / "mesh")
    save(workspace, State(ignore=["modules"]))

    ids = {repo.id for repo in discover_repos(workspace)}
    assert "picolibc" not in ids
    assert "nordic" not in ids
    assert "mesh" in ids
    assert {repo.rel for repo in ignored_repos(workspace)} == {
        "modules/lib/picolibc",
        "modules/hal/nordic",
    }


def test_ignore_survives_state_save(workspace: Path) -> None:
    save(workspace, State(ignore=["nrfxlib", "cmock"]))
    loaded = load(workspace)
    loaded.current_feature = "workspace-setup"
    save(workspace, loaded)
    assert load(workspace).ignore == ["nrfxlib", "cmock"]


def test_init_preserves_ignore_list(workspace: Path) -> None:
    from gitconvoy.initcmd import init

    init_repo(workspace / "nrfxlib")
    save(workspace, State(ignore=["nrfxlib"]))
    data = init(workspace, load(workspace))
    assert load(workspace).ignore == ["nrfxlib"]
    assert data["ignored"] == ["nrfxlib"]
    assert "nrfxlib" not in {row["id"] for row in data["repos"]}


def test_status_omits_ignored_dirty_repos(workspace: Path) -> None:
    vendor = init_repo(workspace / "nrfxlib")
    (vendor / "README.md").write_text("dirty vendor\n")
    mesh = init_repo(workspace / "mesh")
    (mesh / "README.md").write_text("dirty product\n")
    save(workspace, State(ignore=["nrfxlib"]))

    data = status(workspace, load(workspace))
    assert "nrfxlib" not in data["dirty"]
    assert "mesh" in data["dirty"]
    assert data["ignored"] == ["nrfxlib"]
    assert "nrfxlib" not in {row["id"] for row in data["repos"]}


def test_discover_ignores_the_workspace_directory_itself(workspace: Path) -> None:
    subprocess.run(
        ["git", "init", "-b", "main", str(workspace)],
        check=True,
        capture_output=True,
    )
    init_repo(workspace / "mesh")
    ids = {repo.id for repo in discover_repos(workspace)}
    assert "mesh" in ids
    assert workspace.name not in ids


def test_bom_suffix_excluded_when_ops_toml_lists_another_bom(
    workspace: Path,
) -> None:
    """Stale ops.toml must not turn example-bom into a product repo."""
    init_repo(workspace / "ops" / "example-bom", develop=False)
    membership.write_membership(workspace, ops=[], bom=["arbitium-bom"])
    ids = {repo.id for repo in product_repos(workspace)}
    assert "example-bom" not in ids
    assert "renglo-lib" in ids


def _raise_cwd(cls: type[Path]) -> Path:
    raise FileNotFoundError(2, "No such file or directory")


def test_find_workspace_falls_back_to_pwd(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "dev").mkdir()
    (tmp_path / "extensions").mkdir()
    monkeypatch.setattr(
        "gitconvoy.workspace.Path.cwd",
        classmethod(_raise_cwd),
    )
    monkeypatch.setenv("PWD", str(tmp_path))
    assert find_workspace() == tmp_path.resolve()


def test_find_workspace_missing_cwd_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        "gitconvoy.workspace.Path.cwd",
        classmethod(_raise_cwd),
    )
    monkeypatch.delenv("PWD", raising=False)
    with pytest.raises(GitConvoyError, match="current directory no longer exists"):
        find_workspace()


def test_integration_branch_prefers_develop_else_main(workspace: Path) -> None:
    bootstrap = workspace / "ops" / "bootstrap"
    init_repo(bootstrap)
    assert gitutil.integration_branch(bootstrap) == "develop"

    bom = workspace / "ops" / "example-bom"
    init_repo(bom, develop=False)
    assert gitutil.integration_branch(bom) == "main"
