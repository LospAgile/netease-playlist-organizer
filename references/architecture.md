# 架构设计与多平台扩展说明

## 模块分层

```text
app/
├── paths.py           # 源码运行与 PyInstaller 冻结单文件运行的路径隔离（bundle_dir vs runtime_dir）
├── providers/
│   ├── base.py        # 统一音乐平台适配器抽象基类（MusicProvider）
│   └── netease.py     # 网易云音乐实现（weapi 加密、type=3 扫码、Cookie 直连、播放权限体检、差量同步）
├── classifier/
│   ├── knowledge.py   # 精细语种、港乐粤语填词人指纹、欧美摇滚/R&B、二次元与游戏原声知识库
│   └── engine.py      # 四维正交标签 + 声明式规则路由 + 模板重算 + 可选 OpenAI 兼容 LLM 精分
├── store.py           # 本地 JSON 原子持久化（workspace.json / buckets_config.json / llm_config.json）
├── server.py          # FastAPI 本地接口、多歌单合并去重、模板切换、本地扩展 CORS 桥接
└── static/index.html  # 零构建依赖的极简 Web 控制台

config/
├── buckets.json       # 只读默认大类模板（运行时不回写，避免污染 Git）
└── templates.json     # 4 套预设分类模板的声明式规则定义

extension/             # Chrome / Edge Manifest V3 极简扩展（读取 music.163.com Cookie 推送至本地端口）
scripts/
├── analyze_playlist.py  # 支持单/多歌单链接合并分析的 CLI
└── build_desktop.py     # PyInstaller 单文件桌面版打包脚本
```

## 为什么采用「歌词特征 + 填词人指纹 + 声明式规则 + 可选 LLM」混合引擎？

1. **香港粤语书面语难题**：港乐经典粤语歌（如林夕、黄伟文、潘伟源、向雪怀填词作品）歌词大多为书面语汉字，不含“嘅/喺/咗”等口语字。引擎并发拉取港乐双语歌手歌词后，结合填词人指纹与曲库规则，可将同一位双语歌手（如陈奕迅、张学友、王菲）的粤语歌与国语歌精准分开。
2. **声明式模板与即时重算**：每首歌先独立打好四维标签（语种、情绪、曲风、场景），再由 `config/templates.json` 或 `data/buckets_config.json` 中的声明式规则（`languages` / `moods` / `genres` / `tags` / `keywords` / `fallback`）路由到对应大类。用户切换模板或增删自定义大类时，直接复用已有四维标签与歌词特征在本地毫秒级重算，无需重新请求网易云接口。
3. **零 API Key 开箱即用**：内置规则与歌词引擎无需配置任何外部大模型 Key 即可对数千首歌在数秒内完成分类；若用户在界面中配置了 DeepSeek / OpenAI 等兼容 API Key，也可启用大模型对曲目做语义精分。
4. **人工微调永久锁定**：用户在页面中修改任意单曲的语种、情绪、曲风或固定歌单归属后，对应条目会打上 `locked: true`，后续刷新歌单或重新分类时保留有效锁定（若切换模板后旧桶已不存在，才按新规则重新落桶）。

## 网易云风控、免环境打包与安全机制

- **登录防风控（扫码 + 浏览器扩展 + Cookie）**：网易云不定期收紧旧版扫码通道。本工具默认采用新版 `type=3` 扫码，同时提供配套 Manifest V3 浏览器插件（仅请求 `music.163.com` 与 `127.0.0.1` 最小权限，自动探测 `8765-8775` 端口的 `/api/ping` 并将 `MUSIC_U` 推送到 `/api/netease/cookie_login`）以及手动粘贴 `MUSIC_U` 作为备用方案。
- **单文件打包路径隔离**：`app/paths.py` 在 PyInstaller 冻结模式下将静态资源与只读模板指向 `sys._MEIPASS`，将用户可写的 `data/` 目录指向可执行文件所在目录，确保双击即用且数据不随临时解包目录丢失。
- **差量先加后删写入**：覆写已有歌单时先将新增曲目写入确认成功后，再移除旧有多余曲目，避免写入中途触发风控导致原歌单被清空；每批 50 首、间隔 0.8 秒限速提交。
- **隐私歌单与红心保护**：新建歌单默认传入 `privacy="10"`（仅自己可见）；代码层在预览与同步执行双处严格拦截 `specialType == 5`（「我喜欢的音乐」），绝不做任何修改或删除。

## 扩展 QQ 音乐 / 酷狗音乐（Roadmap）

1. 在 `app/providers/` 下新增 `qqmusic.py` 或 `kugou.py`，继承 `MusicProvider` 实现读取与写入接口；
2. 对于写入接口受限的平台，可直接复用本工具内置的 **纯文本导出（`歌名 - 歌手`）** 能力，配合各 App 自带的“识别文字导入歌单”完成零风控落库。
