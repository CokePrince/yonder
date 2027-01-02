# Contracts

## 2026-11-12 对话优先增量

`StrategyNoteCandidate`新增可选`research_focus/rationale/deprioritized_directions`，旧0.1 JSON继续可读。05→01策略视图改为导航，省略逐轮动作/缺口/评分；progress只留证据状态和锚点。实时证据最多6条，但进度仍从完整账本投影，未选入命题仍可查询。metadata增加省略命题与录音分片数，仍不交给01。L0和02工具接口不变。

2026-11-11：`models.py`新增严格`EvidenceUnitView/ProgressSnapshot`、可选策略与Curator字段；读取02事件0.5。旧候选兼容。模型视图增加短`progress`，不发完整进度/计数。提示词agent按实际Pydantic模型生成的Schema接入。

本工程维护实现类型与适配器；入口/Schema 权威索引为 [runtime.v0.1.json](../../shared/contracts/runtime.v0.1.json)。内部 envelope 仍为 0.1，02 原生工具事件为 0.3，组件事件扩展为 0.4，不改写历史事件。

建 Schema 前先审计 01/02/03 已实现字段；为 `LocalPolicyContext`、`StrategyNoteCandidate`、L1/L2、`DecisionRecord`、任务幂等键记录版本和兼容策略，禁止默默生成平行冲突的公共契约。

## 本轮局部契约（0.1）

`models.py` 使用 Pydantic v2 严格校验；可用各模型的 `model_json_schema()` 获取 JSON Schema。2026-11-06 已与 02 的 0.3 事件及 01 回执 enum 对齐并验证实际消费者。Schema/模型校验错误转为不含原文的 `ContextError`，不要将原始 Pydantic 异常或模型上下文写入普通日志。

| 边界 | 接口/字段 | 兼容处理 |
|---|---|---|
| 02 → 05 | `await Platform02Reader.buildLocalContext(session_id, through_event_seq, authorization, ...)` | 先复用 `api.auth` 鉴权，再用 `api.Session`/`api.Event` 直接查询已提交事件；不得在 02 `mutate` 锁内重入 |
| 02 L0 | `schema_version=0.1/0.2/0.3/0.4`、`sequence_no`、`event_type`、内联 `payload` | 保留实际字段名；`through_event_seq` 对应 `sequence_no`，不伪造 `payload_ref` |
| 05 → 01 | `ContextEnvelope.for_model()` | `current_input/recent_dialogue/recent_decisions/effective_evidence/context_warnings/strategy/domain_knowledge/interaction_policy`，经真实 01 Schema 和 `prepare_context` 验证 |
| 内部 envelope | `metadata.schema_version=0.1`、`session_id/through_event_seq/committed_head_seq/degraded/omitted_dialogue_events` | 只供程序，不传入 01，无双水位等待 |
| 02 → 05 只读工具 | `reader.fetch_evidence_detail(..., event_id=... 或 claim_id=...)` | 二选一；每次重读当前授权；需要 02 当前工具白名单；不存在 `REQUEST_CONTEXT` 路由 |
| 旧 02 → L1/L2 | `claim.proposed/claim.reviewed` | 只读兼容；保留源事件 locator、审阅与更正链；无 L3 自动升级 |
| 04 → 05 | `validate_strategy_candidate(candidate, snapshot, current_candidate=...)` | 局部候选 0.1：PRD 字段加 `session_id/schema_version`；检查快照范围、来源依赖和已发布候选顺序；05 在宿主库事务内发布 |
| 05 → 03 | 注入 `retrieval_client`，调用 `retrieve(query, purpose='local_context', model_id=None, limit=3)` | 当前原话检索；显式过滤来源/机型，`source_locator` 映射 `locator`，保留 KB 版本；失败省略知识 |

低层 `buildLocalContext(snapshot, N, ...)`、`fetch_evidence_detail(snapshot, ...)` 是可重放计算函数。生产接入应优先使用 reader 的鉴权入口，不能把客户端传入的任意事件数组当成已授权快照。`available_tools` 必须来自 02 当前执行器；工具在模型生成后是否仍允许执行，由 02 最终检查。

当前输入 N 在 `current_input` 出现一次，近期原始历史排除相同 `event_id`。决策和 claim 中的同 ID 仅为引用，不是重复的原始事件。重复 ID 内容相同则去重；同 ID 异文、同序号异事件、跨会话记录或不完整事件范围一律拒绝。N 不必是最新 head；派生数据只来自 N 以内，同时按最新 head 的更正/删除/授权过滤。

01 当前只接受有限的文本输入类型，尚无独立的多模态字段。因此已授权图像指代以白名单 JSON 文本保留 `asset_id` 和归一化坐标；不会发送图片字节、文件路径或未授权媒体描述。`max_context_chars` 是模型视图序列化后的字符上限，不是 token 计数。超预算先去掉派生内容，再删除完整旧轮次；本轮原文不能截断时返回安全错误。

## 回执扩展的真实边界

02 原生模式写入 0.3 `decision.requested/tool.receipt`：前者保留 `decision_id/trigger_event_ids/requested_tool_calls`，调用项包含 `tool_call_id/name` 及可选组件身份/版本；后者保留 `decision_id/tool_call_id/name/status`。05 校验回执对应真实请求，仅向模型投影身份/状态，不复制任意工具结果。只读完成为 `succeeded`，组件下发为 `dispatched`，二者不代表浏览器渲染。

旧 `card.shown` 投影为 `exposed`。C03 下发回执的 `result.card_id` 将已有卡片曝光并入同一 native decision，后续 `card.selected` 据此关联，避免重复决策。旧曝光后的明确用户选择可记 `submitted/skipped`，不补造 `rendered`；真实浏览器的 `component.action` ACK 单独投影。02 的 0.4 组件接口及合成输入 C03/C06 浏览器验收见其[验证记录](../../02_interview_platform/docs/VALIDATION.md)，不代表其他组件均已完成。

## 后台规划与派生状态

2026-11-07：同一 `TaskScheduler(..., curator=EvidenceCurator(...))` 已由 02 正常启动接线。纯函数 `buildLocalContext(..., curator_candidate=None)` 与 `fetch_evidence_detail(..., curator_candidate=None)` 保持旧调用兼容。候选投影保留 L1/L2、来源与 locator，不转换成 L0 `claim.proposed`。11-08 已补充历史及从 L0 审阅事件派生状态，具体见下方更新。来源更正/撤权即时过滤，历史 N 不读取基于 N 之后事件生成的候选，模型不等待整理完成。主题摘要/冲突仅保留在后台候选中，不作为 01 事实。

旧宿主任务表的 `task_type` 在初始化时幂等补列，旧行映射 `global_planner`，不删库、不丢任务/策略；回退使用未接入 Curator 的宿主仍可读取原有表。任务超时错误码为既有 `planner_timeout` 和新增 `evidence_curator_timeout`。

`GlobalPlanner.plan_with_metadata(snapshot)` 读取完整授权 L0 白名单投影，调用 03 `purpose=planner` 和注入的模型 transport，返回经过 Schema、来源及修订校验的候选与模型/用量/耗时。`TaskScheduler` 在每四个已完成受访者轮次、更正或 replan_hint 后去重调度；模型调用在锁和事务外，发布时重新鉴权和检查依赖。任务与策略使用宿主数据库；任务不保存 bearer 或模型凭据。下一轮 reader 读取仍有效的策略。

05 对已完成依赖过滤且无未明更正/降级的视图标记 `derived_context_status=validated`；未明更正或降级标记 `quarantined`。01 仍独立校验证据，缺源或无效证据使整轮派生信息隔离；旧调用方省略字段时仍按警告保守隔离。


### 可选知识提供者

2026-11-08 更新：发布历史由 05 保存，02 从历史与 L0 审阅/更正事件派生用户证据及报告；模型上下文与证据查询也读取历史。候选初始为 proposed，审阅不复制为 `claim.proposed`。升级前被覆盖的批次无法恢复。

宿主注入结构化 provider；describe 的五个字符串字段投影到可选 knowledge_profile。检索接口保留来源，04/05 共用实例；禁用/失败不阻断对话。策略依知识库 id/version 隔离。
