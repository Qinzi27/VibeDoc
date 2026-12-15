/* Review and Lab share a read-only HEAD check. These slots live outside both
   editors, so a late result never rebuilds their forms or consumes a draft. */
window.VibeRegressionMonitor = (function () {
  function create({t,esc,icon,pathNow,sessionNow,scope,threshold,open}) {
    let slot, timer, generation = 0, result;

    function paint() {
      if (!slot) return;
      const current = result;
      if (!current || !current.valid()) {
        slot.hidden = true;
        slot.innerHTML = "";
        return;
      }
      if (!current.analysis) {
        const message = current.partial
          ? t("导入关系不完整，已暂停架构回归检查。","Architecture checks paused. Import data is incomplete.")
          : t("暂时无法检查架构回归。","Architecture checks are unavailable.");
        slot.innerHTML = `<div class="pm-notice">${message}
          <button type="button" class="pm-btn" data-action="retry">${t("重试","Retry")}</button></div>`;
        slot.querySelector('[data-action="retry"]').addEventListener("click",refresh);
      } else {
        const {analysis,target} = current;
        const context = target.scope === "repo"
          ? t("HEAD → 已保存工作区（含应用源码）","HEAD → Saved workspace (including app source)")
          : t("HEAD → 已保存工作区","HEAD → Saved workspace");
        slot.innerHTML = window.VibeMapRegressionView.summary(analysis,{t,esc,icon},target.threshold,context);
        slot.querySelector('[data-action="regressions"]')?.addEventListener("click",()=>{
          if (current.valid()) open(target);
        });
      }
      slot.hidden = !slot.innerHTML;
    }

    async function check(ticket,path) {
      const valid = () => generation === ticket && path === pathNow() && !sessionNow();
      try {
        const key = await scope();
        if (!valid()) return;
        if (key !== "workspace" && key !== "repo") throw new Error("Invalid map scope");
        const response = await fetch("/api/workspace/project-map/git?scope="+key+"&architecture=1",{cache:"no-store"});
        if (!valid()) return;
        if (!response.ok) throw new Error("Unavailable");
        const report = await response.json();
        if (!valid()) return;
        if (["no_git","not_repo","no_head","remote"].includes(report.status)) return paint();
        if (!report.ok || report.status !== "ok" || report.workspace_path !== path || report.history ||
            !report.binding || !Array.isArray(report.files)) {
          result = {valid,partial:report.status === "incomplete"};
        } else {
          const target = {scope:key,path,binding:report.binding,threshold:threshold()};
          const analysis = window.VibeMapRegressions.analyze(report,target.threshold);
          if (!analysis.partial && window.VibeMapRules) {
            // Retain only the count for this Git binding. Opening the strip
            // re-reads both the comparison and the current project's rules.
            try {
              const record = await window.VibeMapRules.load(path);
              if (!valid()) return;
              target.ruleRevision = record.revision;
              if (record.rules.length) {
                const changes = window.VibeMapRules.compare(report,record.rules);
                if (changes.partial) analysis.rulesUnavailable = true;
                else analysis.violations = changes.added.length;
              }
            } catch (_) { analysis.rulesUnavailable = true; }
            if (!valid()) return;
          }
          if (!analysis.alerts.length && (analysis.violations || analysis.rulesUnavailable)) target.rulesOnly = true;
          result = analysis.partial ? {valid,partial:true} : {valid,analysis,target};
        }
        paint();
      } catch (_) {
        if (!valid()) return;
        result = {valid};
        paint();
      }
    }

    function schedule(delay) {
      // Invalidate immediately, even while related save and watch events coalesce.
      const ticket = ++generation;
      clearTimeout(timer);
      result = null;
      if (!slot || sessionNow()) return paint();
      const path = pathNow();
      if (!path) return paint();
      // Keep the row in place above the editor while refreshing. Do not
      // leave a previous all-clear or a clickable stale binding on screen.
      if (delay && !slot.hidden) {
        slot.innerHTML = `<div class="reg-bar" aria-busy="true">
          ${icon("activity",16)}${t("正在检查架构回归…","Checking for regressions…")}</div>`;
      } else paint();
      if (delay) timer = setTimeout(()=>check(ticket,path),delay);
      else return check(ticket,path);
    }
    function refresh() { return schedule(0); }
    function activate(mode) {
      if (slot) slot.hidden = true;
      slot = ["review","lab"].includes(mode) ? document.getElementById(mode+"-regressions") : null;
      return refresh();
    }
    function changed(event) {
      if (!slot || (event.detail?.workspace && event.detail.workspace !== pathNow())) return;
      schedule(350);
    }
    for (const event of ["focus","vibedoc:document-saved","vibedoc:review-applied","vibedoc:disk-changed","vibedoc:rules-changed"]) {
      window.addEventListener(event,changed);
    }
    window.addEventListener("vibedoc:workspace-changed",refresh);
    window.addEventListener("vibedoc:lang-changed",paint);
    return {activate,refresh};
  }
  return {create};
})();
