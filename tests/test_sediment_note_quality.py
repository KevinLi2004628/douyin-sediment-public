"""Note quality rules for imported source notes: paragraphs, proofreading and section counts."""

import asyncio
import json
from pathlib import Path

import pytest

from douyin_wiki import sediment_mcp
from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork
from douyin_wiki.media_stage import PreparedVideo, join_spoken_segments, reflow_ocr_pages
from douyin_wiki.models import TranscriptSegment

FULL = "金融文本的价值往往在于识别相对预期的新变"  # 20 CJK characters: a full line


# --- The tool rebuilds paragraphs from OCR lines -------------------------


def test_full_lines_are_joined_and_a_short_line_ends_the_paragraph():
    page = "\n".join([FULL, FULL, "化。", "六类基本能力", FULL, "结尾。"])
    assert reflow_ocr_pages([page]) == [FULL + FULL + "化。", "六类基本能力", FULL + "结尾。"]


def test_list_markers_start_new_paragraphs():
    page = "\n".join(
        [FULL, FULL, "• 分类：按主题整理文本。", "•问答：让使用者用自然语", "言查询。"]
    )
    # A line that is short because the item ended stays its own paragraph,
    # and a bullet never gets glued to the line before it.
    paragraphs = reflow_ocr_pages([page])
    assert paragraphs[0] == FULL + FULL
    assert paragraphs[1] == "• 分类：按主题整理文本。"
    assert paragraphs[2].startswith("•问答")


def test_numbered_items_start_new_paragraphs():
    page = "\n".join(
        [
            FULL,
            FULL,
            FULL,
            "1. 金融文本的价值往往在于识别相对预期的新",
            "变化。",
            "2.检索质量与生成能力同样重要。",
        ]
    )
    paragraphs = reflow_ocr_pages([page])
    assert paragraphs[1] == "1. 金融文本的价值往往在于识别相对预期的新变化。"
    assert paragraphs[2] == "2.检索质量与生成能力同样重要。"


def test_sentence_continues_across_images_without_image_labels():
    first = "\n".join([FULL, FULL, FULL, "由大语言模型归纳并检查回答是否得到原文支"])
    second = "\n".join(["持。合规流程则可能同时使用分类实体抽取异", FULL, "短句。"])
    paragraphs = reflow_ocr_pages([first, second])
    joined = "\n".join(paragraphs)
    assert "原文支持。合规流程" in joined
    assert "图" not in joined.replace(FULL, "")


def test_short_last_line_of_an_image_ends_the_paragraph():
    first = "\n".join([FULL, FULL, FULL, "结束。"])
    second = "\n".join([FULL, FULL, "新段落。"])
    assert reflow_ocr_pages([first, second]) == [FULL * 3 + "结束。", FULL * 2 + "新段落。"]


def test_heading_after_a_finished_sentence_starts_a_new_paragraph():
    first = "\n".join([FULL, FULL, FULL, "因此系统效果取决于工程配合，并不会自动解决。"])
    second = "\n".join(["新闻分析：重点是预期差", FULL, "结尾。"])
    assert reflow_ocr_pages([first, second]) == [
        FULL * 3 + "因此系统效果取决于工程配合，并不会自动解决。",
        "新闻分析：重点是预期差",
        FULL + "结尾。",
    ]


def test_latin_words_split_across_lines_get_a_space():
    page = "\n".join(
        [
            "Tower Research Capital 成立于 1998年，是一家",
            "global 量化交易机构，以系统化交易和低延迟技术",
            "著称。",
        ]
    )
    assert reflow_ocr_pages([page]) == [
        "Tower Research Capital 成立于 1998年，是一家global 量化交易机构，"
        "以系统化交易和低延迟技术著称。"
    ]
    page = "\n".join(
        [
            "金融自然语言处理与通用模型的差异在于 Tower",
            "Research 的观点，以及其他机构的大量研究报告",
            "结束。",
        ]
    )
    assert reflow_ocr_pages([page])[0].startswith(
        "金融自然语言处理与通用模型的差异在于 Tower Research"
    )


def test_page_numbers_and_link_marks_are_removed_but_degrees_kept():
    page = "\n".join(
        [FULL, "是一家全球量化交易°机构，温度约 30°左右，合计", "100", "结束。", "201"]
    )
    assert reflow_ocr_pages([page]) == [FULL + "是一家全球量化交易机构，温度约 30°左右，合计结束。"]


def test_blank_and_empty_pages_are_skipped():
    assert reflow_ocr_pages(["", "  \n\n", "只有一句。"]) == ["只有一句。"]


@pytest.mark.asyncio
async def test_image_note_segments_are_paragraphs_without_image_labels(tmp_path):
    from types import SimpleNamespace

    from douyin_wiki import media_stage
    from douyin_wiki.models import OCRObservation

    async def download(url, work_id, directory):
        files = []
        for index in (1, 2):
            file = directory / f"{index}.png"
            file.write_bytes(b"image")
            files.append(str(file))
        return SimpleNamespace(image_paths=files, title="图文", author="示例")

    async def recognize(frames):
        return [
            OCRObservation(
                source_index=1,
                text="\n".join([FULL, FULL, "由此可见检查回答是否得到原文支持的重要"]),
            ),
            OCRObservation(source_index=2, text="\n".join(["性。", "1", "第二段。"])),
        ]

    prepared = await media_stage.prepare_image_note(
        tmp_path / "runtime",
        tmp_path / "test-vault",
        "123",
        "https://www.douyin.com/note/123",
        download=download,
        recognize=recognize,
    )
    texts = [row["text"] for row in prepared.text_for_codex()["segments"]]
    assert texts == [FULL + FULL + "由此可见检查回答是否得到原文支持的重要性。", "第二段。"]
    assert [row["id"] for row in prepared.text_for_codex()["segments"]] == [1, 2]


# --- submit_import_source asks Codex for the full note ---------------

VIDEO_ID = "7000000000000000001"
NOTE_ID = "7000000000000000002"


def _start_batch(tmp_path, monkeypatch, work_id, segments=None):
    vault = tmp_path / "test-vault"
    vault.mkdir()
    runtime = sediment_mcp.Runtime(vault, tmp_path / "state")
    monkeypatch.setattr(sediment_mcp, "_runtime", lambda: runtime)
    if work_id == NOTE_ID:
        work = FavoriteWork(
            work_id=NOTE_ID,
            canonical_url=f"https://www.douyin.com/note/{NOTE_ID}",
            title="图文",
            source_kind="image_note",
            image_count=1,
        )
        prepared = PreparedVideo(
            "图文",
            "作者",
            None,
            tuple(
                TranscriptSegment(id=index, start_ms=0, end_ms=0, text=text)
                for index, text in enumerate(segments or ("第一段原文。", "第二段投妍流程。"), 1)
            ),
            None,
            (("图01.png", b"image"),),
        )
    else:
        work = FavoriteWork(
            work_id=VIDEO_ID,
            canonical_url=f"https://www.douyin.com/video/{VIDEO_ID}",
            title="视频",
            duration_ms=2000,
        )
        prepared = PreparedVideo(
            "视频",
            "作者",
            2,
            tuple(
                TranscriptSegment(id=index, start_ms=index * 30000, end_ms=0, text=text)
                for index, text in enumerate(segments or ("自制测试口播",))
            ),
            None,
        )

    async def inventory():
        return FavoriteInventory(account_id="fake", complete=True, works=[work])

    async def prepare(url, work_id, *, batch_id):
        return prepared

    monkeypatch.setattr(runtime, "inventory", inventory)
    monkeypatch.setattr(runtime, "prepare", prepare)
    asyncio.run(sediment_mcp.refresh_favorites())
    path = runtime.batches.checklist
    path.write_text(path.read_text().replace("- [ ]", "- [x]"))
    batch_id = sediment_mcp.start_selected_batch()["id"]
    asyncio.run(sediment_mcp.get_import_context(batch_id))
    return batch_id


@pytest.fixture
def batch(tmp_path, monkeypatch):
    return _start_batch(tmp_path, monkeypatch, VIDEO_ID)


@pytest.fixture
def note_batch(tmp_path, monkeypatch):
    return _start_batch(tmp_path, monkeypatch, NOTE_ID)


def test_submission_without_takeaways_is_rejected(batch):
    with pytest.raises(ValueError, match="要点"):
        sediment_mcp.submit_import_source(batch, VIDEO_ID, "摘要", excerpts=[[0, "自制测试"]])


def test_submission_without_excerpts_is_rejected(batch):
    with pytest.raises(ValueError, match="原文片段"):
        sediment_mcp.submit_import_source(batch, VIDEO_ID, "摘要", takeaways=["一条要点"])


def test_no_content_submission_skips_the_check(batch):
    saved = sediment_mcp.submit_import_source(batch, VIDEO_ID, "", no_content=True)
    assert Path(saved["source"]).exists()


def test_video_keeps_timestamped_excerpts(batch):
    saved = sediment_mcp.submit_import_source(
        batch, VIDEO_ID, "摘要", takeaways=["一条要点"], excerpts=[[0, "自制测试"]]
    )
    text = Path(saved["source"]).read_text()
    assert "## 带时间戳的原文片段\n\n- [00:00] 自制测试" in text
    assert "## 原文摘录" not in text


def test_image_note_uses_plain_excerpts_and_paragraphs(note_batch):
    saved = sediment_mcp.submit_import_source(
        note_batch,
        NOTE_ID,
        "摘要",
        takeaways=["一条要点"],
        excerpts=[[0, "第二段投研流程。"]],
        corrections={"2": "第二段投研流程。"},
    )
    text = Path(saved["source"]).read_text()
    assert "## 原文摘录\n\n- 第二段投研流程。\n" in text
    assert "带时间戳" not in text
    assert "[00:00]" not in text
    assert "## 完整逐字稿\n\n第一段原文。\n\n第二段投研流程。\n" in text


def test_submit_tool_explains_what_codex_must_fill():
    doc = sediment_mcp.submit_import_source.__doc__ or ""
    for word in ("takeaways", "excerpts", "actions", "corrections", "图文"):
        assert word in doc
    tool = asyncio.run(sediment_mcp.mcp.list_tools())
    described = {item.name: item.description or "" for item in tool}
    assert "takeaways" in described["submit_import_source"]


def test_server_instructions_require_proofreading_and_full_notes():
    text = sediment_mcp.mcp.instructions or ""
    assert "逐段校对" in text
    assert "要点" in text and "原文片段" in text


# --- Paragraph and proofreading edge cases -------------------------------------


def test_spoken_segments_break_at_the_first_sentence_end_after_each_boundary():
    texts = ["第一句。第二句的前", "半部分。第三句。第四句", "结束了。"]
    assert join_spoken_segments(texts) == "第一句。第二句的前半部分。\n\n第三句。第四句结束了。"


def test_spoken_segments_without_punctuation_break_at_the_boundary():
    assert join_spoken_segments(["没有标点的一段", "另一段也没有", ""]) == (
        "没有标点的一段\n\n另一段也没有"
    )
    assert join_spoken_segments(["结尾正好是句号。", "下一段。"]) == "结尾正好是句号。\n\n下一段。"


def test_video_transcript_is_rebuilt_and_quotes_may_cross_segments(tmp_path, monkeypatch):
    batch = _start_batch(
        tmp_path,
        monkeypatch,
        VIDEO_ID,
        segments=("第一句。第二句的前", "半部分。第三句。"),
    )
    saved = sediment_mcp.submit_import_source(
        batch, VIDEO_ID, "摘要", takeaways=["要点"], excerpts=[[12.5, "第二句的前半部分。"]]
    )
    text = Path(saved["source"]).read_text()
    assert "## 完整逐字稿\n\n第一句。第二句的前半部分。\n\n第三句。\n" in text
    assert "- [00:12] 第二句的前半部分。" in text


def test_excerpt_seconds_may_be_a_decimal_string(batch):
    tool = asyncio.run(
        sediment_mcp.mcp.call_tool(
            "submit_import_source",
            {
                "batch_id": batch,
                "work_id": VIDEO_ID,
                "summary": "摘要",
                "takeaways": ["要点"],
                "excerpts": [["90.32", "自制测试"]],
            },
        )
    )
    assert "source" in json.dumps(tool, ensure_ascii=False, default=str)


def test_rejection_reason_reaches_codex(batch):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="缺少要点"):
        asyncio.run(
            sediment_mcp.mcp.call_tool(
                "submit_import_source",
                {"batch_id": batch, "work_id": VIDEO_ID, "summary": "摘要"},
            )
        )


def test_short_noise_paragraph_can_be_removed_and_is_reported(tmp_path, monkeypatch):
    batch = _start_batch(
        tmp_path, monkeypatch, NOTE_ID, segments=("小抖音号：1214561623", "正文第一段。")
    )
    saved = sediment_mcp.submit_import_source(
        batch,
        NOTE_ID,
        "摘要",
        takeaways=["要点"],
        excerpts=[[0, "正文第一段。"]],
        corrections={"1": ""},
    )
    text = Path(saved["source"]).read_text()
    assert "小抖音号" not in text
    assert "## 完整逐字稿\n\n正文第一段。\n" in text
    report = Path(saved["report"]).read_text()
    assert "校对删除" in report and "小抖音号：1214561623" in report


def test_long_paragraph_cannot_be_emptied(tmp_path, monkeypatch):
    long = "这是一段很长的正文，" * 5
    batch = _start_batch(tmp_path, monkeypatch, NOTE_ID, segments=(long, "第二段。"))
    with pytest.raises(ValueError, match="40 字"):
        sediment_mcp.submit_import_source(
            batch,
            NOTE_ID,
            "摘要",
            takeaways=["要点"],
            excerpts=[[0, "第二段。"]],
            corrections={"1": " "},
        )


def test_instructions_forbid_cutting_content_after_a_rejection():
    text = sediment_mcp.mcp.instructions or ""
    assert "被拒" in text and "不得删减" in text


# --- More paragraph and proofreading edge cases ------------------------------


def test_review_reason_is_only_for_transcription_doubts():
    doc = sediment_mcp.submit_import_source.__doc__ or ""
    assert "只用于转写或识别质量" in doc
    assert "作者说法" in doc


def test_missing_voiceover_is_a_review_reason_only_for_videos():
    """2026-12-01：图文本来就没有口播，不能因此标待核对。"""
    doc = sediment_mcp.submit_import_source.__doc__ or ""
    assert "视频没有口播" in doc
    assert "图文没有口播不算" in doc


def test_skipped_rows_show_the_work_title_in_the_report(batch):
    sediment_mcp.submit_import_source(
        batch, VIDEO_ID, "摘要", takeaways=["要点"], excerpts=[[0, "自制测试"]]
    )
    again = sediment_mcp.start_selected_batch()
    report = sediment_mcp._runtime().batches.checklist.parent / f"抖音批次报告 {again['id']}.md"
    text = report.read_text()
    assert "- 视频：已入库" in text
    assert "✅ 已入库：" not in text


def test_undoing_an_undone_batch_says_so(batch):
    sediment_mcp.submit_import_source(
        batch, VIDEO_ID, "摘要", takeaways=["要点"], excerpts=[[0, "自制测试"]]
    )
    preview = sediment_mcp.prepare_batch_undo(batch)
    assert preview["already_undone"] is False
    first = sediment_mcp.undo_batch(batch, preview["confirmation"])
    assert first["already_undone"] is False
    again = sediment_mcp.prepare_batch_undo(batch)
    assert again["already_undone"] is True and "已撤销过" in again["note"]
    second = sediment_mcp.undo_batch(batch, again["confirmation"])
    assert second["already_undone"] is True and "没有移动" in second["note"]
