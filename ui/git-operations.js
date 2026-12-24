/* Explicit, snapshot-bound operations. No polling and no implicit remote reads. */
window.VDGitOperations = (() => {
  async function mount(host, {get, post, t, esc, icon, onChanged, signal}) {
    const active = () => !signal.aborted && host.isConnected;
    const actions = {
      stage:t("暂存所选", "Stage selected"), unstage:t("取消暂存所选", "Unstage selected"),
      commit:t("提交暂存内容", "Commit staged"), pull:t("拉取", "Pull"), push:t("推送", "Push")
    };
    const kinds = {
      A:t("新增", "Added"), M:t("修改", "Modified"), D:t("删除", "Deleted"),
      "?":t("未跟踪", "Untracked"), U:t("冲突", "Conflict"), T:t("类型变化", "Type changed")
    };
    const message = t("提交说明", "Commit message");
    const btn = (action, text, disabled = false) =>
      `<button type="button" data-go="${action}" ${disabled ? "disabled" : ""}>${text}</button>`;
    const refresh = btn("refresh", t("刷新", "Refresh"));
    // Show invisible control characters and direction overrides explicitly.
    const path = name => `<bdi dir="ltr">${esc(String(name).replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g,
      c => "\\u" + c.charCodeAt(0).toString(16).padStart(4,"0")))}</bdi>`;
    const loading = text => { host.innerHTML = `<div class="vgo" role="status">${text}</div>`; };
    let state, draft = "", busy = false;
    const failure = e => {
      const msg = e?.message || t("未能获取 Git 状态", "Git status unavailable");
      host.innerHTML = `<div class="vgo"><div class="vgo-bar"><span role="alert">${esc(msg)}</span>${refresh}</div></div>`;
      host.querySelector("button").onclick = () => load();
    };

    async function load() {
      if (!active() || busy) return;
      busy = true;
      loading(t("正在读取暂存区和工作区…", "Reading index and working tree…"));
      try {
        state = await get("/status");
        if (active()) render();
      } catch (e) {
        if (active()) failure(e);
      } finally { busy = false; }
    }

    function render(notice = "") {
      const {branch, head, upstream, ahead, behind, sync, files, blocked} = state;
      const staged = files.filter(f => f.index !== ".");
      const changed = files.filter(f => f.worktree !== ".");
      const list = (rows, col, title, action) => `<section>
        <div class="vgo-bar"><strong>${title} · ${rows.length}</strong>${btn(action, actions[action], true)}</div>
        <div class="vgo-list">${rows.map((f, i) => {
          const code = f[col];
          return `<label><input type="checkbox" data-pick="${action}" value="${i}" ${!f.safe || blocked ? "disabled" : ""}>
            <span data-kind="${esc(code)}">${kinds[code] || esc(code)}</span>${path(f.path)}</label>`;
        }).join("") || `<p>${t("没有文件", "No files")}</p>`}</div>
      </section>`;
      const notes = [];
      if (blocked) notes.push(t("请先在终端处理冲突或完成进行中的 Git 操作。", "Complete pending Git operations or resolve conflicts in the terminal first."));
      if (!sync) notes.push(t("同步需要已配置且可用的单一上游分支。", "Sync requires a single, supported upstream branch."));
      else if (behind && ahead) notes.push(t("分支已分叉，请在终端处理后刷新。", "Branches diverged. Reconcile them in the terminal, then refresh."));
      else if (files.length) notes.push(t("拉取前请先清理工作区和暂存区。", "Pull requires a clean working tree and index."));
      if (files.some(f => !f.safe)) notes.push(t("符号链接、嵌套仓库等特殊路径请在终端操作。", "Use the terminal for symlinks, nested repositories and other special paths."));
      const ready = !blocked && sync && head;
      host.innerHTML = `<div class="vgo">
        <div class="vgo-bar">
          <strong>${icon("git-branch")} ${path(branch)} <code>${head ? esc(head.slice(0,8)) : t("尚无提交", "No commits")}</code></strong>
          ${upstream ? `<span>${path(upstream)} · ↑ ${ahead} ${t("领先", "ahead")} · ↓ ${behind} ${t("落后", "behind")}</span>` : ""}
          <div class="vgo-buttons">${refresh}${btn("pull", actions.pull, !ready || !!files.length || (!!ahead && !!behind))}
          ${btn("push", actions.push, !ready || !ahead || !!behind)}</div>
        </div>
        <small>${t("全仓库 · 仅已保存文件 · 领先与落后基于本地跟踪记录。刷新不会连接远端。",
          "Entire repository · Saved files only · Counts use local tracking refs. Refresh stays offline.")}</small>
        ${notes.length ? `<p class="vgo-warn">${notes.join(" ")}</p>` : ""}
        <div class="vgo-feedback" aria-live="polite">${esc(notice)}</div>
        <div class="vgo-columns">
          ${list(changed, "worktree", t("工作区", "Working tree"), "stage")}
          ${list(staged, "index", t("暂存区", "Staged"), "unstage")}
        </div>
        <div class="vgo-commit">
          <textarea rows="2" maxlength="4096" aria-label="${message}" placeholder="${message}">${esc(draft)}</textarea>
          ${btn("commit", actions.commit, true)}
        </div>
        <small>${t("提交包含暂存区的全部内容。暂存区的勾选只用于取消暂存。", "Commit includes the entire index. Staged checkboxes only select files to unstage.")}</small>
      </div>`;
      const box = host.querySelector(".vgo"), area = box.querySelector("textarea");
      const button = id => box.querySelector(`[data-go="${id}"]`);
      const selected = id => Array.from(box.querySelectorAll(`[data-pick="${id}"]:checked`),
        item => (id === "stage" ? changed : staged)[Number(item.value)].path);
      const update = () => {
        draft = area.value;
        button("stage").disabled = blocked || !selected("stage").length;
        button("unstage").disabled = blocked || !selected("unstage").length;
        button("commit").disabled = blocked || !staged.length || !draft.trim() || branch === "(detached)";
      };
      area.oninput = update;
      box.onchange = update;
      update();
      button("refresh").onclick = () => load();
      for (const id of Object.keys(actions)) button(id).onclick = () => {
        if (busy || !active() || button(id).disabled) return;
        const paths = id === "commit" ? staged.map(f => f.path) : selected(id);
        const payload = {action:id, binding:state.binding, confirmed:true};
        if (id === "commit") payload.message = draft.trim();
        if (["stage", "unstage"].includes(id)) payload.paths = paths;
        const details = {
          stage:t("按磁盘中的完整文件更新暂存区。", "Stage complete files as saved on disk."),
          unstage:t("从暂存区撤回所选文件，保留磁盘内容。", "Unstage these files and keep their contents on disk."),
          commit:t("将全部暂存内容提交到本地分支。", "Commit all staged content to the local branch."),
          pull:t("连接上游，仅允许快进。可能更新磁盘文件。", "Fetch from upstream and fast-forward only. This may update files on disk."),
          push:t("将本地提交发送到上游分支。不会强制推送。", "Send local commits to the upstream branch without force.")
        };
        const ref = id === "pull" ? `${upstream} → ${branch}` : id === "push" ? `${branch} → ${upstream}` : branch;
        const confirm = box.querySelector(".vgo-feedback");
        const enabled = Array.from(box.querySelectorAll("button,input,textarea")).filter(el => !el.disabled);
        enabled.forEach(el => el.disabled = true);
        const cautions = [];
        if (["stage","unstage"].includes(id) && paths.some(p => staged.some(f => f.path === p && f.worktree !== "."))) {
          cautions.push(t("部分文件同时有已暂存和未暂存版本。本次操作会替换暂存版本。",
            "Some files also have unstaged changes. This will replace their staged versions."));
        }
        if (["stage","commit"].includes(id) && paths.some(p => /(^|\/)(\.env(\..+)?|id_rsa|id_ed25519|credentials(\.json)?|[^/]+\.(pem|key|p12))$/i.test(p))) {
          cautions.push(t("所选文件可能含有密钥或凭证，请先检查。", "Check these files for keys or credentials before proceeding."));
        }
        confirm.innerHTML = `<section class="vgo-confirm">
          <strong>${actions[id]} · ${path(ref)} ${head ? esc(head.slice(0,8)) : ""}</strong>
          <p>${details[id]}</p>
          ${cautions.map(text => `<p class="vgo-warn">${text}</p>`).join("")}
          ${id === "commit" ? `<pre>${esc(payload.message)}</pre>` : ""}
          ${paths.length ? `<div class="vgo-list">${paths.map(path).join("")}</div>` : ""}
          <div class="vgo-buttons">${btn("cancel", t("取消", "Cancel"))}
            ${btn("confirm", t("确认", "Confirm") + " · " + actions[id])}</div></section>`;
        let pending = true;
        button("cancel").onclick = () => {
          if (busy || !active() || !pending) return;
          pending = false;
          confirm.innerHTML = "";
          enabled.forEach(el => el.disabled = false);
          button(id).focus();
        };
        button("confirm").onclick = async () => {
          if (busy || !active() || !box.isConnected || !pending) return;
          pending = false;
          if (id === "pull" && window.VibeDocHost?.hasUnsavedDraft?.()) {
            render(t("请先保存或放弃编辑器草稿，再拉取。", "Save or discard editor drafts before pulling."));
            return;
          }
          busy = true;
          loading(t("Git 操作执行中…", "Running Git operation…"));
          try {
            state = await post("/action", payload);
            if (!active()) return;
            if (id === "commit") draft = "";
            render(`${actions[id]} · ${t("完成", "Done")}`);
            onChanged?.(id);
          } catch (e) {
            if (active()) failure(e);
          } finally { busy = false; }
        };
        button("cancel").focus();
      };
    }
    await load();
  }
  return {mount};
})();
