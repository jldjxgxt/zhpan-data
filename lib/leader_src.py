#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""概念区共振龙头快照（原作者「连板梯队×题材矩阵」顶部彩色标签墙的真实数据源）
口径（与用户提供的原作者页面一致，非编造）：
  1) 取当日涨停池全部个股代码
  2) 逐只抓同花顺 F10 概念页 basic.10jqka.com.cn/<code>/concept.html（无 Referer，GBK）
  3) 解析「常规概念」表每行第3列龙头股 a[code] → {龙头code:龙头名}
  4) 汇总：一只票被多少只涨停股的概念区引用为龙头 → 引用次数 n
  5) 按 n 降序排名，产出标签墙数据；抓不到的个股记 miss，绝不补造
REA：题材概念最优=开盘啦(非东财)；本接口 jt_ths_stock_concept(同花顺,已登记) 为概念区龙头来源，
      原作者即用该 F10 概念页第3列龙头股，无 Referer 时可稳定 200。
"""
import json, os, re, sys, time, random, datetime, collections
import requests
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = os.path.join(ROOT, 'data', 'reso', 'leader')
CACHE = os.path.join(ROOT, 'data', '_cache_ths_leader')
os.makedirs(PUB, exist_ok=True)
os.makedirs(CACHE, exist_ok=True)

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'
H = {'User-Agent': UA}   # 关键：不带 Referer（带 Referer 实测 403）


def fetch_leaders(code, tries=4):
    """返回 {龙头code: 龙头名}；抓不到返回 None。带缓存与退避重试。"""
    cp = os.path.join(CACHE, code + '.json')
    if os.path.exists(cp):
        try:
            return json.load(open(cp, encoding='utf-8'))
        except Exception:
            pass
    url = 'https://basic.10jqka.com.cn/%s/concept.html' % code
    for t in range(tries):
        try:
            r = requests.get(url, headers=H, timeout=20)
            if r.status_code == 200:
                r.encoding = 'gbk'
                h = r.text
                if 'gnContent' in h:
                    leads = {}
                    # 只取常规概念表：每行 td[1]=概念名, td[2]=龙头股a[code]
                    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', h, re.S)[:80]:
                        tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)
                        if len(tds) < 3:
                            continue
                        for lc, ln in re.findall(r'<a[^>]*code="(\d{6})"[^>]*>([^<]*)</a>', tds[2]):
                            lc = re.sub(r'\D', '', lc)[:6]
                            if lc:
                                leads.setdefault(lc, (ln or '').strip())
                    json.dump(leads, open(cp, 'w', encoding='utf-8'), ensure_ascii=False)
                    return leads
        except Exception:
            pass
        time.sleep(1.2 * (t + 1) + random.random() * 0.6)
    return None


def pool_codes(date):
    """当日涨停池代码：优先归档 sy/reso/<date>.json，其次 zt_reso.json"""
    paths = [os.path.join(ROOT, 'data', 'reso', date + '.json'),
             os.path.join(ROOT, 'data', 'zt_reso.json')]
    for p in paths:
        if os.path.exists(p):
            try:
                d = json.load(open(p, encoding='utf-8'))
                if d.get('date') == date and d.get('items'):
                    return [(x['code'], x.get('name', '')) for x in d['items']]
            except Exception:
                pass
    return []


def build(date=None, limit=None):
    date = date or datetime.date.today().strftime('%Y-%m-%d')
    pool = pool_codes(date)
    if limit:
        pool = pool[:limit]
    print('涨停池 %s 共 %d 只' % (date, len(pool)))
    if not pool:
        print('无涨停池数据，退出')
        return None

    results = [None] * len(pool)
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(fetch_leaders, c): i for i, (c, n) in enumerate(pool)}
        done = 0
        for fut in futs:
            i = futs[fut]
            results[i] = fut.result()
            done += 1
            if done % 20 == 0:
                print('  已抓 %d/%d' % (done, len(pool)))

    names = {}
    cnt = collections.Counter()
    miss = []
    for (code, name), leads in zip(pool, results):
        if leads is None:
            miss.append(code)
            continue
        if name:
            names.setdefault(code, name)
        for lc, ln in leads.items():
            cnt[lc] += 1
            if ln:
                names.setdefault(lc, ln)

    # 标签墙：出现 >=2 次的龙头，按引用次数降序
    wall = [{'code': c, 'name': names.get(c, c), 'n': n}
            for c, n in cnt.items() if n >= 2]
    wall.sort(key=lambda x: (-x['n'], x['code']))

    data = {
        'date': date,
        'gen': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'src': 'ths:basic.10jqka.com.cn/<code>/concept.html 常规概念表第3列龙头股（无Referer,GBK）',
        'rule': '一只票被当日涨停池中多少只个股的概念区引用为龙头 → 引用次数n；n>=2 上墙；按n降序',
        'pool': len(pool), 'f10miss': len(miss),
        'leaderTotal': len(cnt), 'wall': wall,
        'missCodes': miss[:50]
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    fp = os.path.join(PUB, date + '.json')
    open(fp, 'w', encoding='utf-8').write(raw)
    # 索引最新归档日
    dates = sorted([f[:-5] for f in os.listdir(PUB) if f.endswith('.json') and f[:-5] != 'index'], reverse=True)
    idx = {'latest': dates[0] if dates else date, 'dates': dates}
    for p in (os.path.join(PUB, 'index.json'),):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        json.dump(idx, open(p, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

    print('完成：涨停池 %d，F10缺失 %d，龙头总数 %d，上墙(>=2) %d' %
          (len(pool), len(miss), len(cnt), len(wall)))
    for x in wall[:12]:
        print('  %s %s +%d' % (x['code'], x['name'], x['n']))
    return data


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else None,
          int(sys.argv[2]) if len(sys.argv) > 2 else None)
