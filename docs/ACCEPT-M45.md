# 验收 M45 · 2026-12-07（补记 M44 之后的操作）

## 结论

断链期 43 小时的对话已**从数据库回放成证据**，链上校验通过且与 `/v1/view` 的 kid 一致；侧车加上了按 key 的写入限速；备份已落到本机并每日自动拉取。

## 1. 回放断链期对话（用户 43 小时）

| 项 | 值 |
|---|---|
| 来源 | `public.chat_messages` 联 `chat_sessions`，user=`cca1f42a…`、char=`youya`、`created_at > 2026-12-05 04:36:13Z` |
| 抓到 | 48 条（23 user / 25 assistant） |
| 去掉重复 | 首条 assistant 与已记录的 `ev_000232` 文本完全相同（客户端把同一条回复又存了一遍）→ 跳过 |
| 实际写入 | **47 条**，按原时间戳顺序追加 |
| 结果 | 232 → **279** 事件 |
| 链校验 | `verify_path`：state=sealed、segments=3、head=`92556686…`，**通过** |
| 身份 | 重编 kid=`928b8f28…`，`/v1/view` 返回同一 kid，events=279 |
| 卡片 | `call=亲爱的` 未被破坏 |

做了什么修正：**链本身不需要更正**——回放从最后一条已记录事件（04:36:13Z）之后开始，时间戳单调，哈希链自然接续；唯一的「更正」是去掉那条客户端重复。

## 2. 备份（含回放后的新状态）

- 服务器：`/opt/backups/aiinvite-2026-12-07.tgz`，615,503 B，157 个条目，md5 `9325560587836b2a627f492744e7d770`（回放前是 603,725 B）。
- **本机**：`D:\backups\aiinvite\`，20 个 tgz / 7.47 MB，md5 与服务器逐一核对一致。
- 自动拉取：Windows 计划任务 `aiinvite-backup-pull`，每日 **05:30** 跑 `D:\backups\aiinvite\pull_backups.ps1`（scp 服务器 `/opt/backups/*.tgz`，保留最近 30 份，日志 `pull.log`）。
- COS：服务器上没有 coscli/coscmd/tccli，也没有 COS 密钥（函数环境只有 JWT/JPUSH/SUPABASE 三类）→ **未推 COS**；异地副本由本机拉取承担。要上 COS 需先给一对子账号密钥。

## 3. 侧车限速（0.50.0）

| 项 | 实测 |
|---|---|
| 规则 | 每 bucket（路由:key）60 秒滑动窗口，默认 90 次/分钟 |
| 触发 | 临时容器 `AIINVITE_RATE_PER_MIN=3`，连打 5 次：`[200, 200, 200, 429, 429]` |
| 生产 | `0.50.0`，`AIINVITE_RATE_PER_MIN=90`，`restarts=0` |
| 回归 | 558 条测试全绿；守卫冒烟 `4->5`、exit 0 |
| PyPI | 0.49.0、0.50.0 均已发布 |

## 4. 其他

- `cca1f42a…-default` 的 33 条：按你的意思**忽略**，不再处理；新流量已改道 journal。
- `supabase-os-*` 七个容器（含 `supabase-os-deepseek`）：仍在线，**沙箱联调环境**，不接记忆、不属于生产；本次未动它，避免误伤正在进行的联调。
- 称呼「节奏大师」：方案与测试步骤见 `docs/PLAN-call-repeat.md`（未实施，等你点头）。
