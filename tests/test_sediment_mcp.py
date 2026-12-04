import asyncio
import json
from pathlib import Path

import pytest

from douyin_wiki import sediment_mcp
from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork
from douyin_wiki.media_stage import PreparedVideo
from douyin_wiki.models import TranscriptSegment


def test_source_only_tools_complete_a_batch_and_undo(tmp_path, monkeypatch):
    vault = tmp_path / "test-vault"
    vault.mkdir()
    runtime = sediment_mcp.Runtime(vault, tmp_path / "state")
    monkeypatch.setattr(sediment_mcp, "_runtime", lambda: runtime)
    work_id = "7000000000000000001"
    url = f"https://www.douyin.com/video/{work_id}"

    async def inventory():
        return FavoriteInventory(
            account_id="fake",
            complete=True,
            works=[
                FavoriteWork(
                    work_id=work_id,
                    canonical_url=url,
                    title="示例",
                    duration_ms=2000,
                )
            ],
        )

    async def prepare(url, work_id, *, batch_id):
        return PreparedVideo(
            "示例",
            "作者",
            2,
            (TranscriptSegment(id=0, start_ms=0, end_ms=1000, text="自制测试"),),
            ("cover.png", b"fake cover"),
        )

    monkeypatch.setattr(runtime, "inventory", inventory)
    monkeypatch.setattr(runtime, "prepare", prepare)
    asyncio.run(sediment_mcp.refresh_favorites())
    path = runtime.batches.checklist
    path.write_text(path.read_text().replace("- [ ]", "- [x]"))
    batch = sediment_mcp.start_selected_batch()["id"]
    context = asyncio.run(sediment_mcp.get_import_context(batch))
    assert "自制测试" in json.dumps(context, ensure_ascii=False)
    assert "fake cover" not in str(context)
    restarted = sediment_mcp.Runtime(vault, tmp_path / "state")
    monkeypatch.setattr(sediment_mcp, "_runtime", lambda: restarted)
    assert asyncio.run(sediment_mcp.get_import_context(batch)) == context
    with pytest.raises(ValueError, match="已提供的片段"):
        sediment_mcp.submit_import_source(batch, work_id, "摘要", corrections={"9": "无效"})
    saved = sediment_mcp.submit_import_source(
        batch,
        work_id,
        "摘要",
        takeaways=["要点"],
        excerpts=[[0, "自制校对"]],
        corrections={"0": "自制校对"},
    )
    assert "自制校对" in Path(saved["source"]).read_text()
    assert "来源笔记" in Path(saved["report"]).read_text()
    preview = sediment_mcp.prepare_batch_undo(batch)
    assert len(preview["files"]) == 2
    sediment_mcp.undo_batch(batch, preview["confirmation"])
    assert "已入库 ·" not in path.read_text()
    assert not (vault / "raw").exists()


def test_runtime_rejects_main_vault_alias_and_state_inside_vault(tmp_path):
    main = tmp_path / "Main vault"
    main.mkdir()
    alias = tmp_path / "test-alias"
    alias.symlink_to(main, target_is_directory=True)
    with pytest.raises(ValueError, match="测试 Vault"):
        sediment_mcp.Runtime(alias, tmp_path / "state")
    test_vault = tmp_path / "test-vault"
    test_vault.mkdir()
    with pytest.raises(ValueError, match="Vault 外"):
        sediment_mcp.Runtime(test_vault, test_vault / "state")
    assert not list(main.iterdir()) and not list(test_vault.iterdir())


def test_checklist_parent_cannot_point_to_concepts(tmp_path, monkeypatch):
    vault = tmp_path / "test-vault"
    concepts = vault / "05 知识库/30-概念"
    concepts.mkdir(parents=True)
    (vault / "00 收件箱").symlink_to(concepts, target_is_directory=True)
    app = sediment_mcp.Runtime(vault, tmp_path / "state")
    monkeypatch.setattr(sediment_mcp, "_runtime", lambda: app)

    async def inventory():
        return FavoriteInventory(account_id="fake", complete=True)

    monkeypatch.setattr(app, "inventory", inventory)
    with pytest.raises(sediment_mcp.ImportConflict, match="符号链接"):
        asyncio.run(sediment_mcp.refresh_favorites())
    assert not list(concepts.iterdir())
