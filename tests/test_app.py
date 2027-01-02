"""The badge printer's main window: templates, form, preview, capture, print, log."""
import os
import sys
import types
from pathlib import Path

import pytest
from PyQt5 import QtCore, QtGui, QtWidgets

from conftest import badge_printer, build, wait_until

CAPTURE = os.path.join("archive", "_capture.jpg")
JPEG = bytes.fromhex("ffd8ffe000104a464946") + b"\x00" * 16


def form_fields(app):
    layout = app.mainWindow.formLayout
    return {layout.labelForField(w).text().replace("&", ""): w.text() for w in app.templateElements}


def select_template(app, name):
    selector = app.mainWindow.templateSelector
    selector.setCurrentIndex(selector.findText(name))


def scripts(app):
    return app.mainWindow.preview.page().scripts


@pytest.fixture
def loaded(app):
    app.refreshTemplates()
    select_template(app, "member.svg")
    return app


# --- start-up -------------------------------------------------------------------------


def test_logging_is_on_by_default(app):
    assert isinstance(app.entryLogger, badge_printer.WebFormLogger)
    assert app.entryLogger.fallbackFile == os.path.join("archive", "log.txt")
    assert app.mainWindow.logButton is not None
    assert app.defaultTemplate is None


def test_disable_log_removes_the_log_controls(application, workdir, messages):
    app = build(application, "--disable-log", "--template", "guest.svg")
    assert app.entryLogger is None
    assert app.mainWindow.logButton is None
    assert app.mainWindow.actionLogOnly is None
    assert app.mainWindow.actionPrint.text() == "Print..."
    assert app.defaultTemplate == "guest.svg"
    app.refreshTemplates()
    assert app.mainWindow.templateSelector.currentText() == "guest.svg"
    assert "Guest of" in form_fields(app)


def test_start_up_shows_the_window_and_runs_the_event_loop(app, monkeypatch, messages):
    ran = []
    monkeypatch.setattr(app, "exec_", lambda: ran.append(True))
    app.doItNowDoItGood()
    assert ran == [True]
    assert app.mainWindow.isVisible()
    warnings = [text for kind, _title, text in messages if kind == "warning"]
    assert any("No cameras available" in text for text in warnings)
    assert any("No printers available" in text for text in warnings)


def test_about_and_quick_print_help(app, messages):
    app.mainWindow.actionAbout.trigger()
    app.mainWindow.actionQuickPrintHelp.trigger()
    assert [title for _kind, title, _text in messages] == [
        "MakeICT Badge Printer",
        "MakeICT Badge Printer - Quick Print Help",
    ]
    assert "GNU General Public License" in messages[0][2]


# --- templates and the form -----------------------------------------------------------


def test_templates_are_listed_with_custom_and_refresh_entries(app):
    app.refreshTemplates()
    selector = app.mainWindow.templateSelector
    items = [selector.itemText(i) for i in range(selector.count())]
    assert items[:3] == ["board-member.svg", "guest.svg", "member.svg"]
    assert items[-2:] == ["✎ Choose custom...", "⟳ Refresh templates"]
    assert selector.itemData(selector.count() - 2) is badge_printer.CHOOSE_CUSTOM
    assert selector.itemData(selector.count() - 1) is badge_printer.RELOAD


def test_missing_templates_directory_is_reported(app, workdir, messages):
    (workdir / "templates").rename(workdir / "elsewhere")
    app.refreshTemplates()
    assert messages[-1][2].startswith("Failed to load templates from")
    assert app.mainWindow.templateSelector.count() == 3


def test_loading_a_template_builds_the_form_from_its_text_fields(loaded):
    assert loaded.templateFilename == os.path.join("templates", "member.svg")
    url = loaded.mainWindow.preview.urls[-1]
    assert url.toLocalFile() == os.path.abspath(os.path.join("templates", "member.svg"))
    assert form_fields(loaded) == {"First name": "First Name", "Last name": "Last Name"}
    assert loaded.nameInputs == loaded.templateElements
    assert not loaded.mainWindow.preview.isHidden()
    assert any("<style>" in js for js in scripts(loaded))


def test_switching_templates_keeps_entered_values(loaded):
    first, last = loaded.templateElements
    first.setText("Ada")
    last.setText("Lovelace")
    select_template(loaded, "board-member.svg")
    loaded.processEvents()
    assert form_fields(loaded) == {"First name": "Ada", "Last name": "Lovelace", "Title": "Title"}


def test_a_date_field_gets_todays_date(loaded, workdir):
    svg = (workdir / "templates" / "member.svg").read_text(encoding="utf-8")
    dated = svg.replace('id="Last name"', 'id="Date"', 1)
    (workdir / "templates" / "dated.svg").write_text(dated, encoding="utf-8")
    loaded.loadTemplate("dated.svg")
    assert form_fields(loaded)["Date"] == badge_printer.time.strftime("%Y %B %d")


def test_choose_custom_and_refresh_entries(loaded, monkeypatch, workdir):
    custom = workdir / "templates" / "member.svg"
    chosen = []
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(
        getOpenFileName=lambda *args: chosen.append(args) or (str(custom), "")))
    selector = loaded.mainWindow.templateSelector
    selector.setCurrentIndex(selector.count() - 2)
    assert chosen
    assert loaded.templateFilename == os.path.join("templates", str(custom))
    selector.setCurrentIndex(selector.count() - 1)
    assert selector.itemText(0) == "board-member.svg"


def test_cancelled_template_dialog_changes_nothing(loaded, monkeypatch):
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(
        getOpenFileName=lambda *args: ("", "")))
    before = loaded.templateFilename
    loaded.mainWindow.actionLoadTemplate.trigger()
    assert loaded.templateFilename == before


# --- preview and QR -------------------------------------------------------------------


def test_typing_a_name_updates_preview_and_qr_link(loaded):
    first, last = loaded.templateElements
    first.setText("Grace Brewster")
    last.setText("Hopper")
    assert loaded.mainWindow.qrInput.text() == "https://makeict.org/wiki/User:Grace_Brewster_Hopper"
    assert any('getElementById("First name")' in js and "Grace Brewster" in js for js in scripts(loaded))
    first.setText("")
    last.setText("")
    assert loaded.mainWindow.qrInput.text() == "https://makeict.org/"
    assert loaded.makeFileFriendlyName() == "Anonymous_McNameface"
    assert loaded.makeFileFriendlyName(False) == ""


def test_qr_image_is_rendered_into_the_preview(loaded):
    loaded.mainWindow.qrInput.setText("https://makeict.org/")
    loaded.updateQRDisplay()
    js = scripts(loaded)[-1]
    assert 'getElementById("qr")' in js
    assert "data:image/png;base64,iVBORw0KGgo" in js


def test_qr_timer_redraws_the_code(loaded):
    loaded.mainWindow.qrInput.setText("https://example.org/x")
    wait_until(loaded, lambda: any('getElementById("qr")' in js for js in scripts(loaded)))


def test_test_qr_opens_the_link(loaded, monkeypatch):
    opened = []
    monkeypatch.setattr(badge_printer.webbrowser, "open", opened.append)
    loaded.mainWindow.qrInput.setText("https://makeict.org/")
    loaded.mainWindow.testQR.click()
    assert opened == ["https://makeict.org/"]


# --- saving and printing --------------------------------------------------------------


def test_save_a_copy_writes_the_svg_without_preview_css(loaded, workdir, monkeypatch):
    target = workdir / "copy"
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(
        getSaveFileName=lambda parent, title, name, filt: (str(target), "")))
    loaded.mainWindow.actionSaveACopy.trigger()
    saved = (workdir / "copy.svg").read_text(encoding="utf-8")
    assert 'id="First name"' in saved
    assert loaded.mainWindow.preview._css not in saved


def test_save_a_copy_can_be_cancelled(loaded, workdir, monkeypatch):
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(
        getSaveFileName=lambda *args: ("", "")))
    loaded.saveACopy()
    assert not list(workdir.glob("*.svg"))


class Popen:
    calls = []

    def __init__(self, args):
        Popen.calls.append(args)
        self.pid = 4242

    def wait(self):
        return 0


@pytest.fixture
def popen(monkeypatch):
    Popen.calls = []
    monkeypatch.setattr(badge_printer.subprocess, "Popen", Popen)
    return Popen.calls


def name_badge(app):
    first, last = app.templateElements
    first.setText("Ada")
    last.setText("Lovelace")


def test_quick_print_renders_with_inkscape_and_sends_to_lpr(loaded, workdir, popen):
    printer = badge_printer.QtPrintSupport.QPrinterInfo()
    name_badge(loaded)
    loaded.attemptPrint(printer)
    badge = workdir / "archive" / "badges" / "Ada_Lovelace.svg"
    assert badge.is_file()
    render, send = popen
    assert render[:2] == ["inkscape", "-P"]
    assert render[2].endswith(".ps")
    assert render[3] == os.path.join("archive", "badges", "Ada_Lovelace.svg")
    assert send == ["lpr", "-P", printer.printerName(), render[2]]
    assert not os.path.exists(render[2])
    assert loaded.logged == [{"First name": "Ada", "Last name": "Lovelace"}]
    assert loaded.mainWindow.statusBar().currentMessage() == "Images saved!"


def test_print_moves_the_captured_photo_into_the_archive(loaded, workdir, popen, monkeypatch):
    (workdir / CAPTURE).write_bytes(JPEG)
    name_badge(loaded)
    loaded.mainWindow.actionUseInkscape.setChecked(True)
    monkey_wmctrl = []
    monkeypatch.setattr(badge_printer.subprocess, "getoutput", lambda cmd: monkey_wmctrl.append(cmd) or "0x01")
    loaded.attemptPrint()
    assert (workdir / "archive" / "captures" / "Ada_Lovelace.jpg").read_bytes() == JPEG
    assert not (workdir / CAPTURE).exists()
    assert popen[0][:4] == ["inkscape", "--verb", "FilePrint", "--verb"]
    assert popen[1] == ["xdotool", "windowunmap", "0x01"]
    assert "4242" in monkey_wmctrl[0]


class PrintDialog:
    result = QtWidgets.QDialog.Accepted

    def __init__(self, printer, parent):
        self.printer = printer

    def exec_(self):
        return PrintDialog.result


@pytest.mark.parametrize("ok", [True, False])
def test_system_print_dialog_when_inkscape_is_missing(loaded, monkeypatch, ok):
    def no_inkscape(args):
        raise FileNotFoundError("inkscape")

    monkeypatch.setattr(badge_printer.subprocess, "Popen", no_inkscape)
    monkeypatch.setattr(badge_printer.QtPrintSupport, "QPrintDialog", PrintDialog)
    loaded.mainWindow.actionUseInkscape.setChecked(True)
    loaded.mainWindow.preview.page().print_ok = ok
    monkeypatch.setattr(PrintDialog, "result", QtWidgets.QDialog.Accepted)
    shown = []
    loaded.mainWindow.statusBar().messageChanged.connect(shown.append)
    loaded.attemptPrint()
    assert len(loaded.mainWindow.preview.page().printed) == 1
    expected = "Printing done!" if ok else "Printing failed :("
    assert shown[:4] == [
        "Printing via Inkscape...",
        "Inkscape failed, printing via system...",
        "Printing...",
        expected,
    ]


def test_cancelling_the_print_dialog_prints_nothing(loaded, monkeypatch):
    monkeypatch.setattr(badge_printer.QtPrintSupport, "QPrintDialog", PrintDialog)
    monkeypatch.setattr(PrintDialog, "result", QtWidgets.QDialog.Rejected)
    loaded.attemptPrint()
    assert loaded.mainWindow.preview.page().printed == []


def test_inkscape_window_lookup_failure_is_ignored(loaded, popen, monkeypatch):
    def broken(cmd):
        raise OSError("no wmctrl")

    monkeypatch.setattr(badge_printer.subprocess, "getoutput", broken)
    assert loaded._launchInkscapeToPrint("badge.svg") is True


def test_quick_print_button_uses_the_selected_printer(loaded, monkeypatch):
    printed = []
    monkeypatch.setattr(loaded, "attemptPrint", printed.append)
    loaded.mainWindow.quickPrintSelector.addItem("Label printer", "printer-1")
    loaded.mainWindow.quickPrint.click()
    wait_until(loaded, lambda: printed)
    assert printed == ["printer-1"]


def test_enter_in_a_form_field_quick_prints(loaded, monkeypatch):
    printed = []
    monkeypatch.setattr(loaded, "quickPrint", lambda: printed.append(True))
    # Re-load so the new fields connect to the patched quickPrint.
    loaded.loadTemplate("member.svg")
    field = loaded.templateElements[0]
    QtWidgets.QApplication.sendEvent(
        field, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Return, QtCore.Qt.NoModifier))
    assert printed == [True]


# --- printers and cameras -------------------------------------------------------------


class PrinterInfo:
    def __init__(self, name, default=False):
        self._name = name
        self._default = default

    def printerName(self):
        return self._name

    def isDefault(self):
        return self._default


def test_printers_are_listed_with_the_default_selected(loaded, monkeypatch):
    printers = [PrinterInfo("Office"), PrinterInfo("Badges", default=True)]
    monkeypatch.setattr(badge_printer, "QtPrintSupport", types.SimpleNamespace(
        QPrinterInfo=types.SimpleNamespace(availablePrinters=lambda: printers)))
    loaded.refreshPrinters()
    selector = loaded.mainWindow.quickPrintSelector
    assert [selector.itemText(i) for i in range(selector.count())] == ["Office", "Badges", "⟳ Refresh"]
    assert selector.currentText() == "Badges"
    assert loaded.mainWindow.quickPrint.isEnabled()
    selector.setCurrentIndex(2)
    assert selector.currentText() == "Badges"


class Signal(QtCore.QObject):
    statusChanged = QtCore.pyqtSignal(object)
    imageSaved = QtCore.pyqtSignal(int, str)


class FakeCamera(Signal):
    ActiveStatus = "active"
    made = []

    def __init__(self, info):
        super().__init__()
        self.info = info
        self.viewfinder = "unset"
        self.events = []
        self.resolution = None
        FakeCamera.made.append(self)

    def viewfinderSettings(self):
        return types.SimpleNamespace(setResolution=lambda w, h: setattr(self, "resolution", (w, h)))

    def setViewfinder(self, viewfinder):
        self.viewfinder = viewfinder

    def start(self):
        self.events.append("start")
        self.statusChanged.emit(FakeCamera.ActiveStatus)

    def stop(self):
        self.events.append("stop")


class FakeImageCapture(Signal):
    def __init__(self, camera):
        super().__init__()
        self.camera = camera

    def capture(self, filename):
        Path(filename).write_bytes(JPEG)
        self.imageSaved.emit(1, filename)


class CameraInfo:
    def __init__(self, name, device):
        self._name = name
        self._device = device

    def description(self):
        return self._name

    def deviceName(self):
        return self._device


@pytest.fixture
def cameras(monkeypatch):
    FakeCamera.made = []
    available = [CameraInfo("Front", "/dev/video0"), CameraInfo("Side", "/dev/video1")]
    monkeypatch.setattr(badge_printer, "QtMultimedia", types.SimpleNamespace(
        QCamera=FakeCamera,
        QCameraImageCapture=FakeImageCapture,
        QCameraInfo=types.SimpleNamespace(availableCameras=lambda: available),
    ))
    return available


def camera_actions(app):
    return [a for a in app.mainWindow.menuCameras.actions() if a.isCheckable()]


def test_cameras_are_listed_and_the_first_is_chosen(loaded, cameras):
    loaded.refreshCameras()
    actions = camera_actions(loaded)
    assert [a.text() for a in actions] == ["Front (/dev/video0)", "Side (/dev/video1)"]
    assert [a.isChecked() for a in actions] == [True, False]
    assert loaded.cameraInfo is cameras[0]
    actions[1].trigger()
    assert loaded.cameraInfo is cameras[1]
    loaded.refreshCameras()
    assert loaded.cameraInfo.deviceName() == "/dev/video1"
    assert [a.isChecked() for a in camera_actions(loaded)] == [False, True]


def test_capturing_a_photo_puts_it_on_the_badge(loaded, cameras, workdir):
    loaded.refreshCameras()
    tabs = loaded.mainWindow.previewTabs
    loaded.mainWindow.actionCapture.trigger()
    wait_until(loaded, lambda: tabs.currentWidget() is loaded.mainWindow.cameraTab)
    camera = FakeCamera.made[-1]
    assert camera.resolution == (640, 480)
    assert camera.viewfinder is loaded.mainWindow.cameraViewFinder
    loaded.mainWindow.actionCapture.trigger()
    assert camera.events == ["start", "stop"]
    assert (workdir / CAPTURE).read_bytes() == JPEG
    assert loaded.lastImage == os.path.abspath(CAPTURE)
    assert tabs.currentWidget() is loaded.mainWindow.badgePreviewTab
    assert any('getElementById("photo")' in js and "data:image/jpeg;base64," in js for js in scripts(loaded))


def test_clicking_the_viewfinder_takes_the_picture(loaded, cameras):
    loaded.refreshCameras()
    loaded.mainWindow.actionCapture.trigger()
    wait_until(loaded, lambda: loaded.mainWindow.previewTabs.currentWidget() is loaded.mainWindow.cameraTab)
    viewfinder = loaded.mainWindow.cameraViewFinder
    QtWidgets.QApplication.sendEvent(viewfinder, QtGui.QMouseEvent(
        QtCore.QEvent.MouseButtonRelease, QtCore.QPointF(1, 1), QtCore.Qt.LeftButton,
        QtCore.Qt.LeftButton, QtCore.Qt.NoModifier))
    assert FakeCamera.made[-1].events == ["start", "stop"]


def test_cancel_capture_returns_to_the_preview(loaded, cameras):
    loaded.refreshCameras()
    loaded.mainWindow.actionCapture.trigger()
    wait_until(loaded, lambda: loaded.mainWindow.previewTabs.currentWidget() is loaded.mainWindow.cameraTab)
    loaded.mainWindow.cancelCapture.click()
    assert FakeCamera.made[-1].events == ["start", "stop"]
    assert loaded.mainWindow.previewTabs.currentWidget() is loaded.mainWindow.badgePreviewTab


def test_switching_camera_while_capturing_restarts_with_the_new_one(loaded, cameras):
    loaded.refreshCameras()
    loaded.mainWindow.actionCapture.trigger()
    wait_until(loaded, lambda: loaded.mainWindow.previewTabs.currentWidget() is loaded.mainWindow.cameraTab)
    old = FakeCamera.made[-1]
    camera_actions(loaded)[1].trigger()
    assert old in loaded.cameraCollection
    assert old.viewfinder is None
    wait_until(loaded, lambda: len(FakeCamera.made) == 2 and FakeCamera.made[-1].events == ["start"])
    assert FakeCamera.made[-1].info is cameras[1]


def test_capture_without_a_camera_is_reported(loaded, messages, monkeypatch):
    monkeypatch.setattr(badge_printer, "QtMultimedia", types.SimpleNamespace(
        QCameraInfo=types.SimpleNamespace(availableCameras=lambda: [])))
    loaded.refreshCameras()
    loaded.captureToggle()
    assert messages[-1][2] == "No camera selected!"
    assert loaded.mainWindow.previewTabs.currentWidget() is loaded.mainWindow.badgePreviewTab


def test_camera_that_fails_to_start_is_reported(loaded, cameras, messages, monkeypatch):
    def broken(info):
        raise RuntimeError("busy")

    loaded.refreshCameras()
    monkeypatch.setattr(badge_printer.QtMultimedia, "QCamera", broken)
    loaded.captureToggle()
    assert messages[-1][2] == "Failed to initialize camera. :("


def test_import_image_from_a_file(loaded, workdir, monkeypatch):
    photo = workdir / "photo.jpg"
    photo.write_bytes(JPEG)
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(
        getOpenFileName=lambda *args: (str(photo), "")))
    loaded.mainWindow.actionImportImage.trigger()
    assert loaded.lastImage == str(photo)
    # The photo stays on the badge when the template is reloaded.
    loaded.loadTemplate("guest.svg")
    assert sum('getElementById("photo")' in js for js in scripts(loaded)) == 2


def test_import_image_cancelled(loaded, monkeypatch):
    monkeypatch.setattr(QtWidgets, "QFileDialog", types.SimpleNamespace(getOpenFileName=lambda *a: ("", "")))
    loaded.browseForImage()
    assert loaded.lastImage is None


# --- logging --------------------------------------------------------------------------


def test_log_only_sends_the_form(loaded):
    name_badge(loaded)
    loaded.mainWindow.actionLogOnly.trigger()
    assert loaded.logged == [{"First name": "Ada", "Last name": "Lovelace"}]
    assert loaded.mainWindow.statusBar().currentMessage() == "Logging entry..."


def test_log_results_show_in_the_status_bar(loaded):
    loaded.entryLogger.logComplete.emit(True, None)
    assert loaded.mainWindow.statusBar().currentMessage() == "Logging done!"
    loaded.entryLogger.logComplete.emit(False, "Exception: timeout")
    assert loaded.mainWindow.statusBar().currentMessage() == "Web logging failed. Exception: timeout"


def test_fallback_log_errors_are_raised(loaded):
    error = OSError("disk full")
    with pytest.raises(OSError) as raised:
        loaded._entryLogFallbackError(error)
    assert raised.value is error


def test_logging_disabled(application, workdir, messages, capsys):
    app = build(application, "--disable-log")
    app.addLogEntry()
    assert capsys.readouterr().out == "Logging disabled\n"


def test_exit_quits(loaded, monkeypatch):
    quit_calls = []
    monkeypatch.setattr(loaded, "quit", lambda: quit_calls.append(True))
    loaded.mainWindow.actionExit.trigger()
    assert quit_calls == [True]


# --- the exception hook ---------------------------------------------------------------


def test_keyboard_interrupt_goes_to_the_default_hook(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "__excepthook__", lambda *args: calls.append(args))
    badge_printer.handle_exception(None, KeyboardInterrupt, KeyboardInterrupt(), None)
    assert calls[0][0] is KeyboardInterrupt


@pytest.mark.parametrize(("message", "name"), [("", "This feature"), ("Export", 'The "Export" feature')])
def test_unfinished_features_get_a_friendly_warning(messages, message, name):
    try:
        raise NotImplementedError(message)
    except NotImplementedError as exc:
        badge_printer.handle_exception(None, NotImplementedError, exc, exc.__traceback__)
    assert messages[-1][1] == "Feature not ready"
    assert messages[-1][2].startswith(name + " isn't ready yet.")


def test_other_errors_show_the_details(monkeypatch, capsys):
    shown = []

    class Dialog:
        def __init__(self, parent):
            self.fields = {}

        def setWindowTitle(self, title):
            self.fields["title"] = title

        def setText(self, text):
            self.fields["text"] = text

        def setDetailedText(self, text):
            self.fields["details"] = text

        def setModal(self, modal):
            self.fields["modal"] = modal

        def exec_(self):
            shown.append(self.fields)

    monkeypatch.setattr(QtWidgets, "QMessageBox", Dialog)
    try:
        raise ValueError("boom")
    except ValueError as exc:
        badge_printer.handle_exception(None, ValueError, exc, exc.__traceback__)
    assert shown[0]["title"] == "Error :("
    assert shown[0]["modal"] is True
    assert "Exception: boom" in shown[0]["details"]
    assert "Exception: boom" in capsys.readouterr().out


# --- clean-up on exit -------------------------------------------------------------------


def test_exit_removes_the_last_capture(workdir):
    (workdir / CAPTURE).write_bytes(JPEG)
    badge_printer.remove_capture()
    assert not (workdir / CAPTURE).exists()
    badge_printer.remove_capture()  # nothing captured: nothing to do


def test_a_capture_that_cannot_be_removed_is_left_alone(workdir, monkeypatch):
    (workdir / CAPTURE).write_bytes(JPEG)

    def refused(path):
        raise PermissionError(path)

    monkeypatch.setattr(badge_printer.os, "remove", refused)
    badge_printer.remove_capture()
    assert (workdir / CAPTURE).read_bytes() == JPEG
