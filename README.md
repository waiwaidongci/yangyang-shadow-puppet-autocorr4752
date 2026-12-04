# 影偶彩条投影定位复排

澄幕影偶剧团三位巡演灯光师和两块标尺幕布的纯后端工作流。跨场地复排时沿校准圆环采集色带亮度。灯光师需要区分幕面整体平移、重复间距走样和曝光不足，单点峰值随投射起点变化，也不能识别非对称定位标。交接不依赖圆环起点的色带指纹、定位标偏移和按剧场场次去重的重排工单。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18320/healthz
curl --fail http://127.0.0.1:18320/api/workflow
```

直接访问 API 使用端口 19320，通过网关使用 18320，PostgreSQL 映射至 17820。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `chengmu-stripe-rehearsal-14.json` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-shadow-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/shadow-stripe-calibrations` 定位 `chengmu-stripe-rehearsal-14.json`。自有批次通过 `POST /api/shadow-stripe-calibrations` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 空间循环自相关特征 指标 `holdout_period_accuracy`。门槛为 ≥ 0.80，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18320/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-shadow-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/shadow-restaging-cards?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

输入是校准圆环 12 个等距位置的亮度与单独读取的非对称定位标。循环自相关先去均值，再用本段能量归一，将每个位置与其偏移后的读数相乘后求和，得到 2 至 6 格间距的五维指纹。循环平移只改变读取次序，相关系数保持不变。寻找接近最大值且高于最小复现强度的最短周期，以免把整数倍当作基本间距。复排位置由定位标单独恢复。三处场地起算，每隔三个场地作默认留出，检查标定间距准确率及最低曝光对比；默认留出只用于复核，调参与阈值挑选另走下方的剧场隔离流程。

15:10 灯光师采集彩条，15:20 审核员复核曝光、间距和定位标是否一致。复排容量对应一处剧场一个场次提示的复测时段。暗幕先重测曝光、间距走样校准模板、只有定位偏差时才给出最短旋转格数。每处每轮至多占一个名额，重复录制的同一场次合并，余下另列。

轮转合成圆环读数时应保持任何偏移量的自相关值，独立改变定位标仍应改变旋转指令。固定亮度时结果为曝光复查且无有效周期。模拟样本含 6 个场地、5 个场次和 180 份读数。

## 阈值调参与盲验

巡演换到新剧场前，先在 `POST /api/threshold-studies` 封印：候选值 `candidates`、现用值 `active_threshold`（缺省取签发台账的最新值）和盲验剧场 `blind_venues` 一起写入并计算 `seal_sha256`，此刻不读取任何留出标签或得分。

- 调参与盲验按剧场隔开。同一剧场无论在哪个批次出现都算同一剧场：凡在任一封印中声明为 `tuning_venues`、或已被 `revealed` 公开过标签的剧场，都不能再当盲验剧场；封印退回 409 `venue_not_blind`。
- 封印时剔除已揭盲剧场。未被任何封印揭盲的剧场可被两组封印共用，先封的封印永远按它原来的名单计分。
- 剩余盲验剧场不足 2 处、或某处尚无观测时，封印进入 `awaiting_collection`。补采后用 `POST /api/threshold-studies/{id}/collect` 追加批次（可带新的 `blind_venues`）；凑齐后自动转为 `sealed`，不足则等待继续补采。凑齐后 `collect` 不再接受新批次，避免揭盲前改名单。
- `POST /api/threshold-studies/{id}/reveal` 一次性揭盲。`result.scores` 按剧场等权汇总各阈值的 `accuracy`（先算每处准确率再取平均，不与行数加权混淆），`result.labels` 这时才给出留出标签。
- 只有候选值在等权准确率上独占首位、且达到原 `holdout_period_accuracy` 门槛（≥ 0.80）时，才把该值写入 `threshold_ledger` 作为新现用值；并列首位、现用值领先或未过门槛都不签发，回应里 `decision.code` 说明原因。
- 重试不重复签发：重复 `reveal` 回读同一 `result`、`signed_threshold`，台账只留一条。`GET /api/threshold-studies/current` 返回现用值及其来源封印与 `seal_sha256`，`GET /api/threshold-studies/{id}` 回读所用剧场、阈值和得分。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `venue` | 类别字符串 |
| `cue` | 类别字符串 |
| `phase_index` | 0–11 |
| `expected_period` | 2–6 |
| `luma01` | 0–255 |
| `luma02` | 0–255 |
| `luma03` | 0–255 |
| `luma04` | 0–255 |
| `luma05` | 0–255 |
| `luma06` | 0–255 |
| `luma07` | 0–255 |
| `luma08` | 0–255 |
| `luma09` | 0–255 |
| `luma10` | 0–255 |
| `luma11` | 0–255 |
| `luma12` | 0–255 |

调优字段为 `min_repeat`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
