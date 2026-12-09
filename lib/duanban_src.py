#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""断板低吸选股器（手机端可用版）
规则与资料库 exe《断板低吸选股器1.0》逐条一致：
  近 N 日内出现连续 >=N 个涨停日，随后已断板；断板后仍在窗口期内、
  不破 5 日线、缩量、换手/流通市值达标；按硬伤/瑕疵分四层。
数据：eltdx 通达信 7709 真实行情（全市场清单 + 实时快照 + 真实日K），
      不用东财、不编造、不写死样本。
输出：publish/sy/duanban.json，供知盘 App 手机端直接读取。
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
import traceback

from eltdx import TdxClient

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(APP, 'data', 'duanban.json')
PUBLISH_JS = ''

CFG_DEFAULTS = {
    'board': 'main',
    'limit_n': 3,
    'window': 3,
    'track_window': 10,
    'cap_max': 50,
    'cap_watch': 60,
    'turn_best': 10,
    'turn_hard': 25,
    'amp_hard': 15,
    'vol_shrink': 1,
    'vol_blow': 2,
}


def board_of(code):
    code = str(code or '')
    if code.startswith(('300', '301')):
        return 'cyb'
    if code.startswith(('688', '689')):
        return 'kcb'
    if code and code[0] in '489':
        return 'bj'
    if code.startswith(('600', '601', '603', '605')):
        return 'sh_main'
    if code.startswith(('000', '001', '002', '003')):
        return 'sz_main'
    return 'other'


def limit_ratio(code):
    b = board_of(code)
    if b in ('cyb', 'kcb'):
        return 0.2
    if b == 'bj':
        return 0.3
    return 0.1


def is_limit_up(close, prev, ratio):
    if not prev or prev <= 0:
        return False
    return close >= round(prev * (1 + ratio), 2) - 0.001


def fetch_universe(client, board_mode):
    rows = client.helpers.latest_stock_list()
    out = []
    for r in rows:
        code = str(getattr(r, 'code', '') or '')
        name = str(getattr(r, 'name', '') or '')
        if len(code) != 6 or not code.isdigit():
            continue
        up = name.upper()
        if 'ST' in up or up.startswith('N') or up.startswith('C'):
            continue
        b = board_of(code)
        if board_mode == 'main' and b not in ('sh_main', 'sz_main'):
            continue
        if board_mode == 'all' and b not in ('sh_main', 'sz_main', 'cyb', 'kcb'):
            continue
        out.append(code)
    return out


def fetch_profiles(client, codes):
    out = {}
    step = 150
    for i in range(0, len(codes), step):
        chunk = codes[i:i + step]
        try:
            table = client.helpers.stock_profile_table(codes=chunk)
            for row in (getattr(table, 'rows', None) or []):
                out[str(getattr(row, 'code', '') or '')] = row
        except Exception:
            continue
    return out


def fetch_bars(client, codes, count=20):
    out = {}
    step = 150
    for i in range(0, len(codes), step):
        chunk = codes[i:i + step]
        try:
            d = client.bars.get(chunk, period='day', start=0, count=count)
            items = d.items() if isinstance(d, dict) else []
            for full_code, series in items:
                code = str(full_code)[-6:]
                bars = list(getattr(series, 'bars', None) or [])
                if bars:
                    out[code] = bars
        except Exception:
            continue
    return out


def analyze(code, profile, bars, cfg):
    n = len(bars)
    if n < 6:
        return None
    ratio = limit_ratio(code)

    flags = []
    for i, b in enumerate(bars):
        millis = getattr(b, 'last_close_price_milli', None)
        if millis:
            prev = millis / 1000.0
        elif i > 0:
            prev = bars[i - 1].close
        else:
            prev = 0
        flags.append(is_limit_up(b.close, prev, ratio))
    if flags[-1]:                       # 今日仍封板，不是断板
        return None

    limit_n = int(cfg['limit_n'])
    runs = []
    j = 0
    while j < n:
        if flags[j]:
            k = j
            while k < n and flags[k]:
                k += 1
            if k - j >= limit_n:
                runs.append((j, k - 1, k - j))
            j = k
        else:
            j += 1
    if not runs:
        return None

    best = None
    for s, e, height in runs:
        brk = e + 1
        if brk >= n or flags[brk]:      # 必须在次日断板
            continue
        if any(flags[brk + 1:]):        # 断板后不得再有涨停
            continue
        d = n - 1 - brk
        if d < 1:
            continue
        if best is None or d < best['d']:
            best = {'s': s, 'e': e, 'height': height, 'brk': brk, 'd': d}
    if not best:
        return None

    brk = best['brk']
    d = best['d']
    height = best['height']
    window = int(cfg['window'])
    track_win = int(cfg['track_window'])

    name = str(getattr(profile, 'name', '') or '')
    last = float(getattr(profile, 'last_price', 0) or 0)
    pre = float(getattr(profile, 'pre_close_price', 0) or 0)
    high = float(getattr(profile, 'high_price', 0) or 0)
    low = float(getattr(profile, 'low_price', 0) or 0)
    turn = float(getattr(profile, 'turnover_rate', 0) or 0)
    cap = float(getattr(profile, 'circulating_market_value', 0) or 0) / 1e8
    circ = float(getattr(profile, 'circulating_shares', 0) or 0)
    pct = (last / pre - 1) * 100 if pre else 0
    amp = ((high - low) / pre) * 100 if pre else 0

    cur = bars[-1]
    ma5 = sum(b.close for b in bars[-5:]) / 5.0
    amts = [b.amount for b in bars if getattr(b, 'amount', 0) and b.amount > 0]
    prev_high_amt = max(amts) if amts else 0
    cur_amt = float(getattr(cur, 'amount', 0) or 0)
    vol_ratio = cur_amt / prev_high_amt if prev_high_amt else 0

    def _turn_of(bar):
        if not circ:
            return 0
        return float(getattr(bar, 'volume_lots', 0) or 0) * 10000 / circ

    brk_turn = _turn_of(bars[brk])
    low_prev = bars[-2].low if n >= 2 else cur.low
    high_prev = bars[-2].high if n >= 2 else cur.high
    s5 = bool(cur.high >= high_prev and cur.low <= low_prev)
    s2 = bool(vol_ratio >= float(cfg['vol_shrink']))
    s6 = bool(vol_ratio >= float(cfg['vol_blow']))

    hard = []
    if brk_turn > float(cfg['turn_hard']):
        hard.append('断板日换手%.1f%%>%.0f%%' % (brk_turn, float(cfg['turn_hard'])))
    if turn > float(cfg['turn_hard']):
        hard.append('当日换手%.1f%%>%.0f%%' % (turn, float(cfg['turn_hard'])))
    if amp > float(cfg['amp_hard']):
        hard.append('振幅%.1f%%>%.0f%%' % (amp, float(cfg['amp_hard'])))
    if cap > float(cfg['cap_watch']):
        hard.append('流通%.1f亿>%.0f亿' % (cap, float(cfg['cap_watch'])))
    if s2:
        hard.append('放量(量能比%.2f)' % vol_ratio)
    if s6:
        hard.append('爆天量(量能比%.2f)' % vol_ratio)
    if s5:
        hard.append('S5摸高刷低')
    if low < ma5 * 0.97:
        hard.append('破5日线(最低%.2f<MA5 %.2f)' % (low, ma5))

    flaws = []
    if turn > float(cfg['turn_best']):
        flaws.append('当日换手%.1f%%>%.0f%%' % (turn, float(cfg['turn_best'])))
    if cap > float(cfg['cap_max']):
        flaws.append('流通%.1f亿>%.0f亿' % (cap, float(cfg['cap_max'])))
    if low < ma5 and low >= ma5 * 0.97:
        flaws.append('盘中破5日线')
    if 0.8 <= vol_ratio < float(cfg['vol_shrink']):
        flaws.append('缩量不充分')

    brk_time = getattr(bars[brk], 'time', None)
    brk_date = brk_time.strftime('%m-%d') if brk_time else ''
    over_window = d > window

    if hard:
        layer, layer_no = '③ 风险排除', 3
    elif over_window:
        if d > track_win:
            return None
        layer, layer_no = '④ 超窗口跟踪', 4
    elif flaws:
        layer, layer_no = '② 观察', 2
    else:
        layer, layer_no = '① 潜在低吸', 1

    if hard:
        reasons = '；'.join(hard)
        if d > track_win:
            reasons = '超窗口第%d天（原规则不自动出池）；' % d + reasons
    elif flaws:
        reasons = '；'.join(flaws)
    elif over_window:
        reasons = '超窗口第%d天' % d
    else:
        reasons = '全项通过·待反包确认'

    return {
        'code': code, 'name': name, 'layer': layer, 'layer_no': layer_no,
        'last': round(last, 3), 'pct': round(pct, 2), 'turn': round(turn, 2),
        'cap': round(cap, 2), 'amp': round(amp, 2), 'height': height,
        'brk_date': brk_date, 'd': d, 'ma5': round(ma5, 3), 'low': round(low, 3),
        'vol_ratio': round(vol_ratio, 3), 'brk_turn': round(brk_turn, 2),
        's2': s2, 's5': s5, 's6': s6, 'reasons': reasons,
        'cur_amt': round(cur_amt, 0), 'prev_high_amt': round(prev_high_amt, 0),
    }


def _latest_trade_date(bars_map):
    """取所有日K里最后一根的真实日期，作为本次扫描的数据基准日。
    不能用「本机今天」：周末/节假日跑出来的是上一交易日的数据，
    若把 date 写成今天，页面和自愈钩子都会误以为当日已更新。"""
    latest = None
    for bars in bars_map.values():
        for b in bars:
            t = getattr(b, 'time', None)
            if not t:
                continue
            d = t.strftime('%Y-%m-%d') if hasattr(t, 'strftime') else str(t)[:10]
            if len(d) == 10 and d[4] == '-' and (latest is None or d > latest):
                latest = d
    return latest or ''


def run(cfg, out_path, log=print):
    t0 = time.time()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with TdxClient(timeout=8) as client:
        log('拉取全市场清单…')
        codes = fetch_universe(client, cfg['board'])
        log('候选 %d 只，批量拉快照…' % len(codes))
        profiles = fetch_profiles(client, codes)
        cand = []
        for c in codes:
            p = profiles.get(c)
            if not p:
                continue
            cap = float(getattr(p, 'circulating_market_value', 0) or 0) / 1e8
            if cap > float(cfg['cap_watch']) * 1.3:
                continue
            cand.append(c)
        log('快照粗筛后 %d 只，拉真实日K…' % len(cand))
        bars_map = fetch_bars(client, cand, count=20)

    results = []
    for c in cand:
        p = profiles.get(c)
        b = bars_map.get(c)
        if not p or not b:
            continue
        r = analyze(c, p, b, cfg)
        if r:
            results.append(r)
    results.sort(key=lambda r: (r['layer_no'], r['d'], r['code']))
    now = datetime.datetime.now()
    trade_date = _latest_trade_date(bars_map)
    payload = {
        'date': trade_date or now.strftime('%Y-%m-%d'),
        'trade_date': trade_date or now.strftime('%Y-%m-%d'),
        'scan_time': now.strftime('%Y-%m-%d %H:%M:%S'),
        'time': now.strftime('%Y-%m-%d %H:%M:%S'),
        'source': '通达信7709(eltdx) 实时快照 + 真实日K；规则与资料库《断板低吸选股器1.0》一致',
        'cfg': cfg,
        'universe': len(codes),
        'candidates': len(cand),
        'hits': len(results),
        'rows': results,
        'elapsed': round(time.time() - t0, 1),
    }
    tmp = out_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, out_path)
    log('完成：%s，命中 %d 只，耗时 %.1fs' % (out_path, len(results), time.time() - t0))
    return payload


def publish(log=print):
    """把整站 publish 目录发到知盘手机端发布位；只认 verified=true 回执。"""
    try:
        p = subprocess.run(
            ['node', PUBLISH_JS, '--dir', os.path.join(APP, 'publish'), '--language', 'static'],
            cwd=os.path.dirname(PUBLISH_JS), capture_output=True, text=True, timeout=300)
        for line in reversed((p.stdout or '').strip().splitlines()):
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                j = json.loads(line)
                if j.get('verified') is True or j.get('verified') == 'true':
                    log('已发布到知盘手机端：' + str(j.get('shareLink') or ''))
                    return True
            except Exception:
                continue
        log('发布未确认：' + ((p.stdout or '') + (p.stderr or ''))[-400:])
        return False
    except Exception as e:
        log('发布失败：%s' % e)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--board', default='main', choices=['main', 'all'])
    ap.add_argument('--cfg', default='', help='覆盖默认阈值的 JSON 字符串')
    ap.add_argument('--no-publish', action='store_true', help='只写本地 JSON，不发布')
    args = ap.parse_args()
    cfg = dict(CFG_DEFAULTS)
    cfg['board'] = args.board
    if args.cfg:
        cfg.update(json.loads(args.cfg))
    try:
        run(cfg, args.out)
        # 云端版：不调本地 publish.js，发布交给 GitHub Actions 提交 data/duanban.json
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
