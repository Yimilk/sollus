# -*- coding: utf-8 -*-
"""设计令牌 + QSS 生成（文档 9.4）。三个面板共用，不引入 WebView。

风格（config: ui_style）
- white_gothic  白哥特：象牙白 / 旧金 / 细线描边 / 衬线标题（默认）
- dark          深夜
- light         浅色
"""
from __future__ import annotations

import json
from pathlib import Path

DARK = {
    "bg": "#0B0F14", "panel": "#11161D", "panel_alpha": "rgba(17,22,29,0.92)",
    "border": "#1E2833", "text": "#E8EDF2", "text_dim": "#8A97A6",
    "gold": "#E6B450", "gold_dim": "#9C7A38",
    "ok": "#3FB68B", "warn": "#E0A030", "danger": "#E5534B", "info": "#4C9AFF",
    "radius": 12, "gap": 8, "control_h": 30, "row_h": 40,
    "font_ui": "'Microsoft YaHei','PingFang SC',sans-serif",
    "font_serif": "'Microsoft YaHei','PingFang SC',sans-serif",
    "font_mono": "'Cascadia Code','Consolas',monospace",
}
LIGHT = {
    "bg": "#F5EFE4", "panel": "#FFFFFF", "panel_alpha": "rgba(255,255,255,0.94)",
    "border": "#E5DCCB", "text": "#2B2620", "text_dim": "#7A6F60",
    "gold": "#B5862E", "gold_dim": "#8A681F",
    "ok": "#2F8F6B", "warn": "#B47A18", "danger": "#C13B34", "info": "#2E77C9",
    "radius": 12, "gap": 8, "control_h": 30, "row_h": 40,
    "font_ui": "'Microsoft YaHei','PingFang SC',sans-serif",
    "font_serif": "'Microsoft YaHei','PingFang SC',sans-serif",
    "font_mono": "'Cascadia Code','Consolas',monospace",
}
# 白哥特：象牙纸面 + 旧金细线 + 衬线标题 + 轻微双线装饰
WHITE_GOTHIC = {
    "bg": "#F1ECE2", "panel": "#FFFDF9", "panel_alpha": "rgba(255,253,249,0.97)",
    "border": "#CDBFA6", "text": "#2B2420", "text_dim": "#7C6F5C",
    "gold": "#94743A", "gold_dim": "#6E5524",
    "ok": "#4E7F63", "warn": "#A9782E", "danger": "#A63A32", "info": "#3F6E8E",
    "radius": 12, "gap": 8, "control_h": 30, "row_h": 40,
    "font_ui": "'Microsoft YaHei','PingFang SC','SimSun',sans-serif",
    "font_serif": "'Palatino Linotype','Book Antiqua','Georgia','STSong','SimSun',serif",
    "font_mono": "'Cascadia Code','Consolas',monospace",
    "card": "#FBF7EF", "header": "#F6F0E3", "line": "#E6DBC7",
}

THEMES = {"white_gothic": "白哥特（象牙白 · 旧金）", "dark": "深夜", "light": "浅色"}
_GOTHIC_ALIASES = {"white_gothic", "gothic", "gothic_white", "白哥特"}


def tokens(name: str = "dark") -> dict:
    n = str(name or "dark").strip().lower()
    if n in _GOTHIC_ALIASES:
        return dict(WHITE_GOTHIC)
    if n == "light":
        return dict(LIGHT)
    return dict(DARK)


def _config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "pet_config.json"


def active_theme() -> str:
    """读取 pet_config.json 的 ui_style，缺省用白哥特。读失败不抛错。"""
    try:
        cfg = json.loads(_config_path().read_text(encoding="utf-8"))
        name = str(cfg.get("ui_style") or "white_gothic").strip().lower()
        if name in _GOTHIC_ALIASES:
            return "white_gothic"
        if name in ("dark", "light"):
            return name
        return "white_gothic"
    except Exception:
        return "white_gothic"


def active_tokens() -> dict:
    return tokens(active_theme())


def active_qss() -> str:
    return qss(active_theme())


def _gothic_qss(t: dict) -> str:
    return f"""
    QWidget#root {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,
        stop:0 #F7F3EA, stop:1 #EFE8DA); color:{t['text']};
        font-family:{t['font_ui']}; font-size:12px; }}
    QDialog {{ background:{t['bg']}; color:{t['text']}; }}
    QFrame#shell {{ background:{t['panel']}; border:1px solid {t['border']};
        border-top:3px double {t['gold']}; border-bottom:1px solid {t['border']};
        border-radius:{t['radius']}px; }}
    QLabel {{ color:{t['text']}; background:transparent; }}
    QLabel#dim, QLabel#hint {{ color:{t['text_dim']}; font-size:11px; }}
    QLabel#title {{ color:{t['gold_dim']}; font-family:{t['font_serif']};
        font-size:16px; font-weight:bold; letter-spacing:2px; }}
    QLabel#ornament {{ color:{t['gold']}; font-family:{t['font_serif']};
        font-size:12px; letter-spacing:3px; }}
    QLabel#banner {{ background:{t['card']}; color:{t['text']};
        border:1px solid {t['border']}; border-left:3px solid {t['gold']};
        border-radius:6px; padding:7px 10px; font-size:11.5px; }}
    QFrame#kpi {{ background:{t['card']}; border:1px solid {t['border']};
        border-top:2px solid {t['gold']}; border-radius:10px; }}
    QLabel#kpiNum {{ color:{t['gold_dim']}; font-family:{t['font_serif']};
        font-size:23px; font-weight:bold; }}
    QLabel#kpiCap {{ color:{t['text_dim']}; font-size:11px; }}
    QFrame#ornline {{ background:{t['border']}; max-height:1px; min-height:1px; }}
    QLineEdit {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:5px 9px; height:{t['control_h'] - 10}px;
        selection-background-color:{t['gold_dim']}; selection-color:#FFFDF9; }}
    QLineEdit:focus {{ border:1px solid {t['gold']}; }}
    QPushButton {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:5px 12px; min-height:{t['control_h'] - 10}px; }}
    QPushButton:hover {{ border-color:{t['gold']}; color:{t['gold_dim']}; }}
    QPushButton:pressed {{ background:{t['card']}; }}
    QPushButton#primary {{ background:{t['gold']}; color:#FFFDF9;
        border:1px solid {t['gold']}; font-weight:bold; }}
    QPushButton#primary:hover {{ background:{t['gold_dim']}; }}
    QPushButton#danger {{ color:{t['danger']}; border-color:{t['danger']}; }}
    QPushButton:disabled {{ color:{t['text_dim']}; border-color:{t['border']}; }}
    QListWidget#nav {{ background:{t['card']}; border:1px solid {t['border']};
        border-radius:8px; padding:4px; outline:none; }}
    QListWidget#nav::item {{ height:34px; padding-left:10px; border-radius:5px; }}
    QListWidget#nav::item:selected {{ background:#F1E7D4; color:{t['gold_dim']};
        border-left:3px solid {t['gold']}; }}
    QTableWidget {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:8px;
        gridline-color:{t['line']}; font-family:{t['font_ui']}; font-size:12px;
        alternate-background-color:{t['card']};
        selection-background-color:#EFE3C9; selection-color:{t['text']}; }}
    QTableWidget::item {{ padding:4px 6px; }}
    QHeaderView::section {{ background:{t['header']}; color:{t['gold_dim']};
        border:0; border-bottom:1px solid {t['border']}; padding:6px;
        font-family:{t['font_serif']}; font-size:11.5px; letter-spacing:1px; }}
    QTextEdit, QPlainTextEdit {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:8px; padding:8px;
        font-family:{t['font_ui']}; font-size:12px; }}
    QComboBox {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:4px 8px; min-height:{t['control_h'] - 8}px; }}
    QComboBox::drop-down {{ border:0; width:18px; }}
    QComboBox QAbstractItemView {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; selection-background-color:#EFE3C9; }}
    QLabel#drop {{ background:{t['panel']}; color:{t['text_dim']};
        border:1px dashed {t['border']}; border-radius:8px; }}
    QProgressBar {{ background:{t['card']}; border:1px solid {t['border']};
        border-radius:5px; height:8px; text-align:center; }}
    QProgressBar::chunk {{ background:{t['gold']}; border-radius:5px; }}
    QToolTip {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['gold']}; padding:4px; }}
    QScrollBar:vertical {{ background:transparent; width:9px; }}
    QScrollBar::handle:vertical {{ background:{t['border']}; border-radius:4px; }}
    QScrollBar::handle:vertical:hover {{ background:{t['gold_dim']}; }}
    QSplitter::handle {{ background:{t['line']}; }}
    QMessageBox {{ background:{t['panel']}; color:{t['text']}; }}
    QCheckBox {{ color:{t['text']}; }}
    """


def qss(name: str = "dark") -> str:
    t = tokens(name)
    n = str(name or "dark").strip().lower()
    if n in _GOTHIC_ALIASES:
        return _gothic_qss(t)
    return f"""
    QWidget#root {{ background:{t['bg']}; color:{t['text']};
        font-family:{t['font_ui']}; font-size:12px; }}
    QFrame#shell {{ background:{t['panel_alpha']}; border:1px solid {t['border']};
        border-radius:{t['radius']}px; }}
    QLabel {{ color:{t['text']}; background:transparent; }}
    QLabel#dim, QLabel#hint {{ color:{t['text_dim']}; font-size:11px; }}
    QLabel#title {{ color:{t['gold']}; font-size:15px; font-weight:bold; }}
    QLabel#ornament {{ color:{t['gold_dim']}; font-size:12px; letter-spacing:2px; }}
    QLabel#banner {{ background:{t['panel']}; color:{t['text_dim']};
        border:1px solid {t['border']}; border-left:3px solid {t['gold']};
        border-radius:6px; padding:7px 10px; font-size:11.5px; }}
    QFrame#kpi {{ background:{t['panel']}; border:1px solid {t['border']};
        border-radius:10px; }}
    QLabel#kpiNum {{ color:{t['gold']}; font-size:23px; font-weight:bold; }}
    QLabel#kpiCap {{ color:{t['text_dim']}; font-size:11px; }}
    QFrame#ornline {{ background:{t['border']}; max-height:1px; min-height:1px; }}
    QLineEdit {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:5px 9px; height:{t['control_h'] - 10}px;
        selection-background-color:{t['gold_dim']}; }}
    QLineEdit:focus {{ border:1px solid {t['gold']}; }}
    QPushButton {{ background:transparent; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:5px 12px; min-height:{t['control_h'] - 10}px; }}
    QPushButton:hover {{ border-color:{t['gold']}; color:{t['gold']}; }}
    QPushButton:pressed {{ background:{t['panel']}; }}
    QPushButton#primary {{ background:{t['gold']}; color:{t['bg']};
        border:1px solid {t['gold']}; font-weight:bold; }}
    QPushButton#primary:hover {{ background:{t['text']}; }}
    QPushButton#danger {{ color:{t['danger']}; border-color:{t['danger']}; }}
    QListWidget#nav {{ background:{t['panel']}; border:1px solid {t['border']};
        border-radius:8px; padding:4px; outline:none; }}
    QListWidget#nav::item {{ height:34px; padding-left:12px; border-radius:6px; }}
    QListWidget#nav::item:selected {{ background:{t['panel']};
        color:{t['gold']}; border-left:3px solid {t['gold']}; }}
    QTableWidget {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:8px;
        gridline-color:{t['border']}; font-family:{t['font_mono']}; font-size:12px;
        selection-background-color:{t['gold_dim']}; }}
    QTableWidget::item {{ padding:4px 6px; }}
    QHeaderView::section {{ background:{t['panel']}; color:{t['text_dim']};
        border:0; border-bottom:1px solid {t['border']}; padding:6px; }}
    QTextEdit, QPlainTextEdit {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:8px; padding:8px;
        font-family:{t['font_mono']}; font-size:12px; }}
    QComboBox {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; border-radius:6px;
        padding:4px 8px; min-height:{t['control_h'] - 8}px; }}
    QComboBox::drop-down {{ border:0; width:18px; }}
    QComboBox QAbstractItemView {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['border']}; selection-background-color:{t['gold_dim']}; }}
    QLabel#drop {{ background:{t['panel']}; color:{t['text_dim']};
        border:1px dashed {t['border']}; border-radius:8px; }}
    QProgressBar {{ background:{t['panel']}; border:1px solid {t['border']};
        border-radius:5px; height:8px; text-align:center; }}
    QProgressBar::chunk {{ background:{t['gold']}; border-radius:5px; }}
    QToolTip {{ background:{t['panel']}; color:{t['text']};
        border:1px solid {t['gold']}; padding:4px; }}
    QScrollBar:vertical {{ background:transparent; width:9px; }}
    QScrollBar::handle:vertical {{ background:{t['border']}; border-radius:4px; }}
    QSplitter::handle {{ background:{t['border']}; }}
    """
