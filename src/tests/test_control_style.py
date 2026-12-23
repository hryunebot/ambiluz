"""QSS checks on isolated offscreen widgets. No app window or device is started."""
import os
from pathlib import Path
import subprocess
import sys


def _exercise(scale):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QSpinBox,
        QStyle, QStyleOptionButton, QStyleOptionComboBox, QStyleOptionSpinBox, QWidget,
    )
    from ambiluz.control_style import control_style
    from ambiluz.gui import STYLE, dark_palette

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    assert control_style() in STYLE, "The app must include the shared control stylesheet"
    app.setStyleSheet(STYLE)
    page = QWidget()
    page.setObjectName("central")
    # Simulate dialog-local overrides used by the settings and setup forms.
    page.setStyleSheet("QSpinBox:disabled { color: #9297ac; } QLabel#stage { color: #edeaff; }")
    grid = QGridLayout(page)
    integer, decimal, combo, check = QSpinBox(), QDoubleSpinBox(), QComboBox(), QCheckBox("LED")
    integer.setRange(-100, 100)
    integer.setSuffix(" %")
    integer.setAlignment(Qt.AlignRight)
    decimal.setRange(.5, 3.)
    decimal.setDecimals(1)
    decimal.setSingleStep(.1)
    decimal.setValue(1.)
    combo.addItems(["Кино", "Аниме"])
    for column, control in enumerate((integer, decimal, combo, check)):
        grid.addWidget(control, 0, column)
    page.show()
    app.processEvents()
    assert abs(page.devicePixelRatioF() - scale) < .01

    def click(w, rect):
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, rect.center())
        app.processEvents()

    def pixels(w, rect):
        # Grab only this test widget's own paint output on the offscreen plugin.
        img = w.grab(rect).toImage()
        return [(x, y, min(img.pixelColor(x, y).getRgb()[:3]))
                for y in range(img.height()) for x in range(img.width())]

    def arrow(w, rect, up, enabled=True):
        assert rect.width() >= 24 and rect.height() >= 15, rect
        values = pixels(w, rect.adjusted(2, 1, -2, -1))
        if not enabled:
            peak = max(v for x,y,v in values)
            assert 96 <= peak < 190, ("muted arrow", peak)
            return
        bright = [(x,y) for x,y,v in values if v >= 195]
        assert len(bright) >= 12*scale*scale, ("missing arrow", len(bright))
        x0 = min(x for x,y in bright)
        x1 = max(x for x,y in bright)
        assert x1 - x0 >= 8 * scale
        def height(xs):
            return sum(xs) / len(xs)
        middle = (x0+x1)/2
        centre = height([y for x,y in bright if abs(x-middle) <= 1.5*scale])
        wings = height([y for x,y in bright if abs(x-middle) >= 3.5*scale])
        assert (wings-centre if up else centre-wings) > scale, (centre, wings)

    for spin in (integer, decimal):
        opt = QStyleOptionSpinBox()
        spin.initStyleOption(opt)
        rect = spin.style().subControlRect
        up = rect(QStyle.CC_SpinBox, opt, QStyle.SC_SpinBoxUp, spin)
        down = rect(QStyle.CC_SpinBox, opt, QStyle.SC_SpinBoxDown, spin)
        assert not up.intersects(down)
        arrow(spin, up, True)
        arrow(spin, down, False)
        start = spin.value()
        click(spin, up)
        assert abs(spin.value() - start - spin.singleStep()) < 1e-7
        click(spin, down)
        assert abs(spin.value() - start) < 1e-7
        spin.setValue(spin.minimum())
        click(spin, down)
        assert spin.value() == spin.minimum()
        arrow(spin, down, False, enabled=False)
        arrow(spin, up, True)
        click(spin, up)
        assert spin.value() > spin.minimum()
        spin.setValue(spin.maximum())
        click(spin, up)
        assert spin.value() == spin.maximum()
        arrow(spin, up, True, enabled=False)
        arrow(spin, down, False)
        click(spin, down)
        assert spin.value() < spin.maximum()
        spin.setDisabled(True)
        arrow(spin, up, True, enabled=False)
        arrow(spin, down, False, enabled=False)

    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    drop = combo.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxArrow, combo)
    arrow(combo, drop, False)
    click(combo, drop)
    view = combo.view()
    assert view.isVisible()
    item = view.visualRect(combo.model().index(1, 0)).intersected(view.viewport().rect())
    assert item.isValid()
    QTest.mouseMove(view.viewport(), item.center())
    click(view.viewport(), item)
    assert not view.isVisible() and combo.currentIndex() == 1
    combo.setDisabled(True)
    arrow(combo, drop, False, enabled=False)

    button = QStyleOptionButton()
    check.initStyleOption(button)
    mark = check.style().subElementRect(QStyle.SE_CheckBoxIndicator, button, check)
    click(check, mark)
    assert check.isChecked()
    assert sum(v > 210 for x,y,v in pixels(check, mark)) > 7*scale*scale
    click(check, mark)
    assert not check.isChecked()
    page.close()
    print("PASS", scale)


def test_controls_offscreen_at_desktop_scales():
    # Qt only reads its screen scale before QApplication is constructed.
    # Use a fresh child each time, even when the suite already has an app.
    for scale in ("1", "1.5"):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale,
                   QT_SCALE_FACTOR_ROUNDING_POLICY="PassThrough")
        env.pop("QT_SCREEN_SCALE_FACTORS", None)
        outcome = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), scale],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=35, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        assert outcome.returncode == 0, (scale, outcome.stdout, outcome.stderr)
        assert "PASS" in outcome.stdout


if __name__ == "__main__":
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        raise SystemExit("Run via pytest or explicitly select the offscreen Qt plugin.")
    _exercise(float(sys.argv[1]))
