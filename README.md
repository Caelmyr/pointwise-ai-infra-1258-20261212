# TileTrace 室内定位轨迹标注台

## 本机运行

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m tiletrace demo
PYTHONPATH=src python3 -m tiletrace bench --frames 160 --repeats 7
PYTHONPATH=src python3 -m tiletrace fuzz --frames 31 --rounds 12
PYTHONPATH=src python3 -m tiletrace --db /tmp/tiletrace.sqlite serve --port 25020
```

使用 Python 3.11 标准库。`demo` 自带临时 SQLite 文件并完成四帧标注。`bench` 计量从已加载运输批到通过复验的清单，返回每秒帧数和记录数、P95 及 `tracemalloc` 峰值字节。`fuzz` 改变运输切分、修订顺序和回送位置，另以枚举对拍短路径。

## 工作流

扫描器分别回传某帧在各平行标带上的带符号定点分数。TileTrace 保存原始修订，融合当前版本分数，在相邻帧移动约束下解码。清单按绝对帧分成可由标注台领取的页，确认后生成逐页收据。

```sh
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op configure @sample_data/hall-grid.json
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op ingest @sample_data/hall-captures.json
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op build '{"run":"hall-west"}'
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op status '{"run":"hall-west"}'
```

HTTP 服务提供 `GET /healthz`、`GET /routes` 和使用同一 JSON 契约的 `POST /v1/{action}`。详见 [接口](docs/SPEC.md) 和 [设计](docs/DESIGN.md)。

## 录像修订采用

标注进行中收到合法修订时，`adopt` 保留已确认前缀（质检仍可引用原收据），在当前证据上解码前缀条件下的最高分整条轨迹，并从前缀之后的第一页继续发页；未确认的旧租约立即作废。请求带 `adoption` 身份和标注台当前清单摘要 `base_manifest`：

```sh
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op ingest @sample_data/hall-revision.json
PYTHONPATH=src python3 -m tiletrace --db /tmp/hall.sqlite op adopt \
  '{"run":"hall-west","adoption":"adopt-west","base_manifest":"<当前清单 digest>"}'
```

返回采用 `token`、证据摘要、轨迹分数与道号、保留的已确认帧范围与收据、`next_page` 或留置 `reason`。同一采用身份可安全重放，过时 `base_manifest` 返回冲突且不改变活动状态。HTTP 对应 `POST /v1/adopt`。

## 可选容器启动

```sh
docker compose up --build
```

仅运行标注服务，监听宿主端口 25020，数据库位于 Compose 命名卷。
