# Solar Charge Planner

Home Assistant 自定义集成：按太阳能余电和发电预报控制便携电源充电。
开发目标机型：EcoFlow RIVER 3 Max Plus（RIVER 3 Plus + EB600）。

> 早期版本（0.6.0），尚未长期实机运行。请先观察几天。

## 前提
- **删除 EcoFlow App 中的定时充电任务**。充电全部由 Backup Reserve Level 控制。
- [hassio-ecoflow-cloud](https://github.com/moonelfyu2-cmyk/hassio-ecoflow-cloud)。
  该版本把 River 3 Plus 充电功率限制在 305 W，要用更高功率需自行修改上限。
- [Open-Meteo Solar Forecast](https://github.com/rany2/ha-open-meteo-solar-forecast)

## 逻辑
| 时段 | 动作 |
|---|---|
| 7:30–11:00 | 按余电充电 |
| 11:00–13:00 | 市电补足下午余电填不上的部分（12:00 重算） |
| 13:00–15:30 | 按余电充电 |

- 开始充电：Backup Reserve = 充电上限。停止：Backup Reserve = 当时 SoC。
- 7:00 前不下发任何指令。
- 时间表在 `const.py` 中修改，其余参数在集成选项中修改。

## 安装
HACS → 自定义存储库 → 填本仓库地址，类型选 Integration → 安装 → 重启 →
设置 → 设备与服务 → 添加 “Solar Charge Planner”。
添加后“启用”开关默认关闭，确认实体无误后再打开。

## 已知限制
- 电表不带方向时，按两路推算用电的连续性判断买卖电，结果约滞后 3 分钟。需要正好两路电表、
  单相三线。200 V 大负载（电动车、空调）按固定功率识别，变频空调功率变化时容易判错。
  有带方向的数据（例如 B 路由）请勾选“电表带方向”。
- 关闭“启用”开关或停用集成后，充电功率和 Backup Reserve 保持最后的值。
