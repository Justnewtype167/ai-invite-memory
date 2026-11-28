# ACCEPT-M43：写入去重 + 无角色输入隔离（2026-11-28 深夜）

版本 `0.48.0`，tag `v0.48-m43`。两项按用户要求当晚落地。

## 1. 写入去重（引擎侧）

`MemoryService.turn` 现在会比较**最后一条 user turn**：

- 文本完全相同、间隔 ≤ 600 秒、长度 ≥ 8 字 → 不追加事件，返回同样的 prompt，`duplicate: true`，`event_id` 指向已有那条
- 短句永不去重（「嗯」两次是对话）；超过窗口算新记忆（十分钟后再说一次可能确实又提了）

线上实测（临时 key，验完即删）：

```
first duplicate= False id= ev_000001
second duplicate= True  id= ev_000001
events after two identical turns: 1
```

## 2. 无角色输入隔离（Edge Function 侧）

`deepseek-proxy` 里 `characterId` 缺失/不合法时，key 从 `<user>-default` 改为 `<user>-journal`，日记/回顾这类输入与角色记忆彻底分开。

- 已把 `cca1f42a…-default`（43 条日记）改名为 `…-journal`，数据未动
- 测试账号的 `-default`（2/2/8 条）保留原样，未触碰

## 3. 验证

- 全量 **552 tests OK**（0.48 本机 249.6 s，exit 0）；新增 `TestServeDedupe` 4 条
- 侧车 `0.48.0`、`running restarts=0`、`listening on 0.0.0.0:8080 (token: on)`
- 库完好：`…-journal` 43、`…-xingci` 700、`4890db4a…-yuanqi` 132
- `/health`：`{"ok": true, "model": "deepseek-chat", "sessions": 1, "keys": 1}`
- PyPI 已发布 0.47.0 与 0.48.0

## 4. 事故记录（必须写下来）

部署 0.48 时我先执行了 `docker rm -f aiinvite-memory`，随后用 PyPI 的 Dockerfile 构建失败（容器内 pip 访问源失败），导致侧车**中断约 2–3 分钟**。恢复方式：把本机 wheel 拷入服务器、用 `COPY wheels/` 的 Dockerfile 构建并重启。

教训：**先构建成功、再删旧容器**；构建与替换之间不要让生产处于无容器状态。后续 `deploy.sh` 必须遵守这个顺序。

## 5. 遗留

1. `xingci` 的 `call='节奏大师'`（玩笑成名），要「名字至少出现两次」才能根治
2. 备份仍只在同一块盘
3. 无外部监控告警