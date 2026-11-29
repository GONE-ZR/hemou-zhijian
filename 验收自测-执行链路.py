# -*- coding: utf-8 -*-
"""验收自测 · 执行链路（前端 → 后台 → MQTT → 虚拟仿真平台 → 回执）

用法：
    python -X utf8 验收自测-执行链路.py

一次性把「网页点下去到底有没有真的到 KPC 画布」验完：
  1. 读 /api/state，列出画布器件与已接线的通道
  2. 逐路下发 ON（带 6 秒自动关），等 ack 回执
  3. 打印 PASS / FAIL，最后统一 OFF 复位

注意：这是**真实下发**，KPC 画布上对应的继电器会真的吸合。
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = 'http://127.0.0.1:5001'
WAIT_S = 8.0
DURATION_S = 6


def _req(path, body=None, timeout=20):
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={'Content-Type': 'application/json'})
    try:
        return json.load(urllib.request.urlopen(req, timeout=timeout))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode('utf-8', 'replace'))
        except Exception:
            return {'ok': False, 'msg': 'HTTP %s' % exc.code}
    except Exception as exc:
        return {'ok': False, 'msg': '连不上后台 %s：%s' % (BASE, exc)}


def state():
    return _req('/api/state', timeout=10) or {}


def relay_of(st, rid):
    for r in ((st.get('platform') or {}).get('relays') or []):
        if r.get('id') == rid:
            return r
    return {}


def main():
    st = state()
    if not st:
        print('✗ 后台没响应：先启动后台（启动禾眸智鉴.bat）')
        return 1

    plat = st.get('platform') or {}
    src = plat.get('devices_source') or {}
    print('=' * 62)
    print('器件来源 : %s（画布 %s 个器件 → %s 类）' %
          (src.get('source_file') or '静态清单', src.get('raw_count'), src.get('count')))
    print('环境数据 : ts=%s · %s 秒前' % ((st.get('env') or {}).get('ts'), st.get('env_age_s')))
    print('MQTT     : %s  %s:%s' % ('已连接' if (st.get('mqtt') or {}).get('connected') else '未连接',
                                    (st.get('mqtt') or {}).get('host'), (st.get('mqtt') or {}).get('port')))
    cam = st.get('camera') or {}
    print('摄像头   : %s · %s fps' % ('在线' if cam.get('online') else '离线', cam.get('fps')))
    print('=' * 62)

    wired = [r for r in (plat.get('relays') or []) if r.get('wired')]
    if not wired:
        print('✗ 没有任何已接线通道，无法验证执行链路')
        return 1

    results = []
    for r in wired:
        rid = r['id']
        print('\n[#%d] %s  → device=%s' % (rid, r['name'], r.get('device')))
        res = _req('/api/relay', {'id': rid, 'on': True,
                                  'duration_s': DURATION_S, 'reason': '验收自测'})
        print('   下发 : %s  %s' % ('OK' if res.get('ok') else 'FAIL', res.get('msg') or ''))

        ack, waited = None, 0.0
        while waited < WAIT_S:
            time.sleep(0.5)
            waited += 0.5
            cur = relay_of(state(), rid)
            if cur.get('ack_ok') is not None:
                ack = cur
                break
        if ack is None:
            print('   回执 : 无（%.0f 秒内没等到）—— 检查画布是否「开始运行」、继电器是否通电' % WAIT_S)
            results.append((rid, False))
        else:
            good = bool(ack.get('ack_ok'))
            print('   回执 : %s · %s（%.1f 秒）' % ('ACK OK' if good else 'ACK 失败',
                                                  ack.get('ack_msg'), waited))
            results.append((rid, good))

        off = _req('/api/relay', {'id': rid, 'on': False, 'reason': '验收自测复位'})
        print('   复位 : %s' % ('OK' if off.get('ok') else (off.get('msg') or 'FAIL')))
        time.sleep(0.6)

    print('\n' + '=' * 62)
    for rid, good in results:
        print('  #%d  %s' % (rid, 'PASS' if good else 'FAIL'))
    ok = all(g for _, g in results)
    print('结论：%s' % ('全部通道下发 + 回执正常，前端控制可直达仿真平台'
                       if ok else '存在失败通道，按上面的提示逐条排查'))
    print('=' * 62)
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
