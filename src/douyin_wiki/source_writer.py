"""Render a frozen source note and save it through the durable import ledger."""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from .favorites_models import FavoriteWork
from .import_batch import ImportBatches, validate_attachment_name

_TAG = re.compile(r"[#＃@＠][^\s#＃@＠]+")
_FILENAME_SYMBOL = re.compile(
    r'[/\\:#^\[\]|?*"<>\x00-\x1f\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]'
)
_LINK_CHARS = frozenset("#^[]|/\\\n\r")


@dataclass(frozen=True)
class SourceNote:
    work_id: str
    name: str
    markdown: str
    topics: tuple[str, ...]
    candidate_topic: str
    review_reason: str
    no_content: bool
    attachments: tuple[tuple[str, bytes], ...]
    removed: tuple[str, ...] = ()


class _Quoted(str):
    pass


class _SourceYaml(yaml.SafeDumper):
    pass


def _represent_string(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style='"')


_SourceYaml.add_representer(_Quoted, _represent_string)


def _filename_part(value: str, fallback: str) -> str:
    cleaned = _FILENAME_SYMBOL.sub(" ", _TAG.sub("", value))
    return " ".join(cleaned.split())[:40].strip(" .") or fallback


def _inline(value: str) -> str:
    return " ".join(value.split())


def _timestamp(seconds: int) -> str:
    if type(seconds) is not int or seconds < 0:
        raise ValueError("时间必须为非负整数秒")
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def render_source(
    *,
    work_id: str,
    title: str,
    author: str,
    url: str,
    captured: datetime,
    duration_seconds: int | None,
    summary: str,
    transcript: str,
    excerpts: list[tuple[int, str]],
    takeaways: tuple[str, ...] = (),
    actions: tuple[str, ...] = (),
    topics: tuple[str, ...] = (),
    candidate_topic: str = "",
    review_reason: str = "",
    no_content: bool = False,
    sensitive_guidance: bool = False,
    attachments: dict[str, bytes] | None = None,
    removed: tuple[str, ...] = (),
) -> SourceNote:
    kind = "image_note" if "/note/" in url else "video"
    try:
        canonical = FavoriteWork(work_id=work_id, canonical_url=url, source_kind=kind).canonical_url
    except ValueError as exc:
        raise ValueError("来源链接必须对应同一抖音作品") from exc
    if len(takeaways) > 7:
        raise ValueError("来源笔记最多包含 7 条要点")
    topics = tuple(dict.fromkeys(topics))
    if any(not topic or _LINK_CHARS.intersection(topic) for topic in topics):
        raise ValueError("主题名称无效")
    if topics and candidate_topic:
        raise ValueError("已关联主题时应留空候选主题")
    if any(char in candidate_topic for char in "[]\r\n"):
        raise ValueError("候选主题应为纯文字")
    if kind == "image_note":
        duration = ""
    elif duration_seconds is None:
        raise ValueError("视频缺少时长")
    else:
        duration = _timestamp(duration_seconds)
    author = _inline(author) or "未知作者"
    review_reason = _inline(review_reason)
    if kind == "video" and (no_content or not transcript.strip()):
        review_reason = review_reason or "无可核对的口播内容"
    metadata = {
        "type": "source",
        "platform": "抖音",
        "source": _Quoted(canonical),
        "video_id": _Quoted(work_id),
        "author": [_Quoted(author)],
        "captured": captured.date(),
        "duration": _Quoted(duration),
        "topics": [_Quoted(f"[[{topic}]]") for topic in topics],
        "candidate_topic": _Quoted(candidate_topic),
        "status": "待核对" if review_reason else "待归类",
    }
    excerpts_md = []
    for seconds, quote in excerpts:
        if not quote.strip() or (
            quote not in transcript and quote not in transcript.replace("\n\n", "")
        ):
            raise ValueError("原文片段必须逐字出现在逐字稿中")
        stamp = "" if kind == "image_note" else f"[{_timestamp(seconds)}] "
        excerpts_md.append(f"- {stamp}{_inline(quote)}")
    suffix = "（作者说法，未核实）" if sensitive_guidance else ""
    lines = [
        "---",
        yaml.dump(metadata, Dumper=_SourceYaml, allow_unicode=True, sort_keys=False).rstrip(),
        "---",
        "",
        f"# {_inline(title) or '无标题'}",
        "",
        "> [!info] 来源",
        f"> [打开原视频](<{canonical}>)",
        f"> 作者：{author}",
        "> 平台：抖音",
        f"> 采集时间：{captured:%Y-%m-%d %H:%M}",
    ]
    if duration:
        lines.append(f"> 时长：{duration}")
    assets = tuple((attachments or {}).items())
    for name, _ in assets:
        validate_attachment_name(name)
        lines.extend(["", f"![[附件/{work_id}/{name}]]"])
    lines.extend(
        [
            "",
            "## 一句话总结",
            "",
            _inline(summary) or "无可提炼内容",
            "",
            "## 要点",
            "",
            *([f"- {_inline(item)}" for item in takeaways] or ["无"]),
            "",
            "## 做法与工具",
            "",
            *([f"- {_inline(item)}{suffix}" for item in actions] or ["无"]),
            "",
            "## 原文摘录" if kind == "image_note" else "## 带时间戳的原文片段",
            "",
            *(excerpts_md or ["无"]),
            "",
            "## 完整逐字稿",
            "",
            transcript.rstrip() or "无",
            "",
            "## 我的备注",
            "",
        ]
    )
    name = f"{_filename_part(author, '未知作者')}-{_filename_part(title, '无标题')}.md"
    return SourceNote(
        work_id,
        name,
        "\n".join(lines),
        topics,
        candidate_topic,
        review_reason,
        no_content,
        assets,
        tuple(removed),
    )


def save_source(batches: ImportBatches, batch_id: str, source: SourceNote) -> Path:
    directory = batches.vault / "05 知识库/20-主题研究"
    if source.topics:
        batches.verify_path(directory)
        for topic in source.topics:
            if not topic or _LINK_CHARS.intersection(topic):
                raise ValueError("主题名称无效")
            path = directory / f"{topic}.md"
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"找不到可关联的主题页：{topic}")
    return batches.commit_source(
        batch_id,
        source.work_id,
        source.name,
        source.markdown,
        no_content=source.no_content,
        review_reason=source.review_reason,
        topic=source.topics[0] if source.topics else "",
        candidate_topic=source.candidate_topic,
        attachments=dict(source.attachments),
        removed=source.removed,
    )
