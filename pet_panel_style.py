# -*- coding: utf-8 -*-
"""pet_panel_style —— 长期记忆 / 待办与提醒 / 知识库等小窗口共用的柔和视觉。

白色为主，带一点白玫瑰的暖粉灰点缀：圆角、细边、渐变按钮、柔和悬停。
只依赖 PySide6，不引入额外资源。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt

_UI_DIR = Path(__file__).resolve().parent / "assets" / "ui"


def _asset_url(name: str) -> str:
    return (_UI_DIR / name).as_posix()

PANEL_QSS = """
QDialog, QWidget#petPanel {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #FEFCFA, stop:0.55 #FAF6F2, stop:1 #F4EEE8);
    color: #3E3631;
    font-family: 'Microsoft YaHei UI', 'Microsoft YaHei', 'PingFang SC', sans-serif;
    font-size: 12.5px;
}
QLabel { color: #4A403A; background: transparent; font-size: 12.5px; }
QLabel#title { color: #7B5449; font-family: 'Georgia', 'STSong', 'SimSun', serif;
    font-size: 18px; font-weight: bold; }
QLabel#dim { color: #9B8E85; font-size: 11px; }
QLabel#hint { color: #9B8E85; font-size: 11.5px; }

QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {
    background: #FFFFFF; color: #3E3631;
    border: 1px solid #E8DED6; border-radius: 10px;
    padding: 6px 12px; min-height: 20px;
    selection-background-color: #E9CFC6; selection-color: #3B2C27;
}
QLineEdit:hover, QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover {
    border-color: #DDCCC3;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {
    border-color: #C99E92; background: #FFFEFD;
}
QComboBox { padding-right: 30px; }
QComboBox::drop-down { border: 0; width: 26px;
    subcontrol-origin: padding; subcontrol-position: center right; }
QComboBox::down-arrow { image: url("__ARROW_DOWN__"); width: 11px; height: 7px; }
QComboBox QAbstractItemView {
    background: #FFFFFF; color: #3E3631;
    border: 1px solid #E8DED6; border-radius: 10px; padding: 4px; outline: 0;
    selection-background-color: #F8EDE9; selection-color: #4B3630;
}
QDoubleSpinBox, QSpinBox { padding-right: 28px; }
QDoubleSpinBox::up-button, QSpinBox::up-button {
    border: 0; width: 20px; background: transparent;
    subcontrol-origin: border; subcontrol-position: top right; margin-top: 3px;
}
QDoubleSpinBox::down-button, QSpinBox::down-button {
    border: 0; width: 20px; background: transparent;
    subcontrol-origin: border; subcontrol-position: bottom right; margin-bottom: 3px;
}
QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {
    image: url("__ARROW_UP__"); width: 9px; height: 5px;
}
QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {
    image: url("__ARROW_DOWN__"); width: 9px; height: 5px;
}

QPlainTextEdit, QTextEdit {
    background: #FFFFFF; color: #3E3631;
    border: 1px solid #E8DED6; border-radius: 14px;
    padding: 12px 14px; font-size: 12.5px;
    selection-background-color: #E9CFC6; selection-color: #3B2C27;
}
QPlainTextEdit:hover, QTextEdit:hover { border-color: #DDCCC3; }
QPlainTextEdit:focus, QTextEdit:focus { border-color: #C99E92; }

QListWidget {
    background: #FFFFFF; color: #3E3631;
    border: 1px solid #ECE3DC; border-radius: 14px;
    padding: 7px; outline: 0; font-size: 12.5px;
}
QListWidget::item {
    color: #3E3631;
    padding: 7px 10px; border-radius: 9px;
    border: 1px solid transparent;
}
QListWidget::item:hover {
    background: #FBF5F2; border-color: #F1E5DF;
}
QListWidget::item:selected {
    background: #F7ECE8; border-color: #E7CEC6; color: #4B342F;
}
QListWidget::item:disabled { color: #B7ADA6; }
QListWidget::indicator {
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid #DCCFC7; background: #FFFFFF;
}
QListWidget::indicator:hover { border-color: #C99E92; }
QListWidget::indicator:checked { background: #C49587; border-color: #B98A7D;
    image: url("__CHECK__"); }

QPushButton {
    background: #FFFFFF; color: #4A3F39;
    border: 1px solid #E5DAD2; border-radius: 10px;
    padding: 6px 16px; min-height: 20px; font-size: 12.5px;
}
QPushButton:hover { background: #FDF7F4; border-color: #DAB9AE; color: #8A5A4E; }
QPushButton:pressed { background: #F5EAE5; }
QPushButton:disabled { color: #BEB4AD; border-color: #EFE8E2; background: #FCFAF8; }
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #C99E91, stop:1 #B9897B);
    color: #FFFFFF; border: 1px solid #B08275; font-weight: bold;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #BF9184, stop:1 #AC7C6F);
    border-color: #A57568; color: #FFFFFF;
}
QPushButton#primary:pressed { background: #A9786B; }
QPushButton#danger { color: #B2554D; border-color: #EAC9C4; background: #FFF9F8; }
QPushButton#danger:hover { background: #FDF0EE; border-color: #DDA49C; color: #9E423A; }
QPushButton#ghost { background: transparent; border-color: transparent; color: #8A7D74; }
QPushButton#ghost:hover { background: #F8F1ED; color: #7B5449; }

QCheckBox { color: #6C5F57; spacing: 7px; font-size: 12px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid #DCCFC7; background: #FFFFFF;
}
QCheckBox::indicator:hover { border-color: #C99E92; }
QCheckBox::indicator:checked { background: #C49587; border-color: #B98A7D;
    image: url("__CHECK__"); }

QScrollBar:vertical { background: transparent; width: 10px; margin: 5px 2px; }
QScrollBar::handle:vertical {
    background: #E3D6CE; border-radius: 4px; min-height: 32px;
}
QScrollBar::handle:vertical:hover { background: #CFB6AC; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px 5px; }
QScrollBar::handle:horizontal {
    background: #E3D6CE; border-radius: 4px; min-width: 32px;
}
QScrollBar::handle:horizontal:hover { background: #CFB6AC; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QToolTip {
    background: #FFFFFF; color: #4A403A;
    border: 1px solid #E2D2CA; border-radius: 6px; padding: 4px 6px;
}
QMessageBox { background: #FBF8F5; }
QMessageBox QLabel { color: #4A403A; }
"""


def panel_qss(extra: str = "") -> str:
    """柔和面板样式；extra 可追加个别窗口的微调。"""
    body = (PANEL_QSS
            .replace("__ARROW_DOWN__", _asset_url("chevron_down.png"))
            .replace("__ARROW_UP__", _asset_url("chevron_up.png"))
            .replace("__CHECK__", _asset_url("check_white.png")))
    return body + ("\n" + extra if extra else "")


def polish(widget, extra: str = ""):
    """套用统一皮肤并打开样式化背景（QWidget 顶层窗口需要）。"""
    try:
        widget.setAttribute(Qt.WA_StyledBackground, True)
    except Exception:
        pass
    widget.setStyleSheet(panel_qss(extra))
    return widget


def fade_in(widget, ms: int = 180):
    """窗口淡入，让弹出不那么生硬（失败时保持正常显示）。"""
    try:
        anim = QPropertyAnimation(widget, b"windowOpacity", widget)
        anim.setDuration(int(ms))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start()
        widget._fade_anim = anim
        return anim
    except Exception:
        try:
            widget.setWindowOpacity(1.0)
        except Exception:
            pass
        return None
