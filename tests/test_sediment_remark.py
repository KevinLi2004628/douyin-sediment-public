"""The user's checklist remark reaches Codex as reference text, never as note content."""

import asyncio
from pathlib import Path

import pytest

from douyin_wiki import sediment_mcp
from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork
from douyin_wiki.inbox import row_remark
from douyin_wiki.media_stage import PreparedVideo
from douyin_wiki.models import TranscriptSegment

WORK_ID = "7000000000000000001"
LINK = f"[▶](<https://www.douyin.com/video/{WORK_ID}>)"


@pytest.mark.parametrize(
    ("row", "remark"),
    [
        (
            f"- [x] 标题 · @作者 · 1:05 · {LINK} // 评论区说第三步有坑 ^dy{WORK_ID}",
            "评论区说第三步有坑",
        ),
        (f"- [x] 标题 · @作者 · 1:05 · {LINK} ^dy{WORK_ID} // 旧写法备注", "旧写法备注"),
        (f"- [x] 标题 · {LINK} //   保留  中间空格   ^dy{WORK_ID}", "保留  中间空格"),
        (f"- [x] Python // 取整 · @作者 · {LINK} ^dy{WORK_ID}", ""),
        (f"- [x] ✅ 已入库 · 标题 · {LINK} → [[某来源]] // 已读 ^dy{WORK_ID}", "已读"),
        (f"- [ ] 标题 · @作者 · 1:05 · {LINK} ^dy{WORK_ID}", ""),
    ],
)
def test_row_remark_reads_only_the_users_note(row, remark):
    assert row_remark(row) == remark


@pytest.fixture
def batch(tmp_path, monkeypatch):
    vault = tmp_path / "test-vault"
    vault.mkdir()
    runtime = sediment_mcp.Runtime(vault, tmp_path / "state")
    monkeypatch.setattr(sediment_mcp, "_runtime", lambda: runtime)

    async def inventory():
        return FavoriteInventory(
            account_id="fake",
            complete=True,
            works=[
                FavoriteWork(
                    work_id=WORK_ID,
                    canonical_url=f"https://www.douyin.com/video/{WORK_ID}",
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
            None,
        )

    monkeypatch.setattr(runtime, "inventory", inventory)
    monkeypatch.setattr(runtime, "prepare", prepare)
    asyncio.run(sediment_mcp.refresh_favorites())
    path = runtime.batches.checklist
    path.write_text(
        path.read_text()
        .replace("- [ ]", "- [x]")
        .replace(f" ^dy{WORK_ID}", f" // 评论区：第三步要先备份 ^dy{WORK_ID}")
    )
    return sediment_mcp.start_selected_batch()["id"], path


def test_import_context_carries_the_remark_as_reference(batch):
    batch_id, _path = batch
    context = asyncio.run(sediment_mcp.get_import_context(batch_id))
    assert context["remark"] == "评论区：第三步要先备份"
    assert "参考" in context["remark_usage"]


def test_remark_edited_after_batch_start_is_the_one_codex_sees(batch):
    batch_id, path = batch
    asyncio.run(sediment_mcp.get_import_context(batch_id))
    path.write_text(path.read_text().replace("第三步要先备份", "其实第四步更关键"))
    context = asyncio.run(sediment_mcp.get_import_context(batch_id))
    assert context["remark"] == "评论区：其实第四步更关键"
    assert "自制测试" in str(context)


def test_removed_row_falls_back_to_the_remark_saved_at_batch_start(batch):
    batch_id, path = batch
    lines = [line for line in path.read_text().splitlines() if f"^dy{WORK_ID}" not in line]
    path.write_text("\n".join(lines) + "\n")
    context = asyncio.run(sediment_mcp.get_import_context(batch_id))
    assert context["remark"] == "评论区：第三步要先备份"


def test_remark_is_not_written_into_the_source_note(batch):
    batch_id, _path = batch
    asyncio.run(sediment_mcp.get_import_context(batch_id))
    saved = sediment_mcp.submit_import_source(
        batch_id, WORK_ID, "摘要", takeaways=["要点"], excerpts=[[0, "自制测试"]]
    )
    text = Path(saved["source"]).read_text()
    assert "第三步要先备份" not in text
    assert "## 我的备注" in text


def test_undecodable_checklist_falls_back_to_the_saved_row(batch):
    batch_id, path = batch
    path.write_bytes(path.read_bytes() + b"\n\xff\xfe broken\n")
    context = asyncio.run(sediment_mcp.get_import_context(batch_id))
    assert context["remark"] == "评论区：第三步要先备份"
