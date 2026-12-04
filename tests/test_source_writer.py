from datetime import datetime

import pytest
import yaml

from douyin_wiki import source_writer as writer
from tests.test_import_batch import IDS, service


def render(**overrides):
    params = dict(
        work_id=IDS[0],
        title="表格 / 练习 #话题 😀",
        author="案例@提及",
        url=f"https://www.douyin.com/video/{IDS[0]}",
        captured=datetime(2026, 11, 14, 20, 30),
        duration_seconds=510,
        summary="练习说明",
        transcript="这是一段逐字稿。",
        excerpts=[(42, "这是一段逐字稿。")],
        candidate_topic="表格练习",
    )
    return writer.render_source(**(params | overrides))


def test_source_format_quotes_id_and_keeps_title():
    source = render()
    assert source.name == "案例-表格 练习.md"
    header, body = source.markdown.split("---\n")[1:]
    assert f'video_id: "{IDS[0]}"' in header
    data = yaml.safe_load(header)
    assert data["video_id"] == IDS[0] and data["duration"] == "08:30"
    assert "# 表格 / 练习 #话题 😀" in body
    assert "- [00:42] 这是一段逐字稿。" in body
    assert body.endswith("## 我的备注\n")


def test_image_and_no_content():
    image = render(
        url=f"https://www.douyin.com/note/{IDS[0]}",
        duration_seconds=None,
        author="",
        transcript="图片文字",
        excerpts=[],
    )
    assert image.name.startswith("未知作者-")
    assert 'duration: ""' in image.markdown
    assert "> 时长" not in image.markdown
    blank = render(no_content=True, transcript="", excerpts=[])
    assert "status: 待核对" in blank.markdown
    assert blank.no_content


def test_source_rejects_fabricated_quotes_and_external_links():
    with pytest.raises(ValueError, match="逐字稿"):
        render(excerpts=[(0, "编造的原话")])
    with pytest.raises(ValueError, match="抖音"):
        render(url="https://example.invalid/video/" + IDS[0])


def test_save_rejects_topics_without_matching_filename_and_keeps_existing_note(tmp_path):
    batches, _ = service(tmp_path, IDS[:1])
    batch = batches.start_selected_batch()
    source = render(topics=["估值"], candidate_topic="")
    with pytest.raises(ValueError, match="主题"):
        writer.save_source(batches, batch.id, source)
    topics = batches.vault / "05 知识库/20-主题研究"
    topics.mkdir(parents=True)
    topic = topics / "估值.md"
    topic.write_text("只读取文件名")
    note = writer.save_source(batches, batch.id, source)
    edited = note.read_text() + "我的备注"
    note.write_text(edited)
    assert writer.save_source(batches, batch.id, source) == note
    assert note.read_text() == edited and topic.read_text() == "只读取文件名"


def test_source_attachments_are_registered_and_undoable(tmp_path):
    from douyin_wiki.import_undo import ImportUndo

    batches, _ = service(tmp_path, IDS[:1])
    batch = batches.start_selected_batch()
    source = render(attachments={"封面.png": b"synthetic png"})
    saved = writer.save_source(batches, batch.id, source)
    attachment = batches.sources / "附件" / IDS[0] / "封面.png"
    assert attachment.read_bytes() == b"synthetic png"
    assert f"![[附件/{IDS[0]}/封面.png]]" in saved.read_text()
    undo = ImportUndo(batches)
    preview = undo.prepare_batch_undo(batch.id)
    assert attachment in preview.files
    trash = undo.undo_batch(batch.id, preview.confirmation)
    assert (trash / attachment.relative_to(batches.vault)).read_bytes() == b"synthetic png"
