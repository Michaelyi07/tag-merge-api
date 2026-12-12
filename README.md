# Taxonomy Tag Merge API — 标签合并：引用迁移与别名保留

Repository: https://github.com/Michaelyi07/tag-merge-api（公开仓库，匿名可取回；commit hash 见交付正文）。

会员空间平台（虚构项目背景）标签合并：单端点 `POST /api/taxonomy/tags/{id}/merge {into_id}`——源标签转 merged 并记录 merged_into_id、源名称并入目标 aliases、经引用登记表（registry）把全部业务对象引用同事务迁移到目标并去重、发布 taxonomy.tag_merged 事件；仅同字典可合并。

> 全部测试数据虚构，无真实个人/企业信息；交付内容不含客户名。
> GitHub 仓库地址中的账户名为发布账号标识（平台交付标准要求公开仓库+正文写明地址），非交付内容人名。

## 技术栈

Python 3.13 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（真库测试）。配置只从环境变量读取（`DATABASE_URL`）；无境外 SDK；密钥零硬编码。

## 端点

```
POST /api/taxonomy/tags/{id}/merge {into_id}
```

- 200 `{ok, result: {source_id, target_id, aliases_updated, references: {类型: {migrated, deduplicated}}}}`
- 400 跨字典合并 / 目标已废弃；404 未知 id；409 自合并、源已 merged、目标已 merged
- IAM stub：`X-User-Id` + `X-User-Role=knowledge_admin`（`REVIEWER_ROLE` 可覆盖），否则 403

## 合并语义（订单范围逐句实现）

1. 引用迁移：迁移前先遍历引用登记表（registry），对每张注册表两步走——①DELETE「对象已指向 target 的 source 引用行」（重复引用去重，计数 deduplicated）②UPDATE 其余 source 引用行到 target（计数 migrated）。每张引用表上的活性部分唯一索引 (object_id, tag_id) 由数据库强制去重契约——漏删必炸、必回滚。
2. 别名保留：源标签 name 追加进目标 aliases；已存在则幂等跳过（README 披露）。
3. 生命周期：source.status='merged'（与词库中心工单状态词表逐字同词）+ merged_into_id 记录。
4. 事件：taxonomy.tag_merged 写入 event_outbox（与合并同事务；dispatch 为独立关注点=文档化集成点）；payload 含 source_id/target_id/逐对象类型迁移计数/aliases_updated。
5. 事务边界：状态翻转、别名、引用迁移、去重、事件全部在一个数据库事务内；任何一步失败整体回滚，源标签状态保持原样。

## 引用登记表（扩展契约）

```python
from tag_merge.registry import ReferenceTable, register_reference
register_reference(ReferenceTable(key="enterprise",   table="crm_enterprise_tag_ref", object_column="object_id"))
```

- 后续工单（S2-CRM、活动等）以一行注册接入，核心代码零改动；同 key 重复注册幂等替换。
- 本仓随附 4 张 stub 引用表（crm_enterprise/sd_entry/capability_card/event_tag_ref）供隔离测试；真实表归 S2-CRM 与兄弟工单所有（README 集成点 1）。
- 去重 DELETE→UPDATE 两步 SQL 由 `migrate_sql(rt, source_id, target_id)` 生成，测试锁定 SQL 形状。

## 集成点（依赖说明，订单允许 stub 先行）

1. **词库中心 schema**：taxonomy_dict/taxonomy_tag 列形状与兄弟工单逐字一致；真实 schema 归词库中心工单所有，本仓迁移用于隔离测试，核心团队对接时以词库中心迁移为准。
2. **S2-CRM 引用表**：4 张 stub 引用表代表真实业务对象引用表；registry 注册即接入。
3. **事件分发**：event_outbox 落库即发布语义；真实 dispatcher（Redis 推送等）为独立关注点。
4. **IAM**：require_reviewer stub，与复核队列工单（兄弟单）同款。

## 构建与验证

```bash
python -m venv <venv> && <venv>/python -m pip install -r requirements.txt
# 测试：真实 PostgreSQL 16（TEST_DATABASE_URL 可覆盖；每轮 drop/create+真 Alembic 迁移）
<venv>/python -m pytest tests/ -v
# 实机冒烟：uvicorn 真实启动 → 合并（逐类计数）→ psql 复核（source 引用=0、重复对=0）→ 重跑同合并=409
<venv>/python tools/smoke_check.py
```

原始输出见 `docs/verification_log.md` 与 `evidence/verification_raw_output.txt`（13 passed + SMOKE PASS，环境与版本见 `evidence/env_versions.txt`）。

## 目录结构

```
src/tag_merge/      models.py / registry.py(引用登记表) / service.py(合并服务) / api.py / db.py
migrations/         Alembic 迁移（0001: dict/tag/4 引用表/event_outbox）
tests/              conftest(真库+真迁移) + test_merge / test_rollback / test_validation
tools/smoke_check.py  uvicorn 实机冒烟脚本
docs/               api.md / verification_log.md
evidence/           真实运行原始输出 + 依赖版本
```
