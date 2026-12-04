from types import SimpleNamespace

import pytest

from douyin_wiki import media_stage
from douyin_wiki.models import TranscriptSegment


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [False, True])
async def test_video_stage_cleans_all_temporary_media_before_return(tmp_path, broken):
    work_root = tmp_path / "runtime"
    vault = tmp_path / "test-vault"
    work_root.mkdir()
    vault.mkdir()

    async def download(url, work_id, directory):
        video = directory / "original.mp4"
        video.write_bytes(b"synthetic video")
        (directory / "audio.mp4").write_bytes(b"synthetic separated audio")
        (directory / "frame.png").write_bytes(b"temporary frame")
        cover = directory / "cover.png"
        cover.write_bytes(b"cover")
        return SimpleNamespace(
            media_path=str(video),
            thumbnail_path=str(cover),
            title="样例",
            author="测试",
            duration_seconds=2,
        )

    async def extract_audio(video, audio):
        audio.write_bytes(b"synthetic wave")

    async def transcribe(audio, output):
        assert audio.is_file()
        if broken:
            raise RuntimeError("模拟中断")
        return [TranscriptSegment(id=1, start_ms=0, end_ms=1000, text="本地转写")]

    args = (
        work_root,
        vault,
        "123",
        "https://www.douyin.com/video/123",
    )
    options = dict(download=download, extract_audio=extract_audio, transcribe=transcribe)
    if broken:
        with pytest.raises(RuntimeError, match="模拟中断"):
            await media_stage.prepare_video(*args, **options)
    else:
        prepared = await media_stage.prepare_video(*args, **options)
        assert prepared.text_for_codex()["segments"][0]["text"] == "本地转写"
        assert prepared.cover == ("cover.png", b"cover")
        assert "cover" not in prepared.text_for_codex()
    assert list(work_root.iterdir()) == []
    assert list(vault.iterdir()) == []


@pytest.mark.asyncio
async def test_media_stage_rejects_work_root_inside_vault(tmp_path):
    async def forbidden(*args):
        pytest.fail("download was attempted inside the vault")

    vault = tmp_path / "test-vault"
    with pytest.raises(ValueError, match="Vault"):
        await media_stage.prepare_video(
            vault / "work",
            vault,
            "123",
            "https://www.douyin.com/video/123",
            download=forbidden,
            extract_audio=forbidden,
            transcribe=forbidden,
        )


@pytest.mark.asyncio
async def test_image_note_returns_local_attachments_and_text_separately(tmp_path):
    from douyin_wiki.models import OCRObservation

    async def download(url, work_id, directory):
        file = directory / "image.png"
        file.write_bytes(b"image")
        return SimpleNamespace(image_paths=[str(file)], title="图文", author="示例")

    async def recognize(frames):
        assert frames[0][0] == 1 and frames[0][1].exists()
        return [OCRObservation(source_index=1, text="自制图片文字")]

    root = tmp_path / "runtime"
    prepared = await media_stage.prepare_image_note(
        root,
        tmp_path / "test-vault",
        "123",
        "https://www.douyin.com/note/123",
        download=download,
        recognize=recognize,
    )
    assert prepared.images == (("图01.png", b"image"),)
    assert prepared.text_for_codex()["segments"][0]["text"] == "自制图片文字"
    assert "images" not in prepared.text_for_codex()
    assert list(root.iterdir()) == []


@pytest.mark.asyncio
async def test_orphan_media_is_removed_on_next_start(tmp_path):
    root = tmp_path / "runtime"
    abandoned = root / "video-abandoned"
    abandoned.mkdir(parents=True)
    (abandoned / "original.mp4").write_bytes(b"previous run")
    unrelated = root / "keep"
    unrelated.mkdir()

    async def download(url, work_id, directory):
        assert not abandoned.exists()
        assert unrelated.is_dir()
        raise InterruptedError

    async def forbidden(*args):
        pytest.fail("no media was downloaded")

    with pytest.raises(InterruptedError):
        await media_stage.prepare_video(
            root,
            tmp_path / "test-vault",
            "123",
            "https://www.douyin.com/video/123",
            download=download,
            extract_audio=forbidden,
            transcribe=forbidden,
        )
