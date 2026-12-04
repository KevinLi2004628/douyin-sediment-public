import json

import pytest

from douyin_wiki.adapters.favorites_api import RawFavoritePage, parse_favorite_page


def test_favorite_metadata_keeps_publication_distinct_from_collection():
    body = {
        "status_code": 0,
        "has_more": 0,
        "aweme_list": [
            {
                "aweme_id": "7000000000000000001",
                "create_time": 1700000000,
                "video": {"duration": 12345},
            },
            {
                "aweme_id": "7000000000000000002",
                "image_post_info": {"images": [{}, {}]},
            },
        ],
    }
    page = parse_favorite_page(
        RawFavoritePage("folder", "1", "0", 20, 200, json.dumps(body).encode())
    )
    video, image = page.works
    assert video.duration_ms == 12345
    assert "collected_at" not in video.model_dump()
    assert image.image_count == 2
    assert image.duration_ms is None


def test_complete_inventory_groups_checklist_by_inventory_date(tmp_path):
    from datetime import UTC, datetime

    from douyin_wiki.favorites import refresh_favorites
    from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork

    now = datetime(2026, 11, 1, 1, tzinfo=UTC)
    work = FavoriteWork(
        work_id="1",
        canonical_url="https://www.douyin.com/video/1",
        title="样例",
        duration_ms=65000,
    )
    snapshot = FavoriteInventory(account_id="fake", works=[work], complete=True)
    checklist = tmp_path / "test-vault/00 收件箱/抖音待选清单.md"
    refresh_favorites(snapshot, checklist, now, lock_path=tmp_path / "inbox.lock")
    output = checklist.read_text()
    assert "## 2026-11-01 清点（1 条）" in output
    assert "样例 · @未知作者 · 1:05 · [▶]" in output


def test_incomplete_inventory_leaves_checklist_untouched(tmp_path):
    from datetime import UTC, datetime

    from douyin_wiki.errors import ExternalToolError
    from douyin_wiki.favorites import refresh_favorites
    from douyin_wiki.favorites_models import FavoriteInventory, FavoriteWork

    work = FavoriteWork(work_id="1", canonical_url="https://www.douyin.com/video/1")
    snapshot = FavoriteInventory(account_id="fake", works=[work], complete=False)
    checklist = tmp_path / "抖音待选清单.md"
    checklist.write_text("原始内容")
    with pytest.raises(ExternalToolError, match="未完成"):
        refresh_favorites(snapshot, checklist, datetime.now(UTC), lock_path=tmp_path / "inbox.lock")
    assert checklist.read_text() == "原始内容"


@pytest.mark.parametrize(
    ("http", "payload", "reason"),
    [
        (429, {}, "rate_limit"),
        (200, {"status_code": 8, "status_msg": "请完成安全验证"}, "captcha"),
    ],
)
def test_collection_api_preserves_pause_reason(http, payload, reason):
    from douyin_wiki.errors import CollectionPausedError

    page = RawFavoritePage("folder", "1", "0", 20, http, json.dumps(payload).encode())
    with pytest.raises(CollectionPausedError) as error:
        parse_favorite_page(page)
    assert error.value.reason == reason


def test_incomplete_inventory_error_names_the_reason(tmp_path):
    from datetime import UTC, datetime

    from douyin_wiki.errors import ExternalToolError
    from douyin_wiki.favorites import refresh_favorites
    from douyin_wiki.favorites_models import FavoriteInventory

    snapshot = FavoriteInventory(
        account_id="fake", complete=False, warnings=["收藏清点达到 100 条上限，结果不完整"]
    )
    with pytest.raises(ExternalToolError, match="100 条上限"):
        refresh_favorites(
            snapshot, tmp_path / "清单.md", datetime.now(UTC), lock_path=tmp_path / "inbox.lock"
        )
