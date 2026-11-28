import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
import httpx
from bs4 import BeautifulSoup

CHANNEL = os.environ.get("TG_CHANNEL", "").strip()
LIMIT = int(os.environ.get("SCAN_LIMIT", "50") or "50")
SOURCE_NAME = os.environ.get("SOURCE_NAME", "Telegram IPA Source").strip()
SOURCE_ID = os.environ.get("SOURCE_ID", "com.example.source").strip()

def normalize_channel(link: str) -> str:
    m = re.search(r"t\.me/(?:s/)?([A-Za-z0-9_]+)", link)
    return m.group(1) if m else link.strip().lstrip("@")

def parse_version_from_name(name: str) -> str:
    m = re.search(r"v?(\d+\.\d+(?:\.\d+)?)", name, re.I)
    return m.group(1) if m else "1.0"

def parse_size_bytes(size_str: str) -> int:
    if not size_str:
        return 0
    s = size_str.strip().upper()
    m = re.match(r"([0-9.]+)\s*(B|KB|MB|GB)", s)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2)
    mult = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}.get(unit, 1)
    return int(val * mult)

def main():
    username = normalize_channel(CHANNEL)
    if not username:
        raise ValueError("Invalid Telegram channel")

    out_dir = Path("output")
    out_dir.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent": "Mozilla/5.0"}
    posts = []
    seen = set()
    before = None

    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        while len(posts) < LIMIT:
            url = f"https://t.me/s/{username}" + (f"?before={before}" if before else "")
            resp = client.get(url)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            wraps = soup.select(".tgme_widget_message_wrap")
            if not wraps:
                break
            min_id = None
            for w in wraps:
                msg = w.select_one(".tgme_widget_message")
                if not msg:
                    continue
                dp = msg.get("data-post", "")
                if "/" not in dp:
                    continue
                mid = int(dp.split("/")[-1])
                min_id = mid if min_id is None else min(min_id, mid)
                if mid in seen:
                    continue
                seen.add(mid)

                title_el = w.select_one(".tgme_widget_message_document_title")
                if not title_el:
                    continue
                fname = title_el.get_text(strip=True)
                if not fname.lower().endswith(".ipa"):
                    continue

                extra_el = w.select_one(".tgme_widget_message_document_extra")
                size_bytes = parse_size_bytes(extra_el.get_text(strip=True) if extra_el else "")

                text_el = w.select_one(".tgme_widget_message_text")
                caption = text_el.get_text("\n", strip=True) if text_el else ""

                in_app_url = f"https://t.me/{username}/{mid}?embed=1&mode=tme&file={quote(fname)}"

                posts.append({
                    "id": mid,
                    "filename": fname,
                    "size": size_bytes,
                    "caption": caption,
                    "downloadURL": in_app_url,
                    "channel": username,
                })
                if len(posts) >= LIMIT:
                    break
            if not min_id or min_id <= 1:
                break
            before = min_id

    apps_map = {}
    for p in posts:
        clean_title = re.sub(r"\.ipa$", "", p["filename"], flags=re.I)
        clean_title = re.sub(r"[_-]+v?\d+\.\d+(?:\.\d+)?.*$", "", clean_title, flags=re.I).strip() or p["filename"]
        bundle = f"{SOURCE_ID}.{re.sub(r'[^A-Za-z0-9]+', '.', clean_title).strip('.').lower()}"
        ver = {
            "version": parse_version_from_name(p["filename"]),
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "size": p["size"],
            "downloadURL": p["downloadURL"],
            "localizedDescription": p["caption"][:500],
            "minOSVersion": "15.0",
            "telegramMessageId": p["id"],
            "telegramChannel": username,
        }
        if bundle not in apps_map:
            apps_map[bundle] = {
                "name": clean_title,
                "bundleIdentifier": bundle,
                "developerName": f"@{username}",
                "subtitle": p["filename"],
                "localizedDescription": p["caption"][:1000],
                "versions": [ver],
            }
        else:
            apps_map[bundle]["versions"].append(ver)

    apps_list = list(apps_map.values())
    source_obj = {
        "name": SOURCE_NAME,
        "identifier": SOURCE_ID,
        "subtitle": f"@{username}",
        "description": f"Built on GitHub from https://t.me/{username} (no server IPA storage)",
        "apps": apps_list,
        "news": [],
    }
    source_info = {
        "name": SOURCE_NAME,
        "identifier": SOURCE_ID,
        "subtitle": f"@{username}",
        "description": source_obj["description"],
        "iconURL": "",
        "storageChannelLink": f"https://t.me/{username}",
        "autoChannelDownload": True,
    }

    (out_dir / "source.json").write_text(json.dumps(source_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "apps.json").write_text(json.dumps(apps_list, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "source_info.json").write_text(json.dumps(source_info, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    main()
