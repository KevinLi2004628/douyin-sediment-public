"""Inventory pacing, caps and stop-on-first-signal, using fakes only (no browser)."""

import asyncio

import pytest

from douyin_wiki.adapters import favorites as favorites_module
from douyin_wiki.adapters.favorites import DouyinFavoritesAdapter
from douyin_wiki.adapters.favorites_api import RawFavoritePage
from douyin_wiki.adapters.favorites_browser import FavoritesBrowserClient
from douyin_wiki.config import MediaSettings
from douyin_wiki.errors import BrowserAuthRequiredError, CollectionPausedError
from tests.test_favorites_adapter import (
    ScriptedApiClient,
    SyntheticFavoritesPage,
    api_directory,
    api_works,
)

COOKIES = [{"name": "sessionid", "domain": ".douyin.com", "expires": -1}]


@pytest.fixture(autouse=True)
def scripted_client(monkeypatch):
    monkeypatch.setattr(favorites_module, "FavoritesBrowserClient", ScriptedApiClient)


@pytest.fixture
def sleeps(monkeypatch):
    """Record the adapter's pauses instead of sleeping."""
    recorded: list[float] = []

    async def fake_sleep(seconds):
        recorded.append(seconds)

    monkeypatch.setattr(favorites_module, "_sleep", fake_sleep)
    monkeypatch.setattr(favorites_module, "_uniform", lambda low, high: high)
    return recorded


def adapter(tmp_path, **kwargs):
    return DouyinFavoritesAdapter(MediaSettings(), tmp_path / "profile", **kwargs)


async def scan(tmp_path, page, *, folder_ids=None, **kwargs):
    return await adapter(tmp_path, **kwargs)._inventory_page(
        page,
        cookies=COOKIES,
        folder_ids=folder_ids,
        directory_only=False,
        expected_account_id=None,
        on_checkpoint=None,
    )


def folder_pages(page, total, per_page=2):
    page.api_pages[("directory", None, "0")] = api_directory()
    for start in range(0, total, per_page):
        end = min(start + per_page, total)
        page.api_pages[("folder", "12", str(start))] = api_works(
            range(start + 1, end + 1), has_more=int(end < total), cursor=str(end)
        )


async def test_api_pages_are_separated_by_a_random_pause(tmp_path, sleeps):
    page = SyntheticFavoritesPage()
    folder_pages(page, 6)
    result = await scan(tmp_path, page, folder_ids=["12"])
    assert result.complete
    # Four requests (directory + three work pages): a pause before each follow-up page.
    assert len(page.api_calls) == 4
    assert sleeps == [5.0, 5.0, 5.0]


async def test_pause_uses_the_configured_random_range(tmp_path, monkeypatch, sleeps):
    seen = []
    monkeypatch.setattr(
        favorites_module, "_uniform", lambda low, high: seen.append((low, high)) or low
    )
    page = SyntheticFavoritesPage()
    folder_pages(page, 4)
    await scan(tmp_path, page, folder_ids=["12"], pause_range=(1.5, 3.5))
    assert seen and set(seen) == {(1.5, 3.5)}


async def test_work_limit_stops_before_reading_more_pages(tmp_path, sleeps):
    page = SyntheticFavoritesPage()
    folder_pages(page, 40)
    result = await scan(tmp_path, page, folder_ids=["12"], max_works=6)
    assert [w.work_id for w in result.works] == ["1", "2", "3", "4", "5", "6"]
    assert not result.complete
    assert any("6 条上限" in warning for warning in result.warnings)
    assert len(page.api_calls) == 4  # directory plus three work pages, not 21


async def test_limit_does_not_hide_a_terminal_page(tmp_path, sleeps):
    page = SyntheticFavoritesPage()
    folder_pages(page, 4)
    result = await scan(tmp_path, page, folder_ids=["12"], max_works=4)
    assert result.complete
    assert not any("上限" in warning for warning in result.warnings)


def listing(*ids, terminal=False):
    return {
        "records": [
            {"scope": "favorites-list", "href": f"/video/{work_id}", "title": f"作品 {work_id}"}
            for work_id in ids
        ],
        "terminal": terminal,
    }


async def test_default_listing_scroll_is_paced_and_capped_by_work_limit(tmp_path, sleeps):
    page = SyntheticFavoritesPage(
        listings=[listing("1", "2"), listing("1", "2", "3", "4"), listing("1", "2", "3", "4", "5")]
    )
    result = await scan(tmp_path, page, max_works=4)
    assert [w.work_id for w in result.works] == ["1", "2", "3", "4"]
    assert not result.complete
    assert page.scroll_count == 1
    assert sleeps == [5.0]


async def test_listing_stops_scrolling_at_first_verification_page(tmp_path, sleeps):
    class VerifyAfterFirstScroll(SyntheticFavoritesPage):
        @property
        def body(self):
            return "请完成安全验证" if self.scroll_count else "我的抖音主页"

        @body.setter
        def body(self, _):
            pass

    page = VerifyAfterFirstScroll(
        listings=[listing("1"), listing("1", "2"), listing("1", "2", "3")]
    )
    with pytest.raises(BrowserAuthRequiredError):
        await scan(tmp_path, page)
    assert page.scroll_count == 1


class FakeBridgePage:
    """Just enough of a page for FavoritesBrowserClient.read_page."""

    main_frame = object()
    url = "https://www.douyin.com/user/self"

    def on(self, *_):
        pass

    def remove_listener(self, *_):
        pass


async def test_rate_limit_response_is_never_retried(monkeypatch):
    calls = []
    client = FavoritesBrowserClient(FakeBridgePage())

    async def invoke(request):
        calls.append(request)
        future, _, _ = next(iter(client._pending.values()))
        future.set_result(RawFavoritePage("directory", None, "0", 20, 429, b"{}"))

    monkeypatch.setattr(client, "_invoke", invoke)
    async with client:
        with pytest.raises(CollectionPausedError) as paused:
            await asyncio.wait_for(client.read_page(resource="directory"), 5)
    assert paused.value.reason == "rate_limit"
    assert len(calls) == 1


def test_inventory_limit_defaults_to_a_small_cap(monkeypatch):
    from douyin_wiki import sediment_mcp

    monkeypatch.delenv("DOUYIN_SEDIMENT_INVENTORY_LIMIT", raising=False)
    assert sediment_mcp.inventory_limit() == 100
    monkeypatch.setenv("DOUYIN_SEDIMENT_INVENTORY_LIMIT", "30")
    assert sediment_mcp.inventory_limit() == 30


@pytest.mark.parametrize("value", ["0", "-5", "abc", "100000"])
def test_inventory_limit_rejects_unusable_values(monkeypatch, value):
    from douyin_wiki import sediment_mcp

    monkeypatch.setenv("DOUYIN_SEDIMENT_INVENTORY_LIMIT", value)
    with pytest.raises(ValueError, match="DOUYIN_SEDIMENT_INVENTORY_LIMIT"):
        sediment_mcp.inventory_limit()


async def test_runtime_inventory_gives_the_adapter_its_caps(tmp_path, monkeypatch):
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
    monkeypatch.setenv("DOUYIN_SEDIMENT_INVENTORY_LIMIT", "40")
    assert await runtime.inventory() == "inventory"
    assert seen["adapter"].max_works == 40
    assert seen["adapter"].max_pages == 7


# --- Caps must hold across paths and on the last page


async def test_api_last_page_beyond_the_work_limit_is_incomplete(tmp_path, sleeps):
    page = SyntheticFavoritesPage()
    page.api_pages[("directory", None, "0")] = api_directory()
    page.api_pages[("folder", "12", "0")] = api_works([1, 2, 3])  # terminal page of 3
    result = await scan(tmp_path, page, folder_ids=["12"], max_works=2)
    assert not result.complete
    assert any("2 条上限" in warning for warning in result.warnings)


async def test_listing_last_page_beyond_the_work_limit_is_incomplete(tmp_path, sleeps):
    page = SyntheticFavoritesPage(listings=[listing("1", "2", "3", terminal=True)])
    result = await scan(tmp_path, page, max_works=2)
    assert not result.complete
    assert any("2 条上限" in warning for warning in result.warnings)


async def test_request_budget_is_shared_by_directory_and_scrolling(tmp_path, sleeps):
    page = SyntheticFavoritesPage(
        listings=[
            listing("1"), listing("1", "2"), listing("1", "2", "3"), listing("1", "2", "3", "4")
        ]
    )
    result = await scan(tmp_path, page, max_pages=3)
    # One request for the folder directory leaves two scrolls, and none after the last.
    assert len(page.api_calls) == 1
    assert page.scroll_count == 2
    assert not result.complete
    assert any("请求上限" in warning for warning in result.warnings)


async def test_request_budget_is_shared_across_folder_pages(tmp_path, sleeps):
    page = SyntheticFavoritesPage()
    folder_pages(page, 40)
    result = await scan(tmp_path, page, folder_ids=["12"], max_pages=3)
    assert len(page.api_calls) == 3  # directory plus two work pages, total
    assert not result.complete
