# -*- coding: utf-8 -*-
"""同花顺全量日K（sequoia 已验证：并发12、3053只约96秒、不限流）"""
import os, json, time, requests, numpy as np
from concurrent.futures import ThreadPoolExecutor
BASE=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def log(m): print(m, flush=True)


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
        base, do, dh, dc = px[k * 4:k * 4 + 4]
        if base <= 0:
            continue
        dates.append('%d%04d' % (year, md))
        # 同花顺 v6 编码4值=(最低价L, 开盘-L, 最高-L, 收盘-L)，单位0.01
        # 实测 000428 1208: (333,11,23,8) → L3.33 O3.44 H3.56 C3.41，与本地缓存逐位一致
        l.append(base / 100.0); o.append((base + do) / 100.0)
        h.append((base + dh) / 100.0); cl.append((base + dc) / 100.0)
        v = vols[k] if k < len(vols) else 0
        vol.append(v / 100.0)  # 股→手，与腾讯口径一致
        amt.append(v * (base + dc) / 100.0)  # 股数*均价≈成交额
    if len(dates) < 3:
        return None
    # 只保留最近 count 根（试盘算法看最近K线；原逻辑从头取会拿到1997年数据）
    dates,o,h,l,cl,vol,amt = dates[-count:],o[-count:],h[-count:],l[-count:],cl[-count:],vol[-count:],amt[-count:]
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

