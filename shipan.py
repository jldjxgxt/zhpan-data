# -*- coding: utf-8 -*-
"""GitHub Actions 版 · 试盘归档（每日收盘后现算，不用本地缓存）。

原本试盘快线.py 依赖 17MB 本地日K缓存（每天增量补一根），沙箱休眠会漏。
云端改为：同花顺 v6 全量日K现算（sequoia 已验证 3053 只约 96 秒、不限流），
算法复用 sp_core._indicators/_detect_at（纯计算，与本地逐字段一致）。
输出 data/shipan.json（{日期: [信号...]}），前端从 jsDelivr 首选读取。
"""
import os, sys, json, datetime, time
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, 'lib'))
import sp_core as S
from kpl_bars import fetch_bars

UNIVERSE = os.path.join(BASE, 'data', 'universe.json')
OUT = os.path.join(BASE, 'data', 'shipan.json')
KEEP = 130
MAIN = lambda c: c.startswith('60') or (c.startswith('00') and c[2] in '0123')


def log(m): print('[%s] %s' % (datetime.datetime.now().strftime('%H:%M:%S'), m), flush=True)


def load_stocks():
    u = json.load(open(UNIVERSE, encoding='utf-8'))
    # universe.json: [{'c':code,'n':name},...]
    stocks = {}
    for x in u:
        c = x.get('c') or x.get('code')
        n = x.get('n') or x.get('name')
        if not c or not MAIN(c) or 'ST' in str(n).upper():
            continue
        stocks[c] = {'name': n, 'hybk': ''}
    return stocks


def main():
    import sys as _sys
    forced_day = None
    if '--day' in _sys.argv:
        forced_day = _sys.argv[_sys.argv.index('--day')+1]
    t0 = time.time()
    stocks = load_stocks()
    codes = sorted(stocks)
    log('主板非ST %d 只，同花顺全量日K现算' % len(codes))

    bars = fetch_bars(codes, count=KEEP, workers=12)
    log('日K到手 %d/%d，耗时 %.1fs' % (len(bars), len(codes), time.time() - t0))

    # 目标日 = 全市场日K里最新交易日（不写死本机今天，周末/节假日自然对齐）
    latest = ''
    for v in bars.values():
        d = v[0][-1] if v[0] else ''
        if len(d) == 8 and d > latest:
            latest = d
    if not latest:
        log('无有效交易日，退出')
        sys.exit(0)
    day = '%s-%s-%s' % (latest[:4], latest[4:6], latest[6:8])
    # 盘中保护：北京时间<15:05 且最新日=今天时，同花顺当日K线未收盘，回退到上一交易日
    # （云端定时是收盘后跑，正常不受影响；此保护只为手动/盘中触发兜底）
    if not forced_day:
        import datetime as _dt
        bj_now = _dt.datetime.utcnow() + _dt.timedelta(hours=8)
        today8 = bj_now.strftime('%Y%m%d')
        if latest == today8 and (bj_now.hour * 60 + bj_now.minute) < 15 * 60 + 5:
            second = ''
            for v in bars.values():
                if len(v[0]) >= 2 and v[0][-2] > second:
                    second = v[0][-2]
            if second:
                log('盘中保护：最新日%s未收盘，回退上一交易日%s' % (latest, second))
                day = '%s-%s-%s' % (second[:4], second[4:6], second[6:8])
                latest = second
    if forced_day:
        day = forced_day
    log('目标交易日 %s' % day)

    res = []
    for code in codes:
        v = bars.get(code)
        if not v or len(v[0]) < 60:
            continue
        dates, o, h, l, cl, vol, amt = v
        data = [{'date': '%s-%s-%s' % (d[:4], d[4:6], d[6:8]),
                 'open': float(o[i]), 'close': float(cl[i]), 'high': float(h[i]),
                 'low': float(l[i]), 'vol': float(vol[i])}
                for i, d in enumerate(dates)]
        # 只算目标日那根
        idx = next((i for i, b in enumerate(data) if b['date'] == day and i > 0), None)
        if idx is None:
            continue
        try:
            ind = S._indicators(data)
            r = S._detect_at(data, ind, idx)
        except Exception:
            continue
        if r is None:
            continue
        info = stocks[code]
        res.append({
            'code': code, 'name': info['name'], 'hybk': info.get('hybk', ''), 'date': day,
            'close': r['close'], 'vol_ratio': r['vol_ratio'],
            'upper_shadow_pct': r['upper_shadow_pct'], 'amplitude': r['amplitude'],
            'pct_change': r['pct_change'], 'max_rise': r['max_rise'],
            'signals': r['signals'], 'xx': r['xx'], 'bt': 1,
        })
    res.sort(key=lambda x: x['code'])

    # 读旧归档保留历史，写回最新日（空信号日不写，避免盘中半成品污染归档）
    arc = {}
    if os.path.isfile(OUT):
        try: arc = json.load(open(OUT, encoding='utf-8'))
        except Exception: pass
    # 顺带清理历史里的空壳日（信号0的半成品）
    arc = {k: v for k, v in arc.items() if not (len(k) == 10 and len(v) == 0)}
    if res:
        arc[day] = res
    else:
        log('警告：%d 无有效信号，跳过写入（保留上一交易日归档）' % day)
    json.dump(arc, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    log('完成：%s %d 条信号，总归档 %d 天，耗时 %.1fs' % (day, len(res), len(arc), time.time() - t0))


if __name__ == '__main__':
    main()
