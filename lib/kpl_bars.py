# -*- coding: utf-8 -*-
"""开盘啦 kpl_039 日K（GetKLineDay_W14）—— 收盘后当天数据即完整（同花顺当晚才更新当天）。
返回与 ths_bars.fetch_bars 同格式：(dates[YYYYMMDD], o[], h[], l[], cl[], vol[], amt[])。
境外可用（N字回踩云端已验证）。"""
import os, time, json, sys
import numpy as np
from concurrent.futures import ThreadPoolExecutor
import requests

KURL = 'https://apphis.longhuvip.com/w1/api/index.php'
KHDR = {'User-Agent': 'curl/8.5.0'}
# 临时缓存（云端每次全新，可不落盘；本地跑可加速）
KCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', '_cache_kpl')


def log(m):
    import datetime
    print('[%s] %s' % (datetime.datetime.now().strftime('%H:%M:%S'), m), flush=True)


def fetch_one(code, force=False):
    """返回 [{'d','o','c','h','l','v'},...] 或 None。st=150 取约150根。"""
    try:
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
        for _ in range(2):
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
                time.sleep(0.3)
        return None
    except Exception:
        return None


def fetch_bars(codes, count=130, workers=12):
    """并发取全市场，返回 dict{code: (dates, o,h,l,cl,vol,amt)}，格式同 ths_bars。"""
    out = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for c, b in zip(codes, ex.map(lambda x: fetch_one(x), codes)):
            if not b or len(b) < 60:
                continue
            b = b[-count:]
            dates = [x['d'] for x in b]
            o = [x['o'] for x in b]; h = [x['h'] for x in b]
            l = [x['l'] for x in b]; cl = [x['c'] for x in b]; vol = [x['v'] for x in b]
            amt = [vol[i] * cl[i] for i in range(len(b))]
            out[c] = (dates, np.array(o), np.array(h), np.array(l),
                      np.array(cl), np.array(vol), np.array(amt))
    return out
