"""填写引擎：拿到一份答案，打开问卷、逐题精确点选、提交、判定成败。

不依赖任何第三方问卷脚本，选择器是针对问卷星当前页面结构自己写的。
"""
import json
import os
import random
import time

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains

import appdirs

BASE = appdirs.data_dir()
CHROMEDRIVER = appdirs.find_chromedriver()
PROFILE_ROOT = os.path.join(BASE, "_chromeprofile")
TMP_DIR = os.path.join(BASE, "_tmp")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
)

# 拟人化节奏的缩放系数：慢档会让每份耗时接近真人
PACES = {"fast": 0.4, "normal": 1.0, "slow": 2.4}

for _k in ("TMP", "TEMP", "TMPDIR"):
    os.environ[_k] = TMP_DIR
os.makedirs(TMP_DIR, exist_ok=True)
os.makedirs(PROFILE_ROOT, exist_ok=True)


def new_driver(tag="w1", headless=True):
    opt = webdriver.ChromeOptions()
    opt.add_experimental_option("excludeSwitches", ["enable-automation"])
    opt.add_experimental_option("useAutomationExtension", False)
    opt.add_argument("--disable-blink-features=AutomationControlled")
    opt.add_argument(f"--user-agent={UA}")
    opt.add_argument("--user-data-dir=" + os.path.join(PROFILE_ROOT, f"p-{tag}-{int(time.time()*1000)}"))
    opt.add_argument("--window-size=1280,2200")
    if headless:
        opt.add_argument("--headless=new")
        opt.add_argument("--disable-gpu")
        opt.add_argument("--no-sandbox")
    drv = webdriver.Chrome(service=Service(executable_path=CHROMEDRIVER), options=opt)
    drv.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": 'Object.defineProperty(navigator,"webdriver",{get:()=>undefined})'},
    )
    return drv


def _safe_click(drv, el):
    """普通点击失败时用 JS 点击兜底（弹层遮挡时也能点）。"""
    try:
        el.click()
        return True
    except Exception:
        try:
            drv.execute_script("arguments[0].click()", el)
            return True
        except Exception:
            return False


def _dismiss_layer(drv, say=None):
    """关掉问卷星页面上的提示弹层（如「选项引用」提示）。"""
    for _ in range(3):
        try:
            if not drv.find_elements(By.CSS_SELECTOR, ".layui-layer-shade, .layui-layer"):
                return
        except Exception:
            return
        done = False
        for sel in (".layui-layer-btn0", ".layui-layer-btn1", ".layui-layer-close",
                    ".layui-layer-setwin a"):
            try:
                el = drv.find_element(By.CSS_SELECTOR, sel)
                if el.is_displayed():
                    drv.execute_script("arguments[0].click()", el)
                    done = True
                    break
            except Exception:
                continue
        if not done:
            try:
                drv.execute_script(
                    "document.querySelectorAll('.layui-layer-shade,.layui-layer')"
                    ".forEach(e=>e.remove())")
            except Exception:
                pass
        if say:
            say("关闭了页面提示弹层", "info")
        time.sleep(0.9)


def _opt_el(drv, div, idx):
    return drv.find_element(
        By.CSS_SELECTOR, f"#div{div} > div.ui-controlgroup > div:nth-child({idx})"
    )


def _checked(drv, num, idx):
    try:
        return bool(drv.execute_script(f"return document.getElementById('q{num}_{idx}').checked"))
    except Exception:
        return False


def _visible(drv, div):
    """这道题此刻在页面上是否可见。跳题隐藏的题会返回 False。"""
    try:
        return drv.find_element(By.CSS_SELECTOR, f"#div{div}").is_displayed()
    except Exception:
        return False


def _type_like_human(drv, el, text, f, rng):
    """拟人时逐字敲，不拟人时一把塞进去。"""
    if not f:
        el.send_keys(text)
        return
    try:
        el.click()
    except Exception:
        pass
    for ch in text:
        el.send_keys(ch)
        time.sleep(rng.uniform(0.035, 0.11) * f)


def _fill_attached(drv, q, ans, reply, say, f, rng):
    """「其他」这类选项被选中后会展开一个补充输入框，等它出现再填。"""
    ot = q.get("option_text") or {}
    if not ot:
        return
    picked = ans if isinstance(ans, list) else [ans]
    texts = (reply.get("_texts") or {}).get(str(q["no"])) or {}
    for opt in picked:
        tid = ot.get(opt)
        if not tid:
            continue
        content = str(texts.get(opt) or "").strip()
        if not content:
            content = opt
            say(f"第{q['no']}题「{opt}」需要补充内容，没配就用了选项名占位", "warn")

        el = None
        for _ in range(20):  # 等展开动画
            try:
                cand = drv.find_element(By.CSS_SELECTOR, f"#{tid}")
                if cand.is_displayed():
                    el = cand
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if el is None:
            say(f"第{q['no']}题「{opt}」的补充输入框没等到", "warn")
            continue
        el.clear()
        _type_like_human(drv, el, content, f, rng)


def _snapshot(drv, tag="x"):
    """失败时留一份现场：当前地址、可见提示、有没有验证滑块、截图。"""
    info = {}
    try:
        info["url"] = drv.current_url
    except Exception:
        info["url"] = "?"
    try:
        info["title"] = (drv.title or "")[:40]
    except Exception:
        info["title"] = "?"

    hints = []
    for sel in (
        ".layui-layer-content",
        ".layui-layer-title",
        "#nc_1__scale_text",
        ".errorMessage",
        "#SM_BTN_1",
        ".jq-err",
    ):
        try:
            for e in drv.find_elements(By.CSS_SELECTOR, sel):
                if e.is_displayed():
                    t = (e.text or "").strip()
                    if t:
                        hints.append(t[:70])
        except Exception:
            pass
    info["hints"] = list(dict.fromkeys(hints))[:6]

    try:
        info["slider"] = len(drv.find_elements(By.ID, "nc_1_n1z"))
    except Exception:
        info["slider"] = 0

    # 整页可见文字采样，弹层文字在 iframe 里时也能看出端倪
    try:
        info["snippet"] = drv.execute_script(
            "return (document.body.innerText||'').replace(/\\s+/g,' ').slice(0,150)"
        )
    except Exception:
        info["snippet"] = ""

    try:
        d = os.path.join(BASE, "evidence")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"fail-{tag}-{int(time.time())}.png")
        drv.save_screenshot(p)
        info["shot"] = os.path.basename(p)
    except Exception:
        info["shot"] = ""
    return info


def _leaf_with_text(drv, text):
    """找页面上最内层、可见、且包含这段文字的节点。用来点风控弹层里的按钮。"""
    try:
        return drv.execute_script(
            """
            const t = arguments[0];
            const els = [...document.querySelectorAll('body *')].filter(e =>
                !e.children.length && (e.textContent || '').includes(t) && e.offsetParent !== null);
            return els.length ? els[0] : null;
            """,
            text,
        )
    except Exception:
        return None


def _drag_slider(drv, rng):
    """滑块验证：按住后分段移动，别一把拖到底。"""
    try:
        btn = drv.find_element(By.ID, "nc_1_n1z")
        track = drv.find_element(By.CSS_SELECTOR, ".nc_scale, #nc_1__scale_text")
        distance = max(60, track.size.get("width", 300) - btn.size.get("width", 40))
    except Exception:
        return False
    try:
        ac = ActionChains(drv)
        ac.click_and_hold(btn).perform()
        moved = 0
        while moved < distance:
            step = min(rng.randint(6, 18), distance - moved)
            ac.move_by_offset(step, rng.choice([-2, -1, 0, 0, 1, 2])).perform()
            moved += step
            time.sleep(rng.uniform(0.012, 0.045))
        ac.release().perform()
        return True
    except Exception:
        return False


def _aliyun_shown(drv):
    try:
        return drv.find_element(By.CSS_SELECTOR, "#aliyunCaptcha-mask").is_displayed()
    except Exception:
        return False


def _pass_verify(drv, say, rng):
    """撞上阿里云验证码时尽力点一下。返回 True 表示还被拦着。"""
    if not _aliyun_shown(drv):
        return False

    say("撞到阿里云安全验证", "warn")
    for _ in range(2):
        for sel in (
            "#aliyunCaptcha-checkbox-body",
            "#aliyunCaptcha-checkbox-wrapper",
            "#aliyunCaptcha-checkbox-text-box",
        ):
            try:
                el = drv.find_element(By.CSS_SELECTOR, sel)
                ActionChains(drv).move_to_element(el).click().perform()
                break
            except Exception:
                try:
                    drv.execute_script("arguments[0].click()", el)
                    break
                except Exception:
                    continue
        time.sleep(3.0)
        if not _aliyun_shown(drv):
            say("验证通过了", "ok")
            return False
    return True


def fill_one(drv, schema, reply, url, log=None, human=True, pace="normal", rng=None):
    """按 reply 填完并提交。返回 dict(ok=bool, reason=str, actual=dict)。

    human=True 时模拟真人节奏：每题停顿、偶尔滚动、填空逐字敲、提交前犹豫。
    pace: fast / normal / slow，只是把停顿整体缩放。
    """
    say = log or (lambda *_: None)
    rng = rng or random.Random()
    f = PACES.get(pace, 1.0) if human else 0.0
    t0 = time.time()

    def wait(a, b):
        if f:
            time.sleep(rng.uniform(a, b) * f)

    drv.get(url)

    # 等题目渲染出来
    for _ in range(30):
        if drv.find_elements(By.CSS_SELECTOR, "#divQuestion"):
            break
        time.sleep(0.5)
    time.sleep(1.2 if not human else rng.uniform(1.5, 2.8))
    _dismiss_layer(drv, say)

    # 动态题：有些题/选项是前面选了才出现的，所以按可见性动态填，
    # 一轮填完再看有没有新冒出来的，最多扫 4 轮
    done = set()
    pending = {}
    for _round in range(4):
        progressed = False
        for q in schema:
            key = str(q["no"])
            if key in done:
                continue
            if not _visible(drv, q["div"]):
                pending[key] = q.get("title", key)
                continue
            ans = reply.get(key)
            if ans in (None, "", []) and q["type"] != "multi":
                done.add(key)
                continue

            div = q["div"]
            num = q["div"]

            # 人先看一眼题目
            wait(0.5, 1.4)
            if f and rng.random() < 0.25:
                drv.execute_script(f"window.scrollBy(0, {rng.randint(60, 170)})")

            if q["type"] == "single":
                idx = q["options"].index(ans) + 1
                wait(0.4, 1.2)
                _safe_click(drv, _opt_el(drv, div, idx))
                wait(0.2, 0.5)
                if not _checked(drv, num, idx):
                    say(f"第{q['no']}题点选后状态未生效", "warn")

            elif q["type"] == "multi":
                picked = 0
                for opt in (ans or []):
                    if opt not in q["options"]:
                        continue
                    idx = q["options"].index(opt) + 1
                    wait(0.35, 1.0)
                    _safe_click(drv, _opt_el(drv, div, idx))
                    wait(0.15, 0.4)
                    if _checked(drv, num, idx):
                        picked += 1
                if picked == 0:
                    # 兜底：这一份多选一个都没点上，勾第一项
                    _safe_click(drv, _opt_el(drv, div, 1))
                    say(f"第{q['no']}题答案全空，兜底勾了第一项", "warn")

            elif q["type"] == "text":
                el = drv.find_element(By.CSS_SELECTOR, f"#q{num}")
                el.clear()
                wait(0.3, 0.9)
                _type_like_human(drv, el, str(ans), f, rng)
                wait(0.1, 0.3)

            # 选中「其他」这类选项后展开的补充输入框
            _fill_attached(drv, q, ans, reply, say, f, rng)

            done.add(key)
            pending.pop(key, None)
            progressed = True
            wait(0.25, 0.7)  # 等页面把新题/新选项渲染出来

        if not progressed:
            break
        time.sleep(1.0)

    if pending:
        names = "、".join(str(v)[:14] for v in list(pending.values())[:3])
        say(f"有 {len(pending)} 题始终没出现（跳题跳过）：{names}", "info")

    # 回读页面上真正被选中的答案，作为提交证据
    actual = {}
    for q in schema:
        key = str(q["no"])
        num = q["div"]
        if q["type"] == "single":
            for i, o in enumerate(q["options"], 1):
                if _checked(drv, num, i):
                    actual[key] = o
                    break
        elif q["type"] == "multi":
            actual[key] = [o for i, o in enumerate(q["options"], 1) if _checked(drv, num, i)]
        elif q["type"] == "text":
            try:
                actual[key] = drv.find_element(By.CSS_SELECTOR, f"#q{num}").get_attribute("value")
            except Exception:
                actual[key] = ""

    wait(1.0, 2.8)  # 提交前再犹豫一下
    url_before = drv.current_url
    _safe_click(drv, drv.find_element(By.CSS_SELECTOR, "#ctlNext"))
    time.sleep(2.5)

    # 可能的确认弹窗 / 智能检测
    for sel in (".layui-layer-btn0", "#layui-layer1 .layui-layer-btn0", "a.layui-layer-btn0"):
        try:
            drv.find_element(By.CSS_SELECTOR, sel).click()
            time.sleep(1.2)
            break
        except Exception:
            continue
    try:
        drv.find_element(By.CSS_SELECTOR, "#SM_BTN_1").click()
        time.sleep(2.5)
    except Exception:
        pass

    # 风控验证：阿里云验证码，尽力点一下；过了就会继续跳转
    blocked = _pass_verify(drv, say, rng)

    # 等跳转（被拦住就不用干等了）
    for _ in range(18 if not blocked else 3):
        time.sleep(1.0)
        if drv.current_url != url_before:
            break

    after = drv.current_url
    elapsed = round(time.time() - t0, 1)
    if "complete" in after.lower() or after != url_before:
        return {"ok": True, "reason": "已跳转完成页", "actual": actual, "elapsed": elapsed}
    # 没跳转就看有没有报错提示
    try:
        errs = [e.text for e in drv.find_elements(By.CSS_SELECTOR, "div.errorMessage") if e.text.strip()]
    except Exception:
        errs = []
    diag = _snapshot(drv, "x")
    diag["blocked"] = bool(blocked) and _aliyun_shown(drv)
    return {
        "ok": False,
        "reason": "被阿里云安全验证拦住" if diag.get("blocked") else (("未跳转；页面提示: " + " / ".join(errs[:3])) if errs else "未跳转"),
        "actual": actual,
        "elapsed": elapsed,
        "diag": diag,
    }
