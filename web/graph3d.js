'use strict';

const homeCamera = () => ({yaw:0, pitch:0, zoom:1, x:0, y:0});
const orbitState = {global:false, book:'', filter:'all', user:'default', cameras:[homeCamera(),homeCamera()]};
const masteryUrl = () => 'mastery?' + params({user_id:orbitState.user});
const graphSnapshot = () => Promise.all([allPoints(),api('graph'),api('dependencies'),api(masteryUrl())]);

function dependencyView(points, graph, edges, mastery, edgeRow) {
  const state = orbitState;
  const index = new Map(points.map(p => [p.id,p]));
  if (!index.has(focusId)) focusId = graph.nodes.slice().sort((a,b) => b.criticality-a.criticality)[0]?.id;
  if (!index.has(focusId)) focusId = points[0].id;
  const focus = picker(points,focusId);
  const local = button('当前视图', () => switchView(false));
  const global = button('全局视图', () => switchView(true));
  const book = el('select');
  book.add(new Option('全部书籍',''));
  for (const b of new Set(points.map(p => p.book).filter(Boolean))) book.add(new Option(b,b));
  if (index.get(focusId).book !== state.book) state.book = '';
  book.value = state.book;
  const scope = label('书籍范围',book);
  const filter = el('select');
  for (const [key,name] of Object.entries({all:'全部依赖',in:'仅前置',out:'仅后续',missing:'未满足'})) filter.add(new Option(name,key));
  for (const level of [...new Set(edges.map(e=>e.strength))].sort()) filter.add(new Option(`强度 ${level}`,String(level)));
  if (![...filter.options].some(o=>o.value===state.filter)) state.filter='all';
  filter.value = state.filter;
  const user = field(state.user,{required:true});
  const info = el('div','stack orbit-info'), status = hint(''), count = hint(''), related = stack();
  const list = fold('全部依赖',...edges.map(edgeRow));
  const canvas = el('canvas');
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label','三维依赖图，方向键旋转，Shift 加方向键平移，加减键缩放，Home 重置');
  const host = el('dependency-orbit','orbit',canvas);
  const scene = orbitScene(canvas,select);
  const modes = el('div','orbit-modes',local,global);
  const tools = el('div','row orbit-tools',label('中心知识点',focus),scope,label('依赖筛选',filter),label('学习者',user));
  const legend = el('div','row orbit-legend',...['已点亮','未点亮','前置','后续'].map(t => el('span','',t)),count);
  const reset = () => {state.cameras[+state.global] = homeCamera(); scene.request();};
  const root = panel(row(heading('依赖图'),modes,button('重置视角',reset,'end')),tools,legend,host,
    hint('拖动旋转 · 滚轮缩放 · 右键或 Shift 拖动平移 · 双指缩放和平移 · 点击节点查看详情'),status,info,related);
  const incoming = new Map(points.map(p => [p.id,[]]));
  for (const e of edges) incoming.get(e.to_kp)?.push(e);
  const cycles = new Set([...graph.validation.cycles.flat(),...graph.validation.self_loops.map(e => e.from)]);
  // 接口只返回前 20 个环；异常图按能否沿前置边回到自身补全标记。
  if (!graph.validation.valid) for (const id of index.keys()) {
    const seen = new Set(), pending = [id];
    while (pending.length && !cycles.has(id)) {
      const next = pending.pop();
      if (seen.has(next)) continue;
      seen.add(next);
      for (const e of incoming.get(next) || []) {
        if (e.from_kp === id) cycles.add(id);
        else pending.push(e.from_kp);
      }
    }
  }
  const known = id => mastery[id]?.status === 'mastered';
  const missing = e => !index.has(e.from_kp) || !known(e.from_kp) || cycles.has(e.from_kp);
  function switchView(value) {
    state.global = value;
    if (state.book !== index.get(focusId).book) book.value = state.book = '';
    draw();
  }
  function select(id) {
    if (state.global && state.book && index.get(id).book !== state.book) book.value = state.book = '';
    focus.value = focusId = id;
    draw();
  }
  focus.onchange = () => select(focus.value);
  book.onchange = () => {
    state.book = book.value;
    select(!state.book || index.get(focusId).book === state.book ? focusId : points.find(p => p.book === state.book).id);
  };
  filter.onchange = () => { state.filter = filter.value; draw(); };
  let version = 0;
  user.onchange = async () => {
    const name = user.value.trim() || 'default';
    const token = ++version;
    try {
      const next = await api('mastery?' + params({user_id:name}));
      if (token !== version || !host.isConnected) return;
      state.user = user.value = name;
      mastery = next;
      draw();
    } catch (err) { user.value = state.user; notify(err.message); }
  };
  async function toggle(id) {
    const data = {user_id:state.user,kp_id:id};
    const token = ++version;
    if (known(id)) await api('mastery?' + params(data),'DELETE');
    else await api('mastery','POST',data);
    const next = await api('mastery?' + params({user_id:data.user_id}));
    if (token !== version || !host.isConnected) return;
    mastery = next;
    draw();
  }
  function draw() {
    scope.hidden = !state.global;
    local.setAttribute('aria-pressed',String(!state.global));
    global.setAttribute('aria-pressed',String(state.global));
    const p = index.get(focusId), before = incoming.get(focusId), after = edges.filter(e => e.from_kp === focusId);
    const absent = before.filter(missing);
    const ready = id => !cycles.has(id) && !incoming.get(id).some(missing);
    const group = state.global ? points.filter(n => !state.book || n.book === state.book) : points;
    const allowed = new Set(group.map(n => n.id));
    const links = (state.global ? edges : [...before,...after]).filter(e => {
      if (!allowed.has(e.from_kp) || !allowed.has(e.to_kp)) return false;
      switch (state.filter) {
        case 'in': return e.to_kp === focusId;
        case 'out': return e.from_kp === focusId;
        case 'missing': return missing(e);
        case 'all': return true;
        default: return String(e.strength) === state.filter;
      }
    });
    const visible = new Set([focusId]);
    for (const e of links) { visible.add(e.from_kp); visible.add(e.to_kp); }
    const nodes = state.global && state.filter === 'all' ? group : group.filter(n => visible.has(n.id));
    count.textContent = `${nodes.length} 个节点 · ${links.length} 条依赖 · ${nodes.filter(n => ready(n.id)).length} 已点亮`;
    status.textContent = graph.validation.valid ? '结构校验通过 · 全部直接前置已掌握时点亮，筛选不影响校验。' : `循环依赖：${graph.validation.cycles.map(c => c.join(' → ')).join('；')}`;
    info.replaceChildren(row(el('strong','',p.name),el('b',ready(p.id)?'':'error',ready(p.id)?'已点亮':'未点亮'),hint(`${before.length} 前置 · ${after.length} 后续`),button('知识点详情',() => showPoint(p.id),'end'),button(known(p.id)?'取消掌握':'标记已掌握',() => toggle(p.id))),
      hint([p.book,p.chapter,p.id].filter(Boolean).join(' / ')),
      cycles.has(p.id) ? el('div','error','存在循环依赖，请先修正依赖关系。') : '',
      absent.length ? row('缺失前置：',...absent.map(e => {
        const id = e.from_kp;
        return index.has(id) ? button(`${index.get(id).name} · ${cycles.has(id)?'循环':'未掌握'}`,() => select(id),'chip') : el('span','error',`${id} · 不存在`);
      })) : hint(before.length?'前置条件已满足':'无前置要求'));
    related.replaceChildren(...[...before,...after].map(edgeRow));
    scene.layout(nodes,links,ready);
  }
  draw();
  const signature = JSON.stringify(graph);
  let polling = false;
  host.start = () => {
    scene.start();
    const timer = setInterval(async () => {
      if (polling || document.hidden) return;
      polling = true;
      const token = version;
      try {
        const [g,m] = await Promise.all([api('graph'),api(masteryUrl())]);
        if (!host.isConnected || version !== token) return;
        if (JSON.stringify(g) !== signature) return route();
        if (JSON.stringify(m) !== JSON.stringify(mastery) || status.dataset.stale) {
          delete status.dataset.stale;
          mastery = m;
          draw();
        }
      } catch {
        status.dataset.stale = '1';
        status.textContent = '同步失败，正在显示上次结果，将自动重试。';
      } finally { polling = false; }
    },3000);
    host.stop = () => { clearInterval(timer); scene.stop(); };
  };
  return {panel:root,list};
}

function orbitScene(canvas, select) {
  const ctx = canvas.getContext('2d');
  const camera = () => orbitState.cameras[+orbitState.global];
  const clamp = (n,min,max) => Math.min(max,Math.max(min,n));
  const states = orbitState.lights ??= new Map();
  let labelHits = [];
  let nodes = [], lines = [], frame = 0, w = 0, h = 0, hovered;
  function request() {
    if (!frame && canvas.isConnected) frame = requestAnimationFrame(paint);
  }
  const resize = new ResizeObserver(() => {
    const dpr = Math.min(devicePixelRatio,2);
    w = canvas.clientWidth;
    h = canvas.clientHeight;
    canvas.width = Math.round(w*dpr);
    canvas.height = Math.round(h*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    request();
  });
  function layout(points,edges,ready) {
    const upstream = new Set(edges.filter(e => e.to_kp === focusId).map(e => e.from_kp));
    const downstream = new Set(edges.filter(e => e.from_kp === focusId).map(e => e.to_kp));
    let left = 0, right = 0;
    const now = performance.now();
    nodes = points.map((p,i) => {
      const selected = p.id === focusId, before = upstream.has(p.id);
      let x=0,y=0,z=0;
      if (orbitState.global) {
        // 黄金角平铺初始投影，按半径分配景深，避免正面观察时前后节点重叠。
        const radius = Math.sqrt(i/points.length), angle = i*2.399963;
        z = .62-1.24*radius*radius;
        x = radius*Math.cos(angle)*(1-z/4);
        y = radius*Math.sin(angle)*(1-z/4);
      } else if (!selected) {
        const n = before ? upstream.size : downstream.size;
        const t = ((before ? left++ : right++) + .5)/n - .5;
        x = before ? -.68 : .68;
        y = t*1.62;
        z = .34*Math.sin(t*5+(before ? -.6 : .6));
      }
      const lit = Number(ready(p.id));
      const old = states.get(p.id);
      if (!old || old.lit !== lit) states.set(p.id,{lit,from:old?.lit ?? lit,start:now});
      return {id:p.id,name:p.name,x,y,z,selected,near:before || downstream.has(p.id),light:states.get(p.id)};
    });
    const map = new Map(nodes.map(n => [n.id,n]));
    lines = edges.map(e => ({a:map.get(e.from_kp),b:map.get(e.to_kp)}));
    lines.sort((u,v) => Number(u.a.selected || u.b.selected)-Number(v.a.selected || v.b.selected));
    hovered = null;
    request();
  }
  function circle(n,r) {
    ctx.beginPath(); ctx.arc(n.u,n.v,r,0,Math.PI*2);
  }
  function paint(time) {
    frame = 0;
    if (!w || !h) return;
    const c = camera(), cy=Math.cos(c.yaw), sy=Math.sin(c.yaw), cp=Math.cos(c.pitch), sp=Math.sin(c.pitch);
    const side = Math.min(w,h);
    const scale = (side-36)*(orbitState.global ? .35 : .405)*c.zoom;
    const size = clamp(side*.18/Math.sqrt(nodes.length),3,orbitState.global?7:14)*clamp(Math.sqrt(c.zoom),.75,1.7);
    ctx.clearRect(0,0,w,h);
    for (const n of nodes) {
      const x=n.x*cy+n.z*sy, z=n.z*cy-n.x*sy;
      n.depth=n.y*sp+z*cp;
      const perspective=4/(4-n.depth);
      n.u=w*(.5+c.x)+scale*x*perspective;
      n.v=h*(.5+c.y)+scale*(n.y*cp-z*sp)*perspective;
      n.r=size*perspective+(n.selected?3:0);
    }
    nodes.sort((a,b) => a.depth-b.depth);
    for (const {a,b} of lines) {
      const active = a.selected || b.selected;
      const dx=b.u-a.u, dy=b.v-a.v, len=Math.hypot(dx,dy);
      if (len <= a.r+b.r) continue;
      const x=dx/len,y=dy/len, endX=b.u-x*(b.r+1),endY=b.v-y*(b.r+1);
      ctx.strokeStyle=ctx.fillStyle=active?(a.selected?'#c76516':'#246ace'):'#77989462';
      ctx.lineWidth=active?2:1;
      ctx.beginPath();ctx.moveTo(a.u+x*a.r,a.v+y*a.r);ctx.lineTo(endX,endY);ctx.stroke();
      if (active || c.zoom>2) {
        ctx.beginPath();ctx.moveTo(endX,endY);ctx.lineTo(endX-8*x+4*y,endY-8*y-4*x);ctx.lineTo(endX-8*x-4*y,endY-8*y+4*x);ctx.fill();
      }
    }
    const labels=[];
    for (const n of nodes) {
      if (n.u < -n.r || n.u>w+n.r || n.v < -n.r || n.v>h+n.r) continue;
      const l=n.light, progress=clamp((time-l.start)/320,0,1);
      const t=l.from+(l.lit-l.from)*progress;
      if (progress<1 && l.from!==l.lit) request();
      if (n.selected || n===hovered) {
        circle(n,n.r+5);ctx.strokeStyle='#104c48';ctx.lineWidth=2;ctx.stroke();
      }
      circle(n,n.r);
      ctx.fillStyle=`rgb(${213-200*t},${224-96*t},${227-118*t})`;ctx.fill();
      ctx.lineWidth=1.4;ctx.strokeStyle=t>.5?'#086555':'#617980';
      if (t<.5) ctx.setLineDash([3,2]);
      ctx.stroke();ctx.setLineDash([]);
      circle({u:n.u-n.r*.28,v:n.v-n.r*.32},n.r*.29);ctx.fillStyle='#ffffff78';ctx.fill();
      if (n.selected || n===hovered || n.near || nodes.length<25 || c.zoom>2) labels.push(n);
    }
    const priority = n => n===hovered?3:n.selected?2:n.near?1:0;
    labels.sort((a,b) => priority(b)-priority(a));
    const used=labelHits=[];
    ctx.textBaseline='middle';ctx.textAlign='center';ctx.font='600 13px system-ui';
    for (const n of labels) {
      const width=Math.min(w-8,ctx.measureText(n.name).width+16,190);
      const x=clamp(n.u-width/2,4,w-width-4);
      const y=[n.v+n.r+8,n.v-n.r-33].find(y => y>=1 && y+25<h && !used.some(b=>x<b.x+b.width && x+width>b.x && Math.abs(y-b.y)<26) && !nodes.some(b=>b!==n && b.u>x-b.r && b.u<x+width+b.r && b.v>y-b.r && b.v<y+25+b.r));
      if (y===undefined && priority(n)<2) continue;
      const top=y ?? clamp(n.v+n.r+8,2,h-27);
      used.push({x,y:top,width,node:n});
      ctx.fillStyle=n.selected?'#104c48':'#ffffffed';ctx.beginPath();ctx.roundRect(x,top,width,25,7);ctx.fill();
      ctx.fillStyle=n.selected?'white':'#193635';ctx.fillText(n.name,x+width/2,top+12.5,width-10);
    }
  }
  const pointers = new Map();
  let moved=false, origin;
  function hit(e) {
    const rect=canvas.getBoundingClientRect();
    let pick, distance=Infinity;
    for (const n of nodes) {
      const d=Math.hypot(n.u-e.clientX+rect.left,n.v-e.clientY+rect.top);
      if (d<=Math.max(n.r+4,12) && d<=distance) { pick=n; distance=d; }
    }
    const x=e.clientX-rect.left,y=e.clientY-rect.top;
    return pick || labelHits.find(b=>x>=b.x && x<=b.x+b.width && y>=b.y && y<=b.y+25)?.node;
  }
  function zoom(factor) { const c=camera(); c.zoom=clamp(c.zoom*factor,.25,10); request(); }
  function move(dx,dy,pan) {
    const c=camera();
    if (pan) { c.x+=dx/w; c.y+=dy/h; }
    else { c.yaw+=dx*.009; c.pitch-=dy*.009; }
    request();
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onwheel=e=>{ e.preventDefault(); zoom(Math.exp(-e.deltaY*(e.deltaMode?.04:.0015))); };
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,e);
    origin=e;
    moved=pointers.size>1 || e.button!==0;
  };
  canvas.onpointermove=e=>{
    const old=pointers.get(e.pointerId);
    if (!old) {
      const n=hit(e);
      if (hovered!==n) { hovered=n; canvas.style.cursor=n?'pointer':'grab'; request(); }
      return;
    }
    if (!moved && Math.hypot(e.clientX-origin.clientX,e.clientY-origin.clientY)<4) return;
    moved=true;
    pointers.set(e.pointerId,e);
    const other=[...pointers.values()].find(p=>p.pointerId!==e.pointerId);
    const dx=e.clientX-old.clientX,dy=e.clientY-old.clientY;
    if (other) {
      const distance=p=>Math.max(1,Math.hypot(p.clientX-other.clientX,p.clientY-other.clientY));
      zoom(distance(e)/distance(old)); move(dx/2,dy/2,true);
    } else move(dx,dy,e.shiftKey || (e.buttons&6));
  };
  canvas.onpointerup=e=>{
    if (pointers.delete(e.pointerId) && !moved) {
      const n=hit(e);
      if (n) select(n.id);
    }
  };
  canvas.onlostpointercapture=canvas.onpointercancel=e=>pointers.delete(e.pointerId);
  canvas.onpointerleave=()=>{ hovered=null; request(); };
  canvas.onkeydown=e=>{
    const delta={ArrowLeft:[-15,0],ArrowRight:[15,0],ArrowUp:[0,-15],ArrowDown:[0,15]}[e.key];
    if (delta) move(...delta,e.shiftKey);
    else if (e.key==='Home') { orbitState.cameras[+orbitState.global]=homeCamera();request(); }
    else if (['+','=','-'].includes(e.key)) zoom(e.key==='-'?.8:1.25);
    else return;
    e.preventDefault();
  };
  return {layout,request,start:()=>resize.observe(canvas),stop:()=>{resize.disconnect();cancelAnimationFrame(frame);}};
}

customElements.define('dependency-orbit',class extends HTMLElement {
  connectedCallback() { this.start(); }
  disconnectedCallback() { this.stop(); }
});
