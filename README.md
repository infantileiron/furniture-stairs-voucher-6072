# 榆搬公益·大件家具楼梯下运派班

榆搬公益家具共用站的 12 人班组接收捐赠大件。接线员手抄楼层和转角条件，班长往往低估窄转角拆装用时，临场中止的件又占着运输配额。本服务从已完单学习下运人分钟，按搬运车和班组容量交接排班。

## 业务流程

1. 07:40 接收 deck06_move_tickets.csv，分清已下运并复盘的历史工单与当日候选。
2. 07:45 核对工单的楼梯转角净宽、家具最窄横截面、楼段和可否拆装。
3. 07:50 按历史班日留出验证工时模型，并估算 80% 经验缓冲。
4. 08:00 YM-01 按 210 人分钟预算优先排给厢车班，交接预测净工时与缓冲。
5. 08:05 YM-03 转角净余不足 6 厘米且无法拆装，由现场踏勘先查可行路线。
6. 08:10 对未见家具或楼梯组合的 YM-04 退回接线员补录，不占用班次。
7. 08:15 值班负责人核对分车清单和剩余人分钟，签发至司机和装卸队。

重量、楼段、体积与转角净余进入数值向量，家具类别 × 楼梯形态、家具类别 × 可拆状态同类别一起哈希至 128 维，用岭回归预测整单人分钟。按历史班日分组留出，另用独立校准组的正残差 80% 分位作储备。转角、车型与班次容量按业务门线计算。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19540/healthz
```

示例配置启用模拟数据，适用于 localhost。API 文档位于
`http://127.0.0.1:19540/docs`。Python 必须为 **3.11.2**。
五个服务使用同一套 Compose，FastAPI 和计算 worker 共用 Python 镜像，
NGINX 提供本机 HTTP 入口，PostgreSQL 保存数据版本、计算和签审，Redis 提供 worker 唤醒与登录限流。

| 角色 | 演示账号 | 操作 |
|---|---|---|
| analyst | analyst@demo.local | 上传 CSV，提交异步计算 |
| reviewer | reviewer@demo.local | 查看审计，复核签发或退回 |
| viewer | viewer@demo.local | 查看数据、结果及签发清单 |

密码均为 `Yangfan-demo-2026`。通过 `POST /api/auth/login` 取得 JWT，
其余业务请求设置 `Authorization: Bearer <token>`。
`docker compose exec -T backend python -m scripts.seed_demo` 可重复初始化演示账号和快照。
独立部署时更新 `JWT_SECRET`、`DB_PASSWORD`，并将 `SEED_DEMO` 设为 `false`。

## 接口

| 流程 | 请求 |
|---|---|
| 读取字段与业务说明 | `GET /api/profile` |
| 读取样本版本和记录 | `GET /api/datasets`、`GET /api/datasets/{dataset_id}/rows` |
| 导入版本 | `POST /api/datasets`，请求体 UTF-8 CSV，头 `Content-Type: text/csv` 与 `X-Dataset-Name` |
| 提交计算 | `POST /api/runs`，JSON 为 `{"dataset_id":"…","options":{}}` |
| 轮询实算和查阅交接清单 | `GET /api/runs/{run_id}`、`GET /api/plans/{run_id}` |
| 记录复核 | `POST /api/plans/{run_id}/review`，JSON 为 `{"decision":"approved","note":"已核对明细"}`，退回用 `returned` |
| 导出已签发的工作清单 | `GET /api/plans/{run_id}/export` |

数据导入按内容哈希去重。CSV 须包含下列字段和唯一的 `case_id`。
`cohort` 接受 `history`（参考或训练）和 `candidate`（待计算）。

| 字段 | 类型 |
|---|---|
| `batch` | category |
| `furniture` | category |
| `stair` | category |
| `detachable` | category |
| `kg` | number |
| `flights` | number |
| `turn_cm` | number |
| `section_cm` | number |
| `volume_m3` | number |
| `priority` | number |
| `crew_minutes` | optional_number |

## 模型参数

- `crew_budget_minutes` 班次总人分钟，正整数，默认 210。
- `van_capacity_m3` 厢车可分配立方米，范围 0.001–100，向下保留三位小数，默认 3.4。

计算状态为 `queued`、`running`、`succeeded`、`failed`。
计算失败通过 run 的 `error` 返回，修正输入后可提交新 run。
种子由 `backend/src/business/demo.py` 生成，模型拟合与业务分流位于 `backend/src/business/`。
底层 API、存储和签审在 `backend/src/`，镜像启动与演示数据初始化位于 `backend/`。
本地开发可在 `backend/` 下安装 `requirements.txt`，设置 Compose 中的四个连接及认证变量并运行
`uvicorn src.main:app` 和 `python -m src.worker`。

停止栈用 `docker compose down`。项目采用 [MIT](LICENSE)。
