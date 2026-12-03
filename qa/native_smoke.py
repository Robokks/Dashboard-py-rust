"""Exercise the actual PySide6 desktop shell against the compiled Rust simulator."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from desktop.launch import DesktopWindow
from desktop.splash import StartupSplash
from desktop.profile import load_profile


def wait_until(predicate, message, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        QTest.qWait(100)
    raise RuntimeError(message)


def evaluate(view, script):
    result = []
    view.page().runJavaScript(script, lambda value: result.append(value))
    wait_until(lambda: bool(result), "JavaScript callback did not return")
    return result[0]


def screenshot(view, path):
    view.raise_()
    view.activateWindow()
    QTest.qWait(600)
    pixmap = view.grab()
    image = pixmap.toImage()
    colors = {image.pixel(x, y) for x in range(0, image.width(), 30)
              for y in range(0, image.height(), 30)}
    if image.width() < 500 or image.height() < 300 or len(colors) < 5:
        raise RuntimeError("Desktop screenshot appears blank or too small")
    if not pixmap.save(str(path)):
        raise RuntimeError("Could not save native screenshot")


def main():
    output = Path("qa-results")
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        env = {**os.environ, "DASHBOARD_DATA": temp,
               "DASHBOARD_BOOTSTRAP_PASSWORD": "native-test-password",
               "DASHBOARD_AUTO_COMMANDS": "0"}
        port = 18766
        server = subprocess.Popen([sys.executable, "-m", "uvicorn",
                                   "desktop.app:app", "--host", "127.0.0.1",
                                   "--port", str(port)], env=env)
        view = None
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=1).close()
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("Backend exited")
                    time.sleep(.2)
            else:
                raise RuntimeError("Backend unavailable")
            qt = QApplication([])
            splash = StartupSplash(load_profile(Path.cwd())["title"])
            splash.begin()
            splash.stage("Initializing simulator and local services…")
            # Capture real native animation frames and verify the rail changes.
            QTest.qWait(150)
            first = splash.progress.grab().toImage()
            QTest.qWait(240)
            second = splash.progress.grab().toImage()
            assert first != second, "Startup loading rail did not animate"
            screenshot(splash, output / "native-splash.png")
            assert splash.progress.timer.isActive()
            view = DesktopWindow(port)
            view.resize(1280, 720)
            view.show()
            view.load(QUrl(f"http://127.0.0.1:{port}/"))
            wait_until(lambda: evaluate(view, "Boolean(document.getElementById('loginForm'))"), "Login page missing")
            wait_until(lambda: evaluate(view, "document.body.classList.contains(\'light\') && Boolean(document.getElementById(\'showPassword\'))"), "Clean light login did not load")
            splash.close()
            assert not splash.progress.timer.isActive()
            screenshot(view, output / "native-login.png")
            evaluate(view, "document.getElementById('loginPassword').value='native-test-password';document.getElementById('loginSubmit').click();true")
            wait_until(lambda: evaluate(view, "Boolean(document.getElementById('health')?.textContent.includes('online'))"), "Native main window not connected")
            assert evaluate(view, "document.querySelectorAll('[role=tab]').length") == 3
            assert evaluate(view, "document.getElementById('rigTitle').textContent") == "Seal Press Test Rig"
            screenshot(view, output / "native-main.png")
            evaluate(view, "document.querySelector('[data-tool=settings]').click();true")
            wait_until(lambda: len(view.children_windows) == 1, "Qt did not create an independent tool window")
            child = view.children_windows[0]
            wait_until(lambda: evaluate(child, "Boolean(document.getElementById('configFields')?.children.length)"), "Tool page did not load authenticated configuration")
            assert child.isWindow()
            assert evaluate(view, "document.querySelector('[role=tab][aria-selected=true]').dataset.page") == "main"
            screenshot(child, output / "native-settings.png")
            evaluate(child, "document.getElementById('closeTool').click();true")
            wait_until(lambda: not view.children_windows, "Native tool window did not close")
            view.close()
            qt.processEvents()
        finally:
            if view is not None:
                view.close()
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
