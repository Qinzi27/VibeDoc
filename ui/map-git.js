/* HEAD versus saved files, or two immutable commits. Only working-tree comparisons offer restore proposals. */
window.VibeMapGit = (function () {
  const esc = value => String(value ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;")
    .replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
  const icon = name => window.VibeIcons?.svg(name, {size:14}) || "";
  const endpoint = "/api/workspace/project-map/git";

  async function mount(root, {path, repo, en, state, currentFile, valid, snapshot}) {
    const t = (zh, english) => en ? english : zh;
    const active = () => root.isConnected && valid();
    const compare = window.VibeReviewCompare;
    const history = snapshot?.history;
    const unavailableCommit = t("所选提交已不可用，请返回架构对比重新选择。","Selected commits unavailable. Return to the comparison to select them again.");
    const memo = text => `<p class="pm-empty" role="status">${text}</p>`;
    const error = code => memo(({
      not_repo:t("当前文件夹不在 Git 仓库中。打开已有 Git 仓库即可查看改动。","Open a project in a Git repository to compare changes."),
      no_head:t("仓库还没有首次提交，暂时没有可比较的基线。","This repository has no initial commit to compare against."),
      no_git:t("没有找到本机 Git。安装 Git 后请重新打开应用。","Local Git was not found. Install Git and reopen the app."),
      remote:t("Git 对比仅支持本机项目。","Git comparison is available for local projects only."),
      incomplete:t("项目超出扫描范围，无法可靠判断文件增删。请打开较小的子目录。","This project exceeds the scan limits. Open a smaller subfolder."),
      invalid_revision:unavailableCommit,
      stale:history ? unavailableCommit : t("项目文件或提交已变动。请点「刷新」重新对比。","Files or HEAD changed. Refresh to compare again.")
    })[code] || t("无法读取 Git 改动。请检查本机 Git 和仓库权限后刷新。","Cannot read Git changes. Check local Git and repository access, then refresh."));
    const tag = status => {
      const [kind, label] = ({
        added:["add", t("新增","Added")], removed:["del", t("删除","Removed")],
        modified:["edit", t("修改","Modified")], unchanged:["same", t("保留","Retained")]
      })[status];
      return `<span class="mdiff-tag mdiff-${kind}">${label}</span>`;
    };
    async function get(extra = "") {
      try {
        const response = await fetch(endpoint + "?scope=" + (repo ? "repo" : "workspace") + extra, {cache:"no-store"});
        if (!response.ok) return {status:"error"};
        const data = await response.json();
        if (!data.ok || data.workspace_path !== path) return {status:"stale"};
        return data;
      } catch (_) { return {status:"error"}; }
    }

    root.innerHTML = memo(history ? t("正在对比所选提交…","Comparing selected commits…")
      : t("正在对比最近提交与已保存的文件…","Comparing HEAD with saved files…"));
    // Map links keep their summary. The bound detail request still verifies it.
    const report = snapshot ?? await get();
    if (!active()) return;
    if (report.status !== "ok") {
      root.innerHTML = error(report.status);
      return;
    }
    const oid = id => typeof id === "string" && /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(id);
    if (report.workspace_path !== path || typeof report.binding !== "string" || !report.binding ||
        (report.history != null && (!history || !oid(history.before) || !oid(history.after) ||
          history.before === history.after || history.after !== report.head))) {
      root.innerHTML = error("stale");
      return;
    }
    const revisions = history ? "&before="+history.before+"&after="+history.after : "";
    let width = 8;
    while (history && history.before.slice(0,width) === history.after.slice(0,width)) width++;
    const hashes = history && [history.before.slice(0,width),history.after.slice(0,width)];
    const commit = id => `<code title="${esc(id)}">${esc(id.slice(0,width))}</code>`;
    const files = [...report.files];
    const count = f => f.analysis?.functions.length || 0;
    const guards = f => f.protected.length ? `<span class="pm-git-guard">${icon("lock")}${esc(f.protected.join(" · "))}</span>` : "";
    const score = f => (f.protected.length ? 4 : 0) + (count(f) ? 2 : 0) + (f.status === "modified" ? 1 : 0);
    files.sort((a,b) => score(b)-score(a) || a.path.localeCompare(b.path));
    const functions = files.reduce((n,f) => n + count(f), 0);
    const guarded = files.filter(f => f.protected.length).length;
    const summary = `<div class="pm-git-head">
      <strong>${icon("git-branch")} ${history
        ? `${t("提交","Commits")} ${commit(history.before)} → ${commit(history.after)}`
        : `HEAD ${commit(report.head)} → ${t("已保存的工作区","Saved working tree")}`}</strong>
      <span>${t(`${files.length} 个文件 · ${functions} 个 Python 函数有改动`,
        `${files.length} changed files · ${functions} changed Python functions`)}</span>
      <small>${history ? t("历史对比 · 只读","Commit comparison · Read only") : t("Git 只读 · 修改来源未知","Git read only · Author unknown")}</small></div>`;
    const warnings = [];
    if (files.some(f => f.limited)) warnings.push(t("超大文件已标注，未检查其保护区或生成行级对照。",
      "Oversized files are marked. They are excluded from protected-region and line-level checks."));
    if (report.skipped) warnings.push(t(`已跳过 ${report.skipped} 个无法安全读取的文件。`, `Skipped ${report.skipped} unreadable or unsupported files.`));
    if (report.impact_status !== "ok") warnings.push(t("Python 索引不完整，仅显示可确认的函数变化，已隐藏调用与导入差异。",
      "Partial Python index. Only confirmed function changes are shown. Calls and imports are hidden."));
    root.innerHTML = summary + (warnings.length ? `<div class="pm-notice" role="status">${esc(warnings.join(" "))}</div>` : "");
    if (!files.length) {
      root.innerHTML += memo(t("当前范围内未发现可比较的文件改动。","No file changes found in the current scope."));
      return;
    }

    const label = t("筛选文件或变更函数","Filter files or changed functions");
    const tabs = [["all",t("全部","All")],["functions",t("函数改动","Functions")],["guarded",t("保护区","Protected")+" "+guarded]];
    const content = window.VibeGitContentDiff;
    const documents = files.filter(f => content?.supports(f.path)).length;
    if (documents) tabs.push(["content", t("文档与表格","Docs & tables")+" "+documents]);
    else if (state.filter === "content") state.filter = "all";
    root.innerHTML += `<div class="pm-git-grid">
      <aside class="pm-panel">
        <label class="pm-git-search">${icon("search")}<input type="search" autocomplete="off" spellcheck="false" autocorrect="off" autocapitalize="off" aria-label="${label}"
          placeholder="${label}" value="${esc(state.query)}"></label>
        <div class="pm-git-tabs">${tabs.map(([id,text]) => `<button type="button" data-git-filter="${id}">${text}</button>`).join("")}</div>
        <div class="pm-list"></div>
      </aside>
      <div class="pm-git-detail"></div>
    </div>`;
    const list = root.querySelector(".pm-list"), pane = root.querySelector(".pm-git-detail");
    const input = root.querySelector("input");
    let current = null, serial = 0, timer;
    const indexes = files.map(f => [f.path, ...(f.analysis?.functions || []).map(fn => fn.name)].join(" ").toLowerCase());
    const stats = f => f.limited ? t("超出上限","Too large") : f.format_only ? t("换行或编码","EOL or BOM")
      : `<span class="pm-git-plus">+${f.added}</span> <span class="pm-git-minus">−${f.removed}</span>`;

    const sideLabel = side => side === "head" ? "HEAD"
      : side === "proposed" ? t("待审查","Proposed") : t("已保存","Saved");
    const contentView = (file, detail, preview = false) => content?.create(file.path, detail, {
      esc, tag, t, preview, labels: preview ? [sideLabel("saved"), sideLabel("proposed")] : hashes || ["HEAD",sideLabel("saved")]
    });
    function relations(title, rows = [], {expanded, truncated, proposal, risk} = {}) {
      if (!rows.length) return truncated ? `<p class="mdiff-note mdiff-warn">${t(
        "已达项目路径上限，此文件的两层间接调用未显示。",
        "Project path limit reached. Two-hop callers for this file are omitted.")}</p>` : "";
      const external = r => Number(r.source !== r.target || r.via_path != null && r.via_path !== r.target);
      const sorted = [...rows].sort((a,b) => external(b) - external(a));
      const end = (p, name, removed) => {
        if (!name) return `<span><bdi dir="ltr">${esc(p)}</bdi></span>`;
        const symbol = `<bdi>${esc(name)}</bdi>${p === current.path ? "" : `<small dir="ltr">${esc(p)}</small>`}`;
        if (history) return `<span>${symbol}</span>`;
        // In a restore preview only the active file has a proposed version.
        const side = proposal ? (removed || p !== current.path ? "saved" : "proposed") : removed ? "head" : "saved";
        const label = `${name} · ${sideLabel(side)} · ${p}`;
        return `<button type="button" class="pm-git-symbol" data-git-name="${esc(name)}"
          data-git-path="${esc(p).replace(/\r/g,"&#13;")}" data-git-snapshot="${side}" aria-expanded="false"
          aria-label="${t("查看定义","View definition")} · ${esc(label)}" title="${esc(label)}">
          ${symbol}</button>`;
      };
      const arrow = '<span class="mdiff-arrow">→</span>';
      const shown = sorted.slice(0,120);
      const total = truncated ? t(`仅显示前 ${shown.length} 条`,`Showing first ${shown.length} only`) : rows.length;
      return `<details class="pm-git-relation${risk ? " pm-git-risk" : ""}" ${expanded ? "open" : ""}>
        <summary>${title}<span>${total}</span></summary>
        ${risk ? `<p class="mdiff-note">${history
          ? t("两次提交之间，这些定义已移除，以下调用方文件未变。","These definitions were removed between the selected commits. The caller files were unchanged.")
          : proposal
          ? t("本次还原将移除这些定义。其他文件仍有调用，请核对是否需要同步修改。",
            "These definitions will be removed. Check whether callers in other files need updating.")
          : t("与 HEAD 相比，这些定义已移除。以下调用方文件未改动，请核对是否需要同步修改。",
            "These definitions were removed since HEAD. Check whether the unchanged callers need updating.")}</p>` : ""}
        <div class="mdiff-list" tabindex="0">${shown.map(r => {
          const removed = risk || r.status === "removed";
          return `<div class="mdiff-pair${r.via ? " pm-git-indirect" : ""}">
            ${risk ? `<span class="mdiff-tag mdiff-warn">${t("核对","Check")}</span>` : tag(r.status)}
            ${end(r.source,r.caller,removed)}${arrow}${r.via ? end(r.via_path,r.via,removed)+arrow : ""}${end(r.target,r.callee,removed)}</div>`;
        }).join("")}
          ${rows.length > 120 ? memo(t("仅列前 120 项。","Showing the first 120.")) : ""}</div>
        <div class="pm-git-source" hidden></div></details>`;
    }

    function structure(a, proposal = false) {
      if (!a) return "";
      if (a.status !== "ok") return `<p class="mdiff-note mdiff-warn">${t("无法可靠解析此文件的 Python 函数，请核对源码。","Unable to resolve Python definitions reliably. Inspect the source below.")}</p>`;
      const position = (fn, side, title) => {
        const line = fn[side+"_line"];
        if (!Number.isInteger(line) || line < 1) return "<span>—</span>";
        return `<button type="button" data-git-side="${side}" data-line="${line}" ${proposal ? "data-preview-line" : ""}
          aria-label="${esc(fn.name)} · ${title} L${line}">L${line}</button>`;
      };
      const old = hashes ? hashes[0] : proposal ? sideLabel("saved") : "HEAD";
      const saved = hashes ? hashes[1] : proposal ? sideLabel("proposed") : t("工作区","Saved");
      const changes = a.functions.length ? `<details open class="pm-git-functions">
        <summary>${t("直接改动的函数","Changed functions")}<span>${a.functions.length}</span></summary>
        <div class="mdiff-fn mdiff-labels"><span>${t("函数","Function")}</span><span>${old}</span><span>${saved}</span></div>
        <div class="mdiff-list">${a.functions.map(fn => `<div class="mdiff-fn">
          <span>${tag(fn.status)}<bdi>${esc(fn.name)}</bdi></span>
          ${position(fn,"before",old)}${position(fn,"after",saved)}</div>`).join("")}</div></details>`
        : `<div class="mdiff-zero">${t("未检测到函数定义或实现的变化。","No function definition or body changes detected.")}</div>`;
      return changes + relations(t("可能受影响的直接调用方","Potentially affected direct callers"),a.callers,{expanded:!proposal,proposal}) +
        relations(t("两层间接调用","Two-hop callers"),a.indirect,{truncated:a.indirect_truncated,proposal}) +
        relations(t("发出的调用变更","Outgoing call changes"),a.calls,{proposal}) +
        relations(t("导入变更","Import changes"),a.imports,{proposal});
    }

    function riskRelations(row, proposal = false) {
      return relations(t("需核对的跨文件调用","Cross-file calls to check"),row.at_risk,
        {expanded:true,risk:true,proposal,truncated:row.at_risk_truncated});
    }

    function previewImpact(impact) {
      if (!impact) return "";
      const complete = impact.status === "ok" && impact.analysis?.status === "ok";
      const warning = complete ? riskRelations(impact,true)
        : `<p class="mdiff-note mdiff-warn">${t("本次分析不完整，无法判断所有调用关系，请核对源码。",
          "Analysis incomplete. Inspect the source for unresolved calls.")}</p>`;
      return `<section class="pm-panel mdiff pm-git-impact">
        <div class="pm-git-file"><strong>${t("本次还原的影响","Restore impact")}</strong>
          <span>${sideLabel("saved")} → ${t("待审查结果","Proposed result")}</span></div>
        ${warning}${structure(impact.analysis,true)}</section>`;
    }

    let source = null, activePreview = null;
    function closeSource(focus = false) {
      if (!source) return;
      const {origin, panel} = source;
      source = null;
      origin.setAttribute("aria-expanded","false");
      panel.hidden = true;
      panel.innerHTML = "";
      if (focus && origin.isConnected) origin.focus();
    }

    async function post(stage, fields) {
      const body = {scope:repo ? "repo" : "workspace", binding:report.binding, ...fields};
      const response = await fetch(endpoint+"/"+stage, {
        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)
      });
      const data = await response.json();
      if (response.status === 409 || (response.ok && (data.workspace_path !== path ||
          data.path !== body.path || data.binding !== report.binding ||
          (body.preview_digest && data.preview_digest !== body.preview_digest)))) throw Error("stale");
      if (!response.ok || !data.ok) throw Error("failed");
      return data;
    }

    async function inspect(origin) {
      if (source?.origin === origin) return closeSource(true);
      closeSource();
      const {gitPath:file,gitName:name,gitSnapshot:side} = origin.dataset;
      const body = {path:file,name,side};
      if (side === "proposed") {
        if (!activePreview || file !== current.path) return;
        Object.assign(body,activePreview);
      }
      const panel = origin.closest(".pm-git-relation").querySelector(".pm-git-source");
      const request = {origin,panel};
      source = request;
      const live = () => source === request && active() && panel.isConnected;
      origin.setAttribute("aria-expanded","true");
      panel.hidden = false;
      panel.innerHTML = `<div class="pm-git-source-head">
        <strong>${sideLabel(side)}</strong><bdi dir="ltr">${esc(file)}</bdi>
        <button class="pm-btn" type="button" data-close-source>${t("收起定义","Close definition")}</button>
        </div><div class="pm-git-excerpt" role="status"></div>`;
      const region = panel.querySelector(".pm-git-excerpt");
      region.textContent = t("正在读取函数定义…","Loading definition…");
      try {
        const data = await post("definition",body);
        if (!live()) return;
        if (data.name !== name || data.side !== side) throw Error("stale");
        if (!Array.isArray(data.lines) || !data.lines.length || !Number.isInteger(data.start_line)) throw Error("failed");
        const rows = data.lines.map((line,i) =>
          `<span><i>${data.start_line+i}</i><code>${esc(line)}</code></span>`).join("");
        region.innerHTML = `<pre tabindex="0" dir="ltr" aria-label="${esc(name)}">${rows}</pre>
          ${data.truncated ? `<small>${t("仅显示节选，定义结束于","Excerpt only. Definition ends at")} L${data.end_line}</small>` : ""}`;
      } catch (err) {
        if (!live()) return;
        region.textContent = err.message === "stale"
          ? t("文件或提交已变化，请刷新后重新查看。","Files or HEAD changed. Refresh to inspect this definition.")
          : t("未能读取此版本中的函数定义。","Could not read this definition in the selected version.");
      }
      panel.scrollIntoView({block:"nearest",inline:"nearest"});
    }

    const selections = new Map();
    function choices(f, groups) {
      if (!groups?.length) {
        if (f.format_only) return "";
        return '<div class="mdiff-zero">' + (f.status !== "modified"
          ? t("整文件新增或删除仅支持查看。","Whole-file additions and deletions are view only.")
          : t("此文件不支持分组还原。","Selective restore is unavailable for this file.")) + '</div>';
      }
      const restore = selections.get(f.path) || [];
      const rows = groups.map(g => {
        const parts = g.parts.map(p => {
          const start = p.added ? p.after_line : p.before_line;
          const end = start + (p.added || p.removed) - 1;
          const range = (p.added ? "" : "HEAD ") + "L" + start + (end > start ? "–" + end : "");
          return `<span class="pm-git-part"><small>${range}</small><bdi dir="ltr">${esc(p.excerpt) || "↵"}</bdi></span>`;
        }).join("");
        return `<label class="pm-git-group">
          <input type="checkbox" data-keep="${g.id}" ${restore.includes(g.id) ? "" : "checked"}>
          <span>${parts}</span>
          <span class="pm-git-counts">${guards(g)}${g.parts.length > 1 ? t(`${g.parts.length} 处联动`,`${g.parts.length} linked`) : ""}
            <span class="pm-git-plus">+${g.added}</span> <span class="pm-git-minus">−${g.removed}</span></span>
        </label>`;
      }).join("");
      return `<details class="pm-git-selection" ${restore.length ? "open" : ""}>
        <summary>${t("选择保留的改动","Choose changes to keep")}<span data-kept></span></summary>
        <p class="mdiff-note">${t("默认全部保留。取消勾选后，可预览将该组改动还原到 HEAD 的结果。",
          "All changes are kept by default. Uncheck a group to preview restoring it to HEAD.")}</p>
        <div class="pm-git-groups">${rows}</div>
        <footer class="pm-git-actions">
          <span role="status" aria-live="polite"></span>
          <button type="button" class="pm-btn" data-reset>${t("全部保留","Keep all")}</button>
          <button type="button" class="pm-btn pm-primary" data-preview>${t("预览还原","Preview restore")}</button>
        </footer></details>`;
    }

    function bindChoices(f, ticket) {
      const pick = pane.querySelector(".pm-git-selection");
      const boxes = [...pick.querySelectorAll("[data-keep]")];
      const reset = pick.querySelector("[data-reset]"), preview = pick.querySelector("[data-preview]");
      const msg = pick.querySelector('[role="status"]'), kept = pick.querySelector("[data-kept]");
      const original = pane.querySelector(".pm-git-original"), slot = pane.querySelector(".pm-git-preview");
      const originalImpact = pane.querySelector(".pm-git-history");
      let seq = 0, restore, digest = "", created = null;
      const live = n => active() && ticket === serial && n === seq;
      function refresh() {
        ++seq;
        restore = boxes.filter(c => !c.checked).map(c => Number(c.dataset.keep));
        selections.set(f.path, restore);
        kept.textContent = `${boxes.length - restore.length} / ${boxes.length}`;
        msg.textContent = restore.length ? t(`待还原 ${restore.length} 组`,`${restore.length} to restore`) : "";
        reset.disabled = preview.disabled = !restore.length;
        digest = "";
        created = null;
        closeSource();
        activePreview = null;
        slot.innerHTML = "";
        original.hidden = false;
        if (originalImpact) originalImpact.hidden = false;
      }
      pick.addEventListener("change", refresh);
      reset.onclick = () => { boxes.forEach(c => c.checked = true); refresh(); };
      refresh();

      async function request(propose) {
        const body = {path:f.path, restore};
        if (propose) body.preview_digest = digest;
        const data = await post(propose ? "proposal" : "preview",body);
        if (!data.preview_digest || (propose ? !data.proposal_id || !data.revision_binding : !data.detail))
          throw Error("stale");
        return data;
      }
      const failure = err => err.message === "stale"
        ? t("文件或提交已变化，请刷新后重新选择。","Files or HEAD changed. Refresh and select again.")
        : t("操作未完成，请刷新后检查 Git 对比和审查队列。","Refresh and check Git changes and the review queue.");

      preview.onclick = async () => {
        if (preview.disabled || !restore.length) return;
        const n = ++seq;
        preview.disabled = true;
        msg.textContent = t("正在预览…","Preparing preview…");
        try {
          const data = await request(false);
          if (!live(n)) return;
          digest = data.preview_digest;
          msg.textContent = t(`预览还原 ${restore.length} 组`,`Previewing ${restore.length} restores`);
          closeSource();
          activePreview = {restore,preview_digest:digest};
          const view = contentView(f, data.detail, true);
          slot.innerHTML = previewImpact(data.impact) + (view?.html ? `<section class="pm-panel mdiff">${view.html}</section>` : "") + `<div class="pm-git-actions pm-panel">
            <span role="status" data-proposal-note>${t("创建提案后仍需人工审查和批准，当前文件不会改变。","A proposal requires manual approval. Your file stays unchanged.")}</span>
            <button type="button" class="pm-btn" data-back>${t("返回对比","Back to diff")}</button>
            <button type="button" class="pm-btn pm-primary" data-propose>${t("创建审查提案","Create proposal")}</button>
          </div>${compare.render(data.detail,en,{preview:true})}`;
          compare.bind(slot);
          view?.bind?.(slot);
          original.hidden = true;
          if (originalImpact) originalImpact.hidden = true;
        } catch (err) {
          if (live(n)) { msg.textContent = failure(err); preview.disabled = false; }
          return;
        }
        const back = slot.querySelector("[data-back]"), submit = slot.querySelector("[data-propose]");
        const note = slot.querySelector("[data-proposal-note]");
        back.onclick = () => { refresh(); preview.focus(); };
        submit.onclick = async () => {
          if (!live(n) || !digest || submit.disabled) return;
          if (!created && window.VibeDocHost?.hasUnsavedDraft?.()) {
            note.textContent = t("请先保存编辑器草稿，再刷新对比。","Save your draft and refresh the comparison first.");
            return;
          }
          const controls = [submit,back,reset,...boxes];
          controls.forEach(c => c.disabled = true);
          try {
            if (!created) {
              note.textContent = t("正在创建提案并运行检查…","Creating proposal and running checks…");
              created = await request(true);
            }
            if (!live(n)) return;
            submit.textContent = t("打开审查","Open review");
            note.textContent = t("提案已创建，文件未改动。","Proposal created. File unchanged.");
            await window.VibeReview.openProposal(created.proposal_id,f.path,created.revision_binding);
          } catch (err) {
            if (live(n) && !created) note.textContent = failure(err);
          } finally {
            if (live(n)) controls.forEach(c => c.disabled = false);
          }
        };
        back.focus({preventScroll:true});
        slot.scrollIntoView({block:"start",inline:"nearest"});
      };
    }

    async function show(f, ticket) {
      if (!active() || ticket !== serial) return;
      const data = await get(revisions+"&binding="+encodeURIComponent(report.binding)+"&path="+encodeURIComponent(f.path));
      if (!active() || ticket !== serial) return;
      if (data.status !== "ok" || data.path !== f.path || data.binding !== report.binding || !data.detail ||
          data.history?.before !== history?.before || data.history?.after !== history?.after) {
        pane.innerHTML = error(data.status === "ok" ? "stale" : data.status);
        return;
      }
      const code = f.format_only ? memo(t("文本相同，仅换行格式或 BOM 不同。","Text matches apart from line endings or the BOM."))
        : !data.detail.base_text && !data.detail.candidate_text ? memo(t("空文件","Empty file"))
        : compare.render(data.detail,en,{git:true,commits:hashes});
      const warning = report.impact_status === "ok" && f.analysis?.status === "ok" ? riskRelations(f) : "";
      const view = !f.format_only && contentView(f, data.detail);
      pane.innerHTML = `<section class="pm-panel mdiff"><div class="pm-git-file">${tag(f.status)}
        <bdi dir="ltr">${esc(f.path)}</bdi>${guards(f)}</div>
        <div class="pm-git-history">${warning}${structure(f.analysis)}${view?.html || ""}</div>
        ${history ? "" : choices(f,data.detail.groups)}</section>
        <div class="pm-git-original">${code}</div><div class="pm-git-preview"></div>`;
      compare.bind(pane);
      view?.bind?.(pane);
      if (!history && data.detail.groups?.length) bindChoices(f,ticket);
    }

    function select(f, delay = false) {
      if (f && f === current) {
        list.querySelector('[aria-current="true"]')?.scrollIntoView({block:"nearest",inline:"nearest"});
        return;
      }
      closeSource();
      activePreview = null;
      current = f;
      const ticket = ++serial;
      clearTimeout(timer);
      if (!f) { pane.innerHTML = ""; return; }
      state.path = f.path;
      for (const btn of list.querySelectorAll("button")) btn.setAttribute("aria-current",String(files[btn.dataset.gitFile]===f));
      list.querySelector('[aria-current="true"]')?.scrollIntoView({block:"nearest",inline:"nearest"});
      if (f.limited) {
        pane.innerHTML = memo(t("文件过大，未生成行级对照或保护区标记。","File too large for line comparison or protected-region checks."));
        return;
      }
      pane.innerHTML = memo(t("正在读取两侧源码…","Loading both versions…"));
      if (delay) timer = setTimeout(() => show(f,ticket),180);
      else return show(f,ticket);
    }

    // macOS text replacement may remove underscores while a name is typed.
    const compact = text => text.replace(/[_-]/g, "");
    const compactIndexes = indexes.map(compact);
    function filter(delay) {
      state.query = input.value;
      const terms = state.query.toLowerCase().trim().split(/\s+/);
      const keys = terms.map(compact);
      const filtered = [];
      const rows = files.map((f,i) => {
        if (state.filter==="guarded" && !f.protected.length || state.filter==="functions" && !count(f) ||
            state.filter==="content" && !content?.supports(f.path) ||
            !terms.every((q,k)=>indexes[i].includes(q) || keys[k] && compactIndexes[i].includes(keys[k]))) return "";
        filtered.push(f);
        const slash = f.path.lastIndexOf("/");
        return `<button type="button" class="pm-row" data-git-file="${i}" title="${esc(f.path)}"
          aria-current="${current===f}">${tag(f.status)}<span class="pm-copy">
          <bdi dir="ltr">${esc(f.path.slice(slash+1))}</bdi><small dir="ltr">${esc(f.path.slice(0,slash+1))}</small>
          <span class="pm-git-meta">${stats(f)} ${guards(f)}</span></span></button>`;
      });
      for (const btn of root.querySelectorAll("[data-git-filter]")) btn.setAttribute("aria-pressed",String(btn.dataset.gitFilter===(state.filter || "all")));
      list.innerHTML = filtered.length ? rows.join("") : memo(t("没有匹配的文件","No matching files"));
      const preferred = filtered.find(f => f.path === (state.path || currentFile)) || filtered[0];
      return select(preferred,delay);
    }
    input.addEventListener("input",() => filter(true));
    input.addEventListener("keydown",e => {
      if (e.isComposing) return;
      if (e.key === "Escape") { e.preventDefault(); input.value = ""; filter(false); }
      if (e.key === "Enter") list.querySelector("button")?.click();
    });
    root.addEventListener("keydown", e => {
      if (source && e.key === "Escape" && !e.isComposing &&
          (source.origin === e.target || source.panel.contains(e.target))) {
        e.preventDefault();
        e.stopPropagation();
        closeSource(true);
      }
    });
    root.addEventListener("click",e => {
      const btn = e.target.closest("button");
      if (!btn || !active()) return;
      const d = btn.dataset;
      if (d.gitFilter) { state.filter = d.gitFilter; filter(false); }
      if (d.gitFile != null) select(files[d.gitFile]);
      if (!history && d.gitName) return inspect(btn);
      if (d.closeSource != null) return closeSource(true);
      if (d.gitSide) {
        closeSource();
        if (d.previewLine != null) {
          const slot = pane.querySelector(".pm-git-preview");
          if (activePreview) compare.focusLine(slot,d.gitSide,Number(d.line),btn);
          return;
        }
        const back = pane.querySelector?.("[data-back]");
        if (back?.disabled) return;
        back?.click();
        compare.focusLine(pane,d.gitSide,Number(d.line),btn);
      }
    });
    await filter(false);
  }
  return {mount};
})();
