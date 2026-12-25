"""Digonto Sync - keeps the DigontoSync folder the same on this computer and your home server. PySide6 only."""
try:
    from digonto_i18n import tr as _t
except ImportError:  # pragma: no cover
    def _t(s):
        return s

import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import digonto_ui as ui
from synckit import __version__ as VERSION
from synckit import core

APP_NAME = "Digonto Sync"
SLUG = "digonto-sync"
INK, SOFT, LINE, PINK, AMBER = ui.INK, ui.SOFT, ui.LINE, ui.PINK, ui.AMBER
GREEN, GREY, RED = "#059669", "#9A8FB0", "#DC2626"

QSS = """
QFrame#card { border: 1px solid rgba(128,128,160,0.25); border-radius: 16px; }
QLabel#big { font-size: 22px; font-weight: 700; }
QLabel#sub { color: #9A8FB0; font-size: 13px; }
QLabel#sec { color: #9A8FB0; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
QLabel#val { font-size: 13px; font-weight: 600; }
QPushButton#big { border: none; border-radius: 12px; padding: 12px 26px; font-size: 15px; font-weight: 700; color: white;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #7B2A74, stop:1 #D8456A); }
QPushButton#big:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #8C3384, stop:1 #E5557A); }
QPushButton#big:disabled { background: #E9E3F0; color: #A79CB8; }
QProgressBar { border: none; border-radius: 4px; background: rgba(128,128,160,0.2); height: 8px; max-height: 8px; }
QProgressBar::chunk { border-radius: 4px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #7B2A74, stop:1 #D8456A); }
"""


def badge(kind, size=84):
    """status picture: a circle with two turning arrows (green = all good, amber = working, grey = off, red = problem)"""
    col = {"ok": GREEN, "busy": AMBER, "bad": RED}.get(kind, GREY)
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    halo = QColor(col)
    halo.setAlpha(40)
    p.setBrush(halo)
    p.drawEllipse(QRectF(0, 0, size, size))
    p.setBrush(QColor(col))
    m = size * 0.14
    p.drawEllipse(QRectF(m, m, size - 2 * m, size - 2 * m))
    s = size / 100
    pen = QPen(QColor("white"), 7 * s, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    r = QRectF(31 * s, 31 * s, 38 * s, 38 * s)
    p.drawArc(r, 20 * 16, 140 * 16)
    p.drawArc(r, 200 * 16, 140 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("white"))
    from PySide6.QtGui import QPolygonF
    p.drawPolygon(QPolygonF([QPointF(31 * s, 40 * s), QPointF(25 * s, 52 * s), QPointF(38 * s, 51 * s)]))
    p.drawPolygon(QPolygonF([QPointF(69 * s, 60 * s), QPointF(75 * s, 48 * s), QPointF(62 * s, 49 * s)]))
    p.end()
    return pm


def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


class Worker(QObject):
    done = Signal(object, object, object)
    say = Signal(str)

    def run(self, fn, cb):
        def go():
            try:
                self.done.emit(cb, fn(), None)
            except Exception as e:                       # shown to the user, never a crash
                self.done.emit(cb, None, e)
        threading.Thread(target=go, daemon=True).start()


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.icon = ui.app_icon(HERE, SLUG)
        self.setWindowIcon(self.icon)
        ui.fit_window(self, 780, 760)
        self.setMinimumSize(580, 560)
        self.w = Worker()
        self.w.done.connect(lambda cb, r, e: cb(r, e))
        self.w.say.connect(lambda t: self.progress.setText(t))
        self.st = {}
        self.busy = False
        self.build_menu()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.page_start())
        self.stack.addWidget(self.page_main())
        body = QWidget()
        body.setStyleSheet(QSS)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.stack)
        hd = ui.make_header(APP_NAME, "Your files on all your computers – kept on your own home server", self.icon, self.about)
        ui.wrap_with_header(self, hd, body)
        self.timer = QTimer(self, interval=3000, timeout=self.refresh)
        self.stack.setCurrentIndex(1 if core.settings().get("joined") else 0)
        self.refresh()
        self.timer.start()

    def build_menu(self):
        mb = self.menuBar()
        fm = mb.addMenu(_t("Sync"))
        fm.addAction(QAction(_t("Open the DigontoSync folder"), self, shortcut="Ctrl+O", triggered=self.open_folder))
        fm.addAction(QAction(_t("Sync now"), self, shortcut="F5", triggered=self.rescan))
        fm.addAction(QAction(_t("Pause / resume"), self, shortcut="Ctrl+P", triggered=self.pause))
        fm.addSeparator()
        fm.addAction(QAction(_t("Open the Sync panel on the server"), self, triggered=self.open_panel))
        fm.addAction(QAction(_t("Set up again …"), self, triggered=lambda: self.stack.setCurrentIndex(0)))
        fm.addAction(QAction(_t("Stop syncing on this computer …"), self, triggered=self.leave))
        fm.addSeparator()
        fm.addAction(QAction(_t("Exit"), self, shortcut="Ctrl+Q", triggered=self.close))
        hm = mb.addMenu(_t("Help"))
        hm.addAction(QAction(_t("About Digonto Sync"), self, triggered=self.about))

    def card(self):
        f = QFrame(objectName="card")
        v = QVBoxLayout(f)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        return f, v

    # ---------------------------------------------------------------- set up
    def page_start(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(40, 28, 40, 28)
        v.setSpacing(14)
        pic = QLabel(alignment=Qt.AlignCenter)
        pic.setPixmap(badge("off", 104))
        v.addWidget(pic)
        v.addWidget(QLabel(_t("Keep your files on all your computers"), objectName="big", alignment=Qt.AlignCenter))
        v.addWidget(QLabel("One folder, DigontoSync, stays the same on this computer and your home server – and through "
                           "the server on all your other computers. Your files never go to anyone else's cloud.",
                           objectName="sub", wordWrap=True, alignment=Qt.AlignCenter))
        f, cv = self.card()
        form = QFormLayout()
        form.setVerticalSpacing(10)
        s = core.settings()
        self.f_server = QLineEdit(s.get("server", ""), placeholderText="your hub: its home address (e.g. 192.168.1.10) or VPN address")
        self.f_folder = QLineEdit(s.get("folder", ""))
        pick = QPushButton(_t("Choose …"), objectName="dgPlain")
        pick.clicked.connect(self.pick_folder)
        fr = QHBoxLayout()
        fr.addWidget(self.f_folder, 1)
        fr.addWidget(pick)
        form.addRow("Your hub", self.f_server)
        form.addRow("Folder here", fr)
        cv.addLayout(form)
        row = QHBoxLayout()
        self.progress = QLabel(objectName="sub", wordWrap=True)
        row.addWidget(self.progress, 1)
        self.go_btn = QPushButton(_t("Connect this computer"), objectName="big")
        self.go_btn.clicked.connect(self.join)
        row.addWidget(self.go_btn)
        cv.addLayout(row)
        v.addWidget(f)
        hint = QLabel("Away from home? Connect Digonto VPN first. After this, approve the computer once in the Sync panel "
                      "on your server.", objectName="sub", wordWrap=True, alignment=Qt.AlignCenter)
        v.addWidget(hint)
        if not core.engine() and not (core.WIN or core.MAC):
            warn = QLabel(_t("⚠ The sync engine is missing: sudo apt install syncthing"), alignment=Qt.AlignCenter)
            warn.setStyleSheet("color:#B45309; font-weight:600;")
            v.addWidget(warn)
        v.addStretch(1)
        return w

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, _t("Folder to keep in sync"), self.f_folder.text() or os.path.expanduser("~"))
        if d:
            self.f_folder.setText(d)

    def join(self):
        folder = self.f_folder.text().strip() or os.path.join(os.path.expanduser("~"), "DigontoSync")
        server = self.f_server.text().strip()
        self.go_btn.setEnabled(False)

        def done(me, e):
            self.go_btn.setEnabled(True)
            if e:
                self.progress.setText("")
                return QMessageBox.warning(self, APP_NAME, str(e))
            self.progress.setText("")
            self.stack.setCurrentIndex(1)
            self.refresh()
            QMessageBox.information(self, APP_NAME, "This computer is connected.\n\nLast step: open the Sync panel on your "
                                    "server and press “Approve” for this computer. Syncing starts within a minute.")
            self.open_panel()
        self.w.run(lambda: core.join(server, folder, self.w.say.emit), done)

    # ---------------------------------------------------------------- main
    def page_main(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(36, 24, 36, 24)
        v.setSpacing(14)
        f, cv = self.card()
        top = QHBoxLayout()
        self.pic = QLabel()
        top.addWidget(self.pic)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addStretch(1)
        self.title = QLabel(objectName="big")
        self.subt = QLabel(objectName="sub", wordWrap=True)
        col.addWidget(self.title)
        col.addWidget(self.subt)
        col.addStretch(1)
        top.addLayout(col, 1)
        ob = QPushButton(_t("Open folder"), objectName="big")
        ob.clicked.connect(self.open_folder)
        top.addWidget(ob, 0, Qt.AlignVCenter)
        cv.addLayout(top)
        self.bar = QProgressBar(textVisible=False, maximum=100)
        cv.addWidget(self.bar)
        btns = QHBoxLayout()
        self.b_pause = QPushButton(_t("Pause"), objectName="dgPlain")
        self.b_pause.clicked.connect(self.pause)
        b_now = QPushButton(_t("Sync now"), objectName="dgPlain")
        b_now.clicked.connect(self.rescan)
        self.b_panel = QPushButton(_t("Approve on the server …"), objectName="dgPlain")
        self.b_panel.clicked.connect(self.open_panel)
        for b in (self.b_pause, b_now, self.b_panel):
            btns.addWidget(b)
        btns.addStretch(1)
        cv.addLayout(btns)
        v.addWidget(f)

        f2, c2 = self.card()
        c2.addWidget(QLabel(_t("THIS COMPUTER"), objectName="sec"))
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        self.v_folder, self.v_size, self.v_conn, self.v_id = (QLabel(objectName="val") for _ in range(4))
        for x in (self.v_folder, self.v_id):
            x.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.v_id.setWordWrap(True)
        form.addRow(QLabel(_t("Folder"), objectName="sub"), self.v_folder)
        form.addRow(QLabel(_t("In it"), objectName="sub"), self.v_size)
        form.addRow(QLabel(_t("Your hub"), objectName="sub"), self.v_conn)
        form.addRow(QLabel(_t("Device ID"), objectName="sub"), self.v_id)
        c2.addLayout(form)
        v.addWidget(f2)

        f3, c3 = self.card()
        c3.addWidget(QLabel(_t("LATEST CHANGES"), objectName="sec"))
        self.tab = QTableWidget(0, 3)
        self.tab.setHorizontalHeaderLabels(["When", "File", "Where"])
        self.tab.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tab.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tab.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tab.verticalHeader().hide()
        self.tab.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tab.setShowGrid(False)
        self.tab.setMinimumHeight(190)
        self.tab.cellDoubleClicked.connect(self.open_change)
        c3.addWidget(self.tab)
        v.addWidget(f3, 1)
        return w

    def refresh(self):
        if not self.isVisible() and self.st:
            return
        if self.stack.currentIndex() != 1 or self.busy:
            return
        self.busy = True

        def get():
            return core.status(), core.recent()

        def done(r, e):
            self.busy = False
            if e:
                return
            self.st, rec = r
            self.draw(rec)
        self.w.run(get, done)

    def draw(self, rec):
        s = self.st
        if not s.get("joined"):
            self.stack.setCurrentIndex(0)
            return
        if not s.get("running"):
            kind, t, sub = "bad", "Sync engine stopped", "It starts with the computer. Use “Sync now” to start it again."
        elif s.get("paused"):
            kind, t, sub = "off", "Paused", "Nothing is synced until you resume."
        elif not s.get("connected"):
            kind, t, sub = "off", "Waiting for the home server", ("New here? Approve this computer in the Sync panel on the "
                                                                    "server. Away from home? Connect Digonto VPN.")
        elif s.get("errors"):
            kind, t, sub = "bad", f"{s['errors']} file(s) can't be synced", "Open the Sync panel on the server for details."
        elif s.get("state") in ("syncing", "sync-preparing", "scanning") or s.get("need") or (s.get("server_pct") or 100) < 100:
            left = human(s.get("need", 0))
            kind, t, sub = "busy", f"Syncing … {min(s.get('pct', 0), s.get('server_pct') or 100)} %", \
                f"{s.get('need_files', 0)} file(s), {left} still to fetch" if s.get("need") else "Sending your changes to the server"
        else:
            kind, t, sub = "ok", "Up to date", "This folder is the same here and on your home server."
        self.pic.setPixmap(badge(kind, 84))
        self.title.setText(t)
        self.subt.setText(sub)
        self.bar.setValue(min(s.get("pct", 0), s.get("server_pct") or 100) if s.get("connected") else 0)
        self.bar.setVisible(kind == "busy")
        self.b_pause.setText(_t("Resume") if s.get("paused") else "Pause")
        self.b_panel.setVisible(not s.get("connected"))
        self.v_folder.setText(s.get("folder", ""))
        self.v_size.setText(f"{s.get('files', 0)} file{'' if s.get('files') == 1 else 's'}, {human(s.get('bytes', 0))}" if s.get("running") else "–")
        a = s.get("address", "")
        cs = core.settings()
        where = "at home" if cs.get("lan") and a.startswith(cs["lan"] + ":") else "over the VPN" if cs.get("vpn") and a.startswith(cs["vpn"] + ":") else ""
        self.v_conn.setText(f"connected {where} ({a})" if s.get("connected") else f"not connected – {cs.get('server', '')}")
        self.v_id.setText(s.get("me", ""))
        self.tab.setRowCount(len(rec))
        for r, (when, act, path, src) in enumerate(rec):
            for c, val in enumerate((when[5:16], f"{path}  ·  {act}", src)):
                it = QTableWidgetItem(val)
                if c == 1:
                    it.setData(Qt.UserRole, path)
                self.tab.setItem(r, c, it)

    # ---------------------------------------------------------------- actions
    def open_folder(self):
        f = core.settings().get("folder")
        if f:
            os.makedirs(f, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(f))

    def open_change(self, row, _col):
        it = self.tab.item(row, 1)
        f = core.settings().get("folder", "")
        if it and f:
            pth = os.path.join(f, it.data(Qt.UserRole))
            QDesktopServices.openUrl(QUrl.fromLocalFile(pth if os.path.exists(pth) else os.path.dirname(pth)))

    def open_panel(self):
        QDesktopServices.openUrl(QUrl(core.panel_url()))

    def act(self, fn, msg):
        def done(r, e):
            if e:
                QMessageBox.warning(self, APP_NAME, str(e))
            else:
                toast(self, msg)
            self.refresh()
        self.w.run(fn, done)

    def pause(self):
        on = not self.st.get("paused")
        self.act(lambda: core.pause(on), "Paused" if on else "Syncing again")

    def rescan(self):
        def go():
            if not core.running():
                core.start_engine(core.apikey())
                core.wait_running(20)
            core.rescan()
        self.act(go, "Checking the folder now")

    def leave(self):
        if QMessageBox.question(self, APP_NAME, "Stop syncing on this computer?\n\nYour files stay in the folder here and "
                                "on the server; they are just no longer kept the same.") != QMessageBox.Yes:
            return
        self.act(core.remove_service, "Stopped on this computer")
        self.stack.setCurrentIndex(0)

    def about(self):
        html = ("<p>Keeps the DigontoSync folder the same on this computer and your own home server – and through it on "
                "all your computers. Private: no public relays or discovery, only your server (at home over the home "
                "network, away over Digonto VPN).</p><p>Sync engine: Syncthing (open source).</p>")
        fr = getattr(ui, "_dg_frame", None)
        if fr is not None and hasattr(fr, "about_window"):
            fr.about_window(self, APP_NAME, VERSION, html, self.icon)
        else:
            QMessageBox.about(self, f"About {APP_NAME}", f"<h3>{APP_NAME} {VERSION}</h3>" + html)


def toast(win, text):
    t = getattr(win, "_toast_l", None)
    if t is None:
        t = win._toast_l = QLabel(win)
        t.setStyleSheet("background:#2A1241; color:white; padding:8px 16px; border-radius:10px; font-weight:600;")
    t.setText(text)
    t.adjustSize()
    t.move((win.width() - t.width()) // 2, win.height() - t.height() - 28)
    t.show()
    t.raise_()
    QTimer.singleShot(2600, t.hide)


def main():
    if "--version" in sys.argv:
        print(VERSION)
        return
    ui.mac_app_name(APP_NAME)
    app = QApplication(sys.argv)
    if ui.forward_to_running(SLUG, []):
        os._exit(0)
    ui.setup_app(app, APP_NAME, SLUG, ui.app_icon(HERE, SLUG))
    w = Main()
    w.show()
    ui.serve_single(SLUG, w, lambda p: w)
    rc = app.exec()
    os._exit(rc)


if __name__ == "__main__":
    main()
