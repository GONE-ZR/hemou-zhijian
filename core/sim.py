# -*- coding: utf-8 -*-
"""演示数据发生器：没有仿真平台在线时，用它模拟环境读数与虫量。

数据走和 MQTT 完全相同的入库/决策链路（source=sim），所以看板表现一致。
"""
import math
import random
import threading
import time


class Simulator:
    def __init__(self, cfg, on_env, on_pest, log):
        self.cfg = cfg
        self.on_env = on_env
        self.on_pest = on_pest
        self.log = log
        self.running = False
        self._stop = threading.Event()
        self._t0 = time.time()
        self._pest_level = 4.0

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self.running = True
        self._t0 = time.time()
        threading.Thread(target=self._loop, daemon=True).start()
        self.log('演示数据已启动（模拟仿真平台上报）')

    def stop(self):
        self._stop.set()
        self.running = False
        self.log('演示数据已停止')

    def _loop(self):
        base = self.cfg
        while not self._stop.is_set():
            t = time.time() - self._t0
            temp = base.get('base_temp', 26) + 3.2 * math.sin(t / 90.0) + random.uniform(-0.4, 0.4)
            hum = base.get('base_humidity', 70) + 7 * math.sin(t / 130.0 + 1.2) + random.uniform(-2, 2)
            soil_t = base.get('base_soil_temp', 22) + 1.4 * math.sin(t / 300.0) + random.uniform(-0.3, 0.3)
            light = max(0.0, 38000 + 12000 * math.sin(t / 60.0) + random.uniform(-1500, 1500))
            rain = 0.0 if (t % 420) < 300 else round(random.uniform(2.0, 9.0), 1)
            self.on_env({
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'temp': round(temp, 1),
                'humidity': round(max(20, min(98, hum)), 1),
                'soil_temp': round(soil_t, 1),
                # KPC 实验台没有土壤湿度模拟器，这里也不造假，交给后台软测量
                'light': round(light, 0),
                'co2': round(base.get('base_co2', 520) + 40 * math.sin(t / 200.0) + random.uniform(-20, 20), 0),
                'rain': rain,
                'rain_forecast': 0.0 if (t % 420) < 300 else round(random.uniform(4.0, 14.0), 1),
                'valid': True,
                'reason': '',
                'source': 'sim',
            })
            # 虫量缓慢爬升，超阈值后回落（模拟防治效果）
            self._pest_level += random.uniform(-0.25, 0.45)
            self._pest_level = max(0.5, min(14.0, self._pest_level))
            c = self._pest_level
            self.on_pest({
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'count': round(c, 1),
                'count_low': round(max(0, c * 0.75), 1),
                'count_high': round(c * 1.25, 1),
                'area_pct': round(min(45.0, c * 1.6), 2),
                'classes': {'Corn Borers': int(round(c * 0.7)), 'Corn Earworms': int(round(c * 0.3))},
                'source': 'sim',
            })
            self._stop.wait(max(1.0, float(base.get('interval_s', 3))))
