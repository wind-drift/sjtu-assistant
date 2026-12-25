"""Local desktop control panel. No web listener or remote administration."""

import json
import os
import re
import subprocess
import sys
from urllib.request import urlopen

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter, QDesktopServices
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QFrame,
    QLabel,
    QPushButton,
    QStackedWidget,
    QCheckBox,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QSystemTrayIcon,
    QMenu,
    QScrollArea,
    QDialog,
    QDialogButtonBox,
)
import cli
from common import STATE, VERSION, write
from resources_local import install_tunnel, tunnel_binary, install_ocr

REPO = "https://github.com/wind-drift/sjtu-assistant"
SITES = {
    "canvas": ("Canvas", "课程、作业、公告和课堂字幕"),
    "jw": ("教务网", "课表、考试安排和培养计划"),
    "shuiyuan": ("水源社区", "普通话题、回复和附件"),
    "jcourse": ("选课社区", "课程、教师和评价"),
}
INK = "#243144"
RED = "#AB293F"
ICONS = {
    "logo": "M3 8L12 3L21 8L12 13Z M6 11V16Q12 21 18 16V11 M21 8V15",
    "canvas": "M12 6Q8 3 3 5V19Q8 17 12 20Q16 17 21 19V5Q16 3 12 6V20",
    "jw": "M4 6H20V21H4Z M4 10H20 M8 3V8 M16 3V8 M8 14H10 M14 14H16 M8 17H10",
    "shuiyuan": "M4 4H20V17H11L5 21V17H4Z M8 9H16 M8 13H13",
    "jcourse": "M12 3L15 9L21 10L16.5 14L18 21L12 18L6 21L7.5 14L3 10L9 9Z",
    "link": "M10 13L14 9 M8 10L5 13A4 4 0 0 0 11 19L14 16 M10 8L13 5A4 4 0 0 1 19 11L16 14",
    "control": "M4 7H8M13 7H20 M4 17H12M17 17H20 M8 5H12V9H8Z M12 15H16V19H12Z",
    "cloud": "M7 18H17A4 4 0 1 0 17 10A6 6 0 0 0 5 11A3.6 3.6 0 0 0 7 18Z",
    "grid": "M4 4H10V10H4Z M14 4H20V10H14Z M4 14H10V20H4Z M14 14H20V20H14Z",
}


def icon(name, color=INK, bg="none", size=38):
    svg = f'<svg width="48" height="48" viewBox="0 0 32 32" xmlns="http://www.w3.org/2000/svg"><rect width="32" height="32" rx="9" fill="{bg}"/><path d="{ICONS[name]}" transform="translate(4 4)" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


STYLE = """
QWidget {color:#202e40;font-size:14px;background:transparent;}
QWidget#shell,QDialog,QMessageBox,QInputDialog,QMenu {background:#f6f7fa;}
QFrame#rail {background:white;border-right:1px solid #e4e7ec;}
QFrame#card {background:white;border-radius:13px;border:1px solid #e2e6ec;}
QLabel#title {font-size:25px;font-weight:700;}
QLabel#brand {font-size:19px;font-weight:700;}
QLabel#strong {font-size:16px;font-weight:600;}
QLabel#small {color:#627083;font-size:13px;}
QLabel#tag {background:#edf1f6;color:#536276;border-radius:10px;padding:3px 10px;font-size:12px;}
QLabel#tag[ok="yes"] {background:#e0f3eb;color:#116447;}
QLabel#tag[ok="no"] {background:#fff0dd;color:#935413;}
QPushButton {border:1px solid #d9dee7;background:white;padding:7px 14px;border-radius:8px;font-weight:500;}
QPushButton:hover {background:#f8f0f1;border-color:#d69ba4;}
QPushButton:pressed {background:#f1dde1;}
QPushButton:disabled {color:#98a2b3;background:#f2f4f7;}
QPushButton#primary {background:#ac2942;color:white;border:1px solid #ac2942;}
QPushButton#primary:hover {background:#901e34;}
QPushButton#nav {text-align:left;border:0;padding:11px 13px;}
QPushButton#nav:checked {background:#fcebf0;color:#a02139;font-weight:bold;}
QPushButton#flat {font-size:13px;color:#97273c;border:0;background:transparent;}
QPushButton#flat:hover {background:#f8e7eb;}
QLineEdit {border:1px solid #cad1dd;border-radius:6px;background:white;padding:9px;}
QCheckBox {spacing:8px;padding:4px 0;}
QCheckBox::indicator {width:16px;height:16px;background:white;border:1px solid #8796aa;border-radius:4px;}
QCheckBox::indicator:checked {background:#ab293f;border:2px solid #ab293f;image:url(CHECKICON);}
QCheckBox:hover {color:#a02139;}
QMenu::item {padding:8px 15px;}
QMenu::item:selected {background:#fcebf0;}
QScrollArea {border:0;}
"""


def label(text, style=""):
    w = QLabel(text)
    w.setObjectName(style)
    if style == "tag":
        w.setFixedHeight(26)
    w.setTextFormat(Qt.PlainText)
    return w


def button(text, fn, kind=""):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False: fn())
    return b


def pad(layout, x, y=None, gap=10):
    if y is None:
        y = x
    layout.setContentsMargins(x, y, x, y)
    layout.setSpacing(gap)
    return layout


def open_link(url):
    return QDesktopServices.openUrl(QUrl(url))


def check_update():
    with urlopen(
        "https://api.github.com/repos/wind-drift/sjtu-assistant/releases/latest",
        timeout=10,
    ) as response:
        tag = json.loads(response.read(512 * 1024))["tag_name"]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError()

    def version(s):
        return tuple(map(int, s.lstrip("v").split(".")))

    return tag if version(tag) > version(VERSION) else ""


def run_cli(*args):
    result = subprocess.run(
        [*cli.command()[:-1], *args],
        capture_output=True,
        timeout=240,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode and args[0] != "verify":
        raise RuntimeError()
    return result.stdout


def statuses():
    rows = {}
    for line in run_cli("verify").splitlines():
        key, _, msg = line.partition(" ")
        if key in SITES:
            rows[key] = (
                "授权有效"
                if msg == "授权有效"
                else ("需登录" if " login " in msg else "待复查")
            )
    if set(rows) != set(SITES):
        raise RuntimeError()
    return rows


class Job(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None
        self.success = False

    def run(self):
        try:
            self.result = self.fn()
            self.success = self.result is not False
        except (Exception, SystemExit):
            self.success = False
        finally:
            self.fn = None


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("shell")
        self.setWindowTitle("交大助手")
        self.setWindowIcon(icon("logo", "white", RED, 48))
        self.resize(960, 680)
        self.setMinimumSize(800, 540)
        self.active = None
        self.process = None
        self.tray = None
        self.last = {}
        main = pad(QHBoxLayout(self), 0, gap=0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(196)
        left = pad(QVBoxLayout(rail), 17, 26, 7)
        brand = QHBoxLayout()
        mark = label("")
        mark.setPixmap(self.windowIcon().pixmap(36, 36))
        brand.addWidget(mark)
        brand.addWidget(label("交大助手", "brand"), 1)
        left.addLayout(brand)
        left.addSpacing(28)
        main.addWidget(rail)
        body = pad(QVBoxLayout(), 28, 22, 10)
        main.addLayout(body, 1)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        self.notice = label("仅在本机授权。请勿将密码、密钥或验证码发到聊天。", "small")
        self.notice.setWordWrap(True)
        body.addWidget(self.notice)
        self.nav = []
        self.tags = {}
        for i, (name, symbol) in enumerate(
            [
                ("站点授权", "grid"),
                ("本机连接", "link"),
                ("ChatGPT", "cloud"),
                ("设置与检查", "control"),
            ]
        ):
            b = button("  " + name, lambda i=i: self.switch(i), "nav")
            b.setCheckable(True)
            b.setIcon(icon(symbol, size=24))
            b.setIconSize(QSize(23, 23))
            left.addWidget(b)
            self.nav.append(b)
        left.addStretch()
        left.addWidget(
            button(
                "使用指南  ↗", lambda: open_link(REPO + "/blob/main/GUIDE.md"), "flat"
            )
        )
        ver = label("个人只读版   v" + VERSION, "small")
        ver.setAlignment(Qt.AlignCenter)
        left.addWidget(ver)
        self.sites()
        self.local()
        self.chat()
        self.settings()
        self.switch(0)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray.setToolTip("交大助手")
            self.trayMenu = QMenu(self)
            self.trayMenu.addAction("打开交大助手", self.restore)
            self.trayMenu.addAction("退出并停止隧道", self.close)
            self.tray.setContextMenu(self.trayMenu)
            self.tray.activated.connect(
                lambda reason: (
                    self.restore() if reason == QSystemTrayIcon.Trigger else None
                )
            )
            self.tray.show()
            left.insertWidget(left.count() - 2, button("收起到托盘", self.hide))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)
        self.watch = QTimer(self)
        self.watch.timeout.connect(self.periodic)
        self.watch.start(60 * 60 * 1000)
        if self.updates.isChecked():
            QTimer.singleShot(900, self.update_version)
        if self.reminders.isChecked():
            QTimer.singleShot(16000, self.periodic)

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def switch(self, i):
        for n, b in enumerate(self.nav):
            b.setChecked(n == i)
        self.stack.setCurrentIndex(i)

    def page(self, title, note):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        scroll.setWidget(panel)
        layout = pad(QVBoxLayout(panel), 2, 2, 10)
        self.stack.addWidget(scroll)
        layout.addWidget(label(title, "title"))
        sub = label(note, "small")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(7)
        return layout

    def row(self, page, title, note, *actions, badge=None):
        frame = QFrame()
        frame.setObjectName("card")
        row = pad(QHBoxLayout(frame), 16, 14, 10)
        if badge:
            mark = label("")
            mark.setPixmap(icon(*badge).pixmap(38, 38))
            row.addWidget(mark)
        block = pad(QVBoxLayout(), 0, gap=4)
        block.addWidget(label(title, "strong"))
        sub = label(note, "small")
        sub.setWordWrap(True)
        block.addWidget(sub)
        row.addLayout(block, 1)
        for w in actions:
            row.addWidget(w)
        page.addWidget(frame)
        return sub

    def sites(self):
        page = self.page("站点授权", "按需连接自己的账号。未授权的站点不影响其他查询。")
        palette = [
            ("#B73343", "#FCEBEC"),
            ("#315FA5", "#E7EFFD"),
            ("#007879", "#DEF5F2"),
            ("#96551A", "#FFF0DB"),
        ]
        for i, (key, (title, note)) in enumerate(SITES.items()):
            tag = label("未检查", "tag")
            self.tags[key] = tag
            self.row(
                page,
                title,
                note,
                tag,
                button("登录" if i < 2 else "授权", lambda key=key: self.login(key)),
                badge=(key, *palette[i]),
            )
        self.remember = QCheckBox("在这台私人电脑上复用 jAccount 会话")
        self.remember.setChecked((STATE / "remember").is_file())
        self.remember.clicked.connect(self.change_remember)
        page.addWidget(self.remember)
        bar = QHBoxLayout()
        bar.addWidget(
            button("登录 Canvas 和教务网", lambda: self.login("both"), "primary")
        )
        bar.addWidget(button("在线检查四站", self.verify))
        bar.addStretch()
        bar.addWidget(button("清除授权", self.logout, "flat"))
        page.addLayout(bar)
        page.addStretch()

    def local(self):
        page = self.page("本机连接", "在同一台电脑上使用，无需建立 ChatGPT 隧道。")
        self.row(
            page,
            "Codex",
            "需要 Codex CLI。添加后请重新打开客户端。",
            button(
                "添加到 Codex",
                lambda: self.action(
                    "codex-add",
                    "已添加，请重启 Codex。",
                    "未添加，请检查 Codex CLI 或已有注册。",
                ),
                "primary",
            ),
        )
        self.row(
            page,
            "其他 MCP 客户端",
            "将生成的配置合并到客户端的 mcpServers 中。",
            button("复制配置", self.copy),
        )
        self.row(
            page,
            "移除注册",
            "仅移除此目录注册的 sjtu_community，保留本机授权。",
            button(
                "从 Codex 移除",
                lambda: self.confirm(
                    "移除 Codex 注册？",
                    lambda: self.action(
                        "codex-remove", "注册已移除。", "未找到本目录的注册。"
                    ),
                ),
            ),
        )
        page.addStretch()

    def chat(self):
        page = self.page(
            "连接 ChatGPT",
            "仅限本人使用。需具备个人隧道和添加应用的权限，查询结果会发送给所连接的客户端。",
        )
        self.row(
            page,
            "1   创建个人隧道",
            "在 OpenAI 平台创建隧道，准备 Tunnel ID 和运行密钥。",
            button(
                "隧道 ↗",
                lambda: open_link(
                    "https://platform.openai.com/settings/organization/tunnels"
                ),
            ),
            button(
                "密钥 ↗",
                lambda: open_link(
                    "https://platform.openai.com/settings/organization/api-keys"
                ),
            ),
        )
        self.profile = self.row(
            page,
            "2   在本机配置",
            "",
            button("配置", self.setup_tunnel, "primary"),
            button("清除", self.remove_tunnel),
        )
        self.toggle = button("启动", self.toggle_tunnel)
        self.state = self.row(
            page, "3   运行隧道", "仅在电脑在线且隧道运行时可远程访问。", self.toggle
        )
        self.row(
            page,
            "4   添加私人应用",
            "在 ChatGPT 选择刚创建的隧道和 main 通道，核对工具清单。",
            button(
                "应用设置 ↗",
                lambda: open_link("https://chatgpt.com/#settings/Connectors"),
            ),
        )
        page.addStretch()
        self.tick()

    def settings(self):
        page = self.page(
            "设置与检查", "桌面提醒和版本检查默认关闭。开启后仅在助手运行期间生效。"
        )
        self.row(
            page,
            "本机自检",
            "检查浏览器、中英文识别包和四个站点的工具接口。",
            button(
                "运行检查",
                lambda: self.task(
                    "检查本机环境",
                    lambda: run_cli("doctor"),
                    lambda s: QMessageBox.information(self, "环境检查", s.strip()),
                ),
            ),
        )
        self.row(
            page,
            "中英文图片识别",
            "安装程序会自动下载语言包。下载中断后可在这里重试。",
            button(
                "校验与补装",
                lambda: self.task(
                    "校验识别包", install_ocr, lambda _: self.say("语言包已就绪。")
                ),
            ),
        )
        self.row(
            page,
            "版本  " + VERSION,
            "通过 GitHub 查询新版本，下载前由你决定。",
            button("检查更新", self.update_version),
            button("发行页 ↗", lambda: open_link(REPO + "/releases")),
        )
        self.updates = self.option(page, "启动时自动检查 GitHub 更新", "updates")
        self.reminders = self.option(
            page, "每小时在线检查四站，授权失效时提醒我", "reminders"
        )
        page.addStretch()

    def say(self, text):
        self.notice.setText(text)

    def task(self, title, fn, done, failure="操作未完成，请检查网络和系统凭据存储。"):
        if self.active is not None:
            self.say("上一步仍在进行，请稍候。")
            return
        self.say(title + "…")
        self.stack.setEnabled(False)
        self.active = Job(fn)
        self.on_done = done
        self.failure = failure
        self.active.finished.connect(self.finished)
        self.active.start()

    def finished(self):
        job = self.active
        self.active = None
        self.stack.setEnabled(True)
        job.deleteLater()
        if not job.success:
            self.remember.setChecked((STATE / "remember").exists())
            self.say(self.failure)
            return
        self.say("操作完成。")
        self.on_done(job.result)

    def confirm(self, title, fn):
        if (
            QMessageBox.question(
                self,
                "交大助手",
                title,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            fn()

    def option(self, page, text, name):
        box = QCheckBox(text)
        flag = STATE / name
        box.setChecked(flag.is_file())
        box.clicked.connect(
            lambda checked: (
                write(flag, "on") if checked else flag.unlink(missing_ok=True)
            )
        )
        page.addWidget(box)
        return box

    def action(self, name, msg, fail):
        self.task("正在处理", lambda: run_cli(name), lambda _: self.say(msg), fail)

    def change_remember(self, on):
        if not on and (STATE / "remember").exists():
            self.task(
                "关闭复用",
                lambda: run_cli("forget"),
                lambda _: self.say("已清除统一会话，站点授权仍保留。"),
            )
        elif on:
            self.say("下次通过本窗口登录 Canvas 或教务网后生效。")

    def mark(self, key, value):
        self.last[key] = value
        tag = self.tags[key]
        tag.setText(value)
        tag.setProperty(
            "ok",
            "yes"
            if value == "授权有效"
            else "no"
            if value in ("需登录", "待复查")
            else "",
        )
        tag.style().unpolish(tag)
        tag.style().polish(tag)

    def login(self, key):
        remember = self.remember.isChecked()
        if key in ("canvas", "jw", "both"):

            def ready(_):
                for k in ("canvas", "jw") if key == "both" else [key]:
                    self.mark(k, "授权有效")
                self.remember.setChecked((STATE / "remember").exists())
                self.say("已通过站点验证。")

            self.task(
                "请在弹出的浏览器里完成 jAccount 登录",
                lambda: cli.authorize(key, remember),
                ready,
                "未全部登录，请在线检查各站点并重试。",
            )
            return
        if key == "shuiyuan":
            from shuiyuan_readonly import auth

            try:
                url = auth.start()
            except Exception:
                self.say("无法创建只读授权请求。")
                return
            caption = "确认仅申请 read 权限，粘贴页面返回的 encrypted payload。"
        else:
            from jcourse.access import KEY_PAGE

            url = KEY_PAGE
            caption = "在选课社区创建个人 API 密钥并粘贴到这里。"
        if not open_link(url):
            self.say("无法打开系统浏览器，请先设置默认浏览器。")
            return
        value, ok = QInputDialog.getText(
            self, SITES[key][0] + "授权", caption, QLineEdit.Password
        )
        if not ok or not value.strip():
            return

        def saved(_):
            self.mark(key, "已保存" if key == "shuiyuan" else "授权有效")
            self.say("已保存，可在线检查授权。")

        self.task(
            "验证并保存授权",
            lambda: cli.authorize(key, False, value.strip()),
            saved,
            "授权未完成，请核对内容、网络和系统钥匙串。",
        )

    def verify(self):
        def show(rows):
            expired = []
            for k, v in rows.items():
                if v == "需登录" and self.last.get(k) in ("授权有效", "已保存"):
                    expired.append(SITES[k][0])
                self.mark(k, v)
            if expired:
                self.notify("请重新授权 " + "、".join(expired))
            else:
                self.say("在线检查完成。待复查表示网络或本机环境暂时无法确认授权。")

        self.task("正在核对四站授权", statuses, show)

    def periodic(self):
        if (
            self.reminders.isChecked()
            and not self.active
            and not QApplication.activeModalWidget()
        ):
            self.verify()

    def notify(self, text):
        self.say(text)
        if self.tray:
            self.tray.showMessage("交大助手", text)
        elif not self.isActiveWindow():
            QApplication.alert(self)

    def logout(self):
        def reset(_):
            for k in SITES:
                self.mark(k, "未检查")
            self.remember.setChecked(False)
            self.say("已删除本机四站授权和统一会话。")

        self.confirm(
            "从本机删除四站授权和 jAccount 会话？不会撤销网站端密钥。",
            lambda: self.task("正在清除", cli.logout, reset),
        )

    def copy(self):
        QApplication.clipboard().setText(
            json.dumps(
                {"mcpServers": {"sjtu_community": cli.config()}},
                indent=2,
                ensure_ascii=False,
            )
        )
        self.say("已复制 MCP 配置。包含本机路径，请勿公开。")

    def setup_tunnel(self):
        if (STATE / "gateway.yaml").exists():
            self.say("已配置。如需更换，请先停止并清除本机配置。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("配置个人隧道")
        form = pad(QVBoxLayout(dialog), 22)
        form.addWidget(label("仅使用个人运行密钥。不要粘贴管理员密钥。", "small"))
        if not tunnel_binary():
            form.addWidget(
                label("保存时将从 GitHub 下载并校验官方 tunnel-client。", "small")
            )
        tid, key = QLineEdit(), QLineEdit()
        for title, field in (("Tunnel ID", tid), ("运行密钥", key)):
            form.addWidget(label(title))
            form.addWidget(field)
        key.setEchoMode(QLineEdit.Password)
        controls = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        controls.button(QDialogButtonBox.Save).setText("保存配置")
        controls.button(QDialogButtonBox.Cancel).setText("取消")
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        form.addWidget(controls)
        ok = dialog.exec()
        pair = (tid.text().strip(), key.text().strip())
        key.clear()
        dialog.deleteLater()
        if not ok:
            return

        def save():
            install_tunnel()
            return cli.tunnel(True, supplied=pair)

        self.task(
            "校验客户端并保存配置",
            save,
            lambda _: self.say("配置完成，请启动隧道。"),
            "配置失败，请核对隧道 ID、运行密钥、网络和钥匙串。",
        )

    def remove_tunnel(self):
        if self.process is not None:
            self.say("请先停止本窗口运行的隧道。")
            return
        self.confirm(
            "清除本机隧道配置和运行密钥？平台上的隧道和密钥仍会保留。",
            lambda: self.action(
                "tunnel-remove", "已清除本机配置。", "请检查系统钥匙串。"
            ),
        )

    def tick(self):
        exists = (STATE / "gateway.yaml").is_file()
        self.profile.setText(
            "已保存个人配置。密钥由操作系统保护。"
            if exists
            else "需要时自动下载官方客户端并校验。"
        )
        if self.process is not None and self.process.poll() is not None:
            self.process = None
            self.notify("隧道进程已退出，请检查网络和密钥。")
        self.toggle.setEnabled(exists or self.process is not None)
        self.toggle.setText("停止" if self.process is not None else "启动")
        self.state.setText(
            "进程运行中。请在 ChatGPT 内验证连接。"
            if self.process is not None
            else "本窗口未启动隧道。运行时请保持电脑在线。"
        )

    def stop(self):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
            self.tick()

    def toggle_tunnel(self):
        if self.process is not None:
            self.stop()
            self.say("已停止本窗口的隧道。")
            return

        def started(p):
            self.process = p
            self.tick()

        self.task(
            "正在启动个人隧道",
            lambda: cli.tunnel(False, background=True),
            started,
            "无法启动，请确认配置和客户端可用。",
        )

    def update_version(self):
        self.task(
            "检查 GitHub 版本",
            check_update,
            lambda tag: (
                self.notify("发现 " + tag + "，请到发行页下载。")
                if tag
                else self.say("当前已是最新正式版本。")
            ),
            "暂时无法访问 GitHub，请稍后重试。",
        )

    def closeEvent(self, event):
        if self.active:
            self.say("请先完成正在进行的操作。登录时可关闭登录窗口取消。")
            event.ignore()
            return
        self.stop()
        if self.tray:
            self.tray.hide()
        event.accept()


def application():
    if sys.platform == "linux" and os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(
        STYLE.replace("CHECKICON", str(cli.ROOT / "tick.svg").replace(chr(92), "/"))
    )
    return app


def start():
    app = application()
    panel = Window()
    panel.show()
    return app.exec() == 0
