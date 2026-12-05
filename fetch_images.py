#!/usr/bin/env python3
"""下载东方幻存神签的 128 张签图。

签图来自 THBWiki，本仓库不随代码分发（共约 92MB）。
首次使用本插件前，请在插件目录下运行：

    python3 fetch_images.py

脚本会按 data/slips.json 里的角色名逐个下载到 data/images/，
已存在的文件会自动跳过，可以重复运行。
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).parent
DATA = BASE / "data"
OUT = DATA / "images"
API = "https://thwiki.cc/api.php"
UA = {"User-Agent": "Mozilla/5.0 (compatible; genzon-mikuji/2.0)"}
WIDTH = 800


def api(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read().decode())


def thumb_url(original: str, width: int = WIDTH) -> str:
    """把原图 URL 转成缩略图 URL。"""
    parts = original.split("/")
    h1, h2, name = parts[-3], parts[-2], parts[-1]
    base = "/".join(parts[:-3])
    return f"{base}/thumb/{h1}/{h2}/{name}/{width}px-{name}"


def main() -> int:
    slips_path = DATA / "slips.json"
    if not slips_path.is_file():
        print(f"缺少 {slips_path}", file=sys.stderr)
        return 1

    slips = json.loads(slips_path.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)

    # 一次性取回全部图片信息，避免逐张查 API
    info = {}
    cont = None
    while True:
        params = {
            "action": "query", "list": "allimages",
            "aiprefix": "东方幻存神签", "ailimit": "500",
            "aiprop": "url", "format": "json",
        }
        if cont:
            params["aicontinue"] = cont
        d = api(params)
        for item in d["query"]["allimages"]:
            info[item["name"]] = item["url"]
        cont = d.get("continue", {}).get("aicontinue")
        if not cont:
            break

    ok = skip = fail = 0
    for s in slips:
        n = s["number"]
        name = f"东方幻存神签（{s['character']}）.png"
        original = info.get(name)
        if not original:
            print(f"  [{n:03d}] 未找到图片：{name}", flush=True)
            fail += 1
            continue

        dst = OUT / f"{n:03d}.png"
        if dst.is_file() and dst.stat().st_size > 1000:
            skip += 1
            continue

        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    thumb_url(original), headers={**UA, "Referer": "https://thwiki.cc/"}
                )
                with urllib.request.urlopen(req, timeout=60) as r:
                    dst.write_bytes(r.read())
                ok += 1
                break
            except Exception as exc:
                if attempt == 2:
                    print(f"  [{n:03d}] 下载失败：{exc}", flush=True)
                    fail += 1
                else:
                    time.sleep(2)
        time.sleep(0.2)

        if n % 20 == 0:
            print(f"进度 {n}/{len(slips)}", flush=True)

    total = sum(f.stat().st_size for f in OUT.glob("*.png"))
    print(f"\n完成：新增 {ok}，跳过 {skip}，失败 {fail}")
    print(f"图片目录：{OUT}（{len(list(OUT.glob('*.png')))} 张，{total / 1024 / 1024:.1f} MB）")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
