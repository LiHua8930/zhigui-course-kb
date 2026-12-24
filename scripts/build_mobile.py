"""Build a self-contained, backend-free mobile preview from public seeds only."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
DIST = ROOT / 'dist'
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))


def sample(tmp):
    from app import config

    # Bypass .env/config.yaml and the desktop database entirely.
    config._settings = config.Settings(data_dir=tmp, db_path=tmp / 'sample.db')
    from app import database as db, seed
    from app.knowledge.service import graph_payload, list_dependencies, load_graph

    if db.db_path() != tmp / 'sample.db':
        raise RuntimeError('未能隔离数据库')
    db.init_db()
    public = ROOT / 'data' / 'seed'
    seed.load_knowledge_points(public)
    seed.load_dependencies(public)
    for name in ('physics_b1', 'physics_b2'):
        seed.import_document(public / f'textbook_{name}.md', name=name, version='seed')

    def rows(sql):
        return db.rows_to_dicts(db.query_all(sql))

    docs = rows('SELECT id,name,doc_type,page_count,char_count FROM documents WHERE status="ready"')
    paragraphs = rows('SELECT id,doc_id,page_no,para_no,char_start,char_end,text,kp_ids FROM paragraphs ORDER BY doc_id,order_no')
    points = rows('SELECT id,name,definition,chapter,section,difficulty,book,keywords FROM knowledge_points ORDER BY id')
    graph = load_graph()
    payload = graph_payload()
    if len(docs) != 2 or not paragraphs or not points or not graph.edges or not payload['validation']['valid']:
        raise ValueError('示例数据不完整或存在循环依赖')
    for p in paragraphs:
        p['kp_ids'] = json.loads(p['kp_ids'] or '[]')
    for p in points:
        p['keywords'] = json.loads(p['keywords'] or '[]')
        p['path'] = graph.topo_sort(set(graph.prerequisites(p['id'], max_depth=99)) | {p['id']})
    return dict(docs=docs, paragraphs=paragraphs, points=points, graph=payload, edges=list_dependencies())


API = r'''
const storageKey = 'zhigui.mobile.v1';
function localCourses() {
  try { return JSON.parse(localStorage.getItem(storageKey) || '[]'); }
  catch { throw new Error('无法读取本机课程，请允许浏览器存储'); }
}
function save(courses) {
  try { localStorage.setItem(storageKey, JSON.stringify(courses)); }
  catch { throw new Error('浏览器存储不可用或空间不足，未保存'); }
}
const uid = () => 'local-' + crypto.getRandomValues(new Uint32Array(4)).join('-');
async function importText(file) {
  if (!/\.(txt|md|markdown)$/i.test(file.name)) throw new Error('仅支持 TXT 或 Markdown');
  if (file.size > 512 * 1024) throw new Error('单文件不能超过 512 KB');
  const text = (await file.text()).trim();
  if (!text || /[\0\ufffd]/.test(text)) throw new Error('请导入非空 UTF-8 文本');
  const name = file.name.replace(/\.[^.]+$/, '') || file.name;
  const id = uid(), paragraphs = [];
  for (const match of text.matchAll(/[^\r\n]{1,400}/gu)) {
    if (!match[0].trim()) continue;
    const n = paragraphs.length;
    paragraphs.push({id:id+'-'+n, doc_id:id, text:match[0], kp_ids:[], page_no:1+Math.floor(n/10),
      para_no:1+n%10, char_start:match.index, char_end:match.index+match[0].length});
  }
  const courses = localCourses(), course = courses.find(c => c.id === courseId);
  course.docs = course.docs.filter(d => d.name !== name);
  course.docs.push({id,name,paragraphs,doc_type:'文本',char_count:text.length,page_count:Math.ceil(paragraphs.length/10)});
  save(courses);
  return {status:'ready', paragraphs:paragraphs.length};
}
const byPoint = new Map(seed.points.map(p => [p.id,p]));
function detail(id) {
  return {...byPoint.get(id),
    prerequisites:seed.edges.filter(e => e.to_kp === id).map(e => byPoint.get(e.from_kp)),
    dependents:seed.edges.filter(e => e.from_kp === id).map(e => byPoint.get(e.to_kp)),
    paragraphs:seed.paragraphs.filter(p => p.kp_ids.includes(id)).map(reference)};
}
function reference(p) {
  return {...p, paragraph_id:p.id, doc_name:docs.find(d => d.id === p.doc_id).name};
}
function ask(question) {
  const start = performance.now();
  const query = question.toLowerCase().replace(/什么是|是什么|为什么|如何理解|如何|请问|举例说明|有哪些|怎么|多少|[的吗呢？?。，,\s]/g,'');
  const tokens = new Set(query.match(/[a-z0-9]+/g) || []);
  for (const part of query.match(/[\u3400-\u9fff]+/g) || []) {
    if (part.length === 1 && query.length === 1) tokens.add(part);
    for (let i=1;i<part.length;i++) tokens.add(part.slice(i-1,i+1));
  }
  const topics = points.filter(p => [p.name,...p.keywords].some(w => w && query.includes(w.toLowerCase())));
  const ranked = paragraphs.map(p => {
    const text = p.text.toLowerCase();
    let score = query && text.includes(query) ? 20 : 0;
    for (const t of tokens) if (text.includes(t)) score++;
    for (const k of topics) if (p.kp_ids.includes(k.id)) score += query.includes(k.name) ? 12+k.name.length : 3;
    return {p,score};
  }).filter(r => r.score).sort((a,b) => b.score-a.score);
  const citations = ranked.filter(r => r.score >= ranked[0].score*0.35).slice(0,3)
    .map(({p},i) => ({...reference(p),index:i+1,snippet:p.text.slice(0,100)}));
  const knowledge_points = [...new Set(citations.flatMap(c => c.kp_ids))].map(id => byPoint.get(id)).filter(Boolean);
  const prerequisites = knowledge_points.length ? detail(knowledge_points[0].id).prerequisites.slice(0,4)
    .map(p => ({...p, sources:detail(p.id).paragraphs.slice(0,1)})) : [];
  return {question, citations, knowledge_points, prerequisites, provider:'本地关键词检索 · 原文摘录',
    latency_ms:Math.round(performance.now()-start),
    answer:citations.map(c => `${c.text} [${c.index}]`).join('\n\n') || '没有找到相关依据，请更换关键词或检查课程资料。'};
}
let docs = [], paragraphs = [], points = [];
async function api(path, method='GET', data) {
  if (path === 'courses') {
    let courses = [];
    try { courses = localCourses(); } catch (e) { if (method === 'POST') throw e; notify(e.message); }
    if (method === 'POST') {
      const course = {id:uid(), name:data.name, docs:[]};
      save([...courses,course]);
      return course;
    }
    docs = isSample ? seed.docs : courses.find(c => c.id === courseId)?.docs || [];
    paragraphs = isSample ? seed.paragraphs : docs.flatMap(d => d.paragraphs);
    points = isSample ? seed.points : [];
    return [{id:'physics',name:'高中物理'},...courses];
  }
  if (path === 'qa/ask') return ask(data.question);
  if (!isSample && path === 'documents/upload') {
    const result = await importText(data.get('file'));
    await api('courses');
    return result;
  }
  const [route,query] = path.split('?'), args = new URLSearchParams(query);
  const [key,id,,page] = route.split('/').map(decodeURIComponent);
  if (!isSample && key === 'documents' && method === 'DELETE') {
    const courses = localCourses(), course = courses.find(c => c.id === courseId);
    course.docs = course.docs.filter(d => d.id !== id);
    save(courses);
    await api('courses');
    return;
  }
  if (method !== 'GET') throw new Error('静态版不支持该操作');
  if (key === 'stats') return {counts:{knowledge_points:points.length,pages:docs.reduce((n,d)=>n+d.page_count,0)},llm_provider:'本地检索'};
  if (key === 'paragraphs') return paragraphs.find(p => p.id === id);
  if (key === 'documents') {
    if (!id) return docs;
    const d = docs.find(d => d.id === id);
    if (!d || +page > d.page_count) throw new Error('该页不存在');
    return {doc_name:d.name,page_no:page,paragraphs:paragraphs.filter(p => p.doc_id === id && p.page_no === +page)};
  }
  if (key === 'knowledge-points') return id ? detail(id) : points.slice(0, Number(args.get('limit')) || points.length);
  if (key === 'graph') return seed.graph;
  if (key === 'dependencies') return seed.edges;
  if (key === 'learning-path') return byPoint.get(args.get('kp')).path.map(k => byPoint.get(k));
  throw new Error('此功能仅电脑版提供');
}
'''


def mobile_js(seed):
    js = (WEB / 'app.js').read_text(encoding='utf-8')

    def splice(start, end, value=''):
        nonlocal js
        left = js.index(start)
        js = js[:left] + value + js[js.index(end, left):]

    splice('async function api(', '// 仅追加', 'const seed = ' + seed + ';\n' + API)
    splice("$('#examples').append", '// 学习路径')
    splice("  const user = field(", '// 知识点与段落标注', '''  const output = stack();
  async function generate() {
    target = select.value;
    const path = await api('learning-path?' + params({kp:target}));
    output.replaceChildren(...path.map((p,i) => row(`${i+1}.`,pointButton(p),hint(`${p.chapter} · 难度 ${p.difficulty}`))));
  }
  select.onchange = generate;
  await generate();
  return stack(heading('学习路径'),panel(label('目标知识点',select),output));
}
''')
    splice(", button('新增知识点'", "),\n    row(label('搜索'")
    splice('function editPoint(', 'async function showPoint')
    splice('  const suggestions = stack();', '  modal(p.name,')
    splice(", button('编辑', () => editPoint", "    row('前置知识'", '),\n')
    splice('    row(heading(`关联段落', '// 依赖图', "    heading('关联段落'), ...p.paragraphs.map(source));\n}\n")
    splice('  const from = picker(', '  focus.onchange', '''  function edgeRow(e) {
    return row(`${e.from_name} → ${e.to_name}`, hint(`强度 ${e.strength} ${e.note || ''}`));
  }
''')
    splice("    panel(heading('新增或更新依赖'", "panel(fold('全部依赖'")
    splice('  const [page, points]', '  let selected;', '''  const page = await api(`documents/${enc(docId)}/pages/${pageNo}`);
  const list = stack();
''')
    splice(",\n      button('标注该段'", '    list.append(block)', ');\n')
    splice('  const [docs, pending]', '  const file = field', "  const docs = await api('documents');\n")
    splice("  return stack(heading('资料与标注'", '    ...docs.map', '''  return stack(heading('课程资料'), isSample ? hint('示例资料只读，请新建课程导入自己的文本。') : panel(upload,hint('仅 UTF-8，每份最多 512 KB，按段自动分页。')),
''')
    splice('    }), panel(fold(`待处理', 'const pages =', '    }));\n}\n')
    splice(", ['#eval', evaluation]", 'function route()', ']);\n')
    splice('const courseUrl =', "$('#create').onclick", '''function courseUrl(id) {
  const url = new URL(location.href);
  url.hash = '';
  if (id) url.searchParams.set('course',id);
  else url.searchParams.delete('course');
  return url.href;
}
$('.brand').href = $('#back').href = courseUrl();
''')
    splice("  if (!isSample) $('nav", "  $('nav').hidden", '''  if (!isSample) for (const hash of ['#path','#points','#graph']) {
    pages.delete(hash);
    $(`nav a[href="${hash}"]`).remove();
  }
''')
    return (js.replace('.pdf,.pptx,', '').replace('pdf|pptx|', '').replace('PDF、PPTX、', '')
            .replace('上传资料', '导入资料').replace('，原标注可能丢失', '').replace('及其关联标注', '')
            .replace("button('删除资料'", "isSample ? null : button('删除资料'")
            .replace('map.replaceChildren(chart);', 'map.replaceChildren(chart); requestAnimationFrame(() => map.scrollLeft = (map.scrollWidth-map.clientWidth)/2);'))


def main():
    with TemporaryDirectory() as tmp:
        data = sample(Path(tmp))
    js = mobile_js(json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c'))
    css = (WEB / 'style.css').read_text(encoding='utf-8')
    html = (WEB / 'index.html').read_text(encoding='utf-8')
    # One response: protected preview links need no extra asset requests.
    html = html.replace('<link rel="stylesheet" href="/static/style.css">', f'''<meta name="referrer" content="no-referrer">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
  <style>{css}</style>''').replace('<script defer src="/static/app.js"></script>', '')
    html = (html.replace('<a href="#eval">评测</a>', '').replace('资料与标注', '课程资料')
            .replace('PDF、PPTX、', '').replace('href="/"', 'href="#"')
            .replace('<main class="wrap">', '''<main class="wrap">
    <p class="highlight" style="margin-bottom:16px">手机静态预览 · 仅本地检索，不同步电脑。自建课程和资料只存当前浏览器，清理网站数据后会丢失。图谱与学习路径仅示例课程提供。</p>''')
            .replace('</body>', f'<script>{js}</script>\n</body>'))
    if '/static/' in html or 'fetch(' in html or html.count('</script>') != 1:
        raise ValueError('页面仍有外部依赖或脚本结构异常')
    DIST.mkdir(exist_ok=True)
    output = DIST / 'index.html'
    if DIST.resolve() != DIST or output.is_symlink() or set(DIST.iterdir()) - {output}:
        raise ValueError('dist 含未知文件或链接，请使用空目录')
    output.write_text(html, encoding='utf-8')
    print('dist/index.html:', {key: len(data[key]) for key in ('docs', 'paragraphs', 'points', 'edges')})


if __name__ == '__main__':
    main()
