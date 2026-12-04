"""Pre-login audit: nothing reachable from the import workflow may leave via an unguarded path."""

import ast
import inspect

import pytest

from douyin_wiki.adapters import creator, egress
from douyin_wiki.adapters.image_download import (
    ImageDownloadRejected,
    download_image_httpx,
    validate_image_url,
)


def test_creator_adapter_has_no_yt_dlp_fallback():
    source = inspect.getsource(creator)
    assert "yt-dlp" not in source
    assert "_yt_dlp_creator_sec_uid" not in source
    assert "subprocess" not in source


def test_no_unguarded_subprocess_runs_a_network_tool():
    """Only ffmpeg, ffprobe and the local swift OCR script may be spawned by adapters."""
    import pathlib

    adapters = pathlib.Path(creator.__file__).parent
    allowed = {"ffmpeg", "ffprobe", "swift"}
    spawned = set()
    for path in adapters.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.List) and node.elts:
                first = node.elts[0]
                if isinstance(first, ast.Constant) and first.value in {
                    "yt-dlp", "curl", "wget", "ffmpeg", "ffprobe", "swift",
                }:
                    spawned.add(first.value)
    assert spawned <= allowed, spawned - allowed


def test_image_host_checks_are_recorded_in_the_ledger(monkeypatch):
    ledger = egress.HostLedger()
    monkeypatch.setattr(egress, "ledger", ledger)
    validate_image_url("https://p3.douyinpic.com/a.jpg?x-signature=SECRET")
    with pytest.raises(ImageDownloadRejected):
        validate_image_url("https://evil.invalid/a.jpg?x-signature=SECRET")
    assert ledger.snapshot() == {
        "p3.douyinpic.com": {"allowed": 1, "denied": 0},
        "evil.invalid": {"allowed": 0, "denied": 1},
    }


def test_image_download_does_not_inherit_environment_proxies_or_netrc(monkeypatch):
    import httpx

    seen = {}
    real = httpx.Client

    def spy(**kwargs):
        seen.update(kwargs)
        return real(transport=httpx.MockTransport(lambda r: httpx.Response(404)), **kwargs)

    monkeypatch.setattr(httpx, "Client", spy)
    with pytest.raises(ImageDownloadRejected):
        download_image_httpx("https://p3.douyinpic.com/a.jpg", timeout=5, headers={})
    assert seen.get("trust_env") is False
