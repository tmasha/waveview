#!/usr/bin/env python3
"""waveview - drop an audio file in, get its waveform.

Like Spek, but instead of a spectrogram it draws the amplitude envelope:
time on the x axis, volume on the y axis, one lane per channel.

Keys:
    Ctrl+O  open a file           Ctrl+S  save the view as PNG
    D       toggle linear / dB    Ctrl+Q  quit
"""

import math
import os
import sys

import numpy as np
import soundfile as sf
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

DB_FLOOR = -60.0  # bottom of the dB scale

BG = QColor("#000000")
FG = QColor("#d0d0d0")
GRID = QColor("#303030")
PEAK = QColor("#3a7bd5")
RMS = QColor("#8fc4ff")

MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 64, 20, 56, 40
LANE_GAP = 12


def load_audio(path):
    """Return (samples[frames, channels] float32, info)."""
    info = sf.info(path)
    data, _ = sf.read(path, dtype="float32", always_2d=True)
    return data, info


def envelope(channel, columns):
    """Reduce one channel to per-column (min, max, rms) arrays."""
    n = len(channel)
    columns = max(1, min(columns, n))
    # Split into `columns` nearly equal buckets.
    edges = np.linspace(0, n, columns + 1).astype(np.int64)
    mins = np.minimum.reduceat(channel, edges[:-1])
    maxs = np.maximum.reduceat(channel, edges[:-1])
    sq = np.add.reduceat(channel.astype(np.float64) ** 2, edges[:-1])
    counts = np.maximum(np.diff(edges), 1)
    rms = np.sqrt(sq / counts).astype(np.float32)
    return mins, maxs, rms


def to_db_scale(x):
    """Map signed amplitude [-1, 1] onto a signed log scale [-1, 1]."""
    mag = np.abs(x)
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(mag)
    scaled = np.clip((db - DB_FLOOR) / -DB_FLOOR, 0, 1)
    return np.sign(x) * scaled


def nice_time_step(duration, width_px, min_px=80):
    """Pick a round tick spacing (seconds) for the time axis."""
    steps = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5,
             1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
    for s in steps:
        if duration / s * min_px <= width_px:
            return s
    return steps[-1]


def fmt_time(t, step):
    m, s = divmod(t, 60)
    if step >= 1:
        return f"{int(m)}:{int(round(s)):02d}"
    decimals = max(0, -int(math.floor(math.log10(step))))
    return f"{int(m)}:{s:0{3 + decimals}.{decimals}f}"


class WaveView(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("waveview")
        self.setAcceptDrops(True)
        self.resize(1000, 500)
        self.setMinimumSize(400, 250)

        self.path = None
        self.data = None
        self.info = None
        self.error = None
        self.db_mode = False
        self._cache = None  # (width, db_mode) -> envelopes

        QShortcut(QKeySequence.Open, self, self.open_dialog)
        QShortcut(QKeySequence.Save, self, self.save_png)
        QShortcut(QKeySequence.Quit, self, self.close)
        QShortcut(QKeySequence("D"), self, self.toggle_db)

    # ---- loading -------------------------------------------------------
    def load(self, path):
        try:
            self.data, self.info = load_audio(path)
            self.path = path
            self.error = None
            self.setWindowTitle(f"waveview - {os.path.basename(path)}")
        except Exception as e:  # unreadable / unsupported file
            self.data = self.info = None
            self.path = path
            self.error = str(e)
        self._cache = None
        self.update()

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open audio file")
        if path:
            self.load(path)

    def save_png(self):
        if self.data is None:
            return
        base = os.path.splitext(os.path.basename(self.path))[0]
        path, _ = QFileDialog.getSaveFileName(
            self, "Save waveform", f"{base}.png", "PNG image (*.png)")
        if path:
            self.grab().save(path, "PNG")

    def toggle_db(self):
        self.db_mode = not self.db_mode
        self.update()

    # ---- drag and drop -------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            if url.isLocalFile():
                self.load(url.toLocalFile())
                break

    # ---- drawing -------------------------------------------------------
    def envelopes(self, width):
        key = (width, self.db_mode)
        if self._cache is None or self._cache[0] != key:
            envs = []
            for ch in range(self.data.shape[1]):
                lo, hi, rms = envelope(self.data[:, ch], width)
                if self.db_mode:
                    lo, hi, rms = to_db_scale(lo), to_db_scale(hi), to_db_scale(rms)
                envs.append((lo, hi, rms))
            self._cache = (key, envs)
        return self._cache[1]

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        p.setPen(FG)
        font = QFont(self.font())
        font.setPointSize(9)
        p.setFont(font)

        if self.data is None:
            msg = (f"Could not open {os.path.basename(self.path)}:\n{self.error}"
                   if self.error else "Drop an audio file here\n(or press Ctrl+O)")
            p.drawText(self.rect(), Qt.AlignCenter, msg)
            return

        self.draw_header(p)

        plot = QRectF(MARGIN_L, MARGIN_T,
                      self.width() - MARGIN_L - MARGIN_R,
                      self.height() - MARGIN_T - MARGIN_B)
        width = int(plot.width())
        if width < 10 or plot.height() < 20:
            return

        envs = self.envelopes(width)
        n = len(envs)
        lane_h = (plot.height() - LANE_GAP * (n - 1)) / n

        duration = len(self.data) / self.info.samplerate
        step = nice_time_step(duration, width)

        for i, (lo, hi, rms) in enumerate(envs):
            lane = QRectF(plot.left(), plot.top() + i * (lane_h + LANE_GAP),
                          plot.width(), lane_h)
            self.draw_lane(p, lane, lo, hi, rms)
            self.draw_time_grid(p, lane, duration, step)
            self.draw_amp_axis(p, lane)

        self.draw_time_labels(p, plot, duration, step)

    def draw_header(self, p):
        i = self.info
        ch = {1: "mono", 2: "stereo"}.get(i.channels, f"{i.channels} ch")
        line1 = os.path.basename(self.path)
        line2 = (f"{i.format_info}, {i.subtype_info}, {i.samplerate} Hz, {ch}, "
                 f"{fmt_time(i.duration, 0.01)}    "
                 f"[{'dB' if self.db_mode else 'linear'} scale - press D]")
        p.drawText(QPointF(MARGIN_L, 20), line1)
        p.drawText(QPointF(MARGIN_L, 38), line2)

    def draw_lane(self, p, lane, lo, hi, rms):
        mid = lane.center().y()
        half = lane.height() / 2

        p.setPen(QPen(GRID, 1))
        p.drawRect(lane)
        p.drawLine(QPointF(lane.left(), mid), QPointF(lane.right(), mid))

        x0 = lane.left()
        p.setPen(QPen(PEAK, 1))
        for x in range(len(hi)):
            p.drawLine(QPointF(x0 + x + 0.5, mid - hi[x] * half),
                       QPointF(x0 + x + 0.5, mid - lo[x] * half))
        p.setPen(QPen(RMS, 1))
        for x in range(len(rms)):
            r = min(rms[x], hi[x], -lo[x]) if hi[x] > 0 > lo[x] else 0
            if r > 0:
                p.drawLine(QPointF(x0 + x + 0.5, mid - r * half),
                           QPointF(x0 + x + 0.5, mid + r * half))

    def draw_time_grid(self, p, lane, duration, step):
        p.setPen(QPen(GRID, 1, Qt.DotLine))
        t = step
        while t < duration:
            x = lane.left() + t / duration * lane.width()
            p.drawLine(QPointF(x, lane.top()), QPointF(x, lane.bottom()))
            t += step

    def draw_time_labels(self, p, plot, duration, step):
        p.setPen(FG)
        t = 0.0
        while t <= duration + 1e-9:
            x = plot.left() + t / duration * plot.width()
            p.drawLine(QPointF(x, plot.bottom()), QPointF(x, plot.bottom() + 4))
            p.drawText(QRectF(x - 40, plot.bottom() + 6, 80, 16),
                       Qt.AlignHCenter | Qt.AlignTop, fmt_time(t, step))
            t += step

    def draw_amp_axis(self, p, lane):
        """Label the y axis in dBFS, whichever scale is drawn."""
        mid = lane.center().y()
        half = lane.height() / 2
        if self.db_mode:
            ticks = [0, -6, -12, -24, -48]
            pos = lambda db: (db - DB_FLOOR) / -DB_FLOOR
        else:
            ticks = [0, -3, -6, -12]
            pos = lambda db: 10 ** (db / 20)
        p.setPen(FG)
        last_y = None
        for db in ticks:
            y = mid - pos(db) * half
            if last_y is not None and y - last_y < 14:
                continue  # too crowded on short lanes
            last_y = y
            for yy in (y, 2 * mid - y):
                p.drawLine(QPointF(lane.left() - 4, yy), QPointF(lane.left(), yy))
            p.drawText(QRectF(0, y - 8, lane.left() - 6, 16),
                       Qt.AlignRight | Qt.AlignVCenter, f"{db} dB")
        p.drawText(QRectF(0, mid - 8, lane.left() - 6, 16),
                   Qt.AlignRight | Qt.AlignVCenter, "-inf")


def main():
    app = QApplication(sys.argv)
    w = WaveView()
    if len(sys.argv) > 1:
        w.load(sys.argv[1])
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
