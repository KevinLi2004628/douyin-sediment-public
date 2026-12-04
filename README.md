# 抖音沉淀工具

> **English summary.** A personal-study fork of [Dou-wiki](https://github.com/WYgao29/Dou-wiki) (MIT, © 2026 WYgao29). It lets you tick videos in *your own* Douyin favorites from an Obsidian checklist, then transcribes them locally and writes one source note per video into your Obsidian vault, with batch undo. It only processes content you saved yourself, never bypasses captchas or rate limits (it pauses and hands control back to you), and restricts network access to an explicit domain allowlist. Use it at your own risk and follow Douyin's terms of service and copyright law. The rest of this README is in Chinese.

把你在抖音收藏里**亲自勾选**的视频，在本机转写、整理成来源笔记，写进你自己的 Obsidian Vault。

## 来源与许可

- 本项目基于 [Dou-wiki](https://github.com/WYgao29/Dou-wiki)（作者 WYgao29）改造，沿用它的采集、转写和 MCP 基础能力。
- 许可证为 MIT，`LICENSE` 原样保留，其中包括原作者的版权声明 `Copyright (c) 2026 WYgao29`。
- 上游原来的功能、文档（`docs/`）和脚本（`scripts/`）保持原样，使用方法见 [Dou-wiki 的 README](https://github.com/WYgao29/Dou-wiki#readme)。

## ⚠️ 使用声明

- **仅用于个人学习和笔记整理。** 工具只处理你登录的抖音账号里**你自己收藏**的作品，而且必须由你在清单里逐条勾选后才会处理。
- **请遵守《抖音用户服务协议》和相关版权法律。** 转写和整理出的内容只供你个人使用，不要公开传播或用于商业用途。使用本工具产生的风险由你自行承担。
- **不提供绕过验证码、滑块或频率限制的能力。** 遇到登录过期、验证或 429 时，工具会立即暂停整批任务，等你在手机上处理好再继续，不会自动重试。
- 本项目和抖音、字节跳动没有任何关系。

## 和上游的区别

| 功能 | 说明 |
|---|---|
| 勾选清单 | 读取收藏，生成 Obsidian 待选清单。你勾选后，工具才会导入。已有的行和你写的备注不会被覆盖 |
| 批次导入 | 一批里逐条下载、转写和提交，每两条之间随机间隔。中断后可以继续 |
| 只写来源笔记 | 每个作品写一篇来源笔记。主题整合由你另行发起，程序没有写概念目录的代码路径 |
| 批次撤销 | 先预览撤销范围，确认后把笔记和附件移到 Vault 的 `.trash/`，可以恢复 |
| 出站域名白名单 | 专用浏览器和下载只能访问白名单里的域名，访问记录写进日志 |
| Vault 保护 | 列在保护名单里的 Vault 不会被写入。状态库、临时媒体和浏览器配置都必须放在 Vault 外 |

## 默认目录结构

工具默认按下面的结构读写 Vault（目前还不能配置）：

```text
<Vault>/
├── 00 收件箱/抖音待选清单.md        # 勾选清单
├── 05 知识库/10-原始资料/抖音/      # 来源笔记
├── 05 知识库/20-主题研究/           # 只读取文件名，用来填写 topics
└── .trash/                         # 撤销时移入
```

## 安装

环境要求：macOS（转写需要 Apple Silicon）、Python 3.12–3.13、[`uv`](https://github.com/astral-sh/uv)、`ffmpeg`。

```bash
git clone <本仓库地址> douyin-sediment
cd douyin-sediment
uv sync --locked --extra dev --extra asr --extra ocr --extra mlx
uv run --no-sync python -m playwright install chromium
```

语音模型的下载方法和上游相同，见 [Dou-wiki 的安装说明](https://github.com/WYgao29/Dou-wiki#quickstart)。

## 使用

1. **准备一个测试 Vault**，先在测试 Vault 里试用，确认没问题再用于正式 Vault。
2. **设置环境变量**（下面的路径都换成你自己的绝对路径）：

   | 变量 | 用途 |
   |---|---|
   | `DOUYIN_WIKI_CONFIG` | 配置文件（`config.toml`，其中的 `vault_path` 指向目标 Vault） |
   | `DOUYIN_SEDIMENT_STATE` | 状态目录，必须在 Vault 外 |
   | `DOUYIN_WIKI_BROWSER_PROFILE` | 专用浏览器配置目录，必须在 Vault 外 |
   | `DOUYIN_SEDIMENT_PROTECTED_VAULTS` | 禁止写入的 Vault 路径列表 |
   | `DOUYIN_SEDIMENT_ALLOWED_TARGET` | 可选：允许写入的那一个受保护 Vault |
   | `DOUYIN_SEDIMENT_INVENTORY_LIMIT` | 每次最多读取多少条收藏（默认 100） |

3. **扫码登录**：`uv run python -m douyin_wiki.sediment_auth login`（退出登录用 `logout`）。
4. **把 MCP 服务接入你的 AI 助手**（stdio 方式）：命令是 `<仓库>/.venv/bin/python -m douyin_wiki.sediment_mcp`，上面的环境变量写进 MCP 配置的 env。服务提供 8 个工具：`refresh_favorites`、`start_selected_batch`、`get_import_batch`、`get_import_context`、`resume_import_batch`、`submit_import_source`、`prepare_batch_undo`、`undo_batch`。建议把 `undo_batch` 设成每次都需要你手动批准。
5. **日常流程**：让助手刷新收藏 → 你在 Obsidian 清单里勾选 → 让助手开始导入并逐条提交 → 检查批次报告；不满意可以整批撤销。

## 开发

- 开发约定见 [AGENTS.md](AGENTS.md)。
- 运行测试：`uv run pytest`。Chromium 相关测试需要先安装 Playwright 的 Chromium。

## 许可证

[MIT](LICENSE)。原作品 © 2026 WYgao29。
