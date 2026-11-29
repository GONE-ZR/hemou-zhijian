# -*- coding: utf-8 -*-
"""极简事件总线：保存最新状态快照 + 给每个 SSE 客户端一个队列。"""
import queue
import threading
import time
from collections import deque


class Bus:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs = []
        self.state = {
            'ts': None,
            'camera': {'online': False, 'detection': {}},
            'env': {}, 'pest': {}, 'decision': {}, 'agronomy': [],
            'baseline': {}, 'mqtt': {'connected': False},
        }
        self.events = deque(maxlen=200)

    # ---- 状态 ----
    def update(self, patch):
        with self._lock:
            for k, v in patch.items():
                self.state[k] = v
            self.state['ts'] = time.strftime('%Y-%m-%d %H:%M:%S')

    def get(self):
        with self._lock:
            # 浅拷贝即可，前端只用 JSON 序列化
            return dict(self.state)

    # ---- 订阅 ----
    def subscribe(self):
        q = queue.Queue(maxsize=64)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, event, data=None):
        item = {'event': event, 'data': data, 'ts': time.strftime('%H:%M:%S')}
        with self._lock:
            self.events.append(item)
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(item)
            except queue.Full:
                pass

    def recent_events(self, limit=30):
        with self._lock:
            return list(self.events)[-limit:]
