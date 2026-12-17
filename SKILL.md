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

# NetEase Playlist Organizer Skill

将庞杂的网易云「我喜欢的音乐」或任意歌单，自动分析并整理为**克制不花哨的 5 大固定隐私歌单 + 自由四维组合筛选控制台**（语种 × 情绪氛围 × 曲风 × 场景年代），支持预览微调、打捞沉底老歌与安全增量同步回网易云。

## 适用场景

- 用户希望分析自己网易云歌单的真实品味构成（语种、曲风、年代、高频歌手、沉底老歌）。
- 用户想把几百上千首红心歌曲自动整理成干净克制的子歌单，但不想把主页弄花哨。
- 用户想按临时组合听歌（例如「韩语 + 活泼轻快」「中文 + 活泼轻快」「粤语 + 深情伤感」「沉底民谣」），并一键推送到手机端收听。

## 执行步骤

### 1. 准备 Python 独立环境

在 Skill 根目录下检查 `.venv`；若不存在则创建并安装 [requirements.txt](./requirements.txt)：

```bash
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# macOS / Linux
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

### 2. 拉取并分析用户歌单

向用户获取网易云歌单分享链接或歌单 ID（公开歌单无需登录即可拉取全量曲目与歌词），然后运行 [analyze_playlist.py](./scripts/analyze_playlist.py)：

```bash
# 使用 .venv 中的 Python 运行
python scripts/analyze_playlist.py "https://music.163.com/playlist?id=<PLAYLIST_ID>"
```

脚本会自动完成：
1. 拉取歌单全部曲目元数据并缓存至本地 `data/`；
2. 对香港/双语歌手与中英混合曲目并发补齐歌词特征，精准区分粤语、国语、闽南语、英语、日语、韩语等；
3. 为每首歌打上四维正交标签（`language` / `mood` / `genre` / `tags`）并映射到方案 B 五大克制歌单；
4. 在终端输出完整的歌单画像统计报告（语种、情绪、曲风、年代、Top 歌手、最近收藏 vs 早期沉底对比）。

根据脚本输出的真实数据，向用户总结清晰的歌单画像，并确认目标歌单命名与整理方案。

### 3. 启动本地交互式预览与同步控制台

运行 [run.py](./run.py) 启动本地 Web 服务（默认 `http://127.0.0.1:8765`，可使用 `--port` 指定端口、`--no-browser` 禁止自动弹浏览器）：

```bash
python run.py --port 8765
```

告知用户打开浏览器访问 `http://127.0.0.1:8765`，可在界面中完成：
- **预览与微调**：点击 5 张固定歌单卡片或使用 **语种 / 情绪氛围 / 曲风 / 场景与年代** 胶囊弹窗自由组合筛选；点击单曲标签可直接修改并永久锁定。
- **登录网易云**：支持新版 `type=3` 手机扫码登录，或 **Cookie 直连（粘贴 `MUSIC_U`）** 绕过网易云 `8821` 扫码风控。
- **安全同步回网易云**：
  - **同步 5 大固定歌单**：先展示 Dry-run 差异预览，默认新建为**隐私歌单**（对外主页零打扰），分批限速、幂等去重写入。
  - **组合筛选建单 / 刷新「· 随心听」**：把任意多维组合（如「韩语 + 活泼轻快」）一键新建为独立隐私歌单，或原地刷新唯一的 `· 随心听` 隐私歌单。

## 安全与隐私红线

1. **绝不修改源歌单**：所有写入操作仅针对新建或复用的目标整理歌单，严禁删除或修改用户的「我喜欢的音乐」（`specialType == 5`）。
2. **本地凭证隔离**：用户登录凭证仅保存在本地 `data/session.json`，可选的 LLM API Key 仅保存在 `config/llm_config.json`，严禁打印、外传或提交到 Git 仓库。
3. **验证方式**：启动服务后可通过 `GET http://127.0.0.1:8765/api/overview` 验证 `200 OK` 与曲目总数是否准确。

## 进阶参考

- 多平台扩展（QQ 音乐 / 酷狗音乐 Provider 接入规范）与接口风控说明，请参阅 [architecture.md](./references/architecture.md)。
