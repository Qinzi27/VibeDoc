/* Local, directed module rules. The editor can simulate policy changes against
   the map without changing the rules used for Git or proposal comparisons. */
window.VibeMapRulesView = (function () {
  const key = (a,b)=>JSON.stringify([a,b]);
  const signature = rules=>JSON.stringify(rules.map(r=>[r.from,r.kind,r.to]).sort((a,b)=>
    a[0]<b[0] ? -1 : a[0]>b[0] ? 1 : a[2]<b[2] ? -1 : a[2]>b[2] ? 1 : 0));

  function create(path,{t,esc,icon,modName,valid,changed,edited}) {
    const engine = window.VibeMapRules;
    let model, saved, draft = [], undo = [], from, mode = "deny", focusTarget = "";
    let available = false, saving = false, conflict = false, message = "", exchange = null, query = "";
    let live, links = new Set(), modules, counts, slot, fileQuery = "", matching;
    const dirty = ()=>!!saved && signature(saved.rules)!==signature(draft);
    const label = id=>id==="__root__" ? t("根目录","Root") :
      model.modules.has(id) ? modName(model.modules.get(id)) : id;
    const name = id=>id==="__root__" || label(id)===id ? label(id) : label(id)+" · "+id;
    const text = value=>'<bdi dir="ltr">'+esc(value)+'</bdi>';
    const mine = ()=>draft.filter(r=>r.from===from);
    const pickMode = ()=>{ mode = mine()[0]?.kind || "deny"; };
    const sources = ()=>new Set(draft.map(r=>r.from));
    const include = (a,b)=>engine.validate([{kind:"deny",from:a,to:b}]);
    const missing = id=>!model.modules.has(id);
    const enabled = ()=>available && !!saved && !conflict && !saving;
    const check = (id,attr)=>id ? " "+attr : "";
    const rowKey = r=>key(r.from,r.to);

    function index() {
      live = saved ? engine.inspect(model,saved.rules) : null;
      links = new Set(available && live ? live.violations.map(v=>key(v.source,v.target)) : []);
      modules = [...model.modules.keys()].sort((a,b)=>name(a).localeCompare(name(b)));
      counts = new Map();
      for (const e of model.edges) {
        const n = e.pairs.filter(p=>p.kind==="import").length;
        if (n) counts.set(key(e.from,e.to),n);
      }
    }

    function sync(next,record=saved) {
      model = next;
      if (!saving) {
        available = !!record;
        const pending = dirty();
        // Never re-base a local edit onto a revision the user has not seen.
        if (pending && (!record || record.revision!==saved.revision || record.project_id!==saved.project_id)) {
          conflict = true;
        } else if (!pending) {
          if (saved?.revision!==record?.revision || saved?.project_id!==record?.project_id) undo = [];
          draft = record?.rules || [];
          conflict = false;
        }
        if (record || !pending) saved = record;
      }
      index();
      if (!from || (missing(from) && !sources().has(from))) choose();
      else pickMode();
    }

    function choose(source,target="") {
      from = source || draft[0]?.from || model.edges.find(e=>counts.has(key(e.from,e.to)))?.from || modules[0];
      focusTarget = target;
      query = "";
      message = "";
      pickMode();
    }

    function edit(rules) {
      if (!enabled()) return;
      if (!engine.validate(rules)) {
        message = rules?.length>128 ? t("一个项目最多保存 128 条规则。","A project can have up to 128 rules.")
          : t("请检查模块名、重复项和方向。同一起点只能用一种模式。",
              "Check module IDs, duplicates and direction. Use one mode per source.");
        return false;
      }
      if (signature(draft)!==signature(rules)) {
        undo = undo.slice(-31).concat([draft]);
        draft = rules;
      }
      message = "";
      return true;
    }

    function replace(kind,targets) {
      if (!edit([...draft.filter(r=>r.from!==from),...targets.map(to=>({kind,from,to}))])) return;
      if (!targets.length && missing(from)) choose();
      else mode = kind;
    }

    function action(op,id) {
      if (op==="source") return choose(id);
      if (op==="exchange") {
        exchange = exchange===null ? JSON.stringify(draft,null,2) : null;
        message = "";
        return;
      }
      if (op==="discard" && saved && !saving) {
        draft = saved.rules;
        undo = [];
        conflict = false;
        exchange = null;
        message = "";
        choose(missing(from) && !sources().has(from) ? undefined : from);
        return;
      }
      if (!enabled()) return;
      const targets = mine().map(r=>r.to);
      if (op==="undo" && undo.length) {
        draft = undo.pop();
        message = "";
        if (missing(from) && !sources().has(from)) choose();
        else pickMode();
      } else if (op==="import") {
        try {
          if (exchange.length>2000000) throw new Error();
          const rules = JSON.parse(exchange);
          if (edit(rules)) { exchange = null; choose(); }
        } catch (_) { message = t("请输入有效的规则 JSON 数组。","Enter a valid JSON array of rules."); }
      } else if (op==="deny" || op==="allow") {
        replace(op,targets);
      } else if (op==="toggle" && include(from,id)) {
        replace(mode,targets.includes(id) ? targets.filter(x=>x!==id) : targets.concat(id));
      } else if (op==="baseline" && !live.partial) {
        const current = modules.filter(to=>counts.has(key(from,to)));
        if (current.length) replace("allow",current);
      } else if (op==="clear") {
        replace("deny",[]);
      }
    }

    async function save() {
      if (!valid() || !enabled() || !dirty()) return;
      saving = true;
      message = "";
      paint();
      const prior = saved;
      try {
        const result = await engine.save(prior,draft);
        saved = result;
        draft = result.rules;
        undo = [prior.rules];
        exchange = null;
        message = t("已保存到本机，提案预检将使用这组规则。","Saved locally. Proposal checks now use these rules.");
        index();
        window.dispatchEvent(new CustomEvent("vibedoc:rules-changed",{detail:{workspace:path}}));
      } catch (error) {
        if (error.status===409) conflict = true;
        else message = t("保存失败，草稿仍在。请重试。","Save failed. Your draft is still here. Try again.");
      } finally {
        saving = false;
        if (valid()) {
          changed();
          paint("save");
        }
      }
    }

    function button(op,caption,opts={}) {
      return `<button type="button" class="pm-btn ${opts.style || ""}" data-rule="${op}"
        ${opts.id!=null ? 'data-id="'+esc(opts.id)+'"' : ""}${check(opts.disabled,"disabled")}
        ${opts.pressed!=null ? 'aria-pressed="'+opts.pressed+'"' : ""}>${caption}</button>`;
    }
    const warn = text=>`<p class="mr-warning" role="status">${text}</p>`;
    function targets() {
      const checked = new Set(mine().map(r=>r.to));
      const all = [...new Set([...checked,...modules])].filter(id=>include(from,id));
      const rank = id=>id===focusTarget ? 0 : counts.has(key(from,id)) ? 1 : 2;
      all.sort((a,b)=>rank(a)-rank(b) || name(a).localeCompare(name(b)));
      return all.map(id=>{
        const count = counts.get(key(from,id)) || 0;
        const detail = missing(id) ? t("范围外","Out of scope") :
          count ? t(`${count} 条导入`,count===1?"1 import":`${count} imports`) : "";
        return `<label class="mr-target${id===focusTarget?" mr-pick":""}">
          <input type="checkbox" data-rule-target="${esc(id)}"${check(checked.has(id),"checked")}${check(!enabled(),"disabled")}>
          ${text(name(id))}<small>${detail}</small></label>`;
      }).join("") || `<p class="mr-note">${t("至少需要两个模块才能设置依赖。","Rules need at least two modules.")}</p>`;
    }

    function editor() {
      const selected = mine(), configured = sources();
      const options = [...new Set([...configured,...modules])].map(id=>
        `<option value="${esc(id)}"${check(id===from,"selected")}>${esc(name(id))}${configured.has(id)?" · ✓":""}${missing(id)?t("（范围外）"," (out of scope)"):""}</option>`).join("");
      const allowed = mode==="allow";
      const help = allowed ? t("仅允许导入勾选的模块。未勾选任何模块时不设限制。","Only checked destinations are allowed. With none selected, this source is unrestricted.")
        : t("禁止导入勾选的模块。反向导入不受影响。","Block imports to checked destinations. The reverse direction is unaffected.");
      const current = model.edges.some(e=>e.from===from && counts.has(key(from,e.to)));
      return `<section class="pm-panel mr-editor">
        <div class="mr-line"><label>${t("从模块","From module")}
        <select data-rule-source ${saving?"disabled":""}>${options}</select></label>
        ${button("clear",t("清除此模块","Clear source"),{disabled:!enabled() || !selected.length})}</div>
        <div class="mr-line mr-mode">
          ${button("deny",t("禁止导入","Deny"),{pressed:!allowed,disabled:!enabled()})}
          ${button("allow",t("仅允许导入","Allow only"),{pressed:allowed,disabled:!enabled()})}
        </div>
        <p class="mr-note">${help}</p>
        ${current && !live.partial ? button("baseline",icon("git-branch",13)+t("仅允许当前已有依赖","Allow current imports only"),{disabled:!enabled()}) : ""}
        <label class="mr-filter">${icon("search",13)}<input type="search" data-rule-filter
          value="${esc(query)}" placeholder="${t("筛选目标模块","Filter destination modules")}" aria-label="${t("筛选目标模块","Filter destination modules")}">
          <small>${t("已选","Selected")} ${selected.length}</small></label>
        <div class="mr-list mr-targets">${targets()}</div>
        <p class="mr-note" data-rule-empty hidden>${t("无匹配模块","No matching modules")}</p>
      </section>`;
    }
    function findings(rows,git,css="") {
      // One wire may represent hundreds of file pairs. Offer one jump per
      // direction, keeping the concrete imports accessible under that heading.
      const groups = new Map();
      for (const row of rows) {
        const id = key(row.source,row.target);
        if (!groups.has(id)) groups.set(id,[]);
        groups.get(id).push(row);
      }
      function file(p) {
        if (git && !git.has(p)) return text(p);
        return `<button type="button" class="pm-end" data-${git?"archfile":"file"}="${esc(p).replace(/\r/g,"&#13;")}">${text(p)}</button>`;
      }
      const arrow = icon("arrow-right",12) || "→";
      return [...groups].map(([id,pairs])=>{
        const {source,target,kind} = pairs[0];
        const reason = kind==="deny" ? t("禁止导入","Denied") : t("未列入允许范围","Outside allow list");
        const show = !git && css!=="mr-fixed" ? button("locate",t("定位连线","Locate link"),{id}) : "";
        return `<div class="mr-finding ${css}"><div class="mr-line">
          <strong>${text(name(source))} → ${text(name(target))}</strong>
          <small>${reason} · ${pairs.length}</small>${show}</div>
          ${pairs.map(p=>`<div class="mr-pair">${file(p.from)}${arrow}${file(p.to)}</div>`).join("")}</div>`;
      }).join("");
    }

    function filterFiles() {
      const output = slot.querySelector("[data-rule-results]");
      if (!output || !matching) return;
      const {html,total} = matching();
      output.innerHTML = html;
      if (output.parentElement) output.parentElement.scrollTop = 0;
      slot.querySelector("[data-rule-hits]").textContent = String(total);
    }

    function preview() {
      const pending = dirty(), trial = pending ? engine.inspect(model,draft) : live;
      const violations = trial.violations;
      const before = new Set(live.violations.map(rowKey));
      const after = new Set(violations.map(rowKey));
      const added = violations.filter(v=>!before.has(rowKey(v)));
      const kept = violations.filter(v=>before.has(rowKey(v)));
      const removed = live.violations.filter(v=>!after.has(rowKey(v)));
      const groups = new Map();
      for (const r of draft) {
        if (!groups.has(r.from)) groups.set(r.from,[]);
        groups.get(r.from).push(r);
      }
      const rows = [...groups].map(([source,rules])=>{
        const kind = rules[0].kind==="deny" ? t("禁止","Deny") : t("仅允许","Allow only");
        const nameWithFlag = id=>text(name(id))+(missing(id) ? ` <small>${t("范围外","Out of scope")}</small>` : "");
        return `<button class="pm-row mr-group" type="button" data-rule="source" data-id="${esc(source)}" aria-current="${source===from}">
          <span>${nameWithFlag(source)} <small>${kind} →</small> ${rules.map(r=>nameWithFlag(r.to)).join(" · ")}</span>
          ${icon("chevron-right",12)}</button>`;
      }).join("");
      const empty = draft.length ? t("当前范围未找到违规导入。","No violating imports found in this scope.") :
        t("选择起点和目标即可试算。只有保存后，规则才会用于架构图和提案预检。",
          "Select a source and destinations to preview. Save to use these rules in the graph and proposal checks.");
      const title = pending ? t("草稿试算","Draft preview") : t("已保存项目","Saved project");
      const summary = t(`${violations.length} 条违规导入`,violations.length===1?"1 violating import":`${violations.length} violating imports`);
      const deltas = pending && !trial.partial ? t(`新增 ${added.length} · 解除 ${removed.length}`,
        `${added.length} new · ${removed.length} resolved`) : "";
      const search = violations.length>1 || fileQuery;
      matching = ()=>{
        const terms = fileQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const matches = rows=>terms.length ? rows.filter(p=>{
          const paths = (p.from+" "+p.to).toLowerCase();
          return terms.every(term=>paths.includes(term));
        }) : rows;
        const fresh = matches(added), existing = matches(kept);
        const total = fresh.length + existing.length;
        const html = total ? findings(fresh,null,"mr-added")+findings(existing) :
          terms.length ? '<p class="mr-note">'+t("无匹配文件","No matching files")+'</p>' : "";
        return {html,total};
      };
      const {html,total} = matching();
      const hint = t("筛选违规文件路径","Filter violating file paths");
      return `<section class="pm-panel mr-preview">
        <h3>${title} <span>${draft.length} / 128 ${t("条规则","rules")}</span></h3>
        ${rows ? '<div class="mr-list mr-groups">'+rows+'</div>' : ""}
        <div class="mr-line mr-summary${violations.length?" mr-issue":""}">
          ${icon(violations.length?"shield-alert":"shield",16)}
          <b>${trial.partial ? t("扫描不完整","Incomplete scan") : summary}</b><small>${deltas}</small>
        </div>
        ${trial.partial ? warn(t("只列出已识别的关系，无法判断全部导入。","Only known imports are shown. Some links may be missing.")) : ""}
        ${search ? `<label class="mr-filter mr-file-filter">${icon("search",13)}
          <input type="search" data-rule-files value="${esc(fileQuery)}" placeholder="${hint}" aria-label="${hint}">
          <small role="status"><span data-rule-hits>${total}</span> / ${violations.length}</small></label>` : ""}
        <div class="mr-list mr-files">
          <div data-rule-results>${html}</div>
          ${!trial.partial && !violations.length ? '<p class="mr-note">'+empty+'</p>' : ""}
          ${removed.length && !trial.partial ? `<details><summary>${t("本次调整可解除","Resolved by this change")} · ${removed.length}</summary>
             ${findings(removed,null,"mr-fixed")}</details>` : ""}
        </div>
      </section>`;
    }

    function content() {
      if (!saved || !available && !conflict) return warn(t("未能读取本机规则。请刷新项目后重试。","Cannot read local rules. Refresh the project to retry."));
      const note = t("仅检查跨模块的静态导入。规则按项目保存在本机，两个扫描范围共用。违规会提醒，不影响审批。",
        "Cross-module static imports only. Both scopes share this project’s local rules. Warnings leave approval unchanged.");
      const undolabel = !dirty() && undo.length ? t("恢复上次保存前的规则","Restore previous rules") : t("撤销","Undo");
      return `<div class="mr-line mr-heading">
          <strong>${icon("shield",16)}${t("模块依赖规则","Module dependency rules")}</strong>
          <small>${dirty()?t("未保存","Unsaved"):t("已保存","Saved")}</small>
          ${button("exchange",t("导入 / 导出","Import / export"),{pressed:exchange!==null,disabled:saving})}
          ${button("undo",undolabel,{disabled:!enabled() || !undo.length})}
          ${button("discard",t("放弃草稿","Discard draft"),{disabled:saving || !dirty() && !conflict})}
          ${button("save",saving?t("保存中…","Saving…"):t("保存规则","Save rules"),{disabled:!enabled() || !dirty(),style:"mr-primary"})}
        </div>
        <p class="mr-note">${note}</p>
        ${conflict ? warn(t("规则已改变或暂时不可读，已暂停保存。可先导出草稿，再放弃草稿并刷新。",
          "Rules changed or cannot be read. Saving is paused. Export your draft, discard it and refresh.")) : ""}
        <div role="status" class="mr-status">${esc(message)}</div>
        ${exchange!==null ? `<section class="pm-panel mr-transfer">
          <p class="mr-note">${t("下方是打开面板时的规则草稿。复制到其他项目，或粘贴 JSON 数组替换草稿。试算后再保存。",
            "Snapshot of your draft. Copy it to another project or paste a JSON array to replace the draft. Preview before saving.")}</p>
          <textarea spellcheck="false" aria-label="${t("规则 JSON","Rules JSON")}" data-rule-json>${esc(exchange)}</textarea>
          <div class="mr-line">${button("select",t("全选 JSON","Select JSON"))}
          ${button("import",t("替换草稿并试算","Replace draft and preview"),{disabled:!enabled()})}</div>
          </section>` : ""}
        <div class="mr-grid">${editor()}${preview()}</div>`;
    }

    function filter() {
      const term = query.trim().toLowerCase();
      let found = false;
      for (const row of slot.querySelectorAll(".mr-target")) {
        row.hidden = !row.textContent.toLowerCase().includes(term);
        if (!row.hidden) found = true;
      }
      const empty = slot.querySelector("[data-rule-empty]");
      if (empty) empty.hidden = !term || found;
    }
    function paint(focus,id) {
      if (!slot?.isConnected || !valid()) return;
      const scroll = slot.querySelector(".mr-targets")?.scrollTop || 0;
      slot.innerHTML = content();
      filter();
      const list = slot.querySelector(".mr-targets");
      if (list && focus && focus!=="source") list.scrollTop = scroll;
      if (focus) {
        const target = focus==="toggle" ? [...slot.querySelectorAll("[data-rule-target]")].find(e=>e.dataset.ruleTarget===id)
          : slot.querySelector(focus==="source" ? "[data-rule-source]" : '[data-rule="'+focus+'"]');
        target?.focus({preventScroll:true});
      }
    }

    function mount(el) {
      slot = el;
      if (!slot) return;
      paint();
      const active = ()=>valid() && slot===el && el.isConnected;
      el.onclick = e=>{
        const b = e.target.closest("[data-rule]");
        if (!b || b.disabled || !active()) return;
        const {rule:op,id} = b.dataset;
        if (op==="locate") return;
        if (op==="save") return save();
        if (op==="select") return el.querySelector("[data-rule-json]")?.select();
        action(op,id);
        if (op!=="exchange" && op!=="source") fileQuery = "";
        edited?.();
        paint(op,id);
      };
      el.onchange = e=>{
        if (!active()) return;
        const id = e.target.dataset.ruleTarget;
        if (id!=null) { action("toggle",id); fileQuery = ""; edited?.(); paint("toggle",id); }
        else if (e.target.dataset.ruleSource!=null) { choose(e.target.value); paint("source"); }
      };
      el.oninput = e=>{
        if (!active()) return;
        if (e.target.dataset.ruleFilter!=null) { query = e.target.value; filter(); }
        if (e.target.dataset.ruleFiles!=null) { fileQuery = e.target.value; filterFiles(); }
        if (e.target.dataset.ruleJson!=null) exchange = e.target.value;
      };
    }

    function compare(report) {
      if (!report) return "";
      if (!available) return warn(t("当前项目规则读取失败。","Current project rules unavailable."));
      if (!saved?.rules.length) return "";
      const changes = engine.compare(report,saved.rules);
      if (changes.partial) return warn(t("导入数据不完整，无法对比规则违规。","Incomplete imports. Rule comparison paused."));
      const {added,removed,unchanged} = changes;
      const git = new Set(report.files.map(f=>f.path));
      const title = t("按当前已保存规则检查","Using current saved rules");
      const summary = t(`新增违规 ${added.length} · 已解除 ${removed.length} · 原有 ${unchanged.length}`,
        `${added.length} new · ${removed.length} resolved · ${unchanged.length} existing`);
      const group = (caption,rows,cls="")=>rows.length ? `<h4>${caption} · ${rows.length}</h4>${findings(rows,git,cls)}` : "";
      if (!added.length && !removed.length && !unchanged.length) return `<div class="mr-note">${title} · ${summary}</div>`;
      return `<details class="pm-panel mr-compare"${check(added.length,"open")}>
        <summary class="${added.length?"mr-issue":""}">${title} · ${summary}</summary>
        <div class="mr-list mr-files">${group(t("新增违规","New violations"),added,"mr-added")}
        ${group(t("已解除","Resolved"),removed,"mr-fixed")}${group(t("原有违规","Existing"),unchanged)}</div>
        </details>`;
    }

    return {path,sync,choose,mount,compare,
      get pending(){ return dirty(); },
      get count(){ return available ? saved?.rules.length : undefined; },
      get links(){ return links; },
      get violations(){ return available ? live?.violations.length : undefined; },
      get partial(){ return live?.partial; }
    };
  }
  return {create};
})();
