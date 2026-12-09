"""
斐波那契周期选股核心算法
- 高点识别：H1（绝对高点）+ H2（反弹高点）
- 交易日计算（排除周末）
- 行业概念统计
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
# 交易日计算（排除周末 + 法定节假日）
# ============================================================

# A股休市日（仅列工作日，周末已被weekday过滤）
# 来源：沪深交易所公告 + 国务院办公厅通知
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

def trading_days_between(start_date, end_date):
    """计算两个日期之间的交易日数（排除周末和法定节假日）"""
    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, '%Y-%m-%d')
    if isinstance(end_date, str):
        end_date = datetime.strptime(end_date, '%Y-%m-%d')
    
    days = 0
    current = start_date
    while current < end_date:
        if _is_trading_day(current):
            days += 1
        current += timedelta(days=1)
    return days

def add_trading_days(start_date, n):
    """从start_date开始加n个交易日（排除周末和法定节假日）"""
    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, '%Y-%m-%d')
    
    current = start_date
    added = 0
    while added < n:
        current += timedelta(days=1)
        if _is_trading_day(current):
            added += 1
    return current

# ============================================================
# K线数据获取
# ============================================================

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
# ============================================================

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
# ============================================================

def get_zt_pool(date_str):
    """获取某天的涨停池（东方财富）"""
    import akshare as ak
    try:
        df = ak.stock_zt_pool_em(date=date_str)
        if df is not None and len(df) > 0:
            result = []
            for _, row in df.iterrows():
                result.append({
                    'code': str(row['代码']),
                    'name': str(row['名称']),
                    'hybk': str(row.get('所属行业', '其他')),
                    'board_count': int(row.get('连板数', 1)),
                    'first_zt': str(row.get('首次涨停时间', ''))
                })
            return result
    except Exception:
        pass
    return []

def get_recent_zt_stocks(days_back=120):
    """获取最近days_back天内出现过涨停的所有主板非ST股票"""
    all_stocks = {}
    
    for day_offset in range(2, days_back):
        d = datetime.now() - timedelta(days=day_offset)
        if d.weekday() >= 5:
            continue
        date_str = d.strftime('%Y%m%d')
        zt_list = get_zt_pool(date_str)
        
        for stock in zt_list:
            code = stock['code']
            name = stock['name']
            if not (code.startswith('60') or code.startswith('00')):
                continue
            if 'ST' in name:
                continue
            
            if code not in all_stocks:
                all_stocks[code] = {
                    'name': name,
                    'hybk': stock['hybk'],
                    'max_board': stock['board_count']
                }
            else:
                all_stocks[code]['max_board'] = max(
                    all_stocks[code]['max_board'], stock['board_count']
                )
        
        time.sleep(0.03)
    
    return all_stocks

# ============================================================
# 高点识别算法（经过大样本回测优化的版本）
# ============================================================

def _calc_vol_ratio(data, idx, ma_period=20):
    """计算某日的量比（当日成交量 / N日均量）"""
    vols = [d['vol'] for d in data]
    n = len(vols)
    if idx >= n or vols[idx] == 0:
        return 0
    start = max(0, idx - ma_period)
    avg = sum(vols[start:idx]) / max(1, idx - start)
    return vols[idx] / avg if avg > 0 else 0

def _is_volume_surge(data, idx, threshold=1.5, ma_period=20):
    """判断某日是否放量（量比 > threshold）"""
    return _calc_vol_ratio(data, idx, ma_period) > threshold

def _find_rebound_high(data, highs_arr, closes, h_idx, h_price,
                        search_range=120, min_dd=0.15, rebound_pct=0.06,
                        rebound_search=55, max_h2_ratio=0.92, min_h2_gap=20):
    """
    从h_idx高点起，寻找下跌后的反弹高点(H2/H3)
    
    核心逻辑：
    1. 从高点开始，持续跟踪最低收盘价
    2. 当跌幅超过min_dd且反弹确认（回升rebound_pct）时，记录一个候选底部
    3. 从候选底部开始搜索反弹高点（rebound_search天内的最高high）
    4. 如果反弹高点 < h_price * max_h2_ratio，则确认为H2
    5. 如果不达标，继续找更深的底部（不放弃）
    
    关键：H2是第一个有效底部后的反弹高点，不是最深底部后的反弹
    
    返回: {idx, price, bottom_idx, bottom_price} 或 None
    """
    n = len(data)
    search_end = min(h_idx + search_range, n)
    search_start = min(h_idx + 3, n - 1)  # 跳过高点附近几天
    
    if search_start >= search_end:
        return None
    
    # 跟踪最低收盘价
    low_idx = search_start
    low_price = closes[search_start]
    
    for j in range(search_start, search_end):
        # 更新最低点
        if closes[j] < low_price:
            low_price = closes[j]
            low_idx = j
        
        dd = (h_price - low_price) / h_price
        
        # 反弹确认：收盘价从底部回升rebound_pct
        if dd > min_dd and j > low_idx + 3 and closes[j] > low_price * (1 + rebound_pct):
            # 从底部搜索反弹高点
            r_end = min(low_idx + rebound_search, n)
            r_slice = highs_arr[low_idx:r_end]
            
            if len(r_slice) > 3:
                r_local = r_slice.index(max(r_slice))
                cand_idx = low_idx + r_local
                cand_price = highs_arr[cand_idx]
                
                # 检查是否达标：反弹高点必须低于原高点的max_h2_ratio
                if (cand_price < h_price * max_h2_ratio and 
                    cand_idx > low_idx + 3 and 
                    cand_idx < n - min_h2_gap):
                    return {
                        'idx': cand_idx,
                        'price': cand_price,
                        'bottom_idx': low_idx,
                        'bottom_price': low_price
                    }
            
            # 不达标，继续找更深的底部（重置跟踪起点）
            # 但不重置到j，而是让循环继续，low_price会自然更新
    
    return None

def find_key_highs(data):
    """
    识别关键高点：H1（绝对高点）+ H2（反弹高点）+ H3（二次反弹高点）
    
    核心思路：斐波那契周期可从任意级别高点起算
    - H1：绝对高点（最高价）
    - H2：从H1下跌后反弹形成的高点（低于H1）
    - H3：从H2下跌后反弹形成的高点（低于H2）
    
    参数经过大样本回测+实盘验证优化：
    - 搜索范围放宽，避免遗漏长周期反弹
    - 多级高点递进识别
    
    返回: [{idx, price, type, date, ...}, ...]
    """
    if not data or len(data) < 60:
        return []
    
    highs_arr = [d['high'] for d in data]
    closes = [d['close'] for d in data]
    n = len(data)
    result = []
    
    # ---- H1: 最近的绝对高点（近200天内）----
    lookback = min(200, n - 10)
    recent_high_idx = n - lookback - 1 + highs_arr[n-lookback-1:n-10].index(max(highs_arr[n-lookback-1:n-10]))
    
    if recent_high_idx < n - 20:
        result.append({
            'idx': recent_high_idx,
            'price': highs_arr[recent_high_idx],
            'type': 'H1',
            'date': data[recent_high_idx]['date'],
            'vol_ratio': round(_calc_vol_ratio(data, recent_high_idx), 2),
            'vol_surge': _is_volume_surge(data, recent_high_idx)
        })
        
        # ---- H2: 从H1下跌后的反弹高点 ----
        # 策略：多轮搜索，找最深底部+有效反弹高点
        h1_price = highs_arr[recent_high_idx]
        h1_idx = recent_high_idx
        
        h2_result = _find_rebound_high(data, highs_arr, closes, h1_idx, h1_price, 
                                        search_range=120, min_dd=0.15, rebound_pct=0.06,
                                        rebound_search=55, max_h2_ratio=0.92, min_h2_gap=20)
        
        if h2_result:
            h2_idx = h2_result['idx']
            h2_price = h2_result['price']
            bottom_idx = h2_result['bottom_idx']
            bottom_price = h2_result['bottom_price']
            
            result.append({
                'idx': h2_idx,
                'price': h2_price,
                'type': 'H2',
                'date': data[h2_idx]['date'],
                'from_h1_idx': h1_idx,
                'from_h1_price': h1_price,
                'bottom_idx': bottom_idx,
                'bottom_price': bottom_price,
                'vol_ratio': round(_calc_vol_ratio(data, h2_idx), 2),
                'vol_surge': _is_volume_surge(data, h2_idx)
            })
            
            # ---- H3: 二次反弹高点（从H2下跌后的再反弹）----
            h3_result = _find_rebound_high(data, highs_arr, closes, h2_idx, h2_price,
                                            search_range=80, min_dd=0.10, rebound_pct=0.05,
                                            rebound_search=45, max_h2_ratio=0.95, min_h2_gap=10)
            
            if h3_result:
                result.append({
                    'idx': h3_result['idx'],
                    'price': h3_result['price'],
                    'type': 'H3',
                    'date': data[h3_result['idx']]['date'],
                    'from_h2_idx': h2_idx,
                    'from_h2_price': h2_price,
                    'vol_ratio': round(_calc_vol_ratio(data, h3_result['idx']), 2),
                    'vol_surge': _is_volume_surge(data, h3_result['idx'])
                })
    
    return result

# ============================================================
# 斐波那契窗口计算
# ============================================================

def calc_fib_windows(data, highs, today_idx=None):
    """
    计算每个高点的斐波那契窗口
    返回每个高点对应的55天、89天窗口状态
    """
    n = len(data)
    if today_idx is None:
        today_idx = n - 1
    
    results = []
    fib_days = [55, 89]  # 只做55和89
    
    for h in highs:
        for fib in fib_days:
            # 斐波那契计数：高点日=Day1，所以Day N = h['idx'] + (N-1)
            target_idx = h['idx'] + fib - 1
            days_since_high = today_idx - h['idx'] + 1  # 含首日
            
            # 计算距离窗口还有几天，或者已经过了几天
            days_to_window = target_idx - today_idx
            
            # 当前是否在窗口内（目标日前后各5天）
            in_window = -5 <= days_to_window <= 5
            
            # 计算最大跌幅
            if today_idx > h['idx']:
                max_dd_price = min(d['low'] for d in data[h['idx']:today_idx+1])
                max_dd_pct = (h['price'] - max_dd_price) / h['price'] * 100
            else:
                max_dd_pct = 0
            
            # 计算目标日期（未来的用交易日推算）
            if target_idx < n:
                target_date = data[target_idx]['date']
            else:
                # 目标日在未来，用交易日推算
                remaining_trading_days = target_idx - (n - 1)
                last_date = data[n - 1]['date']
                target_dt = add_trading_days(last_date, remaining_trading_days)
                target_date = target_dt.strftime('%Y-%m-%d')
            
            results.append({
                'high_type': h['type'],
                'high_date': h['date'],
                'high_price': h['price'],
                'fib_day': fib,
                'target_date': target_date,
                'days_since_high': days_since_high,
                'days_to_window': days_to_window,
                'in_window': in_window,
                'max_dd_pct': round(max_dd_pct, 1),
                'current_price': data[today_idx]['close'],
                'vol_ratio': h.get('vol_ratio', 0),
                'vol_surge': h.get('vol_surge', False)
            })
    
    return results

# ============================================================
# 试盘识别（v1.0 四信号体系 — 移植自 shipan_quant v1.0）
# 信号:
#   SY 长上影试盘   上影>=2倍实体 & 上影幅度>=3% & 盘中冲高>=3% & 收阳不弱 & 倍量
#   ZT 涨停开板试盘 盘中触及涨停未封死 & 放量>=1.5倍均量
#   QH 双倍量试盘K  股旁网《量化强度主图之试盘选股》完整移植(XX评分>=40)
#   OD 超跌尖刀试盘 连续2日收于MA20-2*STD20下轨下方后当日收阳 (with_od=True 开启)
# ============================================================

MIN_BARS = 30          # 最少K线数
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

def detect_shipan(data, start_idx=None, end_idx=None, with_od=False):
    """
    识别试盘K线（四信号体系 v1.0）

    信号（可组合触发）:
      SY 长上影试盘   上影>=2倍实体 & 上影幅度>=3% & 盘中冲高>=3% & 收阳不弱 & 倍量
      ZT 涨停开板试盘 盘中触及涨停未封死 & 放量>=1.5倍均量
      QH 双倍量试盘K  股旁网《量化强度主图之试盘选股》完整移植(XX评分>=40)
      OD 超跌尖刀试盘 连续2日收于MA20-2*STD20下轨下方后当日收阳 (with_od=True 开启)

    返回: [{date, idx, signals, xx, close, vol_ratio, upper_shadow_pct, amplitude, ...}, ...]
    """
    n = len(data)
    if n < MIN_BARS:
        return []
    if start_idx is None:
        start_idx = max(1, n - 30)
    if end_idx is None:
        end_idx = n
    start_idx = max(1, start_idx)
    end_idx = min(n, end_idx)
    if end_idx <= start_idx:
        return []

    ind = _indicators(data)
    results = []
    for i in range(start_idx, end_idx):
        r = _detect_at(data, ind, i, with_od)
        if r:
            results.append(r)
    return results


# ============================================================
# 行业概念统计
# ============================================================

def calc_concentration(stocks):
    """
    计算行业和概念集中度（找出共振方向）
    stocks: [{code, name, hybk, ...}, ...]
    """
    from collections import Counter
    
    # 行业统计
    hy_counter = Counter()
    for s in stocks:
        hy = s.get('hybk', '其他')
        if hy and hy != 'nan':
            hy_counter[hy] += 1
    
    top_industries = hy_counter.most_common(10)
    
    return {
        'industries': top_industries,
        'total': len(stocks)
    }
