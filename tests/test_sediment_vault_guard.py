"""The runtime must never target a protected vault, whatever it is called or linked as."""

import pytest

from douyin_wiki import sediment_mcp


@pytest.fixture
def paths(tmp_path):
    protected = tmp_path / "笔记" / "我的主库"  # deliberately not named "Main vault"
    protected.mkdir(parents=True)
    test_vault = tmp_path / "抖音测试库"
    test_vault.mkdir()
    return protected, test_vault, tmp_path / "state"


def runtime(vault, state, protected):
    return sediment_mcp.Runtime(vault, state, protected=(protected,))


def test_unrelated_test_vault_is_accepted(paths):
    protected, vault, state = paths
    assert runtime(vault, state, protected).root == state


def test_protected_vault_itself_is_refused_whatever_its_name(paths):
    protected, _vault, state = paths
    with pytest.raises(ValueError, match="受保护"):
        runtime(protected, state, protected)


def test_symlink_alias_of_a_protected_vault_is_refused(paths, tmp_path):
    protected, _vault, state = paths
    alias = tmp_path / "看起来无害"
    alias.symlink_to(protected, target_is_directory=True)
    with pytest.raises(ValueError, match="受保护"):
        runtime(alias, state, protected)


def test_folder_inside_a_protected_vault_is_refused(paths):
    protected, _vault, state = paths
    inner = protected / "05 知识库"
    inner.mkdir()
    with pytest.raises(ValueError, match="受保护"):
        runtime(inner, state, protected)


def test_parent_folder_containing_a_protected_vault_is_refused(paths):
    protected, _vault, state = paths
    with pytest.raises(ValueError, match="受保护"):
        runtime(protected.parent, state, protected)


def test_protected_path_that_does_not_exist_is_an_error_not_silence(paths, tmp_path):
    _protected, vault, state = paths
    with pytest.raises(ValueError, match="不存在"):
        runtime(vault, state, tmp_path / "写错的路径")


def test_production_entry_requires_the_protected_list(tmp_path, monkeypatch):
    from types import SimpleNamespace

    vault = tmp_path / "test-vault"
    vault.mkdir()
    sediment_mcp._runtime.cache_clear()
    monkeypatch.setattr(sediment_mcp, "load_config", lambda: SimpleNamespace(vault_path=vault))
    monkeypatch.setenv("DOUYIN_WIKI_CONFIG", "x")
    monkeypatch.setenv("DOUYIN_SEDIMENT_STATE", str(tmp_path / "state"))
    monkeypatch.delenv("DOUYIN_SEDIMENT_PROTECTED_VAULTS", raising=False)
    with pytest.raises(ValueError, match="DOUYIN_SEDIMENT_PROTECTED_VAULTS"):
        sediment_mcp._runtime()
    sediment_mcp._runtime.cache_clear()


def test_production_entry_passes_the_listed_vaults_to_the_runtime(paths, monkeypatch):
    from types import SimpleNamespace

    protected, vault, state = paths
    sediment_mcp._runtime.cache_clear()
    monkeypatch.setattr(sediment_mcp, "load_config", lambda: SimpleNamespace(vault_path=protected))
    monkeypatch.setenv("DOUYIN_WIKI_CONFIG", "x")
    monkeypatch.setenv("DOUYIN_SEDIMENT_STATE", str(state))
    monkeypatch.setenv("DOUYIN_SEDIMENT_PROTECTED_VAULTS", str(protected))
    with pytest.raises(ValueError, match="受保护"):
        sediment_mcp._runtime()
    sediment_mcp._runtime.cache_clear()
