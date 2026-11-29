# 硬件接入契约（MQTT PROTOCOL）

> 后端不直连任何传感器。真实硬件只要按本文话题和 JSON 格式发布数据，就能接入；
> 不需要改后端代码，也不需要 IVS 仿真平台。

## 1. 话题

话题前缀在 `config.json → mqtt.topics` 配置，默认值：

| 方向 | 默认话题 | QoS | retain | 用途 |
| --- | --- | --- | --- | --- |
| 上行 | `testtopic/farm/sensor/env` | 0 | 否 | 环境数据 |
| 上行 | `testtopic/farm/vision/pest` | 0 | 否 | 虫口数 / 病斑面积 |
| 下行 | `testtopic/farm/cmd/device` | 1 | 否 | 控制指令 |
| 上行 | `testtopic/farm/device/state` | 0 | 是 | 设备状态 |
| 上行 | `testtopic/farm/device/ack` | 1 | 否 | 执行回执 |
| 上行 | `testtopic/farm/notify/water_fertilizer` | 0 | 否 | 水肥提醒 |

后端会同时订阅 `<topic>` 和 `<topic>/#`，所以你可以带子主题（如 `/plotA`）。

## 2. 环境数据

话题：`testtopic/farm/sensor/env`

```json
{
  "timestamp": "2026-11-29 18:30:00",
  "dev_id": "sensor-001",
  "temp": 28.4,
  "humidity": 86,
  "light": 32000,
  "rain": 0,
  "soil_temp": 22.5,
  "soil_moisture": 78,
  "co2": 520,
  "rain_forecast": 0
}
```

字段说明：

| 字段 | 单位 | 必填 | 说明 |
| --- | --- | --- | --- |
| `temp` | ℃ | 建议 | 空气温度；`temperature` / `温度` 也兼容 |
| `humidity` | % | 建议 | 空气湿度 |
| `soil_temp` | ℃ | 可选 | 土壤温度 |
| `soil_moisture` | % | 建议 | 土壤含水率；缺测时后端用软测量估算 |
| `light` | lx | 可选 | 光照 |
| `co2` | ppm | 可选 | CO₂ |
| `rain` | mm | 可选 | 当前降雨 |
| `rain_forecast` | mm | 可选 | 未来 24h 预计降雨 |

缺字段会显示 `--`，后端不会补造数据。

## 3. 虫情数据

话题：`testtopic/farm/vision/pest`

```json
{
  "timestamp": "2026-11-29 18:30:05",
  "dev_id": "cam-001",
  "count": 9,
  "count_low": 7,
  "count_high": 11,
  "classes": { "Corn Borers": 6, "Corn Earworms": 3 },
  "area_pct": 2.4
}
```

- 只发 `count` 也可以，后端按 ±25% 生成区间
- `area_pct` 是病斑面积占比（%），没有视觉时可不发
- 频率建议 1~10 秒一帧

## 4. 控制指令（下行）

话题：`testtopic/farm/cmd/device`

```json
{
  "timestamp": "2026-11-29 18:31:00",
  "msg_id": "relay-1-1794836341954",
  "cmd": "water_on",
  "relay": 1,
  "relay_name": "喷灌",
  "token": 1,
  "state": 1,
  "duration_s": 60,
  "reason": "墒情低于下限",
  "origin": "hemou-backend"
}
```

`cmd` 取值：`water_on/off`、`spray_on/off`、`lamp_on/off`、`light_on/off`。
`token` 为 0/1，方便只认开关量的 PLC / LoRa 继电器。

## 5. 设备状态与回执

状态（retain）：`testtopic/farm/device/state`

```json
{
  "timestamp": "2026-11-29 18:31:02",
  "origin": "hemou-backend",
  "devices": [
    { "relay": 1, "name": "喷灌", "on": true, "token": 1, "remaining_s": 58 }
  ]
}
```

回执：`testtopic/farm/device/ack`

```json
{ "relay": 1, "result": "ok", "msg": "喷灌已开启" }
```

`result` 为 `ok / success / on / off / done / executed / true / 1` 时视为成功。

## 6. 水肥提醒

话题：`testtopic/farm/notify/water_fertilizer`

```json
{ "kind": "irrigation", "level": "warn", "text": "墒情 52%，建议 30 分钟内滴灌 12 分钟" }
```

## 7. 最小接入示例

仓库自带一个可运行模板：[examples/sensor_bridge/bridge_template.py](../examples/sensor_bridge/bridge_template.py)

```powershell
python examples\sensor_bridge\bridge_template.py --host 127.0.0.1 --port 1883
```

它每 3 秒生成一帧环境/虫情数据并发到默认话题，可用来验证链路。

### Modbus TCP / RTU(RS485)

真实传感器如果是 Modbus：

```powershell
python -m pip install -r requirements-hardware.txt
python examples\sensor_bridge\modbus_bridge.py --map examples\sensor_bridge\modbus_map.example.json --dry-run
```

把 `modbus_map.example.json` 里的寄存器地址、缩放系数换成设备手册里的值，再去掉
`--dry-run` 即可。字段名与本文第 2 节一致，后端不需要改。

## 8. 安全与边界

- 生产环境请给 Broker 开账号密码，并在 `config.json → mqtt` 填写
- 需要 TLS 时设置 `mqtt.tls.enabled=true` 和 `mqtt.tls.ca_cert`
- 控制指令会驱动真实继电器：先在无负载条件下验证，再接入喷灌/喷药设备
- 后端不校验设备身份；设备接入前请在网络层做隔离或白名单
