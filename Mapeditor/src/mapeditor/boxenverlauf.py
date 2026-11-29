"""Diagramm „Abstand der Boxengasse“ (I8-4 Stufe 1, 29.11.2026): ``boxengasse.verlauf`` mit der Maus formen.

x = Meter ab Beginn der Einfahrt, y = Grünstreifen zwischen Fahrbahn und Gasse. Punkte ziehen (Umschalt: nur senkrecht),
Doppelklick auf eine freie Stelle setzt einen Punkt, Rechtsklick oder Entf entfernt ihn. Ohne Verlauf zeigt die Linie den
festen Abstand; der erste Doppelklick legt einen Verlauf an. Dünn darunter der vom Werkzeugkasten berechnete Grünstreifen
samt Ein- und Ausfahrt (Vorschau), damit man sieht, was die weißen Linien daraus machen.
"""

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QWidget

from .i18n import dezimal, tr


def _zahl(wert, stellen):
    return dezimal("%.*f" % (stellen, wert))

#: Grenzen wie in der Definition (``definition._verlauf_pruefen``)
ABSTAND_MAX_M = 200.0
#: Mindestabstand zweier Punkte entlang der Gasse
U_MIN_ABSTAND_M = 2.0


def monoton(x, xk, yk):
    """Monoton kubische Interpolation wie im Werkzeugkasten (``querprofil._pchip``), außerhalb konstant."""
    n = len(xk)
    if n == 0:
        return 0.0
    if n == 1 or x <= xk[0]:
        return yk[0]
    if x >= xk[-1]:
        return yk[-1]
    h = [xk[i + 1] - xk[i] for i in range(n - 1)]
    d = [(yk[i + 1] - yk[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    i = max(0, min(n - 2, next(k for k in range(n - 1) if x < xk[k + 1])))
    t = (x - xk[i]) / h[i]
    return ((2 * t ** 3 - 3 * t ** 2 + 1) * yk[i] + (t ** 3 - 2 * t ** 2 + t) * h[i] * m[i]
            + (-2 * t ** 3 + 3 * t ** 2) * yk[i + 1] + (t ** 3 - t ** 2) * h[i] * m[i + 1])


class PitGapView(QWidget):
    """Abstand der Boxengasse zur Fahrbahn über ihrer Länge; sendet den neuen Verlauf beim Loslassen."""

    profile_changed = Signal(object)            # [[u, abstand], …] oder None (fester Abstand)

    GRIFF_PX = 7

    def __init__(self):
        super().__init__()
        self.points = None                      # [[u, a], …] oder None
        self.fixed = 20.0                       # fester Abstand ohne Verlauf
        self.length = 800.0                     # Länge der Gasse (einfahrt_vor_start_m + ausfahrt_nach_start_m)
        self.computed = None                    # {"u": […], "gap": […]} aus der Vorschau
        self.editable = True
        self._drag = None                       # {"index": i, "only_y": bool, "frame": …}
        self._frame = None
        self._hover = None
        self.setMinimumHeight(170)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAccessibleName(tr("Distance of the pit lane to the track"))
        self.setToolTip(tr("Drag a point (Shift: only up/down) · double-click: add a point · right-click or Del: remove "
                           "it. Thin line: distance computed with the entry and exit lines."))

    # ------------------------------------------------------------------ Daten
    def set_data(self, points, fixed, length, computed=None, editable=True):
        if self._drag:                          # während des Ziehens nicht überschreiben
            return
        self.points = [[float(u), float(a)] for u, a in points] if points else None
        self.fixed = float(fixed or 0.0)
        self.length = max(50.0, float(length or 0.0))
        self.computed = computed
        self.editable = editable
        self.update()

    def _value(self, u):
        if not self.points:
            return self.fixed
        return monoton(u, [p[0] for p in self.points], [p[1] for p in self.points])

    # ------------------------------------------------------------------ Achsen
    def _frame_now(self):
        if self._drag:
            return self._drag["frame"]
        werte = [self.fixed] + [p[1] for p in self.points or []]
        if self.computed:
            werte += list(self.computed.get("gap") or [])
        hi = max(10.0, max(werte) * 1.25)
        u0 = min([0.0] + [p[0] for p in self.points or []] + ([min(self.computed["u"])] if self.computed and self.computed.get("u") else []))
        u1 = max([self.length] + [p[0] for p in self.points or []] + ([max(self.computed["u"])] if self.computed and self.computed.get("u") else []))
        plot = QRectF(52, 22, max(1, self.width() - 70), max(1, self.height() - 52))
        return plot, u0, u1, 0.0, hi

    def _xy(self, u, a, frame=None):
        plot, u0, u1, lo, hi = frame or self._frame
        return QPointF(plot.left() + (u - u0) / max(u1 - u0, 1e-9) * plot.width(),
                       plot.bottom() - (a - lo) / max(hi - lo, 1e-9) * plot.height())

    def _ua(self, pos, frame=None):
        plot, u0, u1, lo, hi = frame or self._frame
        u = u0 + (pos.x() - plot.left()) / max(1.0, plot.width()) * (u1 - u0)
        a = lo + (plot.bottom() - pos.y()) / max(1.0, plot.height()) * (hi - lo)
        return u, a

    def _hit(self, pos):
        if not self._frame or not self.points:
            return None
        best, dist = None, self.GRIFF_PX + 2
        for i, (u, a) in enumerate(self.points):
            p = self._xy(u, a)
            d = math.hypot(p.x() - pos.x(), p.y() - pos.y())
            if d < dist:
                best, dist = i, d
        return best

    # ------------------------------------------------------------------ Zeichnen
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        text = self.palette().text().color()
        self._frame = self._frame_now()
        plot, u0, u1, lo, hi = self._frame
        raster = QColor(text)
        raster.setAlpha(40)
        painter.setPen(QPen(raster, 1))
        schritt = 5.0 if hi <= 40 else 10.0 if hi <= 100 else 25.0
        a = 0.0
        while a <= hi + 1e-6:
            p = self._xy(u0, a)
            painter.drawLine(QPointF(plot.left(), p.y()), QPointF(plot.right(), p.y()))
            painter.setPen(text)
            painter.drawText(QRectF(0, p.y() - 8, plot.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                             "%s m" % _zahl(a, 0))
            painter.setPen(QPen(raster, 1))
            a += schritt
        us = 50.0 if u1 - u0 <= 600 else 100.0 if u1 - u0 <= 1500 else 250.0
        u = math.ceil(u0 / us) * us
        while u <= u1 + 1e-6:
            p = self._xy(u, lo)
            painter.drawLine(QPointF(p.x(), plot.top()), QPointF(p.x(), plot.bottom()))
            painter.setPen(text)
            painter.drawText(QRectF(p.x() - 30, plot.bottom() + 2, 60, 16), Qt.AlignCenter, _zahl(u, 0))
            painter.setPen(QPen(raster, 1))
            u += us
        # Gasse: Beginn der Einfahrt (0) und Ende (Länge)
        mark = QColor(text)
        mark.setAlpha(110)
        painter.setPen(QPen(mark, 1, Qt.DashLine))
        for u, name in ((0.0, tr("Pit entry")), (self.length, tr("Pit exit"))):
            p = self._xy(u, lo)
            painter.drawLine(QPointF(p.x(), plot.top()), QPointF(p.x(), plot.bottom()))
            breite = painter.fontMetrics().horizontalAdvance(name) + 8
            x = max(2.0, min(self.width() - breite - 2.0, p.x() - breite / 2))      # nie über den Rand hinaus
            painter.drawText(QRectF(x, plot.top() - 18, breite, 16), Qt.AlignCenter, name)
        painter.setPen(text)
        painter.drawText(QRectF(plot.left(), plot.bottom() + 16, plot.width(), 16), Qt.AlignCenter,
                         tr("Metres from the start of the pit entry"))
        # berechneter Grünstreifen (Vorschau)
        if self.computed and self.computed.get("u"):
            weg = QPainterPath()
            for k, (u, g) in enumerate(zip(self.computed["u"], self.computed["gap"])):
                q = self._xy(u, g)
                weg.moveTo(q) if k == 0 else weg.lineTo(q)
            farbe = QColor(120, 170, 255)
            farbe.setAlpha(170)
            painter.setPen(QPen(farbe, 1.5))
            painter.drawPath(weg)
        # Vorgabe: Verlauf oder fester Abstand
        akzent = self.palette().highlight().color()
        weg = QPainterPath()
        n = 160
        for k in range(n + 1):
            u = u0 + (u1 - u0) * k / n
            q = self._xy(u, self._value(u))
            weg.moveTo(q) if k == 0 else weg.lineTo(q)
        painter.setPen(QPen(akzent, 2.4, Qt.SolidLine if self.points else Qt.DashLine))
        painter.drawPath(weg)
        if not self.points:
            painter.setPen(text)
            painter.drawText(QRectF(plot.left() + 6, plot.top() + 4, plot.width() - 12, 18), Qt.AlignLeft,
                             tr("Fixed distance {wert} m · double-click to shape it", wert=_zahl(self.fixed, 1)))
            return
        for i, (u, a) in enumerate(self.points):
            q = self._xy(u, a)
            aktiv = (self._drag and self._drag["index"] == i) or self._hover == i
            painter.setPen(QPen(text, 1.2))
            painter.setBrush(akzent if aktiv else self.palette().base().color())
            r = self.GRIFF_PX if aktiv else self.GRIFF_PX - 2
            painter.drawRect(QRectF(q.x() - r / 2 - 1, q.y() - r / 2 - 1, r + 2, r + 2))
            if aktiv:
                painter.drawText(QRectF(q.x() - 70, q.y() - 26, 140, 16), Qt.AlignCenter,
                                 "%s m · %s m" % (_zahl(u, 0), _zahl(a, 1)))

    # ------------------------------------------------------------------ Maus
    def mousePressEvent(self, event):
        if not self.editable or not self._frame:
            return
        i = self._hit(event.position())
        if event.button() == Qt.RightButton:
            self._context_menu(i, event.globalPosition().toPoint())
            return
        if event.button() == Qt.LeftButton and i is not None:
            self._drag = {"index": i, "only_y": bool(event.modifiers() & Qt.ShiftModifier), "frame": self._frame,
                          "start": [list(p) for p in self.points]}
            self.update()

    def mouseMoveEvent(self, event):
        if self._drag:
            i = self._drag["index"]
            u, a = self._ua(event.position(), self._drag["frame"])
            if not self._drag["only_y"]:
                links = self.points[i - 1][0] + U_MIN_ABSTAND_M if i > 0 else -1e9
                rechts = self.points[i + 1][0] - U_MIN_ABSTAND_M if i + 1 < len(self.points) else 1e9
                self.points[i][0] = round(max(links, min(rechts, u)), 1)
            self.points[i][1] = round(max(0.0, min(ABSTAND_MAX_M, a)), 1)
            self.update()
            return
        hover = self._hit(event.position())
        if hover != self._hover:
            self._hover = hover
            self.update()

    def mouseReleaseEvent(self, event):
        if self._drag and event.button() == Qt.LeftButton:
            geaendert = self.points != self._drag["start"]
            self._drag = None
            self.update()
            if geaendert:
                self.profile_changed.emit([list(p) for p in self.points])

    def mouseDoubleClickEvent(self, event):
        if not self.editable or event.button() != Qt.LeftButton or not self._frame:
            return
        if self._hit(event.position()) is not None:
            return
        u, a = self._ua(event.position())
        u = round(u, 1)
        if not self.points:
            # erster Punkt: Verlauf aus dem festen Abstand anlegen, damit sich außerhalb des Klicks nichts ändert
            self.points = sorted([[0.0, self.fixed], [round(self.length, 1), self.fixed]])
            if all(abs(u - p[0]) >= U_MIN_ABSTAND_M for p in self.points):
                self.points.append([u, round(max(0.0, min(ABSTAND_MAX_M, a)), 1)])
        elif all(abs(u - p[0]) >= U_MIN_ABSTAND_M for p in self.points):
            self.points.append([u, round(max(0.0, min(ABSTAND_MAX_M, a)), 1)])
        else:
            return
        self.points.sort(key=lambda p: p[0])
        self.update()
        self.profile_changed.emit([list(p) for p in self.points])

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self._hover is not None and self.editable:
            self._remove(self._hover)
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):
        if self._hover is not None and not self._drag:
            self._hover = None
            self.update()

    def _remove(self, i):
        if not self.points or i is None or not 0 <= i < len(self.points):
            return
        if len(self.points) <= 2:
            self.points = None                   # weniger als zwei Punkte: zurück zum festen Abstand
        else:
            del self.points[i]
        self._hover = None
        self.update()
        self.profile_changed.emit([list(p) for p in self.points] if self.points else None)

    def _context_menu(self, i, global_pos):
        menu = QMenu(self)
        if i is not None:
            menu.addAction(tr("Remove point"), lambda: self._remove(i))
        if self.points:
            menu.addAction(tr("Fixed distance again (remove profile)"), self._reset)
        if not menu.actions():
            return
        menu.exec(global_pos)

    def _reset(self):
        self.points = None
        self.update()
        self.profile_changed.emit(None)
