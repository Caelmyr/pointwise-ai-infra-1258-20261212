# TileTrace 内部设计

帧号、道号和扫描器权重在建档时固定。所有批次共享这一坐标系，单条修订保留完整的观测行。证据报告带当前修订的原始值和掩码，便于审核时重新归约。清单把结果页及其标签内容绑定到一份证据摘要。标注台领取和确认时独立核对页号、工位和已授予租约。

| 子系统 | 职责 | 主要入口 | 源码 | 单测 |
|---|---|---|---|---|
| 扫描接入 | 网格验证、批归一化、修订账查询 | `configure` `ingest` `source-log` | `capture/model.py` `capture/intake.py` | `test_capture.py` |
| 帧证据 | 当前修订、整数加权、覆盖和数值明细 | `inspect` `coverage` `lane-evidence` | `evidence/frames.py` `evidence/report.py` | `test_evidence.py` |
| 连续轨迹 | 最大分路径、稳定同分顺序、逐帧可选项 | `build` `track-options` | `tracking/decode.py` `tracking/paths.py` | `test_tracking.py` |
| 版清单 | 页切分、摘要、轨迹及取证复验 | `manifest` `manifest-check` `comparison` `export` | `edition/manifest.py` `edition/pages.py` | `test_edition.py` |
| 标注台 | 领页、确认和收据诊断 | `issue` `take` `confirm` `receipts` | `station/work.py` `station/tickets.py` | `test_station.py` |
| 修订采用 | 前缀约束解码、租约作废、采用重放与留置 | `adopt` | `adoption/policy.py` `tracking/decode.py` `station/work.py` | `test_adoption_station.py` `test_adoption_tracking.py` `test_adoption_hall.py` |
| 记录库 | SQLite 事务、走查和作业隔离 | `status` `history` `checks` | `archive/database.py` `archive/recording.py` | `test_archive.py` |
| 复跑 | 运输布局对拍和实际资源计量 | `demo` `bench` `fuzz` | `replay/courses.py` `replay/measure.py` | `test_replay.py` |

`capture` 将运输批验证为不可变读取。`evidence` 以 `(frame, source)` 选出当前读取，以绝对帧组装得分格。`tracking` 保留每层的最佳前驱，并用全前缀的稳定排名解决同分，避免依赖字典遍历。`edition` 校验以半开区间分页的完整覆盖。`station` 从版清单领取下一页，落盘的标注状态和收据通过 `archive` 在同一事务写入。

`adoption` 是唯一的修订交接策略：保留已确认前缀，不提供策略开关。`tracking.solve_with_prefix` 在普通分层解码上固定已确认道号，只对后缀做最大分动态规划，因此采用轨迹是前缀条件下的全局最优，并保持整条道号序列的同分排名。前缀自身在新证据中被掩蔽或与后缀无法合法衔接时，分别记录 `prefix-unobserved` 与 `prefix-joins-illegal` 留置，保留收据且不换发页面。采用决定（含留置）连同其请求指纹存入标注台文档，同一采用身份跨进程重放返回同一记录；接受采用时启用新一代活动清单并清空旧预约租约，旧租约的会话与清单身份不再匹配，确认会被拒绝。`checks` 以每代的起始页（`base_page`）核对页序，使保留前缀的跨代收据仍可审计。

同一批次在写入前核对所有现存身份，任何冲突都使 SQLite 事务回退。操作日志只记录实际状态变化。草案构建与对外签发分别可读，生产台通过 `take` 的租约确认归档页。单运行每次归约的开销取决于帧数、源数和道数。轨迹层在每道检查由最大横移界定的邻道，并保存回溯指针。测量入口中的回放核验使用与正式草案构建相同的归约、解码和清单代码。
