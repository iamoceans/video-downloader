#!/usr/bin/env python3
"""Download a public Douyin video from a share link.

Flow: resolve the share link to an aweme id, read the mobile share page's
_ROUTER_DATA payload, probe the watermark-free play endpoints across ratios
and keep the largest stream, download the MP4, and verify it with ffprobe
(optionally ffmpeg).
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1"
)
REFERER = "https://www.douyin.com/"
PLAY_URL = (
    "https://aweme.snssdk.com/aweme/v1/{endpoint}/"
    "?line=0&logo_name=aweme_diversion_search&ratio={ratio}&video_id={video_id}"
)
RATIOS = ("1080p", "720p", "540p", "origin", "default")
CHUNK = 1 << 20

URL_RE = re.compile(r"https?://[^\s<>\"'，。；、）】]+")
HOSTLESS_URL_RE = re.compile(r"(?:[\w-]+\.)*(?:douyin\.com|iesdouyin\.com)/\S+")
VIDEO_ID_RE = re.compile(r"/(?:video|note)/(\d+)")
INVALID_FS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


class DownloadError(Exception):
    """Any expected failure that should be reported to the user as-is."""


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def http_open(url: str, headers: dict[str, str] | None = None, timeout: int = 30):
    request = urllib.request.Request(url, headers=headers or {})
    return urllib.request.urlopen(request, timeout=timeout)


def to_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def resolve_video_id(raw: str) -> str:
    raw = raw.strip()
    if raw.isdigit():
        return raw

    match = URL_RE.search(raw)
    if match:
        url = match.group(0).rstrip(").,;!?")
    else:
        hostless = HOSTLESS_URL_RE.search(raw)
        if not hostless:
            raise DownloadError("没有在输入里找到抖音链接或作品 ID")
        url = "https://" + hostless.group(0).rstrip(").,;!?")

    # Unwrap redirect wrappers such as link.wtturl.cn/?target=<encoded url>.
    for _ in range(3):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        target = (query.get("target") or [None])[0]
        if not target or target == url:
            break
        if urllib.parse.urlsplit(target).scheme not in ("http", "https"):
            break
        url = target

    found = VIDEO_ID_RE.search(url)
    if found:
        return found.group(1)

    try:
        with http_open(url, {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}) as response:
            final_url = response.geturl()
            found = VIDEO_ID_RE.search(final_url)
            if found:
                return found.group(1)
            body = response.read(200_000).decode("utf-8", "ignore")
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise DownloadError(f"解析短链跳转失败: {exc}") from exc

    found = VIDEO_ID_RE.search(body)
    if found:
        return found.group(1)
    raise DownloadError("链接没有跳转到抖音视频页面，可能不是有效的抖音分享链接")


def extract_router_data(html: str) -> dict:
    match = re.search(r"_ROUTER_DATA\s*=\s*", html)
    if not match:
        raise DownloadError("分享页里没有找到 _ROUTER_DATA，页面结构可能已改版或触发了风控")
    start = html.find("{", match.end())
    if start < 0:
        raise DownloadError("分享页里的 _ROUTER_DATA 格式异常")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[start:])
    except json.JSONDecodeError as exc:
        raise DownloadError(f"_ROUTER_DATA 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise DownloadError("_ROUTER_DATA 不是预期的对象结构")
    return data


def find_item(router: dict) -> dict:
    loader = router.get("loaderData")
    if not isinstance(loader, dict):
        raise DownloadError("分享页数据结构异常：缺少 loaderData")
    for page in loader.values():
        if not isinstance(page, dict):
            continue
        response = page.get("videoInfoRes")
        if not isinstance(response, dict):
            continue
        items = response.get("item_list") or []
        if items and isinstance(items[0], dict):
            return items[0]
        status = response.get("status_code")
        detail = response.get("status_msg") or response.get("filter_list") or ""
        raise DownloadError(f"分享页没有返回作品数据: status={status} {detail}".strip())
    raise DownloadError("分享页没有返回作品数据（可能作品已删除、设为私密或触发风控）")


def fetch_item(aweme_id: str) -> dict:
    url = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
    headers = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9", "Referer": REFERER}
    try:
        with http_open(url, headers) as response:
            html = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise DownloadError(f"请求移动端分享页失败: {exc}") from exc
    return find_item(extract_router_data(html))


def parse_item(item: dict) -> dict:
    video = item.get("video") or {}
    images = item.get("images") or []
    if images or not video.get("play_addr"):
        raise DownloadError("这个作品是图文/图集，不是视频，本工具只下载视频作品")
    play_addr = video.get("play_addr") or {}
    video_id = play_addr.get("uri")
    if not video_id:
        raise DownloadError("作品数据里没有播放地址 URI")
    author = item.get("author") or {}
    duration_ms = to_int(video.get("duration") or item.get("duration"))
    url_list = play_addr.get("url_list") or []
    return {
        "aweme_id": str(item.get("aweme_id") or ""),
        "video_id": str(video_id),
        "desc": str(item.get("desc") or "").strip(),
        "author": str(author.get("nickname") or "").strip(),
        "duration_ms": duration_ms,
        "width": to_int(video.get("width")),
        "height": to_int(video.get("height")),
        "fallback_url": str(url_list[0]) if url_list else "",
    }


def probe(url: str) -> dict | None:
    headers = {
        "User-Agent": UA,
        "Referer": REFERER,
        "Accept": "*/*",
        "Range": "bytes=0-15",
    }
    try:
        with http_open(url, headers, timeout=20) as response:
            first = response.read(16)
            content_type = (response.headers.get("Content-Type") or "").lower()
            content_range = response.headers.get("Content-Range") or ""
            content_length = to_int(response.headers.get("Content-Length"))
            status = response.status
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return None
    if status not in (200, 206):
        return None
    if "text" in content_type or ("video" not in content_type and b"ftyp" not in first[:12]):
        return None
    total = to_int(content_range.rsplit("/", 1)[-1]) if "/" in content_range else content_length
    if total <= 0:
        return None
    return {"url": url, "total": total}


def pick_stream(video_id: str, fallback_url: str, ratios: tuple[str, ...] | None = None) -> dict | None:
    """Probe candidate ratios and keep the largest payload.

    Ratio labels are unreliable across videos: 1080p can return a smaller
    picture than 720p, and ratio=default can be a much higher-bitrate stream
    at the same resolution. Comparing total bytes picks the better stream in
    every case observed so far without downloading candidates twice.
    """
    candidates: list[dict] = []
    seen_sizes: set[int] = set()
    for ratio in (ratios or RATIOS):
        url = PLAY_URL.format(endpoint="play", ratio=ratio, video_id=video_id)
        info = probe(url)
        if not info:
            log(f"  {ratio}: 不可用")
            continue
        if info["total"] in seen_sizes:
            log(f"  {ratio}: {info['total'] / 1048576:.1f} MB（与已测候选相同，跳过）")
            continue
        seen_sizes.add(info["total"])
        info.update(ratio=ratio, watermarked=False)
        candidates.append(info)
        log(f"  {ratio}: 可用，{info['total'] / 1048576:.1f} MB")
    if candidates:
        best = max(candidates, key=lambda item: item["total"])
        log(f"  选中 {best['ratio']}（候选中体积最大），{best['total'] / 1048576:.1f} MB")
        return best
    if fallback_url:
        info = probe(fallback_url)
        if info:
            info.update(ratio="source", watermarked=True)
            log(f"  去水印流不可用，回退到分享页地址（带水印，{info['total'] / 1048576:.1f} MB）")
            return info
    return None


def clean_text(text: str, limit: int) -> str:
    text = re.sub(r"#([^#\s]+)", r"\1 ", text or "")
    text = INVALID_FS_RE.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" ._")
    return text[:limit].strip(" ._")


def build_filename(meta: dict) -> str:
    title = clean_text(meta["desc"], 50)
    author = clean_text(meta["author"], 20)
    if title and author:
        stem = f"{title}_{author}"
    else:
        stem = title or author or f"douyin_{meta['video_id']}"
    if stem.upper() in RESERVED_NAMES:
        stem = f"douyin_{stem}"
    return stem + ".mp4"


def download(url: str, dest: Path, expected_size: int, retries: int = 3) -> None:
    headers = {"User-Agent": UA, "Referer": REFERER, "Accept": "*/*"}
    part = dest.with_name(dest.name + ".part")
    last_error: object = None
    for attempt in range(1, retries + 1):
        try:
            if part.exists():
                part.unlink()
            with http_open(url, headers, timeout=60) as response:
                total = expected_size or to_int(response.headers.get("Content-Length"))
                done = 0
                last_report = 0.0
                with open(part, "wb") as handle:
                    while True:
                        chunk = response.read(CHUNK)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        now = time.monotonic()
                        if now - last_report >= 2:
                            last_report = now
                            if total:
                                log(f"  下载中 {done / total * 100:5.1f}% ({done / 1048576:.1f}/{total / 1048576:.1f} MB)")
                            else:
                                log(f"  已下载 {done / 1048576:.1f} MB")
            size = part.stat().st_size
            if total and size != total:
                raise DownloadError(f"文件大小不符: 期望 {total}，实际 {size}")
            if size < 1024:
                raise DownloadError(f"下载内容过小 ({size} 字节)")
            part.replace(dest)
            log(f"  下载完成，{size / 1048576:.1f} MB")
            return
        except (urllib.error.URLError, http.client.HTTPException, OSError, DownloadError) as exc:
            last_error = exc
            log(f"  第 {attempt} 次下载失败: {exc}")
            if part.exists():
                part.unlink()
            if attempt < retries:
                time.sleep(min(2 * attempt, 6))
    raise DownloadError(f"下载失败（重试 {retries} 次）: {last_error}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, full_decode: bool) -> dict:
    result: dict[str, object] = {
        "ffprobe": False,
        "video_codec": None,
        "audio_codec": None,
        "width": None,
        "height": None,
        "duration_sec": None,
        "full_decode": None,
    }
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
            if proc.returncode == 0:
                info = json.loads(proc.stdout)
                streams = info.get("streams") or []
                video = next((s for s in streams if s.get("codec_type") == "video"), None)
                audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
                fmt = info.get("format") or {}
                if video:
                    result.update(
                        ffprobe=True,
                        video_codec=video.get("codec_name"),
                        audio_codec=audio.get("codec_name") if audio else None,
                        width=video.get("width"),
                        height=video.get("height"),
                        duration_sec=round(float(fmt.get("duration") or video.get("duration") or 0), 3),
                    )
            else:
                log(f"  ffprobe 校验失败: {proc.stderr.strip()[:300]}")
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            log(f"  ffprobe 校验失败: {exc}")
    else:
        log("  未找到 ffprobe，跳过媒体信息校验")

    if full_decode:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise DownloadError("--full-decode 需要 ffmpeg，但 PATH 里没有找到")
        log("  正在完整解码校验（较慢）...")
        try:
            proc = subprocess.run(
                [ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DownloadError(f"ffmpeg 解码校验失败: {exc}") from exc
        result["full_decode"] = proc.returncode == 0 and not proc.stderr.strip()
        if not result["full_decode"]:
            raise DownloadError(f"ffmpeg 解码校验失败: {proc.stderr.strip()[:500]}")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="下载公开的抖音视频（优先 1080p 去水印流）")
    parser.add_argument("link", help="抖音链接、分享文案、link.wtturl.cn 跳转链接，或纯数字作品 ID")
    parser.add_argument("-o", "--out-dir", default=".", help="保存目录（默认当前目录）")
    parser.add_argument("--ratio", choices=("auto",) + RATIOS, default="auto", help="画质：auto 探测 1080p/720p/540p/origin/default 后取体积最大的一条")
    parser.add_argument("--dry-run", action="store_true", help="只解析并探测播放地址，不下载")
    parser.add_argument("--full-decode", action="store_true", help="下载后用 ffmpeg 做一次完整解码校验")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        log("[1/4] 解析链接...")
        aweme_id = resolve_video_id(args.link)
        log(f"      作品 ID: {aweme_id}")

        log("[2/4] 读取移动端分享页...")
        item = fetch_item(aweme_id)
        meta = parse_item(item)
        log(f"      {meta['author'] or '未知作者'}: {meta['desc'][:40] or '(无文案)'}")

        ratios = None if args.ratio == "auto" else (args.ratio,)
        log("[3/4] 探测播放地址...")
        stream = pick_stream(meta["video_id"], meta["fallback_url"], ratios)
        if not stream:
            raise DownloadError("播放地址探测失败：所有画质都不可用，作品可能受限或接口已变更")

        summary = {
            "ok": True,
            "platform": "douyin",
            "aweme_id": meta["aweme_id"] or aweme_id,
            "title": meta["desc"],
            "author": meta["author"],
            "duration_sec": round(meta["duration_ms"] / 1000, 3),
            "width": meta["width"],
            "height": meta["height"],
            "ratio": stream["ratio"],
            "watermarked": stream["watermarked"],
            "size_bytes": stream["total"],
            "size_mb": round(stream["total"] / 1048576, 2),
        }
        if args.dry_run:
            summary["url"] = stream["url"]
            summary["path"] = None
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0

        out_dir = Path(args.out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / build_filename(meta)
        log(f"[4/4] 保存到 {dest}")
        if dest.exists() and dest.stat().st_size == stream["total"]:
            log("  目标文件已存在且大小一致，跳过下载")
        else:
            download(stream["url"], dest, stream["total"])
        summary["path"] = str(dest)
        summary["sha256"] = sha256_file(dest)
        summary["verification"] = verify(dest, args.full_decode)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except DownloadError as exc:
        log(f"错误: {exc}")
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        message = f"网络请求失败: {exc}"
        log(f"错误: {message}")
        print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
