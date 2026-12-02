"""问卷配额填写 · 本地控制台

- 链接可以随时换（页面粘贴即可，自动读题目）
- 作答节奏拟人（每题停顿 / 滚动 / 逐字输入 / 份间隔）
- 按「每道题每个选项要几份」精确分配

启动： python server.py   然后浏览器打开 http://127.0.0.1:8766
"""
import json
import os
import random
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import appdirs

BASE = appdirs.data_dir()
RES = appdirs.res_dir()
if not appdirs.is_frozen():
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, _here)
    sys.path.insert(0, os.path.join(_here, "..", "wjx-zemelee", "pylibs"))

import engine
import fetcher
import planner

PORT = int(os.environ.get("WJXQ_PORT", "8766"))
SCHEMA_PATH = appdirs.ensure_file("schema.json")
LOCK = threading.Lock()
STOP = threading.Event()
RESULTS = {}

SCHEMA = planner.load_schema(SCHEMA_PATH)

state = {
    "running": False,
    "total": 0,
    "done": 0,
    "failed": 0,
    "current": 0,
    "started_at": None,
    "finished_at": None,
    "blocked_streak": 0,
    "logs": deque(maxlen=700),
}


def log(msg, kind="info"):
    with LOCK:
        state["logs"].append({"t": time.strftime("%H:%M:%S"), "k": kind, "m": msg})


# 前端每 0.9 秒轮询一次；窗口关掉就没人再请求了，桌面版据此退出
LAST_HIT = time.time()


def touch():
    global LAST_HIT
    LAST_HIT = time.time()


def worker(wid, jobs, replies, cfg):
    rng = random.Random()
    while not STOP.is_set():
        try:
            seq = jobs.pop(0)
        except IndexError:
            return
        with LOCK:
            state["current"] = seq
        log(f"窗口{wid} 开始第 {seq} 份", "run")
        drv = None
        try:
            drv = engine.new_driver(f"q{wid}", cfg["headless"])
            res = engine.fill_one(
                drv,
                SCHEMA["questions"],
                replies[seq - 1],
                SCHEMA["url"],
                log=lambda m, k="info": log(f"  第{seq}份 {m}", k),
                human=cfg["human"],
                pace=cfg["pace"],
                rng=rng,
            )
            if res["ok"]:
                with LOCK:
                    state["done"] += 1
                    state["blocked_streak"] = 0
                    RESULTS[seq] = res.get("actual") or {}
                log(f"第 {seq} 份提交成功 · 用时 {res.get('elapsed', '?')}s", "ok")
            else:
                with LOCK:
                    state["failed"] += 1
                blocked = bool((res.get("diag") or {}).get("blocked"))
                log(f"第 {seq} 份失败：{res['reason']}", "err")
                dg = res.get("diag") or {}
                if dg:
                    log(
                        f"   现场 · 滑块{dg.get('slider', 0)} · 提示={dg.get('hints') or '无'} · "
                        f"页面文字={dg.get('snippet') or '空'} · 截图={dg.get('shot') or '无'}",
                        "err",
                    )
                if blocked:
                    with LOCK:
                        state["blocked_streak"] += 1
                        streak = state["blocked_streak"]
                    if streak >= 3 and not STOP.is_set():
                        STOP.set()
                        log(
                            f"连续 {streak} 份被阿里云验证拦住，已自动停止。"
                            f"把并发降到 1、节奏调到「慢」、份间隔拉大，或者换 IP 再跑。",
                            "err",
                        )
        except Exception as e:
            with LOCK:
                state["failed"] += 1
            log(f"第 {seq} 份出错：{type(e).__name__}: {str(e)[:140]}", "err")
        finally:
            if drv is not None:
                try:
                    drv.quit()
                except Exception:
                    pass

        # 两份之间的间隔，模拟人看完一份歇一下
        if not STOP.is_set() and jobs:
            gap = cfg["gap"]
            if gap > 0:
                g = rng.uniform(gap * 0.7, gap * 1.4)
                log(f"窗口{wid} 等待 {g:.0f}s 再开下一份", "info")
                time.sleep(g)


def run_job(total, replies, cfg, quota):
    STOP.clear()
    with LOCK:
        RESULTS.clear()
        state.update(
            running=True,
            total=total,
            done=0,
            failed=0,
            current=0,
            blocked_streak=0,
            started_at=time.time(),
            finished_at=None,
        )
        state["logs"].clear()
    log(
        f"开始：{total} 份 / {cfg['threads']} 窗口 / {'无头' if cfg['headless'] else '有窗口'} / "
        f"节奏 {cfg['pace']} / 份间隔 {cfg['gap']}s",
        "info",
    )
    jobs = list(range(1, total + 1))
    ths = [threading.Thread(target=worker, args=(i + 1, jobs, replies, cfg)) for i in range(cfg["threads"])]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    with LOCK:
        state["running"] = False
        state["finished_at"] = time.time()
        d, f = state["done"], state["failed"]

    took = round((state["finished_at"] or time.time()) - (state["started_at"] or time.time()), 1)
    log(f"结束：成功 {d} 份 / 失败 {f} 份 / 总耗时 {took}s", "info")

    with LOCK:
        got = [RESULTS[k] for k in sorted(RESULTS)]
    if got:
        lines = []
        for item in planner.describe(len(got), SCHEMA["questions"], got):
            want = {k: v for k, v in (quota.get(str(item["no"])) or {}).items() if int(v) > 0}
            same = all(item["counts"].get(k, 0) == int(v) for k, v in want.items()) and len(item["counts"]) == len(want)
            mark = "✓" if same else "≈"
            lines.append(f"  {mark} 第{item['no']}题 实际 {item['counts']}" + ("" if same else f"  (目标 {want})"))
        log("实际提交分布：\n" + "\n".join(lines), "ok")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return None

    def do_GET(self):
        touch()
        p = urlparse(self.path).path
        if p in ("/", "/index.html"):
            with open(os.path.join(RES, "web", "index.html"), encoding="utf-8") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif p == "/api/schema":
            self._send(200, json.dumps(SCHEMA, ensure_ascii=False))
        elif p == "/api/state":
            with LOCK:
                payload = {
                    "running": state["running"],
                    "total": state["total"],
                    "done": state["done"],
                    "failed": state["failed"],
                    "current": state["current"],
                    "started_at": state["started_at"],
                    "finished_at": state["finished_at"],
                    "logs": list(state["logs"]),
                }
            self._send(200, json.dumps(payload, ensure_ascii=False))
        elif p == "/api/health":
            self._send(200, json.dumps({"ok": True}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        touch()
        p = urlparse(self.path).path
        body = self._body()
        if body is None:
            self._send(400, json.dumps({"ok": False, "errors": ["请求格式不对"]}, ensure_ascii=False))
            return

        # —— 换链接：现场抓题目 ——
        if p == "/api/link":
            with LOCK:
                busy = state["running"]
            if busy:
                self._send(409, json.dumps({"ok": False, "errors": ["正在跑任务，先停下再换问卷"]}, ensure_ascii=False))
                return
            try:
                new = fetcher.fetch_schema(body.get("url", ""), log=lambda m: log(m, "info"))
            except Exception as e:
                self._send(200, json.dumps({"ok": False, "errors": [str(e)]}, ensure_ascii=False))
                return
            with open(SCHEMA_PATH, "w", encoding="utf-8") as f:
                json.dump(new, f, ensure_ascii=False, indent=2)
            global SCHEMA
            SCHEMA = new
            self._send(200, json.dumps({"ok": True, "schema": new}, ensure_ascii=False))

        elif p == "/api/preview":
            total = int(body.get("total", 10))
            quota = body.get("quota", {})
            ok, errs = planner.validate(total, SCHEMA["questions"], quota)
            if not ok:
                self._send(200, json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
                return
            replies = planner.build(total, SCHEMA["questions"], quota, seed=body.get("seed"))
            self._send(
                200,
                json.dumps(
                    {"ok": True, "errors": [], "actual": planner.describe(total, SCHEMA["questions"], replies)},
                    ensure_ascii=False,
                ),
            )

        elif p == "/api/start":
            with LOCK:
                if state["running"]:
                    self._send(409, json.dumps({"ok": False, "errors": ["任务正在跑"]}, ensure_ascii=False))
                    return
            total = max(1, min(int(body.get("total", 10)), 500))
            quota = body.get("quota", {})
            ok, errs = planner.validate(total, SCHEMA["questions"], quota)
            if not ok:
                self._send(400, json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
                return
            cfg = {
                "threads": max(1, min(int(body.get("threads", 1)), 8)),
                "headless": bool(body.get("headless", True)),
                "human": bool(body.get("human", True)),
                "pace": body.get("pace", "normal") if body.get("pace") in ("fast", "normal", "slow") else "normal",
                "gap": max(0.0, min(float(body.get("gap", 5)), 600)),
            }
            replies = planner.build(
                total, SCHEMA["questions"], quota, texts=body.get("texts") or {}
            )
            threading.Thread(target=run_job, args=(total, replies, cfg, quota), daemon=True).start()
            self._send(200, json.dumps({"ok": True, "total": total, "cfg": cfg}, ensure_ascii=False))

        elif p == "/api/stop":
            STOP.set()
            log("收到停止指令，当前这份跑完就收工", "warn")
            self._send(200, json.dumps({"ok": True}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"配额控制台已启动: http://127.0.0.1:{PORT}")
    srv.serve_forever()
