"""Verify a file-configured instruction in the 1920 × 1080 desktop simulator."""
import csv
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from PySide6.QtCore import QRect, QUrl
from PySide6.QtWidgets import QApplication

from qa.native_smoke import DesktopWindow, app, evaluate


def wait_until(predicate, message):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        # Let the HTTP and simulator threads run while Qt processes a navigation.
        time.sleep(.05)
    raise RuntimeError(message)


def check(view, client, output, video):
    def sim(action, **fields):
        response = client.post("/api/sim", json={"action": action, **fields})
        response.raise_for_status()
        return response.json()

    evaluate(view, "loginPassword.value='popup-native-check';loginSubmit.click();true")
    wait_until(lambda: evaluate(view, "document.getElementById('health')?.classList.contains('online')"),
               "Main screen did not receive telemetry")
    # Use the simulator's rendered workpiece as the inspection image in this test profile.
    client.put("/api/io/config", json={"rows": [
        {"group": "DI", "address": "D1639", "name": "TEST UNIT PRESENCE", "type": "boolean",
         "scale": 1, "offset": 0, "unit": "", "word_order": "low_first"}
    ]}).raise_for_status()
    wait_until(lambda: evaluate(view, "pressPresence.dataset.state === 'on'"), "Simulated part did not appear")
    bounds = json.loads(evaluate(view, "JSON.stringify(pressWorkpiece.getBoundingClientRect())"))
    fixture = app.state.runtime.data / "Fixture.png"
    region = QRect(round(bounds["x"] - bounds["width"] * .6), round(bounds["y"] - 25),
                   round(bounds["width"] * 2.2), round(bounds["height"] + 55))
    def capture_workpiece():
        picture = view.grab().copy(region)
        pixels = picture.toImage()
        if not any(pixels.pixelColor(x, y).name() == "#536471"
                   for x in range(5, pixels.width(), 10) for y in range(5, pixels.height(), 10)):
            return False
        return picture.save(str(fixture))
    wait_until(capture_workpiece, "Frame has not yet painted the configured workpiece")
    template = client.get("/api/popup-config/template")
    template.raise_for_status()
    rows = csv.DictReader(io.StringIO(template.content.decode("utf-8-sig")))
    master = io.StringIO(newline="")
    writer = csv.DictWriter(master, fieldnames=rows.fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
        if row["Record type"] == "Content":
            writer.writerow({"Record type": "Content", "Popup ID": "105", "Content type": "Image",
                             "Text / File location": fixture.name})
        if row["Record type"] == "Parameter":
            for tag, alias, unit in [("speed", "Speed", "rpm"), ("temperature", "Temperature", "°C")]:
                writer.writerow({"Record type": "Parameter", "Popup ID": "105", "Telegram tag": tag,
                                 "Alias name": alias, "Unit": unit, "Precision": 1})
    uploaded = client.post("/api/popup-config/import?filename=Popup_Master.csv",
                           content=master.getvalue().encode())
    uploaded.raise_for_status()
    sim("start")
    sim("popup", id=105)
    wait_until(lambda: evaluate(view, "instruction.open && popupMessage.querySelector('img')?.naturalWidth > 0"),
               "Configured instruction image did not load")
    assert evaluate(view, r"""(() => {
      const dialog = instruction.getBoundingClientRect();
      const footer = document.querySelector('.instruction-footer').getBoundingClientRect();
      return dialog.width >= 950 && dialog.top > 0 && footer.bottom <= innerHeight &&
        [...popupButtons.children].every(b => b.offsetHeight >= 48) &&
        /^\d+\.\d{2}$/.test(popupValues.querySelector('dd span').textContent);
    })()""")
    # Qt can expose the previous compositor frame just after a native dialog opens.
    view.raise_()
    view.activateWindow()
    bounds = json.loads(evaluate(view, "JSON.stringify(instruction.getBoundingClientRect())"))
    def capture_open_dialog():
        pixmap = view.grab()
        image = pixmap.toImage()
        x, y = int(bounds["x"] + 12), int(bounds["y"] + 18)
        if image.pixelColor(x, y).name() != "#173850":
            return False
        return pixmap.save(str(output / "native-instruction-popup.png"))
    wait_until(capture_open_dialog, "Screenshot did not show the instruction header")
    evaluate(view, "popupButtons.querySelector('button').click();true")
    wait_until(lambda: evaluate(view, "instruction.open && popupStatus.dataset.state === 'recorded'"),
               "The response receipt did not appear")
    assert evaluate(view, "[...popupButtons.children].every(b => b.disabled)")
    sim("popup", id=0)
    wait_until(lambda: evaluate(view, "!instruction.open"), "ID change did not close the instruction")
    sim("popup", id=105)
    sim("fault", index=0, id=205)
    wait_until(lambda: evaluate(view, "fault.open && !instruction.open"), "Fault did not preempt the instruction")
    sim("clear_fault", index=0)
    sim("stop")
    wait_until(lambda: evaluate(view, "!instruction.open && !fault.open"), "Main screen did not clear")
    if video is not None:
        # Exercise the same native form, authorized media route and decoder used by operators.
        wait_until(lambda: app.state.runtime.logger.status()["state"] == "idle",
                   "Simulator has not finished post-test logging")
        local_video = fixture.with_suffix(video.suffix)
        local_video.write_bytes(video.read_bytes())
        master.seek(0)
        image_rows = csv.DictReader(master)
        movie_master = io.StringIO(newline="")
        movie_writer = csv.DictWriter(movie_master, fieldnames=image_rows.fieldnames)
        movie_writer.writeheader()
        for row in image_rows:
            if row.get("Content type") == "Image":
                row.update({"Content type": "Video", "Text / File location": local_video.name,
                            "Video autoplay": "Yes", "Video loop": "Yes", "Audio enable": "No"})
            movie_writer.writerow(row)
        client.post("/api/popup-config/import?filename=Movie.csv",
                    content=movie_master.getvalue().encode()).raise_for_status()
        sim("start")
        sim("popup", id=105)
        def playing():
            if any(s.sink.videoFrame().isValid() for s in view.popup_video.surfaces.values()):
                return True
            return evaluate(view, "(document.querySelector('#instruction video')?.currentTime || 0) > 0")
        wait_until(playing, "Configured video did not produce a frame")
        sim("stop")
        wait_until(lambda: not view.popup_video.surfaces and evaluate(view, "!instruction.open"),
                   "Sequence OFF did not stop the video")


def main():
    output = Path("qa-results")
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "DASHBOARD_DATA": folder, "DASHBOARD_BOOTSTRAP_PASSWORD": "popup-native-check",
        "DASHBOARD_AUTO_COMMANDS": "0", "DASHBOARD_PROFILE": "seal-press-demo", "DASHBOARD_DB_BACKEND": "sqlite",
    }), socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=2))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        view = None
        try:
            deadline = time.monotonic() + 30
            while worker.is_alive() and not server.started and time.monotonic() < deadline:
                time.sleep(.05)
            assert server.started, "Isolated simulator did not start"
            qt = QApplication([])
            size = qt.primaryScreen().size()
            assert (size.width(), size.height()) == (1920, 1080), "Use the requested 1920 × 1080 display"
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                client.post("/api/login", json={"name": "admin", "password": "popup-native-check"}).raise_for_status()
                view = DesktopWindow(port)
                view.resize(1920, 1057)
                view.show()
                view.load(QUrl(f"http://127.0.0.1:{port}/"))
                wait_until(lambda: evaluate(view, "Boolean(document.getElementById('loginClientLogo')?.naturalWidth)"),
                           "Login did not finish loading")
                try:
                    check(view, client, output, Path(sys.argv[1]) if len(sys.argv) > 1 else None)
                except Exception:
                    print(view.url().path(), ascii(evaluate(view, """JSON.stringify({
                      login: document.getElementById('loginError')?.textContent,
                      health: document.getElementById('health')?.textContent,
                      instruction: document.getElementById('instruction')?.open,
                      error: document.getElementById('error')?.textContent
                    })""")), flush=True)
                    raise
                print("1920 x 1080 native instruction popup passed", flush=True)
        finally:
            if view is not None:
                view.hide()
                view.load(QUrl("about:blank"))
                wait_until(lambda: evaluate(view, "location.href === 'about:blank'"), "Page did not unload")
                wait_until(lambda: not server.server_state.connections or
                           all('websocket' not in type(c).__module__ for c in server.server_state.connections),
                           "Test WebSocket did not close")
            server.should_exit = True
            worker.join(timeout=10)


if __name__ == "__main__":
    main()
