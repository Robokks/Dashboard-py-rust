"""Native decoder for configured instruction videos unsupported by Qt WebEngine."""
import re

from PySide6.QtCore import QFile, QIODevice, QObject, QRect, QRectF, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QPainter
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript
from PySide6.QtWidgets import QWidget

from .popup_config import resolve_media


class VideoSurface(QWidget):
    """A clipped child of the WebEngine view, positioned over its HTML placeholder."""

    def __init__(self, view, popup_id, occurrence, block):
        super().__init__(view)
        self.popup_id = popup_id
        self.occurrence = occurrence
        self.url = block["url"]
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.target = QRect()
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(lambda _: self.update())
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setMuted(not block["audio"])
        self.player.setAudioOutput(self.audio)
        self.player.setVideoSink(self.sink)
        self.player.setLoops(QMediaPlayer.Loops.Infinite if block["loop"] else QMediaPlayer.Loops.Once)
        self.hide()

    def place(self, full, visible):
        if visible.isEmpty():
            self.hide()
            return
        self.setGeometry(visible)
        self.target = full.translated(-visible.topLeft())
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event):
        # Stay in the WebEngine view's widget stack so scrolling and modal clipping
        # also apply on Windows, where a separate native video window can bleed through.
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        frame = self.sink.videoFrame()
        if frame.isValid():
            options = QVideoFrame.PaintOptions()
            options.aspectRatioMode = Qt.AspectRatioMode.KeepAspectRatio
            frame.paint(painter, QRectF(self.target), options)
        painter.end()

    def dispose(self):
        self.hide()
        self.audio.setMuted(True)
        self.player.stop()
        self.player.setSource(QUrl())
        self.deleteLater()


class PopupVideoBridge(QObject):
    playback = Signal(str, bool)
    failed = Signal(str)

    def __init__(self, view, app, frontend):
        super().__init__(view)
        self.view = view
        self.app = app
        self.frontend = frontend
        self.surfaces = {}
        self.token = None
        cookies = view.page().profile().cookieStore()
        cookies.cookieAdded.connect(self._added)
        cookies.cookieRemoved.connect(self._removed)
        cookies.loadAllCookies()
        self.guard = QTimer(self)
        self.guard.setInterval(80)
        self.guard.timeout.connect(self._check_active)
        view.loadStarted.connect(self.clear)
        view.renderProcessTerminated.connect(lambda *_: self.clear())

        channel = QWebChannel(self)
        channel.registerObject("popupVideo", self)
        view.page().setWebChannel(channel)
        library = QFile(":/qtwebchannel/qwebchannel.js")
        if library.open(QIODevice.OpenModeFlag.ReadOnly):
            script = QWebEngineScript()
            script.setName("Instruction video bridge")
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(bytes(library.readAll()).decode() +
                "\nif(location.href === 'http://127.0.0.1:" + str(view.port) + "/') "
                "window.nativePopupVideo = new Promise(r => new QWebChannel(qt.webChannelTransport, "
                "channel => r(channel.objects.popupVideo)));")
            view.page().scripts().insert(script)

    @staticmethod
    def _session(cookie):
        return (bytes(cookie.name()) == b"dashboard_session" and cookie.domain() == "127.0.0.1"
                and cookie.path() == "/" and cookie.isHttpOnly())

    def _added(self, cookie):
        if self._session(cookie):
            self.token = bytes(cookie.value()).decode("ascii", errors="ignore")

    def _removed(self, cookie):
        if self._session(cookie) and bytes(cookie.value()).decode("ascii", errors="ignore") == self.token:
            self.token = None
            self.clear()

    def _active(self):
        runtime = getattr(self.app.state, "runtime", None)
        if (not self.token or self.view.url().toString() != f"http://127.0.0.1:{self.view.port}/"
                or not runtime or runtime.error or runtime.transport.broken):
            return None
        user = runtime.accounts.identify(self.token)
        if user and "view" in user["permissions"]:
            return runtime.popup_manager.state()
        return None

    def _check_active(self):
        popup = self._active()
        for key, surface in list(self.surfaces.items()):
            if not popup or (popup["id"], popup["occurrence"]) != (surface.popup_id, surface.occurrence):
                self.release(key)

    @Slot(str, str, str, result=bool)
    def acquire(self, key, occurrence, url):
        match = re.fullmatch(r"/api/popup-media/([1-9][0-9]{0,4})/(0|[1-9][0-9]{0,5})", url)
        popup = self._active()
        if (not match or not popup or not re.fullmatch(r"[0-9a-f-]{36}", key) or key in self.surfaces
                or popup["occurrence"] != occurrence or int(match[1]) != popup["id"]):
            return False
        index = int(match[2])
        if index >= len(popup["content"]):
            return False
        block = popup["content"][index]
        if (block["type"] != "video" or block["url"] != url or any(
                s.occurrence == occurrence and s.url == url for s in self.surfaces.values())):
            return False
        try:
            path = resolve_media(block["path"], "video", self.app.state.runtime.data, self.frontend)
            if not path.is_file():
                return False
        except (OSError, ValueError):
            return False
        surface = VideoSurface(self.view, popup["id"], occurrence, block)
        self.surfaces[key] = surface
        surface.player.errorOccurred.connect(lambda *_: self._error(key))
        surface.player.playbackStateChanged.connect(lambda state: self.playback.emit(key,
            state == QMediaPlayer.PlaybackState.PlayingState) if key in self.surfaces else None)
        surface.player.setSource(QUrl.fromLocalFile(str(path)))
        if block["autoplay"] and key in self.surfaces:
            surface.player.play()
        if self.surfaces:
            self.guard.start()
        return key in self.surfaces

    @Slot(str, "QVariantList")
    def position(self, key, bounds):
        surface = self.surfaces.get(key)
        if not surface or len(bounds) != 8 or not all(type(n) in (float, int) and abs(n) < 1e7 for n in bounds):
            return
        full = QRect(*map(int, bounds[:4]))
        visible = QRect(*map(int, bounds[4:])).intersected(full).intersected(self.view.rect())
        surface.place(full, visible)

    @Slot(str)
    def toggle(self, key):
        self._check_active()
        surface = self.surfaces.get(key)
        if surface:
            player = surface.player
            if player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                player.pause()
            else:
                player.play()

    def _error(self, key):
        if key in self.surfaces:
            self.release(key)
            self.failed.emit(key)

    @Slot(str)
    def release(self, key):
        surface = self.surfaces.pop(key, None)
        if surface:
            surface.dispose()
        if not self.surfaces:
            self.guard.stop()

    def clear(self):
        for key in list(self.surfaces):
            self.release(key)
