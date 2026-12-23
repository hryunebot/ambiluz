"""Offline inspection of the rolling five seconds. No hardware or desktop imports."""
import os
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPainter, QColor, QPen
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QLabel, QSlider,
                               QHBoxLayout, QPushButton, QFileDialog, QSpinBox,
                               QPlainTextEdit, QMessageBox)
from .blink import _load
from .layout import Layout


class Trace:
    def __init__(self, file):
        kind, segments, cfg, self.rows = _load(file)
        self.layout = L = Layout(kind,segments,cfg["reverse"],cfg["offset"],placement=cfg.get("placement"))
        self.order = cfg["color_order"]
        self.input = np.zeros((len(self.rows),L.n,3),np.uint8)
        self.output = np.zeros_like(self.input)
        self.known = np.zeros((len(self.rows),L.n),bool)
        self.packets = []
        inv = [self.order.index(c) for c in "RGB"]
        for i,r in enumerate(self.rows):
            if r["zones"] is not None:
                self.input[i] = np.rint(np.clip(r["zones"][L.perm],0,255))
            else:
                self.input[i].fill(42)  # no sampling on a missing or repeated frame
            if i:
                self.output[i] = self.output[i-1]
                self.known[i] = self.known[i-1]
            n = r["sent"]
            if n:
                self.output[i,:n] = np.frombuffer(r["output"],np.uint8).reshape(-1,3)[:,inv]
                self.known[i,:n] = True
            if "packet" in r:
                expected = (b"Ada\x00"+n.to_bytes(2,"big")+r["output"]).hex()
                if expected != r["packet"]:
                    raise ValueError("Несовпадение заголовка или данных RGB")
            self.packets.append(r.get("packet",r["output"].hex()))
        self.delta = np.abs(np.diff(self.output.astype(np.int16),axis=0,prepend=self.output[:1])).max(axis=2)
        self.delta[1:][~self.known[:-1]]=0


class Plot(QWidget):
    point = Signal(int,int)
    def __init__(self):
        super().__init__()
        self.picture = None
        self.i = self.k = 0
        self.setMinimumHeight(70)
        self.setCursor(Qt.CrossCursor)

    def data(self, arr):
        h,w,_ = arr.shape
        self.picture = QImage(arr.data,w,h,arr.strides[0],QImage.Format_RGB888).copy()
        self.update()

    def paintEvent(self, event):
        if self.picture is None:
            return
        p = QPainter(self)
        p.drawImage(self.rect(), self.picture)
        x = round(self.width()*(self.k+.5)/self.picture.width())
        y = round(self.height()*(self.i+.5)/self.picture.height())
        p.setPen(QPen(QColor("#f4ff92"),1,Qt.DashLine))
        p.drawLine(0,y,self.width(),y)
        p.drawLine(x,0,x,self.height())
        p.end()

    def mousePressEvent(self,event):
        if self.picture is not None:
            self.point.emit(int(self.picture.height()*event.position().y()/self.height()),
                            int(self.picture.width()*event.position().x()/self.width()))
    mouseMoveEvent = mousePressEvent


class Viewer(QWidget):
    def __init__(self, demo):
        super().__init__()
        self.setWindowTitle("Ambiluz Prism   ·   Разбор мерцания")
        self.resize(930,700)
        self.trace = None
        box = QVBoxLayout(self)
        row = QHBoxLayout()
        box.addLayout(row)
        select = QPushButton("Открыть метку…")
        select.clicked.connect(self.select)
        row.addWidget(select)
        sample = QPushButton("Пример")
        sample.clicked.connect(lambda: self.load(demo))
        row.addWidget(sample)
        self.info = QLabel()
        row.addWidget(self.info,1)
        box.addWidget(QLabel("Слева направо — номера по кабелю. Сверху вниз — кадры. Щёлкните по нужному месту."))
        self.plots = []
        for title in ("01    Вход по зонам после гаммы     ·     серый ряд при отсутствии выборки",
                      "02    Выход после фильтров и калибровки     ·     цвета указаны в RGB"):
            box.addWidget(QLabel(title))
            plot = Plot()
            plot.point.connect(self.pick)
            self.plots.append(plot)
            box.addWidget(plot,1)
        controls = QHBoxLayout()
        self.time = QSlider(Qt.Horizontal)
        self.led = QSpinBox()
        self.led.setPrefix("LED  ")
        jump = QPushButton("Самый большой скачок")
        jump.clicked.connect(self.jump)
        controls.addWidget(self.time,1)
        controls.addWidget(self.led)
        controls.addWidget(jump)
        box.addLayout(controls)
        self.time.valueChanged.connect(self.detail)
        self.led.valueChanged.connect(self.detail)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.packet = QPlainTextEdit()
        self.packet.setReadOnly(True)
        self.packet.setMaximumHeight(74)
        box.addWidget(self.packet)
        box.addWidget(QLabel("Запись программы не подтверждает приём контроллером и свечение ленты."))
        self.load(demo)

    def select(self):
        folder = Path(__file__).resolve().parents[1]/"profile"/"blinks"
        path,_ = QFileDialog.getOpenFileName(self,"Открыть метку",str(folder),"Ambiluz (*.json)")
        if path:
            try:
                self.load(path)
            except (OSError, ValueError, TypeError, OverflowError, KeyError, IndexError, RecursionError):
                QMessageBox.warning(self,"Ambiluz Prism","Не удалось прочитать файл метки.")

    def load(self, file):
        data = Trace(file)
        self.trace = None
        self.time.setRange(0,len(data.rows)-1)
        self.led.setRange(1,data.layout.n)
        self.trace = data
        self.plots[0].data(data.input)
        self.plots[1].data(data.output)
        tag = "ИМИТАЦИЯ" if any(r.get("simulated") for r in data.rows) else "Метка"
        self.info.setTextFormat(Qt.PlainText)
        self.info.setText(f"   {tag}   ·   {Path(file).name}   ·   {len(data.rows)} кадров    {data.layout.n} LED")
        self.jump()

    def jump(self):
        self.pick(*np.unravel_index(self.trace.delta.argmax(),self.trace.delta.shape))

    def pick(self,i,k):
        self.time.setValue(int(i))
        self.led.setValue(int(k)+1)
        self.detail()

    def detail(self):
        d = self.trace
        if d is None:
            return
        i,k = self.time.value(), self.led.value()-1
        for plot in self.plots:
            plot.i,plot.k = i,k
            plot.update()
        r = d.rows[i]
        edge = ("слева","сверху","справа","снизу")[d.layout.side[d.layout.perm[k]]]
        source = str(d.input[i,k].tolist()) if r["zones"] is not None else "нет выборки"
        out = str(d.output[i,k].tolist()) if d.known[i,k] else "неизвестно"
        lat = r.get("submit_ms")
        stamp = f"{lat:.2f} мс" if type(lat) in (int,float) and 0<=lat<=1e6 else "—"
        self.summary.setText(
            f"Кадр {i+1}     {r['t']*1000:.1f} мс     Интервал {r['dt']*1000:.1f} мс     До записи {stamp}     "
            f"Смена фокуса {'да' if r['focus'] else 'нет'}     Область {r['area']} {r['crop']}\n"
            f"LED {k+1} {edge}     {source}  →  {out}     Δ {d.delta[i,k]}     Изменилось {np.count_nonzero(d.delta[i])} LED     "
            f"{r['mode']} / {str(r.get('stage','—'))[:24]}     Передано {r['sent']} LED ({d.order})")
        label = "Пакет Skydimo" if "packet" in r else "Данные каналов"
        self.packet.setPlainText(label+"   "+(d.packets[i] or "отправки не было"))


def main():
    check = "--self-check" in sys.argv
    if check:
        os.environ["QT_QPA_PLATFORM"]="offscreen"
    app=QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet("QWidget {background:#161e2b;color:#eef5ff;font:10pt 'Segoe UI'} QPushButton,QSpinBox {background:#294562;padding:6px;border-radius:5px} QPushButton:hover {background:#345d82} QPlainTextEdit {color:#95d9c4;font:10pt Consolas}")
    from .control_style import control_style
    app.setStyleSheet(app.styleSheet() + control_style())
    win=Viewer(Path(__file__).resolve().parents[2]/"bench"/"sample-blink.json")
    if check:
        win.pick(2,3)
        assert win.led.value()==4 and win.time.value()==2
        assert win.trace.output.shape[1:]==(93,3) and win.trace.delta.max()>0
        assert len(win.trace.packets[2])==570
        assert not win.grab().isNull()
        print("Viewer OK",len(win.trace.rows),"frames")
        return 0
    win.show()
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
