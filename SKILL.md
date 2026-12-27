---
name: video-downloader
description: 下载抖音、B站、YouTube、X（Twitter）的公开视频。当用户发来这些平台的视频链接、短链、分享文案或抖音作品 ID，并要求下载、保存、提取视频或去水印时使用；覆盖 v.douyin.com、link.wtturl.cn 跳转、bilibili.com/b23.tv、youtube.com/youtu.be、x.com/twitter.com。不用于图文/图集，不保证在无 shell、无外网的沙箱中可用。
---

# 视频下载（抖音 / B站 / YouTube / X）

一个入口 `scripts/video_download.py` 自动判断平台：**抖音**走内置的移动端分享页 + 播放直链接口；**B站 / YouTube / X**交给 `yt-dlp` 并由 `ffmpeg` 合并。下载后统一做 ffprobe、SHA-256 校验，可选全片解码。

## 快速开始

```powershell
$env:PYTHONIOENCODING = "utf-8"
python scripts/video_download.py "<链接或分享文案>" -o "<输出目录>"
```

- 先确认 Python 3.9+（只用标准库）；非抖音平台还需要 `yt-dlp`（本机实测 2026.10.21，需支持 `--print-to-file`）和 `ffmpeg`。缺 yt-dlp 用 `python -m pip install -U yt-dlp` 安装。
- 用户没指定保存位置时，放在当前工作区的 `downloads/`。
- 成功时 **stdout 只有一份 JSON**（进度与日志在 stderr）：`ok`、`platform`、`path`、`title`、`size_bytes`、`size_mb`、`sha256`、`verification`；抖音另有 `aweme_id`、`author`、`duration_sec`、`width`、`height`、`ratio`、`watermarked`。
- 完成后用中文汇报：保存路径、标题/作者、实测分辨率、时长、大小。只有用户问技术细节时才贴完整 JSON。

## 平台路由

| 平台 | 链接特征 | 实现通道 | 公开内容登录/限制 |
| --- | --- | --- | --- |
| 抖音 | `douyin.com`、`iesdouyin.com`、`v.douyin.com`、`link.wtturl.cn?target=...`、纯数字作品 ID | 内置 `douyin_download.py`：iPhone UA 请求 `www.iesdouyin.com/share/video/<id>/`，解析 SSR JSON `_ROUTER_DATA`，再请求 `aweme.snssdk.com/aweme/v1/play/` 去水印直链 | 公开作品免 Cookie；分享页无 `item_list` 即作品删除/私密/仅好友可见或风控 |
| B站 | `bilibili.com`、`b23.tv`、`bili2233.cn` | `yt-dlp` BiliBili 提取器（WBI 签名） | 匿名只给低清（实测最高 512×384）；1080p 通常要用户自己的 cookies；4K/HDR/杜比要大会员；部分视频地区限制或已下架 |
| YouTube | `youtube.com`、`youtu.be`、`youtube-nocookie.com` | `yt-dlp` YouTube 提取器 | 公开视频免登录；年龄限制/会员/私密要 cookies；机房 IP 可能遇 Bot 检查 |
| X | `x.com`、`twitter.com`、`t.co` | `yt-dlp` Twitter 提取器（匿名 guest token → GraphQL → m3u8） | 公开推文免登录；受保护/敏感内容要 cookies；接口多变 |
| 其他 | 其余 URL | `yt-dlp` 通用提取器（能支持多少站点取决于 yt-dlp） | 取决于站点 |

`--dry-run`：抖音只解析元数据并探测画质，输出 JSON；其他平台等价于 `yt-dlp -F`，打印格式表（不是 JSON）。

## 常用命令

```powershell
# 抖音：自动探测 1080p/720p/540p/origin/default，取体积最大的候选（可能很大且可能是 HEVC）
python scripts/video_download.py "https://v.douyin.com/xxxx/" -o downloads
python scripts/video_download.py --dry-run "<整段分享文案>"
# 想要 H.264 1080p、较小体积时手动指定
python scripts/video_download.py --ratio 1080p "https://v.douyin.com/xxxx/" -o downloads

# X / YouTube / B站
python scripts/video_download.py --dry-run "https://x.com/<user>/status/<id>/video/1"
python scripts/video_download.py "https://x.com/<user>/status/<id>/video/1" -o downloads
python scripts/video_download.py "https://www.youtube.com/watch?v=<id>" -o downloads
python scripts/video_download.py "https://www.bilibili.com/video/BV<id>" -o downloads

# 需要登录态的内容：用用户自己浏览器里已有的 cookies
python scripts/video_download.py --cookies-from-browser edge "https://www.bilibili.com/video/BV<id>" -o downloads
python scripts/video_download.py --cookies cookies.txt "<url>" -o downloads

# 自定义 yt-dlp 格式 / 取消清晰度上限 / 全片解码校验
python scripts/video_download.py --format "http-10368+bestaudio" "<x url>" -o downloads
python scripts/video_download.py --max-height 0 "<youtube url>" -o downloads
python scripts/video_download.py --full-decode "<url>" -o downloads
```

## 参数

| 参数 | 适用 | 说明 |
| --- | --- | --- |
| `link`（位置参数） | 全部 | 链接、整段分享文案，或抖音纯数字作品 ID |
| `-o, --out-dir DIR` | 全部 | 保存目录，默认当前目录 |
| `--dry-run` | 全部 | 只解析/列格式，不下载 |
| `--full-decode` | 全部 | 下载后用 ffmpeg 全片解码校验（较慢） |
| `--ratio {auto,1080p,720p,540p,origin,default}` | 仅抖音 | 默认 `auto`：探测全部候选并选体积最大的一条；指定某个值则只用该流，失败回退带水印的 `playwm` |
| `--format FORMAT` | yt-dlp 平台 | 直接作为 `yt-dlp -f` 的自定义格式选择器（会覆盖 `--max-height`） |
| `--max-height N` | yt-dlp 平台 | 清晰度上限，默认 1080（`-S res:1080,ext:mp4:m4a`）；`0` 表示不设上限 |
| `--cookies-from-browser BROWSER` | yt-dlp 平台 | 从本机浏览器读取 cookies（edge / chrome / firefox / brave 等） |
| `--cookies FILE` | yt-dlp 平台 | 使用 Netscape 格式 cookies.txt |

## 画质与各平台策略

### 抖音：按体积最大选流（不是按 ratio 名称）

- 实测 ratio 名称不可靠：某视频 `1080p` 端点只返回 576×1024（8.19 MB），`720p` 反而返回 720×1280（10.35 MB）；另一条 `1080p/720p` 都只给 480×854 低码率（7.54 MB），`default` 是 35.59 MB、3.13 Mbps 的高码率版；还有一条 18 秒视频 `default` 是 94.12 MiB、1772×3840 HEVC 原画，而 `1080p` 只有 1080×2340 H.264、3.8 MB。
- 因此 `auto` 探测 `1080p`、`720p`、`540p`、`origin`、`default`，去重后**取字节数最大的流**（以体积作为质量代理，不额外下载候选）。若用户设备不支持 HEVC 或嫌文件大，用 `--ratio 1080p` 取 H.264 1080p 流。
- 所有去水印流都不可用时回退分享页 `playwm`（带水印，JSON 中 `watermarked: true`）。
- 图文/图集作品直接报错，不支持。

### X / YouTube / B站（yt-dlp）

- 默认 `-S "res:1080,ext:mp4:m4a"`：优先 1080p、mp4 容器 / m4a 音频，兼容性较好。已在 4K YouTube 视频上验证会选 1080p。
- X 实测：默认选 `hls-2810+hls-audio-128000-Audio`（46:12 视频合并后约 930 MiB），不会选约 3.35 GB 的 `http-10368`。想要更高码率就用 `--format` 按 `--dry-run` 里的格式 ID 指定。
- B站：匿名只能拿到低清（探测 `BV1xx411c7mD` 最高 512×384）；1080p 加 `--cookies-from-browser`；4K/HDR/杜比需要大会员权限，脚本只是携带用户已有的登录态。
- 多 P / 多视频 / 播放列表：脚本固定 `--no-playlist`，只下载当前单个；需要整列表时直接用 yt-dlp，本脚本不处理。
- 输出文件名：yt-dlp 平台为 `上传者_标题(前80字)_ID.mp4`，并加 `--windows-filenames`；抖音为「文案_作者.mp4」。

## 失败排查

| 现象 / 错误 | 处理 |
| --- | --- |
| `没有在输入里找到可识别的视频链接` | 让用户重发完整链接、分享文案或抖音作品 ID。 |
| 抖音 `分享页没有返回作品数据`、`status=...` | 作品已删除/私密/仅好友可见，或临时风控。把错误原样告诉用户；可稍后重试一次，不要反复刷接口。 |
| 抖音 `这个作品是图文/图集，不是视频` | 明确告知只支持视频作品。 |
| 抖音 `播放地址探测失败` | 作品受限或接口变动；确认网络能访问 `aweme.snssdk.com`，稍后重试一次。 |
| `没有找到 yt-dlp` | `python -m pip install -U yt-dlp`（或在有 yt-dlp 的环境执行）。 |
| `没有找到 ffmpeg` | 安装 ffmpeg 并加入 PATH；YouTube/B站/X 的高画质依赖它合并音视频。 |
| yt-dlp 提示 cookies / 登录 / `Sign in to confirm you're not a bot`，或 B站只列出低清 | 用用户自己浏览器的登录态重试：`--cookies-from-browser edge`；在没有浏览器的环境无法这样做，直接说明环境限制。不要伪造或绕过登录。 |
| B站 `This video may be deleted or geo-restricted` | 地区限制或已下架；不要硬试，报告用户。 |
| `yt-dlp 退出码 N` | 查看 stderr 原文（脚本已把 yt-dlp 输出转到 stderr）；常见原因是链接失效、需要 cookies 或 yt-dlp 过旧。 |
| 文件大小不符 / 下载失败（抖音） | 自动重试 3 次；仍失败多为网络或 CDN 限流，稍后重跑同一命令，残留 `.part` 会被清理。 |

## 跨 harness / 其他运行环境的限制（重要）

本 skill 假设运行环境能**启动子进程、写磁盘、访问对应站点**。换到别的 harness 前先核对：

### Antigravity 等自带内部浏览器的 IDE Agent

- **不要让内部浏览器打开 `douyin.com` / `x.com` 网页来下载**：X 对未登录网页访客弹登录墙；抖音网页版对缺少 `ttwid` 等 Cookie 的自动化会话触发风控；Antigravity 的内部浏览器是干净配置 + 桌面自动化指纹，所以会要求登录。
- 正确方式是在**终端**执行 `python scripts/video_download.py ...`（或直接用 yt-dlp）：本 skill 走的是移动端分享页 SSR + 播放直链 / 匿名 guest token，公开作品不需要登录。
- 如果 Agent 只有浏览器工具、没有 shell，本 skill 用不了；不要为了让它“能用”去伪造登录态或绕过登录墙。
- 需要登录的内容（B站 1080p、YouTube 年龄限制、X 受保护推文）：只有用户明确同意且本机有登录好的浏览器配置时才用 `--cookies-from-browser`；无头/远程浏览器通常没有可读的本地浏览器配置。

### ChatGPT 网页版 / ChatGPT App / Codex

- ChatGPT 的 Skills 入口（官方帮助页）：侧栏 `Plugins → Skills → Add → Upload from your computer`，目前面向符合条件的 **Business / Enterprise / Healthcare / Edu** 工作区（受管理员权限控制），上传后会扫描，可能被标 Needs Review / Blocked。个人 Plus 不在官方列出的范围内。
- 独立 skill（SKILL.md + scripts）直接在 **ChatGPT 桌面 app、Codex CLI、IDE 扩展**里可用；**ChatGPT 网页版 / 移动端**要用需打包成 **plugin**（`skills/` + `plugin.json`）。
- 只把 zip 发到某个网页/网盘/GitHub，并把 URL 给 ChatGPT，**不会**被自动安装或执行；网页只是分发渠道。
- **执行能力**：没有代码执行/终端的对话只能读 SKILL.md 给步骤，不能实际下载。有沙箱时也要看策略：OpenAI API hosted shell 文档明确 **出网默认关闭**；沙箱无法出网时，抖音分享页、`aweme.snssdk.com`、X、YouTube、B站全部会失败。即使能出网，境外机房 IP 也可能触发抖音风控、YouTube Bot 检查或 B站地区限制。
- **文件落点**：下载的文件在沙箱磁盘，不在用户电脑。ChatGPT 只能通过沙箱生成的可下载附件/链接交付；API hosted shell 要写到 `/mnt/data` 并返回链接。大文件（几百 MB 到 GB）还可能受界面上限影响。
- **依赖**：沙箱通常没有 `yt-dlp`、`ffmpeg`、`ffprobe`。缺 yt-dlp 时 YouTube/B站/X 不可用；缺 ffmpeg 时无法合并音视频，也不能 `--full-decode`；校验会退化为只查大小与 SHA-256。
- **OpenAI API**：`POST /v1/skills` 上传 zip → 获得 skill id → 挂到 Responses API 的 hosted shell（`tools[].environment.skills`）；产物写 `/mnt/data`。参考：[Build skills](https://learn.chatgpt.com/docs/build-skills)、[Skills in OpenAI API](https://developers.openai.com/cookbook/examples/skills_in_api)、[Skills in ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt)。
- 在 ChatGPT/Codex 上更稳的路径：在**本地**用 Codex CLI / ChatGPT 桌面 app / IDE 扩展运行本 skill（本机外网、yt-dlp、ffmpeg 均实测可用），或把这个下载能力部署成自己的 MCP / API 服务，由你的服务器执行并返回下载链接。

### 通用限制

- 只处理**公开视频**。私密、好友可见、仅会员、付费、年龄限制、地区限制内容不在保证范围；需要登录时只用用户自己的 cookies，不绕过权限。
- 抖音 `auto` 可能选中体积很大的 HEVC 原画流；X 的 `http-10368` 约 3+ GB。先 `--dry-run` 看大小和格式再决定。
- 抖音直链与 X 的 m3u8 都会过期，每次现场解析，不要把旧地址写进脚本或文档。
- 抽帧确认（可选）：`ffmpeg -v error -y -ss 5 -i "<视频>" -frames:v 1 "<预览.jpg>"`，再用读图工具查看。

## 实测记录（2026-12-27）

- 抖音：`auto` 探测新逻辑验证——`7716406484841532710` 选中 `default` 35.59 MB（旧逻辑误选低码率 7.54 MB）；`7721683572131002259` 经统一入口实际下载得到 `default` 94.12 MiB、1772×3840 HEVC 原画，ffprobe 通过；`7722721248593104191` 探测到 `default` 122.1 MB。此前多条视频已验证下载与全片解码。
- YouTube：统一入口实际下载 `jNQXAC9IVRw`（Me at the zoo），320×240 AV1 + AAC，0.51 MiB，`--full-decode` 通过。
- B站：`--dry-run` 对 `BV1xx411c7mD` 成功列出格式（匿名最高 512×384）；4K 视频探测确认 `res:1080` 会选 1080p。
- X：`yt-dlp -F` 与选择器验证通过（`-S res:1080,ext:mp4:m4a` 选 `hls-2810+hls-audio-128000-Audio`）；此前已用同一选择逻辑实际下载 46:12 / 930 MiB 成片并校验。
