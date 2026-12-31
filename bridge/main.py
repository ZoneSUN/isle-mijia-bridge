"""Windows companion for isle.mijia. Launching it does not start a new login."""

import argparse
import ctypes
import os
import queue
import secrets
import sys
import tempfile
import threading
import time
import tkinter as tk
import winreg
from pathlib import Path
from tkinter import messagebox

import qrcode
from background import kernel, open_event, supervise
from cloud import Client, Cloud
from demo import Demo
from PIL import ImageTk
from service import URL, Hub, serve
from tray import Tray
from vault import Vault

BASE = Path(os.environ["LOCALAPPDATA"]) / "IsleMijia"
BG, CARD, TEXT, SUB, ACCENT = "#102329", "#1b333a", "#f2fcf9", "#abc4c5", "#73e7be"
FONT = "Microsoft YaHei UI"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP = "IsleMijiaBridge"


def autorun_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as reg:
            return winreg.QueryValueEx(reg, APP)[0] == f'"{sys.executable}" --minimized'
    except OSError:
        return False


class Window:
    def __init__(self, root, vault, hub, folder):
        self.root, self.vault, self.hub, self.folder = root, vault, hub, folder
        self.inbox = queue.Queue()
        self.generation = 0
        self.waiting = False
        self.mode = "idle"
        self.frame = tk.Frame(root, bg=BG, padx=23, pady=16)
        self.frame.pack(fill="both", expand=True)
        root.configure(bg=BG)
        root.title("米家岛仔插件 · 本机桥接 1.5.3")
        root.resizable(False, False)
        self.tray = Tray(Path(__file__).with_name("icon.png"))
        self.hidden = False
        self.stopping = False
        self.show_event = None
        self.start_hidden = False
        self.retry_at = 0
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Unmap>", self.on_minimize, add="+")
        self.label(self.frame, "米家岛仔插件 · 本机桥接", 18, TEXT, True)
        self.state = self.label(self.frame, "等待连接", 10, ACCENT)
        self.card = tk.Frame(self.frame, bg=CARD, padx=15, pady=12)
        self.card.pack(fill="x", pady=(14, 12))
        self.label(self.card, "01    连接米家", 12, TEXT, True)
        self.tip = self.label(self.card, "使用米家 App 扫码，或先体验演示家庭。", 10, SUB)
        self.qr = tk.Label(self.card, bd=0, bg=CARD)
        self.actions = tk.Frame(self.card, bg=CARD)
        self.actions.pack(fill="x", pady=(10, 0))
        self.login = self.button(self.actions, "扫码登录", self.scan, True)
        self.demo = self.button(self.actions, "体验演示", self.toggle_demo)
        self.logout = self.button(self.actions, "清除授权", self.forget)
        self.label(self.frame, "02    在岛仔中配对", 12, TEXT, True)
        self.label(self.frame, "插件详情 → 授权数据源，保留下方地址并粘贴配对码。", 10, SUB)
        self.label(self.frame, URL, 10, TEXT)
        pair = tk.Frame(self.frame, bg=BG)
        pair.pack(fill="x", pady=(9, 14))
        self.copy = self.button(pair, "复制配对码", self.copy_code, True)
        self.button(pair, "打开插件目录", self.open_plugin)
        self.button(pair, "重置配对码", self.reset_pair)
        self.label(self.frame, "配对码可控制设备，请勿分享。登录信息仅保存在本机。", 9, SUB)
        self.label(self.frame, "第三方工具，使用 mijiaAPI 连接米家中国大陆服务。", 9, SUB)
        bottom = tk.Frame(self.frame, bg=BG)
        bottom.pack(fill="x", pady=(14, 0))
        self.auto = tk.BooleanVar(value=autorun_enabled())
        if getattr(sys, "frozen", False):
            tk.Checkbutton(
                bottom,
                text="登录 Windows 时启动",
                variable=self.auto,
                command=self.autorun,
                bg=BG,
                activebackground=BG,
                activeforeground=ACCENT,
                fg=SUB,
                selectcolor=CARD,
                font=(FONT, 9),
                borderwidth=0,
            ).pack(side="left", padx=(0, 10))
        self.button(bottom, "隐藏到托盘", self.hide)
        self.button(bottom, "停止服务", self.stop)
        if vault.data.get("auth"):
            self.connect()
        self.tick()

    @staticmethod
    def label(parent, text, size, color, bold=False):
        label = tk.Label(
            parent,
            text=text,
            bg=parent["bg"],
            fg=color,
            anchor="w",
            justify="left",
            font=(FONT, size, "bold" if bold else "normal"),
        )
        label.pack(fill="x", pady=1)
        return label

    @staticmethod
    def button(parent, text, fn, primary=False):
        btn = tk.Button(
            parent,
            text=text,
            bg=ACCENT if primary else "#294850",
            fg=BG if primary else TEXT,
            font=(FONT, 10, "bold" if primary else "normal"),
            activebackground="#A6F6DB",
            activeforeground=BG,
            relief="flat",
            bd=0,
            command=fn,
            cursor="hand2",
            padx=12,
            pady=6,
        )
        btn.pack(side="left", padx=(0, 5), fill="x", expand=True)
        return btn

    def open_plugin(self):
        base = (
            Path(sys.executable).parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[1]
        )
        path = base / "plugins" / "isle.mijia"
        if path.is_dir():
            os.startfile(path)
        else:
            messagebox.showinfo("插件目录", "请解压完整安装包，选择 plugins 下的 isle.mijia 文件夹。")

    def copy_code(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.hub.token)
        self.copy.configure(text="已复制")
        self.root.after(2500, lambda: self.copy.configure(text="复制配对码"))

    def reset_pair(self):
        if messagebox.askyesno("重置配对码", "旧配对码会失效，需要重新在岛仔中授权。继续吗？"):
            token = secrets.token_urlsafe(32)
            self.vault.save(token=token)
            self.hub.reset_pairing(token)
            self.copy_code()

    def connect(self):
        self.mode = "real"
        client = Client(self.vault.data["auth"], self.vault.writer())
        self.hub.switch(Cloud(client, self.folder / "spec", self.vault.data["energy"]))
        self.tip.configure(text="关闭窗口后仍会同步。单击托盘图标或再次打开程序即可恢复窗口。")
        self.login.configure(text="重新扫码")
        self.demo.configure(text="体验演示")

    def end_scan(self):
        self.generation += 1
        self.waiting = False
        self.qr.pack_forget()
        self.qr.configure(image="")
        self.qr.image = None
        self.login.configure(text="扫码登录")
        self.demo.configure(state="normal")

    def scan(self):
        if self.waiting:
            self.end_scan()
            self.tip.configure(text="已取消扫码。")
            return
        if self.vault.data.get("auth") and not messagebox.askyesno(
            "重新登录", "将暂停同步。切换账号会重置配对码和用电记录，需重新在岛仔配对。继续吗？"
        ):
            return
        self.hub.switch()
        self.mode = "idle"
        self.waiting = True
        self.generation += 1
        gen = self.generation
        self.login.configure(text="取消扫码")
        self.demo.configure(state="disabled")
        self.tip.configure(text="正在向小米账号申请二维码…")
        self.deadline = time.monotonic() + 135

        def wait_for_scan():
            try:
                # Commit to the vault only on the Tk thread, after the cancellation check.
                client = Client({}, lambda **kw: None)
                client.scan(lambda link: self.inbox.put((gen, "qr", link)))
                self.inbox.put((gen, "ok", client.auth_data))
            except Exception:
                self.inbox.put((gen, "error", None))

        threading.Thread(target=wait_for_scan, daemon=True).start()

    def show_qr(self, link):
        qr = qrcode.QRCode(box_size=1, border=4)
        qr.add_data(link)
        pic = qr.make_image().convert("RGB")
        dim = pic.width * max(1, 235 // pic.width)
        self.qr.image = ImageTk.PhotoImage(pic.resize((dim, dim), resample=0))
        self.qr.configure(image=self.qr.image)
        self.qr.pack(before=self.actions, pady=(9, 0))
        self.tip.configure(text="打开米家 App 扫一扫，并在手机上确认登录。")

    def start_tray(self, minimized=False):
        self.tray.start()
        if minimized:
            self.start_hidden = True
            # Keep a taskbar entry if Explorer or the tray backend is unavailable.
            deadline = time.monotonic() + 4

            def wait_for_tray():
                if self.stopping or not self.start_hidden:
                    return
                if self.tray.ready:
                    self.hide()
                elif time.monotonic() < deadline:
                    self.root.after(100, wait_for_tray)
                else:
                    self.root.iconify()

            wait_for_tray()
        else:
            self.show()

    def on_minimize(self, event):
        if event.widget is self.root and not self.stopping:
            self.root.after_idle(self.hide_if_iconic)

    def hide_if_iconic(self):
        if not self.stopping and self.tray.ready and self.root.state() == "iconic":
            self.hide()

    def hide(self):
        if self.tray.ready:
            self.hidden = True
            self.root.withdraw()
        else:
            self.root.iconify()

    def show(self):
        self.start_hidden = False
        self.hidden = False
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def tick(self):
        try:
            self.process_events()
        except Exception:
            # A transient I/O failure must not disable the tray or expose credentials.
            self.tip.configure(text="更新失败，请检查本机目录权限和网络连接。")
        finally:
            if not self.stopping:
                self.root.after(350, self.tick)

    def process_events(self):
        command = self.tray.poll()
        if command == "exit":
            self.stop()
            return
        reopen = self.show_event and kernel.WaitForSingleObject(self.show_event, 0) == 0
        if command == "show" or reopen or (self.hidden and not self.tray.ready):
            self.show()
        if self.hub.take_login_request():
            try:
                self.show()
                # scan() toggles cancellation when a QR code is already pending.
                if not self.waiting:
                    self.scan()
            finally:
                self.hub.finish_login_request()
        worker = self.hub.worker
        if self.mode == "real" and worker and not worker.is_alive() and time.monotonic() >= self.retry_at:
            self.retry_at = time.monotonic() + 5
            self.connect()
        while not self.inbox.empty():
            gen, kind, data = self.inbox.get_nowait()
            if gen != self.generation:
                continue
            if kind == "qr":
                self.show_qr(data)
            elif kind == "ok":
                self.end_scan()
                changed = self.vault.replace_session(data)
                self.hub.switch(token=self.vault.data["token"])
                self.connect()
                if changed:
                    self.tip.configure(text="已切换账号。请复制新的配对码，在岛仔中重新授权。")
            else:
                self.end_scan()
                self.tip.configure(text="扫码未完成或网络异常，请重新扫码。")
        if self.waiting and time.monotonic() > self.deadline:
            self.end_scan()
            self.tip.configure(text="二维码已过期，请重新扫码。")
        s = self.hub.snapshot
        if s["state"] == "ready":
            n = sum(d["online"] is True for d in s["devices"])
            status = (
                ("演示 · " if s["demo"] else "")
                + f"{len(s['homes'])} 个家庭   {n} 台在线   "
                + time.strftime("%H:%M:%S", time.localtime(s["at"]))
                + "  "
                + s["message"]
            )
        else:
            status = "等待扫码" if self.waiting else s["message"]
        self.state.configure(text="●  " + status)

    def toggle_demo(self):
        self.end_scan()
        if self.mode == "demo":
            if self.vault.data.get("auth"):
                self.connect()
            else:
                self.hub.switch()
                self.mode = "idle"
                self.tip.configure(text="使用米家 App 扫码，或先体验演示家庭。")
                self.demo.configure(text="体验演示")
        else:
            self.mode = "demo"
            self.hub.switch(Demo())
            self.tip.configure(text="演示只修改模拟设备，退出后恢复原有连接。")
            self.demo.configure(text="退出演示")

    def forget(self):
        if messagebox.askyesno(
            "清除本机授权", "将清除本机米家登录、用电估算和配对码。岛仔中的收藏需单独清除。确定退出吗？"
        ):
            self.end_scan()
            self.hub.switch()
            self.vault.reset()
            self.hub.switch(token=self.vault.data["token"])
            self.mode = "idle"
            self.demo.configure(text="体验演示")
            self.tip.configure(text="本机授权已清除，配对码已更新。")

    def autorun(self):
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as reg:
                if self.auto.get():
                    winreg.SetValueEx(reg, APP, 0, winreg.REG_SZ, f'"{sys.executable}" --minimized')
                elif autorun_enabled():
                    winreg.DeleteValue(reg, APP)
        except OSError:
            self.auto.set(autorun_enabled())
            messagebox.showerror("启动项", "无法修改当前用户的启动项。")

    def stop(self):
        if self.stopping:
            return
        self.stopping = True
        self.tray.stop()
        self.generation += 1
        self.hub.switch()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", type=Path)
    parser.add_argument("--minimized", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker and not args.self_test:
        return supervise(args.minimized)
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    icon = tk.PhotoImage(file=str(Path(__file__).with_name("icon.png")))
    root.iconphoto(True, icon)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) if args.self_test else BASE
        hub = Hub(secrets.token_urlsafe())
        try:
            server = serve(hub, 0) if args.self_test else serve(hub)
        except OSError:
            if args.minimized and not args.self_test:
                return
            messagebox.showerror("米家桥接", "本机端口 39861 已被占用。请检查米家桥接是否已在运行。")
            return
        window = None
        try:
            vault = Vault(folder / "session.dat")
            hub.switch(token=vault.data["token"])
            window = Window(root, vault, hub, folder)
            if args.self_test:
                window.show_qr("https://example.org/test")
                root.update_idletasks()
                window.toggle_demo()
                for _ in range(50):
                    if hub.snapshot["state"] == "ready":
                        break
                    time.sleep(0.05)
                assert hub.snapshot["state"] == "ready" and hub.snapshot["devices"]
                window.start_tray(minimized=True)
                deadline = time.monotonic() + 6
                while not window.hidden and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
                assert window.hidden and window.tray.ready and root.state() == "withdrawn"
                root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                assert not window.stopping and window.tray.ready
                assert Vault(vault.path).data == vault.data
                import requests

                url = f"http://127.0.0.1:{server.server_port}/status"
                with requests.Session() as session:
                    session.trust_env = False
                    assert session.get(url, timeout=2).status_code == 401
                    assert session.get(
                        url, headers={"Authorization": "Bearer " + hub.token}, timeout=2
                    ).json()["demo"]
                    # Exercise the real HTTP and Tk dispatch path without contacting Xiaomi.
                    scans = []
                    window.scan = lambda: scans.append(True)
                    control = url.replace("/status", "/control")
                    response = session.post(control, json={"op": "login"},
                                            headers={"Authorization": "Bearer " + hub.token}, timeout=2)
                    assert response.status_code == 202
                    window.process_events()
                    assert not window.hidden and scans == [True]
                window.tray._request_exit()
                window.process_events()
                assert window.stopping
                args.self_test.write_text("OK", encoding="utf8")
            else:
                window.show_event, _ = open_event()
                try:
                    window.start_tray(args.minimized)
                    root.mainloop()
                finally:
                    kernel.CloseHandle(window.show_event)
        except Exception as exc:
            if args.self_test:
                args.self_test.write_text("ERROR " + type(exc).__name__, encoding="utf8")
                return
            messagebox.showerror(
                "米家桥接",
                "无法读取本机配置或启动窗口，请检查当前 Windows 用户和本地目录。\n" + type(exc).__name__,
            )
        finally:
            if window is not None:
                window.tray.stop()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
