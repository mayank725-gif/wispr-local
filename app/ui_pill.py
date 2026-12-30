"""Floating always-on-top waveform pill indicator (never steals focus)."""

from __future__ import annotations

import math
from PySide6.QtCore import QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class FloatingPill(QWidget):
    """Sleek translucent pill at bottom-center: persistent idle bar + live waveform."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._idle_width = 186
        self._idle_height = 30
        self._active_width = 230
        self._active_height = 48
        self._preview_width = 360

        self._width = self._idle_width
        self._height = self._idle_height
        self.setFixedSize(self._width, self._height)

        self._state = "idle"  # hidden | idle | recording | processing | done | error
        self._persistent = True
        self._hotkey_label = "CTRL+SHIFT+SPACE"
        self._status_text = self._hotkey_label
        self._preview_text = ""
        self._num_bars = 14
        self._bars = [0.15] * self._num_bars
        self._target_level = 0.0
        self._phase = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # ~30 fps
        self._anim_timer.timeout.connect(self._tick_animation)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._return_to_idle_or_hide)

    def set_persistent(self, persistent: bool, hotkey_label: str = "") -> None:
        self._persistent = persistent
        if hotkey_label:
            self._hotkey_label = hotkey_label.upper()
        if self._state in ("idle", "hidden"):
            if persistent:
                self.show_idle()
            else:
                self.hide_pill()

    def _set_size(self, w: int, h: int) -> None:
        if self._width != w or self._height != h:
            self._width = w
            self._height = h
            self.setFixedSize(w, h)

    def _position_bottom_center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self._width) // 2
        y = geo.y() + geo.height() - self._height - 14
        self.move(x, y)

    def mousePressEvent(self, event: object) -> None:  # noqa: N802
        self.clicked.emit()

    @Slot()
    def show_idle(self) -> None:
        self._reset_timer.stop()
        self._anim_timer.stop()
        if not self._persistent:
            self.hide_pill()
            return
        self._state = "idle"
        self._status_text = self._hotkey_label
        self._set_size(self._idle_width, self._idle_height)
        self._position_bottom_center()
        self.show()
        self.update()

    @Slot(float)
    def set_audio_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, level))

    @Slot(str)
    def set_live_preview(self, text: str) -> None:
        if self._state != "recording":
            return
        self._preview_text = text.strip()
        target_w = self._preview_width if self._preview_text else self._active_width
        self._set_size(target_w, self._active_height)
        self._position_bottom_center()
        self.update()

    @Slot()
    def show_recording(self) -> None:
        self._reset_timer.stop()
        self._state = "recording"
        self._status_text = "Listening..."
        self._preview_text = ""
        self._target_level = 0.08
        self._set_size(self._active_width, self._active_height)
        self._position_bottom_center()
        self.show()
        self.raise_()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    @Slot(str)
    def show_processing(self, label: str = "Transcribing...") -> None:
        self._reset_timer.stop()
        self._state = "processing"
        self._status_text = label
        self._set_size(self._active_width, self._active_height)
        self._position_bottom_center()
        self.show()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    @Slot(str)
    def show_done(self, message: str = "Pasted") -> None:
        self._state = "done"
        self._status_text = message
        self._anim_timer.stop()
        self._set_size(self._active_width, self._active_height)
        self._position_bottom_center()
        self.show()
        self.update()
        self._reset_timer.start(900)

    @Slot(str)
    def show_error(self, message: str = "Error") -> None:
        self._state = "error"
        self._status_text = message
        self._anim_timer.stop()
        self._set_size(self._active_width, self._active_height)
        self._position_bottom_center()
        self.show()
        self.update()
        self._reset_timer.start(1600)

    @Slot()
    def _return_to_idle_or_hide(self) -> None:
        if self._persistent:
            self.show_idle()
        else:
            self.hide_pill()

    @Slot()
    def hide_pill(self) -> None:
        self._state = "hidden"
        self._anim_timer.stop()
        self.hide()

    def _tick_animation(self) -> None:
        self._phase += 0.25
        if self._state == "recording":
            for i in range(self._num_bars):
                wave = 0.5 + 0.5 * math.sin(self._phase + i * 0.55)
                center_weight = 1.0 - abs(i - (self._num_bars - 1) / 2.0) / (self._num_bars / 2.0)
                target = max(0.14, min(1.0, self._target_level * (0.45 + 0.75 * center_weight) * (0.65 + 0.35 * wave)))
                self._bars[i] = self._bars[i] * 0.55 + target * 0.45
        elif self._state == "processing":
            for i in range(self._num_bars):
                wave = 0.25 + 0.65 * (0.5 + 0.5 * math.sin(self._phase * 1.4 - i * 0.5))
                self._bars[i] = wave
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(1.0, 1.0, self._width - 2.0, self._height - 2.0)
        radius = (self._height - 2.0) / 2.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        bg_alpha = 210 if self._state == "idle" else 240
        painter.fillPath(path, QColor(17, 19, 26, bg_alpha))

        if self._state == "idle":
            border_color = QColor(51, 65, 85, 190)
        elif self._state == "recording":
            border_color = QColor(34, 211, 238, 180)
        elif self._state == "error":
            border_color = QColor(244, 63, 94, 190)
        elif self._state == "done":
            border_color = QColor(16, 185, 129, 190)
        else:
            border_color = QColor(99, 102, 241, 160)

        painter.setPen(QPen(border_color, 1.4))
        painter.drawPath(path)

        # Status dot on the left
        dot_x = 16.0 if self._state == "idle" else 18.0
        dot_y = self._height / 2.0
        if self._state == "idle":
            dot_color = QColor(34, 211, 238)
        elif self._state == "recording":
            dot_color = QColor(244, 63, 94)
        elif self._state == "processing":
            dot_color = QColor(129, 140, 248)
        elif self._state == "done":
            dot_color = QColor(16, 185, 129)
        else:
            dot_color = QColor(244, 63, 94)

        dot_r = 3.6 if self._state == "idle" else 4.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_color)
        painter.drawEllipse(QRectF(dot_x - dot_r, dot_y - dot_r, dot_r * 2, dot_r * 2))

        if self._state == "idle":
            painter.setPen(QColor(148, 163, 184))
            font = QFont("Segoe UI", 8)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.drawText(
                QRectF(26, 0, self._width - 34, self._height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter,
                self._hotkey_label,
            )
        elif self._state in ("recording", "processing"):
            bar_area_x = 34.0
            bar_w = 3.2
            gap = 3.2
            max_h = 24.0
            bar_color = QColor(34, 211, 238) if self._state == "recording" else QColor(129, 140, 248)
            painter.setBrush(bar_color)
            for i, val in enumerate(self._bars):
                bh = max(4.0, val * max_h)
                bx = bar_area_x + i * (bar_w + gap)
                by = (self._height - bh) / 2.0
                painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), 1.6, 1.6)

            painter.setPen(QColor(226, 232, 240))
            text_x = int(bar_area_x + self._num_bars * (bar_w + gap) + 6)
            label = "Listening" if self._state == "recording" else self._status_text
            if self._state == "recording" and self._preview_text:
                tail = self._preview_text[-26:]
                label = f"…{tail}" if len(self._preview_text) > 26 else tail
            painter.drawText(
                QRectF(text_x, 0, self._width - text_x - 10, self._height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label,
            )
        else:
            painter.setPen(QColor(241, 245, 249))
            painter.drawText(
                QRectF(34, 0, self._width - 44, self._height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._status_text,
            )
