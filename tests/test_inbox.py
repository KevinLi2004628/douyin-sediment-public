from datetime import datetime

import pytest

from douyin_wiki import inbox
from douyin_wiki.inbox_render import ChecklistItem, render_checklist

NOW = datetime(2026, 11, 14, 21, 40)
LATER = datetime(2026, 11, 20, 9, 5)


def item(work_id):
    return ChecklistItem(
        work_id,
        f"作品 {work_id}",
        "测试作者",
        f"https://example.invalid/video/{work_id}",
        "2:14",
    )


def test_first_inventory_is_one_dated_group_in_source_order():
    output = render_checklist([item("02"), item("01")], NOW)
    assert "## 2026-11-14 清点（2 条）" in output
    assert output.index("^dy02") < output.index("^dy01")
    assert "2026-11-12" not in output
    assert "作品 01 · @测试作者 · 2:14 · [▶]" in output


def test_later_inventory_adds_new_group_on_top_and_keeps_old_group(tmp_path):
    path = tmp_path / "清单.md"
    lock = tmp_path / "inbox.lock"
    inbox.refresh_checklist(path, [item("01"), item("02")], NOW, lock_path=lock)
    inbox.refresh_checklist(path, [item("03"), item("01"), item("04")], LATER, lock_path=lock)
    output = path.read_text()
    assert output.index("## 2026-11-20 清点（2 条）") < output.index("## 2026-11-14 清点（2 条）")
    assert output.index("^dy03") < output.index("^dy04") < output.index("^dy01")
    assert output.count("🆕") == 2
    assert "共 4 条 · 本次新增 2" in output


def test_same_day_inventory_joins_todays_group(tmp_path):
    path = tmp_path / "清单.md"
    lock = tmp_path / "inbox.lock"
    inbox.refresh_checklist(path, [item("01")], NOW, lock_path=lock)
    inbox.refresh_checklist(path, [item("01"), item("02")], NOW, lock_path=lock)
    output = path.read_text()
    assert output.count("## 2026-11-14 清点") == 1
    assert "## 2026-11-14 清点（2 条）" in output
    assert output.index("^dy01") < output.index("^dy02")


def test_legacy_month_groups_are_kept_as_written(tmp_path):
    path = tmp_path / "清单.md"
    legacy = (
        "# 抖音待选清单\n> 更新于 2026-11-13 21:40 · 共 1 条 · 本次新增 1 · 已勾选 1 · 已入库 0\n"
        "\n## 2026-11（1 条）\n- [x] 旧行 · 2026-11-12 · [▶](<https://example.invalid/>) ^dy09\n"
    )
    path.write_text(legacy)
    inbox.refresh_checklist(path, [item("09"), item("10")], NOW, lock_path=tmp_path / "lock")
    output = path.read_text()
    assert output.index("## 2026-11-14 清点（1 条）") < output.index("## 2026-11（1 条）")
    assert "- [x] 旧行 · 2026-11-12" in output
    assert inbox.parse_selection(output) == ["09"]


def test_incremental_refresh_preserves_existing_checks_notes_and_order(tmp_path):
    path = tmp_path / "清单.md"
    lock = tmp_path / "state" / "inbox.lock"
    lock.parent.mkdir()
    inbox.refresh_checklist(path, [item("01"), item("02")], NOW, lock_path=lock)
    saved = (
        path.read_text()
        .replace(
            "- [ ] 🆕 作品 01",
            "- [x] 🆕 自己改过的标题",
        )
        .replace(" ^dy01", " //   保留空格  和链接 https://example.invalid/ ^dy01")
    )
    path.write_text(saved)

    inbox.refresh_checklist(path, [item("01"), item("03"), item("01")], LATER, lock_path=lock)
    output = path.read_text()
    assert inbox.parse_selection(output) == ["01"]
    assert "//   保留空格  和链接 https://example.invalid/ ^dy01" in output
    assert "自己改过的标题" in output
    assert output.count("^dy01") == 1
    assert output.count("🆕") == 1
    assert "^dy02" in output


@pytest.mark.parametrize(
    "row",
    [
        "- [X] 已选 [▶](<https://example.invalid/>) // 两个  空格 ^dy0001",
        "- [x] 已选 [▶](<https://example.invalid/>) ^dy0001 // 两个  空格",
    ],
)
def test_selection_accepts_both_remark_positions(row):
    assert inbox.parse_selection(row) == ["0001"]


@pytest.mark.parametrize(
    "rows",
    [
        "- [x] 损坏 ^dyabc",
        "- [x] 无标记 // 备注里有 ^dy123",
        "- [x] 重复 ^dy123\n- [ ] 重复 ^dy123",
        "- [x] 两个标记 ^dy123 ^dy456",
    ],
)
def test_invalid_or_duplicate_markers_stop_selection(rows):
    with pytest.raises(inbox.ChecklistConflict):
        inbox.parse_selection(rows)


def test_refresh_uses_edit_saved_before_replacement(tmp_path, monkeypatch):
    path = tmp_path / "清单.md"
    lock = tmp_path / "inbox.lock"
    original = render_checklist([item("01")], NOW)
    path.write_text(original)
    read_snapshot = inbox._read_snapshot
    reads = 0

    def edit_after_initial_read(target):
        nonlocal reads
        reads += 1
        if reads == 2:
            target.write_text(
                original.replace("- [ ]", "- [x]").replace(" ^dy01", " ^dy01 // 新备注")
            )
        return read_snapshot(target)

    monkeypatch.setattr(inbox, "_read_snapshot", edit_after_initial_read)
    inbox.refresh_checklist(path, [item("02")], NOW, lock_path=lock)
    assert " ^dy01 // 新备注" in path.read_text()
    assert inbox.parse_selection(path.read_text()) == ["01"]


def test_conflicting_clipboard_edit_leaves_existing_file(tmp_path):
    path = tmp_path / "清单.md"
    invalid = render_checklist([item("01")], NOW).replace("^dy01", "^dywrong")
    path.write_text(invalid)
    with pytest.raises(inbox.ChecklistConflict):
        inbox.refresh_checklist(path, [item("02")], NOW, lock_path=tmp_path / "lock")
    assert path.read_text() == invalid


def test_refresh_keeps_user_title_with_earlier_double_slashes(tmp_path):
    path = tmp_path / "清单.md"
    original = render_checklist([item("01")], NOW).replace("作品 01", "Python // 取整")
    path.write_text(original)
    inbox.refresh_checklist(path, [item("01")], NOW, lock_path=tmp_path / "lock")
    assert "Python // 取整" in path.read_text()


def test_unavailable_row_without_a_reason_has_no_empty_or_repeated_label():
    from dataclasses import replace

    from douyin_wiki.inbox_render import render_checklist_line

    line = render_checklist_line(replace(item("09"), status="unavailable"))
    assert "⚠️ 不可用 · 作品 09" in line
    assert "（）" not in line and "不可用（作品不可用）" not in line
    assert inbox.is_unavailable_row(line)
    detailed = render_checklist_line(replace(item("09"), status="unavailable", detail="视频已删除"))
    assert "⚠️ 不可用（视频已删除）· " in detailed


def test_inventory_marks_unavailable_works_without_repeating_the_label(tmp_path):
    from datetime import UTC, datetime

    from douyin_wiki.favorites import refresh_favorites
    from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork

    work = FavoriteWork(
        work_id="9", canonical_url="https://www.douyin.com/video/9", title="样例", available=False
    )
    path = tmp_path / "清单.md"
    refresh_favorites(
        FavoriteInventory(account_id="fake", works=[work], complete=True),
        path, datetime(2026, 11, 25, tzinfo=UTC), lock_path=tmp_path / "lock",
    )
    assert "不可用（作品不可用）" not in path.read_text()
    assert "⚠️ 不可用 · 样例" in path.read_text()
