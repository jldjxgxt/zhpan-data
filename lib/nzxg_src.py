# -*- coding: utf-8 -*-
"""N字涨停回踩X 选股器（通达信公式的 Python 真实数据实现）

公式原文（用户提供）：
  ZT:=C=H AND C>=ZTPRICE(REF(C,1),X1);
  DT:=C-L<=0.01 AND 跌幅达板;
  LBTS:=BARSLASTCOUNT(ZT);
  T1:=H<REF(H,1) OR L<REF(L,1) OR MIN(C,O)<REF(MIN(C,O),1);
  T2:=REF(ZT AND LBTS<3,1) AND ZT=0 AND DT=0 AND REF(HHV(LBTS,20)<2,3);
  N1:=BARSLAST(T2);
  XG:EVERY(T1 AND ZT=0,N1) AND N1=7;

口径：T2 日涨停（首板或2板，且前20日无连板）→ 之后连续 7 个交易日逐日走弱且不涨停
      → 第 7 个交易日收盘出信号（次日为买点观察日）。
数据：开盘啦 kpl_039 GetKLineDay_W14（非东财，真实日K）；涨停名单用 kpl_021 天梯辅助缩候选。
"""
import os
import sys
import json
import time
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tian_ti import tian_ti  # 云端内联（lib/tian_ti.py）

KURL = 'https://apphis.longhuvip.com/w1/api/index.php'
KHDR = {'User-Agent': 'curl/8.5.0'}
KCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', '_cache_nz')
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'nzxg.json')
N1_DAYS = 7          # 公式里的回踩天数，N1=7
PRE_BAN_LOOKBACK = 20  # REF(HHV(LBTS,20)<2,3) 的窗口


def limit_pct(code):
    if code.startswith(('60', '00')):
        return 0.10
    if code.startswith(('30', '68')):
        return 0.20
    if code.startswith(('9', '4', '8')):
        return 0.30
    return 0.10


def fetch_k(code, force=False):
    """日K：open/close/high/low/vol + 日期。111 根，缓存 6 小时。"""
    os.makedirs(KCACHE, exist_ok=True)
    f = os.path.join(KCACHE, code + '.json')
    if not force and os.path.exists(f) and time.time() - os.path.getmtime(f) < 6 * 3600:
        try:
            return json.load(open(f))
        except Exception:
            pass
    p = {'a': 'GetKLineDay_W14', 'st': '111', 'c': 'StockLineData', 'PhoneOSNew': '1',
         'VerSion': '5.19.0.0', 'Index': '0', 'apiv': 'w40', 'Type': 'd',
         'StockID': code, 'Is_FS': '1'}
    for _ in range(3):
        try:
            r = requests.post(KURL, data=p, headers=KHDR, timeout=20)
            j = r.json()
            x = j.get('x') or []
            y = j.get('y') or []
            v = j.get('vol') or []
            if len(x) < 30 or len(x) != len(y):
                return None
            bars = []
            for i in range(len(x)):
                o, c, h, l = [float(z) for z in y[i][:4]]
                bars.append({'d': str(x[i]), 'o': o, 'c': c, 'h': h, 'l': l,
                             'v': float(v[i]) if i < len(v) else 0})
            json.dump(bars, open(f, 'w'), ensure_ascii=False)
            return bars
        except Exception:
            time.sleep(0.4)
    return None


def calc2(bars, code):
    n = len(bars)
    lim = limit_pct(code)
    zt = [0] * n
    dt = [0] * n
    lbts = [0] * n
    t1 = [0] * n
    t2 = [0] * n
    for i in range(n):
        b = bars[i]
        pc = bars[i - 1]['c'] if i > 0 else b['o']
        up = round(pc * (1 + lim), 2)
        dn = round(pc * (1 - lim), 2)
        if b['c'] >= b['h'] - 1e-6 and b['c'] >= up - 0.005:
            zt[i] = 1
        if b['c'] <= b['l'] + 1e-6 and b['c'] <= dn + 0.005:
            dt[i] = 1
        lbts[i] = (lbts[i - 1] + 1) if (i > 0 and zt[i]) else zt[i]
        if i > 0:
            p = bars[i - 1]
            if (b['h'] < p['h'] - 1e-6) or (b['l'] < p['l'] - 1e-6) or \
               (min(b['c'], b['o']) < min(p['c'], p['o']) - 1e-6):
                t1[i] = 1
        # T2：昨日涨停且连板<3；今日不涨停不跌停；3日前那根过去20日最大连板<2
        if i >= 3 and zt[i - 1] and lbts[i - 1] < 3 and not zt[i] and not dt[i]:
            j = i - 3
            lo = max(0, j - PRE_BAN_LOOKBACK + 1)
            if max(lbts[lo:j + 1] or [0]) < 2:
                t2[i] = 1
    return {'zt': zt, 'dt': dt, 'lbts': lbts, 't1': t1, 't2': t2}


def ma_keep(bars, i):
    """现价守哪条均线（5/8/13/21/34/55/89/144/250），返回 (名称, 距离%) 或 ('破线', None)。"""
    c = bars[i]['c']
    best = None
    for n in (5, 8, 13, 21, 34, 55, 89, 144, 250):
        if i + 1 < n:
            continue
        ma = sum(b['c'] for b in bars[i + 1 - n:i + 1]) / n
        gap = (c / ma - 1) * 100
        if gap >= -0.5 and (best is None or gap < best[1]):
            best = ('MA%d' % n, round(gap, 2))
    return best or ('破线', None)


def signals(bars, code):
    """返回 [(信号日下标, T2下标)]，即 N1==7 且其后 7 根全部 T1 且不涨停。"""
    s = calc2(bars, code)
    out = []
    n = len(bars)
    for i in range(n):
        if s['t2'][i]:
            k = i + N1_DAYS
            if k >= n:
                continue
            ok = True
            for m in range(i + 1, k + 1):
                if not (s['t1'][m] and s['zt'][m] == 0):
                    ok = False
                    break
            if ok:
                out.append((k, i))
    return out, s


def trade_days(bars):
    return [b['d'] for b in bars]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default='', help='只跑某一个信号日 YYYYMMDD')
    ap.add_argument('--days', type=int, default=60, help='回溯多少个交易日')
    ap.add_argument('--force', action='store_true', help='强制刷新日K缓存')
    a = ap.parse_args()

    # 交易日历：用一只长期在市的票（贵州茅台）的日K日期序列
    ref = fetch_k('600519', a.force)
    if not ref:
        print('交易日历取不到，退出')
        return
    cal = trade_days(ref)
    if a.date:
        if a.date not in cal:
            print('该日期不是交易日或超出日K范围：', a.date)
            return
        i = cal.index(a.date)
        dates = [a.date]
        start_i = max(0, i - N1_DAYS - 30)
    else:
        start_i = max(0, len(cal) - a.days)
        dates = cal[start_i:]

    # 候选：范围内每天往前 25 天内的涨停名单并集（T2 必然落在其中）
    scan_start = max(0, start_i - N1_DAYS - 25)
    scan_dates = cal[scan_start:]
    name_of, cand = {}, set()
    t0 = time.time()
    for d in scan_dates:
        rows = tian_ti(d)
        if not rows:
            continue
        for r in rows:
            c = str(r['code'])
            name_of.setdefault(c, r['name'])
            cand.add(c)
    print('候选池 %d 只（%d 个交易日涨停名单并集，%.1fs）' % (len(cand), len(scan_dates), time.time() - t0))
    if not cand:
        print('候选为空，退出')
        return

    codes = sorted(cand)
    ks = {}
    t1_ = time.time()
    with ThreadPoolExecutor(max_workers=12) as ex:
        for c, b in zip(codes, ex.map(lambda x: fetch_k(x, a.force), codes)):
            if b:
                ks[c] = b
    print('日K到手 %d/%d（%.1fs）' % (len(ks), len(codes), time.time() - t1_))

    want = set(dates)
    hit = {d: [] for d in dates}
    cpmap = {}
    try:
        pass  # 云端无 _cp_map.json，概念留空
    except Exception:
        pass
    for c, bars in ks.items():
        sig, st = signals(bars, c)
        if not sig:
            continue
        for k, t2i in sig:
            d = bars[k]['d']
            if d not in want:
                continue
            zj = t2i - 1          # 真正的涨停日在 T2 的前一根
            if zj < 1:
                continue
            mk, mg = ma_keep(bars, k)
            hit[d].append({
                'code': c, 'name': name_of.get(c, c),
                'zt': bars[zj]['d'], 'board': st['lbts'][zj],
                'zt_pct': round((bars[zj]['c'] / bars[zj - 1]['c'] - 1) * 100, 2),
                'zt_px': round(bars[zj]['c'], 2),
                'zt_high': round(bars[zj]['h'], 2),
                'px': round(bars[k]['c'], 2),
                'pct': round((bars[k]['c'] / bars[k - 1]['c'] - 1) * 100, 2) if k > 0 else 0,
                'back_pct': round((bars[k]['c'] / bars[t2i]['c'] - 1) * 100, 2),
                'days': k - t2i,
                'low': round(min(b['l'] for b in bars[t2i:k + 1]), 2),
                'ma': mk, 'magap': mg,
                'cp': (cpmap.get(c) or [])[:2],
            })
    for d in hit:
        hit[d].sort(key=lambda z: z['back_pct'])

    prev = {}
    if os.path.exists(OUT) and not a.force:
        try:
            prev = json.load(open(OUT)).get('dates') or {}
        except Exception:
            prev = {}
    prev.update(hit)
    keep = sorted(prev)[-250:]

    out = {
        'gen': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'rule': 'N字涨停回踩X：涨停(首板/2板且前20日无连板)→连续7日走弱不涨停→第7日出信号',
        'n1': N1_DAYS,
        'src': '开盘啦 kpl_039 真实日K / kpl_021 涨停名单',
        'dates': {d: prev[d] for d in keep},
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False)
    tot = sum(len(v) for v in out['dates'].values())
    print('写入 %s：%d 个交易日 / %d 条信号' % (OUT, len(out['dates']), tot))
    for d in dates[-5:][::-1]:
        print('  %s → %d 只：%s' % (d, len(hit[d]), '、'.join(x['name'] for x in hit[d][:8])))


if __name__ == '__main__':
    main()
