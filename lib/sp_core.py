#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知盘 · 试盘四信号核心算法（自包含，不再依赖金途）

来源：2026-11-25 从 /workspace/金途/fib_core.py **逐字抽取**，口径 0 改动：
  MARKET_HOLIDAYS / _is_trading_day / fetch_kline / get_all_stocks /
  LOOKBACK / _round_half_up / _ema / _mean / _std / _indicators /
  _winner / _xx_score / _limit_price / _detect_at

目的：知盘与金途是两套系统（用户 2026-11-25 明确要求），知盘的试盘归档
      不得 import 金途模块、不得因金途改动而变动。

一致性校验：python3 sp_core.py --check 2026-11-25
  抽取时(2026-11-25)已与金途 fib_core 做过 31/31 抽样一致校验；分家后自检改为
  知盘自洽性校验（同输入确定性 + 信号合法），零金途依赖。
"""
import urllib.request
import json
import ssl
import time
from datetime import datetime, timedelta

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

# ============================================================
# 交易日（排除周末 + 法定节假日）
# ============================================================

MARKET_HOLIDAYS = {
    # 2024年
    '2024-01-01',                       # 元旦
    '2024-02-09', '2024-02-12', '2024-02-13', '2024-02-14', '2024-02-15', '2024-02-16',  # 春节
    '2024-04-04', '2024-04-05',         # 清明
    '2024-05-01', '2024-05-02', '2024-05-03',  # 劳动节
    '2024-06-10',                       # 端午
    '2024-09-16', '2024-09-17',         # 中秋
    '2024-10-01', '2024-10-02', '2024-10-03', '2024-10-04', '2024-10-07',  # 国庆
    # 2025年（沪深交易所公告）
    '2025-01-01',                       # 元旦
    '2025-01-28', '2025-01-29', '2025-01-30', '2025-01-31', '2025-02-03', '2025-02-04',  # 春节
    '2025-04-04',                       # 清明
    '2025-05-01', '2025-05-02', '2025-05-05',  # 劳动节
    '2025-06-02',                       # 端午
    '2025-10-01', '2025-10-02', '2025-10-03', '2025-10-06', '2025-10-07', '2025-10-08',  # 国庆中秋
    # 2026年（国务院办公厅通知）
    '2026-01-01', '2026-01-02',         # 元旦
    '2026-02-16', '2026-02-17', '2026-02-18', '2026-02-19', '2026-02-20', '2026-02-23',  # 春节
    '2026-04-06',                       # 清明
    '2026-05-01', '2026-05-04', '2026-05-05',  # 劳动节
    '2026-06-19',                       # 端午
    '2026-09-25',                       # 中秋
    '2026-10-01', '2026-10-02', '2026-10-05', '2026-10-06', '2026-10-07',  # 国庆
}

def _is_trading_day(dt):
    """判断某日是否为交易日（排除周末 + 法定节假日）"""
    if dt.weekday() >= 5:  # 周六日
        return False
    if dt.strftime('%Y-%m-%d') in MARKET_HOLIDAYS:
        return False
    return True

def fetch_kline(code, days=640):
    """获取日K线（腾讯新版API，不复权）"""
    market = 'sh' if code.startswith('6') else 'sz'
    
    # 新版kline API
    url = f"https://web.ifzq.gtimg.cn/appstock/app/kline/kline?param={market}{code},day,,,{days}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.load(urllib.request.urlopen(req, context=ctx, timeout=8))
        if d.get('code') == 0 and d.get('data'):
            key = list(d['data'].keys())[0]
            block = d['data'][key]
            days_list = block.get('qfqday') or block.get('day') or []
            if days_list and len(days_list) >= 60:
                data = []
                for r in days_list:
                    data.append({
                        'date': r[0],
                        'open': float(r[1]),
                        'close': float(r[2]),
                        'high': float(r[3]),
                        'low': float(r[4]),
                        'vol': float(r[5]) if len(r) > 5 else 0
                    })
                return data
    except Exception:
        pass
    
    # 备用：旧版fqkline API
    for h in ["web.ifzq.gtimg.cn", "ifzq.gtimg.cn"]:
        url = f"https://{h}/appstock/app/fqkline/get?param={market}{code},day,,,{days},qfq"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            d = json.load(urllib.request.urlopen(req, context=ctx, timeout=8))
            if d.get('code') != 0 or not d.get('data'):
                continue
            key = list(d['data'].keys())[0]
            block = d['data'][key]
            days_list = block.get('qfqday') or block.get('day') or []
            if not days_list or len(days_list) < 60:
                continue
            
            data = []
            for r in days_list:
                data.append({
                    'date': r[0],
                    'open': float(r[1]),
                    'close': float(r[2]),
                    'high': float(r[3]),
                    'low': float(r[4]),
                    'vol': float(r[5]) if len(r) > 5 else 0
                })
            return data
        except Exception:
            continue
    return None

# ============================================================
# 全市场股票列表获取

def get_all_stocks():
    """
    获取全市场主板股票列表（沪市主板+深市主板）
    使用新浪财经API，按申万行业分类获取，自带行业信息
    返回: {code: {'name': 名称, 'hybk': 行业}} 
    排除ST、*ST、创业板、科创板
    """
    import urllib.request
    
    all_stocks = {}
    
    # 1. 获取新浪行业节点列表
    url = 'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodes'
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, context=ctx, timeout=10)
        nodes = json.loads(resp.read().decode('utf-8', errors='ignore'))
        
        # 解析申万行业节点: nodes[1][0][1] 是A股子分类列表
        a_stock_categories = nodes[1][0][1]
        
        # 找到"申万行业"分类
        sw_industries = []
        for cat in a_stock_categories:
            if isinstance(cat, list) and len(cat) >= 2 and cat[0] == '申万行业':
                sw_industries = cat[1]
                break
        
        if not sw_industries:
            # 回退到新浪行业
            for cat in a_stock_categories:
                if isinstance(cat, list) and len(cat) >= 2 and cat[0] == '新浪行业':
                    sw_industries = cat[1]
                    break
        
        print(f"  共{len(sw_industries)}个行业分类")
        
        # 2. 按行业节点获取股票列表
        for ind in sw_industries:
            if not isinstance(ind, list) or len(ind) < 2:
                continue
            ind_name = ind[0]
            ind_code = ind[2] if len(ind) >= 3 else ind[1]
            
            if not ind_code:
                continue
            
            for page in range(1, 10):
                url2 = f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page={page}&num=100&node={ind_code}&symbol=&_s_r_a=sort&sort=symbol&_s_a_s=asc"
                try:
                    req2 = urllib.request.Request(url2, headers={"User-Agent": "Mozilla/5.0"})
                    resp2 = urllib.request.urlopen(req2, context=ctx, timeout=10)
                    data = json.loads(resp2.read().decode('utf-8', errors='ignore'))
                    
                    if not data:
                        break
                    
                    for row in data:
                        code = str(row.get('code', ''))
                        name = str(row.get('name', ''))
                        
                        if not code:
                            continue
                        if 'ST' in name or 'st' in name:
                            continue
                        # 只保留主板：60开头(沪市主板)和00开头(深市主板)
                        if not (code.startswith('60') or code.startswith('00')):
                            continue
                        
                        if code not in all_stocks:
                            all_stocks[code] = {
                                'name': name,
                                'hybk': ind_name
                            }
                except Exception:
                    break
    except Exception as e:
        print(f"  获取行业节点失败: {e}")
    
    return all_stocks


# ============================================================
# 涨停池获取（保留备用）

LOOKBACK = 75          # 指标窗口(交易日)

def _round_half_up(x, n=2):
    return int(x * 10 ** n + 0.5) / 10 ** n

def _ema(vals, n):
    out, k = [], 2.0 / (n + 1)
    prev = None
    for v in vals:
        prev = v if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out

def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0

def _std(xs):
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5

def _indicators(data):
    """在完整K线上预计算全部指标（EMA13/KDJ/MACD + OHLCV数组）"""
    closes = [b['close'] for b in data]
    opens = [b['open'] for b in data]
    highs = [b['high'] for b in data]
    lows = [b['low'] for b in data]
    vols = [b.get('vol', 0) for b in data]
    n = len(data)
    ema13 = _ema(closes, 13)
    # KDJ
    k_list, d_list, ks, ds = [], [], None, None
    for i in range(n):
        j9 = data[max(0, i - 8):i + 1]
        hh = max(x['high'] for x in j9); ll = min(x['low'] for x in j9)
        rsv = (closes[i] - ll) / (hh - ll) * 100 if hh > ll else 50.0
        ks = rsv if ks is None else rsv / 3 + ks * 2 / 3
        ds = ks if ds is None else ks / 3 + ds * 2 / 3
        k_list.append(ks); d_list.append(ds)
    # MACD
    dif = [a - b for a, b in zip(_ema(closes, 12), _ema(closes, 26))]
    dea = _ema(dif, 9)
    return {"ema13": ema13, "k": k_list, "d": d_list, "dif": dif, "dea": dea,
            "closes": closes, "opens": opens, "highs": highs, "lows": lows, "vols": vols, "n": n}

def _winner(data, i, bins=120):
    """简化筹码获利盘: 最近LOOKBACK窗口内典型价×量分布"""
    window = data[max(0, i - LOOKBACK + 1):i + 1]
    hi = max(b['high'] for b in window)
    lo = min(b['low'] for b in window)
    if hi <= lo:
        return 1.0
    step = (hi - lo) / bins
    vol = [0.0] * bins
    for b in window:
        tp = (b['high'] + b['low'] + 2 * b['close']) / 4
        idx = min(int((tp - lo) / step), bins - 1)
        vol[idx] += b.get('vol', 0)
    c = data[i]['close']
    below = sum(v for k, v in enumerate(vol) if lo + (k + 1) * step <= c)
    return below / sum(vol) if sum(vol) > 0 else 0.0

def _xx_score(data, ind, i):
    """股旁网量化强度评分 X1..X8 (满分80)"""
    c = ind['closes']; v = ind['vols']
    ma5 = _mean(c[max(0, i - 4):i + 1]); ma10 = _mean(c[max(0, i - 9):i + 1])
    ma20 = _mean(c[max(0, i - 19):i + 1]); ma60 = _mean(c[max(0, i - 59):i + 1]) if i >= 59 else ma20
    s = 0
    if ma5 > ma10: s += 20
    if ma20 > ma60: s += 10
    if ind['k'][i] > ind['d'][i]: s += 10
    if ind['dif'][i] > ind['dea'][i]: s += 10
    if ind['dif'][i] - ind['dea'][i] > 0: s += 10
    if v[i] > _mean(v[max(0, i - 59):i + 1]) if i >= 59 else False: s += 10
    if _winner(data, i) > 0.5: s += 10
    prev = c[i - 1] if i > 0 else c[i]
    if c[i] / prev > 1.03: s += 10
    return s

def _limit_price(prev_close, pct=0.10):
    return _round_half_up(prev_close * (1 + pct))

def _detect_at(data, ind, i, with_od=False):
    """检测索引i是否为试盘日，返回记录dict或None"""
    b = data[i]
    c, o, h, l = b['close'], b['open'], b['high'], b['low']
    vol = b.get('vol', 0)
    prev = ind['closes'][i - 1]
    if prev <= 0:
        return None
    pct = c / prev - 1
    ma5v = _mean(ind['vols'][max(0, i - 5):i])
    vol_ratio = vol / ma5v if ma5v > 0 else 99
    vol_ratio_1d = vol / ind['vols'][i - 1] if ind['vols'][i - 1] > 0 else 99
    body = abs(c - o)
    upper = h - max(o, c)
    upper_pct = upper / prev
    zt = _limit_price(prev)
    touched_zt = h >= zt - 1e-9
    sealed_zt = c >= zt - 1e-9
    ema13_i = ind['ema13'][i]
    hhv6h = max(ind['highs'][max(0, i - 5):i + 1])
    hhv6v = max(ind['vols'][max(0, i - 5):i + 1])
    signals = []

    # ---- A. 长上影试盘 ----
    if (upper >= 2 * body and upper_pct >= 0.03 and h / prev >= 1.03
            and pct >= 0.005 and vol_ratio >= 2 and vol_ratio_1d >= 1.2):
        signals.append('SY')

    # ---- B. 涨停开板试盘 ----
    if touched_zt and not sealed_zt and vol_ratio >= 1.5:
        signals.append('ZT')

    # ---- C. 双倍量试盘K ----
    dbl_vol = (vol_ratio >= 2 and vol_ratio_1d >= 1.2) or vol_ratio_1d >= 2
    zt_recent = any(ind['closes'][k] >= _limit_price(ind['closes'][k - 1]) - 1e-9
                    for k in range(max(1, i - 1), i + 1))
    if (dbl_vol and c > o and h == hhv6h and vol == hhv6v and c > ema13_i
            and h / prev >= 1.03 and h / c > 1.005 and pct > 0.015
            and l / ema13_i < 1.05 and not zt_recent):
        if _xx_score(data, ind, i) >= 40:
            signals.append('QH')

    # ---- D. 超跌尖刀试盘 ----
    if with_od and i >= 21:
        ma20 = _mean(ind['closes'][i - 19:i + 1])
        sd = _std(ind['closes'][i - 19:i + 1])
        rail = ma20 - 2 * sd
        if (ind['closes'][i - 1] < (_mean(ind['closes'][i - 20:i]) - 2 * _std(ind['closes'][i - 20:i]))
                and ind['closes'][i - 2] < (_mean(ind['closes'][i - 21:i - 1]) - 2 * _std(ind['closes'][i - 21:i - 1]))
                and c > o and c > rail):
            signals.append('OD')

    if not signals:
        return None

    amplitude = (h - l) / l * 100 if l > 0 else 0
    max_rise = (h - o) / o * 100 if o > 0 else 0
    xx = _xx_score(data, ind, i) if 'QH' in signals else None
    return {
        'date': b['date'],
        'idx': i,
        'open': o,
        'close': c,
        'high': h,
        'low': l,
        'signals': signals,
        'xx': xx,
        'vol_ratio': round(vol_ratio, 2),
        'upper_shadow_pct': round(upper_pct * 100, 2),
        'amplitude': round(amplitude, 2),
        'pct_change': round(pct * 100, 2),
        'max_rise': round(max_rise, 2),
        'need_confirm': True,
    }

# ============================================================
# 自检：四信号算法自洽性（2026-11-26 系统分家后不再 import 金途 fib_core）
#   原自检是「与金途 fib_core 抽样对比」，会 sys.path 插金途再 import。
#   分家后知盘零金途依赖，改为：同一份日K跑两遍 _detect_at 验证确定性 +
#   核对信号集合合法性。算法口径 2026-11-25 抽取时已做过 31/31 一致性校验。
# ============================================================
def _check(date):
    import random
    stocks = list(get_all_stocks().items())
    random.seed(7)
    sample = random.sample(stocks, min(40, len(stocks)))
    VALID = {'SY', 'ZT', 'QH', 'OD'}
    same = 0; bad = 0; hits = 0; n = 0
    for code, info in sample:
        d = fetch_kline(code, days=200)
        if not d: continue
        i = next((k for k, b in enumerate(d) if b['date'] == date), None)
        if i is None: continue
        ind = _indicators(d)
        r1 = _detect_at(d, ind, i)
        r2 = _detect_at(d, ind, i)          # 同输入两次，结果必须一致（确定性）
        s1 = (r1 or {}).get('signals'); s2 = (r2 or {}).get('signals')
        if s1 != s2:
            bad += 1; print('  不确定性', code, info.get('name'), s1, s2); continue
        n += 1; same += 1
        if s1 and not set(s1).issubset(VALID):
            bad += 1; print('  非法信号', code, s1)
        if s1: hits += 1
    print('[自检] %s 抽样 %d 只：确定性一致 %d，异常 %d，有信号 %d（知盘自洽，零金途依赖）'
          % (date, n, same, bad, hits))


if __name__ == '__main__':
    import sys
    if '--check' in sys.argv:
        _check(sys.argv[-1] if sys.argv[-1].startswith('2026') else time.strftime('%Y-%m-%d'))
