# 04 Global Planner（逻辑模块）

独立的全局规划语义函数：`plan(snapshot) -> StrategyNoteCandidate`。读完整 L0 事件时间线（含组件执行与指代），可参考有效证据，但不得依赖 Curator 先完成。

独立维护 Prompt 与离线评测；**不得**自建调度器、数据库、对 02 的工具执行路径或对 01 的逐句响应生成。StrategyNote 由 05 校验与持久化。

`GlobalPlanner.plan(snapshot)` 与 `plan_with_metadata(snapshot)` 调用注入的同步模型 transport；完整已授权 L0 按字段白名单投影，03 检索使用 `purpose=planner`。模型输出须为完整 JSON，经过候选 Schema、依赖和版本校验。`scripts/planner_real_smoke.py --real` 可重现一次合成输入的真实供应商烟测；真实调用不代表语义质量评测。
