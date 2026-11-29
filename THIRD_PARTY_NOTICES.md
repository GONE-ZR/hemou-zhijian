# 第三方组件与许可证

本项目以 GNU AGPL v3.0 发布。主要第三方依赖如下，完整条款以各自仓库为准。

| 组件 | 用途 | 许可证 |
| --- | --- | --- |
| [Flask](https://github.com/pallets/flask) | Web 框架 | BSD-3-Clause |
| [paho-mqtt](https://github.com/eclipse/paho.mqtt.python) | MQTT 客户端 | EPL-2.0 / EDL-1.0 |
| [OpenCV](https://github.com/opencv/opencv-python) | 图像采集与处理 | Apache-2.0 |
| [NumPy](https://github.com/numpy/numpy) | 数值计算 | BSD-3-Clause |
| [Ultralytics](https://github.com/ultralytics/ultralytics) | YOLOv8 检测/分割训练与推理 | AGPL-3.0 |
| [PyTorch](https://github.com/pytorch/pytorch) | 深度学习运行时 | BSD-3-Clause |
| [PyInstaller](https://github.com/pyinstaller/pyinstaller) | 打包 | GPL-2.0-or-later（含 bootloader 例外） |
| [pygrabber](https://github.com/vitale232/pygrabber)（可选） | Windows 摄像头设备名枚举 | MIT |

## 关于 AGPL

`ultralytics` 采用 AGPL-3.0。只要本项目包含并分发它，整体就应按 AGPL-3.0 分发，
包括通过网络提供服务时向使用者提供源码。若不希望承担该义务，需要：

1. 向 Ultralytics 购买商业许可证，或
2. 移除 `ultralytics` 依赖，改用 ONNX Runtime 等推理后端，并使用授权清晰的模型。

## 模型权重

仓库不包含训练权重。通过 Releases 分发的演示权重同样按 AGPL-3.0 提供；
使用者自备的权重由其自行确认来源与授权。
