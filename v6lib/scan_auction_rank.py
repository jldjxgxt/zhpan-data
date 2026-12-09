# -*- coding: utf-8 -*-
"""全市场竞价抢筹扫描（eltdx · 通达信 7709）

指标（9:15–9:25 开盘竞价）：
  amt      09:25 竞价成交额（万）—— 关注度
  mv       09:25 匹配量（手）
  late     尾段增量比 = (9:25 匹配量 − 9:20 匹配量) / 9:25 匹配量
           → 越高说明筹码是临近 9:25 才抢进来的
  lift     竞价抬升 = 9:25 价 / 9:20 价 − 1
  uv       09:25 未匹配量（手）+ 方向
  decay    未匹配衰减率 = 1 − (9:25 未匹配 / 9:20 前未匹配峰值)
           → 越高说明 9:20 前堆的买单最后消失了（撤单 / 价格上移后失效）
           → **>70% 的票盘口是空的**，抬升多半是假象
  score    综合分 = lift×3 + 买盘×30 + 尾段微调 + 规模 + decay 惩罚

用法：
    python3 scan_auction_rank.py 2026-10-23 [--limit 3000]
产出：output/竞价抢筹_YYYYMMDD.json
"""
import glob
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from eltdx import TdxClient

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = os.path.join(HERE, "names.json")


def sym(c):
    if c[0] == "6":
        return "sh" + c
    if c[0] in "48":
        return "bj" + c
    return "sz" + c


def parse_time(t):
    a = t.split(":")
    return int(a[0]) * 3600 + int(a[1]) * 60 + int(a[2])


def analyse(series):
    """从 AuctionSeries 抽指标"""
    pts = [p for p in series.points if p.time_label < "09:26"]
    if len(pts) < 5:
        return None
    end = pts[-1]
    # 9:20 附近的点（最接近 09:20:00 且不晚于它）
    tgt = 9 * 3600 + 20 * 60
    before = [p for p in pts if parse_time(p.time_label) <= tgt]
    base = before[-1] if before else pts[0]

    mv_end = int(end.matched_volume or 0)
    mv_base = int(base.matched_volume or 0)
    if mv_end <= 0:
        return None

    late = max(0.0, (mv_end - mv_base) / mv_end)
    lift = (end.price / base.price - 1) * 100 if base.price else 0
    uv = int(end.unmatched_volume or 0)
    dir_buy = (end.unmatched_direction_raw or 0) > 0
    amt_raw = (end.matched_amount_estimated or 0) / 1e4

    # 9:20 前的未匹配峰值 → 9:25 残留，比值即衰减率
    peak_uv = max((int(p.unmatched_volume or 0) for p in pts), default=0)
    decay = 0.0
    if peak_uv >= 1000:                      # 峰值太小没有统计意义
        decay = max(-1.0, min(1.0, 1 - uv / peak_uv))

    # 抬升与买盘主导；尾段只在明显超过常态(75%)时加分；规模做小幅加权
    score = (lift * 3
             + (min(uv / mv_end, 0.4) * 30 * min(1.0, amt_raw / 2000) if dir_buy else -6)
             + max(0.0, late * 100 - 75) * 0.4
             + min(amt_raw / 1200, 3) * 3
             - max(0.0, decay - 0.5) * 60)     # 衰减超 50% 开始重罚
    return {"p": round(end.price, 2), "mv": mv_end, "mv0": mv_base,
            "late": round(late * 100, 1), "lift": round(lift, 2),
            "uv": uv, "buy": dir_buy,
            "amt": round(amt_raw, 0),
            "decay": round(decay * 100, 1),
            "peak": peak_uv,
            "n": len(pts), "score": round(score, 1),
            "t": end.time_label}


def main():
    os.makedirs(os.path.join(HERE,"out"),exist_ok=True)
    day = sys.argv[1] if len(sys.argv) > 1 else "2026-10-23"
    limit = 6000
    only = None
    for a in sys.argv:
        if a.startswith("--limit"):
            limit = int(a.split("=")[1]) if "=" in a else limit
        elif a.startswith("--codes="):
            only = [c.strip().zfill(6) for c in a.split("=", 1)[1].split(",") if c.strip()]

    names = json.load(open(NAMES, encoding="utf-8"))
    if only:
        # 定点扫：只拉指定票（V6 定盘只用昨日首板池，全市场扫描纯属浪费）
        codes = [c for c in only if c[:2] in ("60", "00")]
        print("定点扫描 %d 只（%s）" % (len(codes), day))
    else:
        codes = [c for c, n in names.items()
                 if c[:2] in ("60", "00")
                 and n and "ST" not in n.upper() and "退" not in n]
        codes = codes[:limit]
        print("扫描 %d 只（%s）" % (len(codes), day))

    t0 = time.time()
    out, err = [], 0
    with TdxClient.from_hosts(pool_size=12, probe_hosts=True, timeout=15) as c:
        def one(code):
            for attempt in range(2):
                try:
                    s = c.auctions.series(sym(code), date=day)
                    r = analyse(s)
                    if r:
                        r["code"] = code
                        r["name"] = names.get(code, "")
                        return r
                except Exception:
                    pass
            return None

        with ThreadPoolExecutor(max_workers=16) as ex:
            for i, r in enumerate(ex.map(one, codes)):
                if r:
                    out.append(r)
                if (i + 1) % 500 == 0:
                    print("  %d/%d  已命中 %d  用时 %.0fs" % (
                        i + 1, len(codes), len(out), time.time() - t0))

    dt = time.time() - t0
    print("\n有效 %d 只，耗时 %.0fs" % (len(out), dt))

    # 只保留有规模的（竞价额 >= 200 万），避免僵尸股
    pool = [x for x in out if x["amt"] >= 200]
    print("竞价额 ≥200 万：%d 只" % len(pool))

    top = sorted(pool, key=lambda x: -x["score"])[:80]
    print("\n%-6s %-8s %6s %6s %6s %6s %7s %6s %7s" % (
        "代码", "名称", "竞价", "额万", "匹配", "尾段%", "抬升%", "衰减%", "分"))
    print("-" * 74)
    for x in top[:30]:
        flag = "假" if x["decay"] > 70 else ("真" if x["decay"] < 30 else " ")
        print("%-6s %-8s %6.2f %6.0f %6.1f万 %5.1f%% %+6.2f%% %5.0f%%%s %7.1f" % (
            x["code"], x["name"], x["p"], x["amt"], x["mv"] / 1e4, x["late"],
            x["lift"], x["decay"], flag, x["score"]))

    if not out:
        # 非交易日 / 未开盘：不写空文件，免得下次读出来是一片空白
        print("\n该日无竞价数据（非交易日或未开盘），不生成文件")
        return

    p = os.path.join(HERE, "out", "竞价抢筹_%s.json" % day.replace("-", ""))
    json.dump({"ok": True, "date": day, "n": len(out), "rows": sorted(pool, key=lambda x: -x["score"])},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print("\n已写", p)


if __name__ == "__main__":
    main()
