# -*- coding: utf-8 -*-
"""GitHub Actions 境外环境探针：验证 eltdx 能否连上通达信服务器取竞价逐笔。
只测连通性+取一只票的竞价序列，不写任何数据文件。
"""
import sys, json, traceback

def main():
    out = {'ts': __import__('datetime').datetime.now().isoformat(), 'items': {}}
    # 1) eltdx 竞价逐笔
    try:
        from eltdx import TdxClient
        from datetime import date
        day = date.today().isoformat()
        with TdxClient.from_hosts(pool_size=4, probe_hosts=True, timeout=12) as c:
            s = c.auctions.series('sh600519', date=day)
            pts = [p for p in s.points if p.time_label < '09:26']
            out['items']['eltdx_auction'] = {
                'ok': True, 'day': day, 'n': len(pts),
                'last': pts[-1].time_label if pts else '',
                'matched': int(pts[-1].matched_volume or 0) if pts else 0,
            }
    except Exception as e:
        out['items']['eltdx_auction'] = {'ok': False, 'err': str(e)[:300]}
    # 2) 同花顺日K（对照，已知可用）
    try:
        import requests
        r = requests.get('https://d.10jqka.com.cn/v6/line/hs_000001/01/all.js',
                         headers={'Referer': 'https://stockpage.10jqka.com.cn/'}, timeout=12)
        out['items']['ths_kline'] = {'ok': r.status_code == 200, 'bytes': len(r.content)}
    except Exception as e:
        out['items']['ths_kline'] = {'ok': False, 'err': str(e)[:200]}
    # 3) 腾讯快照
    try:
        import requests
        r = requests.get('https://qt.gtimg.cn/q=sh600519', timeout=12)
        out['items']['tencent_quote'] = {'ok': r.status_code == 200, 'bytes': len(r.content)}
    except Exception as e:
        out['items']['tencent_quote'] = {'ok': False, 'err': str(e)[:200]}
    print(json.dumps(out, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
