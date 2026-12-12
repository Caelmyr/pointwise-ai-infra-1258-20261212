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

## 可选容器启动

```sh
docker compose up --build
```

仅运行标注服务，监听宿主端口 25020，数据库位于 Compose 命名卷。
