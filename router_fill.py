# -*- coding: utf-8 -*-
"""按 plans_router.json 逐份提交到在线问卷（含矩阵题）。

用法：
    python router_fill.py 0 1      # 只跑第 1 份（测试）
    python router_fill.py 0 86     # 跑全部
"""
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "..", "wjx-zemelee", "pylibs"))

import engine  # noqa: E402
from selenium.webdriver.common.by import By  # noqa: E402

SCHEMA = json.load(open(os.path.join(BASE, "schema_router.json"), encoding="utf-8"))
PLANS = json.load(open(os.path.join(BASE, "plans_router.json"), encoding="utf-8"))
QS = {q["no"]: q for q in SCHEMA["questions"]}
URL = SCHEMA["url"]

start = int(sys.argv[1]) if len(sys.argv) > 1 else 0
count = int(sys.argv[2]) if len(sys.argv) > 2 else 1
end = min(start + count, len(PLANS))

rng = random.Random()


def fill_single(drv, no, idx):
    el = engine._opt_el(drv, no, idx)
    engine._safe_click(drv, el)
    return engine._checked(drv, no, idx)


def fill_multi(drv, no, idxs):
    for i in idxs:
        try:
            el = engine._opt_el(drv, no, i)
            engine._safe_click(drv, el)
        except Exception:
            pass


def fill_matrix(drv, no, vals):
    """每行点第 vals[row] 列。行列按 fid='qN_row' 与 a[dval=k] 定位。"""
    for row, k in enumerate(vals):
        try:
            tr = drv.find_element(By.CSS_SELECTOR, f"#div{no} tr[fid='q{no}_{row}']")
            a = tr.find_element(By.CSS_SELECTOR, f"a[dval='{k}']")
            engine._safe_click(drv, a)
        except Exception as e:
            print("    矩阵 Q%d 第%d行 失败: %s" % (no, row + 1, str(e)[:60]), flush=True)
        time.sleep(rng.uniform(0.12, 0.3))


ok = fail = 0
for i in range(start, end):
    plan = PLANS[i]
    print("\n[%s] 第 %d 份 …" % (time.strftime("%H:%M:%S"), i + 1), flush=True)
    drv = None
    try:
        drv = engine.new_driver("r%d" % i, headless=True)
        drv.get(URL)
        time.sleep(rng.uniform(2.0, 3.2))
        engine._dismiss_layer(drv, say=lambda m, k="info": print("    " + m, flush=True))

        for no in sorted(QS):
            q = QS[no]
            ans = plan.get(str(no))
            if q["type"] == "single":
                fill_single(drv, no, int(ans))
            elif q["type"] == "multi":
                fill_multi(drv, no, [int(x) for x in ans])
            elif q["type"] == "matrix":
                fill_matrix(drv, no, [int(x) for x in ans])
            time.sleep(rng.uniform(0.35, 0.9))

        # 提交
        btn = drv.find_element(By.CSS_SELECTOR, "#ctlNext")
        engine._safe_click(drv, btn)
        time.sleep(rng.uniform(2.5, 4.0))
        if engine._aliyun_shown(drv):
            print("    触发验证码", flush=True)
            engine._pass_verify(drv, lambda m, k="info": print("    " + m, flush=True), rng)
            time.sleep(2.0)
        body = drv.page_source
        good = ("completemobile" in drv.current_url or "complete" in drv.current_url
                or "提交成功" in body or "感谢您的参与" in body)
        if good:
            ok += 1
            print("    [OK] submitted", flush=True)
        else:
            fail += 1
            print("    [FAIL] no complete page, URL=%s" % drv.current_url[:90], flush=True)
    except Exception as e:
        fail += 1
        print("    异常: %s: %s" % (type(e).__name__, str(e)[:120]), flush=True)
    finally:
        if drv:
            try:
                drv.quit()
            except Exception:
                pass
    if i + 1 < end:
        gap = rng.uniform(90, 240)          # 1.5–4 分钟随机间隔
        if (i + 1) % 12 == 0:
            gap += rng.uniform(360, 900)    # 每 12 份歇 6–15 分钟
        print("    ... 等待 %.0f 秒" % gap, flush=True)
        time.sleep(gap)

print("\n完成：成功 %d / 失败 %d" % (ok, fail))
