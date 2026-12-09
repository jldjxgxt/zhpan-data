# -*- coding: utf-8 -*-
"""知盘 · 题材共振快照（自动共振 + 连板梯队题材矩阵）
【数据源 · 全部 REA 已登记的非东财接口】
  涨停池：选股宝 flash-api surge_stock/stocks（当日实时）/ pool/detail（历史）
  个股概念：开盘啦 kpl_014 GetConceptJXBKw23（每票真实 4~63 个概念；REA 题材概念最优族）
【口径 · 如实标注，不冒充接口原始字段】
  连板高度：只认「N天N板」；N天M板(N>M) 断板 → 今日首板 1（铁律）
  热点题材：当日涨停池中出现 ≥2 只的题材（与左侧共振榜同源）
  自动共振：连板≥2 的票，F10 前 3 概念归一到热点题材，命中 ≥2 个即上榜
  概念矩阵：items[].concepts = 该票 F10 真实概念；leader = 当日涨停池中同概念连板最高票
            （这是「池内龙头计算值」，不是 F10 接口返回的龙头字段，前端明确标注）
  多日归档：publish/sy/reso/YYYY-MM-DD.json（历史日期不再「切过去就没数据」）
【禁止作假】抓不到就是抓不到（f10miss 计数），不补写、不编造、不把计算值说成接口返回。
"""
import json, os, re, sys, time, datetime, collections
import requests
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = os.path.join(ROOT, 'data')
CACHE = os.path.join(ROOT, 'data', '_cache_reso')
XGB = 'https://flash-api.xuangubao.cn'
KPL = 'https://apparticle.longhuvip.com/w1/api/index.php'
UA_KPL = {'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 16; PKB110 Build/BP2A.250605.015)'}
UA_XGB = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15'}
UNC = {'其他', '--', '未知', ''}
GENERIC = {'上海市', '深股通', '沪股通', '融资融券', '转融券标的', '专精特新',
           '年报预增', '中报预增', '三季报增长', '业绩增长', '中报增长', '低价股',
           '破净股', '江苏省', '浙江省', '四川省', '重庆市', '成都市', '北京市', '广东省'}
# F10 概念名 → 涨停池题材名（明确同义归一，不扩义）
ALIAS = [
    ('机器人', ('机器人概念', '人形机器人', '工业机器人', '减速器', '伺服', '灵巧手')),
    ('光通信', ('CPO/MPO', 'CPO', '光模块', '光通信', '光纤', '光器件', '硅光')),
    ('国产芯片', ('芯片', '半导体', '先进封装', '集成电路', '晶圆', 'EDA', '光刻')),
    ('云计算数据中心', ('算力', '东数西算', '数据中心', 'IDC', '云计算', '服务器')),
    ('AI大模型/智能体', ('AI应用', 'AIGC', 'AI智能体', '人工智能', '大模型', 'DeepSeek', 'ChatGPT')),
    ('华为昇腾', ('华为昇腾', '昇腾', '华为鲲鹏')),
    ('华为产业链', ('华为概念', '华为汽车', '鸿蒙概念')),
    ('PCB板', ('PCB概念', 'PCB')),
    ('液冷服务器', ('液冷',)),
    ('军工', ('军工', '成飞概念', '大飞机', '商业航天')),
    ('医药', ('医药', 'CDMO', '创新药', '医疗器械', '干细胞')),
    ('新能源汽车', ('新能源汽车', '汽车零部件', '比亚迪产业链', '汽车类')),
    ('锂电池', ('锂电池', '固态电池', '钠离子电池')),
    ('家电', ('家电',)),
    ('大消费', ('零售', '食品饮料', '预制菜', '白酒', '旅游')),
    ('大金融', ('证券', '银行', '保险')),
    ('黄金', ('黄金', '贵金属')),
    ('被动元件', ('被动元件', 'MLCC')),
    ('ST摘帽', ('ST摘帽',)),
    ('ST股', ('ST板块',)),
]


def log(m):
    print('[%s] %s' % (datetime.datetime.now().strftime('%H:%M:%S'), m), flush=True)


def pure(c):
    return re.sub(r'\D', '', str(c or ''))[:6]


def board_of(s, limit_days=None):
    m = re.search(r'(\d+)天(\d+)板', str(s or ''))
    if m:
        n, b = int(m.group(1)), int(m.group(2))
        return b if n == b else 1
    return 1 if '首板' in str(s or '') else max(1, int(limit_days or 1))


def norm(s):
    return re.sub(r'(概念|板块|指数|题材)$', '', str(s or '').strip())


def to_hot(cname, hot):
    n = norm(cname)
    if n in hot:
        return n
    for std, keys in ALIAS:
        if std not in hot:
            continue
        for k in keys:
            if n == norm(k) or norm(k) in n:
                return std
    return ''


def fetch_pool(date, is_today):
    if is_today:
        r = requests.get(XGB + '/api/surge_stock/stocks?normal=true&uplimit=true',
                         headers=UA_XGB, timeout=20)
        r.raise_for_status()
        d = r.json().get('data') or {}
        f, items = d.get('fields') or [], d.get('items') or []
        ix = {n: i for i, n in enumerate(f)}
        out = []
        for row in items:
            if row[ix['up_limit']] is not True:
                continue
            pl = '其他'
            for p in (row[ix['plates']] or []):
                n = (p.get('name') or '').strip()
                if n and n not in UNC:
                    pl = n
                    break
            out.append({'code': pure(row[ix['code']]), 'name': row[ix['prod_name']] or '--',
                        'board': max(1, board_of(row[ix['m_days_n_boards']])),
                        'pct': round(float(row[ix['px_change_rate']] or 0) * 100, 2),
                        'plate': pl, 'hd': str(row[ix['m_days_n_boards']] or '')})
        return out
    r = requests.get(XGB + '/api/pool/detail?pool_name=limit_up&date=' + date,
                     headers=UA_XGB, timeout=25)
    r.raise_for_status()
    out = []
    for x in (r.json().get('data') or []):
        rs = x.get('surge_reason') or {}
        a = rs.get('related_plates') or []
        pl = (a[0].get('plate_name') if a and a[0] else rs.get('plate_name')) or '其他'
        out.append({'code': pure(x.get('symbol')), 'name': x.get('stock_chi_name') or '--',
                    'board': max(1, board_of('', x.get('limit_up_days'))),
                    'pct': round(float(x.get('change_percent') or 0) * 100, 2),
                    'plate': pl, 'hd': str(x.get('limit_up_days') or '') + '连板'})
    return out


def f10(code):
    """开盘啦 F10 概念（kpl_014）。12h 本地缓存；失败返回 None，绝不补造。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, code + '.json')
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 12 * 3600:
        try:
            return json.load(open(p, encoding='utf-8'))
        except Exception:
            pass
    try:
        r = requests.post(KPL, data={'PhoneOSNew': '1', 'VerSion': '6.2.20.2', 'apiv': 'w47',
                                     'Red': '0', 'UserID': '0', 'Token': '0', 'DeviceID': '',
                                     'a': 'GetConceptJXBKw23', 'c': 'StockF10Basic',
                                     'StockID': code}, headers=UA_KPL, timeout=15)
        cs = [x.get('CName') for x in (r.json().get('List') or []) if x.get('CName')]
        if not cs:
            return None
        json.dump(cs, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        return cs
    except Exception:
        return None


def build(date=None):
    date = date or datetime.date.today().strftime('%Y-%m-%d')
    is_today = date == datetime.date.today().strftime('%Y-%m-%d')
    pool = fetch_pool(date, is_today)
    cnt = collections.Counter(s['plate'] for s in pool)
    hot = {norm(k) for k, v in cnt.items() if v >= 2 and k not in UNC}
    hname = {norm(k): k for k, v in cnt.items() if v >= 2 and k not in UNC}
    log('%s 涨停池 %d 只 · 热点题材 %d 个' % (date, len(pool), len(hot)))

    with ThreadPoolExecutor(max_workers=8) as ex:
        cs = list(ex.map(lambda s: f10(s['code']), pool))
    miss = sum(1 for c in cs if not c)
    log('F10 概念抓取完成：缺失 %d 只' % miss)

    items = []
    for s, c in zip(pool, cs):
        concepts = [x for x in (c or []) if x and x not in GENERIC]
        hit, seen = [], set()
        for k in concepts[:3]:
            std = to_hot(k, hot)
            if std and std not in seen:
                seen.add(std)
                hit.append(std)
        if '华为昇腾' in seen and '华为产业链' in seen:
            seen.discard('华为产业链')
            hit = [x for x in hit if x != '华为产业链']
        items.append({'code': s['code'], 'name': s['name'], 'board': s['board'],
                      'pct': s['pct'], 'plate': s['plate'], 'hd': s['hd'],
                      'hit': hit, 'hitName': [hname.get(x, x) for x in hit], 'n': len(hit),
                      'concepts': concepts, 'f10': bool(c)})

    # 池内龙头：每个 F10 概念 → 当日涨停池里连板最高的票（计算值，非接口字段）
    by_concept = collections.defaultdict(list)
    for s in items:
        for cp in s['concepts']:
            by_concept[norm(cp)].append(s)
    leaders = {}
    for cp, ss in by_concept.items():
        ss.sort(key=lambda x: (-x['board'], -x['pct']))
        leaders[cp] = {'code': ss[0]['code'], 'name': ss[0]['name'], 'board': ss[0]['board']}

    # v5.63 瘦身：龙头票去重成 pool{code:[name,board]}，个股只存 {概念:龙头code}
    # 原结构每票每条重复 {code,name,board,concept} 占 200KB，去重写法约 40KB，字段语义不变
    leader_pool = {}
    for cp, ss in leaders.items():
        leader_pool[ss['code']] = [ss['name'], ss['board']]
    for s in items:
        mp = {}
        for cp in s['concepts'][:6]:
            top = leaders.get(norm(cp))
            if top: mp[cp] = top['code']
        s['leaders'] = mp

    auto = [x for x in items if x['board'] >= 2 and x['n'] >= 2]
    auto.sort(key=lambda x: (-x['n'], -x['board'], -x['pct']))
    data = {'date': date, 'gen': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'conceptAsOf': datetime.date.today().strftime('%Y-%m-%d'),
            'conceptNote': ('个股概念为生成当日的 F10 快照，历史日期沿用当日概念（开盘啦接口不提供历史概念），'
                            '历史矩阵仅供题材归属参考，非该日当时概念'),
            'src': 'xgb:surge_stock/pool_detail + kpl:GetConceptJXBKw23（非东财，REA登记）',
            'rule': ('连板只认N天N板，断板=首板；热点题材=当日涨停池≥2只；'
                     '自动共振=连板≥2且F10前3概念命中≥2热点题材；'
                     'leader=当日涨停池内同概念连板最高票（计算值，非F10接口返回）'),
            'pool': len(pool), 'lianban': sum(1 for x in items if x['board'] >= 2),
            'f10miss': miss, 'hot': [hname[k] for k in sorted(hot)],
            'leaderPool': leader_pool, 'auto': auto, 'items': items}
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    paths = [os.path.join(PUB, 'zt_reso.json'), os.path.join(PUB, 'reso', date + '.json')]
    for p in paths:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w', encoding='utf-8').write(raw)
    log('自动共振 %d 只 · 概念矩阵 %d 只 → 4 处归档' % (len(auto), len(items)))
    for x in auto[:8]:
        log('  %s %s %d板 ×%d' % (x['code'], x['name'], x['board'], x['n']))
    return data


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else None)
