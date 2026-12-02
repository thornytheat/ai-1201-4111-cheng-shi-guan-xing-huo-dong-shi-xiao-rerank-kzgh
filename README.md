> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 城市观星活动时效重排

社区天文活动策划员维护开放望远镜观测场次，生成按观测主题与云量时效编排的场次单。活动策划员给近期还有席位的观星体验按主题编排。开场前的天气有效期、云量和主题配额联动。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m sky_calendar demo
PYTHONPATH=src python3 -m sky_calendar seed
PYTHONPATH=src python3 -m sky_calendar request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `moom viewing`。云量事件升高后，回执提示核对天空状态。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18210/healthz
curl -sf http://127.0.0.1:18210/routes
curl -sf http://127.0.0.1:18210/api/sky/schedule \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m sky_calendar --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.sqlite`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
