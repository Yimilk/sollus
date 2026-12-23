# -*- coding: utf-8 -*-
"""chat_core —— 会话框（主界面）的独立内核。

数据只读写本目录下的 mainui_data/：
  providers.json   接口（仅默认一条本地模型，可在界面里再加 API）
  characters.json  角色卡
  chats.json       会话
  memory.json      长期记忆
  bg.json          聊天区背景
  media/           头像与背景图片

不读取任何外部项目的旧数据；模型走 OpenAI 兼容接口：
本地默认连 ai_config.json 里的 llama-server（127.0.0.1:8081），
也可以填任意 OpenAI 兼容 API。
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "mainui_data"
MEDIA_DIR = DATA_DIR / "media"
PROVIDERS_FILE = DATA_DIR / "providers.json"
CHARS_FILE = DATA_DIR / "characters.json"
CHATS_FILE = DATA_DIR / "chats.json"
MEMO_FILE = DATA_DIR / "memory.json"
BG_FILE = DATA_DIR / "bg.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",
           ".tif", ".tiff", ".ico", ".pnm", ".ppm", ".pgm"}
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".avi", ".mov", ".m4v", ".wmv", ".flv"}
_LOCK = threading.RLock()


# ------------------------------------------------------------------ 基础读写
def _read_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _write_json(path: Path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ 本地引擎
def _local_cfg() -> dict:
    cfg = _read_json(ROOT / "ai_config.json", {})
    return cfg if isinstance(cfg, dict) else {}


def norm_base(url: str) -> str:
    base = (url or "").strip().rstrip("/")
    if not base:
        return ""
    if not base.endswith("/v1"):
        base += "/v1"
    return base


def local_base() -> str:
    cfg = _local_cfg()
    host = cfg.get("host") or "127.0.0.1"
    try:
        port = int(cfg.get("port") or 8081)
    except Exception:
        port = 8081
    return f"http://{host}:{port}"


def local_state() -> str:
    """ready / starting / down（只探测，不启动）。"""
    try:
        r = requests.get(local_base() + "/health", timeout=2)
        if r.status_code == 200 and '"ok"' in r.text:
            return "ready"
        return "starting"
    except Exception:
        return "down"


def _python_exe() -> str:
    exe = sys.executable or "python"
    if os.path.basename(exe).lower().startswith("pythonw"):
        cand = Path(exe).with_name("python.exe")
        if cand.exists():
            return str(cand)
    return exe


def ensure_llama(timeout: int = 150) -> str:
    """本地引擎没起就拉起来（调 start_ai.py），等到就绪或超时。"""
    if local_state() == "ready":
        return "ready"
    script = ROOT / "start_ai.py"
    if not script.exists():
        return "missing"
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [_python_exe(), str(script)],
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except Exception:
        return "fail"
    deadline = time.time() + max(10, timeout)
    while time.time() < deadline:
        time.sleep(1.0)
        if local_state() == "ready":
            return "ready"
    return "timeout"


# ------------------------------------------------------------------ 接口 providers
def default_providers() -> dict:
    return {
        "active": "local",
        "list": [
            {
                "id": "local",
                "name": "本地模型",
                "kind": "local",
                "baseUrl": "",
                "model": "auto",
                "apiKey": "",
            }
        ],
    }


def load_providers() -> dict:
    d = default_providers()
    j = _read_json(PROVIDERS_FILE, None)
    if not isinstance(j, dict) or not isinstance(j.get("list"), list):
        return d
    items = [p for p in j["list"] if isinstance(p, dict) and p.get("id")]
    if not any(p.get("id") == "local" for p in items):
        items.insert(0, d["list"][0])
    ids = {p["id"] for p in items}
    active = j.get("active") if j.get("active") in ids else items[0]["id"]
    return {"active": active, "list": items}


PROV = load_providers()


def save_prov():
    _write_json(PROVIDERS_FILE, PROV)


def active_prov() -> dict:
    for p in PROV["list"]:
        if p.get("id") == PROV.get("active"):
            return p
    return PROV["list"][0]


def set_active_prov(pid: str):
    ids = {p.get("id") for p in PROV["list"]}
    if pid in ids:
        PROV["active"] = pid
        save_prov()


def upsert_prov(data: dict) -> dict:
    data = dict(data or {})
    pid = data.get("id") or "p" + format(int(time.time() * 1000), "x")
    item = {
        "id": pid,
        "name": (data.get("name") or "").strip() or "接口",
        "kind": "api" if data.get("kind") == "api" else "local",
        "baseUrl": (data.get("baseUrl") or "").strip(),
        "model": (data.get("model") or "").strip(),
        "apiKey": (data.get("apiKey") or "").strip(),
    }
    with _LOCK:
        old = next((p for p in PROV["list"] if p.get("id") == pid), None)
        if old is not None:
            old.update(item)
        else:
            PROV["list"].append(item)
        save_prov()
    return item


def del_prov(pid: str) -> bool:
    with _LOCK:
        if len(PROV["list"]) <= 1 or pid == "local":
            return False
        PROV["list"] = [p for p in PROV["list"] if p.get("id") != pid]
        if PROV.get("active") == pid:
            PROV["active"] = PROV["list"][0]["id"]
        save_prov()
    return True


def pub_prov(p: dict) -> dict:
    p = p or {}
    return {
        "id": p.get("id", ""),
        "name": p.get("name", ""),
        "kind": p.get("kind", "local"),
        "baseUrl": p.get("baseUrl", ""),
        "model": p.get("model", ""),
        "apiKey": p.get("apiKey", ""),
    }


def base_of(p: dict) -> str:
    p = p or {}
    if p.get("kind") == "local":
        return local_base() + "/v1"
    return norm_base(p.get("baseUrl") or "")


# ------------------------------------------------------------------ 角色 characters
def default_chars() -> dict:
    return {
        "active": "yiluo",
        "list": [
            {
                "id": "yiluo",
                "name": "sollus",
                "desc": "住在你电脑里的桌面伙伴：安静，有点小脾气，心里却向着你。说话短、口语，偶尔嘴硬，其实很在意你。",
                "greeting": "在呢。",
                "avatar": "media/yiluo-avatar.png",
                "bg": "",
            }
        ],
    }


def load_chars() -> dict:
    d = default_chars()
    j = _read_json(CHARS_FILE, None)
    if not isinstance(j, dict) or not isinstance(j.get("list"), list) or not j["list"]:
        return d
    items = [c for c in j["list"] if isinstance(c, dict) and c.get("id")]
    if not items:
        return d
    ids = {c.get("id") for c in items}
    active = j.get("active") if j.get("active") in ids else items[0]["id"]
    return {"active": active, "list": items}


CHARS = load_chars()


def save_chars():
    _write_json(CHARS_FILE, CHARS)


def active_char() -> dict:
    for c in CHARS["list"]:
        if c.get("id") == CHARS.get("active"):
            return c
    return CHARS["list"][0]


def get_char(cid: str) -> dict:
    for c in CHARS["list"]:
        if c.get("id") == cid:
            return c
    return active_char()


def set_active_char(cid: str):
    ids = {c.get("id") for c in CHARS["list"]}
    if cid in ids:
        CHARS["active"] = cid
        save_chars()


def upsert_char(data: dict) -> dict:
    data = dict(data or {})
    cid = data.get("id") or "c" + format(int(time.time() * 1000), "x")
    item = {
        "id": cid,
        "name": (data.get("name") or "").strip() or "未命名",
        "desc": (data.get("desc") or "").strip(),
        "greeting": (data.get("greeting") or "").strip(),
        "avatar": (data.get("avatar") or "").strip(),
        "bg": (data.get("bg") or "").strip(),
    }
    with _LOCK:
        old = next((c for c in CHARS["list"] if c.get("id") == cid), None)
        if old is not None:
            old.update(item)
        else:
            CHARS["list"].append(item)
            if not CHARS.get("active"):
                CHARS["active"] = cid
        save_chars()
    return item


def del_char(cid: str) -> bool:
    with _LOCK:
        if len(CHARS["list"]) <= 1:
            return False
        CHARS["list"] = [c for c in CHARS["list"] if c.get("id") != cid]
        if CHARS.get("active") == cid:
            CHARS["active"] = CHARS["list"][0]["id"]
        save_chars()
    return True


def pub_char(c: dict) -> dict:
    c = c or {}
    return {
        "id": c.get("id", ""),
        "name": c.get("name", ""),
        "desc": c.get("desc", ""),
        "greeting": c.get("greeting", ""),
        "avatar": c.get("avatar", ""),
        "bg": c.get("bg", ""),
    }


def char_avatar_path(card: dict):
    return media_path((card or {}).get("avatar"))


# ------------------------------------------------------------------ 媒体 media
def media_path(rel):
    """把存盘用的相对路径解析成本机路径（找不到返回 None）。"""
    rel = str(rel or "").strip()
    if not rel:
        return None
    p = Path(rel)
    if p.is_absolute():
        return p if p.exists() else None
    for base in (DATA_DIR, ROOT):
        cand = base / p
        if cand.exists():
            return cand
    return None


def save_media(data: bytes, ext: str) -> str:
    ext = ("." + str(ext).lower().lstrip(".")) if ext else ".png"
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    name = f"up-{time.time_ns()}{ext}"
    (MEDIA_DIR / name).write_bytes(data)
    return "media/" + name


def import_media(src) -> str:
    """把本地图片复制进 media/，返回可存盘的相对路径。"""
    src = Path(src)
    if not src.is_file():
        return ""
    try:
        if DATA_DIR.resolve() in src.resolve().parents:
            return str(src.resolve().relative_to(DATA_DIR.resolve())).replace("\\", "/")
    except Exception:
        pass
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower() or ".png"
    name = f"up-{time.time_ns()}{ext}"
    shutil.copyfile(src, MEDIA_DIR / name)
    return "media/" + name


# ------------------------------------------------------------------ 背景 bg
def load_bg() -> dict:
    j = _read_json(BG_FILE, {})
    return j if isinstance(j, dict) else {}


def save_bg(data: dict):
    _write_json(BG_FILE, data or {})


def set_bg_path(rel: str, kind: str = None):
    """设置全局背景（路径 + 类型），保留 bg.json 里的其他字段。"""
    data = load_bg()
    data["path"] = rel or ""
    if kind:
        data["kind"] = kind
    else:
        data.pop("kind", None)
    save_bg(data)


def clear_bg_path():
    """清除全局背景，保留 bg.json 里的其他字段。"""
    data = load_bg()
    data.pop("path", None)
    save_bg(data)


def _kind_of_path(p):
    ext = Path(p).suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in (".html", ".htm"):
        return "web"
    if ext == ".gif":
        return "gif"
    return "image"


def current_bg(card: dict):
    """返回背景信息 dict(path, kind)，供界面按类型渲染；没有则返回 None。"""
    card = card or {}
    data = load_bg()
    candidates = (
        (card.get("bg"), data.get("kind")),
        (data.get("path"), data.get("kind")),
    )
    for v, explicit_kind in candidates:
        p = media_path(v)
        if p:
            return {"path": p, "kind": explicit_kind or _kind_of_path(p)}
    return None


# ------------------------------------------------------------------ Wallpaper Engine 壁纸
STEAM_APPID = "431960"

_TYPE_NAMES = {
    "scene": "场景", "video": "视频", "web": "网页",
    "gif": "动图", "application": "程序", "paint": "绘画",
}


def _wallpaper_engine_root():
    """探测 Wallpaper Engine 安装根目录；找不到返回 None。"""
    import winreg
    candidates = []
    specs = [
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER,
         r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    try:
        for hive, sub in specs:
            try:
                with winreg.OpenKey(hive, sub) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            child = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, child) as sk:
                                try:
                                    name = str(winreg.QueryValueEx(sk, "DisplayName")[0])
                                except OSError:
                                    continue
                                low = name.lower()
                                if "wallpaper" not in low or "engine" not in low:
                                    continue
                                try:
                                    loc = winreg.QueryValueEx(sk, "InstallLocation")[0]
                                    if loc:
                                        candidates.append(str(loc))
                                except OSError:
                                    pass
                        except OSError:
                            continue
            except OSError:
                continue
    except Exception:
        pass
    for drive in ("C", "D", "E", "F", "G"):
        for rel in (
            f"{drive}:/Program Files (x86)/Steam/steamapps/common/wallpaper_engine",
            f"{drive}:/Program Files/Steam/steamapps/common/wallpaper_engine",
            f"{drive}:/Steam/steamapps/common/wallpaper_engine",
            f"{drive}:/SteamLibrary/steamapps/common/wallpaper_engine",
        ):
            candidates.append(rel)
    for c in candidates:
        try:
            p = Path(c)
            if p.is_dir():
                return p
        except Exception:
            continue
    return None


def wallpaper_library_dirs():
    """返回 (目录, 来源标签) 列表：官方壁纸库 + 用户自定义文件夹。"""
    dirs = []
    seen = set()

    def add(p, label):
        try:
            p = Path(p)
            key = str(p.resolve()).lower()
        except Exception:
            key = str(p).lower()
        if key in seen or not p.is_dir():
            return
        seen.add(key)
        dirs.append((p, label))

    root = _wallpaper_engine_root()
    if root:
        steamapps = root.parent.parent
        add(steamapps / "workshop" / "content" / STEAM_APPID, "创意工坊")
        add(root / "projects" / "myprojects", "我的壁纸")
        add(root / "projects" / "defaultprojects", "内置壁纸")
    for d in load_bg().get("wallpaper_dirs", []):
        add(d, "自定义")
    return dirs


def _append_wallpaper(rows, seen, title, wtype, label, preview, wid=None,
                      content=None, content_kind=None):
    try:
        key = str(preview.resolve()).lower()
    except Exception:
        key = str(preview).lower()
    if key in seen:
        return
    seen.add(key)
    rows.append({
        "id": wid or preview.stem,
        "title": title,
        "type": wtype,
        "type_name": _TYPE_NAMES.get(wtype.lower(), wtype or "图片"),
        "source": label,
        "preview": preview,
        "content": content or preview,
        "content_kind": content_kind or "image",
    })


def _resolve_content(child, meta, preview):
    """根据 project.json 的 type/file 解析壁纸真实内容与展示类型。

    返回 (content_path, kind)：
      kind ∈ {image, gif, video, web}
      scene.pkg / application 等专有格式无法渲染，退回预览图（gif 预览则动画）。
    """
    wtype = str(meta.get("type") or "").lower()
    file_name = str(meta.get("file") or "").strip()
    preview_suffix = preview.suffix.lower() if preview else ""

    # 视频壁纸：file 指向 mp4 等
    if wtype == "video" and file_name:
        media = child / file_name
        if media.is_file() and media.suffix.lower() in VIDEO_EXT:
            return media, "video"
    # 网页壁纸：file 指向 index.html
    if wtype == "web" and file_name:
        html = child / file_name
        if html.is_file() and html.suffix.lower() in (".html", ".htm"):
            return html, "web"
    # 图片/动图：优先预览图本身（gif 预览用动画）
    if preview_suffix == ".gif":
        return preview, "gif"
    return preview, "image"


def scan_wallpapers():
    """扫描壁纸库，返回可用作背景的壁纸列表。

    每项字典: id / title / type / type_name / source / preview(Path)
    """
    rows = []
    seen = set()
    for d, label in wallpaper_library_dirs():
        try:
            entries = list(d.iterdir())
        except Exception:
            continue
        if label == "自定义":
            for f in entries:
                if f.is_file() and f.suffix.lower() in IMG_EXT:
                    kind = "gif" if f.suffix.lower() == ".gif" else "image"
                    _append_wallpaper(rows, seen, f.stem, "", label, f,
                                      content=f, content_kind=kind)
        for child in entries:
            if not child.is_dir():
                continue
            title, wtype, preview_name = child.name, "", ""
            meta = {}
            meta_file = child / "project.json"
            if meta_file.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8-sig", errors="ignore"))
                    if isinstance(meta, dict):
                        title = str(meta.get("title") or child.name)
                        wtype = str(meta.get("type") or "")
                        preview_name = str(meta.get("preview") or "")
                except Exception:
                    meta = {}
            cands = []
            if preview_name:
                cands.append(child / preview_name)
            for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"):
                cands.append(child / ("preview" + ext))
            preview = None
            for c in cands:
                if c.is_file() and c.suffix.lower() in IMG_EXT:
                    preview = c
                    break
            if preview is None:
                continue
            content, content_kind = _resolve_content(child, meta, preview)
            _append_wallpaper(rows, seen, title, wtype, label, preview, child.name,
                              content=content, content_kind=content_kind)
    rows.sort(key=lambda r: (r["source"], r["title"].lower()))
    return rows


def add_wallpaper_dir(path):
    """添加一个自定义壁纸文件夹，返回是否成功。"""
    p = Path(path)
    if not p.is_dir():
        return False
    data = load_bg()
    dirs = data.get("wallpaper_dirs", [])
    if not isinstance(dirs, list):
        dirs = []
    for d in dirs:
        try:
            if Path(d).resolve() == p.resolve():
                return False
        except Exception:
            if str(d) == str(p):
                return False
    dirs.append(str(p))
    data["wallpaper_dirs"] = dirs
    save_bg(data)
    return True


def remove_wallpaper_dir(path):
    """移除一个自定义壁纸文件夹。"""
    data = load_bg()
    dirs = data.get("wallpaper_dirs", [])
    if not isinstance(dirs, list):
        return False
    kept = [d for d in dirs if str(d) != str(path)]
    if len(kept) == len(dirs):
        return False
    data["wallpaper_dirs"] = kept
    save_bg(data)
    return True


# ------------------------------------------------------------------ 会话 chats
def load_chats() -> dict:
    j = _read_json(CHATS_FILE, None)
    if not isinstance(j, dict) or not isinstance(j.get("list"), list):
        return {"active": "", "list": []}
    items = [c for c in j["list"] if isinstance(c, dict) and c.get("id")]
    return {"active": j.get("active", ""), "list": items}


CHATS = load_chats()


def save_chats():
    _write_json(CHATS_FILE, CHATS)


def brief_chats() -> list:
    out = []
    for c in sorted(CHATS["list"], key=lambda x: x.get("updated", 0), reverse=True):
        out.append(
            {
                "id": c.get("id"),
                "title": c.get("title") or "新的对话",
                "char": c.get("char") or "",
                "updated": c.get("updated", 0),
            }
        )
    return out


def get_chat(cid: str):
    for c in CHATS["list"]:
        if c.get("id") == cid:
            return c
    return None


def _resolve_char(card):
    if isinstance(card, dict):
        cid = card.get("id") or ""
        return get_char(cid)
    return get_char(str(card or ""))


def new_chat(card) -> dict:
    c = _resolve_char(card)
    cid = "t" + format(int(time.time() * 1000), "x")
    chat = {
        "id": cid,
        "title": "",
        "char": c.get("id", ""),
        "updated": time.time(),
        "messages": [],
    }
    with _LOCK:
        CHATS["list"].append(chat)
        CHATS["active"] = cid
        save_chats()
    return chat


def touch_chat(cid: str, messages: list):
    c = get_chat(cid)
    if not c:
        return
    with _LOCK:
        c["messages"] = [plain_message(m) for m in (messages or [])]
        c["updated"] = time.time()
        if not (c.get("title") or "").strip():
            for m in c["messages"]:
                if m.get("role") == "user" and (m.get("content") or "").strip():
                    c["title"] = re.sub(r"\s+", " ", m["content"].strip())[:20]
                    break
        save_chats()


def del_chat(cid: str) -> bool:
    with _LOCK:
        before = len(CHATS["list"])
        CHATS["list"] = [c for c in CHATS["list"] if c.get("id") != cid]
        if len(CHATS["list"]) == before:
            return False
        if CHATS.get("active") == cid:
            CHATS["active"] = CHATS["list"][0]["id"] if CHATS["list"] else ""
        save_chats()
    return True


def rename_chat(cid: str, title: str):
    c = get_chat(cid)
    if not c:
        return
    with _LOCK:
        c["title"] = (title or "").strip()[:40] or "新的对话"
        save_chats()


def set_chat_char(cid: str, char_id: str):
    c = get_chat(cid)
    if not c:
        return
    with _LOCK:
        c["char"] = char_id
        save_chats()


def char_for_chat(chat: dict) -> dict:
    chat = chat or {}
    if chat.get("char"):
        return get_char(chat["char"])
    return active_char()


def plain_message(m):
    m = m or {}
    out = {"role": "assistant" if m.get("role") == "assistant" else "user",
           "content": str(m.get("content") or "")}
    tools = m.get("tools")
    if tools:
        out["tools"] = tools
    return out


# ------------------------------------------------------------------ 记忆 memory
def memory_list() -> list:
    j = _read_json(MEMO_FILE, [])
    if not isinstance(j, list):
        return []
    return [str(x) for x in j if str(x).strip()]


def save_memory(items: list):
    _write_json(MEMO_FILE, [str(x) for x in (items or [])][:50])


def memory_add(fact: str) -> bool:
    fact = re.sub(r"\s+", " ", str(fact or "").strip())
    if not fact:
        return False
    with _LOCK:
        items = memory_list()
        if any(fact == x or fact in x for x in items):
            return False
        items.append(fact[:120])
        save_memory(items)
    return True


def memory_del(item: str):
    with _LOCK:
        save_memory([x for x in memory_list() if x != item])


# ------------------------------------------------------------------ 系统提示
BASE_RULES = (
    "说话像真人：短句，一两句话就够，不用列表，也不用 markdown。",
    "你手上有工具：查网页、读文件、看系统、跑只读命令、记事。",
    "涉及事实、新闻、价格、天气、软件版本，或对方提到的具体文件、电脑情况时，"
    "先调用工具拿到真实信息再回答。",
    "问到现在几点、今天几号，一律用 now 工具，不要凭记忆猜日期。",
    "查不到就说查不到，不要编。工具结果只用来回答问题，不要原样念出来。",
    "始终站在对方这一边，语气自然，不要自称助手或 AI。",
)


def system_for(card: dict) -> str:
    card = card or {}
    name = card.get("name") or "sollus"
    desc = (card.get("desc") or "").strip()
    return f"你是「{name}」。" + (f"设定：{desc}" if desc else "") + "".join(BASE_RULES)


def _system_text(card: dict) -> str:
    text = system_for(card)
    mem = memory_list()
    if mem:
        text += "\n你记得这些事：" + "；".join(mem)
    return text


def build_messages(history: list, card: dict) -> list:
    out = [{"role": "system", "content": _system_text(card)}]
    for m in (history or [])[-16:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        out.append({"role": role, "content": str(m.get("content") or "")[:6000]})
    return out


# ------------------------------------------------------------------ 工具 tools
def _tool_now():
    d = datetime.now()
    return d.strftime("%Y-%m-%d %H:%M:%S") + " 星期" + "一二三四五六日"[d.weekday()]


def _tool_sys_info():
    lines = [
        f"系统：{platform.platform()}",
        f"Python：{sys.version.split()[0]}",
        f"CPU：{os.cpu_count()} 核",
    ]
    try:
        total, _used, free = shutil.disk_usage("C:\\")
        lines.append(f"磁盘 C：共 {total // 2**30} GB，可用 {free // 2**30} GB")
    except Exception:
        pass
    try:
        import psutil  # 可选依赖
        vm = psutil.virtual_memory()
        lines.append(f"内存：{vm.percent}% 已用（共 {vm.total // 2**30} GB）")
    except Exception:
        pass
    return "\n".join(lines)


def _tool_list_dir(path=""):
    p = Path(str(path or "")).expanduser()
    if str(p) in ("", "."):
        p = ROOT
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        return f"目录不存在：{p}"
    if not p.is_dir():
        return f"不是目录：{p}"
    rows = []
    try:
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except Exception as exc:
        return f"读取失败：{exc}"
    for item in items[:80]:
        rows.append(("[目录] " if item.is_dir() else "       ") + item.name)
    return "\n".join(rows) or "（空目录）"


def _tool_read_file(path=""):
    p = Path(str(path or "")).expanduser()
    if not str(p) or not p.is_absolute():
        p = ROOT / p
    if not p.is_file():
        return f"文件不存在：{p}"
    data = p.read_bytes()[:60000]
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc)[:8000]
        except Exception:
            continue
    return data.decode("utf-8", "ignore")[:8000]


_CMD_WHITELIST = r"^(tasklist|dir|where|whoami|hostname|systeminfo|ver|ipconfig|ping|nslookup|netstat|echo|type|ver)\b"
_CMD_WHITELIST += r"|^(python|py)\b.*(--version|-V)\b"


def _tool_run_cmd(cmd=""):
    cmd = str(cmd or "").strip()
    if not re.match(_CMD_WHITELIST, cmd, re.I):
        return "命令不在只读白名单里（只允许 tasklist/dir/where/whoami/hostname/systeminfo/ipconfig/ping/nslookup/netstat/echo/type 等）。"
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, timeout=12, cwd=str(ROOT))
        text = (r.stdout + r.stderr).decode("utf-8", "ignore").strip()
        return (text or "（无输出）")[:6000]
    except subprocess.TimeoutExpired:
        return "命令执行超时（12 秒）。"
    except Exception as exc:
        return f"命令执行失败：{exc}"


_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _tool_web_search(query=""):
    query = str(query or "").strip()
    if not query:
        return "缺少搜索关键词。"
    try:
        r = requests.get(
            "https://www.bing.com/search",
            params={"q": query},
            headers=_HEADERS,
            timeout=15,
        )
        r.raise_for_status()
    except Exception as exc:
        return f"搜索失败：{exc}"
    from urllib.parse import urlparse

    html = r.text
    items = re.findall(r'<li class="b_algo".*?</li>', html, re.S)
    rows = []
    for it in items[:5]:
        m = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', it, re.S)
        if not m:
            continue
        url = m.group(1)
        title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        snip = re.search(r'<p[^>]*>(.*?)</p>', it, re.S)
        desc = re.sub(r"<[^>]+>", "", snip.group(1)).strip() if snip else ""
        rows.append(f"- {title}\n  {url}\n  {desc[:200]}")
    if not rows:
        return f"没有搜到「{query}」的结果。"
    return "\n".join(rows)


def _tool_web_fetch(url=""):
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return "必须给完整的 http/https 地址。"
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        if parsed.hostname in ("localhost", "127.0.0.1", "::1"):
            return "本地回环地址不允许抓取。"
        r = requests.get(url, headers=_HEADERS, timeout=15)
        r.raise_for_status()
    except Exception as exc:
        return f"抓取失败：{exc}"
    text = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", r.text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:6000] or "（页面没有可读文本）"


def _tool_remember(fact=""):
    return "记住了。" if memory_add(fact) else "这条已经记过或内容为空。"


def exec_tool(name: str, args: dict) -> str:
    args = args if isinstance(args, dict) else {}
    try:
        if name == "now":
            return _tool_now()
        if name == "sys_info":
            return _tool_sys_info()
        if name == "list_dir":
            return _tool_list_dir(args.get("path", ""))
        if name == "read_file":
            return _tool_read_file(args.get("path", ""))
        if name == "run_cmd":
            return _tool_run_cmd(args.get("cmd", ""))
        if name == "web_search":
            return _tool_web_search(args.get("query", ""))
        if name == "web_fetch":
            return _tool_web_fetch(args.get("url", ""))
        if name == "remember":
            return _tool_remember(args.get("fact", ""))
    except Exception as exc:
        return f"工具 {name} 执行失败：{exc}"
    return f"未知工具：{name}"


def _schema(name: str, desc: str, props: dict | None = None, required: list | None = None) -> dict:
    params = {"type": "object", "properties": props or {}}
    if required:
        params["required"] = required
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": params}}


TOOLS = [
    _schema("now", "获取当前日期、时间、星期。"),
    _schema("sys_info", "查看系统、Python、CPU、磁盘、内存等本机信息。"),
    _schema("list_dir", "列出目录内容。", {"path": {"type": "string", "description": "目录路径，默认当前项目目录"}}),
    _schema("read_file", "读取文本文件内容（最多 8000 字）。", {"path": {"type": "string", "description": "文件路径"}}, ["path"]),
    _schema("run_cmd", "运行一条只读命令（tasklist/dir/where/whoami/hostname/systeminfo/ipconfig/ping/nslookup/netstat/echo/type 等）。", {"cmd": {"type": "string", "description": "要执行的命令"}}, ["cmd"]),
    _schema("web_search", "用搜索引擎搜索最新信息。", {"query": {"type": "string", "description": "搜索关键词"}}, ["query"]),
    _schema("web_fetch", "抓取一个网页并转成纯文本。", {"url": {"type": "string", "description": "http/https 地址"}}, ["url"]),
    _schema("remember", "记住关于用户的一条长期信息。", {"fact": {"type": "string", "description": "要记住的内容"}}, ["fact"]),
]

TOOL_LABEL = {
    "now": "看了时间",
    "sys_info": "看了系统",
    "list_dir": "看了目录",
    "read_file": "读了文件",
    "run_cmd": "跑了命令",
    "web_search": "查了网页",
    "web_fetch": "读了网页",
    "remember": "记了下来",
}


# ------------------------------------------------------------------ 模型调用
def chat_req(p: dict, messages: list, stream: bool = False, tools=None,
             max_tokens: int = 400, timeout=(15, 600)):
    p = p or {}
    base = base_of(p)
    if not base:
        raise RuntimeError("这个接口还没填地址。")
    body = {
        "model": (p.get("model") or "auto").strip() or "auto",
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if stream:
        body["stream"] = True
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "none" if stream else "auto"
    if p.get("kind") == "local":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    headers = {"Content-Type": "application/json"}
    key = (p.get("apiKey") or "").strip()
    if key:
        headers["Authorization"] = "Bearer " + key
    return requests.post(base + "/chat/completions", json=body, headers=headers,
                         stream=bool(stream), timeout=timeout)


def chat_with(p: dict, messages: list, stream: bool = False, tools=None,
              max_tokens: int = 400, timeout=(15, 600)):
    r = chat_req(p, messages, stream=stream, tools=tools,
                 max_tokens=max_tokens, timeout=timeout)
    r.encoding = "utf-8"
    if r.status_code != 200:
        raise RuntimeError(f"接口返回 {r.status_code}：{r.text[:300]}")
    return r


def _iter_sse(r):
    for raw in r.iter_lines():
        if not raw:
            continue
        line = raw.decode("utf-8", "ignore") if isinstance(raw, (bytes, bytearray)) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            j = json.loads(data)
        except Exception:
            continue
        choices = j.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        content = delta.get("content")
        if content:
            yield content


def _parse_tool_calls(text: str):
    """解析两种工具标记：<tool_call>{json}</tool_call> 与 Qwen 的
    <tool_call><function=name><parameter=x>v</parameter></function></tool_call>
    （也兼容少了外层 <tool_call> 的情况）。"""
    text = str(text or "")
    calls = []
    for m in re.finditer(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", text, re.S):
        try:
            obj = json.loads(m.group(1))
        except Exception:
            continue
        name = obj.get("name")
        args = obj.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        if name:
            calls.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
    for m in re.finditer(r"<function=([A-Za-z_][A-Za-z0-9_]*)>\s*(.*?)\s*</function>", text, re.S):
        name = m.group(1)
        args = {}
        for pm in re.finditer(r"<parameter=([A-Za-z_][A-Za-z0-9_]*)>\s*(.*?)\s*</parameter>", m.group(2), re.S):
            args[pm.group(1)] = pm.group(2).strip()
        calls.append({"name": name, "arguments": args})
    return calls


def prepare(history: list, card: dict, on_tool=None):
    """带工具的前置轮（非流式），最多 2 轮；返回 (messages, 是否有工具线索)。"""
    p = active_prov()
    msgs = build_messages(history, card)
    saw = False
    for _ in range(2):
        try:
            r = chat_with(p, msgs, stream=False, tools=TOOLS, max_tokens=120)
            msg = (r.json().get("choices") or [{}])[0].get("message") or {}
        except Exception:
            return msgs, True
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            calls.append({"name": fn.get("name"), "arguments": args if isinstance(args, dict) else {}})
        if not calls:
            calls = _parse_tool_calls(msg.get("content") or "")
        if not calls:
            return msgs, saw
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": f"call_{i}", "type": "function",
             "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
            for i, c in enumerate(calls)
        ]})
        for i, c in enumerate(calls):
            result = exec_tool(c["name"], c["arguments"])
            msgs.append({"role": "tool", "tool_call_id": f"call_{i}", "content": result})
            label = TOOL_LABEL.get(c["name"], c["name"])
            if on_tool:
                try:
                    on_tool(label, str(c["arguments"]))
                except Exception:
                    pass
        saw = True
    return msgs, saw


def stream(messages: list):
    """流式读取正文；跨块的工具标记与思考块会被截掉；空输出时给出兜底句。"""
    p = active_prov()
    r = chat_with(p, messages, stream=True, tools=TOOLS, max_tokens=400)
    acc = []
    pending = ""
    stopped = False
    started = False
    markers = ("<tool_call>", "<function=")
    for piece in _iter_sse(r):
        if stopped:
            continue
        data = pending + piece
        pending = ""
        if not started:
            s = data.lstrip()
            if s.startswith("<think"):
                if "</think>" in s:
                    data = s.split("</think>", 1)[1]
                    started = True
                else:
                    continue
            else:
                started = True
                data = s
        cut = data
        for mk in markers:
            i = data.find(mk)
            if i != -1:
                cut = data[:i]
                stopped = True
                break
        data = cut
        keep = 0
        if not stopped:
            for mk in markers:
                for k in range(len(mk) - 1, 0, -1):
                    if data.endswith(mk[:k]):
                        keep = max(keep, k)
        if keep:
            pending = data[-keep:]
            data = data[:-keep]
        if not data:
            continue
        acc.append(data)
        yield data
    if pending and not stopped:
        acc.append(pending)
        yield pending
    if not "".join(acc).strip():
        yield ("（本地引擎的思考模式没有关掉，这次没出内容。试着重发一次；"
               "还不行就把接口换成 API，或者把 max_tokens 调大。）")


def reply(history: list, card: dict, on_tool=None) -> str:
    """非流式跑完一轮，返回助手最终文本（工具胶囊通过 on_tool 回调）。"""
    msgs, _saw = prepare(history, card, on_tool=on_tool)
    out = []
    for piece in stream(msgs):
        out.append(piece)
    return "".join(out).strip()


def test_provider(pid: str):
    """连通性 + 模型名测试，返回 (ok, 说明)。"""
    p = next((x for x in PROV["list"] if x.get("id") == pid), None)
    if not p:
        return False, "找不到这个接口。"
    try:
        r = chat_with(p, [{"role": "user", "content": "只回一个字：好"}], stream=False, max_tokens=12, timeout=(5, 60))
        txt = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return (bool(txt.strip()), f"可用 · 模型：{p.get('model') or 'auto'} · 回复：{txt.strip()[:20] or '（空）'}")
    except Exception as exc:
        return False, f"失败：{exc}"
