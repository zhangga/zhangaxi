/* Interactive pipeline flow-graph and dual-workflow diff viewer for Story Studio. */
window.StoryWorkflows = function ({esc, icon, pill, onOpenCompare, onGoCompareTab, onSync}) {
  let payload = null;
  let mode = "single"; // "single" | "diff"
  let activeWf = "h3-tiered-prod";
  let selectedStep = "i2v";
  let leftWf = "h3-tiered-prod";
  let rightWf = "wan22-prod";
  let onlyDiff = false;
  const expandedShared = new Set();

  const statusTone = status => status === "active" ? "green" : status === "trial" ? "orange" : "";

  const fmtMin = m => {
    if (m == null) return "待实测";
    return m >= 90 ? `${(m / 60).toFixed(1)} 小时` : `${Math.round(m)} 分钟`;
  };
  const fmtSec = s => s == null ? "待实测" : `${s.toFixed(1)}s`;
  const runnerCls = r => r === "windows" ? "win" : r === "human" ? "human" : "mac";
  const byId = id => payload?.workflows?.find(w => w.id === id) || payload?.workflows?.[0];

  const arrowRight = `<div class="st-flow-arrow" aria-hidden="true"><svg viewBox="0 0 28 16" width="28" height="16"><path d="M2 8h21m-6-5 6 5-6 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></div>`;
  const arrowDown = `<div class="st-flow-down" aria-hidden="true"><svg viewBox="0 0 24 24" width="20" height="20"><path d="M12 3v16m-5-5 5 5 5-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></div>`;

  function setData(next) {
    if (!next || !Array.isArray(next.workflows) || !next.workflows.length) return;
    payload = next;
    if (!payload.workflows.some(w => w.id === activeWf)) activeWf = payload.default_workflow || payload.workflows[0].id;
    if (!payload.workflows.some(w => w.id === leftWf)) leftWf = payload.default_compare?.[0] || payload.workflows[0].id;
    if (!payload.workflows.some(w => w.id === rightWf)) rightWf = payload.default_compare?.[1] || payload.workflows[1]?.id || leftWf;
  }

  function renderTopBar() {
    return `<div class="st-wf-toolbar">
      <div class="st-tabs" role="tablist" aria-label="图流查看模式">
        <button data-wf-mode="single" aria-pressed="${mode === "single"}">全景图流</button>
        <button data-wf-mode="diff" aria-pressed="${mode === "diff"}">双流对比 (Diff)</button>
      </div>
      <div class="st-actions">
        <button class="st-btn" data-wf-sync>${icon("refresh", 15)} 同步队列实测</button>
        <button class="st-btn primary" data-wf-go-compare>${icon("play", 14)} 去发起新对比</button>
      </div>
    </div>`;
  }

  function renderNodeCard(node, isSelected) {
    const m = node.metrics;
    let footer = "";
    if (m) {
      if (m.avg_sec_per_shot != null) {
        footer = `<span class="st-wf-metric">实测 ${fmtSec(m.avg_sec_per_shot)}/镜 · ${m.measured_shots}镜</span>`;
      } else if (m.active_runs > 0) {
        footer = `<span class="st-wf-metric warn">渲染排队中 (${m.active_runs})</span>`;
      } else {
        footer = `<span class="st-wf-metric muted">暂无实测样片</span>`;
      }
    } else if (node.migration) {
      footer = `<span class="st-wf-metric warn">切换需适配</span>`;
    } else {
      footer = `<span class="st-wf-metric muted">${esc(node.models.length)} 项组件</span>`;
    }
    return `<button class="st-flow-node ${isSelected ? "selected" : ""} ${node.migration ? "has-warn" : ""}" data-wf-step="${esc(node.id)}" aria-pressed="${isSelected}">
      <div class="st-flow-node-top">
        <span class="st-step-num">${String(node.step).padStart(2, "0")}</span>
        <span class="st-runner ${runnerCls(node.runner)}">${esc(node.runner_label)}</span>
      </div>
      <h4>${esc(node.title)}</h4>
      <div class="st-flow-engine">${esc(node.engine_name)}</div>
      <div class="st-flow-io"><span>出：${esc(node.io.out)}</span></div>
      <div class="st-flow-foot">${footer}${node.migration && m ? `<span class="st-dot-warn" title="正式切换需改造"></span>` : ""}</div>
    </button>`;
  }

  function renderFlowRow(nodes) {
    return `<div class="st-flow-row">${nodes.map((n, i) =>
      renderNodeCard(n, n.id === selectedStep) + (i < nodes.length - 1 ? arrowRight : "")
    ).join("")}</div>`;
  }

  function renderSamples(samples) {
    if (!samples?.length) return "";
    return `<div class="st-wf-samples">
      <h5>可同屏对比的实测样片</h5>
      <div class="st-wf-sample-list">${samples.map(s => `<div class="st-wf-sample">
        <div><strong>${esc(s.episode)} · ${esc(s.title)}</strong>
          <small>${s.run_sec_per_shot ? `H3 ${fmtSec(s.run_sec_per_shot)}/镜` : ""}${s.base_sec_per_shot ? ` vs Wan ${fmtSec(s.base_sec_per_shot)}/镜` : ""}${s.keep_native_audio ? " · 含原声" : ""}</small>
        </div>
        <button class="st-btn primary" data-wf-open-compare="${esc(s.base_slug)}" data-wf-open-run="${esc(s.run_slug)}">${icon("play", 13)} ${s.can_side_by_side ? "同屏对比" : "播放样片"}</button>
      </div>`).join("")}</div>
    </div>`;
  }

  function renderInspector(wf) {
    const node = wf.nodes.find(n => n.id === selectedStep) || wf.nodes[2] || wf.nodes[0];
    const m = node.metrics;
    const totalGib = node.models.reduce((acc, x) => acc + (x.size_gib || 0), 0);
    return `<section class="st-wf-inspector">
      <div class="st-wf-insp-head">
        <div>
          <div class="st-meta">
            <span class="st-step-num">${String(node.step).padStart(2, "0")}</span>
            <span class="st-runner ${runnerCls(node.runner)}">${esc(node.runner_label)}</span>
            <strong>${esc(node.title)}</strong>
            <span>·</span>
            <span>${esc(node.engine_name)}</span>
          </div>
          <p class="st-wf-insp-desc">${esc(node.summary)}</p>
        </div>
        <div class="st-wf-io-box">
          <div><small>输入</small><span>${esc(node.io.in)}</span></div>
          <div><small>输出</small><span>${esc(node.io.out)}</span></div>
        </div>
      </div>

      ${node.migration ? `<div class="st-notice st-wf-migration"><strong>使用说明：</strong>${esc(node.migration)}</div>` : ""}

      <div class="st-wf-insp-grid">
        <div class="st-wf-card">
          <h5>使用模型与权重${totalGib > 0 ? ` <span>合计 ${totalGib.toFixed(2)} GiB</span>` : ""}</h5>
          <div class="st-wf-model-table">${node.models.map(mod => `<div class="st-wf-model-row">
            <div><strong>${esc(mod.role)}</strong><code>${esc(mod.file)}</code></div>
            <div class="st-wf-model-meta">
              ${pill(mod.precision)}
              ${mod.size_gib != null ? `<span>${mod.size_gib.toFixed(2)} GiB</span>` : ""}
              ${mod.sha256_short ? `<code>${esc(mod.sha256_short)}</code>` : ""}
            </div>
          </div>`).join("")}</div>
        </div>

        <div class="st-wf-card">
          <h5>关键参数与规格</h5>
          <dl class="st-wf-params">${Object.entries(node.params).map(([k, v]) =>
            `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`
          ).join("")}</dl>
          ${m ? `<div class="st-wf-live-box">
            <strong>队列实测统计</strong>
            <span>单镜均时：<b>${fmtSec(m.avg_sec_per_shot)}</b>${m.median_sec_per_shot != null ? `（中位 ${fmtSec(m.median_sec_per_shot)}）` : ""}</span>
            <span>已测规模：<b>${m.measured_packets} 组 / ${m.measured_shots} 镜</b>${m.active_runs ? ` · 排队中 ${m.active_runs}` : ""}</span>
            <span>整集预估 (${payload.episode_shot_baseline}镜)：<b>${fmtMin(m.est_episode_min)}</b></span>
          </div>` : ""}
          <div class="st-wf-scripts"><small>关联代码</small><div>${node.scripts.map(s => `<code>${esc(s)}</code>`).join("")}</div></div>
        </div>
      </div>

      ${m ? renderSamples(m.playable_samples) : ""}
    </section>`;
  }

  function renderSingle() {
    const wf = byId(activeWf);
    const s = wf.summary;
    const selector = `<div class="st-wf-selector">${payload.workflows.map(w => {
      const ws = w.summary;
      return `<button class="st-wf-chip ${w.id === wf.id ? "active" : ""}" data-wf-pick="${esc(w.id)}">
        <div class="st-meta">${pill(w.badge, statusTone(w.status))} ${ws.active_runs ? pill("运行中 " + ws.active_runs, "orange") : ""}</div>
        <strong>${esc(w.name)}</strong>
        <small>${esc(w.tagline)}</small>
        <div class="st-wf-chip-stats">
          <span>${fmtSec(ws.avg_sec_per_shot)}/镜</span>
          <span>整集 ${fmtMin(ws.est_episode_min)}</span>
          <span>${ws.gpu_weights_gib} GiB</span>
        </div>
      </button>`;
    }).join("")}</div>`;

    const kpis = `<div class="st-wf-kpis">
      <div class="st-wf-kpi"><small>单镜实测均时</small><strong>${fmtSec(s.avg_sec_per_shot)}</strong><span>${s.measured_shots ? `基于 ${s.measured_packets} 组 / ${s.measured_shots} 镜` : s.active_runs ? `${s.active_runs} 组渲染中` : "尚未实测"}</span></div>
      <div class="st-wf-kpi"><small>整集渲染预估 (${payload.episode_shot_baseline}镜)</small><strong>${fmtMin(s.est_episode_min)}</strong><span>${s.est_episode_min && s.est_episode_min > 720 ? "耗时较长 · 建议按分层流仅对重点包超分" : "按单卡串行推算 · 无进展 12h 告警"}</span></div>
      <div class="st-wf-kpi"><small>生成规格</small><strong>${esc(s.resolution.split(" ")[0])}</strong><span>${esc(s.fps)} · ${esc(s.steps)}</span></div>
      <div class="st-wf-kpi"><small>渲染机模型权重</small><strong>${s.gpu_weights_gib} GiB</strong><span>${wf.status === "active" ? "当前正式生产流" : s.migration_count ? `${s.migration_count} 项策略提示` : "已适配可切换"}</span></div>
    </div>`;

    const row1 = wf.nodes.slice(0, 4);
    const row2 = wf.nodes.slice(4);
    const canvas = `<div class="st-flow-canvas">
      <div class="st-flow-lane-label">前半段：选题策划 → 首帧生成 → Windows GPU 出片 → Mac 逐镜补帧</div>
      ${renderFlowRow(row1)}
      <div class="st-flow-bridge">
        <span class="st-flow-bridge-line"></span>
        <span class="st-flow-bridge-tag">补帧切片完成 → 进入 Mac 剪辑、配音与独立盲审</span>
        <span class="st-flow-bridge-line"></span>
      </div>
      ${renderFlowRow(row2)}
    </div>`;

    const telEntries = Object.values(payload.telemetry?.by_backend || {});
    const telStrip = telEntries.length ? `<div class="st-wf-tel-strip">
      <strong>模型后端实测（已记录 ${payload.telemetry.recorded_runs} 步）：</strong>
      ${telEntries.map(b => {
        const name = b.backend === "agy" ? "Antigravity (agy)" : "Codex CLI";
        const tok = b.avg_total_tokens != null ? ` · 均耗 ${b.avg_total_tokens >= 1000 ? (b.avg_total_tokens / 1000).toFixed(1) + "K" : b.avg_total_tokens} tok` : "";
        return pill(`${name}：${b.runs} 步 · 均时 ${fmtSec(b.avg_duration_sec)}${tok}`);
      }).join(" ")}
    </div>` : "";

    return selector + kpis + telStrip + canvas + renderInspector(wf);
  }

  function renderDiffColumn(wf, node, otherNode) {
    const otherParamMap = otherNode.params || {};
    const otherFiles = new Set((otherNode.models || []).map(m => m.file));
    const m = node.metrics;
    return `<div class="st-diff-col">
      <div class="st-diff-col-head">
        <div>${pill(wf.short_name, statusTone(wf.status))} <strong>${esc(node.engine_name)}</strong></div>
        ${m ? `<span class="st-wf-metric ${m.avg_sec_per_shot == null && m.active_runs ? "warn" : ""}">${m.avg_sec_per_shot != null ? `实测 ${fmtSec(m.avg_sec_per_shot)}/镜` : m.active_runs ? `排队中 (${m.active_runs})` : "待实测"}</span>` : ""}
      </div>
      <div class="st-diff-io"><span><b>输入：</b>${esc(node.io.in)}</span><span><b>输出：</b>${esc(node.io.out)}</span></div>
      <div class="st-diff-models">${node.models.map(mod => {
        const changed = !otherFiles.has(mod.file);
        return `<div class="st-diff-model ${changed ? "changed" : ""}">
          <span>${esc(mod.role)}</span>
          <code>${esc(mod.file)}</code>
          <small>${esc(mod.precision)}${mod.size_gib != null ? ` · ${mod.size_gib.toFixed(2)} GiB` : ""}</small>
        </div>`;
      }).join("")}</div>
      <dl class="st-diff-params">${Object.entries(node.params).map(([k, v]) => {
        const changed = otherParamMap[k] !== v;
        return `<div class="${changed ? "changed" : ""}"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`;
      }).join("")}</dl>
      ${node.migration ? `<div class="st-diff-note">⚠ ${esc(node.migration)}</div>` : ""}
    </div>`;
  }

  function renderDiff() {
    const a = byId(leftWf);
    const b = byId(rightWf);
    const options = id => payload.workflows.map(w =>
      `<option value="${esc(w.id)}" ${w.id === id ? "selected" : ""}>${esc(w.name)}</option>`
    ).join("");
    const diffCount = a.nodes.filter((na, idx) => na.fingerprint !== b.nodes[idx].fingerprint).length;
    const ratio = (a.summary.avg_sec_per_shot && b.summary.avg_sec_per_shot)
      ? `${(b.summary.avg_sec_per_shot / a.summary.avg_sec_per_shot).toFixed(1)}×` : "—";
    const gibDelta = b.summary.gpu_weights_gib - a.summary.gpu_weights_gib;

    const controls = `<div class="st-diff-controls">
      <div class="st-diff-pickers">
        <label><span>A 流（基线）</span><select id="wfLeftSel">${options(a.id)}</select></label>
        <span class="st-vs">VS</span>
        <label><span>B 流（目标）</span><select id="wfRightSel">${options(b.id)}</select></label>
      </div>
      <div class="st-diff-quick">
        <button class="st-link" data-wf-pair="h3-tiered-prod:wan22-prod">H3 分层 vs Wan</button>
        <button class="st-link" data-wf-pair="h3-tiered-prod:h3-best">H3 分层 vs 全集 20步</button>
        <button class="st-link" data-wf-pair="wan22-prod:h3-best">Wan vs H3 20步</button>
        <button class="st-link" data-wf-pair="wan22-prod:h3-upscale">Wan vs H3 超分</button>
        <button class="st-link" data-wf-pair="h3-best:h3-turbo">H3 20步 vs 8步</button>
        <label class="st-check"><input type="checkbox" id="wfOnlyDiff" ${onlyDiff ? "checked" : ""}> 仅看差异节点 (${diffCount}/${a.nodes.length})</label>
      </div>
    </div>`;

    const kpis = `<div class="st-wf-kpis">
      <div class="st-wf-kpi"><small>单镜均时变化</small><strong>${fmtSec(a.summary.avg_sec_per_shot)} → ${fmtSec(b.summary.avg_sec_per_shot)}</strong><span>耗时倍率：${ratio}</span></div>
      <div class="st-wf-kpi"><small>整集预估 (${payload.episode_shot_baseline}镜)</small><strong>${fmtMin(a.summary.est_episode_min)} → ${fmtMin(b.summary.est_episode_min)}</strong><span>按单卡串行渲染估算</span></div>
      <div class="st-wf-kpi"><small>底片规格变化</small><strong>${esc(a.summary.fps)} → ${esc(b.summary.fps)}</strong><span>${esc(a.summary.resolution.split(" ")[0])} → ${esc(b.summary.resolution.split(" ")[0])}</span></div>
      <div class="st-wf-kpi"><small>渲染机权重体积</small><strong>${a.summary.gpu_weights_gib} → ${b.summary.gpu_weights_gib} GiB</strong><span>${gibDelta >= 0 ? "+" : ""}${gibDelta.toFixed(2)} GiB · ${diffCount} 步有差异</span></div>
    </div>`;

    const combinedSamples = [...(b.summary.playable_samples || []), ...(a.summary.playable_samples || [])]
      .filter((s, idx, arr) => arr.findIndex(x => x.run_slug === s.run_slug) === idx);

    const stepsHtml = a.nodes.map((na, idx) => {
      const nb = b.nodes[idx];
      const same = na.fingerprint === nb.fingerprint;
      if (same && onlyDiff) return "";
      const connector = idx > 0 ? arrowDown : "";
      if (same) {
        const open = expandedShared.has(na.id);
        return `${connector}<div class="st-diff-same ${open ? "open" : ""}">
          <button class="st-diff-same-head" data-wf-toggle-shared="${esc(na.id)}">
            <span class="st-step-num">${String(na.step).padStart(2, "0")}</span>
            <span class="st-runner ${runnerCls(na.runner)}">${esc(na.runner_label)}</span>
            <strong>${esc(na.title)}</strong>
            <span class="st-diff-same-summary">两条流程一致：${esc(na.engine_name)}</span>
            <span class="st-link">${open ? "收起" : "展开"}</span>
          </button>
          ${open ? `<div class="st-diff-same-body"><p>${esc(na.summary)}</p>
            <div class="st-diff-io"><span><b>输入：</b>${esc(na.io.in)}</span><span><b>输出：</b>${esc(na.io.out)}</span></div></div>` : ""}
        </div>`;
      }
      return `${connector}<section class="st-diff-step">
        <header class="st-diff-step-head">
          <span class="st-step-num">${String(na.step).padStart(2, "0")}</span>
          <span class="st-runner ${runnerCls(na.runner)}">${esc(na.runner_label)}</span>
          <h4>${esc(na.title)}</h4>
          ${pill("核心差异节点", "orange")}
        </header>
        <div class="st-diff-cols">
          ${renderDiffColumn(a, na, nb)}
          ${renderDiffColumn(b, nb, na)}
        </div>
        ${na.id === "i2v" ? renderSamples(combinedSamples) : ""}
      </section>`;
    }).filter(Boolean).join("");

    return controls + kpis + `<div class="st-diff-flow">${stepsHtml || '<div class="st-empty">两条所选工作流完全一致，请切换 A / B 流程进行对比。</div>'}</div>`;
  }

  function render(container) {
    if (!payload) {
      container.innerHTML = `<div class="st-empty">暂时无法读取工作流图谱，请点击右上角刷新。</div>`;
      return;
    }
    container.innerHTML = `<div class="st-page st-wf-page">${renderTopBar()}${mode === "single" ? renderSingle() : renderDiff()}</div>`;

    const leftSel = container.querySelector("#wfLeftSel");
    const rightSel = container.querySelector("#wfRightSel");
    const onlyDiffChk = container.querySelector("#wfOnlyDiff");
    if (leftSel) leftSel.onchange = e => { leftWf = e.target.value; render(container); };
    if (rightSel) rightSel.onchange = e => { rightWf = e.target.value; render(container); };
    if (onlyDiffChk) onlyDiffChk.onchange = e => { onlyDiff = e.target.checked; render(container); };
  }

  async function handleClick(el, container) {
    const a = el.dataset;
    if ("wfMode" in a) { mode = a.wfMode; render(container); return true; }
    if ("wfPick" in a) { activeWf = a.wfPick; render(container); return true; }
    if ("wfStep" in a) { selectedStep = a.wfStep; render(container); return true; }
    if ("wfPair" in a) {
      const [l, r] = a.wfPair.split(":");
      leftWf = l; rightWf = r; mode = "diff"; render(container); return true;
    }
    if ("wfToggleShared" in a) {
      const id = a.wfToggleShared;
      if (expandedShared.has(id)) expandedShared.delete(id); else expandedShared.add(id);
      render(container); return true;
    }
    if ("wfOpenCompare" in a) {
      onOpenCompare(a.wfOpenCompare, a.wfOpenRun); return true;
    }
    if ("wfGoCompare" in a) {
      onGoCompareTab(); return true;
    }
    if ("wfSync" in a) {
      el.disabled = true;
      try { await onSync(); } finally { el.disabled = false; }
      return true;
    }
    return false;
  }

  return {setData, render, handleClick};
};
