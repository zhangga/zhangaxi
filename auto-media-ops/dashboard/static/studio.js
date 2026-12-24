/* Story studio reads the same production record as Feishu. No release actions. */
window.StoryStudio = function ({esc, api, toast, copyText, refreshData, renderCurrentView, switchView}) {
  const $ = (q, root = document) => root.querySelector(q);
  const views = {
    overview: {title: "今日制作", subtitle: "从飞书确认到两版审看"},
    topics: {title: "选题与灵感", subtitle: "本人灵感与评论区点播"},
    review: {title: "审看与作品库", subtitle: "按集查看剪辑版本和交付资料"},
  };
  const art = {
    overview: "M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z",
    topics: "M12 2a7 7 0 0 0-4 12.8L9 17h6l1-2.2A7 7 0 0 0 12 2Z M9 21h6 M12 16v-5m-2-2 2 2 2-2",
    review: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z M10 9l5 3-5 3Z",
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
    play:"M6 4v16l14-8Z", menu:"M3 6h18M3 12h18M3 18h18",
  };
  const icon = (name, size=18) => `<svg aria-hidden="true" viewBox="0 0 24 24" width="${size}" height="${size}" stroke="currentColor" stroke-width="1.8" fill="${name==='play'?'currentColor':'none'}" stroke-linejoin="round" stroke-linecap="round"><path d="${art[name]}"/></svg>`;
  let data, topics, requestError, loading = false, current = "overview", filter = "all", source = "all";
  let query = "", topicQuery = "", viewer = null, sending = false;
  let linkedProject = new URLSearchParams(location.search).get("project");
  const dialog = document.createElement("dialog");
  dialog.className = "st-dialog";
  document.body.append(dialog);
  document.body.classList.add("studio");
  const nav = $("#navList");
  nav.insertBefore($('[data-view="topics"]'), $('[data-view="review"]'));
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
  $(".sidebar-footer").insertAdjacentHTML("afterend",`<div class="st-tools"><button data-controls>${icon("settings",15)} 制作设置</button><a href="/?classic=1#overview">原后台 ↗</a></div>`);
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
  const empty = text => `<div class="st-empty">${esc(text)}</div>`;
  const pill = (title, color="") => `<span class="st-pill ${color}">${esc(title)}</span>`;
  const label = (p) => p.release_ready ? pill("已放行","green") :
    p.review_only ? pill("历史试片") : p.state==="cancelled" ? pill("制作已取消") : data.today.review.some(t=>t.project===p.id) ?
    pill(selected(p)?.limited ? "受限审看稿" : "待审看","orange") : pill("未放行");
  const stamp = n => n ? new Date(n).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}) : "";
  const seconds = n => Math.round(n*10)/10;
  const videoName = (v, i) => v.cuts.length===2 ? ["精华版","长版"][i] : "版本 "+(i+1);
  const openButton = (p, text, index=0, kind="") => `<button class="st-btn ${kind}" data-project="${esc(p.id)}" data-cut="${index}">${text}</button>`;
  const intro = (label, n, right="") => `<header class="st-section"><h2>${label} ${n!=null?`<span>${n}</span>`:""}</h2>${right}</header>`;
  const jump = (view, text, mode="all") => `<button class="st-link" data-nav="${view}" data-mode="${mode}">${text} ${icon("next",15)}</button>`;

  async function refresh() {
    if (loading) return;
    loading = true;
    const [a,b] = await Promise.allSettled([api("/api/studio"),api("/api/studio/topics")]);
    data = a.value; topics = b.value; requestError = a.reason?.message || b.reason?.message;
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
  function taskRow(t) {
    const progress = t.total ? ` · 已收 ${t.received}/${t.total} 组底片` : "";
    return `<article class="st-row"><div class="st-grow">
      <div>${pill(t.label, t.state==="blocked"?"orange":"")} <strong>${esc(t.title||"新选题")}</strong></div>
      <p>${esc(t.detail)}${esc(progress)}</p>
      <small>${esc(t.episode||"")} ${stamp(t.updated)} 更新</small>
      </div>${t.can_resume?`<button class="st-btn" data-resume="${esc(t.id)}">恢复任务</button>`:
        t.via_card?'<span class="st-muted">请在飞书原卡操作</span>':t.project && project(t.project)?openButton(project(t.project),"查看进度"):""}</article>`;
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
  function packets(list) {
    return `<div class="st-packets">${list.map(x=>`<div><strong>${esc(x.title||x.slug)}</strong><span>${esc(x.slug)} · ${esc(x.revision)}</span><b>${esc(x.completed??0)}/${esc(x.total)} 镜 · ${x.received?"已收片":esc(({pending:"等接单",rendering:"渲染中",done:"已完成",failed:"异常"})[x.state]||x.state)}</b></div>`).join("")}</div>`;
  }
  function libraryItems() {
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
    return `<div class="st-page"><div class="st-filters">${tabs([["all","全部",data.library.length],["review","待审看",data.today.review.length],
      ["ready","已放行",data.summary.approved],["history","试片与镜头"]],filter,"filter")}${search(query,"搜索片名或集号")}</div><div id="stHits">${libraryItems()}</div></div>`;
  }
  function ideaItems() {
    const list = topics.items.filter(x=>(source==="all" || x.kind===source) && matches([x.title,x.detail,x.idea].join(" "),topicQuery));
    const labels = {available:"可选",pending:"待确认",active:"制作中",done:"已制作"};
    return list.map(x=>`<article class="st-row"><div class="st-grow">
      <div class="st-meta">${esc(x.source)} · ${esc(x.episode||x.date||"未排期")} ${pill(x.status_label||labels[x.status]||x.status,x.can_request?"green":"")}</div>
      <h3>${esc(x.title)}</h3><p>${esc(x.detail)}</p></div>
      ${x.can_request ? `<button class="st-btn" data-propose="${esc(x.id)}">${icon("send",16)} 发选题卡</button>`:
        associatedTopic(x)}</article>`).join("") || empty(topicQuery?"未找到相关题材":"这里还没有可用的选题。");
  }
  function ideas() {
    if (!topics) return empty(requestError || "暂时无法读取选题");
    return `<div class="st-page">
      <div class="st-filters">${tabs([["all","全部",topics.counts.all],["own","本人灵感",topics.counts.own],["request","评论区点播",topics.counts.request]],source,"source")}${search(topicQuery,"搜索灵感或书名")}</div>
      <div id="stHits">${ideaItems()}</div>
      <div class="st-foot">${icon("topics",16)} 先在飞书确认选题，才会分配集号和投递镜头。<a href="/?classic=1#topics">管理灵感与点播池 ↗</a></div></div>`;
  }
  function show(title, content, wide=false) {
    dialog.className = "st-dialog" + (wide?" st-wide":"");
    dialog.innerHTML = `<header class="st-pophead"><h2>${esc(title)}</h2>
      <button aria-label="关闭" data-close>${icon("close",20)}</button></header>${content}`;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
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
  function controls() {
    const s=data.service;
    show("制作设置",`<div class="st-form"><div class="st-info">
      <h3>${esc($("#pulseLabel").textContent)}</h3>
      <p>飞书卡片监听${s.cards?"正常":"未连接"} · 私聊监听${s.messages?"正常":"未连接"}</p>
      <p>${esc(s.characters?.label)} ${s.characters?.ready?"素材齐全":"请检查本机素材"}<br>${s.warnings.map(esc).join(" · ")}</p>
      <p>${s.time?"上次心跳 "+stamp(s.time):"尚未读到心跳记录"}${s.paused?" · 执行服务已暂停":""}</p></div>
      <div><h3>新制作接单</h3><p>暂停后，飞书确认按钮不会启动新制作。进行中的任务继续，恢复后需要重新点卡。</p></div>
      <button class="st-btn" data-intake="${!s.intake_closed}">${s.intake_closed?"恢复接单":"暂停新制作"}</button>
      <p>正式放行和发布继续由本人处理。<a href="/?classic=1#overview">进入原后台</a></p></div>`);
  }
  const assetLink=(a,label) => a ? `<a class="st-link" href="${esc(a.url)}" download="${esc(a.name)}">${icon("down",14)} ${esc(label)}</a>`:"";
  const elapsed=t => Math.floor(t/60)+":"+String(Math.floor(t%60)).padStart(2,"0");
  function record(p,v,c) {
    const {page}=viewer;
    if (page==="files") return `<div class="st-files">
      <div class="st-covers">${v.covers.map(a=>`<a href="${esc(a.url)}" target="_blank" rel="noopener"><img src="${esc(a.url)}" alt="${esc(a.name)}">${esc(a.name.match(/\d+x\d+/)?.[0]||"封面")}</a>`).join("")}</div>
      ${v.docs.map((a,i)=>`<div class="st-file">${assetLink(a,a.name)} ${/\.(txt|md)$/i.test(a.name)?`<button class="st-link" data-doc="${i}">复制</button>`:""}</div>`).join("")}
      </div>`;
    if(page==="progress") return `<div class="st-info"><h3>版本记录</h3>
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
      <p class="st-muted">${v.approved?"本版已放行，由本人手动发布。":v.id===p.selected && p.sent===2?"两版已发至飞书私聊。需要返修时请在审看卡点「提修改」。":"本版仅供审看。"}</p>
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
      viewer.version=e.target.value;drawViewer();
    };
    dialog.onclick = async e=>{
      const el=e.target.closest("button");
      if(e.target===dialog||el?.hasAttribute("data-close")) return dialog.close();
      if(!el) return;
      const a=el.dataset;
      if ("page" in a) {
        viewer.page=a.page;
        for(const b of dialog.querySelectorAll("[data-page]")) b.setAttribute("aria-pressed",String(b===el));
        $("#stDetail").innerHTML=record(p,v,c);
      } else if ("seek" in a && player) {
        dialog.scrollTop=0;
        player.currentTime=Number(a.seek); player.play().catch(()=>{});
      } else if ("watch" in a || "version" in a || "phone" in a) {
        viewer.position="watch" in a ? 0 : playhead();
        if ("watch" in a) viewer.cut=Number(a.watch);
        if ("version" in a) viewer.version=a.version;
        if ("phone" in a) viewer.phone=!viewer.phone;
        viewer.autoplay=player && !player.paused;
        drawViewer();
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
    if(!data) {
      container.innerHTML=empty(requestError||"请检查制作服务")+ '<a href="/?classic=1#overview">使用原后台</a>';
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
  dialog.onclose=()=>{dialog.onclick=null;dialog.innerHTML="";viewer=null;};
  dialog.onsubmit = async e=>{
    e.preventDefault();
    if (sending || e.target.id!=="stIdea") return;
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
    } else if ("propose" in a) propose(a.propose);
    else if ("controls" in a && data) controls();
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
