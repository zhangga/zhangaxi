/* Story studio reads the same production record as Feishu. No release actions. */
window.StoryStudio = function ({esc, api, toast, copyText, refreshData, renderCurrentView, switchView}) {
  const $ = (q, root = document) => root.querySelector(q);
  const views = {
    overview: {title: "今日制作", subtitle: "从飞书确认到两版审看"},
    topics: {title: "选题与灵感", subtitle: "本人灵感与评论区点播"},
    review: {title: "审看与作品库", subtitle: "按集查看剪辑版本和交付资料"},
    workflows: {title: "工作流图流", subtitle: "全链路节点、模型权重、实测耗时与双流对比"},
  };
  const art = {
    overview: "M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z",
    topics: "M12 2a7 7 0 0 0-4 12.8L9 17h6l1-2.2A7 7 0 0 0 12 2Z M9 21h6 M12 16v-5m-2-2 2 2 2-2",
    review: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z M10 9l5 3-5 3Z",
    workflows: "M3 5h5v5H3z M16 5h5v5h-5z M9.5 14h5v5h-5z M8 7.5h8 M18.5 10v2.5a2 2 0 0 1-2 2h-2 M5.5 10v2.5a2 2 0 0 0 2 2h2",
    matrix: "M3 4h18v16H3z M3 10h18 M3 15h18 M10 4v16",
    analytics: "M3 3v18h18 M7 16v-5 M12 16V6 M17 16V9",
    ops: "M12 6C9 4 5 4 2 5v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1Zm0 0v14",
    plus: "M5 12h14 M12 5v14", next: "M4 12h15m-6-6 6 6-6 6",
    down: "M12 3v12m-5-5 5 5 5-5 M4 16v4h16v-4", close: "M5 5l14 14M19 5 5 19",
    check: "m4 12 5 5L20 6", folder:"M2 6V4h7l3 3h10v13H2Z M2 10h20",
    send: "M2 11 22 3l-8 18-3-7-9-3Zm9 3L22 3",
    refresh: "M20 6v5h-5M4 18v-5h5 M20 11a8 8 0 0 0-14-4M4 13a8 8 0 0 0 14 4",
    clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
    search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
    notes: "M5 3h14v18H5z M9 8h6M9 12h6M9 16h3",
    settings:"M3 7h4m4 0h10M3 17h10m4 0h4M7 7a2 2 0 1 0 4 0 2 2 0 0 0-4 0 M13 17a2 2 0 1 0 4 0 2 2 0 0 0-4 0",
    storage:"M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3v12c0 1.7-3.6 3-8 3s-8-1.3-8-3V6Zm0 6c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 6c0 1.7 3.6 3 8 3s8-1.3 8-3",
    play:"M6 4v16l14-8Z", menu:"M3 6h18M3 12h18M3 18h18",
  };
  const icon = (name, size=18) => `<svg aria-hidden="true" viewBox="0 0 24 24" width="${size}" height="${size}" stroke="currentColor" stroke-width="1.8" fill="${name==='play'?'currentColor':'none'}" stroke-linejoin="round" stroke-linecap="round"><path d="${art[name]}"/></svg>`;
  let data, topics, compare, workflowsData, requestError, loading = false, current = "overview", filter = "all", source = "all";
  let query = "", topicQuery = "", viewer = null, sending = false, compareCleanup = null;
  let linkedProject = new URLSearchParams(location.search).get("project");
  const dialog = document.createElement("dialog");
  dialog.className = "st-dialog";
  document.body.append(dialog);
  document.body.classList.add("studio");
  const nav = $("#navList");
  nav.insertBefore($('[data-view="topics"]'), $('[data-view="review"]'));
  $('[data-view="review"]').insertAdjacentHTML("afterend",
    '<button class="nav-item" data-view="workflows"><span class="nav-icon"></span><span class="nav-label">工作流图流</span></button>');
  $('[data-view="matrix"]').insertAdjacentHTML("beforebegin", '<span class="st-nav-group">频道管理</span>');
  nav.insertAdjacentHTML("afterbegin", '<span class="st-nav-group">制作台</span>');
  for (const btn of nav.querySelectorAll(".nav-item")) {
    const name = btn.dataset.view;
    $(".nav-icon",btn).innerHTML = icon(name,19);
    if (views[name]) $(".nav-label",btn).textContent = views[name].title;
  }
  $(".brand-sub").textContent = "英语故事制作台";
  $("#openSidebarBtn").innerHTML = icon("menu");
  $("#topRefreshBtn").innerHTML = icon("refresh",17);
  $("#topRefreshBtn").setAttribute("aria-label","刷新数据");
  $("#quickSparkOpenBtn").innerHTML = icon("topics",17) + "记一条灵感";
  $(".sidebar-footer").insertAdjacentHTML("afterend",`<div class="st-tools"><button data-controls>${icon("settings",15)} 制作设置</button><button data-storage>${icon("storage",15)} 磁盘清理</button></div>`);
  $(".topbar-right").insertAdjacentHTML("beforeend",`<button class="st-btn primary" data-propose>${icon("plus",18)} 发起选题</button>`);
  const selected = p => p?.versions.find(v => v.id === p.selected);
  function associatedTopic(x) {
    const matches = data.library.filter(p => p.episode && p.episode===x.episode);
    return matches.length === 1 ? openButton(matches[0],"查看作品") : matches.length ? jump("review","查看作品库") : "";
  }
  const project = id => [...data.library,...data.trials].find(p => p.id === id);
  const poster = v => (v?.covers.find(a => a.name.includes("16x9")) || v?.covers[0])?.url;
  const post = (action, body) => api("/api/studio/"+action, {
    method:"POST", headers: {"Content-Type":"application/json","X-Story-Studio":"1"}, body: JSON.stringify(body)
  });
  const postCompare = (action, body) => api("/api/compare/"+action, {
    method:"POST", headers: {"Content-Type":"application/json","X-Story-Studio":"1"}, body: JSON.stringify(body || {})
  });
  const empty = text => `<div class="st-empty">${esc(text)}</div>`;
  const pill = (title, color="") => `<span class="st-pill ${color}">${esc(title)}</span>`;
  const wfUi = window.StoryWorkflows ? window.StoryWorkflows({
    esc, icon, pill,
    onOpenCompare: (baseSlug, runSlug) => openComparePlayer(baseSlug, runSlug),
    onGoCompareTab: () => { filter = "compare"; query = ""; switchView("review"); },
    onSync: async () => {
      const r = await postCompare("sync", {});
      compare = r.compare || compare;
      workflowsData = await api("/api/workflows").catch(() => workflowsData);
      wfUi?.setData(workflowsData);
      renderCurrentView();
      toast(r.pulled ? `队列已同步，收回 ${r.pulled} 条底片` : "队列已是最新状态");
    },
  }) : null;
  const label = (p) => p.release_ready ? pill("已放行","green") :
    p.review_only ? pill("历史试片") : p.state==="cancelled" ? pill("制作已取消") : data.today.review.some(t=>t.project===p.id) ?
    pill(selected(p)?.limited ? "受限审看稿" : "待审看","orange") : pill("未放行");
  const stamp = n => n ? new Date(n).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}) : "";
  const seconds = n => Math.round(n*10)/10;
  const fmtMs = ms => {
    if (ms == null || ms < 0) return "—";
    const s = Math.round(ms / 1000);
    if (s < 60) return s + "s";
    const m = Math.floor(s / 60), rs = s % 60;
    if (m < 60) return rs ? `${m}m ${rs}s` : `${m}m`;
    const h = Math.floor(m / 60), rm = m % 60;
    return rm ? `${h}h ${rm}m` : `${h}h`;
  };
  const fmtTok = n => {
    if (n == null || n === 0) return "0";
    if (n >= 1_000_000) return (n / 1_000_000).toFixed(2) + "M";
    if (n >= 10_000) return (n / 1_000).toFixed(1) + "K";
    if (n >= 1_000) return (n / 1_000).toFixed(2) + "K";
    return String(n);
  };
  const fmtBytes = b => {
    const n = Number(b || 0);
    if (n <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let v = n, idx = 0;
    while (v >= 1024 && idx < units.length - 1) { v /= 1024; idx++; }
    return (idx === 0 ? Math.round(v) : v.toFixed(v >= 100 ? 0 : 1)) + " " + units[idx];
  };
  const outcomeLabel = o => ({
    ok: "完成", running: "进行中", waiting: "等待中", repair: "返修",
    blocked: "阻塞", retry: "重试", error: "异常", cancelled: "取消", interrupted: "中断",
  })[o] || o;
  const outcomeTone = o => o === "ok" ? "green" : (o === "running" || o === "waiting" || o === "repair" || o === "blocked" || o === "error") ? "orange" : "";
  const videoName = (v, i) => v.cuts.length===2 ? ["精华版","长版"][i] : "版本 "+(i+1);
  const openButton = (p, text, index=0, kind="") => `<button class="st-btn ${kind}" data-project="${esc(p.id)}" data-cut="${index}">${text}</button>`;
  const intro = (label, n, right="") => `<header class="st-section"><h2>${label} ${n!=null?`<span>${n}</span>`:""}</h2>${right}</header>`;
  const jump = (view, text, mode="all") => `<button class="st-link" data-nav="${view}" data-mode="${mode}">${text} ${icon("next",15)}</button>`;

  async function refresh() {
    if (loading) return;
    loading = true;
    const [a,b,c,d] = await Promise.allSettled([api("/api/studio"),api("/api/studio/topics"),api("/api/compare"),api("/api/workflows")]);
    data = a.value; topics = b.value; compare = c.value || compare; workflowsData = d.value || workflowsData;
    wfUi?.setData(workflowsData);
    requestError = a.reason?.message || b.reason?.message;
    loading = false;
  }
  function chrome(view) {
    current = view;
    $("#brandName").textContent = "小满和蓝豆";
    document.title = ($("#pageTitle").textContent || "制作台") + " · 小满和蓝豆";
    const s = data?.service;
    const live = s?.online && s.cards && s.messages && !s.warnings.length;
    $("#pulseDot").classList.toggle("warn",!live || s?.paused || s?.intake_closed);
    $("#pulseLabel").textContent = !s ? "制作服务状态未知" : !s.online ? "制作服务离线" :
      s.paused ? "制作流程暂停中" : s.intake_closed ? "已暂停新制作" : live ? "飞书服务在线" : "飞书连接待检查";
    $("#footerRuns").textContent = s?.time ? "最近心跳 " + new Date(s.time).toLocaleTimeString("zh-CN",{hour12:false}) : "请检查本机服务";
    $("#badgePool").hidden = $("#badgeTopics").hidden = true;
    $("#badgeActions").textContent = data?.summary.attention || "";
    $("#badgeActions").hidden = !data?.summary.attention;
    if (view==="overview") $("#pageSubtitle").textContent = new Date().toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"long"});
    $("body").dataset.stView = view;
  }
  function renderDiagnostics(diag) {
    if (!diag) return "";
    const chips = [
      diag.resume_label ? pill("恢复至：" + diag.resume_label, "orange") : "",
      diag.session_model ? pill("会话：" + diag.session_model) : "",
      diag.failures ? pill(`连续异常 ${diag.failures} 次`, "orange") : "",
      diag.fixes ? pill(`返修 ${diag.fixes} 轮`) : "",
      diag.rejected_cuts?.length ? pill(`已跳过 ${diag.rejected_cuts.join(" / ")}`) : "",
    ].filter(Boolean).join(" ");
    const audit = diag.audit;
    const probeHtml = audit?.probe ? `<div class="st-diag-line">
      <strong>3 秒盲听预检</strong>
      <span>${audit.probe.heard ? "收到音频" : "未收到音频"} · ${audit.probe.matched ? "词序匹配" : "词序不匹配"}${audit.probe.detail ? " · " + esc(audit.probe.detail) : ""}</span>
    </div>` : "";
    const auditMetaHtml = audit ? `<div class="st-diag-line">
      <strong>独立复核上下文</strong>
      <span>${esc(audit.model || "默认模型")}${audit.revision ? " · " + esc(audit.revision) : ""}${audit.segments ? ` · 听审分段 ${audit.observations}/${audit.segments}` : ""}${audit.reused_playback ? " · 复用原速实播" : ""}</span>
    </div>` : "";
    const errorsHtml = audit?.errors?.length ? `<div class="st-diag-errors">${audit.errors.map(err =>
      `<div class="st-diag-err"><b>${esc(err.reason || "复核异常")}</b><time>${stamp(err.time)}</time>${err.detail ? `<p>${esc(err.detail)}</p>` : ""}</div>`
    ).join("")}</div>` : "";
    const stepErrHtml = diag.last_error_step ? `<div class="st-diag-line">
      <strong>最近异常步骤</strong>
      <span>${esc(diag.last_error_step.label)}（${esc(outcomeLabel(diag.last_error_step.outcome))} · ${fmtMs(diag.last_error_step.duration_ms)}）${diag.last_error_step.detail ? " · " + esc(diag.last_error_step.detail) : ""}</span>
    </div>` : "";
    const fbHtml = diag.feedback ? `<div class="st-diag-line"><strong>最近校验/复核反馈</strong><span>${esc(diag.feedback)}</span></div>` : "";
    return `<div class="st-diag-box">
      <div class="st-diag-head"><strong>异常与复核诊断</strong><div class="st-meta">${chips}</div></div>
      ${probeHtml}${auditMetaHtml}${stepErrHtml}${errorsHtml}${fbHtml}
    </div>`;
  }

  function renderTelemetry(tel, {compact = false} = {}) {
    if (!tel || !tel.steps?.length) return "";
    const tok = tel.tokens || {};
    const gpuPart = tel.gpu_elapsed_sec != null ? ` · GPU 实算 ${fmtMs(tel.gpu_elapsed_sec * 1000)}` : "";
    const liveHtml = tel.live ? `<div class="st-tel-live">
      <span class="st-live-dot"></span>
      <strong>${esc(tel.live.label)}</strong>
      <span>${esc(tel.live.activity || "后台执行中")}</span>
      <b>已运行 ${fmtMs(tel.live.elapsed_ms)}</b>
      ${tel.live.model_label ? `<small>${esc(tel.live.model_label)}</small>` : ""}
      ${tel.live.events ? `<small>· ${tel.live.events} 事件</small>` : ""}
    </div>` : "";
    const tokMain = tok.has_tokens ? fmtTok(tok.total) : "暂无";
    const tokSub = tok.has_tokens
      ? `输入 ${fmtTok(tok.input)}${tok.cached ? `（缓存 ${fmtTok(tok.cached)}）` : ""} · 输出 ${fmtTok(tok.output)}${tok.thinking ? ` · 思考 ${fmtTok(tok.thinking)}` : ""}`
      : (tel.source === "history_estimated" ? "历史记录未采集 Token，新集自动记录" : "本任务暂无模型 Token 记录");
    const kpis = `<div class="st-tel-kpis">
      <div class="st-tel-kpi"><small>主动执行</small><strong>${fmtMs(tel.active_duration_ms)}</strong><span>${tel.step_count} 步${tel.source === "history_estimated" ? " · 历史推算" : ""}</span></div>
      <div class="st-tel-kpi"><small>等待渲染/静默</small><strong>${fmtMs(tel.wait_duration_ms)}</strong><span>${tel.gpu_elapsed_sec != null ? `GPU 实算 ${fmtMs(tel.gpu_elapsed_sec * 1000)}` : "无远端排队"}</span></div>
      <div class="st-tel-kpi"><small>Token 消耗</small><strong>${esc(tokMain)}</strong><span>${esc(tokSub)}</span></div>
    </div>`;
    const maxPhaseMs = Math.max(1, ...(tel.by_phase || []).map(x => x.duration_ms || 0));
    const phaseBars = (tel.by_phase || []).length ? `<div class="st-tel-phases">${tel.by_phase.map(ph => {
      const pct = Math.max(3, Math.round(((ph.duration_ms || 0) / maxPhaseMs) * 100));
      const tokBadge = ph.total_tokens ? ` · ${fmtTok(ph.total_tokens)} tok` : "";
      return `<div class="st-tel-phase-row">
        <span class="st-tel-phase-name">${esc(ph.label)}<em>×${ph.count}</em></span>
        <span class="st-tel-bar-wrap"><span class="st-tel-bar ${ph.phase === "wait" ? "wait" : ""}" style="width:${pct}%"></span></span>
        <span class="st-tel-phase-val">${fmtMs(ph.duration_ms)}${esc(tokBadge)}</span>
      </div>`;
    }).join("")}</div>` : "";
    const backendHtml = (tel.by_backend || []).length ? `<div class="st-meta st-tel-backends">${tel.by_backend.map(b =>
      pill(`${b.label} · ${b.count} 步 · ${fmtMs(b.duration_ms)}${b.total_tokens ? " · " + fmtTok(b.total_tokens) + " tok" : ""}`)
    ).join("")}</div>` : "";
    const rows = (compact ? tel.steps.slice(-16) : tel.steps).map((s, idx) => {
      const tokText = s.tokens
        ? `${fmtTok(s.tokens.total)} <small>(入${fmtTok(s.tokens.input)}${s.tokens.cached ? "/缓" + fmtTok(s.tokens.cached) : ""}/出${fmtTok(s.tokens.output)}${s.tokens.thinking ? "/思" + fmtTok(s.tokens.thinking) : ""})</small>`
        : "<small>—</small>";
      const metaBits = [
        s.revision ? esc(s.revision) : "",
        s.model_label ? esc(s.model_label) : "",
        s.meta?.keyframes ? `${s.meta.keyframes} 首帧` : "",
        s.meta?.shots ? `${s.meta.shots} 镜` : "",
        s.meta?.gpu_elapsed_sec ? `GPU ${fmtMs(s.meta.gpu_elapsed_sec * 1000)}` : "",
        s.meta?.frames ? `${s.meta.frames} 帧` : "",
        s.meta?.activity && s.outcome === "running" ? esc(s.meta.activity) : "",
      ].filter(Boolean).join(" · ");
      return `<div class="st-tel-step ${s.outcome === "running" ? "is-live" : ""}">
        <div class="st-tel-step-main">
          <span class="st-tel-seq">#${idx + 1}</span>
          <strong>${esc(s.label)}</strong>
          ${pill(outcomeLabel(s.outcome), outcomeTone(s.outcome))}
          ${metaBits ? `<span class="st-tel-meta">${metaBits}</span>` : ""}
        </div>
        <div class="st-tel-step-nums">
          <b>${fmtMs(s.duration_ms)}</b>
          <span class="st-tel-tok">${tokText}</span>
        </div>
        ${s.detail ? `<div class="st-tel-step-detail">${esc(s.detail)}</div>` : ""}
      </div>`;
    }).join("");
    return `<div class="st-tel-box">
      ${liveHtml}${kpis}${backendHtml}${phaseBars}
      <details class="st-tel-steps-details" ${tel.live ? "open" : ""}>
        <summary>逐步骤时间与 Token 明细（${tel.steps.length} 步${gpuPart}）</summary>
        <div class="st-tel-steps">${rows}</div>
      </details>
    </div>`;
  }

  function taskRow(t) {
    const progress = t.total ? ` · 已收 ${t.received}/${t.total} 组底片` : "";
    const tel = t.telemetry;
    const liveStrip = tel?.live ? `<div class="st-task-live">
      <span class="st-live-dot"></span>
      <b>${esc(tel.live.activity || tel.live.label)}</b>
      <span>已持续 ${fmtMs(tel.live.elapsed_ms)}</span>
      ${tel.live.model_label ? `<span>· ${esc(tel.live.model_label)}</span>` : ""}
    </div>` : "";
    const telBits = tel ? [
      `执行 ${fmtMs(tel.active_duration_ms)}`,
      tel.wait_duration_ms ? `等待 ${fmtMs(tel.wait_duration_ms)}` : "",
      tel.gpu_elapsed_sec ? `GPU ${fmtMs(tel.gpu_elapsed_sec * 1000)}` : "",
      tel.tokens?.has_tokens ? `Token ${fmtTok(tel.tokens.total)}` : "",
    ].filter(Boolean).join(" · ") : "";
    const hasExtra = Boolean(t.diagnostics || tel);
    const extraDetails = hasExtra ? `<details class="st-task-details" ${t.state === "blocked" ? "open" : ""}>
      <summary>${t.state === "blocked" ? "查看异常诊断与耗时明细" : "查看每步耗时与 Token"}${telBits ? `（${esc(telBits)}）` : ""}</summary>
      ${renderDiagnostics(t.diagnostics)}
      ${renderTelemetry(tel, {compact: true})}
    </details>` : "";
    return `<article class="st-row st-task-card"><div class="st-row-top"><div class="st-grow">
      <div class="st-meta">${pill(t.label, t.state==="blocked"?"orange":"")} ${t.session_target ? pill(t.session_target) : ""} <strong>${esc(t.title||"新选题")}</strong></div>
      ${liveStrip}
      <p>${esc(t.detail)}${esc(progress)}</p>
      <small>${esc(t.episode||"")} ${stamp(t.updated)} 更新${telBits ? " · " + esc(telBits) : ""}</small>
      </div><div class="st-actions">${t.can_resume?`<button class="st-btn" data-resume="${esc(t.id)}">恢复任务</button>`:
        t.via_card?'<span class="st-muted">请在飞书原卡操作</span>':t.project && project(t.project)?openButton(project(t.project),"查看进度"):""}</div></div>${extraDetails}</article>`;
  }
  function feature(p) {
    const v = selected(p);
    if (!v?.cuts.length) return openButton(p,"查看制作详情");
    const img = poster(v);
    return `<article class="st-lead">
      <button class="st-banner" aria-label="播放 ${esc(p.title)}" data-project="${esc(p.id)}">
        ${img ? `<img src="${esc(img)}" alt="${esc(p.title)}"/>` : icon("play",42)}
      </button>
      <div class="st-copy">
        <div class="st-meta">${label(p)} <b>${esc(p.episode)}</b><span>·</span>${esc(v.label)}</div>
        <h3>${esc(p.title)}</h3>
        <p class="st-receipt">${p.sent===2?icon("check",16)+" 飞书已送达两版":esc(p.date)} <i></i> ${v.cuts.every(c=>c.score!=null)? "自评 "+v.cuts.map(c=>esc(c.score)).join(" / "):"仅供审看"}</p>
        <div class="st-actions">${v.cuts.map((c,i) => openButton(p, `${icon("play",14)} ${videoName(v,i)} <span>${seconds(c.duration)}s</span>`,i,i?"":"dark")).join("")}</div>
      </div></article>`;
  }
  function coverCard(p) {
    const v = selected(p), img = poster(v);
    return `<button class="st-cover" data-project="${esc(p.id)}">
      <span class="st-picture">${img ? `<img src="${esc(img)}" loading="lazy" alt=""/>`:icon("review",36)}
      ${v?.cuts.length ? `<span class="st-duration">${v.cuts.map(c=>seconds(c.duration)+"s").join(" / ")}</span>` : ""}</span>
      <strong>${esc(p.title)}</strong><span class="st-line">${esc(p.episode||"试片")} · ${esc(p.date)} ${label(p)}</span></button>`;
  }
  function home() {
    const {attention,running,review} = data.today;
    const waiting = review.map(t=>project(t.project)).filter(Boolean);
    const recent = data.library.filter(p=>p.release_ready).slice(0,4);
    const s = data.service;
    return `<div class="st-page">
      ${!s.online || !s.cards || !s.messages || s.paused || s.intake_closed || s.warnings.length?
        `<div class="st-notice">制作服务需要检查 · ${esc($("#pulseLabel").textContent)}<button class="st-link" data-controls>查看设置</button></div>`:""}
      ${attention.length ? intro("需要处理",attention.length)+attention.map(taskRow).join(""):""}
      ${running.length ? intro("正在制作",running.length)+running.map(taskRow).join(""):""}
      ${intro("待我审看",waiting.length,jump("review","作品库"))}
      ${waiting.map(feature).join("") || empty("目前没有待审成片。确认制作后，进度会自动显示在这里。")}
      ${intro("最近放行",null,jump("review","查看全部 "+data.summary.approved+" 集","ready"))}
      <div class="st-grid">${recent.map(coverCard).join("")}</div>
      <div class="st-foot">${icon("folder",16)} 只显示完整作品，${data.summary.packages} 组镜头包已归入制作记录。<button data-history class="st-link">查看记录</button></div>
    </div>`;
  }

  const tabs = (options, value, key) => `<div class="st-tabs">${options.map(([id, name, n]) =>
    `<button data-${key}="${esc(id)}" aria-pressed="${id===value}">${esc(name)}${n==null?"":` <span>${n}</span>`}</button>`).join("")}</div>`;
  const search = (text, hint) => `<label class="st-search">${icon("search",16)}<input type="search" value="${esc(text)}" aria-label="${hint}" placeholder="${hint}"></label>`;
  const matches = (str, q) => str.toLowerCase().includes(q.trim().toLowerCase());
  const stateLabel = s => ({pending:"等接单",rendering:"渲染中",done:"已完成",failed:"异常"})[s] || s;
  const stateColor = s => s==="done" ? "green" : (s==="rendering" || s==="failed") ? "orange" : "";
  const pairFor = slug => compare?.pairs?.find(p => p.slug === slug);
  const runFor = slug => compare?.runs?.find(r => r.slug === slug);
  const durLabel = sec => sec == null ? "—" : `${Math.round(sec)}s`;

  function packets(list) {
    return `<div class="st-packets">${list.map(x=>{
      const pair = pairFor(x.slug);
      const readyRun = pair?.runs?.find(r => r.playable);
      const cmpBtn = pair ? (readyRun
        ? `<button class="st-link" data-compare-open="${esc(pair.slug)}" data-compare-run="${esc(readyRun.slug)}">看 H3 对比</button>`
        : `<button class="st-link" data-compare-launch="${esc(pair.slug)}">跑 H3 对照</button>`) : "";
      const gpuText = x.elapsed_sec ? ` · GPU ${fmtMs(x.elapsed_sec * 1000)}` : "";
      return `<div class="st-packet-row"><div><strong>${esc(x.title||x.slug)}</strong><span>${esc(x.slug)} · ${esc(x.revision)}</span><b>${esc(x.completed??0)}/${esc(x.total)} 镜 · ${x.received?"已收片":esc(stateLabel(x.state))}${esc(gpuText)}</b></div>${cmpBtn}</div>`;
    }).join("")}</div>`;
  }
  function compareView() {
    if (!compare) return empty("暂时无法读取流程对比队列，请点击刷新重试。");
    const s = compare.summary || {};
    const q = query.trim();
    const runs = (compare.runs || []).filter(r => !q || matches([r.episode, r.title, r.slug, r.compare_of||"", r.preset_label||""].join(" "), q));
    const pairs = (compare.pairs || []).filter(p => !q || matches([p.episode, p.title, p.slug, ...p.runs.map(r=>r.slug)].join(" "), q));
    const bar = `<div class="st-cmp-bar">
      <div class="st-meta"><span>Wan 2.2 镜头包 <b>${s.base_count||0}</b></span><span>·</span><span>H3 对比 <b>${s.run_count||0}</b></span>${s.active_runs?`<span>·</span>${pill("进行中 "+s.active_runs,"orange")}`:""}${s.ready_pairs?`<span>·</span>${pill("可同屏对比 "+s.ready_pairs,"green")}`:""}</div>
      <button class="st-btn" data-compare-sync>${icon("refresh",15)} 同步队列并收片</button></div>`;
    const runCards = runs.length ? intro("已发起的 MiniMax H3 对比", runs.length) + runs.map(r => {
      const base = r.compare_of ? pairFor(r.compare_of) : null;
      const canSide = Boolean(r.playable && base?.playable);
      const speedText = r.elapsed_sec != null
        ? `H3 ${durLabel(r.elapsed_sec)}${r.sec_per_shot?` (${r.sec_per_shot}s/镜)`:""}${base?.elapsed_sec?` · Wan ${durLabel(base.elapsed_sec)}`:""}`
        : `${r.completed}/${r.total} 镜`;
      return `<article class="st-row"><div class="st-grow">
        <div class="st-meta">${pill(stateLabel(r.state), stateColor(r.state))} ${pill(r.preset_label||"MiniMax H3")} ${r.keep_native_audio?pill("含原生音轨","green"):""} <strong>${esc(r.title)}</strong></div>
        <p>${esc(r.episode)} · ${esc(r.resolution)} · ${r.fps} fps · ${esc(speedText)}${r.compare_of?` · 对照 ${esc(r.compare_of)}`:""}</p>
        ${r.error?`<small class="st-err">异常：${esc(r.error)}</small>`:`<small>${esc(r.slug)} · ${esc((r.updated_at||r.submitted_at||"").replace("T"," ").slice(0,16))}</small>`}
      </div><div class="st-actions">
        ${canSide ? `<button class="st-btn primary" data-compare-open="${esc(base.slug)}" data-compare-run="${esc(r.slug)}">${icon("play",14)} 同屏对比</button>` :
          r.playable ? `<button class="st-btn" data-compare-open="${esc(r.compare_of||"")}" data-compare-run="${esc(r.slug)}">${icon("play",14)} 播放 H3</button>` : ""}
        ${base ? `<button class="st-btn" data-compare-launch="${esc(base.slug)}">再跑一档</button>` : ""}
      </div></article>`;
    }).join("") : `<div class="st-notice">尚未发起 H3 流程对比。在下方任意 Wan 2.2 镜头包点「跑 H3 对照」，提交后渲染机会在下次轮询自动用独立 ComfyUI-h3 执行并回传。</div>`;
    const baseList = intro("全部 Wan 2.2 镜头包", pairs.length) + (pairs.length ? `<div class="st-cmp-list">${pairs.map(p => {
      const ready = p.runs.find(r => r.playable);
      const active = p.runs.find(r => r.state==="pending" || r.state==="rendering");
      return `<article class="st-cmp-item"><div class="st-grow">
        <div class="st-meta"><b>${esc(p.episode)}</b> <strong>${esc(p.title)}</strong> ${p.runs.length?pill("已有 "+p.runs.length+" 次H3对比", ready?"green":active?"orange":""):""}</div>
        <small>${esc(p.slug)} · Wan 2.2 ${esc(p.resolution)} ${p.fps}fps · ${p.total} 镜${p.elapsed_sec?` · 耗时 ${durLabel(p.elapsed_sec)}`:""}</small>
      </div><div class="st-actions">
        ${ready && p.playable ? `<button class="st-btn primary" data-compare-open="${esc(p.slug)}" data-compare-run="${esc(ready.slug)}">${icon("play",14)} 同屏对比</button>` : ""}
        <button class="st-btn" data-compare-launch="${esc(p.slug)}">跑 H3 对照</button>
      </div></article>`;
    }).join("")}</div>` : empty("没有符合条件的镜头包"));
    return bar + runCards + baseList;
  }
  function libraryItems() {
    if (filter==="compare") return compareView();
    if (filter==="history") {
      const hits = data.packages.filter(x=>matches(x.slug + x.title,query));
      const old = data.trials.filter(p=>matches(p.episode+p.title, query));
      return `<div class="st-grid">${old.map(coverCard).join("")}</div>${intro("镜头包",hits.length)}${packets(hits)}`;
    }
    const list = data.library.filter(p=>(filter==="all" || (filter==="ready" ? p.release_ready :
      data.today.review.some(t=>t.project===p.id))) && matches([p.episode,p.title,p.slug,p.date].join(" "),query));
    return list.length ? `<div class="st-grid">${list.map(coverCard).join("")}</div>`:empty("没有符合条件的作品");
  }
  function library() {
    const cmpCount = compare?.summary?.run_count || 0;
    return `<div class="st-page"><div class="st-filters">${tabs([["all","全部",data.library.length],["review","待审看",data.today.review.length],
      ["ready","已放行",data.summary.approved],["compare","流程对比",cmpCount||null],["history","试片与镜头"]],filter,"filter")}${search(query,"搜索片名或集号")}</div><div id="stHits">${libraryItems()}</div></div>`;
  }
  function ideaItems() {
    const list = topics.items.filter(x=>(source==="all" || x.kind===source) && matches([x.title,x.detail,x.idea].join(" "),topicQuery));
    const labels = {available:"可选",pending:"待确认",active:"制作中",done:"已制作"};
    return list.map(x=>{
      const primary = x.can_request ? `<button class="st-btn" data-propose="${esc(x.id)}">${icon("send",16)} 发选题卡</button>` : associatedTopic(x);
      const manage = x.manageable==="spark"
        ? `<button class="st-btn st-btn-sm st-ghost" data-topic-action="archive" data-topic-id="${esc(x.id)}" title="移入已消耗归档">归档</button><button class="st-btn st-btn-sm st-ghost st-danger" data-topic-action="delete" data-topic-id="${esc(x.id)}" title="从待写灵感池删除">删除</button>`
        : x.manageable==="pool"
        ? `<button class="st-btn st-btn-sm st-ghost st-danger" data-topic-action="delete" data-topic-id="${esc(x.id)}" title="从候选点播池移除">移除</button>`
        : "";
      return `<article class="st-row"><div class="st-grow">
      <div class="st-meta">${esc(x.source)} · ${esc(x.episode||x.date||"未排期")} ${pill(x.status_label||labels[x.status]||x.status,x.can_request?"green":"")}</div>
      <h3>${esc(x.title)}</h3><p>${esc(x.detail)}</p></div>
      <div class="st-actions">${primary}${manage}</div></article>`;
    }).join("") || empty(topicQuery?"未找到相关题材":"这里还没有可用的选题。");
  }
  function ideas() {
    if (!topics) return empty(requestError || "暂时无法读取选题");
    return `<div class="st-page">
      <div class="st-filters">${tabs([["all","全部",topics.counts.all],["own","本人灵感",topics.counts.own],["request","评论区点播",topics.counts.request]],source,"source")}${search(topicQuery,"搜索灵感或书名")}</div>
      <div id="stHits">${ideaItems()}</div>
      <div class="st-foot">${icon("topics",16)} 先在飞书确认选题，才会分配集号和投递镜头。本人灵感可直接归档或删除。</div></div>`;
  }
  function show(title, content, wide=false, extraClass="") {
    if (compareCleanup) { compareCleanup(); compareCleanup = null; }
    dialog.onclick = null;
    dialog.className = "st-dialog" + (wide?" st-wide":"") + (extraClass?" "+extraClass:"");
    dialog.innerHTML = `<header class="st-pophead"><h2>${esc(title)}</h2>
      <button aria-label="关闭" data-close>${icon("close",20)}</button></header>${content}`;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }
  function launchCompare(sourceSlug) {
    const base = pairFor(sourceSlug);
    if (!base) return toast("未找到该镜头包，请刷新后重试");
    viewer = null;
    const presets = compare?.presets || [];
    show("发起 MiniMax H3 流程对比", `<form class="st-form" id="stCompareRun" data-source="${esc(base.slug)}">
      <div class="st-info"><h3>${esc(base.episode)} · ${esc(base.title)}</h3>
      <p>${esc(base.slug)} · Wan 2.2 ${esc(base.resolution)} ${base.fps}fps · ${base.total} 镜${base.elapsed_sec?` · 原耗时 ${durLabel(base.elapsed_sec)}`:""}</p></div>
      <div class="st-preset-group">${presets.map((pr, idx)=>`<label class="st-preset">
        <input type="radio" name="preset" value="${esc(pr.id)}" ${idx===0?"checked":""}>
        <span><strong>${esc(pr.label)}</strong><small>${esc(pr.detail)}</small></span>
      </label>`).join("")}</div>
      <label class="st-check"><input type="checkbox" name="keep_native_audio"> 保留 H3 原生 32 kHz 立体声音轨（便于试听环境音与检查口型）</label>
      <p>将复用同一批原始首帧、提示词与种子创建独立 <code>review_only</code> 对比单并推送到队列，渲染机自动按单分流到独立 <code>ComfyUI-h3</code>，不影响现有 Wan 2.2 生产。</p>
      <div class="st-actions"><button type="button" class="st-btn" data-close>取消</button>
        <button class="st-btn primary" type="submit">${icon("send",16)} 提交 H3 对比单</button></div>
      <div role="status"></div></form>`);
  }
  function openComparePlayer(baseSlug, runSlug) {
    const base = baseSlug ? pairFor(baseSlug) : null;
    const runs = base?.runs?.filter(r => r.playable) || (runSlug && runFor(runSlug) ? [runFor(runSlug)] : []);
    const run = runs.find(r => r.slug === runSlug) || runs[0];
    if (!run) return toast("该对比样片尚未完成或未收回本地");
    viewer = null;
    const selector = runs.length > 1
      ? `<select aria-label="选择 H3 档位" id="cmpRunSel">${runs.map(r=>`<option value="${esc(r.slug)}" ${r===run?"selected":""}>${esc(r.preset_label||r.slug)}${r.keep_native_audio?" · 原声":""}</option>`).join("")}</select>`
      : pill(run.preset_label || "MiniMax H3");
    const fmt = t => Number.isFinite(t) ? `${Math.floor(t/60)}:${(t%60).toFixed(1).padStart(4,"0")}` : "0:00.0";
    show(`流程对比 · ${(base||run).episode} ${(base||run).title}`, `<div class="st-cmp-modal">
      <div class="st-cmp-head">
        <div class="st-meta">${pill("仅供流程对比 · review_only","orange")} ${selector} ${run.keep_native_audio?pill("含 H3 原生音轨","green"):pill("静音洁净底片")}</div>
        ${base ? `<button class="st-link" data-compare-launch="${esc(base.slug)}">+ 再跑一档</button>` : ""}
      </div>
      <div class="st-cmp-stage ${base?.playable?"":"single"}">
        ${base?.playable ? `<div class="st-cmp-pane">
          <div class="st-cmp-pane-head"><strong>Wan 2.2</strong><span>${esc(base.resolution)} · ${base.fps} fps · ${durLabel(base.elapsed_sec)}${base.sec_per_shot?` (${base.sec_per_shot}s/镜)`:""}</span></div>
          <div class="st-cmp-video"><video id="cmpLeft" src="${esc(base.video_url)}" playsinline preload="auto" muted></video></div>
        </div>` : ""}
        <div class="st-cmp-pane">
          <div class="st-cmp-pane-head"><strong>MiniMax H3</strong><span>${esc(run.resolution)} · ${run.fps} fps · ${durLabel(run.elapsed_sec)}${run.sec_per_shot?` (${run.sec_per_shot}s/镜)`:""}</span></div>
          <div class="st-cmp-video"><video id="cmpRight" src="${esc(run.video_url)}" playsinline preload="auto" ${run.keep_native_audio?"":"muted"}></video></div>
        </div>
      </div>
      <div class="st-cmp-controls">
        <button class="st-btn primary" id="cmpToggle">${icon("play",14)} 同步播放</button>
        <button class="st-btn" id="cmpRestart">从头</button>
        <button class="st-btn" id="cmpRate">1.0×</button>
        ${base?.playable ? `<button class="st-btn" id="cmpMode" title="Wan 2.2 与 H3 帧网格略有差异，按比例对齐可让双方同时起止">按比例对齐</button>` : ""}
        ${run.keep_native_audio ? `<button class="st-btn" id="cmpAudio">H3 原声：开</button>` : ""}
        <input type="range" id="cmpScrub" min="0" max="1000" value="0" aria-label="同步进度">
        <span class="st-cmp-time" id="cmpTime">0:00.0</span>
      </div>
    </div>`, true);

    const left = $("#cmpLeft", dialog);
    const right = $("#cmpRight", dialog);
    const toggle = $("#cmpToggle", dialog);
    const restart = $("#cmpRestart", dialog);
    const rateBtn = $("#cmpRate", dialog);
    const modeBtn = $("#cmpMode", dialog);
    const audioBtn = $("#cmpAudio", dialog);
    const scrub = $("#cmpScrub", dialog);
    const timeEl = $("#cmpTime", dialog);
    const sel = $("#cmpRunSel", dialog);
    let playing = false, baseRate = 1.0, syncMode = "ratio", scrubbing = false, raf = 0;

    const applyRates = () => {
      if (left) left.playbackRate = baseRate;
      if (right) {
        const ratio = (syncMode === "ratio" && left?.duration && right.duration) ? (right.duration / left.duration) : 1;
        right.playbackRate = Math.max(0.25, Math.min(4, baseRate * ratio));
      }
    };
    const updateReadout = () => {
      const ld = left?.duration || 0, rd = right?.duration || 0;
      const lt = left?.currentTime || 0, rt = right?.currentTime || 0;
      if (!scrubbing) {
        if (left && ld) scrub.value = String(Math.round((lt / ld) * 1000));
        else if (right && rd) scrub.value = String(Math.round((rt / rd) * 1000));
      }
      timeEl.textContent = left ? `Wan ${fmt(lt)}/${fmt(ld)} · H3 ${fmt(rt)}/${fmt(rd)}` : `H3 ${fmt(rt)}/${fmt(rd)}`;
      if (playing) raf = requestAnimationFrame(updateReadout);
    };
    const pauseBoth = () => {
      playing = false;
      cancelAnimationFrame(raf);
      left?.pause(); right?.pause();
      toggle.innerHTML = `${icon("play",14)} 同步播放`;
      updateReadout();
    };
    const playBoth = async () => {
      if ((left && left.ended) || (right && right.ended)) {
        if (left) left.currentTime = 0;
        if (right) right.currentTime = 0;
      }
      applyRates();
      playing = true;
      toggle.textContent = "暂停";
      await Promise.all([left?.play().catch(()=>{}), right?.play().catch(()=>{})]);
      updateReadout();
    };
    toggle.onclick = () => playing ? pauseBoth() : playBoth();
    restart.onclick = () => {
      if (left) left.currentTime = 0;
      if (right) right.currentTime = 0;
      updateReadout();
    };
    rateBtn.onclick = () => {
      baseRate = baseRate === 1.0 ? 0.5 : 1.0;
      rateBtn.textContent = baseRate.toFixed(1) + "×";
      applyRates();
    };
    if (modeBtn) modeBtn.onclick = () => {
      syncMode = syncMode === "ratio" ? "time" : "ratio";
      modeBtn.textContent = syncMode === "ratio" ? "按比例对齐" : "按秒数对齐";
      applyRates();
    };
    if (audioBtn && right) audioBtn.onclick = () => {
      right.muted = !right.muted;
      audioBtn.textContent = right.muted ? "H3 原声：关" : "H3 原声：开";
    };
    scrub.oninput = () => {
      scrubbing = true;
      const u = Number(scrub.value) / 1000;
      if (syncMode === "ratio") {
        if (left?.duration) left.currentTime = u * left.duration;
        if (right?.duration) right.currentTime = u * right.duration;
      } else {
        const span = Math.max(left?.duration || 0, right?.duration || 0);
        const target = u * span;
        if (left?.duration) left.currentTime = Math.min(target, left.duration);
        if (right?.duration) right.currentTime = Math.min(target, right.duration);
      }
      updateReadout();
      scrubbing = false;
    };
    if (sel) sel.onchange = e => openComparePlayer(baseSlug, e.target.value);
    const onEnd = () => {
      if ((!left || left.ended) && (!right || right.ended)) pauseBoth();
    };
    left?.addEventListener("ended", onEnd);
    right?.addEventListener("ended", onEnd);
    left?.addEventListener("loadedmetadata", () => { applyRates(); updateReadout(); }, {once:true});
    right?.addEventListener("loadedmetadata", () => { applyRates(); updateReadout(); }, {once:true});
    compareCleanup = () => { cancelAnimationFrame(raf); left?.pause(); right?.pause(); };
    updateReadout();
  }
  function propose(id) {
    const item = id && topics?.items.find(t=>t.id===id);
    if (id && !item?.can_request) return;
    show("发起选题",`<form class="st-form" id="stIdea" data-id="${esc(id)}">
      ${item ? `<strong>${esc(item.source)} · ${esc(item.title)}</strong><p>${esc(item.detail)}</p>` :
        '<label>故事方向<textarea name="idea" required maxlength="480" rows="3" placeholder="书名、一个故事，或孩子最近在问的问题"></textarea></label>'}
      <label>本期要求 <span>选填</span><textarea name="requirements" maxlength="240" rows="2" placeholder="比如，第一秒从瓶底往上看"></textarea></label>
      <p>将候选方案发到你的飞书私聊。仅在你点击「确认制作」后开工，完成后只交审看稿。</p>
      <div class="st-actions"><button type="button" class="st-btn" data-close>取消</button>
        <button class="st-btn primary" type="submit">${icon("send",16)} 发送飞书选题卡</button></div>
      <div role="status"></div></form>`);
    $("textarea",dialog)?.focus();
  }
  function modelOptionsHtml(modelsMeta, backend, stageId, currentModel) {
    const stage = (modelsMeta.stages || []).find(x => x.id === stageId);
    const list = (modelsMeta.catalog?.[backend] || []).filter(item => !stage?.audio_only || item.audio);
    return list.map(item =>
      `<option value="${esc(item.id)}" ${item.id === currentModel ? "selected" : ""}>${esc(item.label)}</option>`
    ).join("");
  }
  function controls() {
    const s = data.service;
    const m = s.models;
    const availHtml = m ? `<div class="st-meta">${Object.entries(m.backends || {}).map(([id, name]) =>
      pill(`${name}：${m.available?.[id] ? "已就绪" : "未检测到"}`, m.available?.[id] ? "green" : "orange")
    ).join("")}</div>` : "";
    const modelsSection = m ? `<hr class="st-divider"><form class="st-model-form" id="stModelForm">
      <div><h3>执行后端与分阶段模型</h3><p>支持全局切换 Codex CLI / Antigravity (agy)，也可按阶段分别指定模型。听审与独立复核仅限原生音频模型。</p></div>
      <div class="st-model-presets">${(m.presets || []).map(pr =>
        `<button type="button" class="st-btn st-btn-sm" data-model-preset="${esc(pr.id)}">${esc(pr.label)}</button>`
      ).join("")}</div>
      <div class="st-model-list">${(m.stages || []).map(st => {
        const cur = m.routing?.[st.id] || m.defaults?.[st.id] || {backend: "codex", model: ""};
        const backendOpts = Object.entries(m.backends || {}).map(([bid, blabel]) =>
          `<option value="${esc(bid)}" ${bid === cur.backend ? "selected" : ""}>${esc(blabel)}${m.available?.[bid] ? "" : " (未检测到)"}</option>`
        ).join("");
        return `<div class="st-model-row">
          <div class="st-model-head"><strong>${esc(st.label)}</strong>${st.audio_only ? pill("仅原生音频模型", "orange") : ""}</div>
          <small>${esc(st.description)}</small>
          <div class="st-model-pickers">
            <label><span>后端</span><select name="${esc(st.id)}_backend" data-stage-backend="${esc(st.id)}">${backendOpts}</select></label>
            <label><span>模型</span><select name="${esc(st.id)}_model" data-stage-model="${esc(st.id)}">${modelOptionsHtml(m, cur.backend, st.id, cur.model)}</select></label>
          </div>
        </div>`;
      }).join("")}</div>
      <div class="st-actions"><button type="submit" class="st-btn primary">${icon("check",16)} 保存模型配置</button></div>
      <div role="status"></div></form>` : "";
    show("制作设置",`<div class="st-form"><div class="st-info">
      <h3>${esc($("#pulseLabel").textContent)}</h3>
      <p>飞书卡片监听${s.cards?"正常":"未连接"} · 私聊监听${s.messages?"正常":"未连接"}</p>
      <p>${esc(s.characters?.label)} ${s.characters?.ready?"素材齐全":"请检查本机素材"}<br>${s.warnings.map(esc).join(" · ")}</p>
      <p>${s.time?"上次心跳 "+stamp(s.time):"尚未读到心跳记录"}${s.paused?" · 执行服务已暂停":""}</p>
      ${availHtml}</div>
      ${modelsSection}
      <hr class="st-divider">
      <div class="st-settings-row"><div><h3>磁盘空间与过程缓存</h3><p>查看各集占用，安全清理已放行或已取消剧集的抽帧临时文件、工作区和可重建补帧/字幕缓存（绝不改动正式发布目录）。</p></div>
      <button type="button" class="st-btn" data-storage>${icon("storage",15)} 管理磁盘</button></div>
      <hr class="st-divider">
      <div><h3>新制作接单</h3><p>暂停后，飞书确认按钮不会启动新制作。进行中的任务继续，恢复后需要重新点卡。</p></div>
      <button class="st-btn" data-intake="${!s.intake_closed}">${s.intake_closed?"恢复接单":"暂停新制作"}</button>
      <p>正式放行和发布继续由本人处理。</p></div>`, false, "st-settings");
    if (m) {
      for (const sel of dialog.querySelectorAll("select[data-stage-backend]")) {
        sel.onchange = () => {
          const stId = sel.dataset.stageBackend;
          const nextBackend = sel.value;
          const modelSel = dialog.querySelector(`select[data-stage-model="${stId}"]`);
          const defModel = m.default_models?.[nextBackend]?.[stId] ?? "";
          if (modelSel) modelSel.innerHTML = modelOptionsHtml(m, nextBackend, stId, defModel);
        };
      }
      for (const btn of dialog.querySelectorAll("[data-model-preset]")) {
        btn.onclick = () => {
          const preset = (m.presets || []).find(p => p.id === btn.dataset.modelPreset);
          if (!preset) return;
          for (const st of (m.stages || [])) {
            const target = preset.routing?.[st.id];
            if (!target) continue;
            const bSel = dialog.querySelector(`select[data-stage-backend="${st.id}"]`);
            const mSel = dialog.querySelector(`select[data-stage-model="${st.id}"]`);
            if (bSel) bSel.value = target.backend;
            if (mSel) mSel.innerHTML = modelOptionsHtml(m, target.backend, st.id, target.model);
          }
          const stEl = $("#stModelForm [role=status]", dialog);
          if (stEl) stEl.textContent = "已填入预设「" + preset.label + "」，点击保存生效。";
        };
      }
    }
  }
  let storageData = null;
  let storageCats = new Set(["inspect_media", "work_scratch", "rife_cache", "captions_cache"]);

  function renderStorageBody() {
    if (!storageData) return `<div class="st-form">${empty("正在扫描本地剧集与缓存空间…")}</div>`;
    const s = storageData.summary || {};
    const labels = storageData.category_labels || {};
    const selectedArr = [...storageCats];
    const selectedReclaimable = (storageData.episodes || []).reduce((acc, ep) => {
      if (ep.locked) return acc;
      for (const c of selectedArr) {
        if (ep.categories?.[c]?.eligible) acc += ep.categories[c].bytes || 0;
      }
      return acc;
    }, 0);
    const catChecks = Object.entries(labels).map(([cid, label]) => {
      const sz = s.by_category?.[cid] || 0;
      return `<label class="st-check st-store-cat">
        <input type="checkbox" data-storage-cat="${esc(cid)}" ${storageCats.has(cid) ? "checked" : ""}>
        <span>${esc(label)} <b>${fmtBytes(sz)}</b></span>
      </label>`;
    }).join("");
    const epRows = (storageData.episodes || []).map(ep => {
      const epSelectedBytes = ep.locked ? 0 : selectedArr.reduce((acc, c) =>
        acc + (ep.categories?.[c]?.eligible ? (ep.categories[c].bytes || 0) : 0), 0);
      const pills = Object.entries(labels).map(([cid, lbl]) => {
        const meta = ep.categories?.[cid];
        if (!meta || !meta.bytes) return "";
        const short = lbl.split(" ")[0];
        return `<span class="st-pill ${meta.eligible ? "orange" : ""}" title="${esc(meta.reason || (meta.eligible ? "可安全清理" : "保留"))}">${esc(short)} ${fmtBytes(meta.bytes)}${meta.eligible ? "" : " · 保护"}</span>`;
      }).filter(Boolean).join(" ");
      return `<div class="st-store-ep">
        <div class="st-grow">
          <div class="st-meta">
            <b>${esc(ep.episode || "试片")}</b>
            <strong>${esc(ep.title)}</strong>
            ${pill(ep.status_label, ep.release_ready ? "green" : ep.locked ? "orange" : "")}
          </div>
          <div class="st-meta st-store-nums">
            <span>总占用 <b>${fmtBytes(ep.total_bytes)}</b></span>
            ${ep.deliverables_bytes ? `<span>· 正式交付 ${fmtBytes(ep.deliverables_bytes)}（受保护）</span>` : ""}
            <span>· 可释放 <b>${fmtBytes(epSelectedBytes)}</b></span>
          </div>
          ${pills ? `<div class="st-meta st-store-cats">${pills}</div>` : ""}
          ${ep.lock_reason ? `<small class="st-muted">${esc(ep.lock_reason)}</small>` : ""}
        </div>
        <div class="st-actions">
          ${epSelectedBytes > 0
            ? `<button class="st-btn st-btn-sm" data-storage-clean-ep="${esc(ep.id)}">清理 ${fmtBytes(epSelectedBytes)}</button>`
            : `<span class="st-muted">${ep.locked ? "制作保护中" : "无需清理"}</span>`}
        </div>
      </div>`;
    }).join("") || empty("未检测到本系列剧集目录");
    return `<div class="st-form st-store-modal">
      <div class="st-tel-kpis st-store-kpis">
        <div class="st-tel-kpi"><small>本地总占用</small><strong>${fmtBytes(s.total_bytes)}</strong><span>含队列 ${fmtBytes(s.queue_bytes)}（只读）</span></div>
        <div class="st-tel-kpi"><small>剧集目录</small><strong>${fmtBytes(s.content_bytes)}</strong><span>保留正式版与审看成片</span></div>
        <div class="st-tel-kpi"><small>补帧与字幕缓存</small><strong>${fmtBytes((s.rife_bytes || 0) + (s.captions_bytes || 0))}</strong><span>RIFE ${fmtBytes(s.rife_bytes)} · 字幕 ${fmtBytes(s.captions_bytes)}</span></div>
        <div class="st-tel-kpi is-accent"><small>当前勾选可释放</small><strong>${fmtBytes(selectedReclaimable)}</strong><span>已保护正式版与在制/待审集</span></div>
      </div>
      <div class="st-store-toolbar">
        <div class="st-store-cat-grid">${catChecks}</div>
        <div class="st-actions">
          <button type="button" class="st-btn st-btn-sm" data-storage-refresh>${icon("refresh",14)} 重新扫描</button>
          <button type="button" class="st-btn primary st-btn-sm" data-storage-clean-all ${selectedReclaimable <= 0 ? "disabled" : ""}>一键释放 ${fmtBytes(selectedReclaimable)}</button>
        </div>
      </div>
      <div role="status" id="stStorageStatus"></div>
      <div class="st-store-list">${epRows}</div>
      <p class="st-muted">安全规则：绝不删除 <code>deliverables/</code> 正式目录、<code>deliverables-staging/</code> 审看成片、<code>creative-review.json</code> 自审卡、剧本、首帧、数据库或 <code>.render-queue-wt/</code>。</p>
    </div>`;
  }

  async function openStorageModal(forceReload = true) {
    viewer = null;
    if (forceReload) storageData = null;
    show("磁盘空间与安全清理", renderStorageBody(), true, "st-storage");
    bindStorageHandlers();
    if (!forceReload && storageData) return;
    try {
      storageData = await api("/api/studio/storage");
      if (dialog.open && dialog.classList.contains("st-storage")) {
        show("磁盘空间与安全清理", renderStorageBody(), true, "st-storage");
        bindStorageHandlers();
      }
    } catch (err) {
      const stEl = $("#stStorageStatus", dialog);
      if (stEl) stEl.textContent = "扫描失败：" + err.message;
    }
  }

  function bindStorageHandlers() {
    for (const chk of dialog.querySelectorAll("input[data-storage-cat]")) {
      chk.onchange = () => {
        const cid = chk.dataset.storageCat;
        if (chk.checked) storageCats.add(cid);
        else storageCats.delete(cid);
        show("磁盘空间与安全清理", renderStorageBody(), true, "st-storage");
        bindStorageHandlers();
      };
    }
    dialog.onclick = async e => {
      const el = e.target.closest("button");
      if (e.target === dialog || el?.hasAttribute("data-close")) return dialog.close();
      if (!el || sending) return;
      const a = el.dataset;
      if ("storageRefresh" in a) {
        await openStorageModal(true);
        return;
      }
      if ("storageCleanAll" in a || "storageCleanEp" in a) {
        const cats = [...storageCats];
        if (!cats.length) {
          const stEl = $("#stStorageStatus", dialog);
          if (stEl) stEl.textContent = "请至少勾选一个清理类别。";
          return;
        }
        const epId = a.storageCleanEp || null;
        const epObj = epId ? storageData?.episodes?.find(x => x.id === epId) : null;
        const scopeText = epObj ? `${epObj.episode || epObj.slug}（${epObj.title}）` : "全部已放行/已取消剧集的可释放项";
        if (!confirm(`确认安全清理 ${scopeText}？\n将只删除已勾选的过程缓存/抽帧临时文件，绝不改动正式发布目录、审看成片与自审记录。`)) return;
        sending = el.disabled = true;
        const stEl = $("#stStorageStatus", dialog);
        if (stEl) stEl.textContent = "正在执行安全清理…";
        try {
          const payload = { categories: cats, confirm: true };
          if (epId) payload.episodes = [epId];
          const r = await post("storage/clean", payload);
          storageData = r.storage || storageData;
          show("磁盘空间与安全清理", renderStorageBody(), true, "st-storage");
          bindStorageHandlers();
          toast(r.freed_bytes > 0
            ? `清理完成，已释放 ${fmtBytes(r.freed_bytes)}（${r.removed_files} 个文件）`
            : "当前勾选范围内没有可清理项");
        } catch (err) {
          if (stEl) stEl.textContent = err.message;
          el.disabled = false;
        } finally {
          sending = false;
        }
      }
    };
  }

  const assetLink=(a,label) => a ? `<a class="st-link" href="${esc(a.url)}" download="${esc(a.name)}">${icon("down",14)} ${esc(label)}</a>`:"";
  const elapsed=t => Math.floor(t/60)+":"+String(Math.floor(t%60)).padStart(2,"0");
  function record(p,v,c) {
    const {page}=viewer;
    if (page==="files") return `<div class="st-files">
      <div class="st-covers">${v.covers.map(a=>`<a href="${esc(a.url)}" target="_blank" rel="noopener"><img src="${esc(a.url)}" alt="${esc(a.name)}">${esc(a.name.match(/\d+x\d+/)?.[0]||"封面")}</a>`).join("")}</div>
      ${v.docs.map((a,i)=>`<div class="st-file">${assetLink(a,a.name)} ${/\.(txt|md)$/i.test(a.name)?`<button class="st-link" data-doc="${i}">复制</button>`:""}</div>`).join("")}
      </div>`;
    if(page==="progress") return `<div class="st-info">
      ${p.telemetry ? `<h3>制片耗时与 Token</h3>${renderTelemetry(p.telemetry)}` : ""}
      ${p.diagnostics ? renderDiagnostics(p.diagnostics) : ""}
      <h3>版本记录</h3>
      ${p.versions.map(x=>`<p><button class="st-link" data-version="${esc(x.id)}">${esc(x.label)}</button> · ${x.cuts.map(c=>seconds(c.duration)+"s").join(" / ")} ${x.id===p.selected?"· 选中版":""}</p>`).join("")}
      ${p.packages.length ? intro("本集镜头包",p.packages.length)+packets(p.packages):"<p>没有已关联的镜头包。</p>"}</div>`;
    const opinion=typeof p.audit==="string" ? p.audit : p.audit?.detail;
    return `<div class="st-info">
      ${v.reason?`<p>${esc(v.reason)}</p>`:""}
      ${c?.change ? `<h3>这一剪的变化</h3><p>${esc(c.change)}</p>`:""}
      ${c?.risk ? `<h3>审看时留意</h3><p>${esc(c.risk)}</p>`:""}
      ${c?.scores?.length ? `<details><summary>十项自评 · 点击时码定位</summary>
      ${c.scores.map(s=>`<button class="st-score" data-seek="${Number(s.time)}"><b>${esc(s.name)} · ${esc(s.value)}</b><time>${elapsed(s.time)}</time><span>${esc(s.evidence)}</span></button>`).join("")}</details>`:""}
      ${opinion && v.id===p.selected ? `<details><summary>独立复核</summary><p>${esc(opinion)}</p></details>`:""}
      ${!c?.change && !c?.scores?.length ? "<p>本版没有单独的十项自评记录。</p>":""}
      <p class="st-muted">${v.approved?"本版已放行，由本人手动发布。":v.can_approve?(v.id===p.selected && p.sent===2?"两版已发至飞书私聊。满意可直接点上方「放行此版本」，需返修请在审看卡点「提修改」。":"审看无误后可点上方「放行此版本」生成正式取件目录。"):v.id===p.selected && p.sent===2?"两版已发至飞书私聊。需要返修时请在审看卡点「提修改」。":"本版仅供审看。"}</p>
    </div>`;
  }
  function releaseBar(p, v) {
    if (!v.can_approve) return "";
    if (!viewer.approving) {
      return `<div class="st-release-bar">
        <span>审看满意后可放行当前版本并生成正式取件目录</span>
        <button class="st-btn primary st-btn-sm" data-approve-ask>${icon("check",14)} 放行此版本</button>
      </div>`;
    }
    const summary = v.cuts.map((x,i) => `${videoName(v,i)} ${seconds(x.duration)}s`).join(" + ");
    return `<div class="st-release-confirm">
      <strong>确认放行 ${esc(p.episode)} · ${esc(v.label)}？</strong>
      <p>将锁定两版成片（${esc(summary)}）写入放行记录并整理到 <code>deliverables/</code>。放行后保留原件不可覆盖；不会自动发飞书或投稿。</p>
      <div class="st-actions">
        <button class="st-btn st-btn-sm" data-approve-cancel>取消</button>
        <button class="st-btn primary st-btn-sm" data-approve-confirm>${icon("check",14)} 确认放行正式版</button>
      </div>
      <div role="status" id="stApproveStatus"></div>
    </div>`;
  }
  function drawViewer() {
    const p=project(viewer.id);
    const v=p.versions.find(x=>x.id===viewer.version)||selected(p)||p.versions[0];
    if (!v) return show(p.title, `<div class="st-form">${empty("暂时没有可播放的成片")}${packets(p.packages)}</div>`);
    const c=v.cuts[viewer.cut]||v.cuts[0];
    const src=(viewer.phone ? c?.mobile : c?.hd) || c?.hd || c?.mobile;
    const verControls = p.versions.length>1 ? `<select aria-label="选择剪辑版本" id="stVersion">${p.versions.map(x=>`<option value="${esc(x.id)}" ${x===v?"selected":""}>${esc(x.label)}${x.id===p.selected?" · 选中版":""}</option>`).join("")}</select>` : esc(v.label);
    show(p.episode+" · "+p.title,`<div class="st-viewer">
      <div class="st-player">${src?`<video src="${esc(src.url)}" controls playsinline preload="auto"></video>`:empty("暂无可播放的视频")}</div>
      <div class="st-aside">
        <div class="st-meta">${v.approved?pill("已放行","green"):pill(v.limited?"受限稿":"仅供审看","orange")} ${verControls}
        ${src?`<button data-reveal class="st-link">${icon("folder",16)} 在访达中显示</button>`:""}</div>
        ${tabs(v.cuts.map((x,i)=>[i,videoName(v,i)+" "+seconds(x.duration)+"s"]),viewer.cut,"watch")}
        <div class="st-line st-save">${c?.hd && c?.mobile ? `<button class="st-link" data-phone>切换${viewer.phone?"高清":"手机"}版</button>`:""}
          ${assetLink(c?.hd,"高清") || ""} ${assetLink(c?.mobile,"手机")} ${assetLink(c?.subtitle,"双语字幕")}</div>
        <div id="stReleaseArea">${releaseBar(p,v)}</div>
        ${tabs([["review",c?.score!=null?"自评 "+esc(c.score)+"/10":"审看"],["files","封面与文案"],["progress","制作记录"]],viewer.page,"page")}
        <div id="stDetail">${record(p,v,c)}</div>
      </div></div>`,true);
    const player=$("video",dialog);
    if (player && viewer.position) {
      const time=viewer.position;
      const restore=()=>{player.currentTime=Math.min(time,Math.max(0,player.duration-.1));};
      if (player.readyState) restore();
      else player.addEventListener("loadedmetadata",restore,{once:true});
    }
    const playhead=()=>player?.readyState ? player.currentTime : viewer.position||0;
    if (viewer.autoplay) player?.play().catch(()=>{});
    viewer.autoplay=false;
    if ($("#stVersion")) $("#stVersion").onchange=e=>{
      viewer.position=playhead();viewer.autoplay=player && !player.paused;
      viewer.approving=false;viewer.version=e.target.value;drawViewer();
    };
    dialog.onclick = async e=>{
      const el=e.target.closest("button");
      if(e.target===dialog||el?.hasAttribute("data-close")) return dialog.close();
      if(!el) return;
      const a=el.dataset;
      if ("approveAsk" in a) {
        viewer.approving=true;
        $("#stReleaseArea", dialog).innerHTML=releaseBar(p,v);
      } else if ("approveCancel" in a) {
        viewer.approving=false;
        $("#stReleaseArea", dialog).innerHTML=releaseBar(p,v);
      } else if ("approveConfirm" in a) {
        if (sending) return;
        sending = el.disabled = true;
        const stEl = $("#stApproveStatus", dialog);
        if (stEl) stEl.textContent = "正在校验并整理正式交付目录…";
        try {
          const r = await post("approve", {project: p.id, revision: v.id, confirm: true});
          viewer.approving = false;
          viewer.position = playhead();
          viewer.autoplay = player && !player.paused;
          viewer.version = "formal";
          await refreshData(true);
          drawViewer();
          toast(r.desktop_synced
            ? `已放行 ${r.episode}，正式资料已整理至 ${r.shortcut}`
            : `已放行 ${r.episode}，正式资料已整理至 deliverables/${r.shortcut}（如需刷新桌面入口请运行 deliverables.py sync）`);
        } catch(err) {
          if (stEl) stEl.textContent = err.message;
          el.disabled = false;
        } finally { sending = false; }
      } else if ("page" in a) {
        viewer.page=a.page;
        for(const b of dialog.querySelectorAll("[data-page]")) b.setAttribute("aria-pressed",String(b===el));
        $("#stDetail").innerHTML=record(p,v,c);
      } else if ("seek" in a && player) {
        dialog.scrollTop=0;
        player.currentTime=Number(a.seek); player.play().catch(()=>{});
      } else if ("watch" in a || "version" in a || "phone" in a) {
        viewer.position="watch" in a ? 0 : playhead();
        if ("watch" in a) viewer.cut=Number(a.watch);
        if ("version" in a) { viewer.version=a.version; viewer.approving=false; }
        if ("phone" in a) viewer.phone=!viewer.phone;
        viewer.autoplay=player && !player.paused;
        drawViewer();
      } else if ("compareLaunch" in a) {
        launchCompare(a.compareLaunch);
      } else if ("compareOpen" in a) {
        openComparePlayer(a.compareOpen, a.compareRun);
      } else if ("doc" in a || "reveal" in a) {
        try {
          if ("doc" in a) {
            const res = await fetch(v.docs[Number(a.doc)].url);
            if(!res.ok) throw new Error("无法读取文案");
            await navigator.clipboard.writeText(await res.text());
            el.textContent="已复制";
          } else await post("reveal",{path:src.path});
        } catch(error){ el.textContent=error.message; }
      }
    };
  }
  function render(view, container) {
    if (!views[view]) return false;
    if (view === "workflows") {
      wfUi?.setData(workflowsData);
      if (wfUi) wfUi.render(container);
      else container.innerHTML = empty("工作流图流模块未加载");
      return true;
    }
    if(!data) {
      container.innerHTML=empty(requestError||"请检查制作服务");
      return true;
    }
    container.innerHTML = view==="overview"?home():view==="review"?library():ideas();
    if (linkedProject && view==="review") {
      const p=project(linkedProject); linkedProject=null;
      if (p) {viewer={id:p.id,version:p.selected,cut:0,page:"review",phone:false};drawViewer();}
    }
    const input=$(".st-search input",container);
    if(input)input.oninput=()=>{
      if(view==="review")query=input.value;else topicQuery=input.value;
      $("#stHits").innerHTML=view==="review"?libraryItems():ideaItems();
    };
    return true;
  }
  dialog.onclose=()=>{
    if (compareCleanup) { compareCleanup(); compareCleanup = null; }
    dialog.onclick=null;dialog.innerHTML="";viewer=null;
  };
  dialog.onsubmit = async e=>{
    e.preventDefault();
    if (sending) return;
    if (e.target.id==="stCompareRun") {
      const f = e.target;
      const fd = new FormData(f);
      const body = {
        source_slug: f.dataset.source,
        preset: fd.get("preset") || "best",
        keep_native_audio: fd.get("keep_native_audio") === "on",
      };
      const btn = $("button[type=submit]", f);
      sending = btn.disabled = true;
      try {
        const r = await postCompare("run", body);
        dialog.close();
        toast(`已投递 H3 对比单 ${r.slug}，渲染机下次轮询将自动接单。`);
        filter = "compare";
        await refreshData(true);
        if (current !== "review") switchView("review");
      } catch(err) { $("[role=status]", f).textContent = err.message; }
      finally { sending = btn.disabled = false; }
      return;
    }
    if (e.target.id==="stModelForm") {
      const f = e.target;
      const fd = new FormData(f);
      const body = {};
      for (const st of ["draft", "movie", "audit"]) {
        body[st] = {
          backend: String(fd.get(st + "_backend") || "codex"),
          model: String(fd.get(st + "_model") ?? ""),
        };
      }
      const btn = $("button[type=submit]", f);
      sending = btn.disabled = true;
      try {
        await post("models", body);
        dialog.close();
        toast("模型与后端配置已保存，新阶段和工作流图流已更新。");
        await refreshData(true);
      } catch(err) { $("[role=status]", f).textContent = err.message; }
      finally { sending = btn.disabled = false; }
      return;
    }
    if (e.target.id!=="stIdea") return;
    const f=e.target, body=Object.fromEntries(new FormData(f));
    if(f.dataset.id) body.id=f.dataset.id;
    const btn=$("button[type=submit]",f);
    sending=btn.disabled=true;
    try {
      const r=await post("candidate",body);
      dialog.close();
      toast(r.created?"已收到选题，请在飞书卡片查看策划进度。":"已有这条选题，请查看原卡或制作进度。");
      await refreshData(true);
    } catch(err){$("[role=status]",f).textContent=err.message;}
    finally {sending=btn.disabled=false;}
  };
  document.addEventListener("click",async e=>{
    const el=e.target.closest("button");
    if (!el) {if(e.target===dialog)dialog.close(); return;}
    const a=el.dataset;
    if ("close" in a) return dialog.close();
    if (el.closest(".st-dialog") && viewer) return;
    if (current === "workflows" && wfUi && await wfUi.handleClick(el, $("#contentArea"))) return;
    if ("filter" in a || "source" in a) {
      if(a.filter)filter=a.filter;else source=a.source;
      renderCurrentView();
    } else if ("nav" in a || "history" in a) {
      filter=a.history!=null?"history":a.mode||"all";
      query="";
      switchView(a.nav||"review");
    } else if ("project" in a && data) {
      const p=project(a.project);
      if(!p)return;
      viewer={id:p.id,version:p.selected,cut:Number(a.cut||0),page:"review",phone:false,autoplay:el.classList.contains("st-banner")||a.cut!=null};
      drawViewer();
    } else if ("compareLaunch" in a) {
      launchCompare(a.compareLaunch);
    } else if ("compareOpen" in a) {
      openComparePlayer(a.compareOpen, a.compareRun);
    } else if ("compareSync" in a) {
      el.disabled = true;
      try {
        const r = await postCompare("sync", {});
        compare = r.compare || compare;
        renderCurrentView();
        toast(r.pulled ? `队列已同步，收回 ${r.pulled} 条底片` : "队列已是最新状态");
      } catch(err) { toast(err.message); }
      finally { el.disabled = false; }
    } else if ("propose" in a) propose(a.propose);
    else if ("topicAction" in a) {
      const act = a.topicAction, tid = a.topicId;
      const item = topics?.items.find(t => t.id === tid);
      const labelTitle = item?.title || "这条灵感";
      const activeWarn = item && (item.status === "pending" || item.status === "active");
      if (act === "delete") {
        const msg = item?.manageable === "pool"
          ? `确认从点播池移除「${labelTitle}」？`
          : `确认从待写灵感池永久删除「${labelTitle}」？`;
        if (!confirm(activeWarn ? msg + "\n（仅移除灵感条目，不会取消进行中的飞书任务）" : msg)) return;
      } else if (activeWarn && !confirm(`「${labelTitle}」有进行中的飞书任务，仅归档灵感条目不会取消制作，继续归档？`)) {
        return;
      }
      el.disabled = true;
      try {
        await post("topic", {id: tid, action: act});
        await refreshData(true);
        toast(act === "archive" ? "已归档到已消耗灵感" : "已移除该条选题");
      } catch(err) { toast(err.message, {error: true}); }
      finally { el.disabled = false; }
    }
    else if ("controls" in a && data) controls();
    else if ("storage" in a) openStorageModal(true);
    else if ("resume" in a || "intake" in a) {
      const resume=!!a.resume, closed=a.intake==="true";
      const text=resume?"请先核对异常原因。继续推进原任务？":closed?"暂停新的飞书制作确认？已接单任务会继续。":"恢复接受新的飞书制作确认？";
      if(!confirm(text))return;
      el.disabled=true;
      try {
        await post(resume?"resume":"intake",resume?{id:a.resume}:{closed});
        dialog.close();await refreshData(true);
        toast(resume?"已从上次记录的阶段继续。":closed?"已暂停新制作":"已恢复接单");
      } catch(err){el.textContent=err.message;} finally {el.disabled=false;}
    }
  });
  return {views, refresh, chrome, render, count:()=>data?.today.review.length,
    busy:()=>sending||loading||!!$("#contentArea details[open]")};
};
