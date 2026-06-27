# Linkerhand Life O20

本项目是一个本地 Web 控制服务，用于驱动 Linkerhand O20 灵巧手和玩偶表演动作。它包含：

- 本地 HTTP 服务：`life_server/`
- Web 控制界面：`web/`
- 本地动作库和设置：`data/`
- O20 CANFD 硬件通信：`demo/.../HCanbus.dll`
- R20/O20 可视化模型资源：`urdf/`
- Qwen Realtime 语音动作生成入口：`skill.md` + `life_server/qwen_realtime.py`

## 当前姿态约束

为了避免麦克风碰地或撞到其他手指，所有动作帧都会经过安全归一化：

- 拇指指根 `>= 58`
- 拇指指尖 `>= 80`
- 拇指侧摆 `>= 160`
- 拇指旋转 `<= 64`
- 食指侧摆固定 `-30`
- 小拇指侧摆固定 `-20`

初始/结束帧统一为：

```text
[58,80,160,64,-30,0,0,0,0,0,0,0,0,-20,0,0,0]
```

AI 生成的新动作也必须遵守这个姿态。

## Windows 运行环境

推荐环境：

- Windows 10/11 64 位
- Anaconda 或 Miniconda
- Python 3.11 或 3.12
- CANFD 适配器驱动已安装，设备管理器中能看到 WinUSB 设备
- O20 手和 CANFD 适配器正常连接

Python 依赖：

```bat
pip install -r requirements.txt
```

当前服务核心只依赖 Python 标准库。使用 Qwen Realtime 语音时需要 `websocket-client`。

## 启动

如果已有 `linkerhand` conda 环境：

```bat
run.bat
```

或手动启动：

```bat
conda activate linkerhand
python -m life_server --host 127.0.0.1 --port 18080
```

打开：

```text
http://127.0.0.1:18080
```

## 硬件配置

主要配置在 `data/settings.json`：

```json
{
  "host": "127.0.0.1",
  "port": 18080,
  "driver": "hardware",
  "hand_side": "right",
  "default_speed": 40,
  "canfd_device": 0,
  "poll_hardware": false
}
```

说明：

- `driver`: `hardware` 强制连接硬件，`auto` 连接失败时回退仿真，`simulation` 只仿真
- `hand_side`: `right` 或 `left`
- `default_speed`: 建议 40 到 60
- `canfd_device`: 多个 CANFD 适配器时用于选择设备
- `poll_hardware`: 默认 `false`，避免接收线程影响实时控制

`HCanbus.dll` 默认从这里查找：

```text
demo/O20_hand_ui_canfd_release_2026_04_27/_internal/HCanbus.dll
```

也可以用环境变量指定：

```bat
set O20_CANFD_DLL=C:\path\to\HCanbus.dll
```

## Qwen 语音

在网页 Action Studio 里填写 Qwen API Key 并保存。也可以手动写入 `data/settings.json` 的 `qwen.api_key`。

迁移给别人或提交代码前，建议清空 API Key。

## 移植到另一台电脑

### 源码包方式

如果目标电脑已经有 Python/conda 环境，需要复制这些内容：

- `life_server/`
- `web/`
- `data/actions.json`
- `data/settings.json` 或重新按需配置
- `urdf/`
- `demo/O20_hand_ui_canfd_release_2026_04_27/_internal/HCanbus.dll`
- `requirements.txt`
- `run.bat`
- `skill.md`
- `README.md`

另一台电脑需要：

1. 安装 Anaconda/Miniconda。
2. 创建或准备 `linkerhand` 环境。
3. 安装依赖：`pip install -r requirements.txt`。
4. 安装 CANFD/WinUSB 驱动。
5. 插入 CANFD 设备和 O20 手。
6. 运行 `run.bat`。

### 完整便携包方式

完整便携包会额外包含 `runtime/` Python 运行环境。目标电脑不需要安装 conda 或 pip 依赖，解压后运行：

```bat
run_portable.bat
```

完整便携包仍然需要目标电脑安装 CANFD/WinUSB 驱动，并插入 O20 硬件。Qwen API Key 默认不会随包分发，需要在网页里重新填写。

## 常用排查

- 启动提示未扫描到 CANFD：检查 USB、WinUSB 驱动、设备是否被其他程序占用。
- 设备打开失败：关闭其他 O20/CANFD 程序后重试。
- 页面能动但实物不动：确认 `data/settings.json` 中 `driver` 是 `hardware` 或 `auto`，并检查服务启动日志。
- AI 不生成动作：检查 Qwen API Key 和网络。
- 模型姿态和硬件不同：优先以硬件实际零位为准，调整 `web/urdf_viewer.js` 的 URDF 映射。
