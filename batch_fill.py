# -*- coding: utf-8 -*-
"""按 plans58.json 逐份提交到问卷星。

用法：
    python batch_fill.py [起始下标] [数量]
例：
    python batch_fill.py 0 3     # 填第 1~3 份
    python batch_fill.py 3 55    # 填第 4~58 份
"""
import json
import os
import random
import sys
import time
import traceback

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "..", "wjx-zemelee", "pylibs"))

import engine

SCHEMA = json.load(open(os.path.join(BASE, "schema.json"), encoding="utf-8"))
QS = SCHEMA["questions"]
URL = SCHEMA["url"]
PLANS = json.load(open(r"D:\Documents\deepseek-harness\default-workspace\_tmp2\plans58.json",
                       encoding="utf-8"))

assert "YQn3ngB" in URL, f"schema 不是目标问卷: {URL}"
assert len(PLANS) == 58

start = int(sys.argv[1]) if len(sys.argv) > 1 else 0
count = int(sys.argv[2]) if len(sys.argv) > 2 else len(PLANS)
end = min(start + count, len(PLANS))

rng = random.Random()
ok = fail = 0
blocked_streak = 0
t0 = time.time()

print(f"开始：第 {start + 1} ~ {end} 份（共 {end - start} 份）", flush=True)
print(f"问卷：{URL}", flush=True)

for i in range(start, end):
    reply = PLANS[i]
    tag = f"s{i + 1:02d}"
    print(f"\n[{time.strftime('%H:%M:%S')}] 第 {i + 1} 份 …", flush=True)
    drv = None
    try:
        drv = engine.new_driver(f"b{i + 1}", headless=True)
        res = engine.fill_one(
            drv,
            QS,
            reply,
            URL,
            log=lambda m, k="info": print(f"    {m}", flush=True),
            human=True,
            pace="normal",
            rng=rng,
        )
        if res["ok"]:
            ok += 1
            blocked_streak = 0
            print(f"    ✓ 提交成功 · {res.get('elapsed')}s", flush=True)
        else:
            fail += 1
            print(f"    ✗ 失败：{res['reason']}", flush=True)
            dg = res.get("diag") or {}
            if dg.get("blocked"):
                blocked_streak += 1
                print(f"    （连续被拦 {blocked_streak} 次）", flush=True)
            if dg.get("shot"):
                print(f"    截图：{dg['shot']}", flush=True)
            if blocked_streak >= 3:
                print("\n连续 3 次被阿里云验证拦住，停止。降速或换 IP 再继续。", flush=True)
                break
    except Exception as e:
        fail += 1
        print(f"    ✗ 异常：{type(e).__name__}: {e}", flush=True)
        traceback.print_exc()
    finally:
        if drv is not None:
            try:
                drv.quit()
            except Exception:
                pass

    if i < end - 1:
        gap = rng.uniform(6, 12)
        print(f"    等待 {gap:.0f}s", flush=True)
        time.sleep(gap)

took = time.time() - t0
print(f"\n=== 结束：成功 {ok} / 失败 {fail} / 耗时 {took / 60:.1f} 分钟 ===", flush=True)
