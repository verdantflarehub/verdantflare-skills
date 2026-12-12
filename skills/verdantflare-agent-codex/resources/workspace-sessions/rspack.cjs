// Parse source only. Never execute a candidate extension bundle.
const fs = require("node:fs");
const {parse} = require("internal/deps/acorn/acorn/dist/acorn");
const walk = require("internal/deps/acorn/acorn-walk/dist/walk");
const options = {ecmaVersion:"latest", sourceType:"module"};
function unique(nodes, label) {
  if (nodes.length !== 1) throw Error(label);
  return nodes[0];
}
function find(tree, type, predicate) {
  const nodes = [];
  walk.simple(tree, {[type](node) { if (predicate(node)) nodes.push(node); }});
  return nodes;
}
function render(source) {
  const tree = parse(source, options);
  const header = unique(find(tree, "Property", p => p.method &&
    source.slice(p.start,p.end).includes("clientThreadIdsByConversationId") &&
    source.slice(p.start,p.end).includes("codex.recentTasksMenu.searchEmpty")), "Header");
  const factory = header.value, loader = factory.params[2].name;
  const query = unique(find(factory,"VariableDeclarator", v =>
    v.init?.callee?.name === loader && v.init.arguments[0]?.value === "u0fC"),"query").id.name;
  const calls = find(factory,"CallExpression", c => {
    const f = c.callee.expressions?.at(-1);
    return f?.object?.name === query && f.property.name === "H" && !c.arguments.length;
  });
  if (calls.length !== 2) throw Error("query consumers");
  const memo = unique(find(factory,"CallExpression", c =>
    c.callee.expressions?.at(-1)?.property?.name === "useMemo" &&
    c.arguments[1]?.type === "ArrayExpression" &&
    source.slice(c.start,c.end).includes("clientThreadIdsByConversationId")), "merge memo");
  const merge = unique(find(memo,"CallExpression", c =>
    c.arguments[0]?.properties?.some(p => p.key?.name === "clientThreadIdsByConversationId")), "merge");
  const hook = unique(find(factory,"FunctionDeclaration", f =>
    f.start < memo.start && f.end > memo.end), "hook");
  const search = unique(find(factory,"FunctionDeclaration", f =>
    source.slice(f.start,f.end).includes("autoFocusSearch:") &&
    source.slice(f.start,f.end).includes("useDeferredValue")), "search");
  const menu = unique(find(search,"ArrayExpression", a =>
    a.elements.length===3 && a.elements.every(e=>e?.type==="Identifier") &&
    source.slice(a.start-9,a.start)==="children:"), "menu");
  const edits = calls.map(c=>[c.start,c.end,"vfRows()"]);
  const bootstrap = `
    const vfReact=${loader}("AApV"),vfAtoms=${loader}("fo2r"),vfScope=()=>vfAtoms.gh(${loader}("OWtl").u);
    const vfRootQuery=()=>${loader}("ndjw").FM;
    const vfHooks=vfCreateHooks({
      React:vfReact, useScope:vfScope, rawQuery:()=>${query}.H(),
      useRoots:()=>vfAtoms._U(vfRootQuery(),{hostId:"local"}).data?.roots,
      managerFor:scope=>${loader}("Dgwo").V(scope,"local"),
      canonicalize:async (paths,scope)=>{
        const result={};
        for(let i=0;i<paths.length;i+=100){
          const page=await scope.query.getOrFetch(vfRootQuery(),{hostId:"local",canonicalizeRoots:paths.slice(i,i+100)});
          Object.assign(result,page.canonicalPathByRoot??{});
        }
        return result;
      }
    });
    const vfRows=vfHooks.useRows;
  `;
  const insert=(pos,text)=>edits.push([pos,pos,text]);
  insert(factory.body.start+1,bootstrap);
  insert(hook.body.start+1,"const vfCtx=vfHooks.useContext();");
  insert(merge.end,".filter(task=>vfAllowsTask(task,vfCtx.roots,vfCtx.canonical))");
  insert(memo.arguments[1].end-1,",vfCtx");
  insert(menu.elements[0].end,",vfReact.createElement(vfHooks.Notice)");
  for(const [from,to,text] of edits.sort((a,b)=>b[0]-a[0]))source=source.slice(0,from)+text+source.slice(to);
  source='import {createHooks as vfCreateHooks,allowsTask as vfAllowsTask} from "../verdantflare-workspace-sessions.mjs";\n'+source;
  parse(source,options);
  return source;
}
if(require.main===module)process.stdout.write(render(fs.readFileSync(0,"utf8")));
module.exports=render;
