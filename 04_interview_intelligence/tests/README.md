# Tests

单元测试：`unit/`；真实接口/事件时序集成测试：`integration/`；独立语义评测：`evals/`。

优先按 PRD IT-01 至 IT-10 验收：N 读己之写与去重、执行回执真实性、关键更正即时失效、旧 Planner 结果拦截、后台故障非阻塞、工具权限撤回、来源防诱导、幂等恢复。

Mock 夹具必须明确标为 Mock，不能冒充真实语音或 UI 集成测试。

运行：`.venv/Scripts/python.exe -m pytest -q --tb=short`。本轮结果和逐项覆盖矩阵见 `../docs/VALIDATION.md`。

- `unit/context_evidence/`：合成 L0，验证事件去重、同步更正、来源/权限、预算、真实状态投影及策略候选拦截。
- `integration/test_platform02_read.py`：导入相邻 02 的实际 FastAPI/ORM/鉴权代码，使用临时 SQLite 和合成图片；调用相邻 01 的实际 Schema/上下文准备函数；模型为 mock。
- `integration/test_pending_p1.py`：IT-05、IT-10 显式 skip，并记录原因，不计为通过。

04 与 02 的 pytest 应分进程运行，防止导入缓存或会话级配置污染各自的临时数据库。集成夹具不读取 `.env`，也不使用 02 的运行数据目录；缺少相邻工程时跳过相应兼容测试，不能宣称真实集成已验证。
