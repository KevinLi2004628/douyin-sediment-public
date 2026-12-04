from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from douyin_wiki import import_batch
from douyin_wiki.database import Database

IDS = [str(7000000000000000000 + i) for i in range(1, 23)]


def service(tmp_path: Path, work_ids: list[str]):
    vault = tmp_path / "test-vault"
    checklist = vault / "00 收件箱/抖音待选清单.md"
    checklist.parent.mkdir(parents=True)
    checklist.write_text(
        "".join(
            f"- [x] 作品 {i} · [▶](<https://example.invalid/{i}>) // 备注 ^dy{i}\n"
            for i in work_ids
        )
    )
    batches = import_batch.ImportBatches(Database(tmp_path / "state/state.sqlite3"), vault)
    return batches, checklist


def note(work_id):
    return f'---\nvideo_id: "{work_id}"\n---\n# 测试\n'


def test_cap_and_existing_source(tmp_path):
    batches, checklist = service(tmp_path, IDS)
    batches.sources.mkdir(parents=True)
    (batches.sources / "以前导入.md").write_text(note(IDS[0]))
    batch = batches.start_selected_batch()
    assert batch.work_ids == IDS[1:21]
    assert batch.skipped == [IDS[0]]
    assert batch.remaining == 1
    assert f"[[以前导入]] // 备注 ^dy{IDS[0]}" in checklist.read_text()
    assert batches.start_selected_batch() == batch


@pytest.mark.parametrize(
    ("status", "topics", "candidate"),
    [("已整合", '["[[大模型后训练]]"]', '""'), ("已存档", "[]", '"大模型后训练与对齐"')],
)
def test_integrated_or_archived_source_is_skipped(tmp_path, status, topics, candidate):
    """接入规范 §10（2026-12-01）：已整合、已存档的旧笔记照常去重，不报错。"""
    batches, checklist = service(tmp_path, IDS[:2])
    batches.sources.mkdir(parents=True)
    (batches.sources / "以前导入.md").write_text(
        f'---\ntype: source\nvideo_id: "{IDS[0]}"\ntopics: {topics}\n'
        f"candidate_topic: {candidate}\nstatus: {status}\n---\n# 测试\n"
    )
    batch = batches.start_selected_batch()
    assert batch.work_ids == [IDS[1]]
    assert batch.skipped == [IDS[0]]
    assert f"[[以前导入]] // 备注 ^dy{IDS[0]}" in checklist.read_text()


def test_concurrent_start_reuses_batch(tmp_path):
    batches, _ = service(tmp_path, IDS[:1])
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: batches.start_selected_batch(), range(2))
    assert first == second


def test_first_failure_keeps_selection_second_unchecks(tmp_path):
    batches, checklist = service(tmp_path, IDS[:1])
    first = batches.start_selected_batch()
    batches.record_failure(first.id, IDS[0], "转写超时")
    batches.record_failure(first.id, IDS[0], "转写超时")
    assert "- [x] ❌ 失败 1 次" in checklist.read_text()
    second = batches.start_selected_batch()
    assert second.id != first.id
    batches.record_failure(second.id, IDS[0], "转写超时")
    assert "- [ ] ❌ 失败 2 次" in checklist.read_text()
    assert batches.start_selected_batch() is None


def test_resume_after_source_written_before_state_commit(tmp_path, monkeypatch):
    batches, checklist = service(tmp_path, IDS[:2])
    batch = batches.start_selected_batch()
    original = batches._mark_imported

    def interrupted(*args):
        raise InterruptedError

    monkeypatch.setattr(batches, "_mark_imported", interrupted)
    with pytest.raises(InterruptedError):
        batches.commit_source(batch.id, IDS[0], "作者-标题.md", note(IDS[0]))
    assert (batches.sources / "作者-标题.md").is_file()
    monkeypatch.setattr(batches, "_mark_imported", original)

    restarted = import_batch.ImportBatches(batches.db, batches.vault)
    assert restarted.start_selected_batch().id == batch.id
    assert restarted.get_import_batch(batch.id).pending == [IDS[1]]
    assert (
        restarted.commit_source(batch.id, IDS[0], "另一标题.md", note(IDS[0])).name
        == "作者-标题.md"
    )
    assert list(batches.sources.glob("*.md")) == [batches.sources / "作者-标题.md"]
    assert (
        f"✅ 已入库 · 作品 {IDS[0]} · [▶](<https://example.invalid/{IDS[0]}>)"
        " → [[作者-标题]] // 备注" in checklist.read_text()
    )


def test_recovery_refuses_changed_file(tmp_path, monkeypatch):
    batches, _ = service(tmp_path, IDS[:1])
    batch = batches.start_selected_batch()
    with monkeypatch.context() as patch:

        def interrupted(*args):
            raise InterruptedError

        patch.setattr(batches, "_mark_imported", interrupted)
        with pytest.raises(InterruptedError):
            batches.commit_source(batch.id, IDS[0], "作者-标题.md", note(IDS[0]))
    source = batches.sources / "作者-标题.md"
    source.write_text(note(IDS[0]) + "用户编辑\n")
    with pytest.raises(import_batch.ImportConflict):
        batches.start_selected_batch()
    assert source.read_text().endswith("用户编辑\n")


def test_user_can_reselect_after_second_failure(tmp_path):
    batches, checklist = service(tmp_path, IDS[:1])
    for _ in range(2):
        batch = batches.start_selected_batch()
        batches.record_failure(batch.id, IDS[0], "转写超时")
    checklist.write_text(checklist.read_text().replace("- [ ]", "- [x]"))
    assert batches.start_selected_batch().pending == [IDS[0]]


def test_retry_after_intent_written_before_source_exists(tmp_path, monkeypatch):
    batches, _ = service(tmp_path, IDS[:1])
    batch = batches.start_selected_batch()
    with monkeypatch.context() as patch:

        def interrupted(*args):
            raise InterruptedError

        patch.setattr(import_batch.os, "link", interrupted)
        with pytest.raises(InterruptedError):
            batches.commit_source(batch.id, IDS[0], "作者-标题.md", note(IDS[0]))
    assert list(batches.sources.iterdir()) == []
    restarted = import_batch.ImportBatches(batches.db, batches.vault)
    assert restarted.get_import_batch(batch.id).pending == [IDS[0]]
    saved = restarted.commit_source(batch.id, IDS[0], "另一标题.md", note(IDS[0]))
    assert saved.name == "作者-标题.md"
    assert restarted.get_import_batch(batch.id).pending == []


@pytest.mark.parametrize("category", ["login", "captcha", "rate_limit"])
def test_batch_pause_survives_restart_and_requires_explicit_resume(tmp_path, category):
    from douyin_wiki.errors import CollectionPausedError

    batches, checklist = service(tmp_path, IDS[:3])
    batch = batches.start_selected_batch()
    batches.commit_source(batch.id, IDS[0], f"{IDS[0]}.md", note(IDS[0]))

    batches.record_prepare_error(batch.id, IDS[1], CollectionPausedError(category))
    result = batches.get_import_batch(batch.id)
    assert result.pause_reason == category
    assert result.pending == IDS[1:3]
    assert "失败" not in checklist.read_text()

    restarted = import_batch.ImportBatches(batches.db, batches.vault)
    assert restarted.get_import_batch(batch.id).pause_reason == category
    restarted.resume_batch(batch.id)
    assert restarted.get_import_batch(batch.id).pause_reason is None
    assert restarted.get_import_batch(batch.id).pending == IDS[1:3]


@pytest.mark.parametrize("error_name", ["BrowserAuthRequiredError", "CookieRequiredError"])
def test_login_errors_pause_as_login(tmp_path, error_name):
    from douyin_wiki import errors

    batches, checklist = service(tmp_path, IDS[:2])
    batch = batches.start_selected_batch()
    batches.record_prepare_error(batch.id, IDS[0], getattr(errors, error_name)("需要登录"))
    result = batches.get_import_batch(batch.id)
    assert result.pause_reason == "login"
    assert result.pending == IDS[:2]
    assert "失败" not in checklist.read_text()


def test_unavailable_does_not_stop_other_works(tmp_path):
    from douyin_wiki.errors import VideoUnavailableError

    batches, checklist = service(tmp_path, IDS[:2])
    batch = batches.start_selected_batch()
    batches.record_prepare_error(batch.id, IDS[0], VideoUnavailableError("作品不可用"))
    assert batches.get_import_batch(batch.id).pending == [IDS[1]]
    batches.commit_source(batch.id, IDS[1], f"{IDS[1]}.md", note(IDS[1]))
    assert batches.get_import_batch(batch.id).pending == []
    assert "⚠️ 不可用" in checklist.read_text()
    assert "✅ 已入库" in checklist.read_text()
    assert batches.start_selected_batch().work_ids == []


def test_local_tool_failure_counts_as_ordinary_failure(tmp_path):
    from douyin_wiki.errors import ExternalToolError

    batches, checklist = service(tmp_path, IDS[:2])
    batch = batches.start_selected_batch()
    batches.record_prepare_error(batch.id, IDS[0], ExternalToolError("转写失败"))
    result = batches.get_import_batch(batch.id)
    assert result.pause_reason is None
    assert result.pending == [IDS[1]]
    assert "❌ 失败 1 次" in checklist.read_text()
