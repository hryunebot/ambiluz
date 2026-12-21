"""Exercise the color review panel with synthetic measurements in an isolated Qt app."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_video_report_offscreen():
    pytest.importorskip("PySide6")
    # A preceding test can own a non-GUI QCoreApplication.
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())], cwd=ROOT,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=45,
        capture_output=True, encoding="utf8", errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    from ambiluz import calibration, gui, i18n
    from ambiluz.video_report import VideoReport

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    original = calibration.normalize({"red": [11, -9, 4], "gray": [4, 0, 1], "blue": [-9, 12, 2]})
    draft = deepcopy(original)
    draft.update(red=[17, -13, -4], blue=[-12, 20, 4], gray=[-2, 8, 7])
    rows = [dict(key=k, screen=list(rgb), wall=[33, 44, 55], error=1.,
                 usable=True, adjusted=k in ("red", "blue")) for k, rgb in calibration.ANCHORS.items()]
    by_key = {r["key"]: r for r in rows}
    by_key["red"].update(error=18.5)
    by_key["blue"].update(error=12.5)
    by_key["gray"].update(usable=False, adjusted=True, error=98.)
    report = dict(draft=draft, error=7., start=.1, warnings=[], rows=rows)
    prior = dict(error=11., rows=[dict(key="blue", error=2., usable=False),
                                  dict(key="red", error=26.), dict(key="gray", error=22.)])
    untouched = deepcopy((original, report, prior))
    for lang in ("ru", "uk", "en"):
        i18n.set_lang(lang)
        w = VideoReport()
        assert w.selected_key() is None and w.selected_profile() == calibration.normalize({})
        notifications = []
        w.selectionChanged.connect(lambda: notifications.append(w.selected_key()))
        w.resize(780, 340)
        w.show()
        w.set_report(report, original)
        app.processEvents()
        table = w.table
        assert notifications == ["red"]
        assert table.columnCount() == 4 and "→" not in w.summary.text()
        assert table.rowCount() == 15 and table.item(0, 3).text() == "18.5"
        assert table.item(14, 3).text() == "—" and not w._checked(14)
        assert w.count.text() == "2 / 15"
        expected = deepcopy(original)
        expected.update(red=draft["red"], blue=draft["blue"])
        assert w.selected_profile() == expected
        copy = w.selected_profile()
        copy["red"][0] = -100
        assert w.selected_profile() == expected
        image = QImage(table.viewport().size(), QImage.Format_RGB32)
        table.viewport().render(image)
        for column, rgb in ((1, [255, 0, 0]), (2, [33, 44, 55])):
            center = table.visualItemRect(table.item(0, column)).center()
            assert image.pixelColor(center).getRgb()[:3] == tuple(rgb)
        assert [x.value() for x in w.spins] == [6, -4, -8]
        assert w.spins[0].text() == "+6"
        w.strength.setValue(50)
        assert w.selected_profile()["red"] == [14, -11, 0]
        QTest.mouseClick(w.warm, Qt.LeftButton)
        assert w.selected_profile()["red"] == [17, -11, -3]
        assert not w.strength.isEnabled()
        QTest.mouseClick(w.cool, Qt.LeftButton)
        assert w.selected_profile()["red"] == [14, -11, 0]
        w.spins[0].setValue(150)
        assert w.selected_profile()["red"][0] == 100
        w.sliders[2].setValue(-104)
        assert w.selected_profile()["red"][2] == -100
        w.reset.click()
        assert w.strength.value() == 100 and w.strength.isEnabled()
        assert w.selected_profile() == expected
        assert table.item(0, 3).text() == "18.5"
        w.none_button.click()
        assert w.selected_profile() == original
        # Check the actual checkbox area by mouse, without changing the editor.
        rect = table.visualItemRect(table.item(0, 0))
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=QPoint(rect.left()+9, rect.center().y()))
        assert w.selected_profile()["red"] == draft["red"]
        assert w.selected_profile()["blue"] == original["blue"]
        w.all_button.click()
        assert w.count.text() == "15 / 15" and w.selected_profile() == expected
        w.auto_button.click()
        assert w.count.text() == "2 / 15"
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(table.item(1, 1)).center())
        assert notifications[-1] == w.selected_key() == "blue"
        w.include.click()
        assert w.selected_profile()["blue"] == original["blue"]
        w.spins[0].setValue(4)
        assert w.selected_profile()["blue"] == [-5, 20, 4]
        assert w.selected_profile()["red"] == draft["red"]
        table.setCurrentCell(14, 0)
        assert w.selected_key() == "gray"
        w.cool.click()
        assert w.selected_profile()["gray"] == [1, 0, 4]
        w.reset.click()
        assert w.selected_profile()["gray"] == original["gray"]
        w.set_report(report, original, prior)
        app.processEvents()
        assert table.columnCount() == 5 and "11.0 → 7.0" in w.summary.text()
        assert [table.item(0, col).text() for col in (3, 4)] == ["26.0", "18.5"]
        assert [table.item(1, col).text() for col in (3, 4)] == ["—", "12.5"]
        assert [table.item(14, col).text() for col in (3, 4)] == ["—", "—"]
        assert w.selected_profile() == expected
        for row in (0, 8, 14):
            table.setCurrentCell(row, 0)
            app.processEvents()
            assert w.width() <= 780 and w.height() <= 340
            assert table.horizontalScrollBar().maximum() == 0
            for widget in w.findChildren(QLabel) + w.findChildren(QPushButton):
                if widget.isVisible():
                    assert widget.width() >= widget.minimumSizeHint().width(), (lang, widget.text())
                    assert widget.height() >= widget.minimumSizeHint().height(), (lang, widget.text())
        # Three independent roundings at 75% would add an unwanted point.
        safe = deepcopy(report)
        safe["draft"]["red"] = [8, -8, 6]
        w.set_report(safe, original)
        for pct in range(101):
            w.strength.setValue(pct)
            actual = w.selected_profile()["red"]
            assert sum(actual) <= sum(original["red"])
            for x, a, b in zip(actual, original["red"], safe["draft"]["red"]):
                assert min(a, b) <= x <= max(a, b)
        assert w.selected_profile()["red"] == safe["draft"]["red"]
        w.set_report({}, original)
        assert w.selected_key() is None and w.selected_profile() == original
        assert not w.editor.isEnabled() and "→" not in w.summary.text()
        assert (original, report, prior) == untouched
        w.close()
        w.deleteLater()


if __name__ == "__main__":
    _exercise()
