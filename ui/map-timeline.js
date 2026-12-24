/* Revision picker for a local Git project. Never mix a live diff into a commit pair. */
window.VibeMapTimeline = (function () {
  const endpoint = "/api/workspace/project-map/git";
  const oid = value => typeof value === "string" && /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(value);

  function create({path,scope,read,valid,paint,t,esc,icon}) {
    // Git lists newest first. The horizontal rail reads from older to newer.
    let commits = [], head, more = false, before, after;
    let pending = "", problem = "", serial = 0, pageError = false;
    let anchor, scroll;
    const current = ticket => ticket === serial && valid();
    const at = id => commits.findIndex(c=>c.id===id);
    const get = url => read(url).catch(()=>({status:"error"}));
    const issued = data => data.status !== "ok" ? data.status || "error" : data.workspace_path === path ? "" : "stale";
    const selected = () => ({before,after,head,commits,more});

    async function load(previous) {
      const ticket = ++serial;
      pending = "history";
      paint(null);
      const page = await get(endpoint+"/history?offset=0");
      if (!current(ticket)) return;
      pending = "";
      problem = issued(page);
      if (!problem && (!Array.isArray(page.commits) || !oid(page.head) || page.commits[0]?.id !== page.head ||
          !page.commits.every(c=>oid(c.id)))) problem = "stale";
      if (problem) return paint(null);
      head = page.head;
      const saved = previous?.head === head && previous.commits?.length > page.commits.length;
      commits = saved ? previous.commits : page.commits;
      more = saved ? previous.more : !!page.more;
      // A parent selected on the branch graph can be outside the first page.
      // Resolve both ends against the same HEAD and never silently substitute a pair.
      if (previous?.fromGraph) {
        while (head === previous.head && more && commits.length < 1200 &&
               (at(previous.before) < 0 || at(previous.after) < 0)) {
          pending = "history";
          const next = await get(endpoint+"/history?offset="+commits.length);
          if (!current(ticket)) return;
          pending = "";
          if (issued(next) || next.head !== head || !next.commits?.length ||
              !next.commits.every(c=>oid(c.id) && at(c.id)<0)) break;
          commits = commits.concat(next.commits);
          more = !!next.more;
        }
        if (head !== previous.head || at(previous.before)<0 || at(previous.after)<0) {
          problem = "stale";
          commits = [];
          return paint(null);
        }
      }
      if (commits.length < 2) {
        problem = "single";
        return paint(null);
      }
      const resume = previous && at(previous.before)>=0 && at(previous.after)>=0;
      return compare(resume ? previous.before : commits[1].id, resume ? previous.after : commits[0].id);
    }

    async function compare(left,right,focus) {
      if (left === right || at(left)<0 || at(right)<0) return;
      before = left;
      after = right;
      anchor = focus || after;
      scroll = undefined;
      const ticket = ++serial;
      problem = "";
      pending = "pair";
      paint(null);
      const report = await get(endpoint+"?scope="+scope+"&architecture=1&before="+left+"&after="+right);
      if (!current(ticket)) return;
      pending = "";
      problem = issued(report);
      if (!problem && (report.history?.before !== left || report.history?.after !== right ||
          report.head !== right || !report.binding || !report.architecture || !Array.isArray(report.files))) problem = "stale";
      paint(problem ? null : report);
    }

    async function loadMore() {
      if (!more || pending) return;
      const ticket = ++serial;
      pending = "page";
      pageError = false;
      paint();
      const page = await get(endpoint+"/history?offset="+commits.length);
      if (!current(ticket)) return;
      pending = "";
      if (issued(page) || page.head !== head || !Array.isArray(page.commits) || !page.commits.length ||
          !page.commits.every(c=>oid(c.id) && at(c.id)<0)) {
        pageError = true;
      } else {
        anchor = page.commits[0].id;
        scroll = undefined;
        commits = commits.concat(page.commits);
        more = !!page.more;
      }
      paint();
    }

    function step(delta) {
      const a = commits[at(before)+delta], b = commits[at(after)+delta];
      if (a && b) return compare(a.id,b.id);
    }
    function jump(id) {
      const i = at(id);
      if (i < 0 || commits.length<2) return;
      const end = Math.min(i,commits.length-2);
      return compare(commits[end+1].id, commits[end].id, id);
    }
    function pick(side,id) {
      if (side === "before") return compare(id,after,id);
      if (side === "after") return compare(before,id,id);
    }
    function restore(root) {
      const rail = root.querySelector(".mt-rail");
      if (!rail) return;
      if (scroll != null) rail.scrollLeft = scroll;
      else {
        const active = rail.querySelector('[data-commit="'+anchor+'"]');
        if (active) rail.scrollLeft = active.offsetLeft - (rail.clientWidth-active.offsetWidth)/2;
      }
    }
    function message() {
      if (pending === "history") return t("正在读取提交记录…","Loading commits…");
      if (pending === "pair") return t("正在对比两次提交的架构…","Comparing the two commits…");
      return ({
        single:t("当前分支只有一次提交。至少需要两次提交才能比较历史版本。",
          "This branch has only one commit. Comparing revisions requires two."),
        not_repo:t("请先打开本机 Git 仓库。","Open a local Git repository first."),
        no_head:t("当前仓库还没有提交记录。","This repository has no commits yet."),
        no_git:t("未找到本机 Git。","Git was not found on this device."),
        remote:t("时间轴仅支持本机 Git 仓库。","The timeline requires a local Git repository."),
        invalid_revision:t("所选提交已不在当前历史中，请刷新。","The selected commits are no longer in this history. Refresh to continue."),
        stale:t("项目或提交记录已变化，请刷新。","The workspace or history changed. Please refresh."),
        incomplete:t("所选版本超出扫描范围，请缩小项目范围。","The selected versions exceed scan limits. Open a smaller folder.")
      })[problem] || (problem ? t("无法读取提交记录，请刷新后重试。","Cannot read these revisions. Refresh to retry.") : "");
    }
    function render() {
      const msg = message();
      const note = msg ? `<div class="mt-note" role="status">${esc(msg)}</div>` : "";
      if (commits.length<2) return note;
      const lo = Math.min(at(before),at(after)), hi = Math.max(at(before),at(after));
      let digits = 8;
      while (digits < before.length && before.slice(0,digits) === after.slice(0,digits)) digits++;
      const short = id=>id.slice(0,digits);
      const date = c=>String(c.date || "").slice(0,10);
      const subject = c=>String(c.subject || t("无标题","Untitled commit")).replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g," ");
      const describe = c=>`${short(c.id)} · ${date(c)} · ${subject(c)}`;
      const picker = (side,caption) => {
        const left = side==="before", value = left ? before : after, other = left ? after : before;
        const current = commits[at(value)];
        return `<label class="mt-picker mt-${side}"><span>${caption}</span>
          <select data-revision="${side}" aria-label="${caption}" title="${esc(describe(current))}">
          ${commits.map(c=>`<option value="${c.id}" ${c.id===value ? "selected" : ""} ${c.id===other ? "disabled" : ""}>${esc(describe(c))}</option>`).join("")}
          </select></label>`;
      };
      const action = (id,name,content,disabled) =>
        `<button type="button" class="pm-btn" data-action="${id}" title="${name}" aria-label="${name}" ${disabled ? "disabled" : ""}>${content}</button>`;
      const older = t("向前回看一组","Earlier pair"), newer = t("向后查看一组","Later pair");
      const cards = commits.map((c,i)=>{
        const side = c.id===before ? "before" : c.id===after ? "after" : "";
        const code = c.id===before ? "A" : c.id===after ? "B" : "";
        const help = t("对比相邻提交","Compare adjacent commits")+" · "+describe(c);
        return `<button type="button" data-commit="${c.id}" aria-label="${esc(help)}" title="${esc(help)}"
            class="mt-commit${side ? " mt-"+side : ""}${i>=lo && i<=hi ? " mt-range" : ""}" aria-pressed="${!!side}">
          <span class="mt-marker" aria-hidden="true">${code}</span>
          <span class="mt-stamp"><code>${short(c.id)}</code> ${esc(date(c).slice(5))}</span>
          <bdi>${esc(subject(c))}</bdi></button>`;
      }).reverse().join("");
      const loadLabel = t("加载更早提交","Load earlier commits");
      return `<section class="mt-panel pm-panel" aria-label="${t("架构演化时间轴","Architecture timeline")}">
        <div class="mt-controls">
          ${picker("before",t("A 起点","A From"))}
          ${action("swap-revisions",t("交换起点和终点","Swap revisions"),"⇄")}
          ${picker("after",t("B 终点","B To"))}
          <div class="mt-step">${action("older",older,icon("chevron-left") || "‹",hi===commits.length-1)}
            ${action("newer",newer,icon("chevron-right") || "›",lo===0)}</div>
        </div>
        <div class="mt-rail">${more ? action("more-history",loadLabel,pending==="page" ? "…" : loadLabel,!!pending) : ""}${cards}</div>
        <div class="mt-help"><span>${t("点击提交对比相邻版本，或用上方菜单选择任意两次提交。","Select a commit for an adjacent pair, or pick any two revisions above.")}</span>
          <span>${t(`已载入 ${commits.length} 次提交`,`${commits.length} commits loaded`)} · ${t("只读","Read only")}</span></div>
        ${pageError ? `<div class="mt-note" role="alert">${t("无法追加提交记录，请刷新时间轴。","Unable to load more commits. Refresh the timeline.")}</div>` : ""}
        ${note}</section>`;
    }
    return {load,step,jump,pick,loadMore,render,restore,selected,swap:()=>compare(after,before),
      remember:x=>{scroll=x;}, get waiting(){return !!pending || !!problem;}};
  }
  return {create};
})();
