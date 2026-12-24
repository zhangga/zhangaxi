/* ==========================================================================
   小满和蓝豆的英语故事 · 管理后台前端逻辑（纯原生 ES6，零构建依赖）
   ========================================================================== */

(() => {
  const state = {
    data: null,
    view: "overview",
    autoRefresh: true,
    refreshTimer: null,
    // Filters
    matrixStatus: "all",
    matrixQuery: "",
    opsTab: "accounts",
    notifyLevel: "all",
    showResolvedActions: false,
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
    overview: { title: "今日总览", subtitle: "小满和蓝豆的英语故事 · 抖音、视频号、快手和 B 站" },
    review: { title: "制作与审看", subtitle: "查看分镜和本地制作队列。试片仅供审看，由本人另行手动发布正式作品。" },
    matrix: { title: "多平台发布矩阵", subtitle: "按日期查看各平台的手动发布记录、数据和物料" },
    analytics: { title: "数据统计", subtitle: "仅统计魔法书架的正式作品，试片和旧频道作品均不计入" },
    topics: { title: "选题与灵感", subtitle: "记录观众点播、故事线索和孩子可以跟读的英语" },
    ops: { title: "频道资料", subtitle: "账号巡检、系列设定与通知记录" },
  };
  const studio = window.StoryStudio
    ? window.StoryStudio({esc, api, toast, copyText, refreshData, renderCurrentView, switchView}) : null;
  if (studio) Object.assign(VIEW_META, studio.views);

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

  // Lightweight safe Markdown -> HTML renderer for channel notes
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
      const [data] = await Promise.all([api("/api/overview"), studio?.refresh()]);
      state.data = data;
      updateChrome();
      renderCurrentView();
      if (state.drawerTopic) {
        const updated = data.matrix.find((m) => m.slug === state.drawerTopic.slug);
        if (updated) {
          state.drawerTopic = updated;
          renderDrawerBody();
        }
      }
      if (!silent) toast("已读取本地最新数据", { duration: 2200 });
    } catch (err) {
      toast(`读取数据失败：${err.message}`, { error: true });
    }
  }

  function updateChrome() {
    const d = state.data;
    if (!d) return;
    document.getElementById("brandName").textContent = d.meta.brand.name || "小满和蓝豆的英语故事";
    document.getElementById("syncTimePill").textContent = `${(d.meta.generated_at || "").slice(11, 19)} 同步`;

    const badgeAct = document.getElementById("badgeActions");
    const actCount = d.summary.pending_human_actions_count || 0;
    badgeAct.textContent = actCount;
    badgeAct.hidden = actCount === 0;

    const badge = document.getElementById("badgeReview");
    badge.textContent = studio?.count() || 0;
    badge.hidden = !studio?.count();
    document.getElementById("badgeTopics").textContent = d.summary.total_topics || 0;
    document.getElementById("badgePool").textContent = (d.summary.open_pool_count || 0) + (d.summary.real_sparks_count || 0);

    const badgeOps = document.getElementById("badgeOps");
    if (badgeOps) {
      const loginNeeded = d.heartbeat.accounts.filter((a) => a.status !== "paused" && a.needs_human_login).length;
      const opsCount = (d.summary.pending_human_actions_count || 0) || loginNeeded;
      badgeOps.textContent = opsCount;
      badgeOps.hidden = opsCount === 0;
    }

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
      lbl.textContent = "账号状态待检查";
    } else if (d.heartbeat.is_quiet_hours) {
      dot.classList.remove("warn");
      lbl.textContent = "夜间静默";
    } else {
      dot.classList.remove("warn");
      lbl.textContent = "本地数据已同步";
    }

    document.getElementById("footerRuns").textContent = "仅供审看与记录 · 本人手动发布";

    const vm = VIEW_META[state.view] || VIEW_META.overview;
    document.getElementById("pageTitle").textContent = vm.title;
    document.getElementById("pageSubtitle").textContent = vm.subtitle;

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === state.view);
    });
    studio?.chrome(state.view);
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
    if (studio?.render(state.view, container)) return;
    if (state.view === "matrix") container.innerHTML = renderMatrix();
    else if (state.view === "analytics") container.innerHTML = renderAnalytics();
    else if (state.view === "ops") container.innerHTML = renderOps();
    bindViewEvents();
  }

  function renderHealthAlerts() {
    const alerts = state.data?.heartbeat?.health_alerts || [];
    if (!alerts.length) return "";
    const iconMap = { error: "🔴", warn: "🟠" };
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

  function actionText(act) {
    if (act && typeof act === "object") {
      return String(act.detail || act.text || act.title || "").trim();
    }
    return String(act ?? "").trim();
  }

  // ── VIEW 2: PUBLISHING MATRIX ────────────────────────────────────────────

  function renderMatrix() {
    const d = state.data;
    const platforms = d.meta.platform_order;
    const pmeta = d.meta.platform_meta;

    const filtered = d.matrix.filter((m) => {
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

    return `
      <div class="filter-bar reveal">
        <div class="filter-group">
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
                                  <span class="pill-col">${esc(m.column_name)}</span>
                                  ${m.series_episode ? `<span class="pill-ep">${esc(m.series_episode)}</span>` : ""}
                                  ${m.lane === "fast_lane" ? `<span class="pill-fast">快车道</span>` : ""}
                                  ${m.predicted_score ? `<span>分 ${m.predicted_score}</span>` : ""}
                                  ${m.content ? `<span style="color:var(--green);">● ${m.content.image_count}图${m.content.has_video ? "·视频" : ""}</span>` : ""}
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
    const scopedTopics = d.matrix;
    const dailySeries = d.analytics.daily_series;

    // Per-platform aggregation for current scope
    const pmeta = d.meta.platform_meta;
    const platStats = d.meta.platform_order.map((p) => {
      const cells = scopedTopics.map((m) => m.platforms[p]).filter(Boolean);
      const measured = cells.filter((c) => c.has_metrics);
      const withViews = measured.filter((c) => c.views != null);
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
        avgViews: withViews.length ? (views / withViews.length).toFixed(1) : "—",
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

    const topPieces = d.analytics.top_pieces.slice(0, 12);
    const growthRows = d.analytics.checkpoint_growth.slice(0, 12);
    const videoRetRows = d.analytics.video_retention;

    return `
      <section class="card">
        <h2 class="card-title">发布数据</h2>
        <div class="card-sub">按作品与平台合并多次快照，未发布的审看片不入账。</div>
          <details class="quick-tool-fold">
            <summary>📊 补录已发布作品的数据</summary>
            <form id="quickLogMetricForm" class="quick-inline-form">
              <select class="select-input" name="platform">
                <option value="kuaishou" selected>快手</option>
                <option value="shipinhao">视频号</option>
                <option value="douyin">抖音</option>
                <option value="bilibili">B 站</option>
              </select>
              <input class="text-input" name="slug" list="recentSlugsList" required placeholder="已发布作品 slug" />
              <datalist id="recentSlugsList">
                ${d.matrix.filter((m) => m.totals.published).slice(0, 15).map((m) => `<option value="${esc(m.slug)}">${esc(m.title)}</option>`).join("")}
              </datalist>
              <input class="text-input" name="views" type="number" min="0" required placeholder="播放量 *" />
              <input class="text-input" name="likes" type="number" min="0" placeholder="点赞" />
              <input class="text-input" name="shares" type="number" min="0" placeholder="分享" />
              <input class="text-input" name="net_followers" type="number" placeholder="单篇+粉" />
              <input class="text-input" name="total_followers" type="number" min="0" placeholder="当前总粉" />
              <input class="text-input" name="avg_read_or_watch" placeholder="完播/2s跳出(可选)" />
              <button class="btn btn-primary btn-sm" type="submit">记录数据</button>
            </form>
          </details>
      </section>

      <div class="analytics-grid reveal" style="animation-delay:0.05s">
        <section class="card span-2">
          <div class="card-head">
            <div>
              <h2 class="card-title">短视频前 2 秒留存与完播率</h2>
              <div class="card-sub">柱状 = 播放量 · 红线 = 2s 跳出率 · 绿标 = 完播率 · 点击任意柱可预览视频</div>
            </div>
          </div>
          <div class="chart-box">${buildVideoRetentionSvg(videoRetRows)}</div>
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
              <div class="card-sub">只统计已有数据快照的作品</div>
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
              <h2 class="card-title">四端总粉丝变化趋势</h2>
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
          <title>${p.date}: 四端总粉 ${p.total}</title>
        </circle>
        <text x="${p.x.toFixed(1)}" y="${(p.y - 9).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#A85A0D" font-family="var(--font-mono)">${p.total}</text>
        <text x="${p.x.toFixed(1)}" y="${h - 10}" text-anchor="middle" font-size="10.5" fill="#7A6A5F" font-family="var(--font-mono)">${p.date.slice(5)}</text>
      </g>`
    );

    return `
      <svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="四端总粉丝趋势图">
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
      const shortTitle = (p.title || p.slug).slice(0, 7);
      return `
        <g style="cursor:pointer;" data-open-topic="${esc(p.slug)}" data-open-tab="video">
          <rect x="${(p.cx - barW / 2).toFixed(1)}" y="${p.by.toFixed(1)}" width="${barW}" height="${p.bh.toFixed(1)}" rx="6" fill="#F0B030" opacity="0.88">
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
        <circle cx="${p.cx.toFixed(1)}" cy="${p.ly.toFixed(1)}" r="4.5" fill="#C43C35" stroke="#FFFBF2" stroke-width="2" />
        <text x="${p.cx.toFixed(1)}" y="${(p.ly - 9).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#C43C35" paint-order="stroke" stroke="#FFFBF2" stroke-width="4" stroke-linejoin="round" font-family="var(--font-mono)">${p.bounce_2s_pct}%</text>
      </g>`
    );

    return `
      <svg class="svg-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="短视频2s跳出率与播放量诊断图">
        ${leftTicks.join("")}
        ${barsHtml.join("")}
        ${linePath ? `<path d="${linePath}" fill="none" stroke="#C43C35" stroke-width="2.2" stroke-linejoin="round" />` : ""}
        ${dotsHtml.join("")}
      </svg>
    `;
  }

  // ── VIEW 4: CHANNEL OPS & ACCOUNTS ──────────────────────────────────────

  function renderAccountsAndActions() {
    const d = state.data;
    const hb = d.heartbeat;
    const pmeta = d.meta.platform_meta || {};

    const accountCards = hb.accounts
      .map((a) => {
        const isPaused = a.status === "paused";
        const hasRisk = (a.risk_incidents || 0) > 0 || a.needs_human_login;
        const primaryUrl = a.urls.draft_url || a.urls.publish_url || a.urls.manage_url || a.urls.login_url;
        const statsUrl = a.urls.stats_url || a.urls.manage_url || a.urls.login_url;

        let badgeClass = "pill-published";
        let badgeText = a.status === "active" ? "活跃" : "手动管理";
        if (isPaused) {
          badgeClass = "pill-paused";
          badgeText = a.platform === "bilibili" ? "仅手动" : "已暂停";
        } else if (a.needs_human_login) {
          badgeClass = "pill-warn";
          badgeText = "需登录";
        }

        return `
        <div class="acc-card ${isPaused ? "paused" : ""} ${hasRisk && !isPaused ? "has-risk" : ""}">
          <div>
            <div class="acc-top">
              <div class="acc-id">
                <span class="plat-dot" style="background:${esc(a.color)}">${esc(a.short)}</span>
                <div class="acc-name">${esc(a.label)}</div>
              </div>
              <span class="pill ${badgeClass}">${badgeText}</span>
            </div>
            <div class="acc-kind" style="margin-top:4px;">${esc(a.publish_mode_label)}</div>
          </div>

          <div class="acc-followers-row">
            <div class="acc-followers">${fmtNum(a.followers)}<small>粉</small></div>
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
                a.needs_human_login
                  ? `<button class="btn btn-green-soft btn-xs" data-clear-login="${esc(a.platform)}">已重登</button>`
                  : ""
              }
            </div>
          </div>
        </div>`;
      })
      .join("");

    const actionsHtml =
      hb.pending_human_actions.length > 0
        ? hb.pending_human_actions
            .map((act, idx) => {
              const isObj = act && typeof act === "object";
              const plat = isObj && act.platform ? pmeta[act.platform] : null;
              const updated = isObj && act.updated_at ? fmtShortTime(act.updated_at) : "";
              const metaHtml = (plat || updated)
                ? `<div class="action-meta-row">
                    ${plat ? `<span class="plat-dot" style="background:${esc(plat.color)};width:18px;height:18px;font-size:10px;">${esc(plat.short)}</span><strong>${esc(plat.label)}</strong>` : ""}
                    ${updated ? `<time>${esc(updated)}</time>` : ""}
                  </div>`
                : "";
              return `
                <div class="action-item">
                  <div class="action-text">${metaHtml}<div>${esc(actionText(act))}</div></div>
                  <button class="btn btn-green-soft btn-xs" data-resolve-action="${idx}">✓ 已处理</button>
                </div>`;
            })
            .join("")
        : `<div class="empty-state" style="padding:24px 12px;">
            <img src="/assets/brand/xiaoman-blue/avatar.png" alt="清空" class="mascot-sm" />
            <div>所有巡检待办已清零，轻松收工！</div>
          </div>`;

    const resolvedListHtml =
      state.showResolvedActions && hb.resolved_actions.length > 0
        ? `<div class="action-list" style="margin-top:10px;">
            ${hb.resolved_actions
              .map((r) => {
                const txt = actionText(r.text);
                return `
                  <div class="action-item resolved">
                    <div class="action-text">
                      <div style="font-size:11px;font-family:var(--font-mono);color:var(--muted);margin-bottom:2px;">已处理 · ${esc(fmtShortTime(r.ts))}</div>
                      ${esc(txt)}
                    </div>
                    <button class="btn btn-ghost btn-xs" data-restore-ts="${esc(r.ts)}" data-restore-text="${esc(txt)}">撤销</button>
                  </div>`;
              })
              .join("")}
          </div>`
        : "";

    return `
      <div class="ops-stack">
        ${renderHealthAlerts()}
        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">平台账号状态</h2>
              <div class="card-sub">粉丝数取自最近一次账号巡检，播放和发布数仅含本频道正式作品</div>
            </div>
            <button class="btn btn-ghost btn-sm" data-goto="analytics">看数据统计 →</button>
          </div>
          <div class="account-grid">${accountCards}</div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">巡检与真人待办 <span class="pill pill-warn">${hb.pending_human_actions.length}</span></h2>
              <div class="card-sub">来自 state/heartbeat.json · 勾选后自动归档，可随时撤销</div>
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
      </div>
    `;
  }

  function renderOps() {
    const d = state.data;
    const tab = state.opsTab;
    const pendingCount = d.heartbeat.pending_human_actions.length;
    const tabs = [
      { id: "accounts", label: pendingCount ? `账号与巡检 (${pendingCount})` : "账号与巡检" },
      { id: "series", label: "系列设定" },
      { id: "notify", label: `飞书通知历史 (${d.ops.notifications.length})` },
    ];

    let bodyHtml = "";
    if (tab === "accounts") {
      bodyHtml = renderAccountsAndActions();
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
            <span style="font-size:12px;color:var(--muted);">历史记录包含转型前的通知，共 ${list.length} 条（<code>state/notify_log.jsonl</code>）</span>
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
      cards: `分镜与配图 (${kit ? kit.images.length : topic?.content ? topic.content.image_count : 0})`,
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
        body.innerHTML = '<div class="empty-state"><img src="/assets/brand/xiaoman-blue/avatar.png" class="mascot-sm" /><div>该早期选题的本地 <code>content/</code> 物料目录已清理或未保留。</div></div>';
      } else if (!kit) {
        body.innerHTML = '<div class="loading-state">正在加载本地卡片与配图…</div>';
      } else {
        const allImgs = [
          ...kit.images.map((x) => ({ ...x, group: x.category || "配图" })),
        ];
        state.lightboxItems = allImgs;
        body.innerHTML = `
          ${
            kit.images.length
              ? `<h3 style="margin:0 0 10px;font-family:var(--font-serif);">封面与分镜（${kit.images.length} 张）</h3>
                 <div class="cards-gallery">
                   ${kit.images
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
        `;
      }
    } else if (state.drawerTab === "video") {
      if (!topic.content) {
        body.innerHTML = '<div class="empty-state">该期无本地视频目录</div>';
      } else if (!kit) {
        body.innerHTML = '<div class="loading-state">正在加载视频信息…</div>';
      } else if (!kit.videos.length) {
        body.innerHTML = '<div class="empty-state">该期未生成本地视频</div>';
      } else {
        body.innerHTML = kit.videos
          .map(
            (v) => {
              const mime = v.name.toLowerCase().endsWith(".mov") ? "video/quicktime" : "video/mp4";
              return `
          <div class="video-stage">
            <video class="video-player" controls preload="metadata" ${v.preview_url ? `poster="${esc(v.preview_url)}"` : ""}>
              <source src="${esc(v.url)}" type="${mime}" />
            </video>
            <div style="display:flex;align-items:center;gap:12px;font-size:12.5px;color:var(--muted);font-family:var(--font-mono);">
              <span>${esc(v.name)}</span>
              <span>${v.size_mb} MB</span>
              <a class="btn btn-secondary btn-xs" href="${esc(v.url)}" download="${esc(topic.slug)}-${esc(v.name)}">下载视频</a>
            </div>
          </div>`;
            }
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

    // Ops: resolve / add / restore human actions
    root.querySelectorAll("[data-resolve-action]").forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.dataset.resolveAction);
        const text = actionText(state.data.heartbeat.pending_human_actions[idx]);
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
          toast("已恢复至巡检待办");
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
          toast("已添加到巡检待办");
        } catch (err) {
          toast(err.message, { error: true });
        }
      };
    }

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

    // Matrix filters
    root.querySelectorAll("[data-mstatus]").forEach((b) => {
      b.onclick = () => { state.matrixStatus = b.dataset.mstatus; renderCurrentView(); };
    });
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

    const quickLogMetricForm = document.getElementById("quickLogMetricForm");
    if (quickLogMetricForm) {
      quickLogMetricForm.onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(quickLogMetricForm);
        const payload = Object.fromEntries(fd.entries());
        try {
          await api("/api/metrics/quick-log", { method: "POST", body: JSON.stringify(payload) });
          quickLogMetricForm.reset();
          await refreshData(true);
          toast("快照已写入 ledger.csv");
        } catch (err) {
          toast(`入账失败：${err.message}`, { error: true });
        }
      };
    }

    // Ops tabs
    root.querySelectorAll("[data-otab]").forEach((btn) => {
      btn.onclick = () => { state.opsTab = btn.dataset.otab; renderCurrentView(); };
    });
    root.querySelectorAll("[data-nlevel]").forEach((btn) => {
      btn.onclick = () => { state.notifyLevel = btn.dataset.nlevel; renderCurrentView(); };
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
        state.refreshTimer = setInterval(() => {
          const watching = [...document.querySelectorAll("video")].some((video) => !video.paused);
          if (!watching && !document.querySelector("dialog[open],.drawer.open") &&
              !document.activeElement?.matches("input, textarea, select") && !studio?.busy()) refreshData(true);
        }, 60000);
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
