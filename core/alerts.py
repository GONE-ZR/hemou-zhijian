"""告警 webhook：把 alarms.build 里的新增告警推送到飞书 / 企微 / 钉钉 / 通用地址。

只在后台 tick 里定期检查，不阻塞请求线程；同一告警在 repeat_minutes 内不重复推送。
发送状态落在 data/alerts_state.json，重启后不会立刻重复轰炸。
"""
import json
import os
import threading
import time
import urllib.request

LEVEL_ORDER = {'info': 1, 'warn': 2, 'critical': 3}


class AlertNotifier:
    def __init__(self, cfg, data_dir, logger=None):
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get('enabled'))
        self.url = str(self.cfg.get('webhook_url') or '')
        self.fmt = str(self.cfg.get('format') or 'auto')
        self.min_level = str(self.cfg.get('min_level') or 'warn')
        self.repeat = max(60, int(float(self.cfg.get('repeat_minutes', 30)) * 60))
        self.timeout = float(self.cfg.get('timeout_s', 5))
        self.log = logger or (lambda m: None)
        self._lock = threading.Lock()
        self._sent = {}
        self._state_path = os.path.join(data_dir, 'alerts_state.json')
        self._load()

    def _load(self):
        try:
            with open(self._state_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._sent = {str(k): float(v) for k, v in data.items()}
        except (OSError, ValueError):
            self._sent = {}

    def _save(self):
        try:
            tmp = self._state_path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self._sent, f, ensure_ascii=False)
            os.replace(tmp, self._state_path)
        except OSError as exc:
            self.log(f'[告警] 状态写入失败：{exc}')

    def _format(self):
        if self.fmt != 'auto':
            return self.fmt
        url = self.url.lower()
        if 'feishu' in url or 'larksuite' in url:
            return 'feishu'
        if 'qyapi.weixin.qq.com' in url:
            return 'wecom'
        if 'oapi.dingtalk.com' in url:
            return 'dingtalk'
        return 'generic'

    def payload_for(self, item):
        """把一条告警转成目标平台需要的 JSON。"""
        level = item.get('level') or 'info'
        text = (f"[{level}] {item.get('title') or ''}\n"
                f"{item.get('detail') or ''}\n"
                f"来源：{item.get('source') or '-'}  时间：{item.get('ts') or '-'}")
        fmt = self._format()
        if fmt == 'feishu':
            return {'msg_type': 'text', 'content': {'text': text}}
        if fmt in ('wecom', 'dingtalk'):
            return {'msgtype': 'text', 'text': {'content': text}}
        return {'title': item.get('title'), 'text': text, 'level': level,
                'source': 'hemou-zhijian'}

    def check(self, state):
        """检查当前告警并异步推送；返回本次新推送的条数。"""
        if not (self.enabled and self.url):
            return 0
        from core import alarms as alarms_mod

        items, _ = alarms_mod.build(state, limit=50)
        now = time.time()
        todo = []
        with self._lock:
            cutoff = now - 86400
            self._sent = {k: v for k, v in self._sent.items() if v >= cutoff}
            for item in items:
                level = item.get('level') or 'info'
                if LEVEL_ORDER.get(level, 0) < LEVEL_ORDER.get(self.min_level, 2):
                    continue
                key = str(item.get('id') or item.get('title') or '')
                if now - self._sent.get(key, 0) < self.repeat:
                    continue
                self._sent[key] = now
                todo.append(item)
        if not todo:
            return 0
        self._save()
        threading.Thread(target=self._send, args=(todo,), daemon=True).start()
        return len(todo)

    def _send(self, items):
        for item in items:
            try:
                self._post(item)
            except Exception as exc:                           # noqa: BLE001
                self.log(f'[告警] webhook 发送失败：{exc}')

    def _post(self, item):
        data = json.dumps(self.payload_for(item), ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(
            self.url, data=data, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            resp.read()

    def send_test(self):
        if not self.url:
            return False, '未配置 alerts.webhook_url'
        item = {
            'id': 'test', 'level': 'info', 'title': '禾眸智鉴测试告警',
            'detail': '如果你收到这条消息，说明 webhook 配置正确。',
            'source': 'system', 'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
        }
        try:
            self._post(item)
            return True, '测试消息已发送'
        except Exception as exc:                               # noqa: BLE001
            return False, f'发送失败：{exc}'
