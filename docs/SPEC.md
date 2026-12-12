# TileTrace 接口

CLI 形式为 `python3 -m tiletrace --db FILE op ACTION JSON`。`JSON` 也可用 `@FILE` 或 `-` 分别从文件或标准输入读取。HTTP 对应 `POST /v1/ACTION`，请求和响应均为 JSON。所有动作带 `run`。

## 录像网格和源数据

| 动作 | 额外输入 | 返回 |
|---|---|---|
| `configure` | `grid` 内含 `run`、`frames`、`lanes`、`max_step`、`page_size`、`sources` | 固定网格和摘要 |
| `ingest` | `chunks` 为记录数组组成的数组。记录含 `source`、`frame`、`revision`、`scores` | 本次接收和重送数量、批摘要 |
| `source-log` | 可选 `start`、`stop`、`source`、`limit`、`after` | 原始修订、下一页游标 |
| `coverage` | 无 | 每个扫描器的空缺、掩码和有效槽数 |
| `lane-evidence` | `frame`、`lane` | 带符号加权项、缺失和掩码项 |
| `inspect` | 无 | 当前证据、覆盖和来源修订 |

帧和道从 0 编号。各扫描器权重为建档时声明的正整数。每条记录的 `scores` 数组长度等于道数，值为带符号整数或 `null`。`null` 表示该读数屏蔽。0 是有效测量。每 `(source, frame, revision)` 内容固定，同内容可重送，异内容报冲突。每 `(source, frame)` 采用最高版本，该完整新版替代整行。每一帧均需要所登记扫描器的记录及至少一条有观测的候选标带。半开区间采用 `[start, stop)`。

## 轨迹和清单

`build` 在当前证据完备并可连续移动时，保存证据与完整清单。否则返回 `status=held`，理由可能是 `source-coverage` 或 `no-continuous-track`。完整轨迹每帧一条标带，走到下一帧的横移幅不得超过 `max_step`。同分按整条道号序列升序确定。`track-options` 按帧返回改选其他道时能得到的最高整轨迹分。

| 动作 | 额外输入 | 返回 |
|---|---|---|
| `manifest` / `evidence` | `digest` | 归档文档 |
| `comparison` | `left`、`right` 清单摘要 | 来源、轨迹范围、页和分数变化 |
| `manifest-check` | `manifest` 摘要 | 逐页一致性、来源重新归约、道号跨度 |
| `export` | `manifest` 摘要、`start`、`stop` | 指定帧范围的草案标签；供检查，不产生收据 |

## 标注台

`issue` 接收 `manifest` 摘要并核对当前取证状态。标注台同一任务只派出一个未确认页。`take` 需要 `request` 和 `worker`，返回精确绝对帧、标签、清单摘要和 `lease`。已领取未确认的页可以用相同请求重读。`confirm` 需要 `request`、`worker`、`lease`、`labels`，成功写入一份收据并推进页号。确认失败保留在途租约，已成功同请求可安全重放。

`status` 返回网格、最新清单和标注台游标。`receipts` 返回按确认顺序排列的收据及标注工作量。`history` 可带 `after`、`limit`，读取操作日志。`checks` 检查存储完整性及收据和原始清单的关联。所有落库状态使用同一 SQLite 路径跨进程读回。

畸形请求、未找到资源、状态冲突和超过入口体积上限分别对应 HTTP 400、404、409 和 413。CLI 失败写 JSON 到 stderr 并以 2 退出。
