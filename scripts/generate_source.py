import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from bs4 import BeautifulSoup

CHANNEL = os.environ.get("TG_CHANNEL", "").strip()
LIMIT = max(1, min(int(os.environ.get("SCAN_LIMIT", "50") or "50"), 500))
SOURCE_NAME = os.environ.get("SOURCE_NAME", "Telegram IPA Source").strip()
SOURCE_ID = os.environ.get("SOURCE_ID", "com.example.source").strip()
OUT = Path("output")
UA = {"User-Agent": "Mozilla/5.0 (compatible; PublicTelegramSourceIndexer/1.0)"}


def normalize_channel(value):
    m = re.search(r"(?:https?://)?t\.me/(?:s/)?([A-Za-z0-9_]+)", value)
    return m.group(1) if m else value.strip().lstrip("@").strip("/")


def version_from_text(value):
    m = re.search(r"(?:^|[\s_\-\[(])v?(\d+\.\d+(?:\.\d+){0,2})(?:[\s_\-\])]|$)", value, re.I)
    return m.group(1) if m else "1.0"


def size_bytes(value):
    m = re.search(r"([\d.]+)\s*(B|KB|MB|GB)", value or "", re.I)
    if not m:
        return 0
    return int(float(m.group(1)) * {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}[m.group(2).upper()])


def safe_name(value):
    return re.sub(r"[^A-Za-z0-9._-]+", ".", value).strip(".") or "application"


def get_links(wrap):
    found = []
    selectors = [
        ".tgme_widget_message_text a[href]",
        ".tgme_widget_message_inline_keyboard a[href]",
        ".tgme_widget_message_link_preview a[href]",
        ".tgme_widget_message_photo_wrap[href]",
    ]
    for selector in selectors:
        for node in wrap.select(selector):
            href = (node.get("href") or "").strip()
            if href.startswith(("https://", "http://")) and "t.me" not in (urlparse(href).hostname or ""):
                if href not in found:
                    found.append(href)
    return found


def scan(client, channel):
    output, seen = [], set()
    before = None
    while len(output) < LIMIT:
        page = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        response = client.get(page)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        wraps = soup.select(".tgme_widget_message_wrap")
        if not wraps:
            break
        min_id = None
        for wrap in wraps:
            node = wrap.select_one(".tgme_widget_message")
            if not node:
                continue
            data_post = node.get("data-post", "")
            if "/" not in data_post:
                continue
            try:
                mid = int(data_post.rsplit("/", 1)[1])
            except ValueError:
                continue
            min_id = mid if min_id is None else min(min_id, mid)
            if mid in seen:
                continue
            seen.add(mid)

            title_node = wrap.select_one(".tgme_widget_message_document_title")
            filename = title_node.get_text(" ", strip=True) if title_node else ""
            is_ipa = filename.lower().endswith(".ipa")
            caption_node = wrap.select_one(".tgme_widget_message_text")
            caption = caption_node.get_text("\n", strip=True) if caption_node else ""
            links = get_links(wrap)
            if not is_ipa and not links:
                continue

            extra = wrap.select_one(".tgme_widget_message_document_extra")
            date_node = wrap.select_one("time")
            try:
                date = datetime.fromisoformat(date_node.get("datetime", "").replace("Z", "+00:00")).strftime("%Y-%m-%d")
            except Exception:
                date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

            post_url = f"https://t.me/{channel}/{mid}"
            size = size_bytes(extra.get_text(" ", strip=True) if extra else "")
            if is_ipa:
                title = re.sub(r"\.ipa$", "", filename, flags=re.I)
                telegram_reference = f"{post_url}?embed=1&mode=tme&file={quote(filename)}"
                # Prefer an external link in the post if present; otherwise preserve Telegram's public file-preview reference.
                download = links[0] if links else telegram_reference
                output.append({
                    "message_id": mid, "title": title, "filename": filename,
                    "caption": caption, "size": size, "date": date,
                    "download_url": download, "post_url": post_url,
                    "external_links": links,
                    "source_type": "external_link" if links else "telegram_attachment_reference"
                })
            else:
                title = caption.splitlines()[0][:100] if caption else f"رابط تطبيق {mid}"
                for link in links:
                    output.append({
                        "message_id": mid, "title": title, "filename": "",
                        "caption": caption, "size": 0, "date": date,
                        "download_url": link, "post_url": post_url,
                        "external_links": [link], "source_type": "external_link"
                    })
                    if len(output) >= LIMIT:
                        break
            if len(output) >= LIMIT:
                break
        if not min_id or min_id <= 1:
            break
        before = min_id
    return output[:LIMIT]


def main():
    channel = normalize_channel(CHANNEL)
    if not channel:
        raise ValueError("Set TG_CHANNEL to a public Telegram channel username or link.")
    OUT.mkdir(parents=True, exist_ok=True)
    old_path = Path("docs/source.json")
    try:
        old = json.loads(old_path.read_text("utf-8")) if old_path.exists() else {}
    except Exception:
        old = {}

    with httpx.Client(timeout=35, follow_redirects=True, headers=UA) as client:
        entries = scan(client, channel)

    apps = {}
    for app in old.get("apps", []):
        if app.get("bundleIdentifier"):
            apps[app["bundleIdentifier"]] = app

    for entry in entries:
        title = entry["title"] or entry["filename"] or f"Telegram app {entry['message_id']}"
        clean = re.sub(r"[_\-\s]+v?\d+(?:\.\d+){1,3}.*$", "", title, flags=re.I).strip() or title
        bundle = f"{SOURCE_ID}.{safe_name(clean).lower()}"
        app = apps.get(bundle) or {
            "name": clean,
            "bundleIdentifier": bundle,
            "developerName": f"@{channel}",
            "subtitle": entry["filename"] or title,
            "localizedDescription": entry["caption"][:1000],
            "versions": []
        }
        versions = app.setdefault("versions", [])
        if any(v.get("telegramChannel") == channel and v.get("telegramMessageId") == entry["message_id"] for v in versions):
            continue
        version = {
            "version": version_from_text(entry["filename"] or title or entry["caption"]),
            "date": entry["date"],
            "size": entry["size"],
            "downloadURL": entry["download_url"],
            "localizedDescription": entry["caption"][:1000],
            "minOSVersion": "15.0",
            "telegramMessageId": entry["message_id"],
            "telegramChannel": channel,
            "telegramPostURL": entry["post_url"],
            "sourceType": entry["source_type"]
        }
        if entry["external_links"]:
            version["externalLinks"] = entry["external_links"]
        versions.insert(0, version)
        app["name"] = clean
        app["developerName"] = f"@{channel}"
        app["localizedDescription"] = entry["caption"][:1000] or app.get("localizedDescription", "")
        apps[bundle] = app

    apps_list = sorted(apps.values(), key=lambda x: (x.get("name") or "").casefold())
    source = {
        "name": old.get("name") or SOURCE_NAME,
        "identifier": old.get("identifier") or SOURCE_ID,
        "subtitle": f"@{channel}",
        "description": "Public Telegram channel index. No Telegram account login and no IPA file storage in this repository.",
        "apps": apps_list,
        "news": old.get("news", [])
    }
    info = {
        "name": source["name"], "identifier": source["identifier"],
        "subtitle": source["subtitle"], "description": source["description"],
        "iconURL": old.get("iconURL", ""),
        "storageChannelLink": f"https://t.me/{channel}",
        "autoChannelDownload": True, "telegramLoginRequired": False
    }
    (OUT / "source.json").write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "apps.json").write_text(json.dumps(apps_list, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "source_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "scan_report.json").write_text(json.dumps({
        "channel": channel, "indexed": len(entries),
        "telegramAttachmentReferences": sum(x["source_type"] == "telegram_attachment_reference" for x in entries),
        "externalLinks": sum(x["source_type"] == "external_link" for x in entries),
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "warning": "Telegram-native files are referenced through public post/embed URLs. These are not guaranteed direct CDN URLs."
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Indexed {len(entries)} entries without logging into Telegram or downloading IPA files.")


if __name__ == "__main__":
    main()