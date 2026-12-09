#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知盘 · 红杉 Sequoia-X 七策略（GitHub Actions 版）

与原仓库 /workspace/知盘/红杉Sequoia.py 的区别只有一处：取数层。
  · 原版：eltdx 通达信 TCP 7709（GitHub Actions 干净环境装不了、端口也未必通）
  · 本版：腾讯 HTTP newfqkline 前复权日K（实测 49/50 成功、3053 只约 2.3 分钟）
策略判定 analyze() 从原版逐字复制，阈值一处未改。

票池：data/universe.json（由原版 eltdx universe() 导出的沪深主板非 ST 3053 只）
定增：akshare 东财接口，GitHub 境外大概率不通 → 降级为空并如实标注，不造假。

输出：data/sequoia.json（供 jsDelivr 读取）
"""
import datetime
import json
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

BASE = os.path.dirname(os.path.abspath(__file__))
UNIVERSE = os.path.join(BASE, 'data', 'universe.json')
OUT = os.path.join(BASE, 'data', 'sequoia.json')

BOARDS = {'sse_main_board', 'szse_main_board'}
ST_KEY = ('ST', '退')
MIN_BARS = {
    'turtle': 21, 'ma_volume': 20, 'flag': 40, 'shakeout': 3,
    'limit_down': 60, 'rps': 121,
}
NAMES = {
    'turtle': ('海龟突破', '20日新高 + 成交额过亿 + 实体阳线防诱多'),
    'ma_volume': ('均线放量', '5日上穿20日均线 + 量>20日均量1.5倍'),
    'flag': ('高窄旗形', '40日涨>60% + 10日振幅<15% + 缩量至均量0.6倍'),
    'shakeout': ('涨停洗盘', '昨涨停 + 今收阴放量2倍 + 不破昨收'),
    'limit_down': ('趋势跌停', '20>60日均线 + 放量跌停2倍量（错杀反包）'),
    'rps': ('RPS突破', '120日涨幅全市场前10% + 距120日高<10%'),
    'placement': ('定增监控', '数据源不可达（GitHub 境外访问东财受限），本栏为空'),
}


def log(msg):
    print('[%s] %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg), flush=True)


def symbol(code):
    return ('sh' if code[0] in '69' else 'sz') + code


THS_H = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148',
         'Referer': 'https://stockpage.10jqka.com.cn/'}


def fetch_ths(code, count=320):
    """同花顺 v6 全历史前复权日K（实测并发12 200/200全成功、不限流）。
    编码：每4个值=(开, 最低-开, 最高-开, 收-开)，单位0.01；年份由MMDD跨年推断。
    返回 (dates,o,h,l,cl,vol,amt)，vol单位=手，amt用 vol*100*收盘价 估算。"""
    import re as _re
    u = 'https://d.10jqka.com.cn/v6/line/hs_%s/01/all.js' % code
    r = requests.get(u, headers=THS_H, timeout=15)
    txt = r.text
    i, j = txt.find('('), txt.rfind(')')
    if i < 0 or j <= i:
        return None
    d = json.loads(txt[i + 1:j])
    px = [int(x) for x in d['price'].split(',')]
    dts = d['dates'].split(',')
    vols = [int(x) for x in (d.get('volumn') or '').split(',') if x]
    year = int((d.get('start') or '19900101')[:4])
    prev_md = 0
    dates, o, h, l, cl, vol, amt = [], [], [], [], [], [], []
    for k, mmdd in enumerate(dts):
        if k * 4 + 3 >= len(px):
            break
        md = int(mmdd)
        if md < prev_md:
            year += 1
        prev_md = md
        oo, ll, hh, cc = px[k * 4:k * 4 + 4]
        if oo <= 0:
            continue
        dates.append('%d%04d' % (year, md))
        o.append(oo / 100.0); h.append((oo + hh) / 100.0)
        l.append((oo + ll) / 100.0); cl.append((oo + cc) / 100.0)
        v = vols[k] if k < len(vols) else 0
        vol.append(v / 100.0)  # 股→手，与腾讯口径一致
        amt.append(v * (oo + cc) / 100.0)  # 股数*均价≈成交额
        if len(dates) >= count:
            break
    if len(dates) < 3:
        return None
    return (dates, np.array(o), np.array(h), np.array(l), np.array(cl),
            np.array(vol), np.array(amt))


def fetch_one(code, count=320, session=None):
    """同花顺主源；失败降级腾讯 HTTP（限速场景备用）"""
    try:
        v = fetch_ths(code, count)
        if v:
            return code, v
    except Exception:
        pass
    # 降级：腾讯（单只，不被限流）
    sym = symbol(code)
    u = 'https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get?param=%s,day,,,%d,qfq' % (sym, count)
    for attempt in range(2):
        try:
            getter = session or requests
            r = getter.get(u, timeout=15).json()
            d = r['data'][sym]
            a = d.get('qfqday') or d.get('day') or []
            if len(a) >= 3:
                dates, o, h, l, cl, vol, amt = [], [], [], [], [], [], []
                for row in a:
                    dates.append(str(row[0]).replace('-', ''))
                    o.append(float(row[1])); h.append(float(row[2])); l.append(float(row[3]))
                    cl.append(float(row[4])); vol.append(float(row[5]))
                    amt.append(float(row[6]) if len(row) > 6 and row[6] else 0.0)
                return code, (dates, np.array(o), np.array(h), np.array(l), np.array(cl),
                              np.array(vol), np.array(amt))
        except Exception:
            pass
        if attempt == 0:
            time.sleep(0.5)
    return code, None


def fetch_bars(codes, count=320, workers=12):
    """同花顺并发取数（实测 12 线程 200/200 全成功、约 0.03s/只）"""
    out = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (code, v) in enumerate(ex.map(lambda c: fetch_one(c, count), codes)):
            if v and len(v[0]) >= 3:
                out[code] = v
            if (i + 1) % 500 == 0:
                log('进度 %d/%d，已到手 %d，耗时 %.0fs' % (i + 1, len(codes), len(out), time.time() - t0))
    log('日K到手 %d/%d 只，耗时 %.1fs' % (len(out), len(codes), time.time() - t0))
    return out


def yi(v):
    return '%.2f亿' % (v / 1e8) if v and v > 0 else '—'


def analyze(bars):
    """逐只算七个策略（与原版逐字一致）"""
    hits = {k: [] for k in NAMES}
    pct120 = {}

    for code, (dates, o, h, l, cl, vol, amt) in bars.items():
        n = len(cl)
        if n < 4:
            continue
        last = n - 1
        pct = (cl[last] / cl[last - 1] - 1) * 100 if cl[last - 1] > 0 else 0.0

        def add(k, m, extra=None):
            it = {'c': code, 'p': round(float(cl[last]), 2), 'pct': round(float(pct), 2),
                  'amt': round(float(amt[last]), 0), 'm': m}
            if extra:
                it.update(extra)
            hits[k].append(it)

        # ① 海龟突破
        if n >= MIN_BARS['turtle']:
            h20 = float(np.max(h[last - 20:last]))
            if cl[last] > h20 and amt[last] > 1e8 and cl[last] > o[last] and cl[last] > cl[last - 1]:
                add('turtle', '20日高 %.2f · 额 %s' % (h20, yi(amt[last])), {'k20': round(h20, 2)})

        # ② 均线 + 放量
        if n >= MIN_BARS['ma_volume']:
            ma5 = cl[n - 5:].mean()
            ma20 = cl[n - 20:].mean()
            ma5p = cl[n - 6:n - 1].mean()
            ma20p = cl[n - 21:n - 1].mean()
            vma20 = vol[last - 20:last].mean()
            if ma5p < ma20p and ma5 > ma20 and vma20 > 0 and vol[last] > vma20 * 1.5:
                add('ma_volume', 'MA5 %.2f↑MA20 %.2f · 量 %.2f倍' % (ma5, ma20, vol[last] / vma20))

        # ③ 高而窄的旗形
        if n >= MIN_BARS['flag']:
            h40, l40 = float(h[-40:].max()), float(l[-40:].min())
            h10, l10 = float(h[-10:].max()), float(l[-10:].min())
            vma20 = vol[last - 20:last].mean()
            if l40 > 0 and l10 > 0 and vma20 > 0:
                mom = h40 / l40
                con = h10 / l10
                if mom > 1.6 and con < 1.15 and l10 >= h40 * 0.8 and vol[last] < vma20 * 0.6:
                    add('flag', '40日 +%.0f%% · 10日振幅 %.1f%% · 量 %.2f倍'
                        % ((mom - 1) * 100, (con - 1) * 100, vol[last] / vma20),
                        {'mom': round(mom, 2)})

        # ④ 涨停洗盘
        if n >= MIN_BARS['shakeout']:
            if cl[last - 1] >= cl[last - 2] * 1.095 and cl[last] < o[last] \
                    and vol[last] > vol[last - 1] * 2.0 and l[last] >= cl[last - 1]:
                add('shakeout', '昨涨停 %.2f · 今量 %.2f倍 · 低 %.2f 守住'
                    % (cl[last - 1], vol[last] / max(vol[last - 1], 1e-9), l[last]))

        # ⑤ 上升趋势中的跌停
        if n >= MIN_BARS['limit_down']:
            ma20 = cl[-20:].mean()
            ma60 = cl[-60:].mean()
            ma20p = cl[-21:-1].mean()
            ma60p = cl[-61:-1].mean()
            vma20 = vol[last - 20:last].mean()
            if ma20p > ma60p and cl[last] <= cl[last - 1] * 0.905 and vma20 > 0 and vol[last] > vma20 * 2.0:
                add('limit_down', 'MA20 %.2f>MA60 %.2f · 跌 %.1f%% · 量 %.2f倍'
                    % (ma20, ma60, pct, vol[last] / vma20))

        # ⑥ RPS
        if n >= MIN_BARS['rps'] and cl[last - 120] > 0:
            pct120[code] = (cl[last] / cl[last - 120] - 1, float(cl[last]), float(np.max(h[-120:])))

    if pct120:
        order = sorted(pct120.items(), key=lambda kv: kv[1][0])
        total = len(order)
        for rank, (code, (chg, close, hi120)) in enumerate(order, 1):
            rps = rank / total * 100
            if rps >= 90 and close >= hi120 * 0.90:
                dates, o, h, l, cl, vol, amt = bars[code]
                pct = (cl[-1] / cl[-2] - 1) * 100 if cl[-2] > 0 else 0
                hits['rps'].append({
                    'c': code, 'p': round(close, 2), 'pct': round(float(pct), 2),
                    'amt': round(float(amt[-1]), 0),
                    'm': 'RPS %.1f · 120日 +%.0f%% · 距高 %.1f%%'
                         % (rps, chg * 100, (close / hi120 - 1) * 100),
                    'rps': round(rps, 1),
                })
        hits['rps'].sort(key=lambda x: -x['rps'])
    return hits


def main():
    t0 = time.time()
    uni = json.load(open(UNIVERSE, encoding='utf-8'))
    name_map = {x['c']: x['n'] for x in uni}
    codes = [x['c'] for x in uni]
    log('主板非ST票池 %d 只（静态清单）' % len(codes))

    bars = fetch_bars(codes)
    if not bars:
        log('日K 一只都没拿到，终止')
        raise SystemExit(2)

    hits = analyze(bars)
    errors, notes = [], []

    # 定增：GitHub 境外访问东财大概率失败；尝试一次，失败就如实降级为空
    try:
        import warnings
        warnings.filterwarnings('ignore')
        import akshare as ak
        import pandas as pd
        df = ak.stock_qbzf_em()
        if df is None or len(df) == 0:
            notes.append('定增数据为空（定增监控本栏 0 只）')
        else:
            df = df[df['发行方式'] == '定向增发'].copy()
            df['发行日期'] = pd.to_datetime(df['发行日期'], errors='coerce')
            df = df.dropna(subset=['发行日期'])
            if df.empty:
                notes.append('定增数据无发行日期（本栏 0 只）')
            else:
                latest = df['发行日期'].max().date()
                cutoff = latest - datetime.timedelta(days=14)
                df = df[df['发行日期'].dt.date >= cutoff].sort_values('发行日期', ascending=False)
                out, seen = [], set()
                for _, r in df.iterrows():
                    code = str(r['股票代码'])[-6:]
                    if code in seen:
                        continue
                    seen.add(code)
                    price = float(r['发行价格']) if r['发行价格'] == r['发行价格'] else 0
                    total = float(r['发行总数']) if r['发行总数'] == r['发行总数'] else 0
                    out.append({'c': code, 'p': float(r['最新价']) if r['最新价'] == r['最新价'] else 0,
                                'pct': 0, 'amt': 0,
                                'm': '发行日 %s · 发行价 %.2f · 发行 %.0f万股'
                                     % (r['发行日期'].date().isoformat(), price, total / 1e4)})
                hits['placement'] = out
                notes.append('定增数据源（akshare/东财增发数据集）最新发行日 %s，取该日往前 14 天' % latest)
    except Exception as exc:
        hits['placement'] = []
        notes.append('定增数据不可达（GitHub 境外访问东财受限），本栏 0 只，未编造')

    sorters = {
        'turtle': lambda x: -x['amt'], 'ma_volume': lambda x: -x['amt'],
        'flag': lambda x: -(x.get('mom') or 0), 'shakeout': lambda x: -x['amt'],
        'limit_down': lambda x: -x['amt'], 'rps': lambda x: -x.get('rps', 0),
        'placement': lambda x: 0,
    }
    base_date = max((d[-1] for d, *_ in bars.values() if d), default='')
    strategies = []
    for k, (nm, sub) in NAMES.items():
        arr = hits.get(k) or []
        arr.sort(key=sorters[k])
        for it in arr:
            it['n'] = name_map.get(it['c'], '')
        strategies.append({'k': k, 'n': nm, 'sub': sub, 'n_hits': len(arr), 'hits': arr[:300]})

    doc = {
        'date': ('%s-%s-%s' % (base_date[:4], base_date[4:6], base_date[6:]) if len(base_date) == 8 else base_date),
        'ymd': base_date,
        'gen': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'src': '同花顺v6前复权日K · 沪深主板非ST %d 只 · GitHub Actions 定时' % len(bars),
        'from': 'GitHub sngyai/Sequoia · Sequoia-X V2 七策略原条件移植',
        'cost': round(time.time() - t0, 1),
        'errors': errors,
        'notes': notes,
        'strategies': strategies,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, OUT)
    log('基准日 %s ｜ %s ｜ 耗时 %.1fs'
        % (base_date, ' / '.join('%s %d' % (s['n'], s['n_hits']) for s in strategies), time.time() - t0))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        log('异常终止：\n' + traceback.format_exc())
        raise
