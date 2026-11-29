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
