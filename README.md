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

## 整月人分钟发券结算（vouchers）

`backend/src/business/vouchers/` 是独立于数据库与 Redis 的纯标准库结算域，覆盖八个
独立月份的申报、回算、用券与实测台账，每月 60 件待派。口径与门线如下：

- **报多少发多少**：街道按站里上报的整月总人分钟发券，`issued_minutes == reported_minutes`。
- **合计口径**：`合计 = 清单逐件计划汇总 + 整月风险`（风险储备默认逐件计划汇总的 8%）。
- **回算基线**：逐件实测人分钟汇总，并校验合计对照回算的偏差。
- **余量同比例**：每月用券按发券的固定比例（默认 8% 余量）摊到逐件工单，券月月剩；
  若用券目标超出实测汇总，引擎直接报错，不允许静默截断破坏同比例口径。
- **窄转角门线**：窄转角件实测超计划的件数每月必须落在 1–7 件，否则整月拒绝。
- **偏差序列**：4.1%、4.5%、3.7%、6%、7%、4.9%、6%、5.4%，平均偏差 0.90%（门线 3%），
  八个月券均够用（门线至少六个月）。
- **幂等**：`IdempotentSettlement` 以规范化请求哈希为键并加锁，并发提交或失败重试的
  合计与逐件计划与单独运行逐字段一致。
- **整批门线（原子拒绝）**：整批至多 5000 条、耗时至多 2 秒、tracemalloc 峰值内存
  至多 480 MiB；任一突破抛 `BatchRejectedError`，不返回任何部分月份结果，修正后可重提。
  实测 5000 条约 0.25 秒、峰值约 1.2 MiB。

```sh
cd backend
python -m pytest src/business/vouchers/tests -q     # 36 条验收测试
python -m scripts.voucher_demo                      # 八个月台账摘要
python -m scripts.voucher_demo --json               # 完整 JSON（含逐件计划/实测/用券）
```

本地开发可在 `backend/` 下安装 `requirements.txt`，设置 Compose 中的四个连接及认证变量并运行
`uvicorn src.main:app` 和 `python -m src.worker`。

停止栈用 `docker compose down`。项目采用 [MIT](LICENSE)。
