# WJX Quota Filler

按「精确配额」向问卷星问卷批量提交答卷的桌面工具：给定总份数与每题每个选项要几份，程序自动把配额拆成一份份具体答卷，逐份填写并提交，最后回读页面核对实际分布。

> **用途声明**：仅用于**你自己拥有或获授权**的问卷，典型场景是给教学/演示准备一份结构可控的合成数据集。请勿用于他人正在收集的真实调研，也不要把生成的数据当作真实回收数据发表。

---

## 功能

- **按份数配额**，不是按概率随机：写「A 选 10 份、B 选 6 份」，结果就是 10 份和 6 份
- **填完回读**：提交前把页面上的实际选中项读回来，和目标逐题比对
- **题型覆盖**：单选、多选（含「最多选 N 项」）、填空、矩阵/量表题
- **跳题感知**：被跳题逻辑隐藏的题自动跳过，不会卡在必答校验上
- **网页控制台**：本地 `http://127.0.0.1:8766`，填份数、配配额、看实时日志
- **节奏可调**：每份之间的间隔、单题停顿都能配，避免密集请求

## 目录

```
engine.py        浏览器驱动、答题动作、提交与回读
planner.py       配额 → 每份答卷 的分配器（含校验）
router_fill.py   逐份执行器（含矩阵题支持）
server.py        本地控制台后端（http.server，无第三方框架）
web/index.html   控制台前端（单文件）
batch_fill.py    命令行批量执行
build.bat        用 PyInstaller 打包成单文件 exe
```

## 环境

- Windows 10/11
- Python 3.10+
- Chrome / Edge（版本需与 chromedriver 匹配）

```bash
pip install -r requirements.txt
```

chromedriver 需自行下载并放到 `drivers/` 下，或在 `engine.py` 顶部改 `CHROMEDRIVER` 路径。

## 使用

### 1. 抓问卷结构

程序需要知道每道题的题型和选项顺序。先打开目标问卷跑一次结构抓取，生成 `schema.json`：

```bash
python probe_schema.py
```

`schema.json` 结构：

```json
{
  "url": "https://v.wjx.cn/vm/XXXXXX.aspx",
  "title": "问卷标题",
  "questions": [
    {"no": 1, "type": "single", "required": true, "title": "题干", "options": ["A", "B"]},
    {"no": 11, "type": "matrix", "required": true, "title": "题干",
     "rows": ["行1", "行2"], "cols": ["列1", "列2"], "dvals": [1, 2]}
  ]
}
```

### 2. 写配额

每题的答案是一个字典，键是选项文本，值是份数：

```python
quota = {
    "1": {"18–24岁": 20, "25–30岁": 30, "31–40岁": 20, "其他": 16},
    "7": {"已完成装修": 15, "近期搬家": 20},          # 多选：表示该选项被勾上的份数
}
```

单选、填空的合计必须等于总份数；多选各自独立，取值 0~总份数。

### 3. 生成并提交

```python
from planner import build
plans = build(total=86, schema=schema, quota=quota)
```

```bash
python batch_fill.py 0 86      # 从第 1 份跑到第 86 份
```

或者跑网页控制台：

```bash
python server.py               # 打开 http://127.0.0.1:8766
```

## 节奏与风控

`router_fill.py` 里有两个参数值得按需调整：

```python
gap = rng.uniform(90, 240)          # 每份之间的随机间隔（秒）
if (i + 1) % 12 == 0:
    gap += rng.uniform(360, 900)    # 每 12 份歇一段
```

问卷星有频率风控：同一 IP 短时间大量提交会触发验证码、标记无效答卷或封 IP。**密集提交是自找麻烦**，把间隔拉开、加随机长歇，比换代理更有效。

## 已知限制

- 依赖页面 DOM，问卷星改版后选择器需要跟着改（改 `engine.py` 里的 `_opt_el` / 矩阵定位部分）
- 矩阵题按 `tr[fid='qN_row'] a[dval=k]` 定位，若问卷用了不同的矩阵皮肤需要调整
- 打包成 exe 后若报 `Could not create temporary directory!`，是 PyInstaller 自解压目录权限问题，**优先用源码运行**

## 许可

MIT，见 [LICENSE](LICENSE)。

早期原型参考过 [Zemelee/wjx](https://github.com/Zemelee/wjx) 的题型判断思路，当前实现为重写。
