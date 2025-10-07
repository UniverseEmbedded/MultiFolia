# Region Observation (区域观察)

这是一个通过 JVM 系统属性启用的可选功能，用于观察服务器中各个区域（Region）的边界、所属线程和中心区块等信息。此功能可以帮助服务器管理员或开发者了解区域的动态变化情况。

## 如何启用和配置

您可以通过在启动服务器时添加 Java 系统属性来启用和配置此功能。

### 主要开关

-   `-Dmf.obs=true`
    -   **功能**: 启用区域观察功能。
    -   **默认值**: `false` (禁用)。

### 配置选项

以下选项仅在 `-Dmf.obs=true` 时生效：

-   `-Dmf.obs.interval=<ticks>`
    -   **功能**: 设置记录日志的间隔（以 tick 为单位）。例如，设置为 `200` 将表示每 200 个 tick 记录一次信息。
    -   **默认值**: `200`。

-   `-Dmf.obs.stdout=<true|false>`
    -   **功能**: 是否将观察信息输出到服务器控制台。
    -   **默认值**: `true` (启用)。

-   `-Dmf.obs.json=<true|false>`
    -   **功能**: 是否将观察信息以 JSONL 格式写入到文件中。
    -   **默认值**: `false` (禁用)。

-   `-Dmf.obs.file=<path>`
    -   **功能**: 指定 JSONL 文件的输出路径。
    -   **默认值**: `debug/regions-observe.jsonl`。

### 启动参数示例

```bash
java -Dmf.obs=true -Dmf.obs.interval=100 -Dmf.obs.json=true -jar server.jar
```

此示例将：
1.  启用区域观察。
2.  每 100 个 tick 记录一次。
3.  同时输出到控制台和 JSONL 文件。
4.  JSONL 文件将保存到默认路径 `debug/regions-observe.jsonl`。

## 输出格式

### 控制台输出

控制台输出是人类可读的格式，样例如下：

```
[MF-OBS] ts=1677654321000 tick=12345 region=1 world=world thread="Folia-Region-1" center=[10,20] bounds={min=[0,10], max=[19,29]}
```

-   `ts`: 时间戳 (毫秒)。
-   `tick`: 当前的游戏刻。
-   `region`: 区域的唯一 ID。
-   `world`: 区域所在的世界名称。
-   `thread`: 处理该区域的线程名称。
-   `center`: 区域的中心区块坐标 `[x, z]`。
-   `bounds`: 区域的边界，由最小和最大区块坐标 `{min=[minX, minZ], max=[maxX, maxZ]}` 定义。

### JSONL 文件输出

如果启用了 JSONL 输出，每一行都是一个独立的 JSON 对象，包含与控制台输出相同的信息。

```json
{"ts":1677654321000,"tick":12345,"region":1,"world":"world","thread":"Folia-Region-1","center":{"x":10,"z":20},"bounds":{"minX":0,"minZ":10,"maxX":19,"maxZ":29}}
```

这种格式便于使用工具进行自动化分析和处理。
