/* Parent links follow Git's topological order. Blame always describes committed HEAD. */
window.VDGitHistory = (function () {
  const laneColors = ["var(--accent-primary)", "#169582", "#cf8739", "#418bce", "#c45d86", "#7c9d3f"];
  const tone = index => laneColors[index % laneColors.length];
  const x = lane => 13 + lane * 17;
  const short = id => id.slice(0, 8);
  const branchName = ref => ref.replace(/^refs\/(heads|remotes)\//, "");

  // Each open lane is waiting for one future parent. Multiple children with
  // the same parent converge on that lane instead of creating duplicate nodes.
  function layout(commits) {
    let open = [], serial = 0, width = 1;
    const rows = [];
    for (const commit of commits) {
      const index = open.findIndex(lane => lane.id === commit.id);
      const at = index < 0 ? open.length : index;
      const color = index < 0 ? serial++ : open[index].color;
      const next = open.slice();
      if (index >= 0) next.splice(at, 1);
      const added = [];
      const parents = [...new Set(commit.parents)];
      for (const [k, id] of parents.entries()) {
        if (!next.some(lane => lane.id === id)) added.push({id, color: k ? serial++ : color});
      }
      next.splice(at, 0, ...added);
      width = Math.max(width, at + 1, next.length);
      if (width > 64) return {width:0, rows:[]};
      const edges = [];
      open.forEach((lane, i) => {
        edges.push({from:i, to:i === index ? null : next.indexOf(lane), color:lane.color});
      });
      for (const id of parents) {
        const to = next.findIndex(lane => lane.id === id);
        edges.push({from:at, to, color:next[to].color, fork:true});
      }
      open = next;
      rows.push({at, color, edges});
    }
    return {width:x(width - 1) + 13, rows};
  }

  function glyph(row, width, merge, head) {
    const paths = row.edges.map(({from, to, color, fork}) => {
      const start = x(from), end = x(to);
      const d = "M" + start + (fork ? " 24" : " 0 V24") +
        (to === null ? "" : start === end ? " V48" : " C" + start + " 38 " + end + " 34 " + end + " 48");
      return '<path d="' + d + '" stroke="' + tone(color) + '"/>';
    });
    const cx = x(row.at), color = tone(row.color);
    return '<svg aria-hidden="true" width="' + width + '" height="48" fill="none" stroke-width="2">' +
      paths.join("") + (head ? '<circle cx="' + cx + '" cy="24" r="10" fill="' + color + '" opacity=".16"/>' : "") +
      '<circle cx="' + cx + '" cy="24" r="' + (merge ? 5.7 : 4.5) + '" fill="' + (merge ? "var(--bg-surface)" : color) +
      '" stroke="' + color + '"/>' + (merge ? '<circle cx="' + cx + '" cy="24" r="2.3" fill="' + color + '"/>' : "") + '</svg>';
  }

  async function mount(host, ctx) {
    const {t, esc, signal, get, compare, openFile} = ctx;
    const isBlame = ctx.mode === "blame";
    let request = 0, data, selected, files, branch = "all", line = 1, hint = "", search = "";
    let matches = [], match = 0;
    host.innerHTML = '<section class="vgh"><div class="vgh-tools"></div><div class="vgh-info" aria-live="polite"></div>' +
      '<div class="vgh-body"></div><div class="vgh-foot"></div></section>';
    const panel = host.querySelector(".vgh");
    const one = selector => panel.querySelector(selector);
    const bar = one(".vgh-tools"), info = one(".vgh-info"), body = one(".vgh-body"), foot = one(".vgh-foot");
    const cmd = (key, label, disabled = false) => '<button type="button" data-vgh="' + key + '"' +
      (disabled ? " disabled" : "") + ">" + label + "</button>";
    const good = ticket => !signal.aborted && request === ticket;
    const option = (i, text, current) => '<option value="' + i + '"' + (current ? " selected" : "") + ">" + esc(text) + "</option>";
    const subject = c => esc(c.subject || t("无标题", "Untitled"));
    const author = c => esc(c.author || "—");
    function problem(err) {
      const message = {
        no_head:t("仓库还没有提交。", "This repository has no commits yet."),
        not_repo:t("请先打开本机 Git 仓库。", "Open a local Git repository first."),
        no_git:t("未找到 Git。", "Git is not installed."),
        stale:t("HEAD 已变化，请刷新。", "HEAD has changed. Refresh to continue."),
        unknown_file:t("请选择 HEAD 已跟踪的文件。", "Select a file tracked in HEAD."),
        binary_file:t("只支持 UTF-8 文本文件。", "Only UTF-8 text files are supported."),
        incomplete:t("读取超时或超出大小限制。", "History exceeded the size or time limit.")
      };
      info.innerHTML = "";
      body.textContent = message[err.code || err.error_code] || t("无法读取 Git 历史。", "Could not load Git history.");
      foot.innerHTML = cmd("reset", t("重新加载", "Reload"));
    }

    async function load(path, start = 1, limit = 100) {
      const ticket = ++request, scroll = body.scrollTop, keep = selected?.id;
      const more = !isBlame && limit > 100;
      info.textContent = t("正在读取本地记录…", "Reading local history…");
      body.innerHTML = foot.innerHTML = "";
      selected = null;
      try {
        if (isBlame && !files) {
          const listing = await get("/blame");
          if (!good(ticket)) return;
          files = listing;
          if (!files.files.length) {
            info.textContent = t("HEAD 中没有可标注的文本文件。", "No supported text files in HEAD.");
            return;
          }
          const i = files.files.indexOf(ctx.file);
          path = files.files[Math.max(i, 0)];
          hint = i < 0 && ctx.file ? t("当前文件不在列表，已选择第一项。", "Active file unavailable. Showing first file.") : "";
        }
        if (isBlame) {
          bar.innerHTML = '<select data-vgh-file aria-label="' + t("文件", "File") + '">' +
            files.files.map((v, i) => option(i, v, v === path)).join("") + '</select><code>HEAD · ' +
            short(files.head) + "</code>" + cmd("reset", t("刷新", "Refresh"));
        }
        const result = await get(isBlame
          ? "/blame?path=" + encodeURIComponent(path) + "&start=" + start + "&head=" + files.head
          : "/graph?branch=" + encodeURIComponent(branch) + "&limit=" + limit + (more ? "&head=" + data.head : ""));
        if (!good(ticket)) return;
        data = result;
        if (isBlame) renderBlame();
        else renderGraph(more ? scroll : 0, more ? keep : null);
      } catch (err) {
        if (good(ticket)) problem(err);
      }
    }

    function select(index, reveal = false) {
      const c = isBlame ? data.commits.find(v => v.id === data.lines[index].id) : data.commits[index];
      selected = c;
      if (isBlame) line = data.lines[index].number;
      body.querySelectorAll("[data-vgh-row]").forEach(row => {
        const i = Number(row.dataset.vghRow);
        row.setAttribute("aria-pressed", i === index ? "true" : "false");
        row.classList.toggle("vgh-related", isBlame && data.lines[i].id === c.id);
        if (i === index && reveal) row.scrollIntoView({block:"nearest", inline:"nearest"});
      });
      const refs = isBlame ? [] : data.branches.filter(b => b.id === c.id).map(b => esc(branchName(b.ref)));
      const action = isBlame && data.matches_saved ? cmd("open", t("打开第 " + line + " 行", "Open line " + line)) : "";
      const compareLabel = t("对比父提交", "Compare parent");
      const parents = c.parents.map((id, i) => cmd("parent-" + i, compareLabel + " " + short(id))).join("");
      info.innerHTML = '<div><bdi>' + subject(c) + '</bdi><small><code>' + short(c.id) + '</code> · <bdi>' +
        author(c) + "</bdi> · " + esc(c.date.slice(0, 16).replace("T", " ")) + (refs.length ? " · " + refs.join(" · ") : "") +
        '</small></div><div class="vgh-actions">' + action +
        (c.comparable === false ? '<small>' + t("仅支持对比 HEAD 历史中的提交", "Comparison requires verified HEAD history") + '</small>'
          : parents || '<small>' + t("无父提交", "No parent") + "</small>") + "</div>";
    }

    function find(reveal) {
      const word = search.trim().toLowerCase();
      matches = [];
      const rows = body.querySelectorAll("[data-vgh-row]");
      rows.forEach((row, i) => {
        const c = data.commits[i];
        const found = word && [c.id, c.author, c.subject, row.textContent].join(" ").toLowerCase().includes(word);
        row.classList.toggle("vgh-muted", !!word && !found);
        if (found) matches.push(i);
      });
      match = 0;
      one(".vgh-count").textContent = word ? matches.length + " / " + rows.length : String(rows.length);
      one('[data-vgh="next-match"]').disabled = !matches.length;
      if (matches.length && reveal) select(matches[0], true);
    }

    function renderGraph(scroll, keep) {
      const graph = layout(data.commits), byId = new Map();
      data.branches.forEach(b => {
        if (!byId.has(b.id)) byId.set(b.id, []);
        byId.get(b.id).push(b);
      });
      bar.innerHTML = '<select data-vgh-branch aria-label="' + t("分支", "Branch") + '">' +
        option(-2, t("所有分支", "All branches"), branch === "all") + option(-1, t("仅 HEAD 历史", "HEAD history"), branch === "HEAD") +
        data.branches.map((b,i) => option(i, (b.current ? "● " : "") + (b.ref.startsWith("refs/remotes/") ? "↗ " : "") +
          branchName(b.ref), b.ref === branch)).join("") + '</select><input type="search" placeholder="' +
        t("搜索已加载的提交、作者或哈希", "Find commit, author or hash") + '" aria-label="' + t("搜索提交", "Find commits") +
        '"><span class="vgh-count"></span>' + cmd("next-match", t("下一项", "Next")) + cmd("reset", t("刷新", "Refresh"));
      one("input").value = search;
      body.innerHTML = '<div class="vgh-track" style="--vgh-width:' + graph.width + 'px">' + data.commits.map((c,i) => {
        const branches = byId.get(c.id) || [], head = c.id === data.head, merge = c.parents.length > 1;
        const labels = (head ? '<em>HEAD</em>' : "") + branches.slice(0,2).map(b =>
          '<em class="' + (b.current ? "vgh-active" : "") + '">' + esc(branchName(b.ref)) + '</em>').join("") +
          (branches.length > 2 ? '<small>+' + (branches.length - 2) + '</small>' : "");
        return '<button type="button" class="vgh-commit" data-vgh-row="' + i + '">' +
          (graph.width ? glyph(graph.rows[i], graph.width, merge, head) : "<span></span>") + '<span class="vgh-message"><span>' + labels +
          (merge ? '<small>' + t("合并", "Merge") + "</small>" : "") + '<bdi>' + subject(c) +
          '</bdi></span><small><bdi>' + author(c) + '</bdi> · ' + esc(c.date.slice(0,10)) +
          '</small></span><code>' + short(c.id) + "</code></button>";
      }).join("") + "</div>";
      const canLoad = data.more && data.commits.length < data.maximum;
      foot.innerHTML = '<span>' + (graph.width ? t("双圈表示合并。选择提交可查看父版本。", "Double rings mark merges. Select a commit to inspect its parents.")
        : t("并行分支过多，已切换到列表。请选单一分支查看连线。","Too many lanes. Filter to a branch to view edges.")) +
        (data.branches_limited ? t(" 分支列表已截断。", " Branch list truncated.") : "") +
        (data.more && !canLoad ? t(" 已达到显示上限。", " Display limit reached.") : "") + "</span>" +
        (canLoad ? cmd("more",t("加载更多", "Load more")) : "");
      if (data.commits.length) select(Math.max(0, data.commits.findIndex(c => c.id === keep)));
      else info.textContent = t("没有找到提交。", "No commits found.");
      find(false);
      body.scrollTop = scroll;
    }

    function renderBlame() {
      const map = new Map(data.commits.map((c,i) => [c.id, {c, color:tone(i)}]));
      body.innerHTML = '<div class="vgh-lines">' + data.lines.map((row, i) => {
        const {c, color} = map.get(row.id);
        const repeat = i && data.lines[i - 1].id === row.id;
        return '<button type="button" class="vgh-line" data-vgh-row="' + i + '" style="--vgh-mark:' + color +
          '"><span class="vgh-by' + (repeat ? ' vgh-repeat' : '') + '"><code>' + short(c.id) +
          '</code><bdi>' + author(c) + '</bdi><time>' + esc(c.date.slice(0,10)) + '</time></span><span class="vgh-num">' +
          row.number + '</span><code class="vgh-source">' + esc(row.text) +
          (row.truncated ? '<em>' + t("… 已截断", "… truncated") + '</em>' : "") + '</code></button>';
      }).join("") + "</div>";
      const n = data.start, size = data.page_size, end = n + data.lines.length - 1;
      const note = [hint, files.limited ? t("文件列表已截断。","File list truncated.") : "",
        data.matches_saved ? "" : t("磁盘文件与 HEAD 不同，行号仅对应提交版本。", "Saved file differs. Line numbers refer to HEAD.")];
      foot.innerHTML = '<span>' + note.filter(Boolean).join(" ") + '</span><div class="vgh-actions">' +
        cmd("prev", t("上一页", "Previous"), n <= 1) + '<span>' + (data.total ? n + "–" + end + " / " : "") +
        data.total + '</span>' + cmd("next", t("下一页", "Next"), end >= data.total) + '</div>';
      if (data.total > size) {
        const jump = t("跳到行", "Go to line");
        bar.insertAdjacentHTML("beforeend", '<form class="vgh-jump"><input type="number" min="1" max="' + data.total +
          '" required aria-label="' + jump + '" value="' + n + '"><button type="submit">' + jump + '</button></form>');
        one(".vgh-jump").onsubmit = event => {
          event.preventDefault();
          if (signal.aborted || !selected) return;
          const target = one(".vgh-jump input").valueAsNumber;
          if (!Number.isInteger(target) || target < 1 || target > data.total) return;
          if (target >= n && target <= end) select(target - n, true);
          else load(data.path, target);
        };
      }
      if (data.lines.length) select(0);
      else info.textContent = t("HEAD 中的文件为空。", "This file is empty at HEAD.");
      body.scrollTop = body.scrollLeft = 0;
    }

    function nextMatch() {
      if (matches.length) {
        match = (match + 1) % matches.length;
        select(matches[match], true);
      }
    }
    panel.addEventListener("input", event => {
      if (!signal.aborted && event.target.type === "search" && selected) {
        search = event.target.value;
        find(true);
      }
    });
    panel.addEventListener("keydown", event => {
      if (!signal.aborted && event.key === "Enter" && event.target.type === "search" && selected) nextMatch();
    });
    panel.addEventListener("change", event => {
      if (signal.aborted) return;
      const i = Number(event.target.value);
      if (event.target.hasAttribute("data-vgh-branch")) {
        branch = i < 0 ? i === -1 ? "HEAD" : "all" : data.branches[i].ref;
        search = "";
        load();
      } else if (event.target.hasAttribute("data-vgh-file")) {
        hint = "";
        load(files.files[i]);
      }
    });
    panel.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (!button || signal.aborted) return;
      const action = button.dataset.vgh;
      if (action === "reset") {
        files = null;
        branch = "all";
        search = "";
        bar.innerHTML = "";
        return load();
      }
      if (!selected) return;
      if (button.dataset.vghRow !== undefined) return select(Number(button.dataset.vghRow));
      if (action === "next-match") nextMatch();
      if (action === "more") load(null, 1, Math.min(data.maximum, data.commits.length + 100));
      if (action === "prev") load(data.path, Math.max(1, data.start - data.page_size));
      if (action === "next") load(data.path, data.start + data.page_size);
      if (action === "open" && data.matches_saved) openFile(data.path, line, data.saved_digest);
      if (action?.startsWith("parent-") && selected.comparable !== false) {
        const parent = selected.parents[Number(action.slice(7))];
        if (parent) compare(parent, selected.id, data.head);
      }
    });
    return load();
  }

  return {mount};
})();
