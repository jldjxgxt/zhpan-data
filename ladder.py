#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺涨停聚焦·连板池 → 火箭高度实时快照
能力：涨停/连板/龙虎（REA门禁 jt_ths_zt_pool 同花顺，非东财）
接口：https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool
字段：high_days=几天几板(9天7板/6天6板/首板)、code、name、change_rate
特性：盘中当日实时(date=当日,trade_status=交易中)，比开盘啦GetZhangTingTianTi(盘中返回昨日定格)更稳
注意：data.10jqka.com.cn 有 IP 限频(Nginx forbidden)，需移动UA+Referer+重试退避，勿高频
输出：publish/sy/zt_ladder.json（知盘站点根，前端同源读取）
"""
import requests, json, time, re, os, sys
from collections import Counter
from datetime import datetime

U = 'https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool'
H = {
    'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1',
    'Referer': 'https://data.10jqka.com.cn/',
    'Accept': 'application/json, text/plain, */*',
}
FIELDS = '199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'zt_ladder.json')


def fetch_page(date, page, tries=4):
    # order_type=1 降序：高板排最前，即使 page2 撞限频也不漏最高标（v5.56 修正）
    p = {'page': page, 'limit': 200, 'field': FIELDS, 'filter': 'HS,GEM2STAR',
         'order_field': '330324', 'order_type': '1', 'date': date,
         '_': str(int(time.time() * 1000))}
    for i in range(tries):
        try:
            r = requests.get(U, params=p, headers=H, timeout=15)
            if r.text and r.text.strip().startswith('{'):
                return r.json().get('data') or {}
        except Exception:
            pass
        if i < tries - 1:
            time.sleep(2 + i)  # 退避
    return None


def board_of(hd):
    """连续连板高度（用户铁律 2026-11-27 16:43：看连板高度，断板的不算）。
       high_days 格式：N天M板 = 最近N个交易日里累计M个涨停板。
       只有 N==M（天数=板数，中间没断）才是连续N板；N>M 是断过板，不算连板高度。
       例：6天6板→连续6板；9天7板→断过板→0；首板→1。"""
    if not hd:
        return 0
    m = re.search(r'(\d+)天(\d+)板', str(hd))
    if m:
        days, boards = int(m.group(1)), int(m.group(2))
        return boards if days == boards else 0  # 断板(N>M)不计入连板高度
    if '首板' in str(hd):
        return 1
    return 0


# ── 备用源：东财「几进几」梯队表（2026-12-02 新增）
# 同花顺 limit_up_pool 对本机出口 IP 已 403（Nginx forbidden，路径级风控，换 UA 无效）。
# 东财 data 的 key = 该股「此前已连板数」（0=首板），success = 今日封住 → 今日连续板数 = key+1；
# 断板票不进 success，口径与 board_of（连续 N 板，断板不算）天然一致。盘中实测为当日实时。
EM = 'https://push2dycalc.eastmoney.com/api/qt/updown/continuouslimitup/get'
EM_P = {'fltt': 2, 'fields': 'f1,f2,f3,f4,f5,f6', 'ut': 'c92c50e6b0fab2c17cd5e276e9a79c42'}
EM_H = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}


def fetch_em():
    try:
        j = requests.get(EM, params=EM_P, headers=EM_H, timeout=15).json()
    except Exception:
        return None
    data = (j or {}).get('data') or {}
    if not data:
        return None
    rows = []
    for k, v in data.items():
        try:
            lvl = int(k) + 1
        except Exception:
            continue
        for s in (v.get('success') or []):
            p = s.split(',')
            if len(p) < 5:
                continue
            try:
                pct = round(float(p[4]), 2)
            except Exception:
                pct = 0.0
            rows.append(dict(code=p[0], name=p[2].strip(), board=lvl, t=p[3], pct=pct))
    return rows or None


def summarize(rows, src):
    cnt = Counter()
    tops = []
    for x in rows:
        b = x['board']
        cnt[b] += 1
        if b >= 4:
            tops.append(dict(code=x['code'], name=x['name'], board=b,
                             high_days='%d天%d板' % (b, b), continuous=True,
                             change_rate=x.get('pct', 0)))
    top = max((k for k in cnt if k > 0), default=0)
    tops.sort(key=lambda a: -a['board'])
    now = datetime.now()
    return {
        'date': now.strftime('%Y-%m-%d'),
        'gen': now.strftime('%Y-%m-%d %H:%M:%S'),
        'src': src,
        'rule': '连续连板高度(N天N板)，断板(N天M板,N>M)不算',
        'top': top,
        'b1': cnt.get(1, 0), 'b2': cnt.get(2, 0), 'b3': cnt.get(3, 0),
        'b4': cnt.get(4, 0), 'hi': sum(v for k, v in cnt.items() if k >= 5),
        'broken': 0,
        'n': len(rows),
        'tops': tops[:12],
    }


def analyze():
    now = datetime.now()
    date = now.strftime('%Y%m%d')
    items = []
    for pg in (1, 2):
        d = fetch_page(date, pg)
        if not d:
            break
        info = d.get('info') or []
        items += info
        total = int((d.get('page') or {}).get('total') or 0)
        if len(items) >= total:
            break
        time.sleep(1.2)
    if not items:
        rows = fetch_em()
        if rows:
            return summarize(rows, '东财·几进几梯队')
        return None
    cnt = Counter()
    broken = 0
    tops = []
    for x in items:
        hd = x.get('high_days') or ''
        b = board_of(hd)
        cnt[b] += 1
        m = re.search(r'(\d+)天(\d+)板', str(hd))
        if m and int(m.group(1)) > int(m.group(2)):
            broken += 1  # 断过板，不计入连板高度
        if b >= 4:
            tops.append({
                'code': x.get('code'), 'name': x.get('name'), 'board': b,
                'high_days': hd, 'continuous': True,
                'change_rate': round(float(x.get('change_rate') or 0), 2),
            })
    top = max((k for k in cnt if k > 0), default=0)
    tops.sort(key=lambda a: -a['board'])
    return {
        'date': now.strftime('%Y-%m-%d'),
        'gen': now.strftime('%Y-%m-%d %H:%M:%S'),
        'src': '同花顺涨停聚焦·连板池',
        'rule': '连续连板高度(N天N板)，断板(N天M板,N>M)不算',
        'top': top,
        'b1': cnt.get(1, 0), 'b2': cnt.get(2, 0), 'b3': cnt.get(3, 0),
        'b4': cnt.get(4, 0), 'hi': sum(v for k, v in cnt.items() if k >= 5),
        'broken': broken,
        'n': len(items),
        'tops': tops[:12],
    }


def main():
    out = analyze()
    if not out:
        print('FAIL: 同花顺连板池取不到数据')
        return 1
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print('OK', OUT, out['date'], 'top=', out['top'], 'n=', out['n'],
          '高板=', [(t['name'], t['high_days']) for t in out['tops'][:4]])
    return 0


if __name__ == '__main__':
    sys.exit(main())
