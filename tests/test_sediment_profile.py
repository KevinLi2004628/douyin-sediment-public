import pytest

from douyin_wiki.adapters import media
from douyin_wiki.config import MediaSettings
from douyin_wiki.errors import CookieRequiredError


@pytest.mark.asyncio
async def test_empty_dedicated_profile_does_not_look_for_system_cookies(tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail("attempted to inspect a browser outside the dedicated profile")

    monkeypatch.setattr(media, "_chromium_cookie_databases", forbidden, raising=False)
    downloader = media.YtDlpDownloader(MediaSettings(), tmp_path / "dedicated")
    status = await downloader.check_auth()
    assert status.state == "missing"
    assert status.cookie_source == str(downloader.profile_dir)


def test_missing_dedicated_session_never_supplies_system_browser_to_downloader(tmp_path):
    with pytest.raises(CookieRequiredError):
        media.preferred_yt_dlp_cookie_spec(tmp_path / "dedicated", MediaSettings())


@pytest.mark.asyncio
async def test_logout_removes_only_dedicated_session(tmp_path):
    from douyin_wiki.adapters.image_note import PlaywrightImageNoteDownloader

    profile = tmp_path / "dedicated"

    other = tmp_path / "unrelated"
    other.write_text("保留")
    adapter = PlaywrightImageNoteDownloader(MediaSettings(), profile)
    adapter._prepare_profile()
    (profile / "Cookies").write_text("合成凭据")
    await adapter.logout()
    assert not profile.exists()
    assert other.read_text() == "保留"


@pytest.mark.asyncio
async def test_profile_lock_tightens_created_files_without_following_symlinks(tmp_path):
    import stat

    from douyin_wiki.adapters.image_note import PlaywrightImageNoteDownloader

    profile = tmp_path / "dedicated"
    adapter = PlaywrightImageNoteDownloader(MediaSettings(), profile)
    unrelated = tmp_path / "unrelated"
    unrelated.touch(mode=0o644)
    unrelated.chmod(0o644)
    async with adapter._locked_profile():
        adapter._prepare_profile()
        folder = profile / "Default"
        folder.mkdir(mode=0o755)
        cookie = folder / "Cookies"
        cookie.touch(mode=0o644)
        (folder / "alias").symlink_to(unrelated)
    assert stat.S_IMODE(cookie.stat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(unrelated.stat().st_mode) == 0o644
