# -*- coding: utf-8 -*-
"""开盘啦涨停天梯名单（从 出手窗口.py 内联，云端自包含）。
旧接口 GetZhangTingTianTi(apphis/w38) 历史正常但当天返空；
新接口 _W47(apphwhq) 有当天但只返最新交易日、忽略 Date。"""
import requests

U = 'https://apphis.longhuvip.com/w1/api/index.php'
BASE = {'a': 'GetZhangTingTianTi', 'apiv': 'w38', 'c': 'FuPanLa', 'PhoneOSNew': '2',
        'DeviceID': '8f2c1d34-5a6b-4c7d-9e0f-1a2b3c4d5e6f', 'VerSion': '5.17.0.9',
        'Token': '0', 'UserID': '0', 'Red': '1'}
UA = {'User-Agent': 'lhb/5.17.0.9 (iPhone; iOS 16.0)'}

U_NEW = 'https://apphwhq.longhuvip.com/w1/api/index.php'
BASE_NEW = {'a': 'GetZhangTingTianTi_W47', 'c': 'FuPanLa', 'PhoneOSNew': '1',
            'DeviceID': '', 'VerSion': '6.2.20.2', 'Red': '0', 'apiv': 'w47'}
UA_NEW = {'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 16; PKB110 Build/BP2A.250605.015)'}


def _tian_ti_new_fallback(ymd):
    try:
        j = requests.post(U_NEW, data=BASE_NEW, headers=UA_NEW, timeout=15).json()
        rd = (j.get('Date') or j.get('date') or '').replace('-', '')
        if rd != ymd:
            return None
        seen = {}
        for g in (j.get('StockList') or []):
            if not isinstance(g, list):
                continue
            for x in g:
                if isinstance(x, list) and len(x) >= 3:
                    try:
                        seen[x[0]] = {'code': x[0], 'name': x[1], 'board': int(x[2])}
                    except Exception:
                        pass
        return list(seen.values()) if seen else None
    except Exception:
        return None


def tian_ti(ymd):
    p = dict(BASE); p['Date'] = ymd
    try:
        r = requests.get(U, params=p, timeout=20, headers=UA)
        if r.status_code != 200 or not r.text.strip().startswith('{'):
            return _tian_ti_new_fallback(ymd)
        out = []
        for x in (r.json().get('StockList') or []):
            if isinstance(x, list) and len(x) >= 3:
                try:
                    out.append({'code': x[0], 'name': x[1], 'board': int(x[2])})
                except Exception:
                    pass
        if out:
            return out
        return _tian_ti_new_fallback(ymd)
    except Exception:
        return _tian_ti_new_fallback(ymd)
