"""冒烟：告警 webhook 的报文格式、去重状态持久化。"""
import os
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE_DIR)

from core.alerts import AlertNotifier

FAILS = []
ITEM = {
    'id': 'abc', 'level': 'warn', 'title': '虫情分级 2 级',
    'detail': '虫量 8 头/图', 'source': '视觉', 'ts': '2026-11-29 18:30:00',
}


def ck(name, cond, detail=''):
    print(f"{'[PASS]' if cond else '[FAIL]'}  {name}  {detail}")
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix='hemou_alert_')

    cases = [
        ('https://open.feishu.cn/open-apis/bot/v2/hook/x', 'msg_type'),
        ('https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x', 'msgtype'),
        ('https://oapi.dingtalk.com/robot/send?access_token=x', 'msgtype'),
        ('https://example.com/hook', 'level'),
    ]
    for url, key in cases:
        n = AlertNotifier({'webhook_url': url}, tmp)
        payload = n.payload_for(ITEM)
        ck(f'{key} 报文', key in payload, str(payload)[:80])

    n2 = AlertNotifier({}, tmp)
    ok, msg = n2.send_test()
    ck('未配置地址时拒绝发送', ok is False, msg)

    n3 = AlertNotifier({}, tmp)
    n3._sent = {'abc': 123.0}
    n3._save()
    n4 = AlertNotifier({}, tmp)
    ck('去重状态可持久化', n4._sent.get('abc') == 123.0, str(n4._sent))

    print(f"== 结论：{'PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)} ==")
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
