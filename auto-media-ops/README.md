# 噗噗和糯米 · Auto Media Ops v4 — 3D 双动物拟人生活 IP 全自动增长系统

一套基于 **Antigravity（AGY）+ 3D 角色圣经锁死（水豚噗噗 × 小白狗糯米）+ 火山方舟 Seedream/Seedance（≤¥50/条硬预算）+ Remotion 4 动效字幕合成 + 按账号独立熔断 + 脚本化数据账本** 打造的全自动短视频 IP 运营系统。

- **统一品牌**：**噗噗和糯米**（水豚「噗噗」情绪稳定天花板 × 白色小博美「糯米」急性子爱买买买；统一 3D 治愈动画风，头像 `assets/ip/duo_avatar.png`，角色圣经见 `assets/ip/` 与 `config/brand.yaml`）
- **核心定位**：**3D 双动物拟人合租生活 Vlog**——用温暖幽默的打工日常、合租小日子、跨年/春节节点连续剧与清醒省钱小剧场提供情绪陪伴与强人设追更，主力攻坚**抖音 + 微信视频号**（单端冲 10 万粉），同步复用 B站 / 小红书 / 快手，暂停纯图文 4 端。

---

## v4 核心升级（2026-12-17）

1. **角色一致性工程（`assets/ip/` + `config/brand.yaml`）**：
   - 锁定三视图与基准房间参考图：`pupu_ref.png`、`nuomi_ref.png`、`duo_room_ref.png`、`duo_avatar.png`；
   - 每一镜生图自动携带角色参考图，确保噗噗（燕麦针织卫衣 + 头顶小橘子 + 淡定半睁眼）与糯米（雪白蓬松毛 + 腮红粉围巾 + 雏菊小黄包）跨镜零漂移。
2. **全自动 3D 视频管线（`scripts/build_ip_video.py` + `video-studio/src/IpVlogVideo.tsx`）**：
   - 支持 **`--mode seedance`**（Seedream 5.5 + Seedance 2.0-mini，单集 ~¥20–25，硬控 `--max-cost-cny 50` 并输出 `cost_report.json`）与 **`--mode motion`**（零成本 3D 关键帧电影级运镜预览）；
   - **第 0 帧零淡入强钩子** + 双角色差异化神经语音（`edge-tts`）+ 避开平台遮挡区的双色角色字幕 + 自动 3:4 封面（`cover.png`）+ 强制 AIGC 虚拟 IP 角标。
3. **P0 稳定性与数据可信度修复**：
   - **按账号独立熔断**：`state/heartbeat.json -> accounts.<id>.breaker`，单端风控不连坐全网；微信掉登录仅标 `needs_human_login` 不触发熔断；
   - **脚本化账本（`scripts/ledger.py`）**：按 `published_at` 真实发布时长自动判定 `24h / 72h / 7d / weekly_snapshot`，彻底杜绝未满 6.5 天误标 `7d` 与假 `0` 污染，拆分 `seed_hit` 与 `validated_hit`；
   - **无登录热梗雷达 & 巡检减噪**：雷达 100% 走 `search_web` 严禁用运营浏览器刷热榜；巡检由 5 次/天降至 2 次/天（`13:20 / 21:20`），飞书合并汇总不刷屏。

---

## 快速命令

```bash
# 1. 检查火山方舟 Seedream 5.5 / Seedance 2.0-mini 开通状态
python3 scripts/build_ip_video.py --check-ark

# 2. 合成一集 3D Vlog（零成本动效预览模式）
.venv/bin/python scripts/build_ip_video.py content/2026-12-17/pupu-nuomi-ep01-air-fryer/episode_script.json --mode motion

# 3. 开通 Ark 模型后，一键升级全自动 Seedance 真动态 3D 动画（硬上限 50 元/条）
.venv/bin/python scripts/build_ip_video.py content/2026-12-17/pupu-nuomi-ep01-air-fryer/episode_script.json --mode seedance --max-cost-cny 50

# 4. 校验并查看数据账本汇总
python3 scripts/ledger.py audit
python3 scripts/ledger.py summary --niche pet_life

# 5. 重新登录独立浏览器（如视频号扫码）
bash scripts/ops_browser.sh login

# 6. 启动本地管理后台（http://127.0.0.1:8787）
bash dashboard/start.sh
```
