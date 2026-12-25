# Solar Charge Planner

Home Assistant 自定义集成：按太阳能余电和发电预报控制便携电源充电。
开发目标机型：EcoFlow RIVER 3 Max Plus（RIVER 3 Plus + EB600）。

> 早期版本（0.3.0），尚未长期实机运行。请先观察几天。

## 前提
- 上述插件的 Backup Reserve 开关关闭时需发送 `energy_backup_en = 0`：`river3.py` 中 `1 if value else None` 改为 `1 if value else 0`。
- [hassio-ecoflow-cloud](https://github.com/moonelfyu2-cmyk/hassio-ecoflow-cloud)。
  该版本把 River 3 Plus 充电功率限制在 305 W，要用更高功率需自行修改上限。
- [Open-Meteo Solar Forecast](https://github.com/rany2/ha-open-meteo-solar-forecast)
- **EcoFlow App 中设置 11:00–13:00 定时充电**（本集成在此时段关闭 Backup Reserve 并调功率，请在选项中选择该开关）。

## 逻辑
| | 晴天 | 阴天 |
|---|---|---|
| 余电充电 | 7:30–8:30、13:30–15:30 | 7:30–11:00、13:00–15:30 |
| 市电补电 | 11:00–13:00 | 11:00–13:00 |
| 电动车（手动） | 8:30–13:30 | 11:00–13:00 |

- 7:00：预报 8:30–13:30 ≥ 6 kWh 为晴天，否则阴天（含取不到预报），并发通知。
- 11:00 和 12:00：按缺口计算市电充电功率。
- 开始充电：Backup Reserve = 充电上限。停止：Backup Reserve = 当时 SoC。
- 时间表在 `const.py` 中修改，其余参数在集成选项中修改。

## 安装
HACS → 自定义存储库 → 填本仓库地址，类型选 Integration → 安装 → 重启 →
设置 → 设备与服务 → 添加 “Solar Charge Planner”。
添加后“启用”开关默认关闭，确认实体无误后再打开。

## 已知限制
- 电表不带方向时，按 20 秒采样判断电表与发电变化的相关性；样本不足时退回按负载猜测。
  发电和电表传感器请按相同的相线顺序选择。仍可能判错。
  有带方向的数据（例如 B 路由）请勾选“电表带方向”。
- 电动车时段按固定时间表推定。
- 关闭“启用”开关或停用集成后，充电功率和 Backup Reserve 保持最后的值。
- HA 停止时，App 定时充电仍会执行。
