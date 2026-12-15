/* One directed policy per source module. Evaluate every snapshot using its
   own file membership, before collapsing imports into module links. */
window.VibeMapRules = (function () {
  const url = "/api/workspace/project-map/rules";
  const text = s => typeof s==="string" && s.length>0;
  const relative = s => text(s) && !/^[A-Za-z]:|[\\\u0000-\u001f\u007f-\u009f\ud800-\udfff]/u.test(s) &&
    s.split("/").every(part=>part && part!=="." && part!=="..");
  const moduleId = s => text(s) && s.length<=1024 && relative(s) && /\P{White_Space}/u.test(s) && [...s].length<=512;
  const incomplete = data => !!(data?.truncated || data?.skipped || data?.partial || data?.ok===false ||
    (data?.status!=null && data.status!=="ok") || (data?.impact_status!=null && data.impact_status!=="ok"));
  const order = (a,b) => a<b ? -1 : a>b ? 1 : 0;

  function compile(rules) {
    if (!Array.isArray(rules) || rules.length>128) return null;
    const policies = new Map();
    for (const rule of rules) {
      if (!rule || typeof rule!=="object" || Array.isArray(rule) || Object.keys(rule).length!==3 ||
          !["kind","from","to"].every(k=>Object.prototype.hasOwnProperty.call(rule,k))) return null;
      const {kind,from,to} = rule;
      if ((kind!=="allow" && kind!=="deny") || !moduleId(from) || !moduleId(to) || from===to) return null;
      if (!policies.has(from)) policies.set(from,{kind,targets:new Set()});
      const policy = policies.get(from);
      if (kind!==policy.kind || policy.targets.has(to)) return null;
      policy.targets.add(to);
    }
    return policies;
  }
  const validate = rules => compile(rules)!==null;

  function scan(files,policies) {
    if (!(files instanceof Map) || !policies) return {partial:true,violations:[]};
    const violations = [];
    let partial = false;
    for (const [from,file] of files) {
      const source = file?.module_id;
      if (!relative(from) || !relative(source) || !(file.outgoing instanceof Map)) {
        partial = true;
        continue;
      }
      const policy = policies.get(source);
      for (const [to,kind] of file.outgoing) {
        const target = files.get(to)?.module_id;
        if (!relative(to) || !relative(target) || !text(kind)) {
          partial = true;
          continue;
        }
        if (kind!=="import" || source===target || !policy) continue;
        // Keep the allowed set even if a listed module is absent on this side.
        const listed = policy.targets.has(target);
        if (policy.kind==="deny" ? listed : !listed) {
          violations.push({from,to,source,target,kind:policy.kind});
        }
      }
    }
    violations.sort((a,b)=>order(a.from,b.from) || order(a.to,b.to));
    return {partial,violations};
  }

  function inspect(model,rules) {
    const result = scan(model?.files,compile(rules));
    if (incomplete(model) || incomplete(model?.data) || incomplete(model?.data?.python)) result.partial = true;
    return result;
  }

  function snapshot(side,policies) {
    if (!Array.isArray(side?.files) || !Array.isArray(side.edges) || incomplete(side)) return null;
    const files = new Map();
    for (const f of side.files) {
      if (!f || files.has(f.path)) return null;
      files.set(f.path,{module_id:f.module_id,outgoing:new Map()});
    }
    for (const edge of side.edges) {
      if (!text(edge?.kind) || !files.has(edge.from) || !files.has(edge.to)) return null;
      if (edge.kind==="import") files.get(edge.from).outgoing.set(edge.to,"import");
    }
    const result = scan(files,policies);
    if (result.partial) return null;
    // A file can change its owner while both file paths remain identical.
    return new Map(result.violations.map(v=>[JSON.stringify([v.from,v.to,v.source,v.target]),v]));
  }

  function compare(report,rules) {
    const arch = report?.architecture, policies = compile(rules);
    const result = {partial:true,added:[],removed:[],unchanged:[]};
    if (!policies || arch?.status!=="ok" || incomplete(report) || incomplete(arch)) return result;
    const before = snapshot(arch.before,policies), after = snapshot(arch.after,policies);
    // A partial live map can show evidence, but never infer changes from it.
    if (!before || !after) return result;
    for (const [key,v] of after) (before.has(key) ? result.unchanged : result.added).push(v);
    for (const [key,v] of before) if (!after.has(key)) result.removed.push(v);
    result.partial = false;
    return result;
  }

  const digest = value => typeof value==="string" && /^[a-f0-9]{64}$/.test(value);
  const validRecord = r => r?.ok===true && text(r.workspace_path) && digest(r.project_id) &&
    digest(r.revision) && validate(r.rules);
  const error = status => Object.assign(new Error("Architecture rules request failed"),{status});

  async function request(path,body) {
    const options = {cache:"no-store"};
    if (body) Object.assign(options,{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(body)});
    let response, record;
    try { response = await fetch(url,options); }
    catch (_) { throw error(0); }
    if (!response.ok) throw error(response.status);
    try { record = await response.json(); }
    catch (_) { throw error(502); }
    if (!validRecord(record) || record.workspace_path!==path) throw error(502);
    if (body && (record.project_id!==body.project_id || record.rules.length!==body.rules.length ||
        record.rules.some((r,i)=>r.kind!==body.rules[i].kind || r.from!==body.rules[i].from ||
          r.to!==body.rules[i].to))) throw error(502);
    return record;
  }

  async function load(path) {
    if (!text(path)) throw error(400);
    return request(path);
  }

  async function save(record,rules) {
    if (!validRecord(record) || !validate(rules)) throw error(400);
    return request(record.workspace_path,{project_id:record.project_id,revision:record.revision,
      rules:rules.map(({kind,from,to})=>({kind,from,to}))});
  }

  return {validate,inspect,compare,load,save};
})();
