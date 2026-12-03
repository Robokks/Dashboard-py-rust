"""Native offline startup screen; animation runs only while the splash is visible."""
from PySide6.QtCore import (
    Qt, QElapsedTimer, QTimer, QRectF, QPropertyAnimation, QEasingCurve
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication, QGraphicsOpacityEffect, QLabel, QVBoxLayout, QWidget
)


class LoadingRail(QWidget):
    """Time-based sweep; no fabricated completion percentage."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(5)
        self.setAccessibleName("Application is loading")
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.update)

    def start(self):
        self.clock.start()
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rail = QRectF(0, 0, self.width(), self.height())
        painter.setBrush(QColor("#e5edf4"))
        painter.drawRoundedRect(rail, 2.5, 2.5)
        elapsed = self.clock.elapsed() if self.clock.isValid() else 0
        phase = (elapsed % 1250) / 1250
        width = self.width() * .26
        x = (self.width() + width) * phase - width
        painter.setClipRect(rail)
        painter.setBrush(QColor("#176bab"))
        painter.drawRoundedRect(QRectF(x, 0, width, self.height()), 2.5, 2.5)
        painter.end()


class StartupSplash(QWidget):
    """A real top-level splash, with a brief brand reveal and animated loading rail."""

    MIN_VISIBLE_MS = 850

    def __init__(self, rig_title):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("startupSplash")
        self.setFixedSize(560, 320)
        self.clock = QElapsedTimer()
        self.setStyleSheet("""
            QWidget#startupSplash { background: #ffffff; border: 1px solid #cbd6df; }
            QLabel { background: transparent; color: #173044; font-family: "Segoe UI"; }
            QLabel#brand { font-size: 23px; font-weight: 700; letter-spacing: 2px; }
            QLabel#subtitle { color: #536c80; font-size: 12px; }
            QLabel#rig { font-size: 28px; font-weight: 600; }
            QLabel#status { color: #536c80; font-size: 13px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 28)
        layout.setSpacing(7)

        def label(text, name):
            item = QLabel(text)
            item.setObjectName(name)
            item.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(item)
            return item

        brand = label("DYNASPEDE", "brand")
        label("Integrated Systems Pvt. Ltd.", "subtitle")
        layout.addStretch(1)
        title = label(rig_title, "rig")
        label("Industrial test facility dashboard", "subtitle")
        layout.addStretch(1)
        self.status = label("Starting application…", "status")
        self.progress = LoadingRail(self)
        layout.addWidget(self.progress)
        label("SIMULATION", "subtitle")
        self.reveals = []
        for target in (brand, title):
            effect = QGraphicsOpacityEffect(target)
            target.setGraphicsEffect(effect)
            animation = QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(420)
            animation.setStartValue(.25)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.reveals.append(animation)

    def begin(self):
        screen = QApplication.primaryScreen()
        if screen:
            self.move(screen.availableGeometry().center() - self.rect().center())
        self.clock.start()
        self.progress.start()
        for animation in self.reveals:
            animation.start()
        self.show()
        QApplication.processEvents()

    def stage(self, message):
        self.status.setText(message)
        QApplication.processEvents()

    def minimum_elapsed(self):
        return self.clock.isValid() and self.clock.elapsed() >= self.MIN_VISIBLE_MS

    def closeEvent(self, event):
        self.progress.stop()
        for animation in self.reveals:
            animation.stop()
        super().closeEvent(event)
