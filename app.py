"""桌面版入口：后台起本地服务，前台开一个独立的应用窗口。

打包成 exe 后双击即可运行。窗口用 Edge/Chrome 的 --app 模式打开，
没有地址栏和标签页，看起来就是一个独立软件；两者都没有就退回默认浏览器。
"""
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer

import appdirs

# 打包成无控制台窗口程序时 stdout/stderr 是 None，print 会炸
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    try:
        sys.stderr = open(os.path.join(appdirs.data_dir(), "app.log"), "a", encoding="utf-8")
    except Exception:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

# 打包后依赖放在 exe 旁边的 vendor 里。
# 注意：PyInstaller 自己打进 PYZ 的 selenium 可能不完整，所以这里先把
# vendor 里的 selenium 包手动加载进 sys.modules，后面的 import 直接命中它。
if appdirs.is_frozen():
    _vendor = os.path.join(appdirs.exe_dir(), "vendor")
else:
    _vendor = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wjx-zemelee", "pylibs")

_vendor = os.path.abspath(_vendor)
if os.path.isdir(_vendor):
    sys.path.insert(0, _vendor)
    if appdirs.is_frozen():
        import importlib.util

        _pkg = os.path.join(_vendor, "selenium")
        _init = os.path.join(_pkg, "__init__.py")
        if os.path.exists(_init) and "selenium" not in sys.modules:
            try:
                _spec = importlib.util.spec_from_file_location(
                    "selenium", _init, submodule_search_locations=[_pkg]
                )
                _mod = importlib.util.module_from_spec(_spec)
                sys.modules["selenium"] = _mod
                _spec.loader.exec_module(_mod)
            except Exception as e:
                sys.stderr.write(f"预加载 selenium 失败: {e}\n")
                sys.modules.pop("selenium", None)

import server as S


def free_port(start=8766):
    for p in range(start, start + 60):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("找不到空闲端口")


def find_browser():
    cands = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def launch(url):
    """开一个独立的浏览器应用窗口。返回是否用到了应用模式。"""
    exe = find_browser()
    if not exe:
        webbrowser.open(url)
        return False
    profile = os.path.join(appdirs.data_dir(), "_ui_profile")
    os.makedirs(profile, exist_ok=True)
    args = [
        exe,
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--window-size=1280,920",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate,ImmersiveFullscreen",
    ]
    try:
        subprocess.Popen(args, close_fds=True)
        return True
    except Exception as e:
        sys.stderr.write(f"启动浏览器失败: {e}\n")
        webbrowser.open(url)
        return False


def main():
    port = free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), S.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"

    for _ in range(60):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                break
        except OSError:
            time.sleep(0.1)

    launch(url)

    # 窗口关掉后前端就不轮询了，连续两分钟没人请求就退出
    time.sleep(8)
    idle = 0
    while True:
        time.sleep(5)
        if time.time() - S.LAST_HIT > 120:
            idle += 1
            if idle >= 2:
                break
        else:
            idle = 0
    try:
        srv.shutdown()
    except Exception:
        pass


if __name__ == "__main__":
    main()
