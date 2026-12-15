/* Opt-in sampling along the selected Git topological range. Never move A or B. */
window.VibeTrendSeries = (function () {
  const endpoint = "/api/workspace/project-map/git";
  const oid = id => typeof id === "string" && /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(id);

  function matches(data,path,a,b) {
    return data?.status === "ok" && data.ok !== false && data.workspace_path === path &&
      data.history?.before === a && data.history?.after === b && data.head === b &&
      typeof data.binding === "string" && data.binding.length && Array.isArray(data.files) &&
      data.architecture?.status === "ok" && !data.skipped && !data.truncated &&
      (!data.impact_status || data.impact_status === "ok");
  }

  function create({report,commits,scope,read,valid}) {
    const {before,after} = report?.history || {}, path = report?.workspace_path;
    if (!path || !["workspace","repo"].includes(scope) || !Array.isArray(commits) ||
        !oid(before) || !oid(after) || before===after || !matches(report,path,before,after)) return null;
    const start = commits.findIndex(c=>c.id===before), end = commits.findIndex(c=>c.id===after);
    if (start<0 || end<0) return null;
    const span = Math.abs(end-start), steps = Math.min(span,9), direction = Math.sign(end-start);
    const samples = Array.from({length:steps+1},(_,i)=>{
      const index = Math.round(span*i/steps);
      const {id,date,subject} = commits[start+index*direction];
      return {id,date,subject,index,position:index/span};
    });
    if (samples.some(s=>!oid(s.id)) || new Set(samples.map(s=>s.id)).size!==samples.length) return null;
    const {measure} = window.VibeMapHealthTrend;
    const values = new Map([[before,measure(report.architecture.before)],[after,measure(report.architecture.after)]]);
    if (!values.get(before) || !values.get(after)) return null;
    let pending = null, loaded = steps===1;

    function points(threshold=4) {
      return samples.map(sample=>{
        const value = values.get(sample.id);
        if (!value) return {...sample,counts:null};
        const {cycles,moduleCycles,imports,degrees} = value;
        const coupling = degrees.filter(n=>n>=threshold).length;
        return {...sample,counts:{cycles,moduleCycles,imports,coupling}};
      });
    }

    // Pack two unknown points into one existing architecture request. Pair an
    // odd last sample with B, but never replace B from a secondary request.
    async function fill() {
      const missing = samples.filter(s=>!values.get(s.id));
      const batch = new Map();
      for (let i=0; i<missing.length; i+=2) {
        if (!valid()) return false;
        const a = missing[i].id, b = missing[i+1]?.id || after;
        let data;
        try {
          data = await read(endpoint+"?scope="+scope+"&architecture=1&before="+a+"&after="+b);
        } catch (_) {
          // Leave gaps for unavailable snapshots. They can be retried separately.
          continue;
        }
        if (!valid()) return false;
        if (!matches(data,path,a,b)) continue;
        batch.set(a,measure(data.architecture.before));
        if (b!==after) batch.set(b,measure(data.architecture.after));
      }
      if (!valid()) return false;
      for (const [id,value] of batch) values.set(id,value);
      loaded = true;
      return true;
    }
    function load() {
      if (!pending) pending = fill().finally(()=>{ pending = null; });
      return pending;
    }
    return {total:span+1,points,load,get loading(){return !!pending;},get loaded(){return loaded;}};
  }
  return {create};
})();
