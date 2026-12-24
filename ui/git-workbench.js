/* Git tools stay bound to one workspace. Switching tabs invalidates pending reads. */
window.VibeGitWorkbench = (() => {
  const t = (zh,en) => window.VibeI18n?.getLang() === "en" ? en : zh;
  const esc = s => String(s ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const icon = (name,size=14) => window.VibeIcons?.svg(name,{size}) || "";
  const host = () => window.VibeDocHost;
  const workspace = () => host()?.getState().workspaceProfile?.path;
  const remote = () => window.VibeRemoteSSH?.getSession?.()?.session_id;
  const endpoint = "/api/workspace/git";
  const failure = (code,message) => Object.assign(new Error(message),{code});
  let dialog, controller, busy = false, mode, root;
  function close() {
    if (busy) return;
    controller?.abort();
    dialog?.close();
    dialog?.remove();
    dialog = null;
  }
  function warn(message) {
    if (dialog) dialog.querySelector(".vgw-warning").textContent = message;
  }
  const stale = () => failure("workspace_changed",t("工作区已切换，请重新打开 Git。","The workspace changed. Reopen Git."));
  function client(signal, path) {
    const valid = () => !signal.aborted && path === workspace() && !remote();
    function unwrap(data) {
      if (!valid()) throw stale();
      if (!data?.ok) throw failure(data?.error_code,data?.error || t("操作未完成。","Operation did not complete."));
      if (data.workspace_path !== path) throw stale();
      return data;
    }
    async function get(url) {
      if (!valid()) throw stale();
      const target = new URL(endpoint + url,location.href);
      target.searchParams.set("workspace",path);
      const res = await fetch(target,{cache:"no-store",signal});
      return unwrap(await res.json());
    }
    async function post(url,payload) {
      if (!valid() || busy || url !== "/action") throw stale();
      if (payload.action === "pull" && host().hasUnsavedDraft()) {
        throw failure("draft",t("拉取前请保存或处理草稿。","Resolve unsaved drafts before pulling."));
      }
      const body = {...payload,workspace:path}, route = endpoint + url;
      busy = true;
      dialog.setAttribute("aria-busy","true");
      try {
        const bridge = window.VibeNativeShellBridge;
        if (bridge?.canConfirmNative?.()) {
          const result = await bridge.confirmedPost(route,body,{});
          if (result.cancelled) throw failure("cancelled",t("原生确认已取消。","Native confirmation cancelled."));
          return unwrap(result.data);
        }
        const response = await fetch(route,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        return unwrap(await response.json());
      } finally {
        busy = false;
        dialog?.removeAttribute("aria-busy");
        if (!valid()) close();
      }
    }
    function onChanged(action) {
      if (!valid()) return;
      if (action === "pull") {
        host().refreshWorkspaceFiles().then(() => {
          if (path === workspace() && !remote()) return host().reloadCurrentDocument();
        }).catch(()=>warn(t("请刷新项目文件。","Refresh the workspace files.")));
      } else window.VibeProjectMap?.refresh();
    }
    async function openFile(file,line,digest) {
      if (!valid()) return;
      const state = await host().openMapSource(file,line,digest,path,valid);
      if (!valid()) return;
      if (state === "ok") close();
      else warn(state === "draft" ? t("请先处理未保存的草稿。","Resolve the current draft first.") :
        t("文件已变化，请刷新后重试。","The file changed. Refresh and try again."));
    }
    function compare(before,after,head) {
      if (!valid()) return;
      close();
      window.VibeProjectMap.showGit({before,after,head,fromGraph:true});
    }
    return {t,esc,icon,signal,mode,get,post,onChanged,openFile,compare,file:host().getState().currentFile || ""};
  }

  async function tasks(panel,{get,signal}) {
    const data = await get("/tasks");
    if (signal.aborted) return;
    const states = {draft:t("草稿","Draft"),reviewed:t("已审查","Reviewed"),
      applied:t("已应用","Applied"),rejected:t("已拒绝","Rejected")};
    const match = {candidate:t("与候选稿相同","Matches candidate"),base:t("与原稿相同","Matches base"),
      different:t("与两者都不同","Differs from both"),unknown:t("无法比对","Unavailable")};
    const hint = t("显示最近 80 份提案中的受管任务、MCP 和声明来自 AI 的候选，排除演示。按字节比对，不能据此认定作者。",
      "Managed tasks, MCP and agent claims from the latest 80 proposals, excluding demos. Byte matches do not establish authorship.");
    panel.innerHTML = `<section class="vgw-tasks">
      <div class="vgw-filter"><input type="search" aria-label="${t("搜索任务","Search tasks")}"
       placeholder="${t("搜索任务、文件、函数或提案编号","Find a task, file, symbol or proposal ID")}">
      <select aria-label="${t("提案状态","Proposal status")}"><option value="">${t("全部状态","All statuses")}</option>
      ${Object.entries(states).map(([key,title])=>`<option value="${key}">${title}</option>`).join("")}</select>
      <output></output></div><small>${hint}</small><div class="vgw-feed"></div></section>`;
    const input = panel.querySelector("input"), select = panel.querySelector("select"), feed = panel.querySelector(".vgw-feed");
    function card(row) {
      const stamp = new Date(row.updated_at * 1000);
      const date = isNaN(stamp) ? row.updated_at : stamp.toLocaleString();
      const sections = row.groups.map(g => {
        const lines = g.cand_span?.[1] ? g.cand_span : g.base_span;
        const label = lines ? "L"+lines[0]+(lines[1]>1 ? "–"+(lines[0]+lines[1]-1) : "")+" · " : "";
        return `<li>${g.protected ? icon("shield-check") : ""}${label}<bdi>${esc(g.label)}</bdi></li>`;
      }).join("");
      return `<article>
        <div class="vgw-line"><bdi>${esc(row.target_path)}</bdi>
        ${row.added!=null ? `<code>+${row.added}</code><code>−${row.removed}</code>` : ""}
        <strong data-status="${esc(row.status)}">${states[row.status] || "—"}</strong></div>
        <small>${esc(date)} · ${esc(row.proposal_id)} / r${row.revision} ·
          ${row.source==="mcp" ? "MCP · " : ""}${row.verified_channel ? t("受管通道","Managed channel") : t("来源未验证","Unverified source")}</small>
        <div class="vgw-match">
          <span data-match="${row.disk}">${t("磁盘","Disk")} · ${match[row.disk]}</span>
          <span data-match="${row.head}">HEAD ${esc(data.head.slice(0,8))} · ${match[row.head]}</span>
          <button type="button" data-review="${esc(row.proposal_id)}">${t("查看完整差异","Review full diff")} →</button>
        </div>
        ${sections ? `<details><summary>${row.group_count} ${t("组修改","change groups")}</summary>
          <ul>${sections}</ul>${row.group_count>row.groups.length?t("仅列出前 12 组","First 12 groups shown"):""}</details>` : ""}
      </article>`;
    }

    function draw() {
      const query = input.value.toLowerCase().trim(), groups = new Map();
      let count = 0;
      for (const row of data.items) {
        if (select.value && row.status !== select.value) continue;
        if (![row.title,row.task_title,row.task,row.target_path,row.proposal_id,row.source,...row.groups.map(g=>g.label)]
          .some(s=>s.toLowerCase().includes(query))) continue;
        if (!groups.has(row.task)) groups.set(row.task,[]);
        groups.get(row.task).push(row);
        count++;
      }
      panel.querySelector("output").textContent = t(`${groups.size} 个任务 · ${count} 份提案`,`${groups.size} tasks · ${count} proposals`);
      feed.innerHTML = Array.from(groups.values(),rows=>`<section><h3>${esc(rows[0].task_title || rows[0].task)}</h3>
        ${rows.map(card).join("")}</section>`).join("") || `<p>${data.items.length?t("没有符合条件的记录。","No matching records."):
        t("暂无记录。在协作 Lab 中将候选稿送入变更审查，即可在这里跟踪。","No records yet. Send a candidate from Collab Lab to Change Review to track it here.")}</p>`;
    }
    input.oninput = select.onchange = draw;
    feed.onclick = async event => {
      const id = event.target.closest("[data-review]")?.dataset.review;
      const row = data.items.find(r=>r.proposal_id===id);
      if (!row || signal.aborted) return;
      close();
      await window.VibeReview.openProposal(id,row.target_path,row.binding_digest);
    };
    draw();
  }

  async function open(next = "graph") {
    if (busy) return;
    if (next === "diff" && !remote()) { close(); return window.VibeProjectMap.showGit(); }
    mode = next;
    controller?.abort();
    controller = new AbortController();
    const {signal} = controller;
    root = workspace();
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.className = "vgw";
      dialog.setAttribute("aria-label",t("Git 工具","Git tools"));
      document.body.appendChild(dialog);
      dialog.oncancel = e=>{ e.preventDefault(); close(); };
      dialog.onkeydown = e=>e.stopPropagation();
      dialog.onclick = e=>{
        const btn = e.target.closest("[data-vgw]");
        if (!btn || busy) return;
        if (btn.dataset.vgw === "close") return close();
        open(btn.dataset.vgw);
      };
    }
    const tabs = {graph:t("分支图","Branches"),blame:t("逐行追溯","Blame"),
      ops:t("版本控制","Source control"),tasks:t("AI 修改记录","AI changes"),diff:t("改动对比 ↗","Git diff ↗")};
    dialog.innerHTML = `<header><h2>${icon("git-branch",18)} Git</h2>
      <bdi>${esc(host().getState().workspaceProfile?.name)}</bdi>
      <button data-vgw="${mode}" aria-label="${t("刷新","Refresh")}">${icon("refresh-cw")}</button>
      <button data-vgw="close" aria-label="${t("关闭","Close")}">✕</button></header>
      <nav>${Object.entries(tabs).map(([key,label])=>`<button data-vgw="${key}" aria-pressed="${key===mode}">${label}</button>`).join("")}</nav>
      <div class="vgw-warning" role="alert"></div><div class="vgw-slot"></div>`;
    if (!dialog.open) dialog.showModal();
    dialog.querySelector('nav [aria-pressed="true"]')?.focus();
    const panel = dialog.querySelector(".vgw-slot");
    if (!root || remote()) return warn(t("请先打开本机工作区。","Open a local workspace first."));
    try {
      const ctx = client(signal,root);
      if (mode==="tasks") await tasks(panel,ctx);
      else if (mode==="ops") await window.VDGitOperations.mount(panel,ctx);
      else await window.VDGitHistory.mount(panel,ctx);
    } catch (e) {
      if (!signal.aborted) warn(e.message || t("加载失败。","Unable to load Git tools."));
    }
  }
  document.getElementById("btn-git-tools")?.addEventListener("click",()=>open());
  window.addEventListener("vibedoc:workspace-changed",()=>{ if (dialog && (root!==workspace() || remote())) close(); });
  window.addEventListener("vibedoc:lang-changed",()=>{ if (dialog) open(mode); });
  return {open,close};
})();
