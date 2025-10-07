我来实现MultiFolia，mc版本选择1.21.8，基于https://github.com/PaperMC/Folia/tree/ver/1.21.8 进行修改，你来写一个任务列表，每个任务都需要是可以调试来验证独立修改是否成功的

---

太好了，下面给你一份“**MultiFolia（基于 Folia 1.21.8）**”的实现任务清单。每个任务都含有**目标 / 关键修改 / 可独立验证的调试方法**，方便你逐步落地与回归。所依托的事实（Folia 区域化并行模型、调度器、1.21.8 分支、MultiPaper 的区块所有权理念等）均附有出处。

---

# 阶段 A｜基线与可观察性

1. 基线构建（Folia 1.21.8）

* 目标：从 `ver/1.21.8` 分支成功本地构建并跑起纯 Folia 单服，确认行为与基线一致。
* 修改：无（仅拉分支、构建脚本，保留后续打补丁的骨架）。
* 调试验证：`/version` 显示 Folia 1.21.8，TPS 稳定 20；记录构建 commit 与 Actions 的 1.21.8 更新记录一致。([GitHub][1])

2. 区域可视化与日志注入

* 目标：在不改变逻辑的前提下，打印/导出**区域（region）边界**与**所属线程**，为后续“跨服所有权”做观测。
* 修改：在 `TickRegionScheduler` 首/尾与 region 初始化/销毁处加可开关日志（系统属性 `-Dmf.obs=1`）。
* 调试验证：进入游戏飞一圈，控制台周期输出“RegionID、中心 Chunk、线程编号”。（Folia 的“每个独立区域自带 tick loop，线程池并行”是本文后续设计的前提。）([PaperMC 文档][2])

3. 调度器探针（Schedulers Probe）

* 目标：确认 **Global / Region / Entity / Async** 四类调度器在 1.21.8 的可用性与调用路径。
* 修改：写一个最小插件，分别在四类调度器中调度 noop 任务，并打印当前调度器类型与线程信息。
* 调试验证：日志中能区分四种调度器（Folia 新增的调度器族必须被正确识别，后续我们会在“镜像区”禁写）。([PaperMC 文档][3])

---

# 阶段 B｜“集群单世界”最小可行链路（Master ⇄ Server）

> Folia 的区域是**动态合并/拆分**的（regionizer 会把相邻区块组团并可能在运行中重组），因此**不能把“Folia 区域”直接当作集群的稳定所有权单元**。MultiFolia 采用\*\*“Chunk 列（或 Chunk）级的所有权租约”**作为稳定键（RegionKey 由维度ID + ChunkX + ChunkZ 定义），在本地仍由 Folia 的区域线程 tick，但 tick 前需**查询所有权\*\*。参考 MultiPaper 的“区块所有权 + 读写分离/订阅”思想。([PaperMC 文档][4])

4. 定义集群键与 OwnershipManager 抽象

* 目标：引入 `OwnershipManager` 接口（Local / Cluster 两实现），其 `owns(chunkKey)` 决定当前节点是否可 **tick/写**。
* 修改：在 `TickRegionScheduler` 的“region 内 section/chunk 迭代前”查询 `OwnershipManager`；本阶段默认 Local 模式恒真。
* 调试验证：切换系统属性 `-Dmf.cluster=off/on`，观察日志“OWN CHECK=always-true / via-Cluster”。

5. 搭建 **MultiFolia-Master**（独立进程）

* 目标：实现最小 RPC：`AcquireLease(chunkKey, serverId) / Release / Heartbeat / Subscribe`（内存表 + TTL）。
* 修改：独立模块（可先用 Netty/gRPC 任一），提供 HTTP/CLI 监控端点 `/owners`。
* 调试验证：单服向 Master 周期心跳；`curl /owners` 可见租约；关闭服后 TTL 到期回收。

6. 集成 ClusterOwnershipManager（服务端侧）

* 目标：服在需要 tick 未持有的 chunk 时，请求 Master 领取；若被拒，则本机对该 chunk 进入**镜像（只读）模式**。
* 修改：在“region tick 前”对即将触达的 chunkKey 做租约校验，拒绝时打 `MIRROR MODE` 标记。
* 调试验证：开两台服连接同一 Master，强制让两端玩家靠近同一边界，观察租约在 Master 上的转移记录。([MultiPaper][5])

---

# 阶段 C｜镜像与状态传播（只读同步 → 可写接管）

7. 区块/实体最小快照与**增量**流

* 目标：为镜像区建立**状态订阅**：拥有者服将 block/entity 变更作为增量流（队列+压缩）广播给订阅者。
* 修改：新增 “变更捕手”（hook）收集**方块更新、实体生成/销毁、NBT 关键域**，做去抖/合并并上报。
* 调试验证：A 服所有者破坏/放置方块，B 服镜像能**只读**看到效果（但禁止交互）。可在镜像区使用交互检查，任何写操作抛“非本地区/非持有权”错误。（理念与 MultiPaper “外服只读保同步”的描述一致。）([GitHub][6])

8. “只读正确性”护栏

* 目标：在镜像区禁止**写路径**：包括 Region/Entity/Global 调度器上的可能写操作。
* 修改：在关键写 API/事件处添加 `Thread + Ownership` 双检查，给出明确异常堆栈（便于插件作者适配）。
* 调试验证：测试插件在镜像区尝试 `setBlock` / `teleport` / 修改实体数据 → 统一被拒且日志包含 chunkKey 与调度器名。([PaperMC 文档][3])

---

# 阶段 D｜跨服“交接”（Handoff）

9. 玩家跨服迁移（边界切换）

* 目标：当玩家移动至由他服持有的 chunk 时，执行**热迁移**（通过 Velocity “现代转发 + 插件消息”或自带轻代理）。
* 修改：在“准备离开本服的最后一刻”打包玩家运行态（背包、状态、冷却、效果、统计等），经代理把连接切到目标服并注入状态。
* 调试验证：站在两服分界处来回穿越，包丢失率为 0，背包/效果无丢失；Velocity 需启用 modern forwarding。([PaperMC 文档][7])

10. 非玩家实体迁移（生物、抛射物）

* 目标：与玩家类似，对**跨边界**的生物/抛射物进行“下线-上线”式迁移（生成唯一迁移ID，目标侧校验幂等）。
* 修改：实现 `EntityHandoff` 协议，确保朝向/速度/AI 目标/Leash 等被封送。
* 调试验证：用拴绳带动物跨界、射箭跨服，确认目标服产生同一实体轨迹与行为。

11. 负载引导与 **/mf route** 调试命令

* 目标：提供“把玩家（或坐标）路由到 X 服”的命令与“按服压测分配”的策略。
* 修改：Master 增加负载指标（TPS、活跃区域、订阅数），Server 侧 `/mf route <player> <server>`。
* 调试验证：观察命令后玩家立刻迁移；Master 负载端点出现变化。([MultiPaper][5])

---

# 阶段 E｜一致性与容错

12. **/save-all** 集群屏障

* 目标：实现“保存栏栅”（barrier）：发起全局 save，所有**持有区**先落盘，再允许镜像区释放缓存。
* 修改：Master 发起 save-barrier，收集各服确认；失败或超时则回滚/重试。
* 调试验证：不停跨服移动 + 周期 save-all，强杀一个拥有者服进程，重启后不出现坏区块。（Folia 行政文档提供了常规管理背景）([PaperMC 文档][8])

13. 所有权租约与“孤儿接管”

* 目标：拥有者掉线或心跳丢失时，Master 将租约迁移给附近订阅者并广播**快照刷新**。
* 修改：Master 增加 `Lease-Expire → Reassign` 流程；Server 端在接管后请求最新全量快照。
* 调试验证：kill -9 拥有者服，镜像服在 TTL 后接管并继续 tick；玩家不掉线或仅短时 rubber-band。([MultiPaper][5])

14. 时间与 Tick 同步策略

* 目标：保证跨服后的**游戏时间、天气、随机源**一致性（最少：世界级别时间/天气由 Master 主导）。
* 修改：Master 下发世界时钟（世界时间步进、天气状态），服内区域 tick 仅消费本地线程调度。
* 调试验证：两服看/播相同时间天气；跨服不出现昼夜错位。（Folia 自身是“多 region 多线程 20 TPS”前提）([PaperMC 文档][2])

---

# 阶段 F｜插件/生态兼容

15. “本地/全局” API 暴露

* 目标：提供 **`isChunkLocal(key)` / `isEntityLocal(entity)` / `getAllOnlinePlayersCluster()`** 等 API，兼容 MultiPaper 类似语义。
* 修改：`multifolia-api` 工件 + javadoc，提醒开发者把写操作限定在“本地”。
* 调试验证：示例插件用 `isChunkLocal` 只在本地执行 `setBlock`，镜像区不执行。([GitHub][6])

16. Folia 调度器与写路径联动

* 目标：在 Region/Entity 调度器投递写任务前，校验**本地所有权 + 线程归属**，违反时抛出清晰异常。
* 修改：在 `RegionScheduler` / `EntityScheduler` 包装器增加 OwnershipGuard。
* 调试验证：测试插件在镜像区用 RegionScheduler 改方块，抛“NotLocalOwner on RegionScheduler”。（Folia 的调度器族参考官方开发文档）([PaperMC 文档][3])

17. 全局广播/聊天/计分板一致性

* 目标：`broadcastMessage`、聊天管道、计分板、队伍、BossBar 等走**跨服通道**。
* 修改：在这些全局面向对象上增加“集群总线”实现。
* 调试验证：两服玩家能互见聊天、共享计分板；（Folia issue 中也有人提到广播范围问题，便于回归）([GitHub][9])

---

# 阶段 G｜性能与工具

18. 变更流与快照编码优化

* 目标：对方块/实体变更流做“类型批处理 + 坐标差分 + 压缩”，降低跨服带宽。
* 修改：实现 `DeltaBatcher`，对高频方块更新（红石/流体）做聚合。
* 调试验证：基准对比压测前后跨服带宽与延迟。

19. 可视化 **/mf map** 与 **/mf debug**

* 目标：提供命令：ASCII 小地图显示“本服在刻/他服在刻/镜像/未加载”，以及“周边区块所有权”。
* 修改：仿 MultiPaper 的可视化工具集（不过我们绘制的是 **Chunk 键**）。
* 调试验证：跑图命令，移动玩家位置，实时变化。([GitHub][6])

20. 指标与火焰图

* 目标：Prometheus 指标：`mf_lease_grants_total`、`mf_mirror_chunks`、`mf_handoffs_total` 等；并集成 async-profiler 采样入口。
* 修改：metrics 模块 + `jfr`/`async-profiler` 启动参数。
* 调试验证：Grafana 能看到跨服迁移峰值与镜像区规模变化。

---

# 阶段 H｜边界案例与打磨

21. 复杂机制回归：红石/流体/区块更新

* 目标：确保跨服边界的红石、活塞、流体更新一致。
* 修改：对“越界写”全部走所有权迁移或远程执行队列。
* 调试验证：边界搭红石时钟观察稳定性。（Paper 全局配置里有与区块/更新相关的项，可作为复查背景）([PaperMC 文档][10])

22. 传送/床重生/世界间移动

* 目标：`/tp`、传送门、死亡重生在集群下仍正确地分配目标服并注入状态。
* 修改：对“位置跳变”统一走路由层；跨世界时按目标世界活跃服择优。
* 调试验证：在边界附近传送与重生，多次回归稳定。

23. 崩溃/重启恢复

* 目标：节点异常退出后，快照 + 增量能让新拥有者快速恢复一致。
* 修改：在本地 WAL 落盘最近增量（仅持有区块），重启时比对 Master 水位。
* 调试验证：压力下随机 kill/重启，世界一致性不破坏。

24. 文档与开发者指南

* 目标：写“插件适配指南”：如何判断本地/镜像、如何在 Folia 的各类调度器里安全写、全局对象如何跨服。
* 修改：`docs/` 补齐 FAQ 与常见陷阱。
* 调试验证：用指南重写你的 1–2 个内部插件做试点，跑通。

---

## 设计要点（为何这样拆）

* **Folia 的核心是“区域化并行 + 无主线程”**，区域可动态合并/拆分，因此集群所有权要选用**稳定键（Chunk/Chunk 列）**，把“是否可写/可 tick”变成一个**租约问题**，这与 MultiPaper 针对区块的“所有权 + 订阅同步”模型一致。([PaperMC 文档][2])
* **调度器是护栏**：Folia 定义了 Global/Region/Entity/Async 四类调度器，我们利用它在镜像区**一刀切禁写**，在本地所有权区域放行，并产出清晰错误，帮助插件作者适配。([PaperMC 文档][3])
* **迁移链路沿用业界常规**：玩家/实体的跨服迁移可利用 Velocity 的现代转发与插件消息通道落地，降低自研代理的复杂度。([PaperMC 文档][7])

---

如果你愿意，我可以把**任务 4–6 的骨架代码结构**（接口定义 + 线程/调度守卫点位 + Master 的最小 gRPC IDL）直接按你现有仓库布局写出来，方便你立即开工。

[1]: https://github.com/PaperMC/Folia/actions/workflows/build.yml?utm_source=chatgpt.com "Patch and Build · Workflow runs · PaperMC/Folia"
[2]: https://docs.papermc.io/folia/reference/overview/?utm_source=chatgpt.com "Overview"
[3]: https://docs.papermc.io/paper/dev/folia-support/?utm_source=chatgpt.com "Supporting Paper and Folia"
[4]: https://docs.papermc.io/folia/reference/region-logic/?utm_source=chatgpt.com "Region logic"
[5]: https://multipaper.io/multipaper/how-it-works.html?utm_source=chatgpt.com "How it works"
[6]: https://github.com/MultiPaper/MultiPaper?utm_source=chatgpt.com "MultiPaper/MultiPaper: Multi-server, single-world papermc ..."
[7]: https://docs.papermc.io/velocity/configuration/?utm_source=chatgpt.com "Configuring Velocity"
[8]: https://docs.papermc.io/folia/admin/?utm_source=chatgpt.com "Administration"
[9]: https://github.com/PaperMC/Folia/issues?utm_source=chatgpt.com "Issues · PaperMC/Folia"
[10]: https://docs.papermc.io/paper/reference/global-configuration/?utm_source=chatgpt.com "Global configuration | PaperMC Docs"

---

