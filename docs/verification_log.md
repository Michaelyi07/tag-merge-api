# verification_log — 真实运行记录

> 原始完整输出（未删节）见 `evidence/verification_raw_output.txt`；依赖版本见 `evidence/env_versions.txt`。所有验证在真实 PostgreSQL 16 上执行（每轮 drop/create 测试库 + 真实 Alembic 迁移 upgrade head，无 create_all、无 SQLite 兜底）。

## 一、环境与版本

| 项 | 值 |
|---|---|
| OS | Windows-10-10.0.19045-SP0 |
| Python | 3.13.14（独立 venv；代码兼容订单约定的 Python 3.11+） |
| PostgreSQL | 16（当次运行实例 127.0.0.1:5433；实例地址经 TEST_DATABASE_URL/DATABASE_URL 环境变量提供，任意 PG16 地址可复现） |
| fastapi | 0.168.0 |
| sqlalchemy | 2.0.59 |
| alembic | 1.20.1 |
| psycopg2 | 2.9.13 (dt dec pq3 ext lo64) |
| pytest | 9.2.0 |
| httpx | 0.29.0 |
| uvicorn | 0.56.0 |
| 运行日期 | 2026-12-12（交付当日实测） |

## 二、命令与实测输出

### 1. 测试套件（真实 PG16）

```text
$ <venv-python> -m pytest tests/ -v
tests/test_merge.py::test_merge_migrates_all_refs_dedup PASSED            [  7%]   ← AC1
tests/test_merge.py::test_alias_append_idempotent PASSED                  [ 15%]
tests/test_rollback.py::test_rollback_midway_failure PASSED               [ 23%]   ← AC2
tests/test_rollback.py::test_same_merge_retry_returns_409 PASSED          [ 30%]
tests/test_validation.py::test_cross_dictionary_400 PASSED                [ 38%]   ← AC3
tests/test_validation.py::test_unknown_ids_404 PASSED                     [ 46%]
tests/test_validation.py::test_self_merge_400 PASSED                      [ 53%]  (409)
tests/test_validation.py::test_merge_into_merged_target_409 PASSED        [ 61%]
tests/test_validation.py::test_merge_into_deprecated_target_400 PASSED    [ 69%]
tests/test_validation.py::test_review_requires_reviewer_role PASSED       [ 76%]
tests/test_validation.py::test_registry_extension_contract PASSED         [ 84%]
tests/test_validation.py::test_merge_sql_shape PASSED                     [ 92%]
tests/test_validation.py::test_openapi_documents_merge_endpoint PASSED    [100%]
======================= 13 passed, 1 warning in 13.56s ========================
```

### 2. 实机冒烟（uvicorn 真实启动 + SQL 复核 + 重试 409）

以下摘录为交付当日一次运行；uuid 前缀每次运行不同，409 detail 的 merged_into_id 全量值见 evidence 原始输出。

```text
$ <venv-python> tools/smoke_check.py
POST /api/taxonomy/tags/<uuid>/merge -> 200
  references: {'enterprise': {'migrated': 0, 'deduplicated': 1}, 'sd_entry': {'migrated': 0, 'deduplicated': 1},
               'capability_card': {'migrated': 1, 'deduplicated': 0}, 'event': {'migrated': 1, 'deduplicated': 0}}
  aliases_updated=True
  psql check: references left on source = 0
  psql check: duplicate (object, tag) pairs = 0
POST same merge again -> 409 {'detail': 'source tag already merged (merged_into_id=<uuid>)'}
SMOKE PASS
```

## 三、验收标准 → 证据对照

| 验收标准 | 测试 | 关键断言 |
|---|---|---|
| 1. 合并后全部引用指向目标且无重复引用 | test_merge_migrates_all_refs_dedup | 4 类注册引用表全迁移；含已指向 target 的重复对 → 计数 deduplicated 并删除；合并后全表断言引用 100% 指向 target、(object,tag) 对零重复；SMOKE 亦以 SQL 复核 source 引用=0、重复对=0 |
| 2. 迁移中途失败整体回滚、源状态不变 | test_rollback_midway_failure | BEFORE UPDATE 触发器在第二张注册表注入失败 → 500；断言全部引用仍指向源、source status/merged_into_id/别名不变、事件行=0；随后幂等重试成功（引用全部迁移+事件落库） |
| 3. 跨字典合并返回 400 | test_cross_dictionary_400 | 400 + "cross-dictionary" 显式错误体；源状态不变 |

## 四、口径说明

- 幂等语义：别名已存在 → aliases_updated=false 跳过（test_alias_append_idempotent）；已 merged 的源不可再作为合并目标/再次合并 → 409（test_same_merge_retry_returns_409 / test_merge_into_merged_target_409）。
- 去重契约由数据库强制：每张引用表 (object_id, tag_id) 活性部分唯一索引；服务先 DELETE 后 UPDATE，漏删必违反唯一索引并整体回滚（test_merge_sql_shape 锁定 SQL 形状）。
- 事件为 outbox 落库语义（同事务）；dispatch 为独立关注点（README 集成点 3）。
- 注册表扩展：register_reference 运行时 API，同 key 幂等替换（test_registry_extension_contract），后续工单免核心改动接入。
