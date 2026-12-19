/* ==========================================================================
   一眼AI生活 · Auto Media Ops 管理后台前端逻辑（纯原生 ES6，零构建依赖）
   ========================================================================== */

(() => {
  const state = {
    data: null,
    gacha: null,
    view: "overview",
    autoRefresh: true,
    refreshTimer: null,
    // Gacha Studio
    gachaFilter: "active", // "active" | "done" | "in_progress" | "approved" | "all"
    gachaAutoRejectSiblings: true,
    gachaBusy: false,
    // Filters
    matrixNiche: "all",
    matrixColumn: "all",
    matrixStatus: "all",
    matrixQuery: "",
    analyticsScope: "life_ai", // "life_ai" | "all"
    poolFilter: "open", // "open" | "consumed" | "expired" | "dismissed" | "all"
    opsTab: "radar", // "radar" | "notify" | "strategy_live" | "weekly_retro" | "niche_portfolio" | "viral_patterns"
    notifyLevel: "all",
    showResolvedActions: false,
    showAddPoolForm: false,
    draftPlatformFilter: "all",
    draftExpanded: false,
    kitCache: {},
    // Drawer
    drawerTopic: null,
    drawerKit: null,
    drawerTab: "platforms",
    drawerDocName: null,
    // Lightbox
    lightboxItems: [],
    lightboxIndex: 0,
  };

  const VIEW_META = {
    overview: { title: "今日总览", subtitle: "9 端账号脉搏、真人待办台与 10 分钟日常入口" },
    gacha: { title: "🎴 抽卡选片台 · 4080S 多版本池", subtitle: "同题多版本并排看片对比，由你亲自选出最优版放行（未选中绝不自动发版），支持一键加抽换种或淘汰清理" },
    matrix: { title: "多平台发布矩阵", subtitle: "按日追踪 9 大平台分发状态、数据快照，点击任意行预览全套图文/视频/文案" },
    analytics: { title: "数据统计与复盘", subtitle: "自动聚合 ledger.csv 多节点快照，支持 life_ai 主盘隔离与栏目赛马对比" },
    topics: { title: "选题候选池 & 一手灵感", subtitle: "优先级 ① 一手灵感直写 inbox/my_sparks.md · 优先级 ④ 候选池实时维护" },
    ops: { title: "巡检日志 & 策略记忆", subtitle: "热榜扫榜去重记录、飞书通知流水与周策略 / 周复盘档案" },
  };

  // ── Utilities ────────────────────────────────────────────────────────────

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
    return Number(n).toLocaleString("zh-CN");
  }

  function fmtShortTime(iso) {
    if (!iso) return "—";
    return String(iso).replace("T", " ").slice(5, 16);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(json.error || `请求失败 (${res.status})`);
    }
    return json;
  }

  function toast(message, opts = {}) {
    const stack = document.getElementById("toastStack");
    const el = document.createElement("div");
    el.className = `toast ${opts.error ? "error" : ""}`;
    el.innerHTML = `<span>${esc(message)}</span>`;
    if (opts.undoLabel && typeof opts.onUndo === "function") {
      const btn = document.createElement("button");
      btn.className = "btn btn-accent btn-xs";
      btn.textContent = opts.undoLabel;
      btn.onclick = () => {
        el.remove();
        opts.onUndo();
      };
      el.appendChild(btn);
    }
    stack.appendChild(el);
    setTimeout(() => el.remove(), opts.duration || 4200);
  }

  async function copyText(text, label = "文案") {
    try {
      await navigator.clipboard.writeText(text);
      toast(`已复制${label}到剪贴板`);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(`已复制${label}到剪贴板`);
    }
  }

  // Lightweight safe Markdown -> HTML renderer for strategy/retro docs
  function renderMarkdown(md) {
    if (!md) return '<div class="empty-state">暂无内容</div>';
    const lines = md.replace(/\r\n/g, "\n").split("\n");
    let html = "";
    let inUl = false;
    let inOl = false;
    let inTable = false;
    let tableRows = [];

    const inlineFmt = (s) =>
      esc(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>")
        .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');

    const closeLists = () => {
      if (inUl) { html += "</ul>"; inUl = false; }
      if (inOl) { html += "</ol>"; inOl = false; }
    };
    const flushTable = () => {
      if (!inTable) return;
      if (tableRows.length >= 2) {
        const parseRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
        const headers = parseRow(tableRows[0]);
        const bodyRows = tableRows.slice(2).map(parseRow);
        html += "<table><thead><tr>" + headers.map((h) => `<th>${inlineFmt(h)}</th>`).join("") + "</tr></thead><tbody>";
        for (const row of bodyRows) {
          html += "<tr>" + headers.map((_, idx) => `<td>${inlineFmt(row[idx] || "")}</td>`).join("") + "</tr>";
        }
        html += "</tbody></table>";
      }
      tableRows = [];
      inTable = false;
    };

    for (const line of lines) {
      const t = line.trim();
      if (t.startsWith("|") && t.endsWith("|")) {
        closeLists();
        inTable = true;
        tableRows.push(t);
        continue;
      } else {
        flushTable();
      }
      if (!t) {
        closeLists();
        continue;
      }
      if (/^---+$/.test(t)) {
        closeLists();
        html += '<hr style="border:none;border-top:1px dashed var(--border-strong);margin:16px 0;" />';
        continue;
      }
      const hm = t.match(/^(#{1,3})\s+(.+)$/);
      if (hm) {
        closeLists();
        const lvl = hm[1].length;
        html += `<h${lvl}>${inlineFmt(hm[2])}</h${lvl}>`;
        continue;
      }
      if (t.startsWith(">")) {
        closeLists();
        html += `<blockquote>${inlineFmt(t.replace(/^>\s?/, ""))}</blockquote>`;
        continue;
      }
      const ulm = line.match(/^\s*[-*]\s+(.+)$/);
      if (ulm) {
        if (inOl) { html += "</ol>"; inOl = false; }
        if (!inUl) { html += "<ul>"; inUl = true; }
        html += `<li>${inlineFmt(ulm[1])}</li>`;
        continue;
      }
      const olm = line.match(/^\s*\d+\.\s+(.+)$/);
      if (olm) {
        if (inUl) { html += "</ul>"; inUl = false; }
        if (!inOl) { html += "<ol>"; inOl = true; }
        html += `<li>${inlineFmt(olm[1])}</li>`;
        continue;
      }
      closeLists();
      html += `<p>${inlineFmt(t)}</p>`;
    }
    closeLists();
    flushTable();
    return html;
  }

  // ── Data Refresh ─────────────────────────────────────────────────────────

  async function refreshData(silent = false) {
    try {
      const [data, gacha] = await Promise.all([api("/api/overview"), api("/api/gacha")]);
      state.data = data;
      state.gacha = gacha;
      updateChrome();
      renderCurrentView();
      if (state.drawerTopic) {
        const updated = data.matrix.find((m) => m.slug === state.drawerTopic.slug);
        if (updated) {
          state.drawerTopic = updated;
          renderDrawerBody();
        }
      }
      if (!silent) toast("数据与渲染机抽卡池已同步", { duration: 2200 });
    } catch (err) {
      toast(`读取数据失败：${err.message}`, { error: true });
    }
  }

  function updateChrome() {
    const d = state.data;
    if (!d) return;
    document.getElementById("brandName").textContent = d.meta.brand.name || "一眼AI生活";
    document.getElementById("syncTimePill").textContent = `${(d.meta.generated_at || "").slice(11, 19)} 同步`;

    const badgeAct = document.getElementById("badgeActions");
    const actCount = d.summary.pending_human_actions_count || 0;
    badgeAct.textContent = actCount;
    badgeAct.hidden = actCount === 0;

    const badgeGacha = document.getElementById("badgeGacha");
    if (badgeGacha) {
      const gs = state.gacha?.summary || {};
      const doneReady = gs.done_ready ?? d.summary.gacha_done_count ?? 0;
      const inFlight = (gs.rendering ?? d.summary.gacha_rendering_count ?? 0) + (gs.pending ?? d.summary.gacha_pending_count ?? 0);
      if (doneReady > 0) {
        badgeGacha.textContent = String(doneReady);
        badgeGacha.className = "nav-badge warn";
        badgeGacha.hidden = false;
      } else if (inFlight > 0) {
        badgeGacha.textContent = `⚡${inFlight}`;
        badgeGacha.className = "nav-badge accent";
        badgeGacha.hidden = false;
      } else {
        badgeGacha.hidden = true;
      }
    }

    document.getElementById("badgeTopics").textContent = d.summary.total_topics || 0;
    document.getElementById("badgePool").textContent = (d.summary.open_pool_count || 0) + (d.summary.real_sparks_count || 0);

    const cb = d.heartbeat.circuit_breaker || {};
    const alerts = d.heartbeat.health_alerts || [];
    const hasWarn = alerts.some((a) => a.level === "error" || a.level === "warn");
    const dot = document.getElementById("pulseDot");
    const lbl = document.getElementById("pulseLabel");
    if (cb.tripped) {
      dot.classList.add("warn");
      lbl.textContent = "熔断器已触发";
    } else if (hasWarn) {
      dot.classList.add("warn");
      lbl.textContent = "巡检/生产待检查";
    } else if (d.heartbeat.is_quiet_hours) {
      dot.classList.remove("warn");
      lbl.textContent = "夜间静默 · 08:15 生产";
    } else {
      dot.classList.remove("warn");
      lbl.textContent = "系统运行正常";
    }

    const runs = d.heartbeat.runs || {};
    document.getElementById("footerRuns").innerHTML =
      `生产: ${esc(fmtShortTime(runs.last_production))}<br/>巡检: ${esc(fmtShortTime(runs.last_engagement))}`;

    const vm = VIEW_META[state.view] || VIEW_META.overview;
    document.getElementById("pageTitle").textContent = vm.title;
    document.getElementById("pageSubtitle").textContent = vm.subtitle;

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === state.view);
    });
  }

  function switchView(view) {
    if (!VIEW_META[view]) view = "overview";
    state.view = view;
    if (window.location.hash !== `#${view}`) {
      history.replaceState(null, "", `#${view}`);
    }
    updateChrome();
    renderCurrentView();
    document.getElementById("sidebar").classList.remove("open");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function renderCurrentView() {
    if (!state.data) return;
    const container = document.getElementById("contentArea");
    if (state.view === "overview") container.innerHTML = renderOverview();
    else if (state.view === "gacha") container.innerHTML = renderGacha();
    else if (state.view === "matrix") container.innerHTML = renderMatrix();
    else if (state.view === "analytics") container.innerHTML = renderAnalytics();
    else if (state.view === "topics") container.innerHTML = renderTopics();
    else if (state.view === "ops") container.innerHTML = renderOps();
    bindViewEvents();
  }

  // ── VIEW 1.5: GACHA PICKER STUDIO ────────────────────────────────────────

  function fmtDuration(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "—";
    const s = Math.round(Number(sec));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m > 0 ? `${m}m${String(r).padStart(2, "0")}s` : `${r}s`;
  }

  function renderGacha() {
    const g = state.gacha;
    if (!g) {
      return `<div class="loading-state"><div>正在读取 4080S 渲染队列与本地抽卡成片…</div></div>`;
    }
    const s = g.summary || {};
    const groups = g.groups || [];

    const stateLabelMap = {
      done: "待抽卡",
      approved: "已中选 · 待发",
      rendering: "4080S 渲染中",
      pending: "排队待渲染",
      published: "已发版归档",
      rejected: "已淘汰",
      failed: "渲染失败",
      local_draft: "本地草稿",
    };

    const filteredGroups = groups.filter((grp) => {
      if (state.gachaFilter === "done") return grp.counts.done > 0;
      if (state.gachaFilter === "in_progress") return grp.counts.rendering + grp.counts.pending + grp.counts.failed > 0;
      if (state.gachaFilter === "approved") return grp.counts.approved > 0;
      if (state.gachaFilter === "active") return grp.has_actionable_done || grp.has_active;
      return true;
    });

    const heroHtml = `
      <section class="gacha-hero reveal">
        <div class="gacha-hero-left">
          <h2 class="gacha-hero-title">🎴 4080S 抽卡选片台（纯人工拍板放行）</h2>
          <div class="gacha-hero-sub">
            每日多选题 × 多版本离线渲染，只有你点「选这张卡发布」后定时任务才会排晚间黄金档发版；落选版一键淘汰自动释放队列体积。
          </div>
          <div class="gacha-stats-strip">
            <span class="gacha-stat-pill ready">待抽卡 <strong>${s.done_ready || 0}</strong></span>
            <span class="gacha-stat-pill">渲染中 <strong>${s.rendering || 0}</strong></span>
            <span class="gacha-stat-pill">排队中 <strong>${s.pending || 0}</strong></span>
            <span class="gacha-stat-pill approved">已中选待发 <strong>${s.approved || 0}</strong></span>
            <span class="gacha-stat-pill">已淘汰 <strong>${s.rejected || 0}</strong></span>
            <span class="gacha-stat-pill">队列体积 <strong>${s.queue_delivery_mb || 0} MB</strong></span>
          </div>
        </div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <button class="btn btn-accent" id="syncGachaBtn" ${state.gachaBusy ? "disabled" : ""}>
            ${state.gachaBusy ? "⏳ 同步中…" : "↻ 同步渲染机最新成片"}
          </button>
        </div>
      </section>
    `;

    const controlsHtml = `
      <div class="gacha-controls-bar reveal">
        <div class="chip-group" style="flex-wrap:wrap;">
          <button class="chip ${state.gachaFilter === "active" ? "active" : ""}" data-gfilter="active">活跃抽卡池 (${groups.filter((x) => x.has_actionable_done || x.has_active).length})</button>
          <button class="chip ${state.gachaFilter === "done" ? "active" : ""}" data-gfilter="done">待抽卡 (${groups.filter((x) => x.counts.done > 0).length})</button>
          <button class="chip ${state.gachaFilter === "in_progress" ? "active" : ""}" data-gfilter="in_progress">渲染/排队中 (${groups.filter((x) => x.counts.rendering + x.counts.pending + x.counts.failed > 0).length})</button>
          <button class="chip ${state.gachaFilter === "approved" ? "active" : ""}" data-gfilter="approved">已中选 (${groups.filter((x) => x.counts.approved > 0).length})</button>
          <button class="chip ${state.gachaFilter === "all" ? "active" : ""}" data-gfilter="all">全部历史 (${groups.length})</button>
        </div>
        <label class="gacha-toggle-label" title="选中某选题的一版后，自动把该选题下其余待抽卡/排队版本标记为已淘汰并删除队列交付物">
          <input type="checkbox" id="gachaAutoRejectChk" ${state.gachaAutoRejectSiblings ? "checked" : ""} />
          <span>选中后自动淘汰同题落选版（防队列膨胀）</span>
        </label>
      </div>
    `;

    const groupsHtml = filteredGroups.length === 0
      ? `<div class="card empty-state">
          <img src="/assets/brand/mascot/yiyan-cat-thinking.svg" alt="空池" class="mascot-sm" />
          <div>当前筛选下暂无抽卡任务。点右上角「↻ 同步渲染机最新成片」拉取 4080S 交付，或切换「全部历史」查看。</div>
        </div>`
      : filteredGroups
          .map((grp) => {
            const cardsHtml = grp.variants
              .map((v) => {
                const stLabel = v.is_trial ? "试片隔离 · 禁发" : (stateLabelMap[v.state] || v.state);
                const stageCls = v.orientation === "horizontal" ? "gacha-video-stage horizontal" : "gacha-video-stage";
                let mediaHtml = "";
                if (v.media && v.media.pulled && v.media.video_url) {
                  mediaHtml = `<video controls preload="metadata" playsinline ${v.media.preview_url ? `poster="${esc(v.media.preview_url)}"` : ""} src="${esc(v.media.video_url)}"></video>`;
                } else if (v.state === "rendering") {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">🔥</div><div><strong>4080S 正在全力渲染中…</strong></div><div>${esc(v.worker_host || "GPU Worker")} · 预计约 ${Math.max(10, v.shot_count * 3)} 分钟</div></div>`;
                } else if (v.state === "pending") {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">⏳</div><div><strong>已入队列等待 4080S 接单</strong></div><div>${v.shot_count} 镜 · 约 ${v.est_duration_sec}s · ${esc(v.revision.slice(0, 8))}</div></div>`;
                } else if (v.state === "done" && (!v.media || !v.media.pulled)) {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">📦</div><div><strong>已渲染完成，待拉回本机</strong></div><button class="btn btn-accent btn-xs" id="pullInlineBtn_${esc(v.slug)}" data-gacha-sync="1">立即拉取预览</button></div>`;
                } else if (v.state === "failed") {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">⚠️</div><div><strong>渲染出错</strong></div><div style="max-width:240px;word-break:break-word;color:#FFB3A7;">${esc(v.error || "未知错误")}</div></div>`;
                } else if (v.state === "rejected") {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">🗑</div><div><strong>已淘汰归档</strong></div><div>${esc(v.reject_reason || "已清理队列交付物")}</div></div>`;
                } else {
                  mediaHtml = `<div class="gacha-placeholder"><div class="big-icon">🎬</div><div>${esc(stLabel)}</div></div>`;
                }

                const shotsHtml = (v.shots || [])
                  .map(
                    (sh) => `
                  <div class="gacha-shot-item">
                    <div><strong>镜 ${sh.idx}</strong> · ${esc(sh.speaker)} · ${sh.wan_frames}f · seed <code>${esc(sh.seed ?? "auto")}</code>${sh.sfx && sh.sfx !== "none" ? ` · sfx:${esc(sh.sfx)}` : ""}</div>
                    <div>「${esc(sh.line || "（无台词）")}」</div>
                  </div>`
                  )
                  .join("");

                const hybridComposeBtn =
                  v.media?.has_hybrid_spec && !v.is_trial
                    ? `<button class="btn btn-accent btn-xs" style="flex:1;" data-gacha-compose="${esc(v.episode_dir)}" data-gacha-rev="${esc(v.revision || "")}" ${state.gachaBusy ? "disabled" : ""}>${v.media?.has_hybrid ? "🎬 重渲60fps精剪" : "🎬 生成60fps精剪"}</button>`
                    : "";

                let actionsHtml = "";
                if (v.is_trial) {
                  actionsHtml = `<div style="font-size:12px;color:var(--muted);width:100%;">🔒 试单隔离：仅内部审看验收，禁止放行发布。</div>`;
                } else if (v.state === "done") {
                  actionsHtml = `
                    <button class="btn btn-pick" data-gacha-approve="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>⭐ 选这张卡发布（Approve）</button>
                    ${hybridComposeBtn}
                    <button class="btn btn-secondary btn-xs" style="flex:1;" data-gacha-reroll="${esc(v.episode_dir)}" data-gacha-label="${esc(v.variant_label)}" ${state.gachaBusy ? "disabled" : ""}>🎲 同本换种再抽</button>
                    <button class="btn btn-danger-soft btn-xs" style="flex:1;" data-gacha-reject="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>🗑 淘汰清理</button>
                  `;
                } else if (v.state === "approved") {
                  actionsHtml = `
                    <div style="width:100%;font-size:12px;color:var(--green);font-weight:700;">✅ 已中选入待发池（下次早/午/晚间排期将发布）</div>
                    ${hybridComposeBtn}
                    <button class="btn btn-secondary btn-xs" style="flex:1;" data-gacha-reroll="${esc(v.episode_dir)}" data-gacha-label="${esc(v.variant_label)}" ${state.gachaBusy ? "disabled" : ""}>🎲 再加抽一版</button>
                    <button class="btn btn-danger-soft btn-xs" style="flex:1;" data-gacha-reject="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>↩ 撤销并淘汰</button>
                  `;
                } else if (v.state === "pending") {
                  actionsHtml = `
                    ${hybridComposeBtn}
                    <button class="btn btn-secondary btn-xs" style="flex:1;" data-gacha-reroll="${esc(v.episode_dir)}" data-gacha-label="${esc(v.variant_label)}" ${state.gachaBusy ? "disabled" : ""}>🎲 再加抽一版</button>
                    <button class="btn btn-danger-soft btn-xs" style="flex:1;" data-gacha-reject="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>✕ 取消排队</button>
                  `;
                } else if (v.state === "rendering") {
                  actionsHtml = `
                    ${hybridComposeBtn}
                    <button class="btn btn-secondary btn-xs" style="flex:1;" data-gacha-reroll="${esc(v.episode_dir)}" data-gacha-label="${esc(v.variant_label)}" ${state.gachaBusy ? "disabled" : ""}>🎲 趁热再加抽一版</button>
                  `;
                } else if (v.state === "failed") {
                  actionsHtml = `
                    <button class="btn btn-accent btn-xs" style="flex:1;" data-gacha-retry="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>↻ 重试渲染</button>
                    <button class="btn btn-danger-soft btn-xs" style="flex:1;" data-gacha-reject="${esc(v.slug)}" data-gacha-rev="${esc(v.revision)}" ${state.gachaBusy ? "disabled" : ""}>🗑 淘汰</button>
                  `;
                } else if (v.state === "local_draft") {
                  actionsHtml = `${hybridComposeBtn || `<div style="font-size:12px;color:var(--muted);">本地草稿</div>`}`;
                } else if (v.state === "rejected" || v.state === "published") {
                  actionsHtml = `
                    <button class="btn btn-ghost btn-xs" style="flex:1;" data-gacha-reroll="${esc(v.episode_dir)}" data-gacha-label="${esc(v.variant_label)}" ${state.gachaBusy ? "disabled" : ""}>🎲 基于此剧本新抽一版</button>
                  `;
                }

                return `
                  <article class="gacha-card state-${esc(v.state)}">
                    <div class="gacha-card-top">
                      <div class="gacha-variant-tag">
                        <span class="gacha-vid-badge">${esc(v.variant_id)}</span>
                        <span>${esc(v.variant_label)}</span>
                        ${v.media?.has_hybrid ? `<span class="gacha-state-pill approved" style="font-size:10px;padding:1px 6px;">🎬 60fps黑金精剪</span>` : ""}
                      </div>
                      <span class="gacha-state-pill ${esc(v.state)}">${esc(stLabel)}</span>
                    </div>
                    <div class="${stageCls}">${mediaHtml}</div>
                    <div class="gacha-hook-box">
                      <span style="font-size:11px;color:var(--muted);font-weight:700;">开场第1镜：</span>${esc(v.hook_line || v.title)}
                    </div>
                    <div class="gacha-specs">
                      <span class="gacha-spec-chip">${v.shot_count} 镜 · ~${v.est_duration_sec}s</span>
                      <span class="gacha-spec-chip">BGM:${esc(v.bgm)}</span>
                      ${v.media?.size_mb ? `<span class="gacha-spec-chip">${v.media.size_mb} MB</span>` : ""}
                      ${v.elapsed_sec ? `<span class="gacha-spec-chip">4080S ${esc(fmtDuration(v.elapsed_sec))}</span>` : ""}
                      <span class="gacha-spec-chip" title="slug / revision">${esc(v.slug)} · ${esc((v.revision || "").slice(0, 7))}</span>
                    </div>
                    ${v.pick_note ? `<div style="font-size:11.5px;color:var(--green);">📝 选片备注：${esc(v.pick_note)}</div>` : ""}
                    <details class="gacha-shots-details">
                      <summary>查看 ${v.shot_count} 镜口播与 Seed 详情</summary>
                      <div class="gacha-shot-list">${shotsHtml}</div>
                    </details>
                    <div class="gacha-card-actions">${actionsHtml}</div>
                  </article>
                `;
              })
              .join("");

            return `
              <section class="gacha-group ${grp.has_actionable_done ? "has-ready" : ""} reveal">
                <div class="gacha-group-head">
                  <div>
                    <div class="gacha-group-meta">
                      <span style="font-family:var(--font-mono);font-weight:700;color:var(--ink);">${esc(grp.date || "未分日")}</span>
                      <span class="pill-col" style="border-color:${esc(grp.column_color)};color:${esc(grp.column_color)};">${esc(grp.column_name)}</span>
                      <span>选题组 <code>${esc(grp.topic_group)}</code></span>
                      <span>共 ${grp.counts.total} 版</span>
                    </div>
                    <h3 class="gacha-group-title">${esc(grp.topic_title)}</h3>
                  </div>
                  <div class="gacha-group-meta">
                    ${grp.counts.done ? `<span class="gacha-state-pill done">待抽卡 ${grp.counts.done}</span>` : ""}
                    ${grp.counts.rendering ? `<span class="gacha-state-pill rendering">渲染中 ${grp.counts.rendering}</span>` : ""}
                    ${grp.counts.pending ? `<span class="gacha-state-pill pending">排队 ${grp.counts.pending}</span>` : ""}
                    ${grp.counts.approved ? `<span class="gacha-state-pill approved">已中选 ${grp.counts.approved}</span>` : ""}
                    ${grp.counts.rejected ? `<span class="gacha-state-pill rejected">已淘汰 ${grp.counts.rejected}</span>` : ""}
                  </div>
                </div>
                <div class="gacha-grid">${cardsHtml}</div>
              </section>
            `;
          })
          .join("");

    return `${heroHtml}${controlsHtml}${groupsHtml}`;
  }

  // ── VIEW 1: OVERVIEW ─────────────────────────────────────────────────────

  function renderHealthAlerts() {
    const alerts = state.data?.heartbeat?.health_alerts || [];
    if (!alerts.length) return "";
    const iconMap = { error: "🔴", warn: "🟠", pivot: "⚡" };
    return `
      <section class="alert-stack reveal">
        ${alerts
          .map(
            (a) => `
          <div class="alert-banner ${esc(a.level)}">
            <div class="alert-banner-main">
              <strong>${iconMap[a.level] || "•"} ${esc(a.title)}</strong>
              <span style="opacity:0.86;">${esc(a.detail)}</span>
            </div>
            ${
              a.action_view
                ? `<button class="btn btn-secondary btn-xs" data-goto="${esc(a.action_view)}">${esc(a.action_label || "查看")}</button>`
                : ""
            }
          </div>`
          )
          .join("")}
      </section>
    `;
  }

  function renderDraftQueueCard() {
    const d = state.data;
    const queue = d.draft_queue || [];
    const pmeta = d.meta.platform_meta;

    // Platform counts in queue
    const byPlat = {};
    for (const item of queue) {
      byPlat[item.platform] = (byPlat[item.platform] || 0) + 1;
    }
    const platKeys = d.meta.platform_order.filter((p) => byPlat[p] > 0);
    if (state.draftPlatformFilter !== "all" && !byPlat[state.draftPlatformFilter]) {
      state.draftPlatformFilter = "all";
    }

    const filtered =
      state.draftPlatformFilter === "all"
        ? queue
        : queue.filter((x) => x.platform === state.draftPlatformFilter);

    const visible = state.draftExpanded ? filtered : filtered.slice(0, 6);
    const hasMore = filtered.length > 6;

    const rowsHtml =
      visible.length === 0
        ? `<div class="empty-state" style="padding:22px 12px;">
            <img src="/assets/brand/mascot/yiyan-cat-happy.svg" alt="已清空" class="mascot-sm" />
            <div>所有待手发草稿都已清空！</div>
          </div>`
        : visible
            .map(
              (item) => `
          <div class="draft-row">
            <div class="draft-row-main">
              <div class="draft-row-top">
                <span class="plat-dot" style="background:${esc(item.platform_color)};width:20px;height:20px;font-size:10.5px;">${esc(item.platform_short)}</span>
                <strong style="font-size:12.5px;">${esc(item.platform_label)}</strong>
                <span class="pill pill-${esc(item.status)}" style="font-size:10.5px;padding:1px 7px;">${esc(item.status_label)}</span>
                <span style="font-family:var(--font-mono);font-size:11px;color:var(--muted);">${esc(item.date)}</span>
                <span class="pill-col" style="font-size:10.5px;">${esc(item.column_name)}</span>
                ${!item.ai_labeled ? '<span class="pill pill-warn" style="font-size:10px;padding:1px 6px;">发前勾AI声明</span>' : ""}
              </div>
              <div class="draft-row-title" title="${esc(item.title)}">${esc(item.title)}</div>
            </div>
            <div class="draft-row-actions">
              <button class="btn btn-ghost btn-xs" data-copy-title="${esc(item.title)}">复制标题</button>
              ${
                item.content
                  ? `<button class="btn btn-ghost btn-xs" data-copy-doc-slug="${esc(item.slug)}" data-copy-doc-date="${esc(item.content.date)}" data-copy-doc-name="${esc(item.preferred_doc)}">复制正文</button>
                     <button class="btn btn-secondary btn-xs" data-open-topic="${esc(item.slug)}" data-open-tab="${esc(item.preferred_media_tab)}">${item.preferred_media_tab === "video" ? "视频" : "卡片"}</button>`
                  : ""
              }
              ${
                item.draft_url
                  ? `<a class="btn btn-secondary btn-xs" href="${esc(item.draft_url)}" target="_blank" rel="noopener">去草稿箱↗</a>`
                  : ""
              }
              <button class="btn btn-green-soft btn-xs" data-mark-pub-slug="${esc(item.slug)}" data-mark-pub-plat="${esc(item.platform)}">✓ 我已手发</button>
            </div>
          </div>`
            )
            .join("");

    return `
      <section class="card">
        <div class="card-head" style="margin-bottom:10px;">
          <div>
            <h2 class="card-title">待手发草稿工作台 <span class="pill pill-draft">${queue.length}</span></h2>
            <div class="card-sub">一键复制标题/正文、打开物料或跳转平台草稿箱，发完点「我已手发」即时同步状态</div>
          </div>
          ${
            hasMore
              ? `<button class="btn btn-ghost btn-xs" id="toggleDraftExpandBtn">${state.draftExpanded ? "收起" : `展开全部 (${filtered.length})`}</button>`
              : ""
          }
        </div>
        ${
          platKeys.length > 0
            ? `<div class="chip-group" style="margin-bottom:12px;flex-wrap:wrap;">
                <button class="chip ${state.draftPlatformFilter === "all" ? "active" : ""}" data-dplat="all">全部 (${queue.length})</button>
                ${platKeys
                  .map(
                    (p) =>
                      `<button class="chip ${state.draftPlatformFilter === p ? "active" : ""}" data-dplat="${esc(p)}">${esc(pmeta[p].label)} (${byPlat[p]})</button>`
                  )
                  .join("")}
              </div>`
            : ""
        }
        <div class="draft-queue-list">${rowsHtml}</div>
      </section>
    `;
  }

  function renderOverview() {
    const d = state.data;
    const s = d.summary;
    const hb = d.heartbeat;
    const latestTopic = d.matrix[0];
    const todayStr = d.meta.today;
    const isLatestToday = latestTopic && latestTopic.date === todayStr;

    const alertsHtml = renderHealthAlerts();

    const heroHtml = latestTopic
      ? `
      <section class="hero-banner reveal">
        <div class="hero-left">
          <div class="hero-kicker">
            <span>${isLatestToday ? "● 今日主稿已落盘" : "● 最近一期成品"}</span>
            <span>·</span>
            <span>${esc(latestTopic.date)}</span>
            <span>·</span>
            <span>${esc(latestTopic.column_name)}</span>
            ${latestTopic.predicted_score ? `<span>· 预测分 ${latestTopic.predicted_score}</span>` : ""}
          </div>
          <h2 class="hero-title">${esc(latestTopic.title)}</h2>
          <div class="hero-pills">
            <span class="hero-pill">已发 <strong>${latestTopic.totals.published}</strong></span>
            <span class="hero-pill">已定时 <strong>${latestTopic.totals.scheduled}</strong></span>
            <span class="hero-pill">草稿待发 <strong>${latestTopic.totals.draft}</strong></span>
            <span class="hero-pill">飞书转手机 <strong>${latestTopic.totals.handoff}</strong></span>
            ${latestTopic.totals.restricted ? `<span class="hero-pill">异常 <strong>${latestTopic.totals.restricted}</strong></span>` : ""}
          </div>
        </div>
        <div class="hero-right">
          ${latestTopic.content ? `<button class="btn btn-accent" data-open-topic="${esc(latestTopic.slug)}">预览图文 &amp; 视频物料 →</button>` : ""}
          <button class="btn btn-secondary" data-goto="matrix">看完整发布矩阵</button>
        </div>
      </section>`
      : "";

    const kpiHtml = `
      <section class="kpi-grid reveal" style="animation-delay:0.04s">
        <div class="kpi-card ${s.behind_accounts_count > 0 ? "red" : "cocoa"}">
          <div class="kpi-label"><span>全网累计粉丝</span><span>${s.behind_accounts_count > 0 ? `${s.behind_accounts_count} 端落后曲线` : `${s.active_accounts}/${s.total_accounts} 端在跑`}</span></div>
          <div class="kpi-value">${fmtNum(s.total_followers)}</div>
          <div class="kpi-sub">目标：单平台冲刺 100,000 粉</div>
        </div>
        <div class="kpi-card green">
          <div class="kpi-label"><span>累计阅读 / 播放</span><span>${s.life_ai_topics} 期主盘</span></div>
          <div class="kpi-value">${fmtNum(s.total_views)}</div>
          <div class="kpi-sub">life_ai 主盘 ${fmtNum(s.life_ai_views)} · 互动 ${fmtNum(s.total_engagement)}</div>
        </div>
        <div class="kpi-card ${s.pending_human_actions_count > 0 ? "red" : ""}">
          <div class="kpi-label"><span>真人待办 / 待手发</span><span>草稿队列 ${s.draft_queue_count || 0}</span></div>
          <div class="kpi-value">${s.pending_human_actions_count}</div>
          <div class="kpi-sub">待处理告警 ${s.pending_human_actions_count} · 近 5 期草稿 ${s.recent_drafts}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label"><span>选题弹药库</span><span>优先级 ① + ④</span></div>
          <div class="kpi-value">${s.real_sparks_count + s.open_pool_count}</div>
          <div class="kpi-sub">一手灵感 ${s.real_sparks_count} 条 · 候选池有效 ${s.open_pool_count} 条</div>
        </div>
      </section>
    `;

    // Account matrix cards
    const accountCards = hb.accounts
      .map((a) => {
        const isPaused = a.status === "paused";
        const isBehind = !isPaused && (a.curve_status === "behind" || (a.pivot_level || 0) >= 1);
        const hasRisk = (a.risk_incidents || 0) > 0 || a.needs_human_login;
        const primaryUrl = a.urls.draft_url || a.urls.publish_url || a.urls.manage_url || a.urls.login_url;
        const statsUrl = a.urls.stats_url || a.urls.manage_url || a.urls.login_url;
        const needsHumanQuota = a.platform === "xiaohongshu" || a.platform === "douyin";

        let badgeClass = "pill-published";
        let badgeText = `L${a.pivot_level || 0}`;
        if (isPaused) {
          badgeClass = "pill-paused";
          badgeText = "已暂停";
        } else if (a.needs_human_login) {
          badgeClass = "pill-warn";
          badgeText = "需登录";
        } else if (isBehind) {
          badgeClass = (a.pivot_level || 0) >= 2 ? "pill-warn" : "pill-behind";
          badgeText = `L${a.pivot_level || 1}·落后${a.weeks_behind || 1}w`;
        }

        return `
        <div class="acc-card ${isPaused ? "paused" : ""} ${hasRisk && !isPaused ? "has-risk" : isBehind ? "behind" : ""}">
          <div>
            <div class="acc-top">
              <div class="acc-id">
                <span class="plat-dot" style="background:${esc(a.color)}">${esc(a.short)}</span>
                <div class="acc-name">${esc(a.label)}</div>
              </div>
              <span class="pill ${badgeClass}" title="${isBehind ? `落后曲线 ${a.weeks_behind || 1} 周 · Pivot L${a.pivot_level || 1}` : "曲线状态正常"}">
                ${badgeText}
              </span>
            </div>
            <div class="acc-kind" style="margin-top:4px;">D${a.days_running} · ${esc(a.publish_mode_label)}</div>
          </div>

          <div class="acc-followers-row">
            <div class="acc-followers">${fmtNum(a.followers)}<small>粉</small></div>
            <div class="acc-curve-txt" title="70% 考核达标线 ${fmtNum(a.curve_pass_target)} / 线性曲线 ${fmtNum(a.ref_curve_target)}">达标 ${fmtNum(a.curve_pass_target)} / ${fmtNum(a.ref_curve_target)}</div>
          </div>
          <div class="progress-track" title="相对 D${a.days_running} 线性曲线进度 ${a.curve_progress_pct}%（黑线为 70% 考核达标线 ${fmtNum(a.curve_pass_target)} 粉）">
            <div class="progress-fill ${isBehind ? "behind" : ""}" style="width:${Math.max(2, a.curve_progress_pct)}%"></div>
            ${a.ref_curve_target > 0 ? `<span class="progress-pass-mark" style="left:70%" title="70% 达标线：${fmtNum(a.curve_pass_target)} 粉"></span>` : ""}
          </div>

          <div class="acc-metrics">
            <span>曝光/播 <strong>${fmtNum(a.stats.total_views)}</strong></span>
            <span>已发 <strong>${a.stats.published}</strong></span>
            ${a.stats.draft > 0 ? `<span style="color:var(--accent-dark)">草稿 <strong>${a.stats.draft}</strong></span>` : ""}
            ${a.risk_incidents > 0 ? `<span style="color:var(--red)">风控 <strong>${a.risk_incidents}</strong></span>` : ""}
          </div>

          <div class="acc-footer">
            <div class="acc-links">
              ${primaryUrl ? `<a href="${esc(primaryUrl)}" target="_blank" rel="noopener">后台↗</a>` : ""}
              ${statsUrl && statsUrl !== primaryUrl ? `<a href="${esc(statsUrl)}" target="_blank" rel="noopener">数据↗</a>` : ""}
            </div>
            <div style="display:flex;gap:4px;align-items:center;">
              ${
                needsHumanQuota
                  ? `<button class="btn btn-secondary btn-xs" data-inc-human-post="${esc(a.platform)}" data-current="${a.human_posts_this_week || 0}" title="记录本周真人手机实拍日常（合规要求 ≥2 条/周）">实拍 ${a.human_posts_this_week || 0}/2 +1</button>`
                  : ""
              }
              ${
                a.needs_human_login
                  ? `<button class="btn btn-green-soft btn-xs" data-clear-login="${esc(a.platform)}">已重登</button>`
                  : ""
              }
            </div>
          </div>
        </div>`;
      })
      .join("");

    // Pending human actions
    const actionsHtml =
      hb.pending_human_actions.length > 0
        ? hb.pending_human_actions
            .map(
              (act, idx) => `
          <div class="action-item">
            <div class="action-text">${esc(act)}</div>
            <button class="btn btn-green-soft btn-xs" data-resolve-action="${idx}">✓ 已处理</button>
          </div>`
            )
            .join("")
        : `<div class="empty-state" style="padding:24px 12px;">
            <img src="/assets/brand/mascot/yiyan-cat-happy.svg" alt="清空" class="mascot-sm" />
            <div>所有真人待办已清零，轻松收工！</div>
          </div>`;

    const resolvedListHtml =
      state.showResolvedActions && hb.resolved_actions.length > 0
        ? `<div class="action-list" style="margin-top:10px;">
            ${hb.resolved_actions
              .map(
                (r) => `
              <div class="action-item resolved">
                <div class="action-text">
                  <div style="font-size:11px;font-family:var(--font-mono);color:var(--muted);margin-bottom:2px;">已处理 · ${esc(fmtShortTime(r.ts))}</div>
                  ${esc(r.text)}
                </div>
                <button class="btn btn-ghost btn-xs" data-restore-ts="${esc(r.ts)}" data-restore-text="${esc(r.text)}">撤销</button>
              </div>`
              )
              .join("")}
          </div>`
        : "";

    // Recent sparks preview
    const realSparks = d.sparks.active.filter((x) => !x.is_example);
    const sparksPreviewHtml =
      realSparks.length > 0
        ? realSparks
            .slice(0, 3)
            .map((sp) => `<div class="spark-card"><div style="font-size:13px;">${esc(sp.text)}</div></div>`)
            .join("")
        : `<div style="font-size:12.5px;color:var(--muted);padding:6px 0;">当前待写池为空（仅含示例占位）。随时在下方丢一条真实吐槽或踩坑，明天 08:15 自动优先写！</div>`;

    const gachaCalloutHtml = (() => {
      const gs = state.gacha?.summary || {};
      const doneReady = gs.done_ready ?? s.gacha_done_count ?? 0;
      const rendering = gs.rendering ?? s.gacha_rendering_count ?? 0;
      const pending = gs.pending ?? s.gacha_pending_count ?? 0;
      const approved = gs.approved ?? s.gacha_approved_count ?? 0;
      if (doneReady + rendering + pending + approved === 0) return "";
      return `
        <section class="gacha-banner-callout reveal">
          <div>
            <strong style="font-size:14.5px;color:var(--ink-strong);">🎴 4080S 抽卡选片台：</strong>
            <span style="font-size:13px;color:var(--ink);">
              ${doneReady > 0 ? `<strong style="color:var(--red);">${doneReady} 支新成片等你抽卡选版</strong> · ` : ""}
              渲染中 <strong>${rendering}</strong> · 排队中 <strong>${pending}</strong> · 已中选待发 <strong>${approved}</strong>
            </span>
          </div>
          <button class="btn btn-primary btn-sm" data-goto="gacha">打开抽卡选片台 →</button>
        </section>
      `;
    })();

    return `
      ${alertsHtml}
      ${gachaCalloutHtml}
      ${heroHtml}
      ${kpiHtml}
      <div class="overview-grid reveal" style="animation-delay:0.08s">
        <div class="stack">
          <section class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">9 平台账号矩阵与增长进度</h2>
                <div class="card-sub">依据 10W+ 增长曲线对照 · 进度条黑线为 70% 考核达标线</div>
              </div>
              <button class="btn btn-ghost btn-sm" data-goto="analytics">看 L1 诊断 →</button>
            </div>
            <div class="account-grid">${accountCards}</div>
          </section>

          ${renderDraftQueueCard()}

          <section class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">最近 5 期跨端分发快览</h2>
                <div class="card-sub">点击任意行打开图文卡片、MP4 视频与各端文案预览抽屉</div>
              </div>
              <button class="btn btn-ghost btn-sm" data-goto="matrix">全部 ${d.matrix.length} 期 →</button>
            </div>
            ${renderCompactMatrixTable(d.matrix.slice(0, 5))}
          </section>
        </div>

        <div class="stack">
          <section class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">真人待办台 <span class="pill pill-warn">${hb.pending_human_actions.length}</span></h2>
                <div class="card-sub">来自 state/heartbeat.json · 勾选后自动归档</div>
              </div>
              ${
                hb.resolved_actions.length > 0
                  ? `<button class="btn btn-ghost btn-xs" id="toggleResolvedBtn">${state.showResolvedActions ? "隐藏已处理" : `已处理 (${hb.resolved_actions.length})`}</button>`
                  : ""
              }
            </div>
            <div class="action-list">${actionsHtml}</div>
            <form class="inline-add-row" id="inlineAddActionForm">
              <input class="text-input" id="inlineActionInput" placeholder="补充一条人工待办提醒…" />
              <button class="btn btn-secondary btn-sm" type="submit">+ 添加</button>
            </form>
            ${resolvedListHtml}
          </section>

          <section class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">一手灵感速记 <span class="pill pill-col">优先级 ①</span></h2>
                <div class="card-sub">直写 inbox/my_sparks.md · 次日 08:15 优先排产</div>
              </div>
              <button class="btn btn-ghost btn-xs" data-goto="topics">管理灵感池 →</button>
            </div>
            <form id="overviewSparkForm" style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px;">
              <textarea id="overviewSparkInput" rows="3" placeholder="随手记 1~3 句真实生活踩坑、对比实测或吐槽…"></textarea>
              <div style="display:flex;justify-content:flex-end;">
                <button class="btn btn-primary btn-sm" type="submit">✦ 写入明日最高优灵感</button>
              </div>
            </form>
            <div style="display:flex;flex-direction:column;gap:8px;">${sparksPreviewHtml}</div>
          </section>
        </div>
      </div>
    `;
  }

  function renderCompactMatrixTable(rows) {
    const platforms = state.data.meta.platform_order;
    const pmeta = state.data.meta.platform_meta;
    return `
      <div style="overflow-x:auto;">
        <table class="data-table compact-matrix">
          <thead>
            <tr>
              <th>日期 / 选题</th>
              ${platforms.map((p) => `<th style="text-align:center;width:30px;">${esc(pmeta[p].short)}</th>`).join("")}
              <th class="num" style="white-space:nowrap;">播/阅</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map((m) => {
                const cells = platforms
                  .map((p) => {
                    const c = m.platforms[p];
                    if (!c) return `<td style="text-align:center;color:var(--muted-light);">·</td>`;
                    const shortMap = { published: "发", scheduled: "定", draft: "草", handoff: "机", postponed: "延", restricted: "限", skipped: "·" };
                    return `<td style="text-align:center;"><span class="pill pill-${esc(c.status)}" style="padding:1px 5px;font-size:11px;" title="${esc(pmeta[p].label)}：${esc(c.status_label)}${c.views ? ` (${c.views})` : ""}">${shortMap[c.status] || "·"}</span></td>`;
                  })
                  .join("");
                return `
                  <tr style="cursor:pointer;" data-open-topic="${esc(m.slug)}">
                    <td>
                      <div style="font-weight:700;color:var(--ink-strong);max-width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(m.title)}</div>
                      <div style="font-size:11px;font-family:var(--font-mono);color:var(--muted);">${esc(m.date)} · ${esc(m.column_name)}</div>
                    </td>
                    ${cells}
                    <td class="num"><strong>${fmtNum(m.totals.views)}</strong></td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  // ── VIEW 2: PUBLISHING MATRIX ────────────────────────────────────────────

  function renderMatrix() {
    const d = state.data;
    const platforms = d.meta.platform_order;
    const pmeta = d.meta.platform_meta;

    const filtered = d.matrix.filter((m) => {
      if (state.matrixNiche !== "all" && m.niche_id !== state.matrixNiche) return false;
      if (state.matrixColumn !== "all" && m.column_id !== state.matrixColumn) return false;
      if (state.matrixStatus === "draft" && m.totals.draft === 0) return false;
      if (state.matrixStatus === "restricted" && m.totals.restricted === 0) return false;
      if (state.matrixStatus === "has_content" && !m.content) return false;
      if (state.matrixQuery) {
        const q = state.matrixQuery.toLowerCase();
        const hay = `${m.title} ${m.slug} ${m.date} ${m.column_name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const lifeCols = ["pet_work", "pet_daily", "pet_festival", "pet_awake", "life_ai_truth", "life_ai_use", "life_ai_series", "life_ai_hot", "life_ai_roundup"];

    return `
      <div class="filter-bar reveal">
        <div class="filter-group">
          <div class="chip-group">
            <button class="chip ${state.matrixNiche === "all" ? "active" : ""}" data-mniche="all">全部 (${d.matrix.length})</button>
            <button class="chip ${state.matrixNiche === "pet_life" ? "active" : ""}" data-mniche="pet_life">噗噗和糯米 (${d.summary.pet_life_topics || 0})</button>
            <button class="chip ${state.matrixNiche === "life_ai" ? "active" : ""}" data-mniche="life_ai">旧 life_ai (${d.summary.life_ai_topics})</button>
            <button class="chip ${state.matrixNiche === "aip" ? "active" : ""}" data-mniche="aip">旧 aip (${d.matrix.length - d.summary.life_ai_topics - (d.summary.pet_life_topics || 0)})</button>
          </div>
          <select class="select-input" id="matrixColSelect" style="width:auto;min-width:170px;">
            <option value="all">全部栏目</option>
            ${lifeCols
              .map(
                (cid) =>
                  `<option value="${cid}" ${state.matrixColumn === cid ? "selected" : ""}>${esc(d.meta.columns[cid]?.name || cid)}</option>`
              )
              .join("")}
          </select>
          <div class="chip-group">
            <button class="chip ${state.matrixStatus === "all" ? "active" : ""}" data-mstatus="all">全部状态</button>
            <button class="chip ${state.matrixStatus === "draft" ? "active" : ""}" data-mstatus="draft">含草稿待发</button>
            <button class="chip ${state.matrixStatus === "restricted" ? "active" : ""}" data-mstatus="restricted">含限流异常</button>
            <button class="chip ${state.matrixStatus === "has_content" ? "active" : ""}" data-mstatus="has_content">有本地物料</button>
          </div>
        </div>
        <div class="filter-group">
          <input class="text-input" id="matrixSearchInput" style="width:220px;" placeholder="搜索标题 / slug / 日期…" value="${esc(state.matrixQuery)}" />
        </div>
      </div>

      <div class="matrix-wrap reveal" style="animation-delay:0.05s">
        <table class="matrix-table">
          <thead>
            <tr>
              <th class="col-topic">日期 · 选题 · 栏目（共 ${filtered.length} 期）</th>
              ${platforms
                .map(
                  (p) =>
                    `<th><span style="display:inline-flex;align-items:center;gap:4px;"><span style="width:8px;height:8px;border-radius:50%;background:${pmeta[p].color};"></span>${esc(pmeta[p].label)}</span></th>`
                )
                .join("")}
              <th>汇总</th>
            </tr>
          </thead>
          <tbody>
            ${
              filtered.length === 0
                ? `<tr><td colspan="${platforms.length + 2}" style="padding:36px;color:var(--muted);">没有符合当前筛选条件的选题记录</td></tr>`
                : filtered
                    .map((m) => {
                      const cells = platforms
                        .map((p) => {
                          const c = m.platforms[p];
                          if (!c) return `<td><span style="color:var(--muted-light);">—</span></td>`;
                          let sub = "";
                          if (c.status === "scheduled" && c.scheduled_at) {
                            sub = c.scheduled_at.slice(11, 16) || c.scheduled_at.slice(5, 10);
                          } else if (c.has_metrics) {
                            sub = c.latest_checkpoint + (c.engagement > 0 ? ` · 互${c.engagement}` : "");
                          } else if (c.published_at) {
                            sub = c.published_at.slice(11, 16) || "已发";
                          }
                          return `
                            <td>
                              <div class="mcell">
                                <span class="pill pill-${esc(c.status)}">${esc(c.status_label)}</span>
                                ${c.has_metrics ? `<span class="mcell-metric">${fmtNum(c.views)}${p === "xiaohongshu" && c.impressions !== null ? `/${fmtNum(c.impressions)}曝` : ""}</span>` : ""}
                                ${sub ? `<span class="mcell-sub">${esc(sub)}</span>` : ""}
                              </div>
                            </td>`;
                        })
                        .join("");

                      return `
                        <tr data-open-topic="${esc(m.slug)}">
                          <td class="col-topic">
                            <div class="topic-cell-wrap">
                              ${
                                m.content?.cover_url
                                  ? `<img class="topic-thumb" src="${esc(m.content.cover_url)}" alt="" loading="lazy" />`
                                  : `<div class="topic-thumb" style="display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--muted);">${esc(m.date.slice(5))}</div>`
                              }
                              <div style="min-width:0;flex:1;">
                                <div class="topic-cell-title" title="${esc(m.title)}">${esc(m.title)}</div>
                                <div class="topic-cell-meta">
                                  <span>${esc(m.date)}</span>
                                  <span class="pill-col" style="background:${m.niche_id === "life_ai" ? "var(--accent-soft)" : "var(--stone-soft)"};color:${m.niche_id === "life_ai" ? "var(--accent-dark)" : "var(--muted)"};">${esc(m.column_name)}</span>
                                  ${m.series_episode ? `<span class="pill-ep">${esc(m.series_episode)}</span>` : ""}
                                  ${m.lane === "fast_lane" ? `<span class="pill-fast">快车道</span>` : ""}
                                  ${m.predicted_score ? `<span>分 ${m.predicted_score}</span>` : ""}
                                  ${m.content ? `<span style="color:var(--green);">● ${m.content.xhs_card_count}卡${m.content.has_video ? "·视频" : ""}</span>` : ""}
                                </div>
                              </div>
                            </div>
                          </td>
                          ${cells}
                          <td>
                            <div class="mcell">
                              <span class="mcell-metric" style="font-size:13px;">${fmtNum(m.totals.views)}</span>
                              <span class="mcell-sub">互动 ${fmtNum(m.totals.engagement)}</span>
                            </div>
                          </td>
                        </tr>`;
                    })
                    .join("")
            }
          </tbody>
        </table>
      </div>
    `;
  }

  // ── VIEW 3: ANALYTICS ────────────────────────────────────────────────────

  function renderAnalytics() {
    const d = state.data;
    const scope = state.analyticsScope;
    const scopedTopics = scope === "life_ai" ? d.matrix.filter((m) => m.niche_id === "life_ai") : d.matrix;

    // Build daily series for current scope
    const dailyMap = {};
    for (const m of scopedTopics) {
      if (!m.date) continue;
      const b = (dailyMap[m.date] ||= { date: m.date, topics: 0, views: 0, engagement: 0, published: 0, draft: 0, scheduled: 0 });
      b.topics += 1;
      b.views += m.totals.views;
      b.engagement += m.totals.engagement;
      b.published += m.totals.published;
      b.draft += m.totals.draft;
      b.scheduled += m.totals.scheduled;
    }
    const dailySeries = Object.keys(dailyMap)
      .sort()
      .map((k) => dailyMap[k]);

    // Per-platform aggregation for current scope
    const pmeta = d.meta.platform_meta;
    const platStats = d.meta.platform_order.map((p) => {
      const cells = scopedTopics.map((m) => m.platforms[p]).filter(Boolean);
      const measured = cells.filter((c) => c.has_metrics);
      const views = measured.reduce((acc, c) => acc + c.views, 0);
      const eng = measured.reduce((acc, c) => acc + c.engagement, 0);
      const maxV = measured.reduce((mx, c) => Math.max(mx, c.views), 0);
      const bounces = measured.map((c) => c.parsed_metrics?.bounce_2s_pct).filter((v) => v !== undefined);
      const ctrs = measured.map((c) => c.parsed_metrics?.ctr_pct).filter((v) => v !== undefined);
      const comps = measured.map((c) => c.parsed_metrics?.completion_pct).filter((v) => v !== undefined);
      const acc = d.heartbeat.accounts.find((a) => a.platform === p);
      return {
        platform: p,
        label: pmeta[p].label,
        color: pmeta[p].color,
        followers: acc?.followers ?? 0,
        slots: cells.length,
        measured: measured.length,
        views,
        avgViews: measured.length ? (views / measured.length).toFixed(1) : "—",
        maxViews: maxV,
        engagement: eng,
        extra:
          bounces.length
            ? `2s跳出 ${(bounces.reduce((a, b) => a + b, 0) / bounces.length).toFixed(1)}% · 完播 ${comps.length ? (comps.reduce((a, b) => a + b, 0) / comps.length).toFixed(1) + "%" : "—"}`
            : ctrs.length
            ? `封面CTR ${(ctrs.reduce((a, b) => a + b, 0) / ctrs.length).toFixed(1)}%`
            : "—",
      };
    });

    const topPieces = d.analytics.top_pieces.filter((x) => scope === "all" || x.niche_id === "life_ai").slice(0, 12);
    const growthRows = d.analytics.checkpoint_growth.filter((x) => scope === "all" || x.niche_id === "life_ai").slice(0, 12);
    const videoRetRows = (d.analytics.video_retention || []).filter((x) => scope === "all" || x.niche_id === "life_ai");
    const abData = (d.analytics.ab_summary || {})[scope] || {};
    const scoreRows = (d.analytics.score_points || []).filter((x) => scope === "all" || x.niche_id === "life_ai");

    return `
      <div class="filter-bar reveal">
        <div class="filter-group">
          <div class="chip-group">
            <button class="chip ${scope === "life_ai" ? "active" : ""}" data-ascope="life_ai">仅看 life_ai 主盘（防旧数据干扰）</button>
            <button class="chip ${scope === "all" ? "active" : ""}" data-ascope="all">全量历史（含早期 aip）</button>
          </div>
        </div>
        <span style="font-size:12px;color:var(--muted);">口径：按每篇各平台最新数据快照去重聚合（避免 initial / 24h / 72h / 7d 重复累加）</span>
      </div>

      <div class="analytics-grid reveal" style="animation-delay:0.05s">
        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">Pivot L1 · 短视频前 2 秒留存诊断（抖音）</h2>
              <div class="card-sub">柱状 = 播放量 · 红线 = 2s 跳出率（越低越好，目标 &lt;35%）· 绿标 = 完播率 · 点击任意柱可预览视频</div>
            </div>
          </div>
          <div class="chart-box">${buildVideoRetentionSvg(videoRetRows)}</div>
        </section>

        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">Pivot L1 · A/B 包装赛马（标题 &amp; 封面）</h2>
              <div class="card-sub">提取自 ledger.csv 的 title:A/B 与 cover:A/B 标签 · 单组样本 &lt;5 时仅观察不锁死胜者</div>
            </div>
          </div>
          ${renderAbCompare(abData)}
        </section>

        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">预测分校准（predicted_score vs 实际跨端播/阅）</h2>
              <div class="card-sub">用于周复盘校准 config/sources.yaml 打分权重（累计 ≥10 篇 7d 样本后启动调权）· 点击气泡看该期物料</div>
            </div>
          </div>
          ${buildScoreCalibrationBlock(scoreRows)}
        </section>

        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">每日内容产出与累计播放/阅读</h2>
              <div class="card-sub">柱状高度为该日选题截至目前的跨端总阅读/播放量，顶部数字标明当日产出与已发/草稿数</div>
            </div>
          </div>
          <div class="chart-box">${buildDailyBarSvg(dailySeries)}</div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">各平台数据横向对比</h2>
              <div class="card-sub">识别当前流量主阵地与待优化漏斗</div>
            </div>
          </div>
          <div class="chart-box" style="margin-bottom:14px;">${buildPlatformBarSvg(platStats)}</div>
          <div style="overflow-x:auto;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>平台</th>
                  <th class="num">有数篇</th>
                  <th class="num">总播/阅</th>
                  <th class="num">篇均</th>
                  <th class="num">互动</th>
                  <th>诊断指标</th>
                </tr>
              </thead>
              <tbody>
                ${platStats
                  .map(
                    (p) => `
                  <tr>
                    <td><span style="display:inline-flex;align-items:center;gap:6px;font-weight:600;"><span style="width:8px;height:8px;border-radius:50%;background:${p.color};"></span>${esc(p.label)}</span></td>
                    <td class="num">${p.measured}/${p.slots}</td>
                    <td class="num"><strong>${fmtNum(p.views)}</strong></td>
                    <td class="num">${p.avgViews}</td>
                    <td class="num">${p.engagement}</td>
                    <td style="font-size:11.5px;color:var(--muted);">${esc(p.extra)}</td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">life_ai 四大主栏目赛马进度</h2>
              <div class="card-sub">策略目标配比（35/30/25/10）vs 实际已产配比 · 单组满 5 条解锁自动调权</div>
            </div>
          </div>
          <div>
            ${d.analytics.column_summary
              .map(
                (col) => `
              <div class="race-row">
                <div class="race-top">
                  <div style="display:flex;align-items:center;gap:7px;">
                    <span style="width:10px;height:10px;border-radius:3px;background:${col.color};"></span>
                    <strong style="font-size:13.5px;">${esc(col.name)}</strong>
                    <span class="pill ${col.topic_count >= 5 ? "pill-published" : "pill-postponed"}" style="font-size:10.5px;">
                      ${col.topic_count} 期${col.topic_count < 5 ? "·小样本" : "·可调权"}
                    </span>
                  </div>
                  <span style="font-family:var(--font-mono);font-size:12px;">
                    篇均 <strong>${fmtNum(col.avg_views)}</strong> · 互动 ${col.total_engagement}
                  </span>
                </div>
                <div class="race-bars">
                  <div class="race-bar-line">
                    <span style="width:44px;">实际</span>
                    <div class="race-bar-track"><div class="race-bar-fill" style="width:${Math.min(100, col.actual_share)}%;background:${col.color};"></div></div>
                    <span style="width:42px;text-align:right;">${col.actual_share}%</span>
                  </div>
                  <div class="race-bar-line">
                    <span style="width:44px;">目标</span>
                    <div class="race-bar-track"><div class="race-bar-fill" style="width:${Math.min(100, col.target_share)}%;background:#D8CCB4;"></div></div>
                    <span style="width:42px;text-align:right;">${col.target_share}%</span>
                  </div>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">单篇高光榜 Top 12</h2>
              <div class="card-sub">点击任意行查看该期物料与完整复盘</div>
            </div>
          </div>
          <div style="overflow-x:auto;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>平台 / 标题</th>
                  <th class="num">播/阅</th>
                  <th class="num">互动</th>
                  <th>节点</th>
                </tr>
              </thead>
              <tbody>
                ${
                  topPieces.length === 0
                    ? `<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:24px;">暂无已回流数据快照</td></tr>`
                    : topPieces
                        .map(
                          (item) => `
                      <tr style="cursor:pointer;" data-open-topic="${esc(item.slug)}">
                        <td>
                          <div style="display:flex;align-items:center;gap:6px;">
                            <span class="pill" style="background:${item.platform_color}18;color:${item.platform_color};padding:1px 6px;font-size:11px;">${esc(item.platform_label)}</span>
                            <span style="font-weight:600;max-width:260px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(item.title)}</span>
                          </div>
                          <div style="font-size:11px;color:var(--muted);font-family:var(--font-mono);margin-top:2px;">${esc(item.date)}${item.avg_read_or_watch ? ` · ${esc(item.avg_read_or_watch)}` : ""}</div>
                        </td>
                        <td class="num"><strong>${fmtNum(item.views)}</strong></td>
                        <td class="num">${item.engagement}</td>
                        <td><span class="pill pill-postponed" style="font-family:var(--font-mono);">${esc(item.checkpoint)}</span></td>
                      </tr>`
                        )
                        .join("")
                }
              </tbody>
            </table>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">24h → 72h → 7d 长尾增量追踪</h2>
              <div class="card-sub">判断内容是否有搜索/推荐长尾后劲</div>
            </div>
          </div>
          <div style="overflow-x:auto;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>平台 / 标题</th>
                  <th class="num">24h</th>
                  <th class="num">72h</th>
                  <th class="num">7d</th>
                  <th class="num">后劲增量</th>
                </tr>
              </thead>
              <tbody>
                ${
                  growthRows.length === 0
                    ? `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:24px;">暂无多节点对比样本</td></tr>`
                    : growthRows
                        .map(
                          (g) => `
                      <tr style="cursor:pointer;" data-open-topic="${esc(g.slug)}">
                        <td>
                          <div style="font-weight:600;max-width:230px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">[${esc(g.platform_label)}] ${esc(g.title)}</div>
                          <div style="font-size:11px;color:var(--muted);font-family:var(--font-mono);">${esc(g.date)}</div>
                        </td>
                        <td class="num">${fmtNum(g.v24)}</td>
                        <td class="num">${g.v72 !== null && g.v72 !== undefined ? fmtNum(g.v72) : "—"}</td>
                        <td class="num">${g.v7d !== null && g.v7d !== undefined ? fmtNum(g.v7d) : "—"}</td>
                        <td class="num" style="color:${g.delta > 0 ? "var(--green)" : "var(--muted)"};font-weight:700;">${g.delta > 0 ? "+" : ""}${fmtNum(g.delta)}</td>
                      </tr>`
                        )
                        .join("")
                }
              </tbody>
            </table>
          </div>
        </section>

        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">全网总粉丝变化趋势</h2>
              <div class="card-sub">基于账本历史快照与 heartbeat.json 实时汇总</div>
            </div>
          </div>
          <div class="chart-box">${buildFollowerLineSvg(d.analytics.follower_timeline)}</div>
        </section>
      </div>
    `;
  }

  function buildDailyBarSvg(series) {
    if (!series.length) return '<div class="empty-state">暂无每日数据</div>';
    const w = Math.max(660, series.length * 76 + 80);
    const h = 230;
    const padL = 46, padR = 24, padT = 28, padB = 46;
    const chartW = w - padL - padR;
    const chartH = h - padT - padB;
    const maxV = Math.max(100, ...series.map((d) => d.views));
    const step = chartW / series.length;
    const barW = Math.min(38, step * 0.56);

    const gridLines = [0, 0.25, 0.5, 0.75, 1].map((r) => {
      const y = padT + chartH * (1 - r);
      const val = Math.round(maxV * r);
      return `
        <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#EFE7D6" stroke-dasharray="${r === 0 ? "" : "3,4"}" />
        <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${val}</text>
      `;
    });

    const bars = series.map((d, i) => {
      const cx = padL + step * i + step / 2;
      const bh = Math.max(d.views > 0 ? 4 : 0, (d.views / maxV) * chartH);
      const y = padT + chartH - bh;
      return `
        <g>
          <rect x="${cx - barW / 2}" y="${y}" width="${barW}" height="${bh}" rx="6" fill="${d.views > 0 ? "#F0B030" : "#EAE0CC"}">
            <title>${d.date}: ${d.topics}期选题 · 总播/阅 ${d.views} · 互动 ${d.engagement} · 已发${d.published}/定时${d.scheduled}/草稿${d.draft}</title>
          </rect>
          ${d.views > 0 ? `<text x="${cx}" y="${y - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#261D19" font-family="var(--font-mono)">${d.views}</text>` : ""}
          <text x="${cx}" y="${h - 24}" text-anchor="middle" font-size="11" fill="#3B2F2A" font-family="var(--font-mono)">${d.date.slice(5)}</text>
          <text x="${cx}" y="${h - 9}" text-anchor="middle" font-size="10" fill="#7A6A5F">${d.topics}期·发${d.published}</text>
        </g>
      `;
    });

    return `<svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="每日播放阅读柱状图">${gridLines.join("")}${bars.join("")}</svg>`;
  }

  function buildPlatformBarSvg(platStats) {
    const active = platStats.filter((p) => p.views > 0 || p.slots > 0);
    if (!active.length) return '<div class="empty-state">暂无平台数据</div>';
    const maxV = Math.max(50, ...active.map((p) => p.views));
    const rowH = 28;
    const w = 520;
    const h = active.length * rowH + 16;
    const labelW = 64;
    const valW = 54;
    const trackW = w - labelW - valW - 14;

    const rows = active.map((p, idx) => {
      const y = idx * rowH + 8;
      const bw = Math.max(p.views > 0 ? 4 : 0, (p.views / maxV) * trackW);
      return `
        <g>
          <text x="${labelW - 8}" y="${y + 15}" text-anchor="end" font-size="12" font-weight="600" fill="#3B2F2A">${esc(p.label)}</text>
          <rect x="${labelW}" y="${y + 4}" width="${trackW}" height="14" rx="7" fill="#F4EDE0" />
          <rect x="${labelW}" y="${y + 4}" width="${bw}" height="14" rx="7" fill="${p.color}" opacity="0.88" />
          <text x="${labelW + trackW + 8}" y="${y + 15}" font-size="11.5" font-weight="700" fill="#261D19" font-family="var(--font-mono)">${fmtNum(p.views)}</text>
        </g>
      `;
    });
    return `<svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="各平台总播放对比">${rows.join("")}</svg>`;
  }

  function buildFollowerLineSvg(timeline) {
    if (!timeline || timeline.length < 2) {
      return '<div class="empty-state" style="padding:24px;">粉丝快照点不足，待后续巡检积累更多日期点</div>';
    }
    const w = 780, h = 190;
    const padL = 46, padR = 26, padT = 24, padB = 34;
    const cw = w - padL - padR;
    const ch = h - padT - padB;
    const vals = timeline.map((t) => t.total);
    const minV = Math.max(0, Math.min(...vals) - 10);
    const maxV = Math.max(minV + 20, Math.max(...vals) + 10);

    const pts = timeline.map((t, i) => {
      const x = padL + (i / (timeline.length - 1)) * cw;
      const y = padT + ch - ((t.total - minV) / (maxV - minV)) * ch;
      return { x, y, ...t };
    });

    const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const areaPath = `${linePath} L${pts[pts.length - 1].x.toFixed(1)},${padT + ch} L${pts[0].x.toFixed(1)},${padT + ch} Z`;

    const yTicks = [0, 0.5, 1].map((r) => {
      const y = padT + ch * (1 - r);
      const val = Math.round(minV + (maxV - minV) * r);
      return `
        <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#EFE7D6" stroke-dasharray="3,4" />
        <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${val}</text>
      `;
    });

    const dots = pts.map(
      (p) => `
      <g>
        <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.5" fill="#261D19" stroke="#FFE29A" stroke-width="2">
          <title>${p.date}: 全网总粉 ${p.total}</title>
        </circle>
        <text x="${p.x.toFixed(1)}" y="${(p.y - 9).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#A85A0D" font-family="var(--font-mono)">${p.total}</text>
        <text x="${p.x.toFixed(1)}" y="${h - 10}" text-anchor="middle" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${p.date.slice(5)}</text>
      </g>`
    );

    return `
      <svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="全网总粉丝趋势图">
        <defs>
          <linearGradient id="creamGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#FFE29A" stop-opacity="0.65" />
            <stop offset="100%" stop-color="#FFE29A" stop-opacity="0.04" />
          </linearGradient>
        </defs>
        ${yTicks.join("")}
        <path d="${areaPath}" fill="url(#creamGrad)" />
        <path d="${linePath}" fill="none" stroke="#A85A0D" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" />
        ${dots.join("")}
      </svg>
    `;
  }

  function buildVideoRetentionSvg(rows) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="padding:24px;">当前范围暂无带 2s 跳出率/完播率的短视频快照</div>';
    }
    const w = Math.max(700, rows.length * 88 + 110);
    const h = 250;
    const padL = 48, padR = 52, padT = 30, padB = 54;
    const cw = w - padL - padR;
    const ch = h - padT - padB;
    const maxViews = Math.max(100, ...rows.map((r) => r.views || 0));
    const step = cw / rows.length;
    const barW = Math.min(34, step * 0.48);

    // Reference 35% bounce target dashed line
    const target35Y = padT + ch * (1 - 0.35);
    const leftTicks = [0, 0.5, 1].map((r) => {
      const y = padT + ch * (1 - r);
      return `
        <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#EFE7D6" stroke-dasharray="${r === 0 ? "" : "3,4"}" />
        <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${Math.round(maxViews * r)}</text>
        <text x="${w - padR + 8}" y="${y + 4}" text-anchor="start" font-size="10.5" fill="#C43C35" font-family="var(--font-mono)">${Math.round(r * 100)}%</text>
      `;
    });

    const pts = rows.map((r, i) => {
      const cx = padL + step * i + step / 2;
      const bh = Math.max(r.views > 0 ? 4 : 0, ((r.views || 0) / maxViews) * ch);
      const by = padT + ch - bh;
      const b2 = r.bounce_2s_pct;
      const ly = b2 !== null && b2 !== undefined ? padT + ch * (1 - Math.min(100, b2) / 100) : null;
      return { cx, bh, by, ly, ...r };
    });

    const linePts = pts.filter((p) => p.ly !== null);
    const linePath = linePts.map((p, i) => `${i === 0 ? "M" : "L"}${p.cx.toFixed(1)},${p.ly.toFixed(1)}`).join(" ");

    const barsHtml = pts.map((p) => {
      const isGoodBounce = p.bounce_2s_pct !== null && p.bounce_2s_pct !== undefined && p.bounce_2s_pct < 35;
      const shortTitle = (p.title || p.slug).slice(0, 7);
      return `
        <g style="cursor:pointer;" data-open-topic="${esc(p.slug)}" data-open-tab="video">
          <rect x="${(p.cx - barW / 2).toFixed(1)}" y="${p.by.toFixed(1)}" width="${barW}" height="${p.bh.toFixed(1)}" rx="6" fill="${isGoodBounce ? "#218358" : "#F0B030"}" opacity="0.88">
            <title>${esc(p.date)} ${esc(p.title)}&#10;播放: ${p.views} · 2s跳出: ${p.bounce_2s_pct ?? "—"}% · 完播: ${p.completion_pct ?? "—"}% · 标题:${p.title_variant || "?"}/封面:${p.cover_variant || "?"}</title>
          </rect>
          <text x="${p.cx.toFixed(1)}" y="${(p.by - 5).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#261D19" font-family="var(--font-mono)">${p.views}播</text>
          <text x="${p.cx.toFixed(1)}" y="${h - 32}" text-anchor="middle" font-size="10.5" fill="#3B2F2A" font-family="var(--font-mono)">${esc(p.date.slice(5))}</text>
          <text x="${p.cx.toFixed(1)}" y="${h - 18}" text-anchor="middle" font-size="10" fill="#7A6A5F">${esc(shortTitle)}</text>
          ${p.completion_pct > 0 ? `<text x="${p.cx.toFixed(1)}" y="${h - 4}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1E7A50" font-family="var(--font-mono)">完播${p.completion_pct}%</text>` : ""}
        </g>`;
    });

    const dotsHtml = linePts.map(
      (p) => `
      <g>
        <circle cx="${p.cx.toFixed(1)}" cy="${p.ly.toFixed(1)}" r="4.5" fill="${p.bounce_2s_pct < 35 ? "#1E7A50" : "#C43C35"}" stroke="#FFFBF2" stroke-width="2" />
        <text x="${p.cx.toFixed(1)}" y="${(p.ly - 9).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="${p.bounce_2s_pct < 35 ? "#145A39" : "#B42D26"}" paint-order="stroke" stroke="#FFFBF2" stroke-width="4" stroke-linejoin="round" font-family="var(--font-mono)">${p.bounce_2s_pct}%</text>
      </g>`
    );

    return `
      <svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="短视频2s跳出率与播放量诊断图">
        ${leftTicks.join("")}
        <line x1="${padL}" y1="${target35Y.toFixed(1)}" x2="${w - padR}" y2="${target35Y.toFixed(1)}" stroke="#218358" stroke-dasharray="4,4" opacity="0.65" />
        <text x="${padL + 6}" y="${(target35Y - 4).toFixed(1)}" font-size="10" fill="#1E7A50" font-family="var(--font-mono)">健康线: 2s跳出 &lt;35%</text>
        ${barsHtml.join("")}
        ${linePath ? `<path d="${linePath}" fill="none" stroke="#C43C35" stroke-width="2.2" stroke-linejoin="round" />` : ""}
        ${dotsHtml.join("")}
      </svg>
    `;
  }

  function renderAbCompare(abData) {
    const groups = [
      { key: "title", label: "标题钩子对比（title:A vs B）", desc: "A 偏直接痛点 / B 偏反问口语钩子" },
      { key: "cover", label: "封面构图对比（cover:A vs B）", desc: "A 信息卡片风 / B 真机实测截图+奶油黄顶栏" },
    ];
    return `
      <div class="ab-sections">
        ${groups
          .map((g) => {
            const pair = abData[g.key] || {};
            const a = pair.A || { topic_count: 0, measured_topics: 0, avg_topic_views: 0, total_engagement: 0 };
            const b = pair.B || { topic_count: 0, measured_topics: 0, avg_topic_views: 0, total_engagement: 0 };
            const enoughBoth = a.measured_topics >= 5 && b.measured_topics >= 5;
            const aWins = a.measured_topics > 0 && a.avg_topic_views >= b.avg_topic_views;
            const bWins = b.measured_topics > 0 && b.avg_topic_views > a.avg_topic_views;

            const renderBox = (v, label, isWin) => `
              <div class="ab-box ${isWin ? "winner" : ""}">
                <div class="ab-var">
                  <span>方案 ${label}</span>
                  <span class="pill ${v.measured_topics >= 5 ? "pill-published" : "pill-postponed"}" style="font-size:10px;padding:1px 6px;">${v.measured_topics} 期有数</span>
                </div>
                <div class="ab-big">${fmtNum(v.avg_topic_views)}<small style="font-family:var(--font-sans);font-size:11px;font-weight:500;color:var(--muted);margin-left:3px;">篇均播/阅</small></div>
                <div class="ab-meta">
                  总互动: ${v.total_engagement}<br/>
                  抖音2s跳出: ${v.avg_douyin_bounce_2s !== null && v.avg_douyin_bounce_2s !== undefined ? v.avg_douyin_bounce_2s + "%" : "—"}<br/>
                  抖音完播: ${v.avg_douyin_completion !== null && v.avg_douyin_completion !== undefined ? v.avg_douyin_completion + "%" : "—"}
                </div>
              </div>`;

            return `
              <div class="ab-group">
                <div class="ab-group-title">
                  <span>${esc(g.label)}</span>
                  <span class="pill ${enoughBoth ? "pill-published" : "pill-draft"}" style="font-size:10.5px;">${enoughBoth ? "可统计锁定" : "小样本观察中"}</span>
                </div>
                <div style="font-size:11.5px;color:var(--muted);margin:-6px 0 10px;">${esc(g.desc)}</div>
                <div class="ab-pair">
                  ${renderBox(a, "A", aWins)}
                  ${renderBox(b, "B", bWins)}
                </div>
              </div>`;
          })
          .join("")}
      </div>
    `;
  }

  function buildScoreCalibrationBlock(rows) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="padding:24px;">暂无带预测分的已测样本</div>';
    }
    const w = 780, h = 210;
    const padL = 52, padR = 28, padT = 22, padB = 34;
    const cw = w - padL - padR;
    const ch = h - padT - padB;
    const scores = rows.map((r) => r.predicted_score);
    const minS = Math.min(85, Math.min(...scores) - 1);
    const maxS = Math.max(96, Math.max(...scores) + 1);
    const maxV = Math.max(100, ...rows.map((r) => r.views || 0));

    const yGrid = [0, 0.5, 1].map((r) => {
      const y = padT + ch * (1 - r);
      return `
        <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#EFE7D6" stroke-dasharray="${r === 0 ? "" : "3,4"}" />
        <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${Math.round(maxV * r)}</text>
      `;
    });

    const xTicks = [];
    for (let s = Math.ceil(minS); s <= Math.floor(maxS); s += 2) {
      const x = padL + ((s - minS) / (maxS - minS)) * cw;
      xTicks.push(`
        <line x1="${x.toFixed(1)}" y1="${padT}" x2="${x.toFixed(1)}" y2="${padT + ch}" stroke="#F5EFE2" />
        <text x="${x.toFixed(1)}" y="${h - 10}" text-anchor="middle" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${s}分</text>
      `);
    }

    const bubbles = rows.map((r, idx) => {
      // Slight deterministic jitter when multiple topics share identical score
      const jitter = ((idx % 3) - 1) * 4;
      const x = padL + ((r.predicted_score - minS) / (maxS - minS)) * cw + jitter;
      const y = padT + ch - ((r.views || 0) / maxV) * ch;
      const radius = Math.min(12, 5.5 + Math.sqrt(r.engagement || 0) * 1.4);
      return `
        <g style="cursor:pointer;" data-open-topic="${esc(r.slug)}">
          <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${radius.toFixed(1)}" fill="${esc(r.column_color || "#A85A0D")}" fill-opacity="0.78" stroke="#261D19" stroke-width="1.2">
            <title>${esc(r.date)} ${esc(r.title)}&#10;预测分: ${r.predicted_score} · 跨端播/阅: ${r.views} · 互动: ${r.engagement} · 栏目: ${esc(r.column_name)}</title>
          </circle>
          ${r.views >= maxV * 0.45 ? `<text x="${x.toFixed(1)}" y="${(y - radius - 4).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="700" fill="#261D19">${esc(r.title.slice(0, 8))} (${r.views})</text>` : ""}
        </g>`;
    });

    const bucketDefs = [
      { label: "高分组 (≥93分)", items: rows.filter((r) => r.predicted_score >= 93) },
      { label: "中分组 (90–92分)", items: rows.filter((r) => r.predicted_score >= 90 && r.predicted_score <= 92) },
      { label: "常规组 (<90分)", items: rows.filter((r) => r.predicted_score < 90) },
    ];
    const bucketsHtml = bucketDefs
      .map((b) => {
        const avg = b.items.length ? Math.round(b.items.reduce((acc, x) => acc + x.views, 0) / b.items.length) : 0;
        const eng = b.items.reduce((acc, x) => acc + x.engagement, 0);
        return `
          <div class="score-bucket">
            <div class="score-bucket-label">${esc(b.label)} · ${b.items.length} 期</div>
            <div class="score-bucket-val">${b.items.length ? fmtNum(avg) : "—"}</div>
            <div style="font-size:11px;color:var(--muted);">篇均播/阅 · 总互动 ${eng}</div>
          </div>`;
      })
      .join("");

    return `
      <div class="chart-box">
        <svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="预测分与实际播阅散点图">
          ${yGrid.join("")}
          ${xTicks.join("")}
          ${bubbles.join("")}
        </svg>
      </div>
      <div class="score-buckets">${bucketsHtml}</div>
    `;
  }

  // ── VIEW 4: TOPICS & SPARKS ──────────────────────────────────────────────

  function renderTopics() {
    const d = state.data;
    const counts = { all: d.topic_pool.length, open: 0, consumed: 0, expired: 0, dismissed: 0 };
    for (const item of d.topic_pool) {
      if (counts[item.effective_state] !== undefined) counts[item.effective_state]++;
    }

    const filteredPool = d.topic_pool.filter((x) => state.poolFilter === "all" || x.effective_state === state.poolFilter);
    const sourceLabel = {
      calendar_hook: "📅 节点日历",
      radar_medium: "📡 热榜雷达",
      manual_dashboard: "✍ 后台录入",
      archived_rewrite_candidate: "♻ 旧题改写",
    };

    const sparksHtml =
      d.sparks.active.length > 0
        ? d.sparks.active
            .map(
              (sp) => `
          <div class="spark-card ${sp.is_example ? "example" : ""}">
            <div style="display:flex;align-items:center;gap:6px;">
              ${sp.is_example ? '<span class="pill pill-postponed">示例占位</span>' : '<span class="pill pill-draft">★ 待写 · 优先级①</span>'}
            </div>
            <div style="font-size:13.5px;color:var(--ink-strong);line-height:1.55;">${esc(sp.text)}</div>
            <div class="spark-actions">
              <button class="btn btn-ghost btn-xs" data-archive-spark="${esc(sp.raw_line)}">移入已消耗</button>
              <button class="btn btn-danger-soft btn-xs" data-delete-spark="${esc(sp.raw_line)}">删除</button>
            </div>
          </div>`
            )
            .join("")
        : `<div class="empty-state" style="padding:20px;">待写灵感池为空</div>`;

    const poolFormHtml = state.showAddPoolForm
      ? `
      <form id="addPoolForm" class="card" style="margin-bottom:14px;background:#FFFDF5;border-color:var(--accent-border);">
        <div class="card-head" style="margin-bottom:10px;">
          <h3 class="card-title" style="font-size:15px;">新增候选池选题（写入 state/topic_pool.jsonl）</h3>
          <button type="button" class="icon-btn" id="closePoolFormBtn">✕</button>
        </div>
        <div class="form-grid">
          <label class="form-field full">
            选题标题 *
            <input class="text-input" name="title" required placeholder="例如：买机票用 AI 查低价靠谱吗？实测 3 种问法省 400" />
          </label>
          <label class="form-field full">
            切入角度 / 大白话方向
            <textarea name="angle" rows="2" placeholder="站在普通人视角讲清实测对比与避坑提醒…"></textarea>
          </label>
          <label class="form-field">
            归属栏目
            <select class="select-input" name="column_id">
              <option value="life_ai_truth">清醒解焦虑 &amp; 防割韭菜</option>
              <option value="life_ai_use">手机 1 分钟生活实用图</option>
              <option value="life_ai_series">《一眼实测 100 问》连载</option>
              <option value="life_ai_hot">刷屏热点·人话翻译官</option>
              <option value="life_ai_roundup">合集 / 评论区答疑</option>
            </select>
          </label>
          <label class="form-field">
            优先级 &amp; 有效期
            <div style="display:flex;gap:6px;">
              <select class="select-input" name="priority">
                <option value="high">高优置顶</option>
                <option value="normal" selected>常规</option>
              </select>
              <input class="text-input" name="expires_days" type="number" min="1" max="60" value="7" style="width:90px;" title="有效天数" />
            </div>
          </label>
          <label class="form-field full">
            热度/来源备注
            <input class="text-input" name="heat_evidence" placeholder="例如：群友高频提问 / 春运前节点刚需" />
          </label>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
          <button type="button" class="btn btn-ghost btn-sm" id="cancelPoolFormBtn">取消</button>
          <button type="submit" class="btn btn-primary btn-sm">加入候选池</button>
        </div>
      </form>`
      : "";

    return `
      <div class="topics-layout reveal">
        <!-- Left: My Sparks -->
        <div class="stack">
          <section class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">一手灵感收件箱 <span class="pill pill-col">最高优 ①</span></h2>
                <div class="card-sub">对应 <code>inbox/my_sparks.md</code> · 明日 08:15 自动优先写</div>
              </div>
            </div>
            <form id="topicsSparkForm" style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;">
              <textarea id="topicsSparkInput" rows="3" placeholder="工作、带娃、逛街时冒出任何真实槽点或实测点子，直接丢这里…"></textarea>
              <div style="display:flex;justify-content:flex-end;">
                <button class="btn btn-primary btn-sm" type="submit">✦ 写入待写灵感池</button>
              </div>
            </form>
            <div style="display:flex;flex-direction:column;gap:9px;">${sparksHtml}</div>
          </section>

          <section class="card">
            <div class="card-head">
              <h2 class="card-title">已消耗灵感归档 (${d.sparks.archived.length})</h2>
            </div>
            <div style="display:flex;flex-direction:column;gap:8px;">
              ${
                d.sparks.archived.length
                  ? d.sparks.archived
                      .map((a) => `<div style="font-size:12.5px;color:var(--muted);padding:8px 10px;background:#F7F2E8;border-radius:9px;">${esc(a.text)}</div>`)
                      .join("")
                  : `<div style="font-size:12.5px;color:var(--muted);">暂无归档</div>`
              }
            </div>
          </section>
        </div>

        <!-- Right: Topic Pool -->
        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">候选选题池 <span class="pill pill-postponed">优先级 ④</span></h2>
              <div class="card-sub">对应 <code>state/topic_pool.jsonl</code> · 可一键提拔为明日最高优灵感、置顶、续期或淘汰</div>
            </div>
            <button class="btn btn-accent btn-sm" id="toggleAddPoolBtn">+ 新增候选选题</button>
          </div>

          ${poolFormHtml}

          <div class="filter-bar">
            <div class="chip-group">
              <button class="chip ${state.poolFilter === "open" ? "active" : ""}" data-pfilter="open">有效待选 (${counts.open})</button>
              <button class="chip ${state.poolFilter === "consumed" ? "active" : ""}" data-pfilter="consumed">已选用 (${counts.consumed})</button>
              <button class="chip ${state.poolFilter === "expired" ? "active" : ""}" data-pfilter="expired">已过期 (${counts.expired})</button>
              <button class="chip ${state.poolFilter === "dismissed" ? "active" : ""}" data-pfilter="dismissed">已淘汰 (${counts.dismissed})</button>
              <button class="chip ${state.poolFilter === "all" ? "active" : ""}" data-pfilter="all">全部 (${counts.all})</button>
            </div>
          </div>

          <div class="pool-list">
            ${
              filteredPool.length === 0
                ? `<div class="empty-state" style="padding:36px;">
                    <img src="/assets/brand/mascot/yiyan-cat-wink.svg" alt="" class="mascot-sm" />
                    <div>当前分类下暂无选题条目</div>
                  </div>`
                : filteredPool
                    .map((item) => {
                      const isHigh = item.priority === "high";
                      const stBadge = {
                        open: `<span class="pill pill-published">待选 · 剩 ${item.days_left ?? "?"} 天</span>`,
                        consumed: `<span class="pill pill-scheduled">已选用${item.consumed_slug ? ` · ${esc(item.consumed_slug)}` : ""}</span>`,
                        expired: `<span class="pill pill-postponed">已过期</span>`,
                        dismissed: `<span class="pill pill-restricted">已淘汰</span>`,
                      }[item.effective_state];
                      return `
                        <div class="pool-item ${isHigh && item.effective_state === "open" ? "high" : ""} ${item.effective_state}">
                          <div class="pool-top">
                            <div class="pool-tags">
                              ${stBadge}
                              ${isHigh ? '<span class="pill pill-draft">★ 高优置顶</span>' : ""}
                              <span class="pill-col">${esc(item.column_name)}</span>
                              <span class="pill pill-postponed">${esc(sourceLabel[item.source] || item.source || "雷达")}</span>
                            </div>
                            <span style="font-family:var(--font-mono);font-size:11px;color:var(--muted);">
                              入池 ${esc((item.added_at || "").slice(5, 16).replace("T", " "))}
                            </span>
                          </div>
                          <div class="pool-title">${esc(item.title)}</div>
                          ${item.angle ? `<div class="pool-angle">${esc(item.angle)}</div>` : ""}
                          ${item.heat_evidence ? `<div class="pool-evidence">热度依据：${esc(item.heat_evidence)}</div>` : ""}
                          <div class="pool-footer">
                            <span style="font-family:var(--font-mono);font-size:11px;color:var(--muted);">ID: ${esc(item.id)} · 截止 ${esc((item.expires_at || "").slice(0, 10))}</span>
                            <div class="pool-btns">
                              ${
                                item.effective_state !== "consumed"
                                  ? `<button class="btn btn-primary btn-xs" data-pool-promote="${esc(item.id)}" title="直接写入 inbox/my_sparks.md 并在候选池标为已选用">🚀 提拔为明日灵感</button>`
                                  : ""
                              }
                              ${
                                item.effective_state === "open"
                                  ? `<button class="btn btn-secondary btn-xs" data-pool-priority="${esc(item.id)}" data-next-priority="${isHigh ? "normal" : "high"}">${isHigh ? "取消置顶" : "★ 置顶"}</button>`
                                  : ""
                              }
                              ${
                                item.effective_state === "open" || item.effective_state === "expired"
                                  ? `<button class="btn btn-secondary btn-xs" data-pool-extend="${esc(item.id)}">+7天续期</button>`
                                  : ""
                              }
                              ${
                                item.effective_state === "open"
                                  ? `<button class="btn btn-danger-soft btn-xs" data-pool-status="${esc(item.id)}" data-next-status="dismissed">淘汰</button>`
                                  : item.effective_state === "dismissed" || item.effective_state === "consumed"
                                  ? `<button class="btn btn-ghost btn-xs" data-pool-status="${esc(item.id)}" data-next-status="open">重开</button>`
                                  : ""
                              }
                            </div>
                          </div>
                        </div>`;
                    })
                    .join("")
            }
          </div>
        </section>
      </div>
    `;
  }

  // ── VIEW 5: OPS & STRATEGY ───────────────────────────────────────────────

  function renderOps() {
    const d = state.data;
    const tab = state.opsTab;
    const tabs = [
      { id: "radar", label: "巡检 & 热榜雷达" },
      { id: "notify", label: `飞书通知 (${d.ops.notifications.length})` },
      { id: "strategy_live", label: "当前周策略" },
      { id: "weekly_retro", label: "周复盘档案" },
      { id: "viral_patterns", label: "爆款公式库" },
      { id: "niche_portfolio", label: "赛道组合" },
    ];

    let bodyHtml = "";
    if (tab === "radar") {
      const fl = d.heartbeat.fast_lane_today || {};
      const runs = d.heartbeat.runs || {};
      const approvals = d.ops.approvals || [];
      bodyHtml = `
        <div class="analytics-grid">
          <section class="card span-2">
            <div class="card-head">
              <div>
                <h2 class="card-title">今日热点雷达扫榜记录（${esc(fl.date || d.meta.today)}）</h2>
                <div class="card-sub">最近扫描：${esc(fmtShortTime(fl.last_checked))} · 今日快车道触发 ${fl.count || 0} 次</div>
              </div>
            </div>
            <div style="display:flex;flex-direction:column;gap:10px;">
              ${
                (fl.seen_topics || []).length
                  ? fl.seen_topics
                      .map((t) => `<div style="padding:12px 14px;background:var(--surface-warm);border:1px solid var(--border);border-radius:10px;font-size:13.5px;line-height:1.6;">${esc(t)}</div>`)
                      .join("")
                  : '<div class="empty-state" style="padding:20px;">今日暂无扫榜记录</div>'
              }
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h2 class="card-title">定时任务最近运行心跳</h2></div>
            <table class="data-table">
              <tbody>
                <tr><td>每日生产流 (01_daily_production)</td><td class="num">${esc(fmtShortTime(runs.last_production))}</td></tr>
                <tr><td>互动与雷达巡检 (02_engagement)</td><td class="num">${esc(fmtShortTime(runs.last_engagement))}</td></tr>
                <tr><td>周日增长复盘 (03_weekly_retro)</td><td class="num">${esc(fmtShortTime(runs.last_weekly_retro))}</td></tr>
                <tr><td>AI 赛道发现 (00_niche_discovery)</td><td class="num">${esc(runs.last_discovery || "—")}</td></tr>
                <tr><td>下次赛道发现计划</td><td class="num">${esc(d.heartbeat.discovery?.next_due || "—")}</td></tr>
              </tbody>
            </table>
          </section>

          <section class="card">
            <div class="card-head"><h2 class="card-title">飞书双向审批历史 (${approvals.length})</h2></div>
            <div style="max-height:320px;overflow-y:auto;">
              ${approvals
                .map(
                  (ap) => `
                <div class="log-row">
                  <span class="pill ${ap.status === "APPROVED" ? "pill-published" : ap.status === "TIMEOUT" ? "pill-postponed" : "pill-draft"}">${esc(ap.status)}</span>
                  <span class="log-ts">${esc(fmtShortTime(ap.ts))}</span>
                  <span style="flex:1;font-weight:600;">${esc(ap.title)}</span>
                  <span style="font-size:12px;color:var(--muted);">${esc(ap.reply || "")}</span>
                </div>`
                )
                .join("")}
            </div>
          </section>
        </div>
      `;
    } else if (tab === "notify") {
      const list = d.ops.notifications.filter((n) => state.notifyLevel === "all" || n.level === state.notifyLevel);
      bodyHtml = `
        <section class="card">
          <div class="filter-bar">
            <div class="chip-group">
              ${["all", "ALERT", "ACTION", "REPORT"]
                .map((lv) => `<button class="chip ${state.notifyLevel === lv ? "active" : ""}" data-nlevel="${lv}">${lv === "all" ? "全部" : lv}</button>`)
                .join("")}
            </div>
            <span style="font-size:12px;color:var(--muted);">展示最近 ${list.length} 条飞书卡片推送日志（<code>state/notify_log.jsonl</code>）</span>
          </div>
          <div>
            ${list
              .map((n) => {
                const lvCls = n.level === "ALERT" ? "pill-restricted" : n.level === "ACTION" ? "pill-draft" : "pill-published";
                return `
                  <div class="log-row">
                    <span class="pill ${lvCls}">${esc(n.level)}</span>
                    <span class="log-ts">${esc(fmtShortTime(n.ts))}</span>
                    <span style="flex:1;font-weight:600;color:var(--ink-strong);">${esc(n.title)}</span>
                    <span style="font-size:11.5px;font-family:var(--font-mono);color:var(--muted);">
                      ${n.image === "embedded" ? "🖼图 " : ""}${n.video && n.video !== "skipped" ? "🎬视频 " : ""}${n.ok ? "✓" : "✕"}
                    </span>
                  </div>`;
              })
              .join("")}
          </div>
        </section>
      `;
    } else {
      const md = d.ops.docs[tab] || "";
      bodyHtml = `<section class="card"><div class="md-body">${renderMarkdown(md)}</div></section>`;
    }

    return `
      <div class="reveal">
        <div class="subtabs">
          ${tabs.map((t) => `<button class="subtab-btn ${tab === t.id ? "active" : ""}" data-otab="${t.id}">${esc(t.label)}</button>`).join("")}
        </div>
        ${bodyHtml}
      </div>
    `;
  }

  // ── SLIDE-OVER CONTENT & METRICS DRAWER ──────────────────────────────────

  async function getKitCached(dateStr, slug) {
    const key = `${dateStr}/${slug}`;
    if (state.kitCache[key]) return state.kitCache[key];
    const kit = await api(`/api/content/${encodeURIComponent(dateStr)}/${encodeURIComponent(slug)}`);
    state.kitCache[key] = kit;
    return kit;
  }

  async function openTopicDrawer(slug, initialTab = "platforms") {
    const topic = state.data?.matrix.find((m) => m.slug === slug);
    if (!topic) return;
    state.drawerTopic = topic;
    state.drawerKit = null;
    state.drawerTab = initialTab || "platforms";
    state.drawerDocName = null;

    document.getElementById("drawerBackdrop").hidden = false;
    document.getElementById("detailDrawer").classList.add("open");
    document.getElementById("detailDrawer").setAttribute("aria-hidden", "false");

    document.getElementById("drawerTitle").textContent = topic.title;
    document.getElementById("drawerMetaRow").innerHTML = `
      <span class="pill pill-postponed" style="font-family:var(--font-mono);">${esc(topic.date)}</span>
      <span class="pill-col">${esc(topic.column_name)}</span>
      ${topic.series_episode ? `<span class="pill-ep">${esc(topic.series_episode)}</span>` : ""}
      ${topic.lane === "fast_lane" ? `<span class="pill-fast">快车道</span>` : ""}
      ${topic.predicted_score ? `<span class="pill pill-draft">预测分 ${topic.predicted_score}</span>` : ""}
      ${topic.title_variant ? `<span class="pill pill-postponed" style="font-family:var(--font-mono);">题${topic.title_variant}/封${topic.cover_variant || "?"}</span>` : ""}
      <span style="font-family:var(--font-mono);font-size:11.5px;color:var(--muted);">${esc(topic.slug)}</span>
    `;

    updateDrawerTabs();
    renderDrawerBody();

    if (topic.content) {
      try {
        const kit = await getKitCached(topic.content.date, topic.content.slug);
        if (state.drawerTopic?.slug === slug) {
          state.drawerKit = kit;
          state.drawerDocName = kit.docs[0]?.name || null;
          updateDrawerTabs();
          if (state.drawerTab !== "platforms") renderDrawerBody();
        }
      } catch (err) {
        toast(`加载本地物料失败：${err.message}`, { error: true });
      }
    }
  }

  function closeDrawer() {
    document.getElementById("drawerBackdrop").hidden = true;
    document.getElementById("detailDrawer").classList.remove("open");
    document.getElementById("detailDrawer").setAttribute("aria-hidden", "true");
    state.drawerTopic = null;
  }

  function updateDrawerTabs() {
    const kit = state.drawerKit;
    const topic = state.drawerTopic;
    const labels = {
      platforms: `分发与数据 (${topic ? topic.totals.total_slots : 0})`,
      cards: `图文卡片 (${kit ? kit.xhs_cards.length + kit.images.length : topic?.content ? (topic.content.xhs_card_count + topic.content.image_count) : 0})`,
      video: `视频预览 (${kit ? kit.videos.length : topic?.content?.has_video ? 1 : 0})`,
      docs: `各端文案 (${kit ? kit.docs.length : topic?.content?.doc_count || 0})`,
    };
    document.querySelectorAll("#drawerTabs .tab-btn").forEach((btn) => {
      const k = btn.dataset.dtab;
      btn.textContent = labels[k] || btn.textContent;
      btn.classList.toggle("active", k === state.drawerTab);
    });
  }

  function renderDrawerBody() {
    const topic = state.drawerTopic;
    const kit = state.drawerKit;
    const body = document.getElementById("drawerBody");
    if (!topic) return;

    if (state.drawerTab === "platforms") {
      const pmeta = state.data.meta.platform_meta;
      const accMap = Object.fromEntries(state.data.heartbeat.accounts.map((a) => [a.platform, a]));
      const cards = state.data.meta.platform_order
        .map((p) => {
          const c = topic.platforms[p];
          if (!c) return "";
          const acc = accMap[p];
          const url = acc?.urls?.draft_url || acc?.urls?.manage_url || acc?.urls?.publish_url || acc?.urls?.login_url;
          const cpTable =
            c.checkpoints && c.checkpoints.length > 1
              ? `<table class="data-table" style="margin-top:8px;font-size:12px;">
                  <thead><tr><th>节点</th><th>快照日</th><th class="num">曝光</th><th class="num">播/阅</th><th class="num">赞/藏/评/转</th><th>留存/完播</th></tr></thead>
                  <tbody>
                    ${c.checkpoints
                      .filter((cp) => cp.checkpoint !== "initial")
                      .map(
                        (cp) => `
                      <tr>
                        <td><code>${esc(cp.checkpoint)}</code></td>
                        <td style="font-family:var(--font-mono);">${esc(cp.snapshot_date)}</td>
                        <td class="num">${fmtNum(cp.impressions)}</td>
                        <td class="num"><strong>${fmtNum(cp.views)}</strong></td>
                        <td class="num">${cp.likes ?? 0}/${cp.favorites ?? 0}/${cp.comments ?? 0}/${cp.shares ?? 0}</td>
                        <td>${esc(cp.avg_read_or_watch || cp.cover_ctr || "—")}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>`
              : "";

          return `
            <div class="plat-detail-card">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
                <div style="display:flex;align-items:center;gap:8px;">
                  <span class="plat-dot" style="background:${pmeta[p].color};width:24px;height:24px;">${esc(pmeta[p].short)}</span>
                  <strong>${esc(pmeta[p].label)}</strong>
                  <span class="pill pill-${esc(c.status)}">${esc(c.status_label)}</span>
                  ${c.ai_labeled ? '<span class="pill pill-postponed" style="font-size:10.5px;">AI声明✓</span>' : '<span class="pill pill-warn" style="font-size:10.5px;">待勾AI声明</span>'}
                </div>
                <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                  ${c.title ? `<button class="btn btn-ghost btn-xs" data-copy-str="${esc(c.title)}">复制标题</button>` : ""}
                  ${url ? `<a class="btn btn-secondary btn-xs" href="${esc(url)}" target="_blank" rel="noopener">打开后台↗</a>` : ""}
                  ${
                    c.status === "draft" || c.status === "handoff" || c.status === "postponed"
                      ? `<button class="btn btn-green-soft btn-xs" data-drawer-mark-pub="${esc(p)}">✓ 标为已手发</button>`
                      : c.manual_marked
                      ? `<button class="btn btn-ghost btn-xs" data-drawer-unmark-pub="${esc(p)}">撤销已手发</button>`
                      : ""
                  }
                </div>
              </div>
              <div style="font-size:13.5px;font-weight:600;color:var(--ink-strong);margin-bottom:4px;">${esc(c.title || "（无标题）")}</div>
              <div style="font-size:12px;color:var(--muted);font-family:var(--font-mono);display:flex;flex-wrap:wrap;gap:10px;">
                ${c.scheduled_at ? `<span>排期: ${esc(c.scheduled_at)}</span>` : ""}
                ${c.published_at ? `<span>实发: ${esc(c.published_at)}</span>` : ""}
                ${c.has_metrics ? `<span>最新(${esc(c.latest_checkpoint)}): 播/阅 ${fmtNum(c.views)} · 互动 ${c.engagement}</span>` : ""}
              </div>
              ${c.notes ? `<div style="font-size:11.5px;color:var(--muted);margin-top:6px;background:#FAF5EA;padding:5px 8px;border-radius:7px;word-break:break-all;">${esc(c.notes)}</div>` : ""}
              ${cpTable}
            </div>`;
        })
        .join("");
      body.innerHTML = cards || '<div class="empty-state">暂无平台记录</div>';
    } else if (state.drawerTab === "cards") {
      if (!topic.content) {
        body.innerHTML = '<div class="empty-state"><img src="/assets/brand/mascot/yiyan-cat-speechless.svg" class="mascot-sm" /><div>该早期选题的本地 <code>content/</code> 物料目录已清理或未保留。</div></div>';
      } else if (!kit) {
        body.innerHTML = '<div class="loading-state">正在加载本地卡片与配图…</div>';
      } else {
        const allImgs = [
          ...kit.xhs_cards.map((x) => ({ ...x, group: "小红书 3:4 卡片" })),
          ...kit.images.map((x) => ({ ...x, group: x.category || "配图" })),
        ];
        state.lightboxItems = allImgs;
        body.innerHTML = `
          ${
            kit.xhs_cards.length
              ? `<h3 style="margin:0 0 10px;font-family:var(--font-serif);">小红书 3:4 卡片（${kit.xhs_cards.length} 张 · 点击放大）</h3>
                 <div class="cards-gallery" style="margin-bottom:20px;">
                   ${kit.xhs_cards
                     .map(
                       (img, idx) => `
                     <div class="gallery-tile" data-lb-idx="${idx}">
                       <img src="${esc(img.url)}" alt="${esc(img.name)}" loading="lazy" />
                       <div class="gallery-cap">${esc(img.name)}</div>
                     </div>`
                     )
                     .join("")}
                 </div>`
              : ""
          }
          ${
            kit.images.length
              ? `<h3 style="margin:0 0 10px;font-family:var(--font-serif);">公众号封面 / 信息图 / 手机预览（${kit.images.length} 张）</h3>
                 <div class="cards-gallery">
                   ${kit.images
                     .map(
                       (img, idx) => `
                     <div class="gallery-tile" data-lb-idx="${kit.xhs_cards.length + idx}">
                       <img src="${esc(img.url)}" alt="${esc(img.name)}" loading="lazy" />
                       <div class="gallery-cap">${esc(img.name)}</div>
                     </div>`
                     )
                     .join("")}
                 </div>`
              : ""
          }
        `;
      }
    } else if (state.drawerTab === "video") {
      if (!topic.content) {
        body.innerHTML = '<div class="empty-state">该期无本地视频目录</div>';
      } else if (!kit) {
        body.innerHTML = '<div class="loading-state">正在加载视频信息…</div>';
      } else if (!kit.videos.length) {
        body.innerHTML = '<div class="empty-state">该期未生成本地 MP4 视频</div>';
      } else {
        body.innerHTML = kit.videos
          .map(
            (v) => `
          <div class="video-stage">
            <video class="video-player" controls preload="metadata" ${v.preview_url ? `poster="${esc(v.preview_url)}"` : ""}>
              <source src="${esc(v.url)}" type="video/mp4" />
            </video>
            <div style="display:flex;align-items:center;gap:12px;font-size:12.5px;color:var(--muted);font-family:var(--font-mono);">
              <span>${esc(v.name)}</span>
              <span>${v.size_mb} MB</span>
              <a class="btn btn-secondary btn-xs" href="${esc(v.url)}" download="${esc(topic.slug)}-${esc(v.name)}">下载 MP4</a>
            </div>
          </div>`
          )
          .join("");
      }
    } else if (state.drawerTab === "docs") {
      if (!topic.content) {
        body.innerHTML = '<div class="empty-state">该期无本地文案文件</div>';
      } else if (!kit) {
        body.innerHTML = '<div class="loading-state">正在读取各端文案…</div>';
      } else if (!kit.docs.length) {
        body.innerHTML = '<div class="empty-state">未找到 Markdown 文案文件</div>';
      } else {
        const curDoc = kit.docs.find((x) => x.name === state.drawerDocName) || kit.docs[0];
        body.innerHTML = `
          <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:12px;">
            <div class="chip-group" style="flex-wrap:wrap;">
              ${kit.docs
                .map(
                  (doc) =>
                    `<button class="chip ${doc.name === curDoc.name ? "active" : ""}" data-doc-pick="${esc(doc.name)}">${esc(doc.label)}</button>`
                )
                .join("")}
            </div>
            <button class="btn btn-primary btn-sm" id="copyCurDocBtn">📋 一键复制全文（${curDoc.chars}字）</button>
          </div>
          <div class="doc-viewer">${esc(curDoc.content)}</div>
        `;
      }
    }

    bindDrawerEvents();
  }

  async function handleMarkDraftPublished(slug, platform) {
    try {
      await api("/api/drafts/mark-published", {
        method: "POST",
        body: JSON.stringify({ slug, platform }),
      });
      await refreshData(true);
      toast("已标为「手动已发布」并同步心跳", {
        undoLabel: "撤销",
        onUndo: async () => {
          await api("/api/drafts/unmark-published", {
            method: "POST",
            body: JSON.stringify({ slug, platform }),
          });
          await refreshData(true);
          toast("已撤销手动发布标记");
        },
      });
    } catch (err) {
      toast(err.message, { error: true });
    }
  }

  function bindDrawerEvents() {
    const body = document.getElementById("drawerBody");
    body.querySelectorAll("[data-copy-str]").forEach((btn) => {
      btn.onclick = () => copyText(btn.dataset.copyStr, "标题");
    });
    body.querySelectorAll("[data-drawer-mark-pub]").forEach((btn) => {
      btn.onclick = () => handleMarkDraftPublished(state.drawerTopic.slug, btn.dataset.drawerMarkPub);
    });
    body.querySelectorAll("[data-drawer-unmark-pub]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/drafts/unmark-published", {
            method: "POST",
            body: JSON.stringify({ slug: state.drawerTopic.slug, platform: btn.dataset.drawerUnmarkPub }),
          });
          await refreshData(true);
          toast("已恢复为草稿待发状态");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });
    body.querySelectorAll("[data-lb-idx]").forEach((tile) => {
      tile.onclick = () => openLightbox(Number(tile.dataset.lbIdx));
    });
    body.querySelectorAll("[data-doc-pick]").forEach((btn) => {
      btn.onclick = () => {
        state.drawerDocName = btn.dataset.docPick;
        renderDrawerBody();
      };
    });
    const copyDocBtn = document.getElementById("copyCurDocBtn");
    if (copyDocBtn && state.drawerKit) {
      const curDoc = state.drawerKit.docs.find((x) => x.name === state.drawerDocName) || state.drawerKit.docs[0];
      copyDocBtn.onclick = () => copyText(curDoc.content, curDoc.label);
    }
  }

  // ── Lightbox ─────────────────────────────────────────────────────────────

  function openLightbox(idx) {
    if (!state.lightboxItems.length) return;
    state.lightboxIndex = (idx + state.lightboxItems.length) % state.lightboxItems.length;
    const item = state.lightboxItems[state.lightboxIndex];
    document.getElementById("lightboxImg").src = item.url;
    document.getElementById("lightboxCaption").textContent = `${state.lightboxIndex + 1} / ${state.lightboxItems.length} · ${item.group} · ${item.name}`;
    document.getElementById("lightbox").hidden = false;
  }

  function closeLightbox() {
    document.getElementById("lightbox").hidden = true;
  }

  // ── Dynamic Event Binding per View ───────────────────────────────────────

  function bindViewEvents() {
    const root = document.getElementById("contentArea");

    root.querySelectorAll("[data-goto]").forEach((el) => {
      el.onclick = () => switchView(el.dataset.goto);
    });
    root.querySelectorAll("[data-open-topic]").forEach((el) => {
      el.onclick = () => openTopicDrawer(el.dataset.openTopic, el.dataset.openTab || "platforms");
    });

    // Draft workbench events
    root.querySelectorAll("[data-dplat]").forEach((btn) => {
      btn.onclick = () => {
        state.draftPlatformFilter = btn.dataset.dplat;
        renderCurrentView();
      };
    });
    const toggleDraftExpand = document.getElementById("toggleDraftExpandBtn");
    if (toggleDraftExpand) {
      toggleDraftExpand.onclick = () => {
        state.draftExpanded = !state.draftExpanded;
        renderCurrentView();
      };
    }
    root.querySelectorAll("[data-copy-title]").forEach((btn) => {
      btn.onclick = () => copyText(btn.dataset.copyTitle, "标题");
    });
    root.querySelectorAll("[data-copy-doc-slug]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const kit = await getKitCached(btn.dataset.copyDocDate, btn.dataset.copyDocSlug);
          const pref = btn.dataset.copyDocName;
          const doc = kit.docs.find((x) => x.name === pref) || kit.docs[0];
          if (!doc) {
            toast("未找到对应文案文件", { error: true });
            return;
          }
          await copyText(doc.content, doc.label || doc.name);
        } catch (err) {
          toast(`读取文案失败：${err.message}`, { error: true });
        }
      };
    });
    root.querySelectorAll("[data-mark-pub-slug]").forEach((btn) => {
      btn.onclick = () => handleMarkDraftPublished(btn.dataset.markPubSlug, btn.dataset.markPubPlat);
    });

    // Overview: resolve / add / restore human actions
    root.querySelectorAll("[data-resolve-action]").forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.dataset.resolveAction);
        const text = state.data.heartbeat.pending_human_actions[idx];
        try {
          const res = await api("/api/actions/resolve", { method: "POST", body: JSON.stringify({ index: idx, text }) });
          await refreshData(true);
          toast("已标记为处理完成", {
            undoLabel: "撤销",
            onUndo: async () => {
              await api("/api/actions/restore", { method: "POST", body: JSON.stringify(res.resolved) });
              await refreshData(true);
              toast("已撤销并恢复到待办列表");
            },
          });
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    root.querySelectorAll("[data-restore-text]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/actions/restore", {
            method: "POST",
            body: JSON.stringify({ ts: btn.dataset.restoreTs, text: btn.dataset.restoreText }),
          });
          await refreshData(true);
          toast("已恢复至真人待办");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    const toggleResolvedBtn = document.getElementById("toggleResolvedBtn");
    if (toggleResolvedBtn) {
      toggleResolvedBtn.onclick = () => {
        state.showResolvedActions = !state.showResolvedActions;
        renderCurrentView();
      };
    }

    const addActionForm = document.getElementById("inlineAddActionForm");
    if (addActionForm) {
      addActionForm.onsubmit = async (e) => {
        e.preventDefault();
        const input = document.getElementById("inlineActionInput");
        const val = input.value.trim();
        if (!val) return;
        try {
          await api("/api/actions/add", { method: "POST", body: JSON.stringify({ text: val }) });
          input.value = "";
          await refreshData(true);
          toast("已添加到真人待办台");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    }

    // Account quick compliance flags
    root.querySelectorAll("[data-inc-human-post]").forEach((btn) => {
      btn.onclick = async () => {
        const plat = btn.dataset.incHumanPost;
        const next = Number(btn.dataset.current || 0) + 1;
        try {
          await api(`/api/accounts/${encodeURIComponent(plat)}`, {
            method: "POST",
            body: JSON.stringify({ human_posts_this_week: next }),
          });
          await refreshData(true);
          toast(`已记录本周手机实拍 +1（当前 ${next}/2）`);
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    root.querySelectorAll("[data-clear-login]").forEach((btn) => {
      btn.onclick = async () => {
        const plat = btn.dataset.clearLogin;
        try {
          await api(`/api/accounts/${encodeURIComponent(plat)}`, {
            method: "POST",
            body: JSON.stringify({ needs_human_login: false }),
          });
          await refreshData(true);
          toast("已清除该账号需登录状态");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    // Overview & Topics inline spark forms
    const bindSparkForm = (formId, inputId) => {
      const form = document.getElementById(formId);
      if (!form) return;
      form.onsubmit = async (e) => {
        e.preventDefault();
        const ta = document.getElementById(inputId);
        const text = ta.value.trim();
        if (!text) return;
        try {
          await api("/api/sparks", { method: "POST", body: JSON.stringify({ text }) });
          ta.value = "";
          await refreshData(true);
          toast("✦ 已写入 inbox/my_sparks.md（明日优先排产）");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    };
    bindSparkForm("overviewSparkForm", "overviewSparkInput");
    bindSparkForm("topicsSparkForm", "topicsSparkInput");

    // Matrix filters
    root.querySelectorAll("[data-mniche]").forEach((b) => {
      b.onclick = () => { state.matrixNiche = b.dataset.mniche; renderCurrentView(); };
    });
    root.querySelectorAll("[data-mstatus]").forEach((b) => {
      b.onclick = () => { state.matrixStatus = b.dataset.mstatus; renderCurrentView(); };
    });
    const colSel = document.getElementById("matrixColSelect");
    if (colSel) {
      colSel.onchange = () => { state.matrixColumn = colSel.value; renderCurrentView(); };
    }
    const searchInput = document.getElementById("matrixSearchInput");
    if (searchInput) {
      searchInput.oninput = () => {
        state.matrixQuery = searchInput.value;
        const pos = searchInput.selectionStart;
        renderCurrentView();
        const el = document.getElementById("matrixSearchInput");
        if (el) { el.focus(); el.setSelectionRange(pos, pos); }
      };
    }

    // Analytics scope
    root.querySelectorAll("[data-ascope]").forEach((b) => {
      b.onclick = () => { state.analyticsScope = b.dataset.ascope; renderCurrentView(); };
    });

    // Sparks archive/delete
    root.querySelectorAll("[data-archive-spark]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/sparks/archive", { method: "POST", body: JSON.stringify({ raw_line: btn.dataset.archiveSpark }) });
          await refreshData(true);
          toast("已移入已消耗归档");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });
    root.querySelectorAll("[data-delete-spark]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/sparks/delete", { method: "POST", body: JSON.stringify({ raw_line: btn.dataset.deleteSpark }) });
          await refreshData(true);
          toast("已删除该条灵感");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    // Topic pool actions
    root.querySelectorAll("[data-pfilter]").forEach((b) => {
      b.onclick = () => { state.poolFilter = b.dataset.pfilter; renderCurrentView(); };
    });
    const togglePoolBtn = document.getElementById("toggleAddPoolBtn");
    if (togglePoolBtn) {
      togglePoolBtn.onclick = () => { state.showAddPoolForm = !state.showAddPoolForm; renderCurrentView(); };
    }
    const closePoolForm = () => { state.showAddPoolForm = false; renderCurrentView(); };
    const closePoolBtn = document.getElementById("closePoolFormBtn");
    const cancelPoolBtn = document.getElementById("cancelPoolFormBtn");
    if (closePoolBtn) closePoolBtn.onclick = closePoolForm;
    if (cancelPoolBtn) cancelPoolBtn.onclick = closePoolForm;

    const addPoolForm = document.getElementById("addPoolForm");
    if (addPoolForm) {
      addPoolForm.onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(addPoolForm);
        const payload = Object.fromEntries(fd.entries());
        try {
          await api("/api/topic-pool", { method: "POST", body: JSON.stringify(payload) });
          state.showAddPoolForm = false;
          state.poolFilter = "open";
          await refreshData(true);
          toast("已加入候选选题池");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    }

    root.querySelectorAll("[data-pool-promote]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/topic-pool/${encodeURIComponent(btn.dataset.poolPromote)}/promote`, { method: "POST", body: "{}" });
          await refreshData(true);
          toast("🚀 已提拔至 inbox/my_sparks.md，明天 08:15 优先生产！");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    root.querySelectorAll("[data-pool-priority]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/topic-pool/${encodeURIComponent(btn.dataset.poolPriority)}`, {
            method: "PATCH",
            body: JSON.stringify({ priority: btn.dataset.nextPriority }),
          });
          await refreshData(true);
          toast(btn.dataset.nextPriority === "high" ? "★ 已置顶为高优候选" : "已取消置顶");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    root.querySelectorAll("[data-pool-extend]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/topic-pool/${encodeURIComponent(btn.dataset.poolExtend)}`, {
            method: "PATCH",
            body: JSON.stringify({ extend_days: 7 }),
          });
          await refreshData(true);
          toast("已延长有效期 +7 天");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    root.querySelectorAll("[data-pool-status]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/topic-pool/${encodeURIComponent(btn.dataset.poolStatus)}`, {
            method: "PATCH",
            body: JSON.stringify({ status: btn.dataset.nextStatus }),
          });
          await refreshData(true);
          toast(btn.dataset.nextStatus === "dismissed" ? "已淘汰该候选选题" : "已重新开启该选题");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    });

    // Ops tabs
    root.querySelectorAll("[data-otab]").forEach((btn) => {
      btn.onclick = () => { state.opsTab = btn.dataset.otab; renderCurrentView(); };
    });
    root.querySelectorAll("[data-nlevel]").forEach((btn) => {
      btn.onclick = () => { state.notifyLevel = btn.dataset.nlevel; renderCurrentView(); };
    });

    // Gacha Studio actions
    root.querySelectorAll("[data-gfilter]").forEach((btn) => {
      btn.onclick = () => { state.gachaFilter = btn.dataset.gfilter; renderCurrentView(); };
    });
    const autoRejChk = document.getElementById("gachaAutoRejectChk");
    if (autoRejChk) {
      autoRejChk.onchange = () => { state.gachaAutoRejectSiblings = autoRejChk.checked; };
    }
    const doSyncGacha = async () => {
      if (state.gachaBusy) return;
      state.gachaBusy = true;
      renderCurrentView();
      try {
        const res = await api("/api/gacha/sync", { method: "POST", body: "{}" });
        state.gacha = res.gacha;
        updateChrome();
        toast("已同步 4080S 渲染队列与最新成片");
      } catch (err) {
        toast(`同步失败：${err.message}`, { error: true });
      } finally {
        state.gachaBusy = false;
        renderCurrentView();
      }
    };
    const syncGachaBtn = document.getElementById("syncGachaBtn");
    if (syncGachaBtn) syncGachaBtn.onclick = doSyncGacha;
    root.querySelectorAll("[data-gacha-sync]").forEach((btn) => { btn.onclick = doSyncGacha; });

    root.querySelectorAll("[data-gacha-approve]").forEach((btn) => {
      btn.onclick = async () => {
        if (state.gachaBusy) return;
        const slug = btn.dataset.gachaApprove;
        const revision = btn.dataset.gachaRev;
        const rejectSiblings = state.gachaAutoRejectSiblings;
        const msg = rejectSiblings
          ? `确认选中「${slug}」进入发布池，并自动淘汰同选题其余待抽卡/排队版本？`
          : `确认选中「${slug}」进入发布池（保留同题其余版本）？`;
        if (!window.confirm(msg)) return;
        state.gachaBusy = true;
        renderCurrentView();
        try {
          const res = await api("/api/gacha/approve", {
            method: "POST",
            body: JSON.stringify({ slug, revision, reject_siblings: rejectSiblings }),
          });
          state.gacha = res.gacha;
          updateChrome();
          const rejCount = (res.rejected_siblings || []).length;
          toast(`⭐ 已选中 ${slug} 进入待发池${rejCount ? `，并顺手淘汰 ${rejCount} 个落选版` : ""}！`);
        } catch (err) {
          toast(`选中失败：${err.message}`, { error: true });
        } finally {
          state.gachaBusy = false;
          renderCurrentView();
        }
      };
    });

    root.querySelectorAll("[data-gacha-reject]").forEach((btn) => {
      btn.onclick = async () => {
        if (state.gachaBusy) return;
        const slug = btn.dataset.gachaReject;
        const revision = btn.dataset.gachaRev;
        if (!window.confirm(`确认淘汰「${slug}」并从渲染队列清理交付文件？`)) return;
        state.gachaBusy = true;
        renderCurrentView();
        try {
          const res = await api("/api/gacha/reject", {
            method: "POST",
            body: JSON.stringify({ slug, revision, reason: "人工抽卡淘汰" }),
          });
          state.gacha = res.gacha;
          updateChrome();
          toast(`🗑 已淘汰 ${slug} 并释放队列交付空间`);
        } catch (err) {
          toast(`淘汰失败：${err.message}`, { error: true });
        } finally {
          state.gachaBusy = false;
          renderCurrentView();
        }
      };
    });

    root.querySelectorAll("[data-gacha-reroll]").forEach((btn) => {
      btn.onclick = async () => {
        if (state.gachaBusy) return;
        const episodeDir = btn.dataset.gachaReroll;
        const baseLabel = btn.dataset.gachaLabel || "";
        state.gachaBusy = true;
        renderCurrentView();
        try {
          const res = await api("/api/gacha/reroll", {
            method: "POST",
            body: JSON.stringify({ episode_dir: episodeDir, count: 1, label: baseLabel ? `加抽(${baseLabel})` : "加抽换种" }),
          });
          state.gacha = res.gacha;
          updateChrome();
          const created = res.result?.created?.[0]?.slug || "新版本";
          toast(`🎲 已生成 ${created} 并推入 4080S 队列开始渲染！`);
        } catch (err) {
          toast(`加抽失败：${err.message}`, { error: true });
        } finally {
          state.gachaBusy = false;
          renderCurrentView();
        }
      };
    });

    root.querySelectorAll("[data-gacha-retry]").forEach((btn) => {
      btn.onclick = async () => {
        if (state.gachaBusy) return;
        const slug = btn.dataset.gachaRetry;
        const revision = btn.dataset.gachaRev;
        state.gachaBusy = true;
        renderCurrentView();
        try {
          const res = await api("/api/gacha/retry", {
            method: "POST",
            body: JSON.stringify({ slug, revision }),
          });
          state.gacha = res.gacha;
          updateChrome();
          toast(`↻ 已将 ${slug} 重新排回 4080S 队列`);
        } catch (err) {
          toast(`重试失败：${err.message}`, { error: true });
        } finally {
          state.gachaBusy = false;
          renderCurrentView();
        }
      };
    });

    root.querySelectorAll("[data-gacha-compose]").forEach((btn) => {
      btn.onclick = async () => {
        if (state.gachaBusy) return;
        const episodeDir = btn.dataset.gachaCompose;
        const revision = btn.dataset.gachaRev || "";
        state.gachaBusy = true;
        renderCurrentView();
        toast("🎬 正在用 Remotion 60fps 精剪黑金成片（约 25–40 秒）…", { duration: 4000 });
        try {
          const res = await api("/api/gacha/compose", {
            method: "POST",
            body: JSON.stringify({ episode_dir: episodeDir, revision, fps: 60 }),
          });
          state.gacha = res.gacha;
          updateChrome();
          toast("✨ 60fps 黑金精剪完成！现在可以直接播放预览抽卡");
        } catch (err) {
          toast(`精剪失败：${err.message}`, { error: true });
        } finally {
          state.gachaBusy = false;
          renderCurrentView();
        }
      };
    });
  }

  // ── Global Wiring & Init ─────────────────────────────────────────────────

  function setupGlobalEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.onclick = () => switchView(btn.dataset.view);
    });
    document.getElementById("refreshBtn").onclick = () => refreshData(false);
    document.getElementById("topRefreshBtn").onclick = () => refreshData(false);

    const autoChk = document.getElementById("autoRefreshChk");
    const resetTimer = () => {
      if (state.refreshTimer) clearInterval(state.refreshTimer);
      if (state.autoRefresh) {
        state.refreshTimer = setInterval(() => refreshData(true), 60000);
      }
    };
    autoChk.onchange = () => {
      state.autoRefresh = autoChk.checked;
      resetTimer();
    };
    resetTimer();

    // Mobile sidebar
    document.getElementById("openSidebarBtn").onclick = () => document.getElementById("sidebar").classList.add("open");
    document.getElementById("closeSidebarBtn").onclick = () => document.getElementById("sidebar").classList.remove("open");

    // Drawer
    document.getElementById("drawerBackdrop").onclick = closeDrawer;
    document.getElementById("drawerCloseBtn").onclick = closeDrawer;
    document.querySelectorAll("#drawerTabs .tab-btn").forEach((btn) => {
      btn.onclick = () => {
        state.drawerTab = btn.dataset.dtab;
        updateDrawerTabs();
        renderDrawerBody();
      };
    });

    // Quick Spark Modal
    const modal = document.getElementById("sparkModal");
    const input = document.getElementById("sparkModalInput");
    const closeModal = () => { modal.hidden = true; };
    const submitModal = async () => {
      const text = input.value.trim();
      if (!text) return;
      try {
        await api("/api/sparks", { method: "POST", body: JSON.stringify({ text }) });
        input.value = "";
        closeModal();
        await refreshData(true);
        toast("✦ 新灵感已写入 inbox/my_sparks.md！");
      } catch (err) {
        toast(err.message, { error: true });
      }
    };
    document.getElementById("quickSparkOpenBtn").onclick = () => {
      modal.hidden = false;
      setTimeout(() => input.focus(), 40);
    };
    document.getElementById("sparkModalClose").onclick = closeModal;
    document.getElementById("sparkModalCancel").onclick = closeModal;
    document.getElementById("sparkModalSubmit").onclick = submitModal;
    modal.onclick = (e) => { if (e.target === modal) closeModal(); };
    input.onkeydown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") submitModal();
    };

    // Lightbox
    document.getElementById("lightboxClose").onclick = closeLightbox;
    document.getElementById("lightboxPrev").onclick = () => openLightbox(state.lightboxIndex - 1);
    document.getElementById("lightboxNext").onclick = () => openLightbox(state.lightboxIndex + 1);
    document.getElementById("lightbox").onclick = (e) => {
      if (e.target.id === "lightbox") closeLightbox();
    };

    document.addEventListener("keydown", (e) => {
      if (!document.getElementById("lightbox").hidden) {
        if (e.key === "Escape") closeLightbox();
        else if (e.key === "ArrowLeft") openLightbox(state.lightboxIndex - 1);
        else if (e.key === "ArrowRight") openLightbox(state.lightboxIndex + 1);
        return;
      }
      if (e.key === "Escape") {
        if (!modal.hidden) closeModal();
        else if (state.drawerTopic) closeDrawer();
      }
    });
  }

  const initialHash = (window.location.hash || "").replace(/^#/, "");
  if (VIEW_META[initialHash]) {
    state.view = initialHash;
  }
  window.addEventListener("hashchange", () => {
    const h = (window.location.hash || "").replace(/^#/, "");
    if (VIEW_META[h] && h !== state.view) {
      state.view = h;
      updateChrome();
      renderCurrentView();
    }
  });

  setupGlobalEvents();
  refreshData(true);
})();
