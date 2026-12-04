"""Scan-code login and logout for the sediment workflow, without touching any vault.

Unlike ``douyin-wiki auth``, this never builds the upstream service, so it cannot
initialise, migrate or commit to a vault. Usage:

    python -m douyin_wiki.sediment_auth login [--timeout 600]
    python -m douyin_wiki.sediment_auth logout
"""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from .adapters import egress
from .adapters.image_note import PlaywrightImageNoteDownloader
from .config import load_config
from .sediment_guard import allowed_target, check_working_paths, protected_vaults


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m douyin_wiki.sediment_auth")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="打开专用浏览器扫码登录")
    login.add_argument("--timeout", type=int, default=600)
    commands.add_parser("logout", help="清除专用浏览器的登录态")
    args = parser.parse_args(argv)

    config = load_config()
    state_raw = os.environ.get("DOUYIN_SEDIMENT_STATE")
    if not state_raw or not os.environ.get("DOUYIN_WIKI_CONFIG"):
        raise ValueError("请显式配置测试 Vault 和独立状态目录")
    state = Path(state_raw)
    check_working_paths(
        config.vault_path,
        state,
        config.browser_profile_dir,
        protected_vaults(),
        allowed_target(),
    )
    egress.ledger.use(state / "egress-hosts.json")
    browser = PlaywrightImageNoteDownloader(config.media, config.browser_profile_dir)
    try:
        if args.command == "login":
            print("正在打开专用浏览器，请用抖音 App 扫码……")
            asyncio.run(browser.authenticate(timeout_seconds=args.timeout))
            print("登录完成")
        else:
            asyncio.run(browser.logout())
            print("专用浏览器会话已清除")
    finally:
        egress.ledger.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
