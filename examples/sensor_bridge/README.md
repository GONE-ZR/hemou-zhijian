# 传感器桥模板

把任意传感器数据发布成禾眸智鉴能识别的 MQTT 报文。

## 运行

```powershell
# 先启动一个 MQTT Broker（默认 127.0.0.1:1883）
python examples\sensor_bridge\bridge_template.py --host 127.0.0.1 --port 1883
```

然后启动后台，看板「感知 → 环境与天气」应开始出现数据。

## 改成真实数据源

只改两个函数：

- `gen_env(i)`：返回一帧环境数据（温度、湿度、土壤、光照、CO₂…）
- `gen_pest(i)`：返回一帧虫情数据（虫口数或视觉结果）

其余发布逻辑、话题、JSON 结构保持不变。话题定义见 [docs/PROTOCOL.md](../../docs/PROTOCOL.md)。

## 常用参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--host` / `--port` | `127.0.0.1` / `1883` | MQTT Broker |
| `--prefix` | `testtopic/farm` | 话题前缀 |
| `--interval` | `3.0` | 发布间隔（秒） |

## Modbus TCP / RTU(RS485)

```powershell
python -m pip install -r requirements-hardware.txt

# 1. 复制并修改寄存器映射
copy examples\sensor_bridge\modbus_map.example.json modbus_map.json

# 2. 先 dry-run，校验字段 / 寄存器 / 缩放，不连设备
python examples\sensor_bridge\modbus_bridge.py --map modbus_map.json --dry-run

# 3. 真实读取并发布
python examples\sensor_bridge\modbus_bridge.py --map modbus_map.json
```

映射文件的关键字段：

| 字段 | 说明 |
| --- | --- |
| `mode` | `tcp` 或 `rtu` |
| `host` / `port` | Modbus TCP 地址 |
| `serial_port` / `baudrate` | RTU 串口与波特率（如 `COM3` / `9600`） |
| `unit` | 从站地址 |
| `points[].field` | 对应后端的字段名（`temp`、`humidity`、`soil_moisture`…） |
| `points[].type` | `holding` 或 `input` |
| `points[].register` | 寄存器地址 |
| `points[].scale` / `offset` | 原始值 × scale + offset |

> 寄存器地址按设备手册从 0 还是 1 开始，各家不同；dry-run 只校验映射格式，
> 真实地址请对照设备手册确认。
