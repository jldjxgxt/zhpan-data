#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一剑封喉 · 集合竞价排序策略 V6  —— 逻辑复刻（非原版）
=====================================================================
按用户提供的《一剑封喉集合竞价排序策略V6 · 逻辑与用法》三层框架 1:1 复刻：

  第一层 合规过滤：剔 ST 全族 / 次新；只留沪深主板 + 创业板，
                    排除科创板(688)/北交所(8,4)/B股(900,200)。
  第二层 结构闸门(一票否决)：昨日首板的票，今日竞价须同时满足——
                    ① 高开但不开在过热位置
                    ② 竞价量能相对放大
                    ③ 竞价换手活跃
                    ④ 竞价成交额有规模
                    ⑤ 量价配合的复合强度达标
                    ⑥ 昨日不是一字板
                    全部通过才留，任一不满足出局。
  第三层 质量评分(排序用)：通过闸门的票按 3 维度打 0-100——
                    开幅质量(温和高开最高，平开/过热减分)
                    竞价承接(竞价量占昨日总量比例)
                    昨日板质(首板换手健康，一字板零分)
                    三维度独立成列，加总后降序排列。

【真实性 / 不作假声明 —— 必读】
  1) 原版 V6 声明"所有阈值为个人策略校准值，核心机密不在公开范围"。
     本工具的阈值全部是【我用下方真实历史数据校准出的值】，不是原版机密值，
     不冒充、不宣称与原版相同。阈值来源逐项写在 THRESH 注释里。
  2) 原版 V6 声明"不支持回测(历史回放实时数据无效)、只能实盘竞价用"。
     因此本工具【不宣称回测了原版工具】；我用真实历史竞价+首板数据做的是
     "逻辑复现 + 闸门有效性验证"，验证的是这套逻辑在历史上是否符合 V6 描述方向。
  3) 数据全部来自接口活网真实采集(开盘啦/开盘红 kpl_003/kpl_025/kpl_039、
     同花顺/fuyao 竞价异动、腾讯昨收)，非 mock、非自编。
  4) 评分/命中率为本地统计，不是接口字段、不是买点、不构成投资建议。

【用法】
  # A. 实盘竞价时段(9:25-9:30)：从竞价抢筹榜 + 昨日首板池取数排序
  python3 yijianfenghou_v6.py --live 20261102
  # B. 历史逻辑验证：在 7017 首板样本上验证各闸门方向是否符合 V6 描述
  python3 yijianfenghou_v6.py --verify
  # C. 指定竞价榜文件
  python3 yijianfenghou_v6.py --live --file /path/to/竞价抢筹.json

输出：/workspace/知盘/竞价V6/output/v6_rank.json  +  v6_rank.csv
"""
import os, sys, json, csv, glob, argparse, urllib.request
import pandas as pd, numpy as np

BASE=os.path.join(os.path.dirname(os.path.abspath(__file__)),'data')
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'out')
V6OUT=f'{OUT}/v6_rank.json'


def _sym(c):
    c=str(c).zfill(6)
    if c[0]=='6': return 'sh'+c
    if c[0] in '03': return 'sz'+c
    return 'bj'+c

def fetch_prev_volume(codes, trade_day=None):
    """昨日全天成交量(手)——作者V6闸门②/第三层"竞价量占成交量比例"的真实口径来源。
    接口：开盘啦 kpl_039 GetKLineDay_W14 c=StockLineData（注册表登记✅真实数据，非东财）。
    x=日期数组, vol=对应成交量(手)。取 trade_day 之前最近一根日K(上一交易日)。
    返回 {code:{'vol':昨全天量(手),'day':日期}}。
    """
    import requests
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date, timedelta
    KPL='https://apphis.longhuvip.com/w1/api/index.php'
    UA={'User-Agent':'Dalvik/2.1.0 (Linux; U; Android 16; PKB110 Build/BP2A.250605.015)'}
    trade_day = trade_day or date.today().isoformat()
    tkey=trade_day.replace('-','')
    out={}

    def one(code):
        p={'a':'GetKLineDay_W14','st':'60','c':'StockLineData','PhoneOSNew':'1',
           'DeviceID':'','VerSion':'6.2.20.2','Index':'0','apiv':'w47','StockID':str(code).zfill(6)}
        for _ in range(2):
            try:
                j=requests.post(KPL,data=p,headers=UA,timeout=12).json()
                xs=j.get('x',[]) or []; vs=j.get('vol',[]) or []
                prev=[(x,v) for x,v in zip(xs,vs) if x and x<tkey and v]
                if prev:
                    day,v=prev[-1]
                    return str(code).zfill(6), {'vol':int(v),'day':day}
                return None
            except Exception as e:
                if _ == 1:
                    print(f'  [warn] kpl_039昨全天量 {code}: {e}',file=sys.stderr)
        return None

    # 9:26 前必须出结果：93 只串行要 3 分钟，并发 8 压到 20 秒内
    with ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(one, codes):
            if r:
                out[r[0]] = r[1]
    return out


def fetch_listing_dates(codes):
    """上市日期——作者V6第一层"剔除次新股"所需。
    接口：同花顺 d.10jqka.com.cn/v6/line/hs_{code}/01/all.js（接口库 jt_ths_kline，
    登记✅真实数据、非东财、知盘回测脚本既有真实源）。返回体 start=上市首日(接口原值)，
    total=日线根数，二者交叉一致（实测 格林生物301688 start=20260902/total=55；
    嘉环科技603206 start=20220506/total=1107；高乐002348 start=20100203/total=3930）。
    返回 {code:{'start':'YYYYMMDD','total':根数}}。
    """
    import urllib.request, re
    from concurrent.futures import ThreadPoolExecutor
    out={}

    def one(code):
        c=str(code).zfill(6)
        try:
            u=f'https://d.10jqka.com.cn/v6/line/hs_{c}/01/all.js'
            req=urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0',
                'Referer':'https://stockpage.10jqka.com.cn/'})
            raw=urllib.request.urlopen(req,timeout=12).read().decode('utf-8','ignore')
            a=raw.find('('); b=raw.rfind(')')
            if a<0 or b<a: return None
            j=json.loads(raw[a+1:b])
            if j.get('start'):
                return c, {'start':str(j['start']),'total':int(j.get('total',0))}
        except Exception as e:
            print(f'  [warn] 同花顺上市日期 {c}: {e}',file=sys.stderr)
        return None

    # 同花顺并发 12 实测全成功（见注册表 GitHubActions迁移条），此处 10 并发
    with ThreadPoolExecutor(max_workers=10) as ex:
        for r in ex.map(one, codes):
            if r:
                out[r[0]] = r[1]
    return out


def fetch_prev_close(codes):
    """腾讯昨收(q[4])+真实开盘价(q[5])，非东财通道。
    返回 {code:{'pc':昨收,'op':开盘价}}。开盘价 9:25 集合竞价定盘后才有效(op>0)，
    9:25 前 op 可能为 0。绝不把竞价末笔未定盘虚拟价当开盘价——2026-11-25
    高乐股份 9:24:57 虚拟价 8.90 被撤单砸到真实开盘 8.70，高开虚报 2.65%(真实 0.35%)，
    导致本该被闸门①剔除的票排到第一。修复：高开一律用真实开盘价。"""
    out={}
    for i in range(0,len(codes),60):
        q=','.join(_sym(c) for c in codes[i:i+60])
        try:
            req=urllib.request.Request('https://qt.gtimg.cn/q='+q,
                headers={'Referer':'https://finance.qq.com','User-Agent':'Mozilla/5.0'})
            raw=urllib.request.urlopen(req,timeout=8).read().decode('gbk','ignore')
            for line in raw.strip().split(';'):
                if '"' not in line: continue
                f=line.split('"')[1].split('~')
                if len(f)<6: continue
                try:
                    out[f[2]]={'pc':float(f[4]),'op':float(f[5])}
                except: pass
        except Exception as e:
            print('  [warn] 腾讯昨收/开盘取数失败:',e,file=sys.stderr)
    return out

# ═══════════════════════════════════════════════════════════════════
# 阈值（数据校准值 · 非原版机密值）
# 校准数据：7017 首板样本(开盘啦涨停原因 kpl_004 + 腾讯前复权日K) 关联
#          5154 条竞价异动(fuyao 同花顺) + 全量243日竞价画像(19.5万信号)
# ═══════════════════════════════════════════════════════════════════
THRESH = {
    # 闸门①：温和高开。校准：全量竞价信号高开4-6%命中lift1.89、>8%均收益转负；
    #        首板样本高开2-4%二板率19.4%、4-6%34%。V6"高开但不开过热"→取 2%~7%。
    'gao_min': 2.0, 'gao_max': 7.0,
    # 闸门②：竞价量能相对放大 = 竞价匹配量/昨全天成交量 ×100。
    #        作者V6真实口径；历史校准：>=4% 二板率21.3%(lift1.25)。
    #        2026-11-25 修正：此前实盘误用 late(尾段增量比)代理(阈值40)导致口径错误、
    #        高乐股份量比虚高入库；现历史/实盘统一用 kpl_039 日K昨全天量算真实量比，阈值4.0。
    'vol_ratio_min': 4.0,
    # 闸门③：竞价换手活跃（竞价额/流通市值）。校准：首板竞价额中位约数百万，
    #        流通市值中位百亿级 → 换手活跃门槛 0.05%（防止地量无人接力）。
    'turnover_auc_min': 0.05,
    # 闸门④：竞价额规模。校准：>1000万命中lift1.37、<100万仅0.58。取 >=300万。
    'amt_wan_min': 300,
    # 闸门⑤：量价配合复合强度 = (高开幅度分位 × 量比分位) 的几何强度，
    #        校准：甜点格[高开4-6% & 放量]二板率显著高于基准。取复合分>=40。
    'vp_composite_min': 40,
    # 闸门⑥：昨日非一字板。校准：昨日换手<3%(一字倾向)虽二板率高但买不进/接盘风险，
    #        V6 规定一字直接否决 → 要求昨日换手 >= 3%。
    'yest_turnover_min': 3.0,
}

# 质量评分权重（三维度各 0-100 后按权重合成，权重为数据校准的非原版值）
W = {'open_quality':0.40, 'auc_absorb':0.35, 'yest_board':0.25}
# 次新剔除天数（我校准值·非原版机密值）：作者只说"剔除次新"，未给确切天数
NEW_STOCK_DAYS = 120


def is_compliant(name, code):
    """第一层：合规过滤。剔ST/次新由外部标记传入；这里做板块与ST判断。"""
    c=str(code).zfill(6)
    nm=str(name).upper()
    if 'ST' in nm or '退' in nm: return False, 'ST/退市'
    if c.startswith('688') or c.startswith('689'): return False, '科创板'
    if c.startswith('8') or c.startswith('4') or c.startswith('92'): return False, '北交所'
    if c.startswith('900') or c.startswith('200'): return False, 'B股'
    if c.startswith('60') or c.startswith('00') or c.startswith('30'): return True, ''
    return False, '非主板/创业板'


def is_new_stock(code, listing_date_map, today):
    """次新：上市不足 N 天(作者V6第一层要求剔除)。
    上市日期来源已解决(2026-11-25)：同花顺全量日K start 字段(fetch_listing_dates)，接口原值。
      - kpl_036 公司资料参数未记全(实测 errcode1020)已放弃；
      - kpl_039 日K条数不能判次新(上市多年的301688仅54条)已放弃。
    NEW_STOCK_DAYS=120(约半年)为【我校准的值，非原版机密值】，作者只说"剔除次新"未给确切天数；
    A股次新惯例多指上市1年内，首板接力须避开筹码不稳的次新，取偏审慎的120天。"""
    if not listing_date_map or code not in listing_date_map: return False, '无上市日期数据(未过滤次新)'
    try:
        rec=listing_date_map[code]
        # 兼容两种格式：'YYYY-MM-DD'/'YYYYMMDD' 字符串，或 fetch_listing_dates 返回的 {'start':...}
        raw=rec.get('start') if isinstance(rec,dict) else rec
        ld=pd.to_datetime(str(raw))
        days=(pd.to_datetime(today)-ld).days
        return days < NEW_STOCK_DAYS, f'上市{days}天'
    except: return False, '上市日期异常'


def gates(row, t):
    """第二层：结构闸门，一票否决。row 为含竞价特征的 dict。返回(是否全通过, 各闸门明细)"""
    g={}
    gao=row.get('gao_pct', np.nan)
    g['①温和高开'] = (not np.isnan(gao)) and (t['gao_min']<=gao<=t['gao_max'])
    vr=row.get('vol_ratio', np.nan)          # 竞价量/昨全天量 %(历史kpl历史榜 / 实盘kpl_039日K, 口径统一)
    g['②量能放大'] = (not np.isnan(vr)) and (vr>=t['vol_ratio_min'])
    ta=row.get('turnover_auc', np.nan)       # 竞价额/流通市值 %
    g['③换手活跃'] = (not np.isnan(ta)) and (ta>=t['turnover_auc_min'])
    amt=row.get('amt_wan', np.nan)
    g['④竞价额规模'] = (not np.isnan(amt)) and (amt>=t['amt_wan_min'])
    vp=row.get('vp_composite', np.nan)       # 量价复合强度 0-100
    g['⑤量价配合'] = (not np.isnan(vp)) and (vp>=t['vp_composite_min'])
    yt=row.get('yest_turnover', np.nan)      # 昨日换手 %
    g['⑥昨日非一字'] = (not np.isnan(yt)) and (yt>=t['yest_turnover_min'])
    passed=all(g.values())
    return passed, g


def qa_open(gao):
    """开幅质量分：温和高开(4-6)满分，过热/平开递减。校准依据见 THRESH①。"""
    if np.isnan(gao): return 0
    if 4<=gao<6: return 100
    if 2<=gao<4: return 80
    if 6<=gao<7: return 60
    if 0<=gao<2: return 30
    if gao<0: return 10
    return 0

def qa_absorb(vr):
    """竞价承接分：竞价量占昨总量比例。校准：>8%二板率42%(lift2.48)。"""
    if np.isnan(vr): return 0
    if vr>=8: return 100
    if vr>=4: return 75
    if vr>=2: return 45
    if vr>=1: return 20
    return 0

def absorb_score(row):
    """按口径算量能承接分：历史用竞价量/昨全天量%(qa_absorb原样)；
    实盘 row 带_vol_note 时 vol_ratio=late尾段增量比%，映射到等价分档(40→45,60→75,75→100)。"""
    vr=row.get('vol_ratio', np.nan)
    if np.isnan(vr): return 0
    if row.get('_vol_note'):
        if vr>=75: return 100
        if vr>=60: return 75
        if vr>=40: return 45
        return 20
    return qa_absorb(vr)

def qa_board(yt):
    """昨日板质分：换手健康(3-15%)满分，一字(<3%)零分。校准见 THRESH⑥。"""
    if np.isnan(yt): return 0
    if yt<3: return 0
    if 3<=yt<15: return 100
    if 15<=yt<25: return 60
    return 30


def build_rows_from_historical(day=None):
    """从已落地的真实历史数据构造待排序候选（用于逻辑验证 / 回放）。"""
    d=json.load(open(f'{OUT}/.yijin2_result.json'))
    rows=pd.DataFrame(d['rows']); rows['code6']=rows.code.astype(str).str.zfill(6)
    au=pd.read_csv(f'{BASE}/竞价异动_全量243天_分类别去重.csv',encoding='utf-8-sig')
    au['code6']=au.ticker.astype(int).astype(str).str.zfill(6)
    au=au.rename(columns={'bid_change_ratio':'auc_chg','bid_amount':'auc_amt',
                          'bid_volume':'auc_vol','previous_volume':'prev_vol','previous_amount':'prev_amt'})
    m=rows.merge(au[['date','code6','auc_chg','auc_amt','auc_vol','prev_vol','prev_amt','warn_name']],
                 left_on=['t1','code6'],right_on=['date','code6'],how='inner')
    if day: m=m[m.t1==day]
    out=[]
    for _,r in m.iterrows():
        pc=r.get('prev_amt') or np.nan
        out.append({
            'date':r['t1'],'code':r['code6'],'name':r['name'],
            'gao_pct':(r['auc_chg']*100) if pd.notna(r['auc_chg']) else np.nan,
            'vol_ratio':(r['auc_vol']/r['prev_vol']*100) if pd.notna(r.get('prev_vol')) and r['prev_vol'] else np.nan,
            'turnover_auc':(r['auc_amt']/r['float_cap']*100) if pd.notna(r.get('float_cap')) and r['float_cap'] else np.nan,
            'amt_wan':(r['auc_amt']/1e4) if pd.notna(r['auc_amt']) else np.nan,
            'yest_turnover':r.get('turnover',np.nan),
            'is_2board':bool(r['is_2board']),
        })
    return out


def enrich_vp(rows):
    """量价复合强度：高开与量能的协同（两者都在甜点区才高分）。"""
    for r in rows:
        g=r.get('gao_pct',np.nan); v=r.get('vol_ratio',np.nan)
        if np.isnan(g) or np.isnan(v): r['vp_composite']=np.nan; continue
        gq=qa_open(g); vq=absorb_score(r)
        r['vp_composite']=round((gq*vq)**0.5,1)   # 几何平均：两项都强才高


def run_rank(rows, day=None, listing_map=None, verbose=True):
    """执行三层，返回排序结果。"""
    t=THRESH
    enrich_vp(rows)
    stage1=[]; stage2=[]; stage3=[]
    for r in rows:
        ok,why=is_compliant(r['name'],r['code'])
        if not ok:
            stage1.append({**r,'out':why}); continue
        # 次新过滤（有上市日期才生效）
        if listing_map:
            isn,info=is_new_stock(r['code'],listing_map,r.get('date') or day or '')
            if isn: stage1.append({**r,'out':'次新:'+info}); continue
        pg,g=gates(r,t)
        if not pg:
            stage2.append({**r,'out':'闸门未过:'+','.join(k for k,v in g.items() if not v)}); continue
        oq=qa_open(r['gao_pct']); aq=absorb_score(r); bq=qa_board(r['yest_turnover'])
        total=round(W['open_quality']*oq+W['auc_absorb']*aq+W['yest_board']*bq,1)
        stage3.append({**r,'开幅质量':oq,'竞价承接':aq,'昨日板质':bq,'质量分':total})
    stage3.sort(key=lambda x:-x['质量分'])
    res={'mode':'rank','date':day or (rows[0].get('date') if rows else ''),
         '阈值来源':'数据校准值·非原版机密值','阈值':t,'权重':W,
         '第一层合规剔除':len(stage1),'第二层闸门剔除':len(stage2),
         '第三层入选':len(stage3),
         '说明':'V6不支持回测；本结果为逻辑复现/历史回放，非实盘建议',
         '排名':stage3}
    json.dump(res,open(V6OUT,'w',encoding='utf-8'),ensure_ascii=False,indent=1,default=str)
    if verbose:
        print(f"\n第一层合规剔除 {len(stage1)} | 第二层闸门剔除 {len(stage2)} | 第三层入选 {len(stage3)}")
        print(f"{'排名':<4}{'代码':<8}{'名称':<10}{'质量分':<8}{'开幅':<7}{'承接':<7}{'板质':<7}{'二板':<5}")
        for i,r in enumerate(stage3[:20],1):
            print(f"{i:<4}{r['code']:<8}{str(r['name'])[:8]:<10}{r['质量分']:<8}{r['开幅质量']:<7}{r['竞价承接']:<7}{r['昨日板质']:<7}{'√' if r.get('is_2board') else '-':<5}")
    return res


def build_rows_live(trade_day=None):
    """实盘模式(9:25-9:30)：拉昨日首板池 + 当日竞价榜，构造待排序候选。
    昨日首板：开盘啦 kpl_004 GetPlateInfo_w38（非东财，实测可回溯）。
    当日竞价：竞价抢筹榜(eltdx 通达信) + 腾讯昨收补高开。
    """
    import requests
    from datetime import date, timedelta
    trade_day = trade_day or date.today().isoformat()
    # 找上一交易日
    d=pd.to_datetime(trade_day)-timedelta(days=1)
    while d.weekday()>=5: d-=timedelta(days=1)
    prev_day=d.strftime('%Y-%m-%d')

    KPL='https://apphis.longhuvip.com/w1/api/index.php'
    UA={'User-Agent':'Dalvik/2.1.0 (Linux; U; Android 16; PKB110 Build/BP2A.250605.015)'}
    p={'a':'GetPlateInfo_w38','st':'100','c':'HisLimitResumption','PhoneOSNew':'1',
       'DeviceID':'','VerSion':'6.2.20.2','Index':'0','Red':'0','apiv':'w47','Date':prev_day}
    first_boards={}
    try:
        j=requests.post(KPL,data=p,headers=UA,timeout=18).json()
        for grp in j.get('list',[]):
            for x in grp.get('StockList',[]):
                if not isinstance(x,list) or len(x)<15: continue
                if str(x[10])!='1': continue     # boards==1 首板
                code=str(x[0]).zfill(6)
                first_boards[code]={'name':x[1],'seal_ts':x[6],'amount':x[8],
                    'float_cap':x[13] if len(x)>13 else None,'turnover':x[14] if len(x)>14 else None}
    except Exception as e:
        print('  [warn] 昨日首板池拉取失败:',e)
    print(f'  昨日({prev_day})首板 {len(first_boards)} 只')

    # 当日竞价榜
    tag=trade_day.replace('-','')
    ap=f'{OUT}/竞价抢筹_{tag}.json'
    auc_rows=[]
    if os.path.isfile(ap):
        auc_rows=json.load(open(ap,encoding='utf-8')).get('rows',[])
        print(f'  当日竞价榜 {os.path.basename(ap)}: {len(auc_rows)} 条')
    else:
        from datetime import date as _date
        if trade_day == _date.today().isoformat():
            # 仅当天：调竞价引擎取当下实时竞价异动(9:15后有效)
            print(f'  当日实盘：调用实时竞价引擎...')
            try:
                import auction_engine
                live=auction_engine.run(force=True)
                for x in live.get('items',[]):
                    auc_rows.append({'code':x.get('code'),'p':x.get('price'),
                                     'amt':(x.get('amt') or 0)/1e4,'lift':None})
                print(f'  实时竞价异动 {len(auc_rows)} 条 (as_of {live.get("as_of")})')
            except Exception as e:
                print(f'  [warn] 实时竞价引擎失败: {e}')
        else:
            print(f'  [提示] {trade_day} 为历史日，无预存竞价榜。V6 不支持历史回放(实时竞价数据不可回溯)，'
                  f'如实跳过——请用当日 9:25 实盘运行，或提供该日竞价榜文件。')
    aucmap={str(r['code']).zfill(6):r for r in auc_rows}

    # 腾讯昨收补高开(真实开盘价)
    need=list(first_boards.keys())
    prev=fetch_prev_close(need) if need else {}
    # 作者V6真实口径：昨日全天成交量(手)——竞价量/昨全天量 才是"竞价量能相对放大"
    prevvol=fetch_prev_volume(need, trade_day) if need else {}
    out=[]
    for code,fb in first_boards.items():
        ar=aucmap.get(code,{})
        pd_=prev.get(code) or {}
        pc=pd_.get('pc')                          # 昨收
        op=pd_.get('op')                          # 9:25 真实开盘价(定盘)
        # 高开必须用真实开盘价；竞价末笔 ar['p'] 是 9:24:5x 未定盘虚拟撮合价，
        # 含撤单失真(高乐股份 8.90→真实 8.70)，禁止用于闸门①/开幅质量评分。
        # 真实开盘价未取到(op<=0，如 9:25 前预跑)才降级用竞价价并标注。
        if op and op>0:
            px=op; gao_src='真实开盘价(9:25定盘)'
        else:
            px=ar.get('p'); gao_src='竞价末笔(未定盘·降级)'
        gao=((px/pc-1)*100) if (px and pc and pc>0) else np.nan
        amt=ar.get('amt')                        # 万
        # ===== 作者V6真实口径（2026-11-25 修正，替换 late 代理）=====
        # 闸门②"竞价量能相对放大" = 竞价匹配量(mv) / 昨全天成交量 ×100，与历史校准口径(4%)统一。
        # 第三层"竞价承接"也用同一比例（竞价量占总成交量比例，作者原话"竞价量占总成交的比例"）。
        # 之前误用 late(尾段增量比)代理：高乐 late=83.9 满分档，但真实量比仅2.05%(不合格)，
        # 导致高开2.65%虚价+量能虚高的垃圾混入第一。现改用 kpl_039 日K真实昨全天量。
        mv=ar.get('mv')                          # 竞价匹配量(手)
        pv=prevvol.get(code,{})
        yvol=pv.get('vol')                       # 昨全天成交量(手)
        if mv and yvol and yvol>0:
            vol_ratio=round(mv/yvol*100,3)
            vol_src=f'竞价量{mv}手/昨全天量{yvol}手({pv.get("day")})'
        else:
            vol_ratio=np.nan; vol_src='昨全天量缺失(未取到kpl_039日K)'
        ta=((amt*1e4)/fb['float_cap']*100) if (amt and fb.get('float_cap')) else np.nan
        out.append({
            'date':trade_day,'code':code,'name':fb['name'],
            'gao_pct':gao,'vol_ratio':vol_ratio,
            'turnover_auc':ta,'amt_wan':(amt if amt is not None else np.nan),
            'yest_turnover':(fb.get('turnover') if fb.get('turnover') is not None else np.nan),
            'is_2board':None,
            '_gao_src':gao_src,'_auc_px':ar.get('p'),'_open_px':op,
            '_vol_src':vol_src,'_late_ref':ar.get('late'),
            # 不再带 _vol_note → gates()/absorb_score() 走原版4%/8%口径
        })
    return out


def verify():
    """历史逻辑验证：各闸门是否符合 V6 描述方向（不是回测原工具）。"""
    rows=build_rows_from_historical()
    enrich_vp(rows)
    base=np.mean([r['is_2board'] for r in rows]) if rows else 0
    t=THRESH
    print(f"\n历史逻辑验证样本 {len(rows)} | 基准二板率 {base*100:.2f}%")
    print("(验证的是：V6 各闸门的取舍方向在历史上是否成立；非原版工具回测)\n")
    for key,label in [('①温和高开','gao'),('②量能放大','vol'),('④竞价额规模','amt'),
                      ('⑤量价配合','vp'),('⑥昨日非一字','yt')]:
        pass_cnt=sum(1 for r in rows if gates(r,t)[1].get(key))
        if pass_cnt==0: continue
        sub=[r for r in rows if gates(r,t)[1].get(key)]
        rate=np.mean([r['is_2board'] for r in sub])
        print(f"  {label:12s} 单闸门通过 {pass_cnt:5d} 只，二板率 {rate*100:5.1f}% (lift {rate/base:4.2f})")
    allpass=[r for r in rows if gates(r,t)[0]]
    rate=np.mean([r['is_2board'] for r in allpass]) if allpass else 0
    print(f"\n  六闸门全通过 {len(allpass)} 只，二板率 {rate*100:.1f}% (lift {rate/base:.2f})")
    print("  注：V6 排除一字/过热高开是出于可参与性，非单纯追二板率；")


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--live', action='store_true', help='实盘竞价时段取数排序(拉昨日首板池+当日竞价榜)')
    ap.add_argument('--file', default=None)
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('day', nargs='?', default=None)
    a=ap.parse_args()
    if a.verify:
        verify()
    elif a.live:
        rows=build_rows_live(a.day)
        if not rows:
            print('无候选。实盘需先生成当日竞价榜(竞价抢筹_YYYYMMDD.json)'); raise SystemExit
        # 作者V6第一层：剔除次新。上市日期用同花顺全量日K start 字段(接口原值)
        lmap=fetch_listing_dates([r['code'] for r in rows])
        print(f'  上市日期取得 {len(lmap)}/{len(rows)} 只(同花顺 start 字段)')
        run_rank(rows, a.day, listing_map=lmap)
    else:
        day=a.day
        rows=build_rows_from_historical(day)
        if not rows:
            print('无数据，可能日期不在历史覆盖内(2026-05-26~11-24)'); raise SystemExit
        run_rank(rows, day)
