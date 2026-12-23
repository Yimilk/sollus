# -*- coding: utf-8 -*-
"""pet_scene —— 场景感知 / 全局热键 / 剪贴板监听。"""
import ctypes
import os
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer, Signal, QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

IS_WIN = os.name == "nt"

if IS_WIN:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                    ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _SHELL_CLASSES = {
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow", "Windows.UI.Core.CoreWindow",
        "ApplicationFrameWindow", "TaskListThumbnailWnd",
    }

    def _proc_name(hwnd):
        try:
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = kernel32.OpenProcess(0x1000, False, int(pid.value))
            if not h:
                return pid.value, ""
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    return pid.value, os.path.basename(buf.value)
            finally:
                kernel32.CloseHandle(h)
            return pid.value, ""
        except Exception:
            return 0, ""

    def _clock_class(hwnd):
        try:
            buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, buf, 128)
            return buf.value
        except Exception:
            return ""

    def _window_title(hwnd):
        try:
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            return buf.value
        except Exception:
            return ""

    def _foreground_info():
        try:
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return {"hwnd": 0, "fullscreen": False, "cls": "", "proc": "",
                        "title": "", "pid": 0}
            cls = _clock_class(hwnd)
            pid, proc = _proc_name(hwnd)
            title = _window_title(hwnd)
            r = RECT()
            full = False
            if cls and cls not in _SHELL_CLASSES and not cls.startswith("Qt"):
                if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                    mon = user32.MonitorFromWindow(hwnd, 2)
                    mi = MONITORINFO()
                    mi.cbSize = ctypes.sizeof(MONITORINFO)
                    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                        m = mi.rcMonitor
                        w, h = r.right - r.left, r.bottom - r.top
                        mw, mh = m.right - m.left, m.bottom - m.top
                        if (w >= mw - 4 and h >= mh - 4
                                and r.left <= m.left + 4 and r.top <= m.top + 4):
                            full = True
            return {"hwnd": int(hwnd), "fullscreen": full, "cls": cls,
                    "proc": proc, "title": title, "pid": pid}
        except Exception:
            return {"hwnd": 0, "fullscreen": False, "cls": "", "proc": "",
                    "title": "", "pid": 0}

    def idle_seconds():
        try:
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if not user32.GetLastInputInfo(ctypes.byref(lii)):
                return 0.0
            elapsed = int(kernel32.GetTickCount()) - int(lii.dwTime)
            return max(0.0, elapsed / 1000.0)
        except Exception:
            return 0.0


class SceneWatcher(QObject):
    """前台窗口 / 全屏 / 空闲 监测，按固定间隔跑。"""

    changed = Signal(dict)

    def __init__(self, ignore_pids=(), interval=2.0, parent=None):
        super().__init__(parent)
        self.ignore_pids = set(int(p) for p in ignore_pids if p)
        self.info = {"fullscreen": False, "proc": "", "title": "", "cls": "",
                     "idle": 0.0, "pid": 0}
        self._sig = None
        self._timer = QTimer(self)
        self._timer.setInterval(int(interval * 1000))
        self._timer.timeout.connect(self.poll)

    def start(self):
        if IS_WIN:
            self._timer.start()
            self.poll()

    def stop(self):
        self._timer.stop()

    def poll(self):
        info = _foreground_info()
        info["idle"] = idle_seconds()
        if info.get("pid") in self.ignore_pids:
            info["fullscreen"] = False
            info["proc"] = ""
            info["title"] = ""
            info["cls"] = ""
        sig = (info.get("fullscreen"), info.get("proc"), info.get("cls"))
        self.info = info
        if sig != self._sig:
            self._sig = sig
            self.changed.emit(dict(info))

    def current(self):
        return dict(self.info)


def dnd_auto_for(info, apps_csv=""):
    """全屏应用或命中的「勿扰应用」→ 自动勿扰。"""
    if not info:
        return False
    proc = (info.get("proc") or "").lower()
    if proc and apps_csv:
        names = [x.strip().lower() for x in str(apps_csv).split(",") if x.strip()]
        if any(n and n in proc for n in names):
            return True
    if info.get("fullscreen"):
        # 桌面 / 资源管理器 不算
        if proc in ("explorer.exe", "dwm.exe"):
            return False
        return True
    return False


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, eventType, message):
        try:
            if IS_WIN and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                try:
                    addr = int(message)
                except Exception:
                    addr = int(getattr(message, "__int__", lambda: 0)())
                if addr:
                    msg = wintypes.MSG.from_address(addr)
                    if msg.message == 0x0312:  # WM_HOTKEY
                        self.callback(int(msg.wParam))
        except Exception:
            pass
        return False, 0


class HotkeyManager(QObject):
    """全局热键（RegisterHotKey）。hotkeys: {id: (mods, vk, name)}。"""

    pressed = Signal(int)

    def __init__(self, hwnd, parent=None):
        super().__init__(parent)
        self.hwnd = int(hwnd) if hwnd else 0
        self._registered = []
        self._filter = None
        self._names = {}
        self._app = QApplication.instance()

    def register(self, hid, mods, vk, name=""):
        if not IS_WIN or not self.hwnd:
            return False
        ok = False
        try:
            ok = bool(user32.RegisterHotKey(self.hwnd, int(hid), int(mods) | 0x4000, int(vk)))
        except Exception:
            ok = False
        if ok:
            self._registered.append(int(hid))
            self._names[int(hid)] = name
        return ok

    def start(self):
        if not IS_WIN or self._filter is not None:
            return
        self._filter = _HotkeyFilter(self._on_hotkey)
        if self._app is not None:
            self._app.installNativeEventFilter(self._filter)

    def _on_hotkey(self, hid):
        self.pressed.emit(int(hid))

    def stop(self):
        for hid in list(self._registered):
            try:
                user32.UnregisterHotKey(self.hwnd, int(hid))
            except Exception:
                pass
        self._registered = []
        if self._app is not None and self._filter is not None:
            try:
                self._app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
        self._filter = None

    def names(self):
        return dict(self._names)


class ClipboardWatcher(QObject):
    """剪贴板监听：有新文本就发信号（去抖 250ms）。"""

    text_copied = Signal(str)

    def __init__(self, min_len=8, max_len=4000, parent=None):
        super().__init__(parent)
        self.min_len = min_len
        self.max_len = max_len
        self.last = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._check)
        self._cb = QApplication.clipboard()
        if self._cb is not None:
            self._cb.dataChanged.connect(self._on_change)

    def _on_change(self):
        self._timer.start()

    def _check(self):
        try:
            t = (self._cb.text() or "").strip() if self._cb is not None else ""
        except Exception:
            t = ""
        if not t or t == self.last:
            return
        self.last = t
        if self.min_len <= len(t) <= self.max_len:
            self.text_copied.emit(t)

    def stop(self):
        try:
            if self._cb is not None:
                self._cb.dataChanged.disconnect(self._on_change)
        except Exception:
            pass
