"""CustomWidgets: the clickable viewfinder, Enter-to-submit line edit, and the SVG viewer."""
import base64

import pytest
from PyQt5 import QtCore, QtGui, QtWidgets

import CustomWidgets


@pytest.fixture
def window(application):
    widget = QtWidgets.QWidget()
    yield widget
    widget.deleteLater()


def key(code, text=""):
    return QtGui.QKeyEvent(QtCore.QEvent.KeyPress, code, QtCore.Qt.NoModifier, text)


def test_line_edit_emits_on_enter_and_return_only(window):
    edit = CustomWidgets.LineEditSubmitter(window)
    pressed = []
    edit.enterKeyPressed.connect(lambda: pressed.append(True))
    for code, text in ((QtCore.Qt.Key_A, "a"), (QtCore.Qt.Key_Return, "\r"), (QtCore.Qt.Key_Enter, "\r")):
        QtWidgets.QApplication.sendEvent(edit, key(code, text))
    assert pressed == [True, True]
    assert edit.text() == "a"


def test_viewfinder_emits_clicked_on_release(window):
    viewfinder = CustomWidgets.ClickableCameraViewfinder(window)
    clicks = []
    viewfinder.clicked.connect(lambda: clicks.append(True))
    press = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonPress, QtCore.QPointF(1, 1),
                              QtCore.Qt.LeftButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    release = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonRelease, QtCore.QPointF(1, 1),
                                QtCore.Qt.LeftButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(viewfinder, press)
    QtWidgets.QApplication.sendEvent(viewfinder, release)
    assert clicks == [True]


def test_viewer_only_reports_documents_that_have_content(window, tmp_path):
    viewer = CustomWidgets.WebViewer(window)
    ready = []
    viewer.documentReady.connect(ready.append)
    viewer.setUrl(QtCore.QUrl.fromLocalFile(str(tmp_path / "missing.svg")))
    assert ready == []
    svg = tmp_path / "badge.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text id="Name">N</text></svg>')
    viewer.setUrl(QtCore.QUrl.fromLocalFile(str(svg)))
    assert len(ready) == 1
    assert "@media screen" in viewer.page().scripts[-1]
    assert "\n" not in viewer._css


def test_viewer_scripts(window):
    viewer = CustomWidgets.WebViewer(window)
    results = []
    viewer.setText("Name", "Ada")
    viewer.setImage("photo", b"\x89PNG", "png", results.append)
    viewer.extractTags("text", ["textContent"], results.append)
    set_text, set_image, extract = viewer.page().scripts
    assert 'getElementById("Name")' in set_text
    assert '"Ada"' in set_text
    assert "data:image/png;base64," + base64.b64encode(b"\x89PNG").decode() in set_image
    assert "getElementsByTagName(\"text\")" in extract
    assert "['id', 'textContent']" in extract
    assert results == [None, []]
