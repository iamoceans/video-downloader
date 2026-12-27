#!/usr/bin/env python3
"""Download a public video from Douyin, Bilibili, YouTube or X with one CLI.

Douyin uses the bundled SSR/play-endpoint downloader; other platforms are
handed to yt-dlp with a 1080p MP4-friendly default and ffmpeg verification.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import douyin_download as dy

URL_RE = re.compile(r"https?://[^\s<>\"'，。；、）】]+")
BARE_URL_RE = re.compile(
    r"(?:[\w-]+\.)+(?:douyin\.com|douyinpic\.com|bilibili\.com|b23\.tv|bili2233\.cn|youtu\.be|youtube\.com|x\.com|twitter\.com|t\.co)/\S+"
)
PLATFORM_DOMAINS = {
    "douyin": ("douyin.com", "iesdouyin.com"),
    "bilibili": ("bilibili.com", "b23.tv", "bili2233.cn"),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "x": ("x.com", "twitter.com", "t.co"),
}
PLATFORM_LABELS = {"douyin": "抖音", "bilibili": "B站", "youtube": "YouTube", "x": "X", "generic": "通用"}


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def fail(message: str, code: int = 1) -> int:
    log(f"错误: {message}")
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
    return code


def extract_url(raw: str) -> str | None:
    match = URL_RE.search(raw.strip())
    if match:
        return match.group(0).rstrip(").,;!?")
    match = BARE_URL_RE.search(raw)
    if match:
        return "https://" + match.group(0).rstrip(").,;!?")
    return None


def unwrap_url(url: str) -> str:
    # Unwrap redirect wrappers such as link.wtturl.cn/?target=<encoded url>.
    for _ in range(3):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        target = (query.get("target") or [None])[0]
        if not target or target == url:
            break
        if urllib.parse.urlsplit(target).scheme not in ("http", "https"):
            break
        url = target
    return url


def detect_platform(raw: str) -> str:
    raw = raw.strip()
    if raw.isdigit():
        return "douyin"
    url = extract_url(raw)
    if not url:
        return "unknown"
    host = (urllib.parse.urlsplit(unwrap_url(url)).hostname or "").lower()
    for platform, domains in PLATFORM_DOMAINS.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return platform
    return "generic"


def cookie_args(args: argparse.Namespace) -> list[str]:
    extra: list[str] = []
    if args.cookies_from_browser:
        extra += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookies:
        extra += ["--cookies", args.cookies]
    return extra


def run_ytdlp(args: argparse.Namespace, platform: str) -> int:
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        return fail("没有找到 yt-dlp，请先安装：python -m pip install -U yt-dlp")
    url = extract_url(args.link)
    if not url:
        return fail("没有在输入里找到可下载的链接")
    url = unwrap_url(url)
    label = PLATFORM_LABELS.get(platform, platform)

    if args.dry_run:
        command = [ytdlp, "--no-warnings", "--no-playlist", *cookie_args(args), "-F", url]
        log(f"[{label}] yt-dlp -F")
        return subprocess.run(command).returncode

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("ffmpeg"):
        return fail("没有找到 ffmpeg；YouTube/B站/X 的高画质需要 ffmpeg 合并音视频流，请先安装并加入 PATH")

    fd, list_name = tempfile.mkstemp(prefix="ytdlp_path_", suffix=".txt")
    os.close(fd)
    list_path = Path(list_name)

    template = str(out_dir / "%(uploader)s_%(title).80s_%(id)s.%(ext)s")
    command = [
        ytdlp, "--no-warnings", "--no-playlist", "--newline",
        "--retries", "10", "--fragment-retries", "20", "--concurrent-fragments", "4",
        "--merge-output-format", "mp4", "--windows-filenames",
        "-o", template,
        "--print-to-file", "after_move:filepath", str(list_path),
        *cookie_args(args),
    ]
    if args.format:
        command += ["-f", args.format]
    else:
        sort_spec = "res,ext:mp4:m4a" if args.max_height == 0 else f"res:{args.max_height},ext:mp4:m4a"
        command += ["-S", sort_spec]
    command.append(url)

    log(f"[{label}] 调用 yt-dlp 下载（进度来自 yt-dlp）...")
    # Keep stdout for the final JSON summary; yt-dlp progress is diagnostic output.
    code = subprocess.run(command, stdout=sys.stderr, stderr=sys.stderr).returncode

    paths: list[str] = []
    if list_path.exists():
        paths = [line.strip() for line in list_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        list_path.unlink(missing_ok=True)

    if code != 0:
        return fail(f"yt-dlp 退出码 {code}", code if code > 0 else 1)
    if not paths:
        return fail("yt-dlp 结束但未返回输出文件路径")

    dest = Path(paths[-1])
    if not dest.exists():
        return fail(f"找不到 yt-dlp 报告的输出文件：{dest}")

    try:
        verification = dy.verify(dest, args.full_decode)
        summary = {
            "ok": True,
            "platform": platform,
            "title": dest.stem,
            "path": str(dest),
            "size_bytes": dest.stat().st_size,
            "size_mb": round(dest.stat().st_size / 1048576, 2),
            "sha256": dy.sha256_file(dest),
            "verification": verification,
        }
    except dy.DownloadError as exc:
        return fail(str(exc))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="一个入口下载抖音 / B站 / YouTube / X 的公开视频")
    parser.add_argument("link", help="视频链接、整段分享文案，或抖音纯数字作品 ID")
    parser.add_argument("-o", "--out-dir", default=".", help="保存目录（默认当前目录）")
    parser.add_argument("--dry-run", action="store_true", help="只解析/列出格式，不下载")
    parser.add_argument("--full-decode", action="store_true", help="下载后用 ffmpeg 完整解码校验")
    parser.add_argument("--ratio", choices=("auto", "1080p", "720p", "540p", "origin", "default"), default="auto", help="仅抖音：画质；auto 探测全部候选并取体积最大的一条")
    parser.add_argument("--format", help="仅 yt-dlp 平台：自定义 yt-dlp 格式选择器（-f）")
    parser.add_argument("--max-height", type=int, default=1080, help="仅 yt-dlp 平台：优先的清晰度上限，默认 1080；0 表示不限制")
    parser.add_argument("--cookies-from-browser", metavar="BROWSER", help="仅 yt-dlp 平台：读取本机浏览器 cookies（edge/chrome/firefox/brave 等）")
    parser.add_argument("--cookies", metavar="FILE", help="仅 yt-dlp 平台：使用 Netscape 格式 cookies.txt")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    platform = detect_platform(args.link)
    if platform == "unknown":
        return fail("没有在输入里找到可识别的视频链接")

    if platform == "douyin":
        if args.cookies or args.cookies_from_browser:
            log("提示: 抖音走分享页与播放直链，不需要 cookies；这两个参数仅对 yt-dlp 平台生效。")
        dy_args = [args.link, "-o", args.out_dir]
        if args.dry_run:
            dy_args.append("--dry-run")
        if args.full_decode:
            dy_args.append("--full-decode")
        if args.ratio != "auto":
            dy_args += ["--ratio", args.ratio]
        return dy.main(dy_args)

    return run_ytdlp(args, platform)


if __name__ == "__main__":
    raise SystemExit(main())
