"""Prepare local source evidence before returning any text to Codex."""

import fcntl
import os
import re
import shutil
import tempfile
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import ExternalToolError
from .favorites_models import FavoriteWork
from .import_batch import validate_attachment_name
from .models import TranscriptSegment


@dataclass(frozen=True)
class PreparedVideo:
    title: str
    author: str
    duration_seconds: int | None
    segments: tuple[TranscriptSegment, ...]
    cover: tuple[str, bytes] | None
    images: tuple[tuple[str, bytes], ...] = ()

    def text_for_codex(self) -> dict:
        return {
            "title": self.title,
            "author": self.author,
            "duration_seconds": self.duration_seconds,
            "segments": [
                {"id": row.id, "start_ms": row.start_ms, "end_ms": row.end_ms, "text": row.text}
                for row in self.segments
            ],
        }


_PAGE_NUMBER = re.compile(r"\d{1,4}")
_LINK_MARK = re.compile(r"(?<![\d\s])°")
_LIST_ITEM = re.compile(r"[•·▪●○◆■\-–—]|\d{1,2}[.、．)）]|[（(]\d{1,2}[)）]")
_FULL_LINE = 0.8
_SENTENCE_END = ("。", "！", "？", "!", "?", "；", "”", "」")


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def _clean_lines(page: str) -> list[str]:
    lines = (_LINK_MARK.sub("", line.strip()) for line in page.splitlines())
    return [line for line in lines if line and not _PAGE_NUMBER.fullmatch(line)]


def _glue(left: str, right: str) -> str:
    if left[-1:].isascii() and left[-1:].isalnum() and right[:1].isascii() and right[:1].isalnum():
        return f"{left} {right}"
    return left + right


def reflow_ocr_pages(pages: list[str]) -> list[str]:
    """Rebuild paragraphs from OCR lines.

    A line close to the image's widest line wraps into the next one; a shorter line ends
    the paragraph, and a list marker always starts a new one. After a full line that
    finishes a sentence, a short next line is treated as a heading. Sentences carry over
    between images. Lone page numbers and the "°" link marks after text are dropped.
    """
    cleaned = [_clean_lines(page) for page in pages]
    widest = max((_width(line) for lines in cleaned for line in lines), default=0)
    rows: list[tuple[str, bool]] = []
    for lines in cleaned:
        reference = max(map(_width, lines)) if len(lines) >= 3 else widest
        rows.extend((line, _width(line) >= reference * _FULL_LINE) for line in lines)
    paragraphs: list[str] = []
    current = ""
    for index, (line, full) in enumerate(rows):
        current = _glue(current, line) if current else line
        following = rows[index + 1] if index + 1 < len(rows) else None
        if (
            not full
            or following is None
            or _LIST_ITEM.match(following[0])
            or (line.endswith(_SENTENCE_END) and not following[1])
        ):
            paragraphs.append(current)
            current = ""
    return paragraphs


_SPOKEN_END = "。！？!?"


def join_spoken_segments(texts: list[str]) -> str:
    """Join ~30 s speech segments and break paragraphs at sentence ends.

    After each segment boundary the paragraph ends at the first full stop, question or
    exclamation mark before the next boundary; without one it ends at the boundary.
    """
    full = ""
    boundaries: list[int] = []
    for text in (item.strip() for item in texts):
        if not text:
            continue
        if full:
            full = _glue(full, text)
            boundaries.append(len(full) - len(text))
        else:
            full = text
    cuts = []
    for index, boundary in enumerate(boundaries):
        limit = boundaries[index + 1] if index + 1 < len(boundaries) else len(full)
        if full[boundary - 1] in _SPOKEN_END:
            cuts.append(boundary)
            continue
        end = next((i for i in range(boundary, limit) if full[i] in _SPOKEN_END), None)
        cuts.append(boundary if end is None else end + 1)
    spans = zip([0, *cuts], [*cuts, len(full)], strict=True)
    pieces = [full[start:end].strip() for start, end in spans]
    return "\n\n".join(piece for piece in pieces if piece)


def _local_file(path: str | Path, workspace: Path) -> Path:
    file = Path(path)
    resolved = file.resolve()
    if not resolved.is_relative_to(workspace) or not resolved.is_file():
        raise ValueError("媒体文件不在本次私有工作目录内")
    return resolved


def _workspace_root(work_root: Path, vault: Path) -> Path:
    root = work_root.resolve()
    if root.is_relative_to(vault.resolve()):
        raise ValueError("临时媒体目录必须位于 Vault 外")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


@contextmanager
def _media_workspace(root: Path, prefix: str):
    # The lock is kept beside the root so cleanup only visits media workspaces.
    lock_path = root.with_name(root.name + ".media.lock")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "rb") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ExternalToolError("另一个媒体处理正在运行") from exc
        for path in root.iterdir():
            if (
                path.name.startswith(("video-", "image-"))
                and path.is_dir()
                and not path.is_symlink()
            ):
                shutil.rmtree(path)
        with tempfile.TemporaryDirectory(prefix=prefix, dir=root) as temporary:
            yield Path(temporary)


async def prepare_video(
    work_root: Path,
    vault: Path,
    work_id: str,
    url: str,
    *,
    download,
    extract_audio,
    transcribe,
) -> PreparedVideo:
    root = _workspace_root(work_root, vault)
    work = FavoriteWork(work_id=work_id, canonical_url=url)
    with _media_workspace(root, "video-") as workspace:
        metadata = await download(work.canonical_url, work_id, workspace)
        video = _local_file(metadata.media_path, workspace)
        audio = workspace / "transcript.wav"
        try:
            await extract_audio(video, audio)
        except ExternalToolError as exc:
            detail = str(exc.details.get("stderr", "")).lower()
            if "does not contain any stream" not in detail:
                raise
            segments = ()
        else:
            _local_file(audio, workspace)
            output = workspace / "asr"
            output.mkdir()
            segments = tuple(await transcribe(audio, output))
        cover = None
        if metadata.thumbnail_path:
            thumbnail = _local_file(metadata.thumbnail_path, workspace)
            validate_attachment_name(thumbnail.name)
            image = thumbnail.read_bytes()
            if image:
                cover = thumbnail.name, image
        duration = metadata.duration_seconds
        prepared = PreparedVideo(
            metadata.title,
            metadata.author or "",
            int(duration) if duration is not None else None,
            segments,
            cover,
        )
    return prepared


async def prepare_image_note(
    work_root: Path,
    vault: Path,
    work_id: str,
    url: str,
    *,
    download,
    recognize,
) -> PreparedVideo:
    root = _workspace_root(work_root, vault)
    work = FavoriteWork(work_id=work_id, canonical_url=url, source_kind="image_note")
    with _media_workspace(root, "image-") as workspace:
        metadata = await download(work.canonical_url, work_id, workspace)
        files = [_local_file(path, workspace) for path in metadata.image_paths]
        observations = await recognize(list(enumerate(files, start=1)))
        ordered = sorted(observations, key=lambda row: row.source_index or 0)
        segments = tuple(
            TranscriptSegment(id=index, start_ms=0, end_ms=0, text=text)
            for index, text in enumerate(reflow_ocr_pages([row.text for row in ordered]), start=1)
        )
        images = []
        for index, path in enumerate(files, start=1):
            name = f"图{index:02d}{path.suffix.lower()}"
            validate_attachment_name(name)
            images.append((name, path.read_bytes()))
        prepared = PreparedVideo(
            metadata.title, metadata.author or "", None, segments, None, tuple(images)
        )
    return prepared
