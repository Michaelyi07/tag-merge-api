# Tag Merge API — 接口文档

## POST /api/taxonomy/tags/{id}/merge

请求体：`{ "into_id": "<目标标签 UUID>" }`（IAM stub 头：`X-User-Id` + `X-User-Role: knowledge_admin`）。

### 成功 200

```json
{
  "ok": true,
  "result": {
    "source_id": "<源标签 id>",
    "target_id": "<目标标签 id>",
    "aliases_updated": true,
    "references": {
      "enterprise":       {"migrated": 2, "deduplicated": 1},
      "sd_entry":         {"migrated": 1, "deduplicated": 0},
      "capability_card":  {"migrated": 3, "deduplicated": 0},
      "event":            {"migrated": 0, "deduplicated": 0}
    }
  }
}
```

`references` 键 = 引用登记表注册的对象类型 key；`migrated`=迁移行数，`deduplicated`=因对象已指向目标而被删除的重复行数。`aliases_updated=false` 表示源名称已在目标 aliases 中（幂等跳过）。

### 错误

| 状态 | 条件 | detail 示例 |
|---|---|---|
| 400 | 跨字典合并 | cross-dictionary merge is not allowed (source dict_id=…, target dict_id=…) |
| 400 | 目标已废弃 | target tag is deprecated and cannot receive a merge |
| 404 | 源/目标不存在 | source tag not found / target tag not found |
| 409 | 自合并 | cannot merge a tag into itself |
| 409 | 源已 merged | source tag already merged (merged_into_id=…) |
| 409 | 目标已 merged | target tag already merged (merged_into_id=…) |
| 403 | IAM stub：缺身份/角色不符 | reviewer identity required (IAM stub) |
| 500 | 迁移中途数据库失败（整体已回滚） | merge failed mid-migration and was rolled back |

## 事务与回滚语义

状态翻转（merged + merged_into_id）、别名追加、全部注册表的引用迁移与去重、event_outbox 事件写入——全部在**单个数据库事务**内执行。任一步失败（含注入故障/约束冲突）→ 整体 ROLLBACK：引用保持指向源、源状态/别名不变、无事件落库。失败后移除故障源重试同一合并即可成功（幂等重试）。

## 事件

`taxonomy.tag_merged`（event_outbox，dispatch 为独立关注点）payload：

```json
{
  "event": "taxonomy.tag_merged",
  "source_id": "…", "target_id": "…",
  "aliases_updated": true,
  "references": { "<object type key>": {"migrated": 0, "deduplicated": 0} }
}
```

## 引用登记表扩展契约

```python
from tag_merge.registry import ReferenceTable, register_reference

register_reference(ReferenceTable(
    key="enterprise",           # 对象类型 key（事件 payload 与计数用）
    table="crm_enterprise_tag_ref",   # 引用表名
    object_column="object_id",  # 业务对象 id 列
    tag_column="tag_id",        # 标签 id 列（默认）
))
```

约束：引用表需含 `deleted_at`（软删）并在 (object_id, tag_id) 上建活性部分唯一索引（本仓 stub 表即此形状）。注册时机=进程启动（服务端内存态）；同 key 重复注册幂等替换。
