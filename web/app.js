'use strict';

const $ = selector => document.querySelector(selector);
const dialog = $('dialog');
const enc = encodeURIComponent;
const params = values => new URLSearchParams(values).toString();
const percent = n => n == null ? '—' : `${(n * 100).toFixed(1)}%`;

const courseId = new URLSearchParams(location.search).get('course');
const isSample = courseId === 'physics';

async function api(path, method = 'GET', data) {
  const options = {method, headers:{}};
  if (path !== 'courses') {
    if (!courseId) throw new Error('请先选择课程');
    options.headers['X-Course-Id'] = courseId;
  }
  if (data instanceof FormData) options.body = data;
  else if (data !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(data);
  }
  const response = await fetch('/api/' + path, options);
  const result = await response.json().catch(() => null);
  if (!response.ok || result == null) {
    const detail = result?.detail;
    throw new Error(Array.isArray(detail) ? detail.map(e => e.msg).join('；') : detail || `请求失败 (${response.status})`);
  }
  return result;
}

// 仅追加文本节点和显式创建的元素，不把资料或模型输出解析为 HTML。
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.filter(x => x != null));
  return node;
}
const row = (...items) => el('div', 'row', ...items);
const stack = (...items) => el('div', 'stack', ...items);
const panel = (...items) => el('div', 'panel stack', ...items);
const heading = text => el('h2', '', text);
const hint = text => el('small', '', text);
const prose = text => el('div', 'prose', text);
const label = (text, input) => el('label', '', text, input);
const field = (value = '', attrs = {}) => Object.assign(el('input'), attrs, {value});
const number = (value, min, max) => field(value, {type:'number', required:true, min, max});
const fold = (title, ...items) => el('details', '', el('summary', '', title), stack(...items));
const pointButton = p => button(p.name, () => showPoint(p.id), 'chip');
const allPoints = () => api('knowledge-points?limit=10000');

function picker(points, selected, prompt) {
  const select = el('select');
  if (prompt) select.add(new Option(prompt, ''));
  for (const p of points) select.add(new Option(`${p.name} · ${p.id}`, p.id));
  if (points.some(p => p.id === selected)) select.value = selected;
  select.required = true;
  return select;
}

let noticeTimer;
function notify(text) {
  const notice = $('#notice');
  (dialog.open ? dialog : document.body).append(notice);
  notice.textContent = text;
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => notice.hidden = true, 4500);
}

async function run(control, action) {
  if (control.disabled) return;
  control.disabled = true;
  try { await action(); }
  catch (error) { notify(error.message); }
  finally { control.disabled = false; }
}
function button(text, action, cls = '') {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = () => run(b, action);
  return b;
}
function bind(form, action) {
  form.onsubmit = event => {
    event.preventDefault();
    run(form.querySelector('button:not([type=button])'), action);
  };
  return form;
}
function form(text, action, ...items) {
  return bind(el('form', 'row', ...items, el('button', 'primary', text)), action);
}
function modal(title, ...items) {
  $('#modal-title').textContent = title;
  $('#body').replaceChildren(...items);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
$('#close').onclick = () => dialog.close();

async function load(container, action) {
  const slot = stack('加载中…');
  container.replaceChildren(slot);
  try { slot.replaceChildren(await action()); }
  catch (error) { slot.replaceChildren(el('p', 'error', error.message)); }
}
async function stats() {
  try {
    const {counts:c, llm_provider} = await api('stats');
    $('#stats').textContent = `${c.knowledge_points} 个知识点 · ${c.pages} 页资料 · ${llm_provider}`;
    $('#empty').hidden = c.pages !== 0;
    $('#ask').hidden = c.pages === 0 && c.knowledge_points === 0;
    $('#prompts').replaceChildren();
    if (c.knowledge_points) examples();
  } catch {
    $('#ask').hidden = false;
    $('#stats').textContent = '暂时无法获取知识库统计';
  }
}

// 问答与原文定位
function source(s) {
  const b = button('', () => locate(s), 'source');
  b.append(el('strong', '', `${s.index ? `[${s.index}] ` : ''}${s.doc_name} · 第 ${s.page_no} 页 第 ${s.para_no} 段`),
    hint(s.snippet || s.text));
  return b;
}
async function locate(s) {
  const p = await api(`paragraphs/${enc(s.paragraph_id)}`);
  await showPage(p.doc_id, p.page_no, p.id);
}
function answerCard(result) {
  const text = prose('');
  for (const part of result.answer.split(/(\[\d{1,2}\])/)) {
    const ref = result.citations.find(c => `[${c.index}]` === part);
    text.append(ref ? button(part, () => locate(ref)) : part);
  }
  const card = panel(heading(result.question), text,
    hint(`${result.provider} · ${result.latency_ms} ms` + (result.confidence == null ? '' : ` · 置信度 ${percent(result.confidence)}`)),
    ...(result.warnings || []).map(w => el('p', 'highlight', w)),
    heading('教材依据'), ...result.citations.map(source));
  if (!result.citations.length) card.append(hint('没有可定位的引用。'));
  if (result.knowledge_points.length) card.append(heading('相关知识点'), row(...result.knowledge_points.map(pointButton)));
  if (!result.prerequisites.length) return card;
  const side = panel(heading('前置知识'), ...result.prerequisites.map(p =>
    fold(p.name, p.reason, prose(p.definition), row(pointButton(p), pathButton(p.id)), ...p.sources.map(source))));
  return el('div', 'split', card, side);
}
bind($('#ask'), async () => {
  const question = $('#question').value.trim();
  if (!question) throw new Error('请输入问题');
  await load($('#answer'), async () => answerCard(await api('qa/ask', 'POST', {question})));
});
async function examples() {
  const points = await api('knowledge-points?limit=3').catch(() => []);
  $('#prompts').replaceChildren(...points.map(({name}, i) => {
    const q = [`什么是${name}？`, `如何理解${name}？`, `能举例说明${name}吗？`][i];
    return button(q, () => {
      $('#question').value = q;
      $('#question').focus();
    }, 'chip');
  }));
}
$('#examples').append(button('最近问答', async () => {
  const logs = await api('qa/logs');
  modal('最近问答', logs.length ? stack(...logs.map(log => button(`${log.created_at} · ${log.question}`, () => {
    const card = answerCard({...log, citations:JSON.parse(log.citations), knowledge_points:JSON.parse(log.kps), prerequisites:JSON.parse(log.prereqs)});
    $('#question').value = log.question;
    $('#answer').replaceChildren(card);
    dialog.close();
  }, 'source'))) : '暂无记录');
}, 'end'));

// 学习路径
let target;
function pathButton(id) {
  return button('学习路径', () => {
    target = id;
    if (location.hash === '#path') route();
    else location.hash = 'path';
  });
}
async function learning() {
  const points = await allPoints();
  if (!points.length) return panel('请先添加知识点。');
  const select = picker(points, target);
  const user = field('default', {required:true});
  const output = stack();
  function generate() {
    const kp = select.value, userId = user.value.trim();
    if (!userId) throw new Error('请输入学习者编号');
    target = kp;
    return load(output, async () => {
      const result = await api('learning-path?' + params({kp, user:userId}));
      if (result.error) throw new Error(result.error);
      const progress = Object.assign(el('progress'), {max:result.total || 1, value:result.mastered});
      progress.setAttribute('aria-label', '掌握进度');
      const steps = panel(heading(`${userId} · 已掌握 ${result.mastered}/${result.total}`), progress,
        result.next ? `下一步：${result.next.name}` : '已完成学习路径');
      for (const p of result.path) {
        steps.append(row(`${p.step}.`, pointButton(p), hint(`${p.chapter} · 难度 ${p.difficulty}${p.is_target ? ' · 目标' : ''}`),
          button(p.mastered ? '已掌握 · 撤销' : '标记掌握', async () => {
            const data = {user_id:userId, kp_id:p.id};
            if (p.mastered) await api('mastery?' + params(data), 'DELETE');
            else await api('mastery', 'POST', data);
            if (user.value.trim() === userId && select.value === kp) await generate();
          }, p.mastered ? 'done end' : 'end')));
      }
      steps.append(button('清空该学习者的全部掌握记录', async () => {
        if (!confirm(`清空 ${userId} 在所有路径上的掌握记录？`)) return;
        await api('mastery?' + params({user_id:userId}), 'DELETE');
        await generate();
      }, 'danger'));
      return steps;
    });
  }
  user.oninput = select.onchange = () => output.replaceChildren();
  generate();
  return stack(heading('学习路径'), panel(form('生成路径', generate, label('目标知识点', select), label('学习者编号', user))), output);
}

// 知识点与段落标注
async function pointsPage() {
  const points = await allPoints();
  const search = field('', {type:'search', placeholder:'名称、编号、关键词或定义'});
  const chapter = el('select', '', new Option('全部章节', ''));
  for (const name of new Set(points.map(p => p.chapter).filter(Boolean))) chapter.add(new Option(name, name));
  const results = stack();
  function filter() {
    const query = search.value.trim().toLowerCase();
    const matches = points.filter(p => (!chapter.value || p.chapter === chapter.value) &&
      [p.id, p.name, p.definition, ...p.keywords].join(' ').toLowerCase().includes(query));
    results.replaceChildren(hint(`共 ${matches.length} 个知识点`), el('div', 'grid', ...matches.map(p =>
      panel(row(pointButton(p), pathButton(p.id)), hint(`${p.book} ${p.chapter} · 难度 ${p.difficulty}`), prose(p.definition)))));
  }
  search.oninput = chapter.onchange = filter;
  filter();
  return stack(row(heading('知识点'), button('新增知识点', () => editPoint({}, points), 'primary end')),
    row(label('搜索', search), label('章节', chapter)), results);
}
function editPoint(p, existing) {
  const id = field(p.id, {required:true, readOnly:!!p.id});
  const name = field(p.name, {required:true});
  const book = field(p.book), chapter = field(p.chapter), section = field(p.section);
  const difficulty = number(p.difficulty || 3, 1, 5);
  const keywords = field(p.keywords?.join('，'));
  const definition = el('textarea', '', p.definition);
  definition.rows = 4;
  modal(p.id ? '编辑知识点' : '新增知识点', form('保存', async () => {
    const key = id.value.trim();
    if (!key || /[/\\]|^\.{1,2}$/.test(key) || !name.value.trim()) throw new Error('请填写有效编号和名称');
    if (existing?.some(item => item.id === key)) throw new Error('编号已存在，请使用其他编号');
    await api('knowledge-points', 'POST', {id:key, name:name.value.trim(), book:book.value, chapter:chapter.value,
      section:section.value, difficulty:difficulty.valueAsNumber, definition:definition.value,
      keywords:keywords.value.split(/[,，]/).map(s => s.trim()).filter(Boolean)});
    route();
    notify('知识点已保存');
  }, stack(row(label('编号', id), label('名称', name)), row(label('教材', book), label('章节', chapter), label('小节', section)),
    row(label('难度', difficulty), label('关键词（逗号分隔）', keywords)), label('定义', definition))));
}
async function showPoint(id) {
  const path = `knowledge-points/${enc(id)}`;
  const p = await api(path);
  const suggestions = stack();
  function mapping(s, add) {
    const data = {kp_id:id, paragraph_id:s.paragraph_id};
    return stack(source(s), row(hint(add ? `相似度 ${s.score}` : `${s.source} · 置信度 ${s.confidence}`),
      button(add ? '确认关联' : '解除关联', async () => {
        if (add) await api('mappings', 'POST', data);
        else if (confirm('确认解除此段落关联？')) await api('mappings?' + params(data), 'DELETE');
        else return;
        await showPoint(id);
      }, 'end')));
  }
  modal(p.name, hint(`${id} · ${p.book} ${p.chapter} ${p.section} · 难度 ${p.difficulty}`), prose(p.definition),
    hint(`关键词：${p.keywords.join('、')}`), row(pathButton(id), button('编辑', () => editPoint(p)),
      button('删除', async () => {
        if (!confirm(`删除「${p.name}」及相关标注、依赖与掌握记录？`)) return;
        await api(path, 'DELETE');
        route();
      }, 'danger end')),
    row('前置知识', ...p.prerequisites.map(pointButton)), row('后续知识', ...p.dependents.map(pointButton)),
    row(heading(`关联段落 (${p.paragraphs.length})`), button('推荐段落', () => load(suggestions, async () => {
      const list = await api(path + '/suggest-mappings');
      return list.length ? panel(...list.map(s => mapping(s, true))) : hint('暂无推荐');
    }))), suggestions, ...p.paragraphs.map(s => mapping(s, false)));
}

// 依赖图：左侧为直接前置，右侧为直接后续。
let focusId;
async function graphPage() {
  const [points, graph, edges] = await Promise.all([allPoints(), api('graph'), api('dependencies')]);
  if (!points.length) return panel('请先添加知识点。');
  const byId = new Map(points.map(p => [p.id, p]));
  const focus = picker(points, focusId || graph.nodes.sort((a,b) => b.criticality - a.criticality)[0]?.id);
  const map = el('div', 'map');
  const related = stack();
  function draw() {
    focusId = focus.value;
    const incoming = edges.filter(e => e.to_kp === focusId);
    const outgoing = edges.filter(e => e.from_kp === focusId);
    const height = 80 * Math.max(1, incoming.length, outgoing.length);
    const chart = el('div', 'diagram');
    chart.style.width = '680px';
    chart.style.height = `${height}px`;
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('width', '680');
    svg.setAttribute('height', height);
    chart.append(svg);
    function node(id, x, y) {
      const b = button(byId.get(id)?.name || id, () => {
        if (id === focusId) return showPoint(id);
        focus.value = id;
        draw();
      }, id === focusId ? 'primary' : '');
      b.style.left = `${x}px`;
      b.style.top = `${y - 28}px`;
      chart.append(b);
    }
    node(focusId, 252, height / 2);
    for (const group of [incoming, outgoing]) group.forEach((e, i) => {
      const left = group === incoming, y = height / 2 + (i - (group.length - 1) / 2) * 80;
      node(left ? e.from_kp : e.to_kp, left ? 12 : 492, y);
      const line = document.createElementNS(svg.namespaceURI, 'line');
      const coords = left ? [188, y, 252, height / 2] : [428, height / 2, 492, y];
      ['x1','y1','x2','y2'].forEach((attr, j) => line.setAttribute(attr, coords[j]));
      line.setAttribute('stroke', '#62a696');
      svg.append(line);
    });
    map.replaceChildren(chart);
    related.replaceChildren(...[...incoming, ...outgoing].map(e => edgeRow(e)));
  }
  const from = picker(points, null, '请选择前置知识'), to = picker(points, null, '请选择后续知识');
  const strength = number(2, 1, 5), note = field();
  const editor = form('保存依赖', async () => {
    if (from.value === to.value) throw new Error('前置和后续不能相同');
    await api('dependencies', 'POST', {from_kp:from.value, to_kp:to.value, strength:strength.valueAsNumber, note:note.value});
    focusId = to.value;
    route();
  }, label('前置', from), label('后续', to), label('强度', strength), label('备注', note));
  function edgeRow(e) {
    return row(`${e.from_name} → ${e.to_name}`, hint(`强度 ${e.strength} ${e.note || ''}`), button('编辑', () => {
      from.value = e.from_kp;
      to.value = e.to_kp;
      strength.value = e.strength;
      note.value = e.note || '';
      strength.focus();
    }, 'end'), button('删除', async () => {
      if (!confirm(`删除依赖 ${e.from_name} → ${e.to_name}？`)) return;
      await api('dependencies?' + params({from_kp:e.from_kp, to_kp:e.to_kp}), 'DELETE');
      route();
    }, 'danger'));
  }
  focus.onchange = draw;
  draw();
  const v = graph.validation;
  return stack(heading('依赖图'), panel(row(label('中心知识点', focus), `${v.node_count} 个关联节点 · ${v.edge_count} 条依赖`),
    v.valid ? hint('校验通过，无循环依赖') : el('div', 'error', `发现 ${v.cycle_count} 个环：${v.cycles.map(c => c.join(' → ')).join('；')}`),
    '前置 → 当前 → 后续。点击两侧切换中心，点击中心查看详情。', map, related),
    panel(heading('新增或更新依赖'), editor), panel(fold('全部依赖', ...edges.map(edgeRow))));
}

// 资料与标注
async function showPage(docId, pageNo, highlight) {
  const [page, points] = await Promise.all([api(`documents/${enc(docId)}/pages/${pageNo}`), allPoints()]);
  const list = stack();
  const choice = picker(points, null, '选择要关联的知识点');
  let selected;
  for (const p of page.paragraphs) {
    const block = el('div', p.id === highlight ? 'highlight stack' : 'item stack',
      hint(`第 ${p.para_no} 段 · 字符 ${p.char_start}–${p.char_end}`), prose(p.text),
      button('标注该段', () => {
        const editor = form('确认标注', async () => {
          await api('mappings', 'POST', {kp_id:choice.value, paragraph_id:p.id});
          editor.replaceWith(hint(`已标注：${choice.selectedOptions[0].text}`));
        }, choice);
        list.querySelector('form')?.remove();
        block.append(editor);
        choice.focus();
      }));
    list.append(block);
    if (p.id === highlight) selected = block;
  }
  modal(`${page.doc_name} · 第 ${page.page_no} 页`, page.paragraphs.length ? list : prose(page.text || '本页无正文'));
  selected?.scrollIntoView({block:'center'});
}
async function docsPage() {
  const [docs, pending] = await Promise.all([api('documents'), api('pending')]);
  const file = field('', {type:'file', required:true, accept:'.pdf,.pptx,.txt,.md,.markdown'});
  const upload = form('上传资料', async () => {
    const selected = file.files[0];
    if (!/\.(pdf|pptx|txt|md|markdown)$/i.test(selected.name)) throw new Error('不支持的文件类型');
    if (docs.some(d => d.name === selected.name.replace(/\.[^.]+$/, '')) && !confirm('同名资料将被替换，原标注可能丢失，继续？')) return;
    const data = new FormData();
    data.append('file', selected);
    const result = await api('documents/upload', 'POST', data);
    notify(result.status === 'ready' ? `已导入 ${result.paragraphs} 段` : result.error || '导入失败');
    if (upload.isConnected) route();
  }, label('PDF、PPTX、TXT 或 Markdown', file));
  return stack(heading('资料与标注'), panel(upload, hint('打开资料页后可为段落标注知识点。')),
    ...docs.map(d => {
      const page = number(1, 1, 2147483647);
      return panel(row(heading(d.name), hint(`${d.doc_type} · ${d.page_count} 页 · ${d.char_count} 字`),
        button('删除资料', async () => {
          if (!confirm(`删除「${d.name}」及其关联标注？`)) return;
          await api(`documents/${enc(d.id)}`, 'DELETE');
          route();
        }, 'danger end')), form('查看原文', () => showPage(d.id, page.valueAsNumber), label('页码', page)));
    }), panel(fold(`待处理记录 (${pending.length})`, ...pending.map(p => row(p.path.split(/[\\/]/).pop(), p.reason, hint(p.created_at))))));
}

// 评测与对照实验
function evaluation() {
  const limit = number(10, 1, 10000);
  limit.required = false;
  const report = stack(), comparison = stack();
  const prf = (title, value) => row(title, value ? `精确率 ${percent(value.precision)} · 召回率 ${percent(value.recall)} · F1 ${value.f1} · ${value.n} 题` : '无标注样本');
  const evaluate = form('开始评测', () => load(report, async () => {
    const r = await api('evaluate', 'POST', {limit:limit.value ? limit.valueAsNumber : null});
    const t = r.latency_ms, c = r.coverage;
    return stack(heading(`评测结果 · ${r.sample_size} 题`),
      `引用可解析率 ${percent(r.citation_resolvability)} · 定位准确率 ${percent(r.citation_location_accuracy)}`,
      prf('知识点', r.knowledge_point_prf), prf('前置知识', r.prerequisite_prf),
      `耗时（ms） 平均 ${t.mean} · P50 ${t.p50} · P95 ${t.p95} · 最大 ${t.max}`,
      hint(`${c.knowledge_points} 个知识点 · ${c.dependencies} 条依赖 · ${c.pages} 页 · ${c.paragraphs} 段`),
      fold('逐题结果', ...r.per_question.map(q => row(q.question, hint(`${q.latency_ms} ms · 可解析引用 ${q.resolvable}/${q.citation_count}`)))));
  }), label('题数上限（留空运行全部）', limit));
  const input = el('textarea');
  input.required = true;
  input.rows = 5;
  input.placeholder = '[{"group":"navigation","correct":8,"total":10,"lookups":3},\n{"group":"control","correct":6,"total":10,"lookups":5}]';
  const compare = form('对比两组', () => load(comparison, async () => {
    const records = JSON.parse(input.value);
    if (!Array.isArray(records) || !records.length || records.some(r => !['navigation','control'].includes(r?.group) ||
      ![r.correct,r.total,r.lookups].every(n => Number.isSafeInteger(n) && n >= 0) || !r.total || r.correct > r.total)) {
      throw new Error('请按示例填写组别、答对数、总题数和查阅次数');
    }
    const r = await api('experiment/compare', 'POST', {records});
    const group = (name, g) => `${name}：${g.subjects} 人 · 正确率 ${percent(g.accuracy)} · 平均查阅 ${g.avg_lookups ?? '—'} 次`;
    return stack(group('有导航', r.navigation), group('无导航', r.control), `正确率差值 ${percent(r.accuracy_delta)}`, hint(r.note));
  }));
  input.setAttribute('aria-label', '对照实验记录 JSON');
  compare.prepend(input);
  const experiment = panel(heading('对照实验'), hint('输入 JSON 数组，每人一条记录。navigation 为有导航组，control 为无导航组。'), compare, comparison);
  if (!isSample) return experiment;
  return stack(heading('评测'), panel(heading('问答评测'), hint('评测会逐题调用问答服务，使用在线模型可能产生费用。'), evaluate, report), experiment);
}

const pages = new Map([['#path', learning], ['#points', pointsPage], ['#graph', graphPage], ['#docs', docsPage], ['#eval', evaluation]]);
function route() {
  dialog.close();
  const page = pages.get(location.hash);
  $('#home').hidden = !!page;
  $('#view').hidden = !page;
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash === (page ? location.hash : '#ask')) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (page) load($('#view'), page);
  else stats();
  window.scrollTo(0, 0);
}

const courseUrl = id => '/?course=' + enc(id);
$('#create').onclick = () => {
  const input = field('', {required:true, placeholder:'输入课程名称'});
  modal('新建课程', form('创建并进入', async () => {
    const name = input.value.trim();
    if (!name) throw new Error('请输入课程名称');
    const course = await api('courses', 'POST', {name});
    dialog.close();
    location.assign(courseUrl(course.id));
  }, label('课程名称', input)));
  input.focus();
};

function library(courses) {
  $('#library').hidden = false;
  $('#total').textContent = `${courses.length} 门`;
  for (const {id, name} of courses) {
    const card = el('a', 'course panel stack',
      row(el('span', 'initial', Array.from(name)[0]), id === 'physics' ? hint('示例课程') : null),
      heading(name), el('span', 'enter', '进入课程 →'));
    card.href = courseUrl(id);
    $('#courses').append(card);
  }
  if (!courses.length) $('#courses').append(panel('还没有课程。新建一门课程，就可以开始导入资料了。'));
}

async function start() {
  $('#back').hidden = !courseId;
  const courses = await api('courses');
  $('#status').hidden = true;
  if (!courseId) return library(courses);
  const course = courses.find(c => String(c.id) === courseId);
  if (!course) {
    notify('未找到该课程，请重新选择');
    return library(courses);
  }
  document.title = `知轨 · ${course.name}`;
  $('#course-name').textContent = course.name;
  if (!isSample) $('nav a[href="#eval"]').textContent = '对照实验';
  $('nav').hidden = false;
  window.addEventListener('hashchange', route);
  route();
}
start().catch(error => {
  $('#status').hidden = false;
  $('#status').replaceChildren(error.message, ' ', button('重新加载', () => location.reload()));
});
