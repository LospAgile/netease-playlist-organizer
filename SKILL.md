---
name: netease-playlist-organizer
description: >-
  Analyze, classify, and organize NetEase Cloud Music playlists (especially large
  "Liked Songs / 我喜欢的音乐" collections) by language, mood, genre, and scene,
  then launch a local interactive web console for faceted filtering, manual tuning,
  and safe incremental syncing back to private NetEase playlists. Use when the user
  wants to analyze their NetEase playlist taste, declutter liked songs without making
  their profile messy, filter songs by combined criteria (e.g., lively Korean or
  lively Mandarin songs), rediscover dusty old favorites, or sync organized playlists
  to NetEase Cloud Music.
---

# 网易云歌单自动整理 Skill

用于分析和整理网易云音乐歌单（尤其是长期只点喜欢、未手动归类的“我喜欢的音乐”）。支持把歌单整理成 5 个克制的隐私歌单，并在本地网页里按语种、情绪、曲风、场景自由组合筛选，再增量同步回网易云。

## 适用场景

- 分析歌单里主要是什么类型的歌（语种、曲风、年代、常听歌手、沉底老歌）。
- 把杂乱的红心歌单拆成几个简洁的大类歌单，同时保持主页干净不花哨。
- 临时按组合找歌听（例如韩语活泼的歌、中文活泼的歌、粤语伤感、沉底民谣），并同步到手机端收听。

## 执行步骤

> 路径提示：执行下方命令前，请先切换到本 `SKILL.md` 所在的目录（不要在用户当前工作目录直接运行相对路径）。

### 1. 准备运行环境

在 Skill 根目录检查 `.venv` 及其核心依赖；若不存在或依赖不完整，则初始化并安装 [requirements.txt](./requirements.txt)（若官方 PyPI 超时，可加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`）：

```bash
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# macOS / Linux
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

### 2. 拉取并分析歌单

获取用户的网易云歌单分享链接（含 `163cn.tv` 短链）或歌单 ID，使用 `.venv` 内的 Python 运行 [analyze_playlist.py](./scripts/analyze_playlist.py)：

```bash
# Windows (PowerShell)
.\.venv\Scripts\python.exe scripts/analyze_playlist.py "https://music.163.com/playlist?id=<PLAYLIST_ID>"

# macOS / Linux
./.venv/bin/python scripts/analyze_playlist.py "https://music.163.com/playlist?id=<PLAYLIST_ID>"
```

脚本会拉取全部曲目元数据、对港乐及双语曲目补齐歌词特征、完成语种/情绪/曲风/场景标注，并输出统计结果。根据真实数据向用户汇报歌单构成，再确认分类偏好。

如果用户的红心歌单设为私密导致未登录时拉取为空，直接跳到第 3 步启动本地页面，让用户先在页面右上角登录，再点“一键导入我的「我喜欢的音乐」”。

### 3. 后台启动本地网页控制台

作为 Agent 启动 [run.py](./run.py) 时，请务必**以守护/后台进程方式启动并加上 `--no-browser`**，避免阻塞当前终端交互（默认监听 `127.0.0.1:8765`，被占用会自动顺延）：

```bash
# Windows (PowerShell，建议通过后台任务启动)
.\.venv\Scripts\python.exe run.py --port 8765 --no-browser

# macOS / Linux（建议后台运行）
./.venv/bin/python run.py --port 8765 --no-browser &
```

启动后请求 `GET http://127.0.0.1:8765/api/overview`（或实际顺延后的端口）确认服务已就绪，再将地址提供给用户。用户在浏览器打开页面后可以：
- 查看 5 个固定大类，或通过语种、情绪、曲风、场景筛选面板组合找歌，并手动修改锁定单曲标签。
- 通过新版 `type=3` 扫码或粘贴 `MUSIC_U` Cookie 登录网易云。
- 预览差异后增量同步 5 个固定隐私歌单，或把任意筛选组合新建为独立歌单 / 覆写刷新“· 随心听”隐私歌单。

## 注意事项

1. 不要修改或删除用户原本的“我喜欢的音乐”（`specialType == 5`）。
2. 登录凭证仅保存在本地 `data/session.json`，可选的 LLM API Key 仅保存在 `config/llm_config.json`，运行时配置保存在 `data/buckets_config.json`（不修改 Git 跟踪的 `config/buckets.json`）。
3. 网易云请求默认不走系统代理（免疫 SOCKS5 代理报错与海外节点风控）；如需显式走环境代理，可设置环境变量 `NETEASE_USE_ENV_PROXY=1`。

更多架构和扩展说明见 [architecture.md](./references/architecture.md)。
