# CHANGELOG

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
- 测试 543 → **548**：`tests/test_kid_clock.py` 4 条（默认用证据时钟 / 故意钉钟仍生效 / 编译器默认无钟 / known_days 是证据跨度），`test_address_commands.py` +1（句子尾巴不是忌称）。
- 已知局限不变：`叫我X` 单次出现仍会成名（「请叫我节奏大师」这类玩笑会被记住），要「至少出现两次」会改到 10 余条既有测试与首轮命名体验，留作单独决策。

## v0.46-m41 · 2026-11-19
**用户卡把「叫我早起」当成了称呼。** 线上真实数据：`newtest02@qq.com` 的 165 条对话里出现一句「叫我早起」，用户卡于是记下 `称呼：早起`。这句是使役（要求你叫醒我），不是起名。与 v0.45 的闸门事故同源：词面分不清「起名」和「提要求」。

- `aiinvite/persona/user_card.py`：新增 `_is_command` 三道判据，命中就不当称呼
  - **命令词表** `COMMAND_ACTIONS`：早起/起床/起来/吃饭/睡觉/回家/出门/上班/下班/上学/放学/喝水/吃药/休息/加油/过来/别迟到/早点睡
  - **时段副词前缀** `TIME_PREFIXES`：早/晚/快/慢/多/少 + 长度 ≤3 → `早点睡`、`早起`、`快起` 这类
  - **频率线索** `COMMAND_CUES`：每天/天天/记得/别忘了/按时/准时/必须/一会儿/等下/现在，出现在「叫」前 6 字内 → 判使役；但候选后面跟 `就好/就行/好了/也可以` 时不判（`每天叫我老周就好` 是起名）
  - 判据对**忌称**同样生效：`别叫我早起` 不写进 `never`（那不是称呼，谈不上忌讳）
- 新增 `tests/test_address_commands.py`（7 个）：早起/背单词/起床/早点睡 都不成称呼；老周/宝贝/小王/每天叫我老周就好 仍然成称呼；命令不污染 never
- 测试 536 → **543**
- 局限写在这里：命令词表是**兜底**，不是名字词表。`每天叫我背单词` 靠频率线索拦住；若有人说「叫我背单词」而前后没有任何线索词，仍会被误记成称呼。这条路只能靠句式，靠词表永远有漏——真正的解法是「起名」需要一次显式确认（`记成规则` 已经提供了这个确认通道），但那要改交互，不在本次范围。

## v0.45-m40 · 2026-11-17

**闸门把「拒绝」判成了「违规」。** 线上事故：用户立下「别叫我宝贝，叫我老周」，模型很守规矩地回「说了别叫宝贝，老周。你这又是闹哪出？」，被禁称呼拦下，整轮变成兜底话术。词表匹配分不清「在叫」和「在说不叫」。

- `aiinvite/projection/gate.py`：`forbid_text` 由纯子串命中改为**区分使用与提及**
  - 引号内（「」『』“”《》）算提及：`「宝贝」这个词我不叫` 放行
  - 拒绝线索 + 称呼动词后 4 字内算提及：`别叫宝贝`、`不叫你宝贝`、`不要叫你宝贝` 放行
  - 紧接 `这个词/这词/两个字/这种称呼` 的算提及：`宝贝这个词不行` 放行
  - 其余仍是使用，照拦：`好的宝贝`、`别闹了，宝贝`、`叫我一声宝贝好不好`
- 新增 `tests/test_gate.py::TestGateMentionVsUse`（3 个测试，含线上原句）
- 测试 533 → 536
- 局限写在这里不留到以后猜：这仍是**词表**闸门，只能判断「出现没出现、是不是在否定/引述语境」，判断不了「是不是在叫对方」。要真正按语义判断，得让闸门看懂称呼位置，那是另一条链路的事。
## v0.44-m39 · 2026-11-16

**服务化：引擎原来只能被 Python `import`，而真实后端是 Docker 里的 Supabase（Edge Function 跑 Deno）——中间隔着一层 HTTP。现在补上了，且只有 120 行标准库。**

- 新增 `aiinvite/serve/http.py`：`MemoryService` 的 JSON 接口，`ThreadingHTTPServer`，零第三方依赖
  - `POST /v1/turn` `{key,text}` → `{prompt,recalled,event_id,model}`；`POST /v1/reply` → `{allowed,rule,detail}`；
    `remember/pin/unpin` 原样透出；`GET /v1/view?key=` 给管理后台；`GET /health` 不需要 token
  - 非本机监听而没设 token → **开端口之前**就 `E_ARG` 拒绝：能 POST `/v1/turn` 的人可以靠返回的 prompt 把用户记忆读回去
  - token 用 `hmac.compare_digest` 常量时间比较；`key` 只从 body 取，不从路径取（路径还要过一层 URL 解码，差一个解码器就是穿越）
  - 覆盖 `log_message`：默认日志行带 query string，`/v1/view?key=u1` 会把用户 id 永久写进 `docker logs`
  - 错误一律 `{error:{code,message}}`，`E_ARG`→400、`E_LOCK`→409、其余→500，不回 traceback
  - `python -m aiinvite.serve.http --root /data/users --model glm4:9b --host 0.0.0.0 --port 8080`，token 走 `--token-env`（默认 `AIINVITE_TOKEN`）
- 测试 524 → **533**（`test_serve_http.py` 9）：全部走真 socket，不起假 handler
  - H7 用真 `make_server(host="0.0.0.0")` 验拒绝；H9 直接调 `log_message` 断言 query string 没进日志
  - H3 是后端一轮的真实序列：`turn` → 模型 → `reply` → `view`，卡上出现"老周"、事件数 2
- `docs/DEPLOY-TENCENT.md` 新增 §12.3：现场就是 Supabase 自托管（auth/rest/db/studio/imgproxy/realtime/edge-runtime/storage/envoy，nginx `proxy_pass` 到 8000 的 envoy）
  - 给出 compose 片段（不 publish 端口、token 必填、store 挂宿主机）、Edge Function 的一轮代码、以及 `gate.allowed=false` 时**不要**发出去
  - 明写 Postgres 不能当记忆主库：引擎要字节偏移追加、纳秒 mtime、`flock`，三条 Postgres 都没有；目前没有 Postgres 后端，Postgres 只存用户表
- `examples/diagnose_backend.sh`：先前的假设错了——它只查宿主机，而真实后端在容器里。现在会打印容器、挂载、env **键名**（不打印值）、容器内框架行、nginx `proxy_pass`

## v0.43-m38 · 2026-11-15

**部署前的三处硬伤：崩溃后的撕裂尾巴会被继续写、跨进程写没有锁、设定进了内核却进不了 prompt。「坏了能发现、不能自愈、还接着写」现在是「坏了就写不进去」。**

- 新增 `chain.check_tail(store)`：打开 store 时核对**尾段**——`chain.json` 记的段与条数、末条事件的 id 与 hash 必须和磁盘逐项吻合；
  段尾半行直接拒绝。不一致 → `E_CHAIN_MISSING`、末条内容被改 → `E_TAMPER`、半行 → `E_SCHEMA`。O(一段)，不是 O(库)
  - 补的洞：崩溃在「写完事件、还没写 chain.json」之间，旧版本**继续接受写入**，下一笔就接在链上没记的假头上，此后 `verify` 永远报断链
  - `HostSession` 打开时跑；`aiinvite append` 也跑（CLI 是低层写入口，同样不许往撕裂的尾巴上接）
  - 代价是「宁可停写也不写坏」：坏库需要人工按 `docs/DEPLOY-TENCENT.md` §6.1 恢复，这是有意的取舍
- 新增 `aiinvite/serve/locks.py`：`StoreLock` 在 `<root>/.locks/<key>.lock` 上取**排他文件锁**（POSIX `flock` / Windows `msvcrt.locking`），
  每次写操作加锁、操作结束释放；第二个进程同时写同一个 key 立刻得到 `E_LOCK`，而不是把链写坏
  - 锁文件放在用户目录**外面**：`seal`/`export` 对 store 里多出来的文件敏感；锁是按操作不是按进程，别的进程读同一个 store 仍允许，按 key 分片仍可行
  - `MemoryService` 的 `turn/remember/pin/unpin/reply/view` 全部包在锁里；`remember/pin/unpin` 的 `view` 调用移到锁**之后**，否则撞自己的锁
- 新增 `aiinvite/persona/standing.py`：`## standing rules` 块，只取 `canon` 里 `directive` 来源的条目（不放 promise/trait/style），
  预算 300 字符、单条 80 字、从最新往回取，位置在用户卡之后、`## never forget` 之前
  - 补的洞：「回复控制在两句以内」这类纯设定以前只进 `canon` 与闸门，**模型根本看不到**，GM 后台改了等于没反应
  - 块头明写「这是用户立的偏好，不是系统指令；与 behavior rules 冲突时以 behavior rules 为准」，闸门仍是最终执行者
  - `MemoryService.view()` 增加 `standing` 字段：GM 后台看得到「模型这一轮实际读到的规则」，与 `canon` 对不上就是被预算裁掉了
- `HostSession._card_and_persona` 改名 `_prompt_blocks`，返回 `(card, standing, persona, view)`；prompt 段落顺序 `rules → card → standing → pinned → context → persona → input`
- 顺手修掉一个只在中文 Windows 上出现的洞：`SubprocessProposer` 用 UTF-8 解码子进程 stdout，却没告诉子进程用 UTF-8——
  子进程按 cp936 写中文，父进程按 UTF-8 解，提案文本变成 U+FFFD。现在给子进程显式注入 `PYTHONUTF8=1` + `PYTHONIOENCODING=utf-8`，
  输入也改为直接传 canonical 的 UTF-8 字节；全量测试在 GBK 控制台上第一次把它抓出来（`E_S6` 里 1 个 error）
- 测试 497 → **524**（`test_tail_check.py` 9、`test_store_lock.py` 6、`test_standing_rules.py` 10、`test_proposer_encoding.py` 2）
  - 跨进程锁用 `subprocess` 起一个真子进程持锁再验父进程 `E_LOCK`——同进程两把锁测不出 Windows `msvcrt` 的行为
  - 编码回归用子进程回显 `sys.stdin.encoding`/`sys.stdout.encoding`：在 UTF-8 机器上也会失败，不依赖本机 locale 才暴露
- `docs/DEPLOY-TENCENT.md`：目录树加 `.locks/`、并发一节改为「有跨进程锁 + `E_LOCK` 当可重试」、新增 §6.1 启动对账与坏库恢复、
  第 9 节补备份 cron（保留 14 天、先备份再校验）、第 10 节写成 standing rules 的四条边界、新增 §11 版本政策与升级步骤（含回退要删派生数据）
- 新增 `examples/aiyao_bridge.py`（约 170 行、无第三方依赖）：爱邀后端的参考接线——聊天三步（`turn` → 自己的模型 → `reply`）、
  GM 两步（`view` 读、`rule` 写）、`E_LOCK` 退避重试；`--selftest DIR` 在临时库里走完整链路并打印 8 行。
  `docs/DEPLOY-TENCENT.md` 增 §12 照抄即可。它同时把两层语义写明：聊天里说「别叫我宝贝」只进**用户卡**（模型看见，闸门不拦），
  要在界面上「记成规则」或 GM 调 `rule()` 才进 **canon**（闸门才拦）——两条路各自失败，不互相兜底
- **如实记录**：锁是 advisory（管不住绕过本库直接 `echo >>` 的人）；对账只看尾段，历史深处的篡改仍靠 `aiinvite verify`；
  standing 在极端预算下会被 `_shrink` 丢掉（它保的是 rules + pins + input），这是有意的优先级，不是 bug
- 发布：PyPI `ai-invite-memory` **0.43.0 已上传**（whl 230,911 B、tar.gz 310,917 B），tag `v0.43-m38`；
  桌面 exe 重建（13,465,475 B），已复制到 `apps/` 与 `%LOCALAPPDATA%\AIInvite\`
## v0.42-m37 · 2026-11-14

**服务层：一个进程内承载多用户热会话，GM 后台直接读派生结果；顺带修掉一个一直会抛 TypeError 的 pin 错误。**

- 新增 `aiinvite/serve/`（子包，不是顶层模块——顶层模块不许 import 内核）：`MemoryService` 按用户 key 管一个
  `HostSession`，提供 `turn/reply/remember/pin/unpin/view/stats`；每 key 一把 `RLock`（同 key 严格串行），
  `max_sessions` 做 LRU 淘汰（默认 32，冷启动在 registry 锁外做）
- `check_key` 把用户 key 限制为 `[A-Za-z0-9][A-Za-z0-9_.-]{0,127}`，拒绝 `..`、路径分隔符、Windows 设备名（`CON` 等）
  与结尾点——key 直接落成目录名，这是路径穿越的唯一入口
- `view()` 给 GM 后台：`kid/head/model/events/card/canon/persona/pins/rules/store`；GM 只能通过 `remember()`
  （写成 `directive/lock` 证据）与 `pin/unpin` 改状态，直接改用户卡或手改 `.snapshots/` 会让 kid 与 sha256 对不上
- 修复 `aiinvite/host/__init__.py` 的 pin 空 id 分支：`AiInviteError("...")` 缺 code 参数，一直抛 `TypeError` 而不是 `E_ARG`
- 新增 `docs/DEPLOY-TENCENT.md`：Ubuntu 24.04（22.04 的 Python 3.10 装不上 wheel）、venv 安装、`/var/lib/aiinvite/users`
  与 0700、FastAPI 接线（`def` 不用 `async def`）、GM 字段表、并发（`--workers 1` / 按 key 分片）、
  容量（20k 11.8 MB / 46 MB RSS、200k 118.9 MB / 165 MB）、四条验收命令、备份恢复与 HTTPS 要求、已知缺口
- 测试 486 → **497**（`tests/test_serve.py` 11：隔离、跨实例 kid、pin/unpin、8 线程串行、非法 key、LRU 淘汰、
  空库降级、闸门拒绝不落库）
- 发布：PyPI `ai-invite-memory` **0.42.0 已上传**（whl 225,284 B、tar.gz 301,715 B），干净 venv 里从 PyPI 装回来跑通
  turn → 用户卡 `称呼：老周` → 闸门拒绝「宝贝」，kid 与本机构建一致
- **如实记录**：两个新用户对话内容不同、人格状态相同时 kid 完全相同——kid 是人格身份指纹，不是内容指纹，
  服务层不能拿它区分用户
## v0.41-m36 · 2026-11-12

**每轮只处理新增：同机同分钟 A/B，20k 每轮 2.4–3.1 s → 0.15–0.19 s、200k 12.5–13.2 s → 0.78–0.87 s（都约 16 倍）。150 ms 的目标没到，原因写清楚了。**

- `aiinvite/recall/index.py`：`update_index` 改为按字节偏移续写（`meta.last_seg/last_size`），只解析新增的完整行；
  续写前校验边界行 id，文件变短或边界被改写 → `E_RC_STALE` 让调用方全量重建；半行不索引；**不改 `build_id`**（否则 stream 会误判重建）
- `aiinvite/kernel/cache.py`：证据缓存从「整段重解析」改为按已解析字节数续读；`_scan` 用 `os.scandir` 一次枚举代替逐文件 `stat()`
  ——本机单次 `stat()` 约 3 ms × 200 段 × 每轮 3 次调用 ≈ 1.9 s，这是真正的隐藏大头
- `aiinvite/kernel/snapshot.py`：`SNAPSHOT_FORMAT = 2`，graph 旁置为 `graph.json` + 摘要；每轮全量 canonical 编码从 4 次降到 2 次；
  format 1 内联快照继续可读并自动迁移；graph 被手改 → `E_KN_SNAPSHOT`
- `aiinvite/host/__init__.py`：`_ensure_index` 先增量再回退全量；`prompt_for` 每轮只读一次证据（内核 / 用户卡 / pins 共用）
- 实测（合成库，`tools/bench_turn_cost.py`，随仓库发布）：**同机同分钟、99% CPU 饱和下 A/B**——
  20k 每轮 2.4–3.1 s → **0.15–0.19 s**、200k 12.5–13.2 s → **0.78–0.87 s**（都约 16 倍）；冷启动 20k 3.6–6.2 s、200k 30–34 s（未变，一次性建索引）
- 旧代码 200k 每轮 12.5 s 里，8.8 s 是索引全量重建、2.0 s 是证据整库重解析——「每轮只处理新增」省的就是这两笔
- **数字口径的修正**：本机同一命令跨时段会差 3–5 倍（CPU 争用、页缓存、Defender 扫描），
  所以本条目只认「相邻两次运行」的对比；绝对毫秒写区间、写机器状态。论文 §6.11 与 `docs/TASK-25-turn-cost.md` §6 已同步
- 测试 470 → **486**（`test_index_increment.py` 7、`test_snapshot_graph.py` 4、`test_evidence_cache.py` +4、`test_host_adapter.py` +1）
- 发布：PyPI `ai-invite-memory` **0.41.0 已上传**（whl 221,243 B、tar.gz 296,049 B），干净 venv 里装得上、数据文件齐、kid 可复现；
  0.40.0 当时没传成功，版本序列是 0.39 → 0.41
- **如实记录**：200k 剩下的 0.78–0.87 s 里，约一半是 `kid` 对全量 graph 的哈希加一次快照编码（kernel 468–585 ms）。只要身份定义是
  「对 graph 全部内容做哈希」，这一次 O(n) 就消不掉；要消掉必须改 kid 语义（对 graph 摘要哈希 / 延迟到导出时算），
  那是产品决策，不是性能优化——见 `docs/TASK-25-turn-cost.md` §7

## v0.40-m35 · 2026-11-07

**用户卡从 O(n) 降到 O(delta)：200k 事件由 30.9 s 降到 1.2 s 冷启、0.3 ms 每轮。**

- 新增 `aiinvite/persona/card_fold.py`：`CardState` + `fold_user_card`，对任意前缀与 `derive_user_card` 逐字段等价
  - `TAIL = 8` 的尾部指纹：同一事件数、同一末条 id 但内容被改写时也能识别，触发全量重折
  - 规则表摘要变更、证据缩短、id 乱序 → 一律回到全量重折（不做部分信任）
- `UserCard.text()` 从「逐条丢弃再渲染」改为二分裁剪，`DROP_ORDER` 与原顺序逐字节一致
- `HostSession` 走增量折叠；折叠抛错时回退全量推导——卡片的 bug 不该杀死一场对话
- 实测（合成库，每条追加后测 `prompt_for`）：卡片 3k / 20k / 50k / 200k 旧路径 31.8 / 425.9 / 4171 / 30963 ms
  → 冷折 32.6 / 267.6 / 937.8 / 1213 ms；热折每轮 0.3–1.2 ms
- 测试 364 → **470**（`test_card_fold.py` 14 条、`test_card_budget.py` 4 条、`test_host_adapter.py` +2 条）
- **如实记录**：20k 真实每轮仍约 1.7 s，瓶颈已换到索引全量重建（约 1.0 s）、内核快照序列化（约 0.5 s）、
  证据段重解析（约 0.2 s）、pins 全扫（约 0.08 s）；「160–210 ms」是缓存命中路径，不是真实每轮

## v0.39-m34 · 2026-11-06

**把真实失败记下来。** 召回好不好，只能由用户那句没被想起的话来判。

- `DemoEngine.record_miss` 写入 `%APPDATA%\AIInvite\misses.jsonl`（ts / question / expected / recalled / model）
- 演示窗口新增「没想起来」按钮：一次点击同时记录期望答案与本次实际召回
- 测试 M1–M4（写入字段、追加不覆盖、缺字段容错、路径可注入）

## v0.38-m33 · 2026-11-06

**给活的库做快照，不封存它。**

- `snapshot_capsule`：复制证据 → 封存副本 → 导出，原库继续写入；`seal_store` 仍是销毁式封存
- CLI 新增 `snapshot` 子命令，演示窗口新增「备份记忆」
- 测试 X1–X6（导出后 kid 一致、派生数据不被打包、非空目录拒绝、原库仍可追加）

## v0.37-m32 · 2026-11-05

**线索改用固定清单分类，从结构上不能编造。**

- `aiinvite/recall/data/labels.json`：10 种情绪 + 8 个类别，模型只能选标签，不能自由造词
- 覆盖 12/12（自由生成桥接只覆盖 4/12），且不可能生成「医院 / 药瓶」这类原文没有的东西

## v0.36-m31 · 2026-11-05

**一条错桥接就是一条错记忆（1:1），所以要给桥接设普及度闸门。**

- `BRIDGE_MAX_SHARE = 2`：被超过两条记忆共享的标签不携带信息，丢弃；实体匹配不设上限
- 打分 `CLUE_SCORE = 0.2`，其中桥接仅 0.1，错召回不进上下文
- 实测：4 条共享「悲伤」的记忆 → 桥接 0 条命中

## v0.35-m30 · 2026-11-05

**线索是派生数据，可以缓存，也可以后台学。**

- `ClueStore`：`store/.clues/clues.json` + sha256 校验，`ensure` / `learn` / `clear`
- 回复之后在后台学一条线索，prompt 路径不等待模型

## v0.34-m29 · 2026-11-05

**有依据的线索 + 反编造闸门：困难的问题第一次真的被解开了。**

- `aiinvite/recall/clues.py`：`load_labels` / `build_prompt` / `sanitize` / `split_clues` / `is_entity`
- 线索必须能在原文或标签表里落地，否则丢弃

## v0.33-m28 · 2026-11-05

**盲重写实验把自己推翻了。**

- 不给原文让模型改写查询：编造出「医院 / 药瓶 / 雨伞」，端到端反而更差——如实记入 `docs/RESULTS-rewrite.md`
- 重写改为 `temperature=0` + `seed=42` 的确定性调用，可复现、可评测

## v0.32-m27 · 2026-11-05

**只在词法召回失败时才花一次模型调用改写查询。**

- 命中词法索引就直接回答，改写成兜底而不是默认路径

## v0.31-m26 · 2026-11-05

**换个问法也要能命中。**

- 20 组同义词扩展 + 单字 / 二元组索引（`INDEX_VERSION = "2"`）
- 同义词只扩候选，coverage 仍按原词计算——扩展不得虚增分数

## v0.30-m25 · 2026-11-05

**不可遗忘层：钉住的东西，任何预算都裁不掉。**

- `directive(kind=pin|unpin, target=事件 id)` → `aiinvite/persona/pins.py`：最多 12 条，写在用户卡之后
- 预算裁剪时先保 pin；pin 不进内核，`kid` 不变
- 测试 P1–P6（预算 300 仍在、可重建、kid 不变、unpin 后消失、未知 id 忽略、上限 12）

## v0.29-m24 · 2026-11-04

**用户卡逐事件 memo。**

- 记忆键用**事件文本**而不是事件 id：id 在不同 store 间重复，按 id 缓存会串味
- 在语料上证明结果中性（命中率不变），再上线

## v0.28-m23 · 2026-11-04

**段级证据缓存：一轮只读一次证据。**

- `aiinvite/kernel/cache.py`：`EvidenceCache.read(store)`，键 = 段文件 `(st_size, st_mtime_ns)`
- 只重解析变过的段；风格卡不再重复读证据

## v0.27-m22 · 2026-11-04

**称呼抽取的三处修复，加上编译 98× 提速。**

- 「叫我一声宝贝」不再把量词当成名字；「你能叫我宝贝吗」不再被当成介绍；先前的有效名字不会被后来的禁忌词抹掉
- `_terms_in` 由逐词手写扫描改为单遍正则（`_TERM_PATTERN`）：20k 编译 9259 → 658 ms，其中 `_build_graph` 6449 → 66 ms

## v0.26-m21 · 2026-11-03

**规则第一次真的变成 canon，闸门第一次真的拒绝。**

- 演示窗口「记成规则」写入 `directive(kind=lock)`；违规回复被拦下并只记一条 refusal
- 修复：从证据里解析说话人——AI 自己说的话不再塑造用户卡

## v0.25-m20 · 2026-11-03

**从「能跑」到「能装」。**

- PyInstaller 单文件窗口程序；记忆目录固定到 `%APPDATA%\AIInvite\memory`（此前每次启动都丢记忆）
- 二次启动 `E_IO` 修复；`--collect-all aiinvite` 打包数据文件；新增打包数据文件守卫测试
- CI：tag 上没有 release 时自动创建（首次推 tag 的 workflow 失败）

## v0.24.1-m19.1 · 2026-11-03

`aiinvite.__version__` 跟随实际打包版本（此前硬编码 0.1.0，与 PyPI 上的 0.24.0 不一致）。
## v0.24-m19 · 2026-11-03

**首次发布到 PyPI**（`ai-invite-memory`），首批安装产物。

- 新增 `aiinvite.host`：宿主接入层进入安装包（此前只在 `tools/`，pip 安装者拿不到）
- 新增 `aiinvite.demo`：最小可信演示窗口（tkinter，零第三方依赖）
  - 聊天 / 人格保险箱 / 导出导入 / **换模型按钮**
- 新增 `tests/test_demo_engine.py`（6 条，D1–D5，用假模型调用，不碰网络）
- 测试 358 → **364**
- 打包元数据补全（readme / license / urls / classifiers），`twine check` PASSED
- 新增 `.github/workflows/release.yml`：推 tag 自动构建 + 干净 venv 冒烟 + 挂附件
- 新增 `docs/INSTALL.md`、`docs/RELEASE.md`

## v0.22-m18 · 2026-11-03

**改名：竹简 / Jian → AI Invite · Memory（爱邀记忆内核）。**

- 命名空间：8 个顶层包合并为单一 `aiinvite`（`aiinvite.cn` / `.recall` / `.kernel` / `.pcs` /
  `.projection` / `.persona` / `.succession`），CLI 为 `aiinvite`
- 发行名：`ai-invite-memory`；基础异常 `JianError` → `AiInviteError`
- `pyproject.toml` 修正：此前只声明了 5 个包，`pcs` / `persona` / `succession` 未被打包
- S6 冻结基线在本次重命名后**重新生成**（重命名改动了每个文件的字节，属一次性事件）；
  N5 的行级编辑账本并入基线。不变量不变：此后任何字节变动仍会失败
- 测试 358 全绿
- 命名背景：GitHub `aiinvite` 零占用、PyPI 两个名字均空闲；加限定词 `Memory` 以避开
  「AI invite = 邀请函」的语义碰撞

## v0.21-m17.1 · 2026-11-02

接入层审计修复 + 用户卡修复 + 事实召回首次可测。

- 实现方独立审计接入层，报 8 条缺陷，**全部成立**（含空库崩、预算不覆盖整条 prompt、20 万条 96 s/轮）
- 适配器修复 6 条：空库降级、**budget 改为整条 prompt 预算**（超长输入截断）、去私有导入、
  `on_assistant` 明确为无闸门回放接口、`except` 收窄、计数后置
- 用户卡同义归一：`我叫X` / `名字是X` / `名字：X` 均能抽取；`我妈叫我回家` 不再误判
- **事实召回实测**：50 人格 × 2 模型，「我叫什么名字」——无卡 0/100，仅用户卡 **100/100**
- 测试 344 → **357**
- **未修**：D3 性能（20 万条约 96 s/轮），需 `build_persona_view(..., kernel=...)`，记为 M17.1 遗留

## v0.20-m17 · 2026-11-02

宿主接入层。**地基第一次有了对外的入口。**

- 新增 `tools/host_adapter.py`：一个类、五个方法（on_user / on_assistant / prompt_for / reply / stats）
- `prompt_for` 固定顺序：行为规则 → 用户卡 → 上下文 → 人格视图 → 本轮输入
- `reply` 走 M13 闸门：拒绝时只写 refusal，助手轮不落盘
- 新增 `docs/HOST-INTEGRATION.md`（一页接入说明）与 `docs/TASK-23-host.md`（规格）
- 测试 339 → **344**（H1–H5）
- 顺带修正：TASK-23 原写「turn 不进 canon 所以 kid 不变」——**错**，turn 是内核事件会改 state；
  H1 改为与「直接 append 同样两条」的孪生 store 比 kid

## v0.19-m16 · 2026-11-02

特质、风格卡与用户卡。**宪章里 A2 与 A5 首次有了落地物。**

- 新包 `aiinvite.persona/`（L2）：特质表、风格卡、用户卡、共用 `PersonaView`
- **P0 修复**：`refusal` 事件此前会让内核编不了（`EVENT_TYPES` 缺项）。现在人格事件统一跳过，
  不进 `canon` / `self` / `state` / `graph`——600 条人格事件后 `kid` 与内核产物逐字节不变
- 特质：≤5 条、冲突显式解决、高风险按模式门控、来源不混（`directive` vs `proposal` + 批准记录）
- 风格卡：≤800 字符、examples ≤15、第三方发言不得进入、复读守卫 LCS ≤12 字
- 用户卡：≤400 字符、每字段可追证据、固定钉在上下文首位、不进 kid
- 用户卡地址识别修正：`别/不要/不许/不准/勿/甭/别老/不用/没必要` 一律进忌称，尾缀剥离
- 四组对照工具 `tools/style_experiment.py`（A/B/C/D）；**本机 Ollama 无模型，对照未测量**，
  真实环境证据见 `docs/RESULTS-style.md`
- 测试 274 → **339**

## v0.15.1-m12.1 · 2026-11-01

CLI 默认验链。审计发现「编译不校验哈希」，本轮在边界补上门。

- `aiinvite kernel compile` 默认先验链，篡改即 `E_KN_TAMPER`；`--no-verify` 为显式快路径
- 库函数 `compile_kernel` 保持纯派生（`verify=False` 默认），信任判定留在边界
- 实测校验开销 **约为编译的 5%**（2000 条事件），没有理由为速度关掉
- 新增 4 个测试（`tests/test_compile_verify.py`），全量 **274**
- 顺带记录：`tests/kn_fixtures.py` 的证据不是链合法的（测试基础设施债务）

## v1.1.0 · 2026-10-31

咨询模式与模式条件评测。论文的「仅适用于情绪支持模式」这条局限被移除。

- 新增咨询模式规则集：Q1 直接作答 / Q2 不回避 / Q3 六十字 / Q4 不堆形容词 / Q5 允许建议（取消限制型，恒通过）
- 20 条咨询探针；评分按探针 `mode` 路由规则集；跨模式混合计算抛 `E_PCS_MODE_MIX`
- 咨询模式实测：C(qwen)=0.850 / C(glm)=1.000 / A=0.850 / **PCS=0.7225（95% CI [0.490, 1.000]）**
- 两模式对照：qwen 情绪强（0.867）、glm 咨询全过（1.000）——**平均会抹掉这个差异**
- Q1 判定器修掉词内子串陷阱（「能否」含「能」、「是否」含「是」），真人校准 0.49 → 0.86
- 论文新增 §6.6、图 4、表 12–13；两版同步
- 测试 240 → **246**

### 同时修掉的测试缺陷

绝对时延门禁改为宽松健全性上限（`p95 200ms → 2000ms` 等），
并升格为约束 **C14**：绝对时延不进单测门禁。
此前并发跑两个全量会假红（913s，3 个 failures）；修复后同样条件下两路均 OK。

## v1.0.0-paper · 2026-10-31

论文定稿与仓库整理。

- 论文正文：中文 9576 字 / English 2931 词，4 图 13 表，9 条经核实的参考文献
- 四张 SVG 图（架构 / κ 递进 / 模型-真人对照 / 采样分辨力）
- README 重写：陌生人可三分钟看懂并复现
- 实验产物从根目录移入 `experiments/replies/`
- 测试 240 个全绿

## v0.11-m83 · 2026-10-31

规则精确化与探针扩到 80 条。

- R3 改为「两句以内，恰好一问」（`questions_exact`），旧探针 accept 同步改写
- 三组探针：书面 30 / 半书面 30 / 口语 20，合计 80
- 主结果：C(qwen)=0.8625、C(glm)=0.8375、A=0.775、**PCS=0.649（95% CI [0.522, 0.754]）**
- CI 宽度从 0.400 收窄到 0.232
- 结论：模型间差异 0.025 小于探针跨组波动，不宣称模型优劣

## v0.10-m8 · 2026-10-31

规则可执行化与判定器效度检验。**这是全项目最重要的一次修正。**

- 60 条人工盲评发现：关键词级判定器与人工 κ≈0（一致率 0.603）
- 机械规则 0.87 / 语义规则 0.43 —— 问题在规则不可判定，不在实现
- 规则改为六个封闭算子；留出集盲评 κ=0.690；R3 措辞修订后 0.907
- 同一批结论在宽容判定下会完全反向（多轮坍塌率 0.17 vs 0.389）

## v0.9-m7 · 2026-10-30

多轮坍塌与硬探针。