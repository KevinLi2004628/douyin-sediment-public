# AGENTS.md

本文件写给维护本仓库的 AI 编程助手和开发者，说明本仓库的开发约定。

## 项目是什么
本仓库基于 [Dou-wiki](https://github.com/WYgao29/Dou-wiki)（MIT）改造：用户在抖音收藏里亲自勾选视频，工具把这些视频转写、提炼成来源笔记，写进用户自己的 Obsidian Vault。改造部分的入口是 `src/douyin_wiki/sediment_*.py`、`import_batch.py`、`import_undo.py`、`inbox*.py`、`source_writer.py`、`media_stage.py` 和 `adapters/egress*.py`。上游原有的功能和文档（`docs/`、`scripts/`）保持原样。

## 硬规则
1. **不写私人信息**：提交说明、代码、注释、测试和文档里，都不写本机路径、用户名、邮箱、个人 Vault 的真实结构或内容、真实的抖音作品 ID 和账号标识，以及 Cookie 等凭据。测试只用假数据，例如 `7000000000000000001`、`example.invalid`、`SYNTHETIC_TOKEN`。
2. **不提交运行数据**：浏览器配置、Cookie、状态数据库（`*.sqlite3`）、备份、Vault 内容和 `.env` 都不进仓库，`.gitignore` 已经覆盖。
3. **只用测试 Vault**：开发和测试都使用独立的测试 Vault。真实 Vault 必须列在 `DOUYIN_SEDIMENT_PROTECTED_VAULTS` 里，由程序拦截写入。
4. **不写概念目录**：程序里不能有任何写入 `05 知识库/30-概念` 的代码路径。
5. **撤销可恢复**：撤销来源笔记和附件时，一律移到 Vault 的 `.trash/<操作说明> YYYY-MM-DD/`；只有工具自己生成的临时媒体和专用浏览器会话可以直接删除。
6. **不绕过平台限制**：遇到登录过期、验证码或频率限制（429）时，暂停整批并交给用户处理，不自动重试、不绕过。新增出站域名必须加进白名单（`adapters/egress.py`），并说明理由。
7. **保留署名**：保留 `LICENSE` 和 Dou-wiki 原作者的版权声明。

## 开发流程
- 先查后做：用任何库、框架或 API 之前，先查官方文档的当前版本。
- 有业务逻辑的部分先写测试：清单解析和写回、状态机、去重、备份和撤销。
- 提交前运行 `uv run pytest`；Chromium 相关测试需要先执行 `uv run playwright install chromium`。
- 需求或设计有变化时，先在 Issue 或 PR 描述里说明，再改代码。
