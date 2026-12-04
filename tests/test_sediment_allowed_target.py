"""Production may write to exactly one protected vault, named twice on purpose.

The protected list keeps listing the real vault, so development and test
configurations still refuse it. Only a configuration that also names that very
directory in ``DOUYIN_SEDIMENT_ALLOWED_TARGET`` may use it as the target, and
even then the state and browser directories must stay outside it.
"""

from types import SimpleNamespace

import pytest

from douyin_wiki import sediment_guard, sediment_mcp

ALLOWED = "DOUYIN_SEDIMENT_ALLOWED_TARGET"


@pytest.fixture
def main_vault(tmp_path):
    vault = tmp_path / "iCloud" / "Main vault"
    (vault / "05 知识库" / "30-概念").mkdir(parents=True)
    return vault


@pytest.fixture
def other_protected(tmp_path):
    other = tmp_path / "另一个库"
    other.mkdir()
    return other


def test_without_the_allowance_the_main_vault_is_still_refused(main_vault, tmp_path):
    with pytest.raises(ValueError, match="受保护|测试 Vault"):
        sediment_mcp.Runtime(main_vault, tmp_path / "state", protected=(main_vault,))


def test_allowed_target_lets_the_runtime_use_that_exact_vault(main_vault, tmp_path):
    runtime = sediment_mcp.Runtime(
        main_vault, tmp_path / "state", protected=(main_vault,), allowed=main_vault
    )
    assert runtime.batches.vault == main_vault


def test_allowed_target_matches_symlink_aliases_by_identity(main_vault, tmp_path):
    alias = tmp_path / "别名"
    alias.symlink_to(main_vault, target_is_directory=True)
    runtime = sediment_mcp.Runtime(
        alias, tmp_path / "state", protected=(main_vault,), allowed=main_vault
    )
    assert runtime.root == tmp_path / "state"


def test_allowance_does_not_open_a_folder_inside_the_vault(main_vault, tmp_path):
    inner = main_vault / "05 知识库"
    with pytest.raises(ValueError, match="受保护"):
        sediment_mcp.Runtime(inner, tmp_path / "state", protected=(main_vault,), allowed=main_vault)


def test_allowance_does_not_open_a_parent_folder(main_vault, tmp_path):
    with pytest.raises(ValueError, match="受保护"):
        sediment_mcp.Runtime(
            main_vault.parent, tmp_path / "state", protected=(main_vault,), allowed=main_vault
        )


def test_allowance_must_name_a_protected_vault_exactly(main_vault, tmp_path):
    with pytest.raises(ValueError, match=ALLOWED):
        sediment_mcp.Runtime(
            main_vault / "05 知识库",
            tmp_path / "state",
            protected=(main_vault,),
            allowed=main_vault / "05 知识库",
        )


def test_other_protected_vaults_stay_protected(main_vault, other_protected, tmp_path):
    with pytest.raises(ValueError, match="受保护"):
        sediment_mcp.Runtime(
            other_protected,
            tmp_path / "state",
            protected=(main_vault, other_protected),
            allowed=main_vault,
        )


def test_state_inside_the_allowed_vault_is_still_refused(main_vault):
    with pytest.raises(ValueError, match="受保护|Vault 外"):
        sediment_mcp.Runtime(
            main_vault, main_vault / ".state", protected=(main_vault,), allowed=main_vault
        )


def test_profile_inside_the_allowed_vault_is_still_refused(main_vault, tmp_path):
    with pytest.raises(ValueError, match="受保护"):
        sediment_guard.check_working_paths(
            main_vault,
            tmp_path / "state",
            main_vault / ".profile",
            (main_vault,),
            allowed=main_vault,
        )


def test_allowed_target_reads_the_environment(main_vault, monkeypatch):
    monkeypatch.delenv(ALLOWED, raising=False)
    assert sediment_guard.allowed_target() is None
    monkeypatch.setenv(ALLOWED, "  ")
    assert sediment_guard.allowed_target() is None
    monkeypatch.setenv(ALLOWED, str(main_vault))
    assert sediment_guard.allowed_target() == main_vault


def test_allowed_target_that_does_not_exist_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv(ALLOWED, str(tmp_path / "写错的路径"))
    with pytest.raises(ValueError, match="不存在"):
        sediment_guard.allowed_target()


def test_production_entry_passes_the_allowance_to_the_runtime(main_vault, tmp_path, monkeypatch):
    sediment_mcp._runtime.cache_clear()
    config = SimpleNamespace(vault_path=main_vault, browser_profile_dir=tmp_path / "profile")
    monkeypatch.setattr(sediment_mcp, "load_config", lambda: config)
    monkeypatch.setenv("DOUYIN_WIKI_CONFIG", "x")
    monkeypatch.setenv("DOUYIN_SEDIMENT_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("DOUYIN_SEDIMENT_PROTECTED_VAULTS", str(main_vault))
    monkeypatch.delenv(ALLOWED, raising=False)
    with pytest.raises(ValueError, match="受保护|测试 Vault"):
        sediment_mcp._runtime()
    sediment_mcp._runtime.cache_clear()
    monkeypatch.setenv(ALLOWED, str(main_vault))
    assert sediment_mcp._runtime().batches.vault == main_vault
    sediment_mcp._runtime.cache_clear()


def test_login_entry_accepts_the_allowed_vault(main_vault, tmp_path, monkeypatch):
    from douyin_wiki import sediment_auth
    from douyin_wiki.adapters import egress
    from douyin_wiki.config import MediaSettings

    calls = []

    class FakeBrowser:
        def __init__(self, settings, profile_dir):
            pass

        async def logout(self):
            calls.append("logout")

    config = SimpleNamespace(
        vault_path=main_vault, media=MediaSettings(), browser_profile_dir=tmp_path / "profile"
    )
    monkeypatch.setattr(sediment_auth, "load_config", lambda: config)
    monkeypatch.setattr(sediment_auth, "PlaywrightImageNoteDownloader", FakeBrowser)
    monkeypatch.setattr(egress, "ledger", egress.HostLedger())
    monkeypatch.setenv("DOUYIN_WIKI_CONFIG", "x")
    monkeypatch.setenv("DOUYIN_SEDIMENT_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("DOUYIN_SEDIMENT_PROTECTED_VAULTS", str(main_vault))
    monkeypatch.delenv(ALLOWED, raising=False)
    with pytest.raises(ValueError, match="受保护"):
        sediment_auth.main(["logout"])
    assert calls == []
    monkeypatch.setenv(ALLOWED, str(main_vault))
    assert sediment_auth.main(["logout"]) == 0
    assert calls == ["logout"]
    assert sorted(p.name for p in main_vault.iterdir()) == ["05 知识库"]
