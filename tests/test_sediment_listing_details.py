"""Whole-favorites scans read the page, but duration and image counts come from the API.

Without the API, every row showed 时长未知/张数未知 although
``/aweme/v1/web/aweme/listcollection/`` carried ``video.duration`` and ``images[]``.
"""

import json

import pytest

from douyin_wiki.adapters import favorites as favorites_module
from douyin_wiki.adapters.favorites import DouyinFavoritesAdapter
from douyin_wiki.config import MediaSettings
from tests.test_favorites_adapter import ScriptedApiClient, SyntheticFavoritesPage

VIDEO_ID = "7000000000000000001"
NOTE_ID = "7000000000000000002"
OTHER_ID = "7000000000000000003"
LIST_URL = "https://www.douyin.com/aweme/v1/web/aweme/listcollection/?cursor=0&a_bogus=x"
COOKIES = [{"name": "sessionid", "domain": ".douyin.com", "expires": -1}]


def _dom(work_id, route, title):
    return {"scope": "favorites-list", "href": f"/{route}/{work_id}", "title": title}


def _api(*records):
    return {"status_code": 0, "has_more": 0, "aweme_list": list(records)}


VIDEO = {"aweme_id": VIDEO_ID, "desc": "视频", "video": {"duration": 83_000}}
NOTE = {
    "aweme_id": NOTE_ID,
    "desc": "图文",
    "images": [{"uri": "a"}, {"uri": "b"}, {"uri": "c"}],
    "video": {"duration": 0},
}


class Response:
    def __init__(self, url, body, status=200, content_type="application/json"):
        self.url = url
        self.status = status
        self.headers = {"content-type": content_type}
        self._body = body

    async def body(self):
        return self._body if isinstance(self._body, bytes) else json.dumps(self._body).encode()


class ListingPage(SyntheticFavoritesPage):
    """Delivers scripted API responses on page load and after each scroll."""

    def __init__(self, *, on_goto=(), on_scroll=(), **kwargs):
        super().__init__(**kwargs)
        self.handlers = []
        self.on_goto = list(on_goto)
        self.on_scroll = list(on_scroll)

    def on(self, event, handler):
        assert event == "response"
        self.handlers.append(handler)

    def remove_listener(self, event, handler):
        self.handlers.remove(handler)

    def _emit(self, responses):
        for handler in list(self.handlers):
            for response in responses:
                handler(response)

    async def goto(self, url, **kwargs):
        self._emit(self.on_goto)
        return await super().goto(url, **kwargs)

    async def evaluate(self, script, arg=None):
        result = await super().evaluate(script, arg)
        if "douyin-wiki:scroll" in script:
            self._emit(self.on_scroll)
        return result


@pytest.fixture
def adapter(tmp_path, monkeypatch):
    monkeypatch.setattr(favorites_module, "FavoritesBrowserClient", ScriptedApiClient)

    async def instant(_):
        return None

    monkeypatch.setattr(favorites_module, "_sleep", instant)
    return DouyinFavoritesAdapter(MediaSettings(), tmp_path / "profile", pause_range=(0, 0))


async def _scan(adapter, page):
    # refresh_favorites writes the inbox from the returned inventory, not checkpoints
    return await adapter._inventory_page(
        page,
        cookies=COOKIES,
        folder_ids=None,
        directory_only=False,
        expected_account_id=None,
        on_checkpoint=None,
    )


def _by_id(inventory):
    return {work.work_id: work for work in inventory.works}


async def test_whole_favorites_scan_takes_duration_and_image_count_from_the_api(adapter):
    page = ListingPage(
        on_goto=[Response(LIST_URL, _api(VIDEO, NOTE))],
        listings=[{
            "records": [_dom(VIDEO_ID, "video", "视频"), _dom(NOTE_ID, "note", "图文")],
            "terminal": True,
        }],
    )
    works = _by_id(await _scan(adapter, page))
    assert works[VIDEO_ID].duration_ms == 83_000
    assert works[VIDEO_ID].image_count is None
    assert works[NOTE_ID].image_count == 3
    assert works[NOTE_ID].duration_ms is None


async def test_api_responses_arriving_after_a_scroll_still_fill_the_rows(adapter):
    page = ListingPage(
        on_scroll=[Response(LIST_URL, _api(VIDEO))],
        listings=[
            {"records": [_dom(VIDEO_ID, "video", "视频")], "terminal": False},
            {"records": [_dom(VIDEO_ID, "video", "视频")], "terminal": True},
        ],
    )
    works = _by_id(await _scan(adapter, page))
    assert works[VIDEO_ID].duration_ms == 83_000


async def test_api_only_fills_details_and_never_adds_or_retypes_rows(adapter):
    page = ListingPage(
        on_goto=[Response(LIST_URL, _api(
            # the page says video, the API says image post: keep the page's kind, no count
            {"aweme_id": VIDEO_ID, "images": [{"uri": "a"}], "video": {"duration": 0}},
            {"aweme_id": OTHER_ID, "video": {"duration": 5_000}},  # not on the page
        ))],
        listings=[{"records": [_dom(VIDEO_ID, "video", "视频")], "terminal": True}],
    )
    inventory = await _scan(adapter, page)
    assert [work.work_id for work in inventory.works] == [VIDEO_ID]
    work = inventory.works[0]
    assert (work.source_kind, work.duration_ms, work.image_count) == ("video", None, None)
    assert work.title == "视频"


@pytest.mark.parametrize(
    "response",
    [
        Response(LIST_URL.replace("www.douyin.com", "evil.invalid"), _api(VIDEO)),
        Response("https://www.douyin.com/aweme/v1/web/other/", _api(VIDEO)),
        Response("http://www.douyin.com/aweme/v1/web/aweme/listcollection/", _api(VIDEO)),
        Response(LIST_URL, _api(VIDEO), status=500),
        Response(LIST_URL, b"not json"),
        Response(LIST_URL, _api(VIDEO), content_type="text/html"),
    ],
)
async def test_only_successful_douyin_listcollection_json_is_trusted(adapter, response):
    page = ListingPage(
        on_goto=[response],
        listings=[{"records": [_dom(VIDEO_ID, "video", "视频")], "terminal": True}],
    )
    assert _by_id(await _scan(adapter, page))[VIDEO_ID].duration_ms is None


async def test_oversized_api_bodies_are_not_parsed(adapter, monkeypatch):
    monkeypatch.setattr(favorites_module, "_DETAIL_BODY_LIMIT", 10)
    page = ListingPage(
        on_goto=[Response(LIST_URL, _api(VIDEO))],
        listings=[{"records": [_dom(VIDEO_ID, "video", "视频")], "terminal": True}],
    )
    assert _by_id(await _scan(adapter, page))[VIDEO_ID].duration_ms is None
