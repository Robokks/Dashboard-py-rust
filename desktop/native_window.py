"""Common fixed-scale native desktop WebEngine window, independent of PLC runtime."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtWebEngineWidgets import QWebEngineView

PAGE_ZOOM_KEYS = {Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus,
                  Qt.Key.Key_Underscore, Qt.Key.Key_0}
PAGE_ZOOM_EVENTS = frozenset({
    QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.Wheel,
    QEvent.Type.NativeGesture, QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate,
})

class FixedScaleWindow(QWebEngineView):
    def install_desktop_scale(self):
        self.page().zoomFactorChanged.connect(self.restore_desktop_scale)
        self.loadFinished.connect(self.restore_desktop_scale)
        self.setZoomFactor(1.0)
        # The web engine delivers input to a child widget inside this window.
        QApplication.instance().installEventFilter(self)

    def restore_desktop_scale(self):
        if self.zoomFactor() != 1.0:
            self.setZoomFactor(1.0)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in PAGE_ZOOM_EVENTS or not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)
        if watched is not self and not self.isAncestorOf(watched):
            return super().eventFilter(watched, event)

        if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            is_zoom = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier
                           and event.key() in PAGE_ZOOM_KEYS)
        elif kind == QEvent.Type.Wheel:
            is_zoom = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        elif kind == QEvent.Type.NativeGesture:
            is_zoom = event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        else:
            is_zoom = len(event.points()) > 1

        if is_zoom:
            event.accept()
            return True
        return super().eventFilter(watched, event)

