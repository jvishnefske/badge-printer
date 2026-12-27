"""Run the badge printer on the real PyQt5 widgets, Qt's offscreen platform.

QtWebEngine (Chromium) can't start on a headless runner, so
``PyQt5.QtWebEngineWidgets`` is replaced by a QWidget-based view that "loads"
an SVG file and answers the few scripts the app runs: the page's HTML and the
``<text id=...>`` elements. Everything else is the real application code.
"""
import importlib.util
import os
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5 import QtCore, QtWidgets  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "badge-printer"
BLANK = "<html><head></head><body></body></html>"
SVG_NS = "{http://www.w3.org/2000/svg}"


class FakePage:
    def __init__(self, view):
        self.view = view
        self.scripts = []
        self.printed = []
        self.print_ok = True

    def runJavaScript(self, js, callback=None):
        self.scripts.append(js)
        if callback is not None:
            callback(self.view.answer(js))

    def print(self, printer, callback):
        self.printed.append(printer)
        callback(self.print_ok)


class FakeWebEngineView(QtWidgets.QWidget):
    loadFinished = QtCore.pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = FakePage(self)
        self.urls = []
        self.html = BLANK
        self.text_elements = []

    def page(self):
        return self._page

    def setUrl(self, url):
        self.urls.append(url)
        path = Path(url.toLocalFile())
        if path.is_file():
            self.html = path.read_text(encoding="utf-8")
            root = ET.fromstring(self.html)
            self.text_elements = [
                {"id": el.get("id"), "textContent": "".join(el.itertext())}
                for el in root.iter(SVG_NS + "text")
                if el.get("id")
            ]
        else:
            self.html = BLANK
            self.text_elements = []
        self.loadFinished.emit(True)

    def answer(self, js):
        if "outerHTML" in js:
            return self.html
        if "getElementsByTagName" in js:
            return [dict(element) for element in self.text_elements]
        return None


web_engine = types.ModuleType("PyQt5.QtWebEngineWidgets")
web_engine.QWebEngineView = FakeWebEngineView
sys.modules["PyQt5.QtWebEngineWidgets"] = web_engine
import PyQt5  # noqa: E402

PyQt5.QtWebEngineWidgets = web_engine
sys.path.insert(0, str(APP_DIR))


def _load_app_module():
    spec = importlib.util.spec_from_file_location("badge_printer_app", APP_DIR / "__main__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


badge_printer = _load_app_module()


@pytest.fixture(scope="session")
def application():
    return badge_printer.BadgePrinterApp(["badge-printer"])


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """A working directory laid out like a deployment: templates/ and archive/."""
    (tmp_path / "templates").mkdir()
    for template in (ROOT / "templates").glob("*.svg"):
        (tmp_path / "templates" / template.name).write_bytes(template.read_bytes())
    for sub in ("captures", "badges"):
        (tmp_path / "archive" / sub).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def messages(monkeypatch):
    """Record message boxes instead of showing them."""
    shown = []

    class MessageBox:
        Accepted = QtWidgets.QMessageBox.Accepted

        @staticmethod
        def warning(parent, title, text):
            shown.append(("warning", title, text))

        @staticmethod
        def about(parent, title, text):
            shown.append(("about", title, text))

    monkeypatch.setattr(QtWidgets, "QMessageBox", MessageBox)
    return shown


def build(application, *args):
    """A fresh main window for these command-line arguments."""
    application.setUpMainWindow(["badge-printer", *args])
    return application


@pytest.fixture
def app(application, workdir, messages, monkeypatch):
    built = build(application)
    # No network in these tests: record entries instead of posting them
    # (tests/test_log.py drives the real logger against a local server).
    built.logged = []
    monkeypatch.setattr(built.entryLogger, "logEntry", built.logged.append)
    yield built
    application.qrTimer.stop()
    application.mainWindow.deleteLater()
    application.processEvents()


def wait_until(application, condition, timeout_ms=5000):
    timer = QtCore.QElapsedTimer()
    timer.start()
    while not condition():
        application.processEvents(QtCore.QEventLoop.AllEvents, 50)
        if timer.elapsed() > timeout_ms:
            raise AssertionError("timed out waiting for the condition")
