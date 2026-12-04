"""The field probe records key names from Douyin JSON responses, never their values."""

import json
import stat

from douyin_wiki.adapters import favorites as favorites_module
from douyin_wiki.adapters.favorites import DouyinFavoritesAdapter
from douyin_wiki.adapters.field_probe import FieldProbe, key_paths
from douyin_wiki.config import MediaSettings
from tests.test_favorites_adapter import ScriptedApiClient, SyntheticFavoritesPage

SAMPLE = {
    "status_code": 0,
    "aweme_list": [
        {
            "aweme_id": "7000000000000000001",
            "desc": "私人标题不应出现",
            "video": {"duration": 12345, "play_addr": {"url_list": ["https://x/secret"]}},
            "image_post_info": {"images": [{"width": 1}]},
            "collect_stat": 1,
        }
    ],
    "7000000000000000001": {"nested": 1},
    "a weird key!": 2,
}


def test_key_paths_keep_names_and_collapse_lists_and_ids():
    paths = key_paths(SAMPLE)
    assert "aweme_list[].video.duration" in paths
    assert "aweme_list[].image_post_info.images[].width" in paths
    assert "aweme_list[].collect_stat" in paths
    assert "<id>.nested" in paths
    assert "<key>" in paths
    dumped = json.dumps(sorted(paths), ensure_ascii=False)
    for secret in ("私人标题", "7000000000000000001", "https://x/secret", "12345"):
        assert secret not in dumped


def test_key_paths_stop_at_a_depth_limit():
    deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}
    assert max(path.count(".") for path in key_paths(deep)) <= 7


def test_probe_persists_privately_per_endpoint(tmp_path):
    path = tmp_path / "state" / "inventory-fields.json"
    probe = FieldProbe(path)
    probe.add("/aweme/v1/web/aweme/listcollection/", SAMPLE)
    probe.add("/aweme/v1/web/aweme/listcollection/", {"cursor": 0})
    probe.flush()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    saved = json.loads(path.read_text())["endpoints"]
    fields = saved["/aweme/v1/web/aweme/listcollection/"]
    assert "aweme_list[].video.duration" in fields and "cursor" in fields
    assert fields == sorted(fields)


class FakeResponse:
    def __init__(self, url, body, content_type="application/json"):
        self.url = url
        self.headers = {"content-type": content_type}
        self._body = body

    async def json(self):
        return self._body

    async def body(self):
        return json.dumps(self._body).encode()


class ProbingPage(SyntheticFavoritesPage):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.handlers = []

    def on(self, event, handler):
        assert event == "response"
        self.handlers.append(handler)

    def remove_listener(self, event, handler):
        self.handlers.remove(handler)

    async def goto(self, url, **kwargs):
        for handler in list(self.handlers):
            handler(FakeResponse(
                "https://www.douyin.com/aweme/v1/web/aweme/listcollection/?cursor=0&a_bogus=SECRET",
                SAMPLE,
            ))
            handler(FakeResponse("https://evil.invalid/aweme/v1/x/", {"leak": 1}))
            handler(FakeResponse("https://www.douyin.com/user/self", {"page": 1}))
            handler(FakeResponse("https://www.douyin.com/aweme/v1/web/x/", "<html>", "text/html"))
        return await super().goto(url, **kwargs)


async def test_inventory_records_douyin_api_fields_only(tmp_path, monkeypatch):
    monkeypatch.setattr(favorites_module, "FavoritesBrowserClient", ScriptedApiClient)

    async def instant(_):
        return None

    monkeypatch.setattr(favorites_module, "_sleep", instant)
    path = tmp_path / "inventory-fields.json"
    adapter = DouyinFavoritesAdapter(
        MediaSettings(), tmp_path / "profile", field_probe=FieldProbe(path)
    )
    page = ProbingPage(listings=[{"records": [], "terminal": True}])
    await adapter._inventory_page(
        page,
        cookies=[{"name": "sessionid", "domain": ".douyin.com", "expires": -1}],
        folder_ids=None,
        directory_only=False,
        expected_account_id=None,
        on_checkpoint=None,
    )
    saved = json.loads(path.read_text())["endpoints"]
    assert list(saved) == ["/aweme/v1/web/aweme/listcollection/"]
    assert "SECRET" not in path.read_text()
    assert page.handlers == []


def test_runtime_gives_the_adapter_a_probe_in_the_state_directory(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from douyin_wiki import sediment_mcp

    vault = tmp_path / "test-vault"
    vault.mkdir()
    runtime = sediment_mcp.Runtime(vault, tmp_path / "state")
    seen = {}

    class FakeService:
        def __init__(self, config, *, favorites_adapter):
            seen["adapter"] = favorites_adapter
            self.favorites = SimpleNamespace(adapter=favorites_adapter)

    async def fake_inventory(self):
        return "inventory"

    monkeypatch.setattr(
        sediment_mcp,
        "load_config",
        lambda: SimpleNamespace(media=MediaSettings(), browser_profile_dir=tmp_path / "profile"),
    )
    monkeypatch.setattr(sediment_mcp, "DouyinWikiService", FakeService)
    monkeypatch.setattr(DouyinFavoritesAdapter, "inventory", fake_inventory)
    asyncio.run(runtime.inventory())
    assert seen["adapter"].field_probe.path == tmp_path / "state" / "inventory-fields.json"
