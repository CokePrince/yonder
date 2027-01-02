# 05 Context & Evidence（逻辑模块）

负责同步 `buildLocalContext`、L1/L2 派生证据、DecisionRecord 投影、关键更正/失效、StrategyNote 的版本化与发布、按需 Curator。

不要从本模块覆写 02 的 L0；不要把任何异步 LLM 整理放入实时装配的必须等待路径。

2026-11-05 已交付同步内核：`context_builder/`、`decision_projection/`、`ledger/`、`invalidation/`，以及 `strategy.py` 候选校验、`evidence_query.py` 只读明细。`ledger/` 当前从旧 02 的 claim 事件重放，未建立独立派生存储。安全回退只用已授权原始历史，不复用旧 claim/strategy。Curator 与持久化发布尚未实现。

2026-11-06支持02原生事件0.3和真实tool_call_id关联，平台曝光记为exposed、组件下发记为dispatched；经03客户端装配带来源/版本的少量知识。当前全套40 passed、2 skipped、1 warning，包含实际03→05→01兼容验证；完整浏览器ACK和真实供应商仍待验收。
