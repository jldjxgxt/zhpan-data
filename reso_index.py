# -*- coding: utf-8 -*-
"""共振归档索引：按 data/reso/YYYY-MM-DD.json 实际存在日期重建 index.json。
前端读 sy/reso/index.json 决定日期下拉，与 reso 快照同源。
"""
import os, json, re
BASE = os.path.dirname(os.path.abspath(__file__))
d = os.path.join(BASE, 'data', 'reso')
os.makedirs(d, exist_ok=True)
dates = sorted((f[:10] for f in os.listdir(d) if re.fullmatch(r'\d{4}-\d{2}-\d{2}\.json', f)), reverse=True)
if not dates:
    print('无共振归档，跳过')
    raise SystemExit(0)
out = dict(latest=dates[0], dates=dates,
           note='归档日期即数据真实归属日；非交易时段默认显示最新归档日，不冒充当日')
json.dump(out, open(os.path.join(d, 'index.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('共振归档索引 →', dates[0], '共', len(dates), '天')
