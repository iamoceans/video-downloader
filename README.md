# video-downloader

一个入口下载 **抖音 / B站 / YouTube / X** 的公开视频：抖音走内置的分享页 + 播放直链接口（免 Cookie、自动选最优流）；B站 / YouTube / X 交给 yt-dlp，由 ffmpeg 合并，下载后做 ffprobe + SHA-256 校验。

## 安装

解压后把整个 `video-downloader/` 目录复制到任一 skills 位置（优先级从高到低）：

- `<项目>/.dsh/skills/` 或 `<项目>/.agents/skills/`
- `~/.dsh/skills/` 或 `~/.agents/skills/`

Windows 用户级示例：`C:\Users\<你>\.agents\skills\video-downloader\SKILL.md`。新开会话生效，或直接运行脚本。

> 本 skill 取代早先的 `douyin-video-downloader`；两者不要同时安装。

## 依赖

- Python 3.9+（脚本只用标准库）
- `yt-dlp`（B站 / YouTube / X 必需；本机实测 2026.10.21）：`python -m pip install -U yt-dlp`
- `ffmpeg` / `ffprobe`（yt-dlp 平台合并音视频与校验必需；抖音校验可选）

## 用法

```powershell
$env:PYTHONIOENCODING = "utf-8"
python scripts/video_download.py "<链接或整段分享文案>" -o "downloads"
```

```powershell
# 抖音
python scripts/video_download.py "https://v.douyin.com/xxxx/" -o downloads
python scripts/video_download.py --dry-run "<分享文案>"
python scripts/video_download.py --ratio 1080p "<链接>" -o downloads   # 要 H.264 / 小体积时

# X / YouTube / B站
python scripts/video_download.py --dry-run "https://x.com/<user>/status/<id>/video/1"
python scripts/video_download.py "https://x.com/<user>/status/<id>/video/1" -o downloads
python scripts/video_download.py "https://www.youtube.com/watch?v=<id>" -o downloads
python scripts/video_download.py --cookies-from-browser edge "https://www.bilibili.com/video/BV<id>" -o downloads
```

| 参数 | 说明 |
| --- | --- |
| `link` | 链接、整段分享文案或抖音作品 ID |
| `-o, --out-dir` | 输出目录，默认当前目录 |
| `--dry-run` | 抖音：只解析并探测；yt-dlp 平台：打印 `yt-dlp -F` |
| `--full-decode` | 下载后 ffmpeg 全片解码校验 |
| `--ratio` | 仅抖音：`auto`（默认，探全部取最大）或 `1080p/720p/540p/origin/default` |
| `--format` | 仅 yt-dlp：自定义 `-f` 格式选择器 |
| `--max-height` | 仅 yt-dlp：清晰度上限，默认 1080；`0` 表示不限 |
| `--cookies-from-browser` / `--cookies` | 仅 yt-dlp：需要登录态时使用用户自己的 cookies |

成功时 stdout 是 JSON（`ok`、`platform`、`path`、`title`、`size_mb`、`sha256`、`verification` 等），进度与日志在 stderr。

## 画质要点

- 抖音不按 ratio 名称选流：实测 `1080p` 有时比 `720p` 更小更糊，`default` 常是高码率/HEVC 原画。`auto` 探测 `1080p / 720p / 540p / origin / default` 后取体积最大的一条；不接受大文件或设备不支持 HEVC 时用 `--ratio 1080p`。
- B站匿名只给低清（实测最高 512×384），1080p 需 `--cookies-from-browser`；4K/HDR 需大会员账户。
- X 默认选 1080p HLS 流 + 128k 音频；高码率直链体积更大，需要时用 `--format` 指定。

## 环境限制

- 需要能执行命令、访问外网的环境（本机 / Codex CLI / 带终端的 Agent）。只有浏览器的 Agent（如 Antigravity 的内部浏览器）会撞登录墙，应改用终端执行脚本。
- ChatGPT 网页版 / API 的 Skills 上传受套餐与工作区限制，沙箱通常无外网、无 yt-dlp/ffmpeg，文件也落在沙箱而非用户电脑；详见 [SKILL.md](SKILL.md) 的「跨 harness / 其他运行环境的限制」。
- 只保证公开视频；私密、会员、付费、地区受限内容需要用户自己的登录态，脚本不绕过权限。

## 文件结构

```
video-downloader/
├── LICENSE
├── SKILL.md
├── README.md
└── scripts/
    ├── video_download.py      # 统一入口：路由 + yt-dlp 封装 + 校验
    └── douyin_download.py     # 抖音：分享页 SSR + 播放直链，auto 按体积选最优流
```

## 许可

Copyright (c) 2026 Ocean.

除另有说明外，本项目原创内容采用 [APACHE2.0NC-1.0](LICENSE)：这是基于 Apache 风格、排除 Anthropic, PBC 及相关方的自定义许可证。该许可证允许查看源码，但不符合 OSI 的开源定义。许可证文本来自 [tacticodotai/apache2.0nc](https://github.com/tacticodotai/apache2.0nc)。
