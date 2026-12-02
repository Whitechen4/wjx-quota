"""配额计划器：把「第1题 A 选 10 份、B 选 6 份」变成每一份答卷的具体答案。

配额语义：
- 单选 / 填空：{选项: 份数}，合计必须等于 total。
- 多选：{选项: 份数}，表示这个选项要在多少份里被勾上，各自独立，0~total。
"""
import json
import os
import random


def load_schema(path=None):
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate(total, schema, quota):
    """返回 (ok, 错误列表)。错误是给人看的短句。"""
    errs = []
    if total < 1:
        errs.append("份数至少要 1 份")
    for q in schema:
        key = str(q["no"])
        qd = quota.get(key) or {}
        if q["type"] in ("single", "text"):
            s = sum(int(v) for v in qd.values())
            if s != total:
                errs.append(f"第{q['no']}题合计 {s} 份，应该等于 {total} 份（差 {total - s:+d}）")
        elif q["type"] == "multi":
            for opt, c in qd.items():
                if int(c) > total or int(c) < 0:
                    errs.append(f"第{q['no']}题「{opt}」写了 {c} 份，超出 0~{total} 范围")
    return (len(errs) == 0), errs


def build(total, schema, quota, seed=None, texts=None):
    """生成 total 份答卷，每份是 {题号: 答案}。

    texts: {题号: {选项: 补充文本}}，用于「其他」这类选中后要填内容的选项。
    """
    rng = random.Random(seed)
    columns = {}

    for q in schema:
        key = str(q["no"])
        qd = {k: int(v) for k, v in (quota.get(key) or {}).items() if int(v) > 0}

        if q["type"] in ("single", "text"):
            seq = []
            for opt, c in qd.items():
                seq.extend([opt] * c)
            if len(seq) < total:  # 没配满的部分随机补
                pool = list(qd) or (q["options"] or [""])
                seq.extend(rng.choice(pool) for _ in range(total - len(seq)))
            rng.shuffle(seq)
            columns[key] = seq[:total]

        elif q["type"] == "multi":
            flags = {}
            for opt, c in qd.items():
                arr = [True] * c + [False] * (total - c)
                rng.shuffle(arr)
                flags[opt] = arr

            rows = [set(opt for opt, arr in flags.items() if arr[i]) for i in range(total)]
            all_opts = list(qd) or (q["options"] or [])
            biggest = max(qd, key=qd.get) if qd else None

            # 问卷星要求多选至少选一个。遇到全空的那一份，把别的行里
            # 某个勾选「挪」过来——总数不变，所以配额依然精确。
            for i in range(total):
                if rows[i]:
                    continue
                moved = False
                for opt in list(flags):
                    donors = [j for j in range(total) if opt in rows[j] and len(rows[j]) >= 2]
                    if donors:
                        j = rng.choice(donors)
                        rows[j].discard(opt)
                        rows[i].add(opt)
                        moved = True
                        break
                if not moved:
                    # 挪不动说明配额总和本来就小于份数，只能额外补一项
                    rows[i].add(biggest or rng.choice(all_opts))

            columns[key] = [sorted(r) for r in rows]

    replies = [{k: columns[k][i] for k in columns} for i in range(total)]
    if texts:
        for r in replies:
            r["_texts"] = texts
    return replies


def describe(total, schema, replies):
    """统计实际生成结果，用来核对配额有没有落到位。"""
    out = []
    for q in schema:
        key = str(q["no"])
        counts = {}
        for r in replies:
            v = r.get(key)
            if q["type"] == "multi":
                for opt in (v or []):
                    counts[opt] = counts.get(opt, 0) + 1
            elif v:
                counts[v] = counts.get(v, 0) + 1
        out.append({"no": q["no"], "title": q["title"], "counts": counts})
    return out


def blank_quota(schema, total):
    """生成一份均分的初始配额，方便页面上直接改。"""
    quota = {}
    for q in schema:
        key = str(q["no"])
        opts = q["options"]
        if not opts:
            continue
        # 单选/填空：均分；多选：给个保守的 30%
        base = total // len(opts)
        rem = total % len(opts)
        quota[key] = {}
        for i, o in enumerate(opts):
            quota[key][o] = base + (1 if i < rem else 0)
    return quota
