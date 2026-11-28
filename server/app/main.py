import asyncio, hmac, json, os, plistlib, re, shutil, threading, time, uuid, zipfile
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote, unquote

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError, UserAlreadyParticipantError
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import InputMessagesFilterDocument

# ───────────── الإعدادات ─────────────
DATA = Path(os.getenv("DATA_DIR", "/data"))
FILES, ICONS, TMP = DATA / "files", DATA / "icons", DATA / "tmp"
for d in (FILES, ICONS, TMP):
    d.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "db.json"
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.getenv("API_KEY", "")
TG_API_ID = int(os.getenv("TG_API_ID", "0") or 0)
TG_API_HASH = os.getenv("TG_API_HASH", "")

# ───────────── قاعدة البيانات (ملف JSON) ─────────────
_lock = threading.RLock()
DEFAULT_DB = {
    "source": {"name": "My Source", "identifier": "com.example.source",
               "subtitle": "", "description": "", "iconURL": ""},
    "apps": {},
    "processed": {},
}


def load() -> dict:
    with _lock:
        db = json.loads(DB_PATH.read_text("utf-8")) if DB_PATH.exists() else {}
    for k, v in DEFAULT_DB.items():
        db.setdefault(k, json.loads(json.dumps(v)))
    return db


def save(db: dict):
    with _lock:
        tmp = DB_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(DB_PATH)


@contextmanager
def edit():
    with _lock:
        db = load()
        yield db
        save(db)


# ───────────── أدوات IPA ─────────────
def safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)


def parse_ipa(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        plist_name = next((n for n in names if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)), None)
        if not plist_name:
            raise ValueError("الملف ليس IPA صالحاً (لا يوجد Info.plist)")
        info = plistlib.loads(z.read(plist_name))
        app_dir = plist_name.rsplit("/", 1)[0] + "/"

        icon_names = []
        primary = info.get("CFBundleIcons", {}).get("CFBundlePrimaryIcon", {})
        if isinstance(primary, dict):
            icon_names += primary.get("CFBundleIconFiles", [])
        icon_names += info.get("CFBundleIconFiles", [])
        prefixes = [i.replace(".png", "") for i in icon_names]
        cands = [n for n in names
                 if n.startswith(app_dir) and n.lower().endswith(".png")
                 and "/" not in n[len(app_dir):]
                 and any(n.split("/")[-1].startswith(p) for p in prefixes)]
        if not cands:
            cands = [n for n in names if n.startswith(app_dir + "AppIcon") and n.lower().endswith(".png")]
        icon = z.read(max(cands, key=lambda n: z.getinfo(n).file_size)) if cands else None

    bundle = info.get("CFBundleIdentifier")
    if not bundle:
        raise ValueError("لا يوجد Bundle ID")
    return {
        "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or bundle,
        "bundle": bundle,
        "version": str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or "1.0"),
        "minOS": str(info.get("MinimumOSVersion", "14.0")),
        "icon": icon,
    }


def add_ipa(tmp: Path, notes: str = "") -> dict:
    meta = parse_ipa(tmp)
    bundle, version = meta["bundle"], meta["version"]
    fname = safe(f"{bundle}-{version}.ipa")
    dest = FILES / fname
    shutil.move(str(tmp), dest)

    icon_url = ""
    if meta["icon"]:
        (ICONS / f"{safe(bundle)}.png").write_bytes(meta["icon"])
        icon_url = f"{BASE_URL}/icons/{safe(bundle)}.png"

    ver = {
        "version": version,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "size": dest.stat().st_size,
        "downloadURL": f"{BASE_URL}/files/{quote(fname)}",
        "localizedDescription": (notes or "")[:1000],
        "minOSVersion": meta["minOS"],
    }
    with edit() as db:
        app = db["apps"].get(bundle)
        if not app:
            app = {"name": meta["name"], "bundleIdentifier": bundle, "developerName": "",
                   "subtitle": "", "localizedDescription": "", "iconURL": icon_url,
                   "tintColor": "", "screenshotURLs": [], "versions": []}
            db["apps"][bundle] = app
        elif icon_url and not app.get("iconURL"):
            app["iconURL"] = icon_url
        app["versions"] = [v for v in app["versions"] if v["version"] != version]
        app["versions"].insert(0, ver)
        return app


def remove_files(versions: list):
    for v in versions:
        (FILES / Path(unquote(v["downloadURL"])).name).unlink(missing_ok=True)


def clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in ("", None, [])}


def build_source(db: dict) -> dict:
    apps = []
    for a in db["apps"].values():
        item = clean({**a, "versions": [clean(v) for v in a["versions"]]})
        item.setdefault("developerName", "Unknown")
        apps.append(item)
    return {**clean(db["source"]), "apps": apps, "news": []}


# ───────────── تليجرام ─────────────
tg = TelegramClient(str(DATA / "tg_session"), TG_API_ID, TG_API_HASH)
login_state: dict = {}
jobs: dict = {}
_tasks: set = set()


@asynccontextmanager
async def lifespan(_):
    if not API_KEY:
        raise RuntimeError("ضع API_KEY في ملف .env")
    await tg.connect()
    yield
    await tg.disconnect()


app = FastAPI(title="IPA Source Server", lifespan=lifespan)


def auth(x_api_key: str = Header(default="")):
    if not API_KEY or not hmac.compare_digest(x_api_key, API_KEY):
        raise HTTPException(401, "مفتاح API غير صحيح")


async def resolve(link: str):
    m = re.search(r"(?:t\.me/\+|joinchat/)([\w-]+)", link)
    if m:
        try:
            r = await tg(ImportChatInviteRequest(m.group(1)))
            return r.chats[0]
        except UserAlreadyParticipantError:
            return (await tg(CheckChatInviteRequest(m.group(1)))).chat
    m = re.search(r"t\.me/(?:s/)?([A-Za-z0-9_]+)", link)
    return await tg.get_entity(m.group(1) if m else link.strip().lstrip("@"))


async def run_scan(job: dict, link: str, limit: int, only_new: bool):
    try:
        entity = await resolve(link)
        key = str(entity.id)
        done_ids = set(load()["processed"].get(key, []))
        job["status"] = "scanning"
        msgs = []
        async for m in tg.iter_messages(entity, limit=limit, filter=InputMessagesFilterDocument):
            name = m.file.name if m.file else None
            if name and name.lower().endswith(".ipa") and not (only_new and m.id in done_ids):
                msgs.append(m)
        job["total"] = len(msgs)
        job["status"] = "downloading"
        for m in reversed(msgs):  # الأقدم أولاً
            job["current"] = m.file.name
            job["progress"] = 0
            tmp = TMP / f"{uuid.uuid4()}.ipa"

            def cb(cur, total):
                job["progress"] = int(cur * 100 / total) if total else 0

            try:
                await tg.download_media(m, file=str(tmp), progress_callback=cb)
                await asyncio.to_thread(add_ipa, tmp, m.message or "")
                with edit() as db:
                    db["processed"].setdefault(key, []).append(m.id)
            except Exception as e:
                tmp.unlink(missing_ok=True)
                job["errors"].append(f"{m.file.name}: {e}")
            job["done"] += 1
        job.update(status="finished", current=None, progress=100)
    except Exception as e:
        job.update(status="failed", error=str(e))


class PhoneBody(BaseModel):
    phone: str


class VerifyBody(BaseModel):
    code: str
    password: Optional[str] = None


class ScanBody(BaseModel):
    link: str
    limit: int = 50
    only_new: bool = True


@app.get("/api/tg/status", dependencies=[Depends(auth)])
async def tg_status():
    return {"authorized": await tg.is_user_authorized()}


@app.post("/api/tg/send-code", dependencies=[Depends(auth)])
async def tg_send_code(body: PhoneBody):
    try:
        r = await tg.send_code_request(body.phone)
    except Exception as e:
        raise HTTPException(400, str(e))
    login_state.update(phone=body.phone, hash=r.phone_code_hash)
    return {"ok": True}


@app.post("/api/tg/verify", dependencies=[Depends(auth)])
async def tg_verify(body: VerifyBody):
    if not login_state:
        raise HTTPException(400, "أرسل الكود أولاً")
    try:
        try:
            await tg.sign_in(phone=login_state["phone"], code=body.code,
                             phone_code_hash=login_state["hash"])
        except SessionPasswordNeededError:
            if not body.password:
                raise HTTPException(401, "الحساب يحتاج كلمة مرور التحقق بخطوتين")
            await tg.sign_in(password=body.password)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"authorized": True}


@app.post("/api/channel/scan", dependencies=[Depends(auth)])
async def scan(body: ScanBody):
    if not await tg.is_user_authorized():
        raise HTTPException(400, "سجّل الدخول إلى تليجرام أولاً من الإعدادات")
    job = {"id": uuid.uuid4().hex[:8], "link": body.link, "status": "starting", "total": 0,
           "done": 0, "current": None, "progress": 0, "errors": [], "error": None,
           "created": time.time()}
    jobs[job["id"]] = job
    t = asyncio.create_task(run_scan(job, body.link, max(1, min(body.limit, 2000)), body.only_new))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return job


@app.get("/api/jobs", dependencies=[Depends(auth)])
def list_jobs():
    return sorted(jobs.values(), key=lambda j: j["created"], reverse=True)[:20]


# ───────────── إدارة التطبيقات ─────────────
class AppUpdate(BaseModel):
    name: Optional[str] = None
    developerName: Optional[str] = None
    subtitle: Optional[str] = None
    localizedDescription: Optional[str] = None
    iconURL: Optional[str] = None
    tintColor: Optional[str] = None
    screenshotURLs: Optional[list[str]] = None


class VersionUpdate(BaseModel):
    localizedDescription: Optional[str] = None
    minOSVersion: Optional[str] = None


class SourceUpdate(BaseModel):
    name: Optional[str] = None
    identifier: Optional[str] = None
    subtitle: Optional[str] = None
    description: Optional[str] = None
    iconURL: Optional[str] = None


@app.get("/api/apps", dependencies=[Depends(auth)])
def list_apps():
    return list(load()["apps"].values())


@app.put("/api/apps/{bundle}", dependencies=[Depends(auth)])
def update_app(bundle: str, body: AppUpdate):
    with edit() as db:
        a = db["apps"].get(bundle)
        if not a:
            raise HTTPException(404, "التطبيق غير موجود")
        a.update(body.model_dump(exclude_none=True))
        return a


@app.delete("/api/apps/{bundle}", dependencies=[Depends(auth)])
def delete_app(bundle: str):
    with edit() as db:
        a = db["apps"].pop(bundle, None)
    if not a:
        raise HTTPException(404, "التطبيق غير موجود")
    remove_files(a["versions"])
    (ICONS / f"{safe(bundle)}.png").unlink(missing_ok=True)
    return {"ok": True}


@app.put("/api/apps/{bundle}/versions/{version}", dependencies=[Depends(auth)])
def update_version(bundle: str, version: str, body: VersionUpdate):
    with edit() as db:
        a = db["apps"].get(bundle)
        v = next((x for x in a["versions"] if x["version"] == version), None) if a else None
        if not v:
            raise HTTPException(404, "الإصدار غير موجود")
        v.update(body.model_dump(exclude_none=True))
        return a


@app.delete("/api/apps/{bundle}/versions/{version}", dependencies=[Depends(auth)])
def delete_version(bundle: str, version: str):
    with edit() as db:
        a = db["apps"].get(bundle)
        if not a:
            raise HTTPException(404, "التطبيق غير موجود")
        gone = [v for v in a["versions"] if v["version"] == version]
        a["versions"] = [v for v in a["versions"] if v["version"] != version]
        if not a["versions"]:
            db["apps"].pop(bundle)
            (ICONS / f"{safe(bundle)}.png").unlink(missing_ok=True)
    remove_files(gone)
    return {"ok": True}


@app.post("/api/upload", dependencies=[Depends(auth)])
async def upload(request: Request, filename: str = "app.ipa"):
    tmp = TMP / f"{uuid.uuid4()}.ipa"
    with open(tmp, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
    try:
        return await asyncio.to_thread(add_ipa, tmp)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, str(e))


@app.get("/api/source", dependencies=[Depends(auth)])
def get_source():
    return load()["source"]


@app.put("/api/source", dependencies=[Depends(auth)])
def put_source(body: SourceUpdate):
    with edit() as db:
        db["source"].update(body.model_dump(exclude_none=True))
        return db["source"]


# ───────────── السورس العام ─────────────
@app.get("/source.json")
def source_json():
    return JSONResponse(build_source(load()))


app.mount("/files", StaticFiles(directory=FILES), name="files")
app.mount("/icons", StaticFiles(directory=ICONS), name="icons")
