#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读 v6_rank.json 渲染成实盘竞价排序页（V6 用法：候选池按质量分降序，重点看前排）。
用法: python3 v6_rank_page.py [输出html路径]
"""
import json,sys,os
import os; J=os.path.join(os.path.dirname(os.path.abspath(__file__)),'out','v6_rank.json')
O=sys.argv[1] if len(sys.argv)>1 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'out','v6_rank.html')
d=json.load(open(J,encoding='utf-8'))
rows=d.get('排名',[])
def cell(v,color=''):
    return f'<td class="{color}">{v}</td>'
trs=[]
for i,r in enumerate(rows,1):
    b2=r.get('is_2board')
    b2s='—' if b2 is None else ('√ 晋级' if b2 else '×')
    b2c='' if b2 is None else ('up' if b2 else 'dn')
    trs.append(f'<tr><td>{i}</td><td class="mono">{r["code"]}</td><td>{r["name"]}</td>'
        f'<td class="score">{r["质量分"]}</td>'
        f'<td>{r["开幅质量"]}</td><td>{r["竞价承接"]}</td><td>{r["昨日板质"]}</td>'
        f'<td class="mono">{r.get("gao_pct",0):.2f}%</td>'
        f'<td class="mono">{r.get("amt_wan",0):.0f}万</td>'
        f'<td class="mono">{r.get("yest_turnover",0):.1f}%</td>'
        f'<td class="{b2c}">{b2s}</td></tr>')
html=f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>一剑封喉V6 · 竞价排序</title>
<style>
:root{{--bg:#0d1117;--card:#161b22;--bd:#30363d;--txt:#e6edf3;--sub:#8b949e;--gold:#e3b341;--red:#f85149;--green:#3fb950;--blue:#58a6ff}}
*{{box-sizing:border-box;margin:0;padding:0}}body{{background:var(--bg);color:var(--txt);font:14px/1.6 -apple-system,"PingFang SC",sans-serif;padding:16px;max-width:1100px;margin:auto}}
h1{{color:var(--gold);font-size:21px}}h2{{color:var(--blue);font-size:15px;margin:18px 0 8px}}
.sub{{color:var(--sub);font-size:12px}}table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}}
th,td{{padding:7px 8px;text-align:center;border-bottom:1px solid var(--bd)}}th{{color:var(--sub);font-size:12px;position:sticky;top:0;background:var(--bg)}}
tr:hover td{{background:#1c2333}}.score{{color:var(--gold);font-weight:700;font-size:15px}}.mono{{font-variant-numeric:tabular-nums}}
.up{{color:var(--red)}}.dn{{color:var(--green)}}.card{{background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:14px;margin:12px 0}}
.tag{{display:inline-block;background:#1f6feb22;color:var(--blue);border:1px solid #1f6feb55;border-radius:16px;padding:2px 9px;font-size:11px;margin:2px}}
.note{{color:var(--sub);font-size:11px;margin-top:18px;border-top:1px solid var(--bd);padding-top:10px}}
</style></head><body>
<h1>一剑封喉 · 集合竞价排序策略 V6 <span class="sub">(逻辑复刻)</span></h1>
<div class="sub">日期 {d.get('date')} · 阈值来源：<b style="color:var(--gold)">{d.get('阈值来源')}</b> · 本结果为逻辑复现/历史回放，非实盘建议</div>
<div style="margin:8px 0"><span class="tag">合规剔除 {d.get('第一层合规剔除')}</span><span class="tag">闸门剔除 {d.get('第二层闸门剔除')}</span><span class="tag">入选 {d.get('第三层入选')}</span></div>
<div class="card">
<h2>候选池（质量分降序，重点看前排）</h2>
<table><thead><tr><th>#</th><th>代码</th><th>名称</th><th>质量分</th><th>开幅质量</th><th>竞价承接</th><th>昨日板质</th><th>高开</th><th>竞价额</th><th>昨换手</th><th>晋级</th></tr></thead>
<tbody>{''.join(trs) if trs else '<tr><td colspan="11" style="color:var(--sub);padding:24px">无候选（当日无预存竞价榜或全部未过闸门）</td></tr>'}</tbody></table>
</div>
<div class="note">V6 用法：竞价结束前挂出本页 → 看闸门过滤后的候选池 → 按质量分降序看前排 → 结合当日市场情绪(连板高度/晋级率/炸板)人工确认 → 买卖决策完全人工。所有阈值为数据校准值、非原版机密值；三维度独立成列可直接排序。非投资建议。</div>
</body></html>'''
open(O,'w',encoding='utf-8').write(html)
print('已生成:',O,'| 候选',len(rows))
