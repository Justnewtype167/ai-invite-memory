# CHANGELOG

## v0.52.1 · 2026-12-18

- 状态块建议更准：轻松词多于低落词时判为「整体轻松、偶尔累」，不误报“先接住情绪”（journal 实测 开心 15 / 疲惫 2）
- 整理器新增 `observation` 条目（status=info）：把最近 7/14 天的句数、深夜比例、情绪词、话题写成一条观察，即使没有够格的提案也留下可读的“它今晚想到了什么”

## v0.52-m47 · 2026-12-18
**把 App 脚手架挡在记忆之外，并上线“用词规律 + 当前状态”两个派生块；夜里加了一个只出提案、不改证据的整理器。**

- 新增 `aiinvite/scaffold.py`：App 以“用户消息”注入的打卡指令、页面上下文、`Closure: () => …` 泄漏等统一识别（写路径 / 用户卡 / 情节 / 召回上下文 / 对话回忆共用一份）
- `MemoryService.turn`：脚手架不再写入证据（返回 `skipped: true`，prompt 照常给模型）；`deepseek-proxy` 同样跳过，旧版 App 立即受益
- `aiinvite/recall/affect.py` + 扩词表（10 情绪 + 9 类别）：`derive_associations` 统计“说到某话题时常带某情绪”（要求 ≥3 条不同原话、占该话题一半以上、重复原文只算一次）；`derive_state` 用最近 7/14 天的用词、句数、深夜比例给出回应建议，可用“别分析我”关闭
- 两个新提示块：`## how things are with them right now`、`## what I have noticed about them`（都是派生层，不写证据、不改 kid）
- 新增 `aiinvite/dream.py`：`python -m aiinvite.dream --root /data/users` 夜间整理，只写 `<store>/.dreams/proposals.json`（待审提案），绝不追加证据、绝不自动批准
- 新增 `tests/test_scaffold_affect.py`（9 条）
- 测试 568 → **577**

## v0.51-m46 · 2026-12-17
**情节记忆（episodes）。** 把一段连续对话（间隔 ≤6 小时）聚成一个“你们一起经历过的事”，带日期、标题、能对上的情绪/主题标签和证据区间。只有在用户的话指向某段情节时才注入提示词——时间词（“那晚/记得/上次/之前…”）或与情节共享词；普通对话不付这个成本。

- 新增 `aiinvite/recall/episodes.py`：`derive_episodes` / `select_episodes` / `render_episodes` / `is_synthetic` / `label_text`
- 新增 `aiinvite/recall/data/affect.json`：闭集词表（10 情绪 + 8 类别），按字面命中，**不猜**；词不在原文里就不会有标签
- 情节是派生层：只读证据，不写 store / chain / kid，删了缓存下次重算
- 制造噪声的两类“用户”文本（打卡指令、`Closure: () => …` 泄漏）不参与标题与标签，但留在证据区间里
- 注入块 `## moments you lived through`，位置：pins 之后、recalled memory 之前，计入预算
- 新增 `tests/test_episodes.py`（10 条）
- 测试 558 → **568**
- 未做（实测后决定不做）：跨情节“主题→情绪”关联注入。真实数据里词面标签太稀（xingci 544 条用户发言只有 40 条命中情绪词，youya 12/143），共现对只有 `日常→平静` 一类，注入等于噪声；等词表或数据够了再做。

## v0.50-m45 · 2026-12-07
- `aiinvite/serve/__init__.py`：`RateLimiter`——每个 bucket（路由:key）60 秒滑动窗口，默认 **90 次/分钟**，超限 HTTP **429** + `retry_after=60`
- 环境变量 `AIINVITE_RATE_PER_MIN` 可调，`0` 关闭（测试与离线用）
- 新增 `tests/test_rate_limit.py`（3 条）：窗口填满与回填、bucket 相互独立、0 关闭
- 测试 555 → **558**
- 边界：这是进程内限速，不做跨进程协调；多实例部署时每个实例各算一份。

## v0.49-m44 · 2026-12-07
**用户卡把「别的」「你了」切成了卡片条目。** 线上 `youya` 用户的卡里出现 `忌称：得出口`（来自「别的什么你叫得出口」）和 `不喜欢：你了`（来自「不然我不喜欢你了」）。前者是因为「别的」里的「别」被当成否定词，后者是偏好捕获没有去句尾。

- `aiinvite/persona/user_card.py`：`_has_negation` —— 只有不构成「别的/别人/别处/别样/特别/分别/区别/差别/告别/类别/级别」的「别」才算否定
- `aiinvite/persona/user_card.py`：`_clean_pref` —— 偏好候选去掉句尾（了/的/吧/啊/呢/吗/呀/哦），去掉后只剩「你/我/他/她/它/您」的丢弃
- 新增 `tests/test_card_noise.py`（3 条）：别的不是否定 / 不喜欢你了不落卡 / 真实偏好（朗香教堂、猫）保留
- 测试 552 → **555**
- 边界：这是**噪声过滤**，不是语义理解。「你叫得出口」这种反问仍靠句式规则挡住；卡片依然是从证据派生的，不能手改。

## v0.48-m43 · 2026-11-28
**同一条消息被记了很多遍。** 线上 `cca1f42a…-default` 里只有 5 段不同文本，其中一段「时间：晚上11点 / 地点：家里 / 关键事件：今天银行蹲了一天…」被记了 **15 次**——客户端每次保存都重新提交整段，而每一份都成了新的 user 事件。后果不是存储，是召回：同一段记忆反复占上下文，挤掉别的。

- `aiinvite/serve/__init__.py`：`MemoryService.turn` 增加写入去重
  - 只与**最后一条** user turn 比较（重试的形态是「同一句马上又来」，不是「说过别的话之后又说回来」）
  - 文本完全相同且间隔 ≤ `DEDUPE_WINDOW_SEC = 600` 秒 → 不追加事件，仍返回同样的 prompt，`duplicate: true`、`event_id` 指向已有的那条
  - 短于 `DEDUPE_MIN_CHARS = 8` 的行永不去重（「嗯」说两次是对话，不是重试）
- 新增 `tests/test_serve.py::TestServeDedupe`（4 条）：同句只记一次 / 短句照记 / 超窗口算新记忆 / 只比最后一条
- 测试 548 → **552**
- 语义边界写清楚：这是**提交去重**，不是内容去重。同一句话隔十分钟再说，仍然记两次——那可能是真的又提了一次。

## v0.47-m42 · 2026-11-25
**身份会随时钟漂移。** 线上同一个库，两个时间点读出的 `kid` 不一样，而且事件一条没变。真因：`HostSession` 把 policy 时钟钉在**进程启动时间**（`self.now = now or utc_now()`），而 `kid` 里含 `self.md` 的 `known_days`（= 时钟日期 − 第一条证据日期）。后果有三：跨午夜 kid 会变、重启换个日期 kid 会变、同一份证据在「热快照」和「全量重编」两条路径上可能给出不同身份。在服务器上实测同一条 552 条证据：`no_now` → `known_days: 7`、`policy=11-19`（当年进程启动时刻）→ `known_days: 2`、`policy=12-31` → `known_days: 44`，三个 kid 全都不同。

- `aiinvite/host/__init__.py`：默认不再注入墙钟 —— `self.now = now`（原来是 `now or utc_now()`），`Policy(now=None)` 于是回落到**最新一条证据的时间**；`StreamSession` 处显式 `now=self.now or utc_now()`，流式仍有时钟。
  - 语义变化：`known_days` 现在是「记忆跨度」（首条证据→最新证据），不再是「从进程启动到今天」。
  - 调用方若**故意**钉时钟（测试、回放），行为不变，仍得到自己的 kid。
- `aiinvite/persona/user_card.py`：新增 `_is_addressable` —— 称呼/忌称必须是 1–4 字且不以 了/的/吧/啊/呢/吗/嘛/呀 开头。修的是线上真实误解：「那以后就这样叫了啊不许反悔」被 `叫(我)?` 抓到 `了啊不许反悔` 并写进 `忌称`（6 字、以「了」开头）。