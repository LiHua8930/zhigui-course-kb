'use strict';

const $ = selector => document.querySelector(selector);
const dialog = $('dialog');
const enc = encodeURIComponent;
const params = values => new URLSearchParams(values).toString();
const percent = n => n == null ? '—' : `${(n * 100).toFixed(1)}%`;
const mb = n => n == null ? '—' : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB`
  : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;

const courseId = new URLSearchParams(location.search).get('course');
const isSample = courseId === 'physics';

const TOKEN_KEY = 'zhigui_token';
let token = '';
let me = null;
try { token = localStorage.getItem(TOKEN_KEY) || ''; } catch { token = ''; }

function saveToken(value) {
  token = value || '';
  try { value ? localStorage.setItem(TOKEN_KEY, value) : localStorage.removeItem(TOKEN_KEY); } catch { /* 隐私模式下忽略 */ }
}

// 未登录或登录失效时切换到登录页
function showLogin(message) {
  for (const id of ['#library', '#home', '#view', '#nav', '#back', '#who', '#logout']) $(id).hidden = true;
  $('#status').hidden = true;
  $('#auth').hidden = false;
  if (message) notify(message);
  $('#auth-username')?.focus();
}

async function api(path, method = 'GET', data) {
  const options = {method, headers:{}};
  if (token) options.headers['Authorization'] = 'Bearer ' + token;
  // 课程管理接口（/api/courses…）与具体课程无关，不带 X-Course-Id 头。
  if (!path.startsWith('courses') && !path.startsWith('auth/')) {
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
  if (response.status === 401) {
    saveToken('');
    me = null;
    // auth/me 未授权即为「尚未登录」，直接回到登录页；其他接口则是登录态失效。
    showLogin(path === 'auth/me' ? '' : '登录状态已失效，请重新登录');
    throw new Error('请先登录');
  }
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
const field = (value = '', attrs = {}) => {
  const input = el('input');
  // input.list 是只读 IDL 属性（返回关联的 datalist 元素），Object.assign 直接赋值会抛 TypeError，必须走 setAttribute。
  if ('list' in attrs) input.setAttribute('list', attrs.list);
  for (const [key, val] of Object.entries(attrs)) {
    if (key !== 'list') input[key] = val;
  }
  input.value = value;
  return input;
};
const number = (value, min, max) => field(value, {type:'number', required:true, min, max});
const fold = (title, ...items) => el('details', '', el('summary', '', title), stack(...items));
// 用量进度条；宽度按比例内联设置，达到参考额度时填充变红（仅提示，不拦截）。
const meter = (used, quota) => {
  const fill = el('span');
  fill.style.width = `${quota > 0 ? Math.min(used / quota, 1) * 100 : 0}%`;
  if (quota > 0 && used >= quota) fill.className = 'over';
  return el('div', 'meter', fill);
};
const pointButton = p => button(p.name, () => showPoint(p.id), 'chip');
const allPoints = () => api('knowledge-points?limit=10000');

function picker(points, selected, prompt) {
  const select = el('select');
  if (prompt) select.add(new Option(prompt, ''));
  for (const p of points) select.add(new Option(p.name, p.id));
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
  const userId = me.id, learner = me.is_guest ? '游客' : me.username;
  const output = stack();
  function generate() {
    const kp = select.value;
    target = kp;
    return load(output, async () => {
      const result = await api('learning-path?' + params({kp, user:userId}));
      if (result.error) throw new Error(result.error);
      const progress = Object.assign(el('progress'), {max:result.total || 1, value:result.mastered});
      progress.setAttribute('aria-label', '掌握进度');
      const steps = panel(heading(`${learner} · 已掌握 ${result.mastered}/${result.total}`), progress,
        result.next ? `下一步：${result.next.name}` : '已完成学习路径');
      for (const p of result.path) {
        steps.append(row(`${p.step}.`, pointButton(p), hint(`${p.chapter} · 难度 ${p.difficulty}${p.is_target ? ' · 目标' : ''}`),
          button(p.mastered ? '已掌握 · 撤销' : '标记掌握', async () => {
            const data = {user_id:userId, kp_id:p.id};
            if (p.mastered) await api('mastery?' + params(data), 'DELETE');
            else await api('mastery', 'POST', data);
            if (select.value === kp) await generate();
          }, p.mastered ? 'done end' : 'end')));
      }
      steps.append(button('清空我的全部掌握记录', async () => {
        if (!confirm(`清空 ${learner} 在当前课程里的全部掌握记录？`)) return;
        await api('mastery?' + params({user_id:userId}), 'DELETE');
        await generate();
      }, 'danger'));
      return steps;
    });
  }
  select.onchange = () => output.replaceChildren();
  generate();
  return stack(heading('学习路径'), panel(form('生成路径', generate, label('目标知识点', select))), output);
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
  const [points, graph, edges, mastery] = await graphSnapshot();
  if (!points.length) return panel('请先添加知识点。');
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
  const view = dependencyView(points, graph, edges, mastery, edgeRow);
  return stack(view.panel, panel(heading('新增或更新依赖'), editor), panel(view.list));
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
async function downloadCloudFile(file) {
  const resp = await fetch(`/api/cloud/files/${enc(file.id)}/download`, {
    headers: {Authorization: 'Bearer ' + token, 'X-Course-Id': courseId},
  });
  if (!resp.ok) throw new Error('下载失败，请重试');
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = el('a');
  a.href = url;
  a.download = file.filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function docsPage() {
  const [docs, pending, space] = await Promise.all([api('documents'), api('pending'), api('storage')]);
  const cloud = space.can_cloud
    ? await api('cloud/files')
    : {files: [], used: 0, quota: 0, remaining: 0};
  const file = field('', {type:'file', required:true, accept:'.pdf,.pptx,.txt,.md,.markdown'});
  const upload = form('上传资料', async () => {
    const selected = file.files[0];
    if (!/\.(pdf|pptx|txt|md|markdown)$/i.test(selected.name)) throw new Error('不支持的文件类型');
    if (docs.some(d => d.name === selected.name.replace(/\.[^.]+$/, '')) && !confirm('同名资料将被替换，原标注可能丢失，继续？')) return;
    const data = new FormData();
    data.append('file', selected);
    const result = await api('documents/upload', 'POST', data);
    const ex = result.extracted || {};
    const extra = ex.knowledge_points ? `，自动抽取 ${ex.knowledge_points} 个知识点、${ex.dependencies || 0} 条依赖` : '';
    notify(result.status === 'ready' ? `已导入 ${result.paragraphs} 段${extra}` : result.error || '导入失败');
    if (upload.isConnected) route();
  }, label('PDF、PPTX、TXT 或 Markdown', file));
  const guest = !!(me && me.is_guest);
  const quota = panel(
    row(heading('本地存储'),
      hint(`本地占用 ${mb(space.local)} · 累计导入原件 ${mb(space.used)}（原件导入后即删）`)),
    guest
      ? hint('游客可直接在服务器本地试用：上传、问答与学习路径都能体验；数据随本次游客账号保留，注册登录后自动转为你的账号并继续保留。云盘备份需注册账号。')
      : hint('资料优先保存在服务端本地，只保留解析出的文本与知识点，原始文件导入后立即删除；导入不设云空间额度限制，额度数字仅作参考。'),
    upload);
  const cloudOver = cloud.quota > 0 && cloud.used >= cloud.quota;
  const cloudPanel = space.can_cloud ? panel(
    row(heading('我的云盘（服务器）'),
      hint(`${cloud.files.length} 个备份 · 已用 ${mb(cloud.used)} / ${mb(cloud.quota)} · 剩余 ${mb(cloud.remaining)}`)),
    meter(cloud.used, cloud.quota),
    hint(cloudOver
      ? '已达到参考额度，仍可继续同步；该额度仅作展示，不限制备份。可删除不需要的备份释放空间。'
      : '手动把当前课程打包备份到服务器云盘：含教材原文、知识点、依赖关系与完整课程库（zip），可随时下载或删除。云盘额度仅作参考，不限制同步。'),
    button('同步当前课程到云空间', async () => {
      const rec = await api(`courses/${enc(courseId)}/cloud-sync`, 'POST');
      notify(`已同步：${rec.filename}（${mb(rec.size_bytes)}）`);
      route();
    }),
    ...cloud.files.map(f => panel(
      row(heading(f.filename),
        hint(`${f.course_name || ''} · ${mb(f.size_bytes)} · ${(f.created_at || '').slice(0, 16).replace('T', ' ')}`),
        row(
          button('下载', () => downloadCloudFile(f), 'chip'),
          button('删除', async () => {
            if (!confirm(`删除云盘备份「${f.filename}」？`)) return;
            await api(`cloud/files/${enc(f.id)}`, 'DELETE');
            notify('已删除备份');
            route();
          }, 'danger chip')))))
  ) : null;
  return stack(heading('资料与标注'), quota, cloudPanel, ...docs.map(d => {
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

const pages = new Map([['#path', learning], ['#points', pointsPage], ['#graph', graphPage], ['#docs', docsPage]]);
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
  else {
    $('#view').replaceChildren();
    stats();
  }
  window.scrollTo(0, 0);
}

// 账号：登录 / 注册 / 游客
let authMode = 'login';
function setAuthMode(next) {
  authMode = next;
  $('#tab-login').classList.toggle('done', next === 'login');
  $('#tab-register').classList.toggle('done', next === 'register');
  $('#auth-submit').textContent = next === 'login' ? '登录' : '注册并进入';
  $('#auth-password').setAttribute('autocomplete', next === 'login' ? 'current-password' : 'new-password');
}
$('#tab-login').onclick = () => setAuthMode('login');
$('#tab-register').onclick = () => setAuthMode('register');

function afterAuth(result) {
  saveToken(result.token);
  me = result.user;
  location.assign('/'); // 回到课程列表，带上最新登录态
}

$('#auth-form').onsubmit = event => {
  event.preventDefault();
  run($('#auth-submit'), async () => {
    const username = $('#auth-username').value.trim();
    const password = $('#auth-password').value;
    if (!username || !password) throw new Error('请输入用户名和密码');
    if (authMode === 'login') afterAuth(await api('auth/login', 'POST', {username, password}));
    else afterAuth(await api('auth/register', 'POST', {username, password}));
  });
};

$('#auth-guest').onclick = () => run($('#auth-guest'), async () => {
  afterAuth(await api('auth/guest', 'POST'));
});

$('#logout').onclick = () => {
  saveToken('');
  me = null;
  location.assign('/');
};

const courseUrl = id => '/?course=' + enc(id);

// 使用指南：把三种常见用法和上手步骤讲清楚
const GUIDE_SEEN = 'zhigui_guide_seen';
function guide() {
  const step = (no, title, ...items) =>
    panel(row(el('span', 'step-no', no), heading(title)), ...items);
  modal('使用指南', stack(
    prose('知轨把课程资料变成一张可检索、可追问的知识网。它有三种常见用法：'),
    step('1', '速查词典 · 卡壳时快速复盘',
      hint('在课程里用「课程问答」提问，答案会标出教材原文出处，点一下即可定位到具体页段；'),
      hint('也可以在「知识点」页按名称、编号、关键词或定义搜索，直接当词典用。')),
    step('2', '查漏补缺 · 看清缺了哪块',
      hint('把同一门课的多本教材 / 课件都导入，系统会自动抽取知识点并推断前置依赖；'),
      hint('在「依赖图」上能看到哪些知识点没有出处、哪些前置被跳过，从而定位理解缺口。')),
    step('3', '学习路径 · 从当前水平出发',
      hint('在「学习路径」选一个目标知识点，系统按前置依赖排出学习顺序；'),
      hint('标记已掌握的知识点，学习进度会随之更新。')),
    panel(heading('三步上手'),
      hint('① 新建课程 → ② 进入课程后到「资料与标注」上传 PDF / PPTX / TXT / Markdown → ③ 到「课程问答」提问或查看自动生成的知识点。'),
      hint('提示：配置了大模型 Key 时抽取更准；已上传的旧资料需要重新上传，才会生成知识点与依赖图。')),
    panel(heading('课程管理'),
      hint('在「我的课程」可以搜索课程、按分类筛选、重命名或改分类；删除的课程会先进回收站，可随时恢复或彻底删除。')),
    panel(heading('不想要的课程'),
      hint('自己创建的课程可以「删除」进回收站；公共课程删不掉（会影响所有人），但可以「移除」——只是从你的列表里消失，随时能在回收站里恢复显示。')),
    panel(heading('本地存储与云盘备份'),
      hint('游客也可以直接在服务器本地试用：建课、上传资料、问答与学习路径均可体验；注册后数据保留并可使用云盘备份。'),
      hint('「资料与标注」页可把整门课程手动同步到服务器云盘，打包下载 zip 备份（含教材原文、知识点与完整课程库），云盘为注册用户功能。')),
    row(button('开始使用', () => dialog.close(), 'primary end'))));
}
$('#guide').onclick = () => guide();
function maybeGuide() {
  try {
    if (localStorage.getItem(GUIDE_SEEN)) return;
    localStorage.setItem(GUIDE_SEEN, '1');
  } catch {
    return;
  }
  guide();
}

function editCourse(course) {
  const name = field(course.name, {required:true});
  const category = field(course.category || '', {placeholder:'如：数学 / 考研 / 自学', list:'category-options'});
  modal(`编辑「${course.name}」`, form('保存', async () => {
    const value = name.value.trim();
    if (!value) throw new Error('请输入课程名称');
    await api(`courses/${enc(course.id)}`, 'PATCH', {name:value, category:category.value.trim()});
    dialog.close();
    notify('课程已更新');
    await refreshLibrary();
  }, row(label('课程名称', name), label('分类', category))));
  name.focus();
}

$('#create').onclick = () => {
  const input = field('', {required:true, placeholder:'输入课程名称'});
  const category = field('', {placeholder:'可选，如：数学 / 考研 / 自学', list:'category-options'});
  modal('新建课程', form('创建并进入', async () => {
    const name = input.value.trim();
    if (!name) throw new Error('请输入课程名称');
    const course = await api('courses', 'POST', {name, category:category.value.trim()});
    dialog.close();
    location.assign(courseUrl(course.id));
  }, row(label('课程名称', input), label('分类', category))));
  input.focus();
};

function courseCard(course) {
  // owner_id 为空表示公共课程（内置示例），所有用户可见但只读。
  const isPublic = !course.owner_id;
  const link = el('a', 'course panel stack',
    row(el('span', 'initial', Array.from(course.name)[0]),
      course.category ? el('span', 'tag', course.category) : null,
      isPublic ? hint(course.id === 'physics' ? '示例课程' : '公共课程') : null),
    heading(course.name),
    el('span', 'enter', course.deleted_at ? '已删除' : '进入课程 →'));
  if (!course.deleted_at) link.href = courseUrl(course.id);

  const actions = el('div', 'row card-actions');
  if (course.deleted_at) {
    actions.append(
      button('恢复', async () => {
        await api(`courses/${enc(course.id)}/restore`, 'POST');
        notify(`已恢复「${course.name}」`);
        await refreshLibrary();
      }),
      button('彻底删除', async () => {
        if (!confirm(`彻底删除「${course.name}」及其全部资料？此操作不可恢复。`)) return;
        await api(`courses/${enc(course.id)}/purge`, 'DELETE');
        notify('已彻底删除');
        await refreshLibrary();
      }, 'danger'));
  } else if (course.hidden) {
    actions.append(button('恢复显示', async () => {
      await api(`courses/${enc(course.id)}/hide`, 'DELETE');
      notify(`「${course.name}」已回到你的课程列表`);
      await refreshLibrary();
    }));
  } else if (isPublic) {
    // 公共课程删不掉（会影响所有人），只能从自己的列表里移除。
    actions.append(button('移除', async () => {
      if (!confirm(`从你的列表移除「${course.name}」？它对其他用户依然可见，可在「回收站」里恢复显示。`)) return;
      await api(`courses/${enc(course.id)}/hide`, 'POST');
      notify(`已从你的列表移除「${course.name}」`);
      await refreshLibrary();
    }, 'danger'));
  } else {
    actions.append(button('重命名 / 分类', () => editCourse(course)),
      button('删除', async () => {
        if (!confirm(`将「${course.name}」移入回收站？可在回收站恢复。`)) return;
        await api(`courses/${enc(course.id)}`, 'DELETE');
        notify(`「${course.name}」已移入回收站`);
        await refreshLibrary();
      }, 'danger'));
  }
  return el('div', 'cell stack', link, actions);
}

let coursesActive = [], coursesDeleted = [], coursesHidden = [], showTrash = false;

function categoryOptions() {
  const names = [...new Set([...coursesActive, ...coursesDeleted].map(c => c.category).filter(Boolean))].sort();
  const select = $('#course-category');
  const keep = select.value;
  select.replaceChildren(new Option('全部分类', ''), ...names.map(n => new Option(n, n)));
  if (names.includes(keep)) select.value = keep;
  $('#category-options').replaceChildren(...names.map(n => el('option', '', n)));
}

function drawLibrary() {
  const search = $('#course-search').value.trim().toLowerCase();
  const category = $('#course-category').value;
  $('#shelf-title').textContent = showTrash ? '回收站' : '全部课程';
  $('#trash-toggle').textContent = showTrash ? '返回课程列表' : '回收站';
  $('#trash-toggle').classList.toggle('done', showTrash);
  $('#course-search').hidden = showTrash;
  $('#course-category').hidden = showTrash;
  const source = showTrash
    ? [...coursesDeleted, ...coursesHidden.map(c => ({...c, hidden: true}))]
    : coursesActive;
  const matches = source.filter(c => (!category || c.category === category) &&
    `${c.name} ${c.category || ''}`.toLowerCase().includes(search));
  $('#total').textContent = `${matches.length} 门`;
  $('#courses').replaceChildren(...matches.map(courseCard));
  if (!matches.length) $('#courses').append(panel(showTrash
    ? '这里是你删除的课程和移除的公共课程，可以随时恢复。'
    : '还没有课程。新建一门课程，就可以开始导入资料了。'));
}

async function refreshLibrary() {
  [coursesActive, coursesDeleted, coursesHidden] = await Promise.all([
    api('courses'), api('courses?deleted=true'), api('courses?hidden=true')]);
  categoryOptions();
  drawLibrary();
}

async function library(courses) {
  $('#library').hidden = false;
  $('#course-search').oninput = drawLibrary;
  $('#course-category').onchange = drawLibrary;
  $('#trash-toggle').onclick = () => {
    showTrash = !showTrash;
    $('#course-search').value = '';
    drawLibrary();
  };
  coursesActive = courses;
  [coursesDeleted, coursesHidden] = await Promise.all([api('courses?deleted=true'), api('courses?hidden=true')]);
  categoryOptions();
  drawLibrary();
  maybeGuide();
}

async function start() {
  $('#auth').hidden = true;
  const session = await api('auth/me'); // 未登录时 401，已由 api() 切到登录页
  me = session.user;
  $('#who').hidden = false;
  $('#who').textContent = me.is_guest ? '游客' : me.username;
  $('#logout').hidden = false;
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
  $('#nav').hidden = false;
  window.addEventListener('hashchange', route);
  route();
}
start().catch(error => {
  if (error.message === '请先登录') return; // 登录页已由 showLogin 呈现
  $('#status').hidden = false;
  $('#status').replaceChildren(error.message, ' ', button('重新加载', () => location.reload()));
});
