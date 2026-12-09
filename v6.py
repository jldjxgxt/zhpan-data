# -*- coding: utf-8 -*-
"""GitHub Actions 版 · 一剑封喉 V6 定盘（每日 09:26 北京时间运行）。

数据链（全部 REA 已登记的真实源，境外实测可用）：
  ① 竞价抢筹榜 eltdx 通达信 7709 竞价逐笔（境外实测 112 点/末点 09:24:58）
  ② 昨日首板池 开盘啦 GetPlateInfo_w38
  ③ 上市日期 同花顺 d.10jqka；昨收/真实开盘价/昨全天量 腾讯 + 开盘啦 kpl_039
输出 data/v6_targets.json（与 App sy/v6_targets.json 同结构），前端从 jsDelivr 首选读取。
非交易日 / 竞价无数据 → 不写文件，避免用空快照覆盖线上。
"""
import os, sys, json, subprocess, datetime, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, 'v6lib')
OUT = os.path.join(LIB, 'out')
DATA = os.path.join(HERE, 'data')
os.makedirs(OUT, exist_ok=True)
os.makedirs(DATA, exist_ok=True)

# 北京时间"今日"——GitHub runner 是 UTC，必须 +8
TZ8 = datetime.timezone(datetime.timedelta(hours=8))
now = datetime.datetime.now(TZ8)
day = now.date()
daystr = day.isoformat()
tag = daystr.replace('-', '')

# 交易日判断（周末跳过；节假日靠 eltdx 无竞价数据自然兜底）
if day.weekday() >= 5:
    print('非交易日（周末），跳过', daystr)
    sys.exit(0)


def run(script, args=(), timeout=900):
    cmd = [sys.executable, os.path.join(LIB, script)] + list(args)
    print('→', ' '.join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=LIB)
    tail = (r.stdout or '')[-1500:]
    if r.returncode:
        print(tail)
        print('[stderr]', (r.stderr or '')[-600:], flush=True)
        raise RuntimeError(f'{script} 退出码 {r.returncode}')
    print(tail, flush=True)
    return tail


def first_board_codes(daystr):
    """只取昨日首板池代码——V6 定盘真正需要的全部候选（约 30-60 只）。
    全市场 3000 只扫竞价要 5 分钟，赶不上 9:26；定点扫 20 秒内完成。"""
    import requests
    d = datetime.date.fromisoformat(daystr) - datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d -= datetime.timedelta(days=1)
    prev = d.isoformat()
    KPL = 'https://apphis.longhuvip.com/w1/api/index.php'
    UA = {'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 16; PKB110 Build/BP2A.250605.015)'}
    p = {'a': 'GetPlateInfo_w38', 'st': '100', 'c': 'HisLimitResumption', 'PhoneOSNew': '1',
         'DeviceID': '', 'VerSion': '6.2.20.2', 'Index': '0', 'Red': '0', 'apiv': 'w47',
         'Date': prev}
    j = requests.post(KPL, data=p, headers=UA, timeout=18).json()
    out = []
    for grp in j.get('list', []):
        for x in grp.get('StockList', []):
            if not isinstance(x, list) or len(x) < 15:
                continue
            if str(x[10]) != '1':      # boards == 1 首板
                continue
            out.append(str(x[0]).zfill(6))
    print(f'  昨日({prev})首板 {len(out)} 只', flush=True)
    return out


# ① 竞价抢筹榜（eltdx 偶发 7709 超时，重试 2 次）
FAST = '--fast' in sys.argv
if FAST:
    codes = first_board_codes(daystr)
    if not codes:
        print('首板池为空（非交易日/接口未更新），本次不写', flush=True)
        sys.exit(0)
    for attempt in range(3):
        try:
            run('scan_auction_rank.py', [daystr, '--codes=' + ','.join(codes)])
            break
        except Exception as e:
            print(f'竞价榜第{attempt+1}次失败：{str(e)[:150]}', flush=True)
            if attempt == 2:
                raise
else:
    for attempt in range(3):
        try:
            run('scan_auction_rank.py', [daystr, '--limit=6000'])
            break
        except Exception as e:
            print(f'竞价榜第{attempt+1}次失败：{str(e)[:150]}', flush=True)
            if attempt == 2:
                raise
ap = os.path.join(OUT, f'竞价抢筹_{tag}.json')
if not os.path.isfile(ap):
    print('无竞价数据（非交易日或未开盘），不写文件', flush=True)
    sys.exit(0)

# ② V6 三层排序
run('yijianfenghou_v6.py', ['--live', daystr])

# ③ 渲染排序页（可选，失败不影响数据）
try:
    run('v6_rank_page.py', [], timeout=60)
except Exception as e:
    print('渲染页跳过：', str(e)[:120], flush=True)

# ③.5 定盘完整性闸门：9:25 那一笔还没落库时，末点会停在 09:24:5x。
#     此时写出去就是半成品（2026-11-25 高乐股份事故同源），宁可等下一轮。
_arows = json.load(open(ap, encoding='utf-8')).get('rows', [])
if _arows:
    _ok = sum(1 for r in _arows if str(r.get('t', '')) >= '09:24:50')
    _need = max(3, int(len(_arows) * 0.6))
    if _ok < _need:
        print(f'竞价未走完（末点≥09:24:50 仅 {_ok}/{len(_arows)}），本次不写，等下一轮', flush=True)
        sys.exit(0)
    print(f'竞价序列完整（末点≥09:24:50 的 {_ok}/{len(_arows)}）', flush=True)

# ③.6 时间闸门：9:25:05 前开盘价还没撮出来（腾讯 op 为 0，高开会全变 -100%），
#      此时算出来的一定不是定盘结果，宁可空跑等下一轮。
if FAST and now.strftime('%H:%M:%S') < '09:25:05':
    print(f'未到定盘时刻（现在 {now:%H:%M:%S}），本次只热身不写', flush=True)
    sys.exit(0)

# ④ 组装 App 同结构目标股 JSON
rj = json.load(open(os.path.join(OUT, 'v6_rank.json'), encoding='utf-8'))
rank = rj.get('排名', [])
targets = [{
    'rank': i, 'code': r['code'], 'name': r['name'],
    '质量分': r['质量分'], '开幅质量': r['开幅质量'],
    '竞价承接': r['竞价承接'], '昨日板质': r['昨日板质'],
    '高开%': round(r.get('gao_pct', 0), 2),
    '竞价额万': round(r.get('amt_wan', 0), 0),
    '昨换手%': round(r.get('yest_turnover', 0), 2),
} for i, r in enumerate(rank, 1)]
result = {
    'ok': True, 'stage': 'target', 'date': daystr,
    'as_of': now.strftime('%H:%M:%S'), '阶段标记': ' · 09:25定盘',
    '阈值来源': rj.get('阈值来源'),
    '合规剔除': rj.get('第一层合规剔除'), '闸门剔除': rj.get('第二层闸门剔除'),
    '目标股数': len(targets), '目标股': targets,
    '说明': 'V6三层闸门筛出，按质量分降序；GitHub Actions 云端定盘；非投资建议',
}
# 安全阀：目标股为 0 且竞价榜也很小 → 疑似半成品，拒绝覆盖线上
rows_n = len(json.load(open(ap, encoding='utf-8')).get('rows', []))
if len(targets) == 0 and rows_n < 300:
    print(f'疑似半成品（目标0/竞价榜仅{rows_n}条），拒绝写文件', flush=True)
    sys.exit(0)

p = os.path.join(DATA, 'v6_targets.json')
json.dump(result, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f'已写 {p}：目标股 {len(targets)} 只', flush=True)
