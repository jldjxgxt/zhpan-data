# -*- coding: utf-8 -*-
"""云端心跳：每 15 分钟跑一次，检查 data/ 各模块是否为「今日」，缺什么补什么。

设计目标（对应 2026-12-09 用户诉求「上 GitHub 就是为了不用每天补」）：
  · 不再依赖某一个精确时间点跑成功。只要当天 GitHub 调度器醒来任意一次，数据就能补齐。
  · 全部幂等：已齐 → 秒退，不写文件、不 commit。
  · 盘中模块（连板/共振）按「距上次生成 >= 25 分钟」节流，避免每 15 分钟刷一次。
  · 收盘模块（红杉/断板/试盘/N字）在 15:25 后才补，避免拿到半成品。
  · V6 竞价序列按时点回放（auctions.series(date)），9:35 后任意时刻跑结果一致。

退出码恒为 0（除非致命错误），避免心跳被标红后 GitHub 降频。
"""
import os
import sys
import json
import time
import subprocess
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
BJ = datetime.timezone(datetime.timedelta(hours=8))

now = datetime.datetime.now(BJ)
today = now.date().isoformat()
hm = now.hour * 60 + now.minute

if now.weekday() >= 5:
    print('非交易日（周末）', today)
    sys.exit(0)


def jload(name):
    p = os.path.join(DATA, name)
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def age_min(ts, fmt='%Y-%m-%d %H:%M:%S'):
    """返回 ts 距现在的分钟数；解析失败返回 9999。"""
    try:
        t = datetime.datetime.strptime(ts, fmt).replace(tzinfo=BJ)
        return (now - t).total_seconds() / 60.0
    except Exception:
        return 9999.0


def run(script, timeout=1800):
    print('→', script, flush=True)
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, script], cwd=HERE,
                           capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or '')[-800:]
        if r.returncode != 0:
            print(out)
            print('[stderr]', (r.stderr or '')[-500:], flush=True)
            print(f'   ✗ {script} 退出码 {r.returncode}', flush=True)
        else:
            print(out, flush=True)
            print(f'   ✓ {script} 完成 {time.time()-t0:.0f}s', flush=True)
    except subprocess.TimeoutExpired:
        print(f'   ✗ {script} 超时 {timeout}s', flush=True)
    except Exception as e:
        print(f'   ✗ {script} 异常 {e}', flush=True)


todo = []

# ── 1. V6 定盘（09:30 后兜底；正常由 v6_early.yml 在 9:24-9:28 完成）──────
if hm >= 9 * 60 + 30:
    d = jload('v6_targets.json')
    if not (d and str(d.get('date')) == today and int(d.get('目标股数') or 0) > 0):
        todo.append(('v6.py --fast', 600, 'V6'))

# ── 2. 盘中：连板 / 共振（09:30-15:05，25 分钟节流）────────────────────
if 9 * 60 + 30 <= hm <= 15 * 60 + 5:
    d = jload('zt_ladder.json')
    if not (d and str(d.get('date')) == today) or age_min((d or {}).get('gen', '')) >= 25:
        todo.append(('ladder.py', 300, '连板天梯'))
    d = jload('zt_reso.json')
    if not (d and str(d.get('date')) == today) or age_min((d or {}).get('gen', '')) >= 25:
        todo.append(('lib/reso_src.py && lib/leader_src.py && reso_index.py', 900, '共振'))

# ── 3. 收盘后：红杉 / 断板 / 试盘 / N字（15:25 后）────────────────────
if hm >= 15 * 60 + 25:
    d = jload('sequoia.json')
    if not (d and str(d.get('date')) == today):
        todo.append(('sequoia.py', 2400, '红杉七策略'))
    # 断板：date 字段为当日且候选非空
    d = jload('duanban.json')
    if not (d and str(d.get('trade_date') or d.get('date')) == today and int(d.get('candidates') or 0) > 0):
        todo.append(('lib/duanban_src.py', 1800, '断板低吸'))
    d = jload('shipan.json')
    if not (isinstance(d, dict) and d.get(today)):
        todo.append(('shipan.py', 900, '试盘'))
    d = jload('nzxg.json')
    if not (d and str(d.get('gen', ''))[:10] == today):
        todo.append(('lib/nzxg_src.py --days 40', 600, 'N字回踩'))

if not todo:
    print(f'{now:%F %H:%M} 全部已齐，无需补 ✅')
    sys.exit(0)

print(f'{now:%F %H:%M} 待补 {len(todo)} 项：' + '、'.join(x[2] for x in todo), flush=True)
for cmd, tmo, label in todo:
    if ' && ' in cmd:
        for part in cmd.split(' && '):
            run(part, tmo)
    else:
        run(cmd, tmo)
