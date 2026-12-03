"""Native, offline startup screen used while application services initialize."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QVBoxLayout, QWidget


class StartupSplash(QWidget):
    """A real top-level splash window; the progress bar is intentionally indeterminate."""

    def __init__(self, rig_title):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("startupSplash")
        self.setFixedSize(560, 320)
        self.setStyleSheet("""
            QWidget#startupSplash { background: #ffffff; border: 1px solid #cbd6df; }
            QLabel { background: transparent; color: #173044; font-family: "Segoe UI"; }
            QLabel#brand { font-size: 23px; font-weight: 700; letter-spacing: 2px; }
            QLabel#subtitle { color: #536c80; font-size: 12px; }
            QLabel#rig { font-size: 28px; font-weight: 600; }
            QLabel#status { color: #536c80; font-size: 13px; }
            QProgressBar { border: 0; background: #e5edf4; border-radius: 3px; }
            QProgressBar::chunk { background: #176bab; border-radius: 3px; }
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

        label("DYNASPEDE", "brand")
        label("Integrated Systems Pvt. Ltd.", "subtitle")
        layout.addStretch(1)
        label(rig_title, "rig")
        label("Industrial test facility dashboard", "subtitle")
        layout.addStretch(1)
        self.status = label("Starting application…", "status")
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)
        label("SIMULATION", "subtitle")

    def begin(self):
        screen = QApplication.primaryScreen()
        if screen:
            self.move(screen.availableGeometry().center() - self.rect().center())
        self.show()
        QApplication.processEvents()

    def stage(self, message):
        self.status.setText(message)
        QApplication.processEvents()
