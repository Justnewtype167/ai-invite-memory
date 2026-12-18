# 验收 M47 · 2026-12-18（脚手架过滤 + 用词规律 + 当前状态 + 夜间整理器）

## 结论

四件事全部落地：App 注入的脚手架不再进记忆（0.52 侧车 + edge 双重过滤）；闭集用词规律与“当前状态”两个派生块上线；夜间整理器每天 04:40 产出待审提案/观察，**不写证据、不改 kid、不自动批准**。577 条测试全绿，PyPI 0.52.0/0.52.1，侧车 0.52.1。

## 1. 脚手架清理（App 侧问题，服务端立即生效）

- 新增 `aiinvite/scaffold.py`：识别打卡指令、`（内部指令…）`、`当前时段…`、`AI 看到：`、`本轮第…`、`Closure: () => …` 等 22 种前缀/标记；**写路径 / 用户卡 / 情节 / 召回上下文 / 对话回忆共用一份**。
- `MemoryService.turn`：脚手架不追加事件（返回 `skipped: true`，prompt 照常给模型）。
- `deepseek-proxy`：同样判断并跳过调用侧车（旧版 App 无需发版即受益）。
- 实测：用 smoke 账号经 edge 发「用户刚完成打卡：…」→ HTTP 200、日志 `[memory] skipped scaffold`、该库事件 **55 → 55 不变**。
- App 源码核查：当前 `aiyao_app` 的 `_nowText()` 已是正确调用；`Closure` 泄漏来自更早构建。App 侧仍把 cheer/greeting/视觉描述等上下文当 user 消息发送——服务端已兜底；建议后续发版时改为不落 chat_messages 或不作为“用户说”发送。

## 2. 用词规律（主题→情绪）

- 词表扩充到 10 情绪 + 9 类别（新增“学习”）。
- `derive_associations`：统计“说到某话题时常带某情绪”，门槛：≥3 条**不同原话**、占该话题发言一半以上、重复原文只算一次。
- 真实数据实测：xingci 1134 条 / youya 299 / journal 43 / yuanqi 144，合格关联 **0**——情绪词在这批真实对话里很稀（xingci 约 2%）。**代码与测试上线，生产当前不注入**（不制造噪声）。
- 唯一有信号的 journal 是日记文本（开心 15 / 疲惫 2 / 家人 21），但同一句被重复 15 次，按“去重后只算一次”未达门槛。

## 3. 当前状态（可解释、可关闭）

- `derive_state`：以最新证据时间为锚点，最近 7 天 vs 前 7 天的句数、深夜（22–04 点）占比、情绪词/话题词，输出 1–3 条回应建议。
- 实测：
  - youya：`最近 7 天 1 句（前 7 天 43 句），深夜 100%` → “来得少了：别问为什么、别施压”。
  - journal：`开心 15、疲惫 2；家人 21` → “整体是轻松的，偶尔有点累：别把疲惫当大事”。
  - xingci：无显著信号 → 不注入。
- 关闭开关：最近 30 天内任何一句“别分析我情绪/别猜我心情/别读心”即整块停用（测试覆盖）；块内自带“这是字面统计不是读心”。
- 线上验证（youya 副本 key，写完即删）：`记得那天喝茶的事吗` → prompt 同时含 `## moments you lived through` 与 `## how things are with them right now`；`## what I have noticed` 不出现（无合格关联）。

## 4. 夜间整理器（dream）

- `aiinvite/dream/`（包）+ 入口 `python -m aiinvite.dream --root /data/users`；cron `40 4 * * *`。
- 只写 `<store>/.dreams/proposals.json`：
  - `trait` 提案（status=pending）：最近 14 天 ≥3 段低落情节 → 提议特质「温柔」（须人工批准，批准方式沿用既有 directive(target=提案)）；
  - `pattern` 提案（pending）：达到门槛的话题→情绪规律；
  - `observation`（status=info）：7/14 天句数、深夜占比、情绪词、话题。
- 实测 11 个库：事件数全部 `N -> N` 不变；youya 写下 observation；xingci/youya/yuanqi 的 view kid == 重编 kid（True/True/True）。
- 当前 pending=0（没有够格的提案）——这是数据不够，不是没跑；测试用构造数据验证了 trait 与 pattern 提案会生成且幂等。

## 5. 验证与发布

| 项 | 结果 |
|---|---|
| 测试 | **577** 全绿（新增 9 条：脚手架/规律/状态/整理器） |
| 版本 | 0.52.0 → 0.52.1（状态建议与 observation 修正）；PyPI 均已发布 |
| 部署 | 先 build 再换容器；`running restarts=0`、`Version: 0.52.1` |
| edge | 重启后 `healthy`；脚手架跳过实测 200 + 事件不变 |
| 守卫 | `smoke-ok(55->56)`，OK |
| 不变量 | xingci 1134 / youya 299 / yuanqi 144：kid 一致；整理器执行前后证据数不变 |

## 6. 边界与未做

1. 状态块基于**字面统计**，不是情绪识别；词不出现就没有信号（xingci 因此不注入）。
2. 关联块当前在生产**不触发**（数据不足）；提高触发率需要用户自述情绪或更丰富词表，不是放宽门槛。
3. 整理器的 `trait` 提案目前没有“批准界面”，批准需在证据里写一条 directive(target=提案 id, text 相同)。
4. 整理器只由 cron 触发，无手动回放接口（可直接 docker exec 运行，幂等）。
5. App 侧仍会把脚手架作为 user 消息发送（服务端已拦截）；彻底清理需下次发版。
