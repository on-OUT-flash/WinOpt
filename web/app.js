/* WinOpt 前端 · 极简单页应用（无框架、无依赖） */

const S = {
  boot: null,
  toggles: {},
  page: 'overview',
  dash: null,
  scan: null,
  selected: new Set(),
  startup: null,
  startupTab: 'all',
  services: [],
  game: null,
  procs: [],
  snapshots: [],
  tools: null,
  jobs: [],
  pollTimer: null,
  theme: localStorage.getItem('winopt-theme') || 'light',
};

const view = document.getElementById('view');
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const ic = (name, cls = 'ic') => `<svg class="${cls}"><use href="#i-${name}"/></svg>`;

/* ------------------------------------------------------------------ 工具函数 */
const esc = (v) => String(v == null ? '' : v)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;');

function fmtBytes(n) {
  n = Number(n || 0);
  if (n < 1024) return n + ' B';
  const units = ['KB', 'MB', 'GB', 'TB'];
  let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < units.length - 1);
  return n.toFixed(n >= 100 ? 0 : 1) + ' ' + units[i];
}
function fmtUptime(s) {
  s = Number(s || 0);
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d} 天 ${h} 小时`;
  if (h) return `${h} 小时 ${m} 分`;
  return `${m} 分钟`;
}
function fmtTime(v) {
  return String(v || '').replace('T', ' ').replace(/(-\d\d):(\d\d)$/, '$1');
}
const riskLabel = { low: '低风险', medium: '中风险', high: '高风险' };
const riskTag = (r) => `<span class="tag ${r}">${riskLabel[r] || r}</span>`;

async function api(path, body) {
  try {
    const res = await fetch(path, body === undefined ? {} : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return await res.json();
  } catch (err) {
    return { ok: false, error: '无法连接本地服务：' + err.message };
  }
}

function toast(msg, type = 'ok', ms = 3200) {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.innerHTML = ic(type === 'ok' ? 'check' : type === 'err' ? 'alert' : 'info') + `<span>${esc(msg)}</span>`;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 320); }, ms);
}

function openSheet(title, bodyHtml, actions) {
  const wrap = $('#sheetWrap');
  const sheet = $('#sheet');
  sheet.innerHTML = `<h3>${esc(title)}</h3>${bodyHtml}
    <div class="sheet-actions">${(actions || [{ text: '关闭' }]).map((a, i) =>
      `<button class="btn ${a.cls || ''}" data-sheet-act="${i}">${esc(a.text)}</button>`).join('')}</div>`;
  wrap.hidden = false;
  $$('[data-sheet-act]').forEach((btn) => {
    btn.onclick = () => {
      const act = actions[Number(btn.dataset.sheetAct)];
      const keep = act && act.onClick && act.onClick() === false;
      if (!keep) wrap.hidden = true;
    };
  });
  return sheet;
}

function closeSheet() { $('#sheetWrap').hidden = true; }

function confirmSheet(title, text, okText = '继续执行', danger = false) {
  return new Promise((resolve) => {
    openSheet(title, `<div class="sheet-sub">${text}</div>`, [
      { text: '取消', cls: 'ghost', onClick: () => { resolve(false); } },
      { text: okText, cls: danger ? 'danger' : 'primary', onClick: () => { resolve(true); } },
    ]);
  });
}

function busy(el, on) {
  if (!el) return;
  if (on) { el.dataset.label = el.innerHTML; el.innerHTML = '<span class="spin"></span>'; el.disabled = true; }
  else { if (el.dataset.label) el.innerHTML = el.dataset.label; el.disabled = false; }
}

function handleError(res) {
  if (!res) return;
  if (res.need_admin) {
    toast('该操作需要管理员权限', 'warn');
    openSheet('需要管理员权限',
      `<div class="sheet-sub">${esc(res.error || '')}<br><br>WinOpt 会以管理员身份重新启动，当前窗口需要关闭。</div>`,
      [{ text: '稍后', cls: 'ghost' }, {
        text: '以管理员重启', cls: 'primary', onClick: async () => {
          const r = await api('/api/elevate', {});
          toast(r.message || '已请求提权', r.ok ? 'ok' : 'err');
        },
      }]);
    return;
  }
  if (res.error) toast(res.error, 'err', 4600);
}

/* ------------------------------------------------------------------ 页面骨架 */
function head(title, sub, actions = '') {
  return `<div class="page-head"><div><h1>${esc(title)}</h1><p>${esc(sub)}</p></div>
    <div class="head-actions">${actions}</div></div>`;
}

function metric(label, icon, value, unit, hint, bar, barCls) {
  return `<div class="card metric">
    <div class="label">${ic(icon)}${esc(label)}</div>
    <div class="value">${value}<span>${unit || ''}</span></div>
    <div class="hint">${esc(hint || '')}</div>
    ${bar == null ? '' : `<div class="bar ${barCls || ''}"><i style="width:${Math.min(100, bar)}%"></i></div>`}
  </div>`;
}

function ringSvg(score) {
  const r = 56, c = 2 * Math.PI * r, dash = (score / 100) * c;
  const color = score >= 90 ? 'var(--green)' : score >= 75 ? 'var(--accent)' : score >= 60 ? 'var(--orange)' : 'var(--red)';
  return `<div class="ring"><svg width="132" height="132" viewBox="0 0 132 132">
    <circle cx="66" cy="66" r="${r}" fill="none" stroke="var(--fill-2)" stroke-width="11"/>
    <circle cx="66" cy="66" r="${r}" fill="none" stroke="${color}" stroke-width="11" stroke-linecap="round"
      stroke-dasharray="${dash.toFixed(1)} ${(c - dash).toFixed(1)}"
      style="transition:stroke-dasharray .8s var(--spring)"/>
  </svg><div class="num">${score}<small>健康分</small></div></div>`;
}

function emptyState(text, icon = 'info') {
  return `<div class="empty">${ic(icon)}<div>${esc(text)}</div></div>`;
}

/* ------------------------------------------------------------------ 概览 */
async function renderOverview() {
  view.innerHTML = head('概览', '一屏看清系统状态，需要时点一下就能优化。',
    `<button class="btn ghost" data-act="refresh">${ic('refresh')}刷新</button>
     <button class="btn primary" data-act="preset" data-id="boost">${ic('bolt')}一键加速</button>`);
  const mount = document.createElement('div');
  mount.innerHTML = `<div class="card"><div class="skeleton" style="width:40%;height:18px"></div></div>`;
  view.appendChild(mount);

  const d = await api('/api/dashboard');
  if (!d || d.error) { handleError(d); return; }
  S.dash = d;
  const h = d.health;
  const issues = h.issues.length
    ? h.issues.map((i) => `<div class="notice ${i.level === 'low' ? 'blue' : ''}">${ic('alert')}<div>${esc(i.text)}</div></div>`).join('')
    : `<div class="notice blue">${ic('check')}<div>系统状态良好，没有发现明显拖慢性能的问题。</div></div>`;

  const cpuShort = String(d.cpu.name)
    .replace(/\(R\)|\(TM\)|\(tm\)|\(r\)/g, '')
    .replace(/\bCPU\b.*$/i, '')
    .replace(/\s+/g, ' ').trim();

  mount.innerHTML = `
    <div class="hero">
      ${ringSvg(h.score)}
      <div class="hero-main">
        <h2>${esc(d.os.name)}<br><em>${esc(cpuShort)}</em></h2>
        <p>${h.level}状态 ｜ 系统盘占用 ${h.disk_percent}% ｜ 内存 ${d.mem.percent}% ｜ 已运行 ${fmtUptime(d.uptime)}</p>
        <div class="hero-cta">
          <button class="btn primary" data-act="preset" data-id="boost">${ic('bolt')}性能优先</button>
          <button class="btn" data-act="preset" data-id="game">${ic('gamepad')}游戏模式</button>
          <button class="btn" data-act="preset" data-id="privacy">${ic('shield')}隐私加固</button>
          <button class="btn ghost" data-act="update-restore">${ic('history')}创建还原点</button>
        </div>
      </div>
      <div class="hero-side">${issues}</div>
    </div>

    <div class="grid g4">
      ${metric('处理器', 'cpu', d.cpu.percent.toFixed(0), '%', `${d.cpu.logical} 线程${d.cpu.hybrid ? ` · ${d.cpu.p_cores}P+${d.cpu.e_cores}E` : ''}`, d.cpu.percent, d.cpu.percent > 85 ? 'crit' : '')}
      ${metric('内存', 'layers', (d.mem.used / 1073741824).toFixed(1), 'GB', `共 ${(d.mem.total / 1073741824).toFixed(0)} GB · 可用 ${(d.mem.free / 1073741824).toFixed(1)} GB`, d.mem.percent, d.mem.percent > 85 ? 'crit' : d.mem.percent > 70 ? 'warn' : 'ok')}
      ${(d.disks[0] ? metric('系统盘 ' + d.disks[0].drive + ':', 'box', d.disks[0].percent.toFixed(0), '%', `可用 ${fmtBytes(d.disks[0].free)} / 共 ${fmtBytes(d.disks[0].total)}`, d.disks[0].percent, d.disks[0].percent > 90 ? 'crit' : d.disks[0].percent > 80 ? 'warn' : 'ok') : '')}
      ${metric('隔离区', 'trash', fmtBytes(d.quarantine.bytes).split(' ')[0], fmtBytes(d.quarantine.bytes).split(' ')[1], `${d.quarantine.batches} 个批次待清理`, null)}
    </div>

    <div class="card">
      <div class="card-head"><h2>一键方案</h2><span class="sub">每项都会先建快照，可逐项回滚</span></div>
      <div class="grid g4" id="presets"></div>
    </div>

    <div class="split">
      <div class="card">
        <div class="card-head"><h2>设备信息</h2></div>
        <dl class="kv">
          <dt>操作系统</dt><dd>${esc(d.os.name)} ${esc(d.os.version)}</dd>
          <dt>内部版本</dt><dd class="mono">${esc(d.os.build)}</dd>
          <dt>处理器</dt><dd>${esc(d.cpu.name)}</dd>
          <dt>显卡</dt><dd>${esc((d.gpu || []).join(' / '))}</dd>
          <dt>电源方案</dt><dd>${esc(d.power ? '当前：' + d.power.slice(0, 8) : '未知')}</dd>
          <dt>主机名</dt><dd>${esc(d.os.host)}</dd>
        </dl>
      </div>
      <div class="card">
        <div class="card-head"><h2>最近快照</h2>
          <button class="btn sm ghost" data-act="go" data-page="rollback">全部${ic('chevron')}</button></div>
        ${(d.snapshots || []).length ? `<div class="rows">${d.snapshots.map((s) => `
          <div class="row" style="padding:10px 2px">
            <div class="row-body">
              <div class="row-title">${esc(s.label || s.module)}</div>
              <div class="row-desc">${esc(fmtTime(s.created_at))} · ${s.applied} 项生效</div>
            </div>
            <div class="row-end"><span class="tag ${s.status === 'active' ? 'blue' : 'green'}">${esc(s.status)}</span></div>
          </div>`).join('')}</div>` : emptyState('还没有优化记录', 'history')}
      </div>
    </div>`;

  const presets = $('#presets', mount);
  const colors = { game: 'bg-purple', boost: 'bg-orange', privacy: 'bg-blue', clean: 'bg-green' };
  const icons = { game: 'gamepad', boost: 'bolt', privacy: 'shield', clean: 'sparkles' };
  presets.innerHTML = (S.boot.presets || []).map((p) => `
    <div class="preset" data-act="preset" data-id="${p.id}">
      <div class="p-ic ${colors[p.id] || 'bg-blue'}">${ic(icons[p.id] || 'sparkles')}</div>
      <h3>${esc(p.name)}</h3>
      <p>${esc(p.desc)}</p>
      <div class="p-go">立即执行${ic('chevron')}</div>
    </div>`).join('');

  clearInterval(S.pollTimer);
  S.pollTimer = setInterval(async () => {
    if (S.page !== 'overview') return;
    const nd = await api('/api/dashboard');
    if (nd && nd.cpu && !nd.error) {
      S.dash = nd;
      const bars = $$('.metric .bar > i');
      const vals = $$('.metric .value');
      if (vals[0]) vals[0].firstChild.textContent = nd.cpu.percent.toFixed(0);
      if (bars[0]) bars[0].style.width = nd.cpu.percent + '%';
      if (vals[1]) vals[1].firstChild.textContent = (nd.mem.used / 1073741824).toFixed(1);
      if (bars[1]) bars[1].style.width = nd.mem.percent + '%';
    }
  }, 3000);
}

/* ------------------------------------------------------------------ 清理 */
function cleanRow(c) {
  const checked = S.selected.has(c.id);
  return `<div class="row" data-act="pick" data-id="${c.id}" style="cursor:pointer">
    <button class="cb ${checked ? 'on' : ''}" data-act="pick" data-id="${c.id}">${ic('check')}</button>
    <div class="row-ic">${ic(c.icon || 'doc')}</div>
    <div class="row-body">
      <div class="row-title">${esc(c.name)}
        ${c.admin ? '<span class="tag admin">管理员</span>' : ''}
        ${c.risk === 'high' ? '<span class="tag high">高风险</span>' : c.risk === 'medium' ? '<span class="tag medium">中风险</span>' : ''}
      </div>
      <div class="row-desc">${esc(c.desc)}</div>
    </div>
    <div class="row-end"><span class="row-num">${c.bytes ? fmtBytes(c.bytes) : '—'}</span></div>
  </div>`;
}

async function renderClean() {
  view.innerHTML = head('垃圾清理', '只清理可再生的缓存与临时文件，默认走隔离区，可逐项恢复。',
    `<button class="btn ghost" data-act="scan">${ic('refresh')}重新扫描</button>
     <button class="btn primary" data-act="clean" id="cleanBtn">${ic('broom')}立即清理</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:55%"></div></div>`;
  view.appendChild(box);

  if (!S.scan) {
    const r = await api('/api/scan', {});
    if (r.error) { handleError(r); return; }
    S.scan = r;
    S.selected = new Set(r.categories.filter((c) => c.bytes > 0 && c.risk !== 'high').map((c) => c.id));
  }
  const scan = S.scan;
  const total = scan.categories.filter((c) => S.selected.has(c.id))
    .reduce((sum, c) => sum + Number(c.bytes || 0), 0);

  box.innerHTML = `
    <div class="hero" style="padding:20px 24px">
      <div class="hero-main">
        <h2>可释放 ${fmtBytes(total)}</h2>
        <p>已选 ${S.selected.size} 个分类 ｜ 扫描共发现 ${fmtBytes(scan.total_bytes)} 可清理内容</p>
        <div class="hero-cta">
          <button class="btn sm ghost" data-act="selall">全选</button>
          <button class="btn sm ghost" data-act="selnone">全不选</button>
        </div>
      </div>
      <div class="notice ${S.selected.size ? 'blue' : ''}" style="flex:0 0 300px">${ic('info')}
        <div>清理走隔离区语义：文件先移到 WinOpt 隔离区，确认无误后再手动清空，误删可恢复。</div></div>
    </div>
    <div class="card flush"><div class="rows">${scan.categories.map(cleanRow).join('')}</div></div>
    <div class="card">
      <div class="card-head"><h2>隔离区</h2><span class="sub">${scan.quarantine.batches} 个批次 · ${fmtBytes(scan.quarantine.bytes)}</span></div>
      <div class="inline">
        <button class="btn sm" data-act="open-quarantine">${ic('box')}打开隔离区</button>
        <button class="btn sm danger" data-act="purge-quarantine">${ic('trash')}清空隔离区</button>
        <span class="muted">清空后不可恢复，建议观察 1~2 天确认系统正常再清。</span>
      </div>
    </div>`;
}

/* ------------------------------------------------------------------ 开关列表 */
function toggleRow(t) {
  const on = t.state === 'on';
  const partial = t.state === 'partial' || t.state === 'custom';
  return `<div class="row">
    <div class="row-body">
      <div class="row-title">${esc(t.name)} ${riskTag(t.risk)}
        ${t.admin ? '<span class="tag admin">管理员</span>' : ''}
        ${t.reboot ? '<span class="tag">需重启</span>' : ''}
      </div>
      <div class="row-desc wrap">${esc(t.desc)}${t.note ? ' · ' + esc(t.note) : ''}</div>
    </div>
    <div class="row-end">
      <button class="switch ${on ? 'on' : partial ? 'partial' : ''}" data-act="toggle"
        data-id="${t.id}" role="switch" aria-checked="${on}"></button>
    </div>
  </div>`;
}

function groupToggles(list) {
  const groups = {};
  list.forEach((t) => { (groups[t.group] = groups[t.group] || []).push(t); });
  return Object.entries(groups).map(([name, items]) => `
    <div class="card flush">
      <div class="card-head" style="padding:16px 18px 8px"><h2>${esc(name)}</h2>
        <span class="sub">${items.filter((i) => i.state === 'on').length}/${items.length} 已开启</span></div>
      <div class="rows">${items.map(toggleRow).join('')}</div>
    </div>`).join('');
}

async function renderBoost() {
  const list = Object.values(S.toggles).filter((t) => t.module === 'performance' || t.module === 'system');
  const powerKey = S.boot.power_key || '';
  view.innerHTML = head('性能加速', '从视觉特效到调度策略，逐项可控；每一项都能单独撤回。',
    `<button class="btn ghost" data-act="preset" data-id="boost">${ic('bolt')}一键性能优先</button>`)
    + `<div class="card">
        <div class="card-head"><h2>电源方案</h2><span class="sub">插电场景建议「高性能」，笔记本外出用「平衡」</span></div>
        <div class="inline">
          <div class="seg">
            ${[['high', '高性能'], ['balanced', '平衡'], ['saver', '节能']].map(([k, label]) =>
              `<button data-act="power" data-plan="${k}" class="${powerKey === k ? 'on' : ''}">${label}</button>`).join('')}
          </div>
          <span class="muted">当前：${esc(S.boot.power_label || '未知')}</span>
        </div>
      </div>`
    + groupToggles(list)
    + `<div class="card" id="svcCard"><div class="card-head"><h2>服务启动类型</h2>
        <span class="sub">仅列出白名单内的可调整服务</span></div>
        <div id="svcBody"><div class="skeleton" style="width:50%"></div></div></div>`;

  const svc = await api('/api/services');
  if (svc.items) {
    S.services = svc.items;
    $('#svcBody').innerHTML = `<div class="rows">${svc.items.map((s) => `
      <div class="row">
        <div class="row-body">
          <div class="row-title">${esc(s.label)} <span class="tag ${s.state === 'running' ? 'green' : ''}">${s.state === 'running' ? '运行中' : '已停止'}</span></div>
          <div class="row-desc wrap">${esc(s.impact)}</div>
        </div>
        <div class="row-end">
          <div class="seg">
            <button data-act="svc" data-name="${esc(s.name)}" data-start="auto" class="${s.start === 'auto' ? 'on' : ''}">自动</button>
            <button data-act="svc" data-name="${esc(s.name)}" data-start="manual" class="${s.start === 'manual' ? 'on' : ''}">手动</button>
            <button data-act="svc" data-name="${esc(s.name)}" data-start="disabled" class="${s.start === 'disabled' ? 'on' : ''}">禁用</button>
          </div>
        </div>
      </div>`).join('')}</div>`;
  }
}

async function renderPrivacy() {
  const list = Object.values(S.toggles).filter((t) => t.module === 'privacy');
  view.innerHTML = head('隐私保护', '关掉遥测与广告标识这些「看不见的流量」，全部可逆。',
    `<button class="btn ghost" data-act="preset" data-id="privacy">${ic('shield')}一键隐私加固</button>`)
    + groupToggles(list);
}

/* ------------------------------------------------------------------ 启动管理 */
function startupRow(item) {
  const enabled = item.enabled;
  const readonly = item.toggleable === false;
  return `<div class="row">
    <div class="row-ic">${ic(item.source === '服务' ? 'gear' : item.source === '计划任务' ? 'clock' : 'rocket')}</div>
    <div class="row-body">
      <div class="row-title">${esc(item.name)}
        <span class="tag">${esc(item.source)}</span>
        ${item.impact === '高' ? '<span class="tag high">影响大</span>' : item.impact === '中' ? '<span class="tag medium">影响中</span>' : ''}
        ${readonly ? '<span class="tag">只读</span>' : ''}
        ${item.admin && !S.boot.admin && !readonly ? '<span class="tag admin">管理员</span>' : ''}
      </div>
      <div class="row-desc mono">${esc(item.command || item.location)}</div>
    </div>
    <div class="row-end">
      <button class="switch ${enabled ? 'on' : ''}" data-act="startup" data-id="${esc(item.id)}"
        data-enable="${enabled ? '0' : '1'}" role="switch"
        ${readonly ? 'disabled title="系统关键服务，WinOpt 不做修改"' : ''}></button>
    </div>
  </div>`;
}

async function renderStartup() {
  view.innerHTML = head('启动管理', '注册表三处 + 两个启动文件夹 + 计划任务 + 自启服务，一个都不漏。',
    `<button class="btn ghost" data-act="refresh-startup">${ic('refresh')}重新读取</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:60%"></div></div>`;
  view.appendChild(box);

  const data = S.startup || await api('/api/startup');
  if (!data || data.error) { handleError(data); return; }
  S.startup = data;
  const tab = S.startupTab;
  const filter = {
    all: () => true,
    registry: (i) => i.source === '注册表',
    folder: (i) => i.source === '启动文件夹',
    task: (i) => i.source === '计划任务',
    service: (i) => i.source === '服务',
  }[tab] || (() => true);
  const items = data.items.filter(filter);

  box.innerHTML = `
    <div class="grid g4">
      ${metric('启动项总数', 'rocket', data.summary.total, '项', '含注册表/文件夹/任务/服务', null)}
      ${metric('已启用', 'check', data.summary.enabled, '项', '开机时会自动拉起', null)}
      ${metric('影响较大', 'alert', data.summary.high, '项', '游戏/网盘/更新器', null)}
      ${metric('已禁用', 'x', data.summary.disabled, '项', '随时可一键恢复', null)}
    </div>
    <div class="card">
      <div class="inline" style="justify-content:space-between">
        <div class="seg">
          ${[['all', '全部'], ['registry', '注册表'], ['folder', '启动文件夹'], ['task', '计划任务'], ['service', '服务']].map(([k, label]) =>
            `<button data-act="stab" data-tab="${k}" class="${tab === k ? 'on' : ''}">${label}</button>`).join('')}
        </div>
        <span class="muted">${items.length} 项</span>
      </div>
    </div>
    <div class="card flush"><div class="rows scroll-y">${items.map(startupRow).join('') || emptyState('这里没有启动项')}</div></div>`;
}

/* ------------------------------------------------------------------ 游戏 */
async function renderGame() {
  view.innerHTML = head('游戏模式', '识别游戏 → 一键提速 → 退出自动还原，三段式不残留。',
    `<button class="btn ghost" data-act="refresh-game">${ic('refresh')}重新识别</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:50%"></div></div>`;
  view.appendChild(box);

  const g = await api('/api/game');
  if (!g || g.error) { handleError(g); return; }
  S.game = g;
  const topo = g.topology || {};
  const running = g.running || [];

  box.innerHTML = `
    <div class="card game-hero">
      <div>
        <div class="gh-title">
          <div class="gh-ic bg-purple">${ic('gamepad')}</div>
          <div>
            <h2>${running.length ? '检测到 ' + esc(running[0].name) + ' 正在运行' : '游戏模式待命中'}</h2>
            <p>关闭录制与全屏优化 · 提升游戏进程优先级 · ${topo.hybrid ? `绑定 ${topo.p_cores} 个性能核` : '解除调度限制'} · 回收后台内存</p>
          </div>
        </div>
        <div class="hero-cta">
          <button class="btn primary" data-act="game-enter">${ic('bolt')}进入游戏模式</button>
          <button class="btn ghost" data-act="game-exit">${ic('history')}退出并还原</button>
        </div>
      </div>
      <div class="gh-side">
        <div class="muted">CPU 拓扑</div>
        <div class="gh-cores">${topo.hybrid ? `${topo.p_cores} 性能核 + ${topo.e_cores} 能效核` : `${topo.physical || 0} 物理核`}</div>
        <div class="core-grid" style="justify-content:flex-end" id="coreMini"></div>
      </div>
    </div>

    <div class="split">
      <div class="card">
        <div class="card-head"><h2>正在运行</h2><span class="sub">${running.length} 个</span></div>
        ${running.length ? `<div class="rows">${running.map((r) => `
          <div class="row" style="padding:10px 0">
            <div class="row-ic">${ic('gamepad')}</div>
            <div class="row-body">
              <div class="row-title">${esc(r.name)}</div>
              <div class="row-desc">PID ${r.pid} · ${fmtBytes(r.memory)} · 优先级 ${esc(r.priority)}</div>
            </div>
            <div class="row-end"><button class="btn sm" data-act="boost" data-pid="${r.pid}">提速</button></div>
          </div>`).join('')}</div>` : emptyState('没有检测到运行中的游戏，先从下方游戏库启动', 'gamepad')}
      </div>
      <div class="card">
        <div class="card-head"><h2>后台占用</h2><span class="sub">内存前 6 名</span></div>
        <div class="rows">${(g.hogs || []).map((h) => `
          <div class="row" style="padding:10px 0">
            <div class="row-body">
              <div class="row-title">${esc(h.name)}</div>
              <div class="row-desc">PID ${h.pid}</div>
            </div>
            <div class="row-end"><span class="row-num">${fmtBytes(h.memory)}</span></div>
          </div>`).join('') || emptyState('后台很干净')}</div>
        <div class="card-foot"><button class="btn sm" data-act="trim-all">${ic('trash')}回收后台内存</button></div>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>游戏库</h2><span class="sub">来自 Steam / Epic · ${(g.library || []).length} 个</span></div>
      ${(g.library || []).length ? `<div class="grid g3">${g.library.map((lib, i) => `
        <div class="tool" data-act="launch" data-exe="${esc(lib.exe)}">
          <div class="t-ic">${ic('rocket')}</div>
          <div style="min-width:0"><b>${esc(lib.name)}</b><span>${esc(lib.source)} · 点击启动并提速</span></div>
        </div>`).join('')}</div>` : emptyState('未找到 Steam / Epic 游戏库', 'box')}
    </div>

    <div class="card">
      <div class="card-head"><h2>游戏相关开关</h2><span class="sub">与「性能加速」共用同一套快照</span></div>
      <div class="rows">${Object.values(S.toggles).filter((t) => t.module === 'gaming').map(toggleRow).join('')}</div>
    </div>`;

  const mini = $('#coreMini');
  if (mini) {
    const p = Number(topo.p_cores || 0), e = Number(topo.e_cores || 0);
    const cells = [];
    for (let i = 0; i < Math.max(p, 1); i++) cells.push(`<div class="core p">P${i}</div>`);
    for (let i = 0; i < e; i++) cells.push(`<div class="core e">E${i}</div>`);
    mini.innerHTML = cells.join('');
  }
}

/* ------------------------------------------------------------------ 内核 */
async function renderCore() {
  view.innerHTML = head('内核调优', '进程级控制：优先级、大小核绑定、内存回收、挂起后台。',
    `<button class="btn ghost" data-act="refresh-proc">${ic('refresh')}刷新进程</button>
     <button class="btn" data-act="trim-all">${ic('trash')}回收后台内存</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:60%"></div></div>`;
  view.appendChild(box);

  const r = await api('/api/processes', { limit: 60, system: false });
  if (!r || r.error) { handleError(r); return; }
  S.procs = r.items;
  const topo = r.topology || {};
  const pCount = Number(topo.p_cores || 0), eCount = Number(topo.e_cores || 0);

  box.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>CPU 拓扑</h2>
        <span class="sub">${topo.hybrid ? '混合架构：性能核 + 能效核' : '同构架构：' + (topo.physical || 0) + ' 物理核'}</span></div>
      <div class="core-grid">
        ${Array.from({ length: Math.max(pCount, 1) }, (_, i) => `<div class="core p">P${i}</div>`).join('')}
        ${Array.from({ length: eCount }, (_, i) => `<div class="core e">E${i}</div>`).join('')}
      </div>
      <div class="muted" style="margin-top:10px">
        「绑定大核」= 把进程限制在性能核集合（mask ${'0x' + (topo.p_mask || 0).toString(16)}），
        适合游戏与实时渲染；「绑定小核」把后台任务赶到能效核，前台更稳。
      </div>
    </div>
    <div class="card flush">
      <div style="padding:14px 16px 8px" class="inline">
        <div class="search">${ic('search')}<input id="procFilter" placeholder="筛选进程名"></div>
        <span class="muted">按内存排序 · 显示前 60 个</span>
      </div>
      <div class="scroll-y" style="max-height:560px">
        <table class="table" id="procTable">
          <thead><tr><th>进程</th><th class="num">PID</th><th class="num">内存</th>
            <th>优先级</th><th>亲和性</th><th style="width:220px">操作</th></tr></thead>
          <tbody>${S.procs.map(procRow).join('')}</tbody>
        </table>
      </div>
    </div>`;

  const filter = $('#procFilter');
  if (filter) {
    filter.oninput = () => {
      const q = filter.value.toLowerCase();
      $$('#procTable tbody tr').forEach((tr) => {
        tr.style.display = tr.dataset.name.includes(q) ? '' : 'none';
      });
    };
  }
}

const priLabel = { idle: '低', below_normal: '低于正常', normal: '正常', above_normal: '高于正常', high: '高', realtime: '实时' };
function procRow(p) {
  const cores = p.affinity ? p.affinity.toString(2).split('').filter((c) => c === '1').length : 0;
  return `<tr data-name="${esc(p.name.toLowerCase())}">
    <td><b>${esc(p.name)}</b>${p.protected ? ' <span class="tag">系统</span>' : ''}</td>
    <td class="num">${p.pid}</td>
    <td class="num">${fmtBytes(p.memory)}</td>
    <td><span class="tag ${p.priority === 'high' ? 'green' : ''}">${esc(priLabel[p.priority] || p.priority)}</span></td>
    <td class="muted">${cores} 核</td>
    <td class="ops">
      <div class="inline" style="gap:5px">
        <button class="btn sm ghost" data-act="tune" data-pid="${p.pid}" data-priority="high" title="提升优先级">优先级</button>
        <button class="btn sm ghost" data-act="tune" data-pid="${p.pid}" data-cores="p" title="绑定性能核">绑大核</button>
        <button class="btn sm ghost" data-act="trim" data-pid="${p.pid}" title="回收工作集">修剪</button>
        <button class="btn sm ghost" data-act="suspend" data-pid="${p.pid}" title="挂起进程">挂起</button>
      </div>
    </td>
  </tr>`;
}

/* ------------------------------------------------------------------ 桌面坞 */
async function renderDock() {
  const st = await api('/api/dock', { action: 'status' });
  const apps = [
    ['访达', 'bg-blue', 'W'], ['浏览器', 'bg-teal', 'S'], ['终端', 'bg-purple', '&gt;_'],
    ['编辑器', 'bg-green', 'V'], ['音乐', 'bg-pink', '♪'], ['设置', 'bg-orange', '⚙'],
  ];
  view.innerHTML = head('桌面坞', '复刻 BitDock 的悬浮程序坞：放大动效、毛玻璃底、一个文件零依赖。',
    `<button class="btn ${st.running ? 'ghost' : 'primary'}" data-act="dock" data-sub="${st.running ? 'stop' : 'start'}">
      ${ic(st.running ? 'x' : 'dock')}${st.running ? '关闭桌面坞' : '启动桌面坞'}</button>`)
    + `<div class="card" style="padding:8px">
        <div class="dock-stage">
          <div class="dock-bar">
            ${apps.map(([name, cls, ch]) => `
              <div class="dock-icon ${cls}" title="${name}">${ch}<div class="dock-dot" style="position:absolute;bottom:-6px"></div></div>`).join('')}
          </div>
        </div>
      </div>
      <div class="split">
        <div class="card">
          <div class="card-head"><h2>它是怎么做的</h2></div>
          <dl class="kv">
            <dt>窗口</dt><dd>无边框 + 置顶 + 分层窗口逐像素透明（纯 Win32）</dd>
            <dt>图标</dt><dd>PrivateExtractIconsW + GDI 取真图标，无需 PIL</dd>
            <dt>动效</dt><dd>预渲染背景层 + GDI AlphaBlend，60fps 磁贴放大</dd>
            <dt>依赖</dt><dd>零 —— 不需要安装任何东西</dd>
          </dl>
          <div class="notice blue" style="margin-top:14px">${ic('info')}
            <div>右键图标可「从坞中移除」；右键坞空白处可添加程序或退出。配置存在 <span class="mono">%LOCALAPPDATA%\\WinOpt\\dock.json</span>。</div></div>
        </div>
        <div class="card">
          <div class="card-head"><h2>运行状态</h2></div>
          <div class="inline">
            <span class="tag ${st.running ? 'green' : ''}">${st.running ? '运行中 · PID ' + st.pid : '未启动'}</span>
          </div>
          <div class="hr"></div>
          <div class="inline">
            <button class="btn sm" data-act="open-dock-cfg">${ic('doc')}打开配置文件</button>
            <button class="btn sm" data-act="open-dock-dir">${ic('box')}打开所在目录</button>
          </div>
          <div class="muted" style="margin-top:12px">
            桌面坞独立于主程序运行，关掉这个界面它也会继续待命；需要退出时点右上角按钮。
          </div>
        </div>
      </div>`;
}

/* ------------------------------------------------------------------ 工具箱 */
const TOOL_DEFS = [
  ['sfc', 'shield', '系统文件校验 SFC', '扫描并修复受损的系统文件，耗时 5~15 分钟'],
  ['dism', 'layers', '组件存储修复', 'DISM /RestoreHealth，修复更新失败的常见根因'],
  ['retrim', 'gpu', 'SSD ReTrim', '清理后写入掉速的救命操作，实测可提升数倍'],
  ['optimize', 'rocket', '磁盘优化', 'TRIM / 碎片整理，按介质自动选择'],
  ['chkdsk', 'box', '磁盘只读检查', 'chkdsk /scan，只读不修，安全'],
  ['dns_set', 'globe', '切换 DNS', '阿里 / 腾讯 / Cloudflare / Google 一键切换'],
  ['flush_dns', 'refresh', '刷新 DNS 缓存', '解析异常时先做这个'],
  ['hosts', 'doc', '编辑 hosts', '带自动备份，写入前先存一份'],
  ['restore_point', 'history', '创建还原点', '大改动前的保险绳'],
  ['battery', 'bolt', '电池报告', 'powercfg 生成 HTML 电池健康报告'],
  ['energy', 'gauge', '能耗诊断', '60 秒采样，找出耗电与唤醒元凶'],
  ['network_reset', 'share', '重置网络栈', 'winsock + IP 重置，需重启'],
  ['restart_explorer', 'refresh', '重启资源管理器', '任务栏卡死时最快的一招'],
  ['junction_move', 'box', '目录搬家', 'robocopy + junction，把占 C 盘的应用搬到别的盘'],
];

async function renderTools() {
  view.innerHTML = head('系统工具', '常用维护动作的图形化入口，长任务后台跑、日志可查。',
    `<button class="btn ghost" data-act="refresh-tools">${ic('refresh')}刷新</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:40%"></div></div>`;
  view.appendChild(box);

  const t = await api('/api/tools_info');
  if (!t || t.error) { handleError(t); return; }
  S.tools = t;
  const sys = t.system;

  box.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>系统概况</h2><span class="sub">${sys.admin ? '已提权' : '普通权限'}</span></div>
      <dl class="kv">
        <dt>系统</dt><dd>${esc(sys.os.name)} ${esc(sys.os.version)} · ${esc(sys.os.build)}</dd>
        <dt>处理器</dt><dd>${esc(sys.cpu.name)}</dd>
        <dt>核心</dt><dd>${sys.cpu.logical} 线程${sys.core_topology.hybrid ? `（${sys.core_topology.p}P + ${sys.core_topology.e}E）` : ''}</dd>
        <dt>显卡</dt><dd>${esc((sys.gpu || []).join(' / '))}</dd>
        <dt>内存</dt><dd>${(sys.mem.used / 1073741824).toFixed(1)} / ${(sys.mem.total / 1073741824).toFixed(0)} GB</dd>
        <dt>磁盘</dt><dd>${(sys.disks || []).map((d) => `${d.drive}: ${fmtBytes(d.free)} 可用`).join(' ｜ ')}</dd>
      </dl>
    </div>
    <div class="card">
      <div class="card-head"><h2>维护工具</h2><span class="sub">点击执行，长任务在下方显示进度</span></div>
      <div class="grid g3">${TOOL_DEFS.map(([key, icon, name, desc]) => `
        <div class="tool" data-act="tool" data-tool="${key}">
          <div class="t-ic">${ic(icon)}</div>
          <div style="min-width:0"><b>${name}</b><span>${desc}</span></div>
        </div>`).join('')}</div>
    </div>
    <div class="card" id="jobCard">
      <div class="card-head"><h2>后台作业</h2><span class="sub">SFC / DISM 等长任务</span></div>
      <div id="jobList">${renderJobs(S.jobs)}</div>
    </div>`;
}

function renderJobs(jobs) {
  if (!jobs || !jobs.length) return emptyState('没有正在运行的作业', 'clock');
  return jobs.map((j) => `
    <div class="job">
      <div class="job-head"><span>${esc(j.name)}</span>
        <span class="tag ${j.status === 'done' ? 'green' : j.status === 'failed' ? 'high' : 'blue'}">
          ${j.status === 'done' ? '完成' : j.status === 'failed' ? '失败' : '运行中'}</span></div>
      <div class="job-log">${esc((j.log || []).slice(-12).join('\n') || '等待输出…')}</div>
    </div>`).join('');
}

/* ------------------------------------------------------------------ 回滚 */
async function renderRollback() {
  view.innerHTML = head('回滚中心', '每一次写操作都有快照与审计日志，出问题随时退回去。',
    `<button class="btn ghost" data-act="report">${ic('doc')}生成报告</button>`);
  const box = document.createElement('div');
  box.innerHTML = `<div class="card"><div class="skeleton" style="width:45%"></div></div>`;
  view.appendChild(box);

  const [snaps, logs] = await Promise.all([api('/api/snapshots'), api('/api/logs')]);
  if (!snaps || snaps.error) { handleError(snaps); return; }
  S.snapshots = snaps.items || [];

  box.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>快照</h2><span class="sub">${S.snapshots.length} 个批次</span></div>
      <div class="rows">${S.snapshots.length ? S.snapshots.map((s) => `
        <div class="row">
          <div class="row-ic">${ic('history')}</div>
          <div class="row-body">
            <div class="row-title">${esc(s.label || s.module)}
              <span class="tag ${s.status === 'active' ? 'blue' : s.status === 'rolled_back' ? 'green' : 'medium'}">${esc(s.status)}</span>
            </div>
            <div class="row-desc">${esc(fmtTime(s.created_at))} · ${s.applied}/${s.total} 项生效 · 可回滚 ${s.reversible}</div>
          </div>
          <div class="row-end">
            <button class="btn sm ghost" data-act="snapshot" data-id="${s.snapshot_id}">详情</button>
            <button class="btn sm" data-act="rollback" data-id="${s.snapshot_id}" ${s.status !== 'active' ? 'disabled' : ''}>回滚</button>
          </div>
        </div>`).join('') : emptyState('还没有任何优化记录', 'history')}</div>
    </div>
    <div class="card">
      <div class="card-head"><h2>审计日志</h2><span class="sub">最近 120 条 · 仅本地</span></div>
      <div class="scroll-y" style="max-height:360px">
        <table class="table"><thead><tr><th style="width:150px">时间</th><th style="width:90px">类型</th><th>对象</th><th style="width:90px">状态</th></tr></thead>
        <tbody>${(logs.items || []).map((l) => `
          <tr><td class="mono" style="white-space:nowrap">${esc(l.ts)}</td>
          <td>${esc({ batch: '批次', action: '变更' }[l.kind] || l.kind)}</td>
          <td class="mono" style="max-width:380px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(l.target || l.snapshot_id || '')}</td>
          <td>${l.status ? `<span class="tag ${l.status === 'applied' ? 'green' : l.status === 'failed' ? 'high' : ''}">${esc({ applied: '已生效', failed: '失败', skipped: '跳过' }[l.status] || l.status)}</span>` : '<span class="muted">—</span>'}</td></tr>`).join('')}
        </tbody></table>
      </div>
    </div>`;
}

/* ------------------------------------------------------------------ 动作分发 */
const ACTIONS = {
  async refresh() { render(); },

  async go(el) { location.hash = '#/' + el.dataset.page; },

  async preset(el) { await runPreset(el.dataset.id, el); },

  async toggle(el) {
    const id = el.dataset.id;
    const on = el.classList.contains('on');
    const enable = !on;
    el.classList.toggle('on', enable);
    el.classList.remove('partial');
    const r = await api('/api/apply', { toggles: [id], enable });
    if (!r.ok && r.error) { handleError(r); el.classList.toggle('on', on); return; }
    if (r.results && r.results.length) {
      const bad = r.results.filter((x) => x.status === 'failed');
      if (bad.length) handleError({ error: bad[0].error });
      else toast(r.message || '已生效', 'ok');
    } else {
      toast('已处于目标状态', 'ok');
    }
    S.toggles[id] = await refreshToggleState(id);
  },

  async power(el) {
    const plan = el.dataset.plan;
    const r = await api('/api/power', { plan });
    if (r.error) { handleError(r); return; }
    if (r.ok) {
      S.boot.power_key = plan;
      S.boot.power_label = { high: '高性能', balanced: '平衡', saver: '节能' }[plan];
      toast('电源方案已切换', 'ok');
    } else handleError({ error: r.error || '切换失败' });
    $$('.seg button[data-plan]').forEach((b) => b.classList.toggle('on', b.dataset.plan === plan));
  },

  async svc(el) {
    const name = el.dataset.name, start = el.dataset.start;
    const r = await api('/api/service', { name, start });
    if (r.error) { handleError(r); return; }
    if (r.ok) toast(`服务已设为${start === 'auto' ? '自动' : start === 'manual' ? '手动' : '禁用'}`, 'ok');
    else handleError({ error: r.error || '设置失败' });
    $$(`.seg button[data-name="${name}"]`).forEach((b) => b.classList.toggle('on', b.dataset.start === start));
  },

  async scan() { S.scan = null; render(); },

  async pick(el) {
    const id = el.dataset.id;
    if (S.selected.has(id)) S.selected.delete(id); else S.selected.add(id);
    render();
  },

  async selall() { S.selected = new Set(S.scan.categories.map((c) => c.id)); render(); },
  async selnone() { S.selected = new Set(); render(); },

  async clean() {
    if (!S.selected.size) { toast('先选几个分类', 'warn'); return; }
    const ids = Array.from(S.selected);
    const bytes = S.scan.categories.filter((c) => ids.includes(c.id)).reduce((s, c) => s + c.bytes, 0);
    const ok = await confirmSheet('确认清理',
      `将清理 ${ids.length} 个分类，约 <b>${fmtBytes(bytes)}</b>。<br><br>
       文件会先移入 WinOpt 隔离区（不是直接删除），可以在「垃圾清理」页恢复或彻底清空。`, '开始清理');
    if (!ok) return;
    toast('正在清理…', 'warn', 1800);
    const r = await api('/api/cleanup', { categories: ids });
    if (r.error) { handleError(r); return; }
    toast(r.message || '清理完成', 'ok', 4200);
    S.scan = null;
    render();
  },

  async 'purge-quarantine'() {
    const ok = await confirmSheet('清空隔离区',
      '隔离区内的文件会被彻底删除，<b>不可恢复</b>。确认系统运行正常后再清空。', '彻底删除', true);
    if (!ok) return;
    const r = await api('/api/quarantine', { action: 'purge' });
    toast(r.message || '已清空', 'ok');
    S.scan = null; render();
  },

  async 'open-quarantine'() {
    const r = await api('/api/open', { target: '%LOCALAPPDATA%\\WinOpt\\quarantine' });
    if (!r.ok) toast(r.message || '打开失败', 'err');
  },

  async 'refresh-startup'() { S.startup = null; render(); },
  async stab(el) { S.startupTab = el.dataset.tab; render(); },

  async startup(el) {
    const id = el.dataset.id, enable = el.dataset.enable === '1';
    el.classList.toggle('on', enable);
    const r = await api('/api/startup_toggle', { id, enable });
    if (r.error) { handleError(r); el.classList.toggle('on', !enable); return; }
    if (r.ok) toast(enable ? '已启用' : '已禁用（可随时恢复）', 'ok');
    else { handleError({ error: r.error || '操作失败' }); el.classList.toggle('on', !enable); }
    S.startup = null;
    setTimeout(render, 700);
  },

  async 'refresh-game'() { render(); },

  async 'game-enter'(el) {
    busy(el, true);
    const r = await api('/api/preset', { id: 'game' });
    busy(el, false);
    if (r.error) { handleError(r); return; }
    const steps = (r.steps || []).map((s) => `${s.name}：${s.message || (s.ok ? '完成' : '失败')}`).join(' · ');
    toast(steps || '游戏模式已开启', r.ok ? 'ok' : 'warn', 5200);
    S.game = null;
    setTimeout(render, 400);
  },

  async 'game-exit'() {
    const r = await api('/api/game_exit', {});
    toast(r.message || (r.ok ? '已还原' : '无需还原'), r.ok ? 'ok' : 'warn');
    S.game = null;
    setTimeout(render, 300);
  },

  async boost(el) {
    busy(el, true);
    const r = await api('/api/game_boost', { pid: Number(el.dataset.pid) });
    busy(el, false);
    toast(r.message || (r.ok ? '已提速' : '失败'), r.ok ? 'ok' : 'err');
  },

  async launch(el) {
    const exe = el.dataset.exe;
    toast('正在启动…', 'warn', 1800);
    const r = await api('/api/game_launch', { exe });
    toast(r.message || '已启动并提速', r.ok ? 'ok' : 'err', 4000);
  },

  async 'refresh-proc'() { render(); },

  async tune(el) {
    const pid = Number(el.dataset.pid);
    const body = { pid };
    if (el.dataset.priority) body.priority = el.dataset.priority;
    if (el.dataset.cores) body.cores = el.dataset.cores;
    const r = await api('/api/process_tune', body);
    toast(r.message || (r.ok ? '已调整' : '失败'), r.ok ? 'ok' : 'err');
  },

  async trim(el) {
    const pid = Number(el.dataset.pid);
    const r = await api('/api/process_trim', { pids: [pid] });
    toast(r.message || '已修剪', r.ok ? 'ok' : 'err');
  },

  async 'trim-all'() {
    const pids = (S.game ? (S.game.hogs || []).map((h) => h.pid) : (S.procs || []).slice(0, 12).map((p) => p.pid));
    if (!pids.length) { toast('没有可回收的进程', 'warn'); return; }
    const r = await api('/api/process_trim', { pids });
    toast(r.message || '已回收', r.ok ? 'ok' : 'err');
  },

  async suspend(el) {
    const pid = Number(el.dataset.pid);
    const r = await api('/api/process_suspend', { pid, suspend: true });
    toast(r.message || '已挂起', r.ok ? 'ok' : 'err');
  },

  async dock(el) {
    const r = await api('/api/dock', { action: el.dataset.sub });
    toast(r.message || '完成', r.ok ? 'ok' : 'err');
    setTimeout(render, 500);
  },

  async 'open-dock-cfg'() {
    const r = await api('/api/open', { target: '%LOCALAPPDATA%\\WinOpt\\dock.json' });
    if (!r.ok) toast('配置文件会在首次启动桌面坞后生成', 'warn');
  },

  async 'open-dock-dir'() {
    const r = await api('/api/open', { target: '%LOCALAPPDATA%\\WinOpt' });
    if (!r.ok) toast(r.message || '打开失败', 'err');
  },

  async 'refresh-tools'() { render(); },

  async tool(el) {
    const tool = el.dataset.tool;
    if (tool === 'dns_set') { await dnsSheet(); return; }
    if (tool === 'hosts') { await hostsSheet(); return; }
    if (tool === 'junction_move') { await junctionSheet(); return; }
    if (tool === 'network_reset') {
      const ok = await confirmSheet('重置网络栈', '会重置 winsock 与 IP 配置，需要重启才完全生效。', '重置', true);
      if (!ok) return;
    }
    if (tool === 'retrim' || tool === 'optimize' || tool === 'chkdsk') {
      const ok = await confirmSheet('确认执行', '该操作会在后台运行，可能需要数分钟到数十分钟。', '开始');
      if (!ok) return;
    }
    const r = await api('/api/tool', { action: tool });
    if (r.error) { handleError(r); return; }
    if (r.job_id) { toast('已在后台启动：' + r.name, 'ok'); pollJob(r.job_id); }
    else if (r.path) {
      toast('报告已生成', 'ok');
      openSheet('报告已生成', `<div class="sheet-sub">文件路径</div><pre>${esc(r.path)}</pre>`,
        [{ text: '关闭', cls: 'ghost' }, { text: '打开报告', cls: 'primary', onClick: () => api('/api/open', { target: r.path }) }]);
    } else if (r.ok === false) { handleError({ error: r.error || '执行失败' }); }
    else { toast('已执行完成', 'ok'); }
  },

  async snapshot(el) {
    const d = await api('/api/snapshot', { id: el.dataset.id });
    if (d.error) { handleError(d); return; }
    const rows = (d.actions || []).map((a) => `
      <tr><td>${esc(a.description || a.target)}<div class="muted mono">${esc(a.target)}</div></td>
      <td>${riskTag(a.risk)}</td>
      <td><span class="tag ${a.status === 'applied' ? 'green' : a.status === 'failed' ? 'high' : ''}">${esc(a.status)}</span></td>
      <td class="muted">${esc(String(a.before && a.before.value !== undefined ? a.before.value : a.before))} → ${esc(String(a.after))}</td></tr>`).join('');
    openSheet('快照 ' + d.snapshot_id,
      `<div class="sheet-sub">${esc(d.created_at)} · ${esc(d.label || d.module)} · ${esc(d.status)}</div>
       <div class="scroll-y" style="max-height:420px"><table class="table">
       <thead><tr><th>项目</th><th>风险</th><th>状态</th><th>变更</th></tr></thead><tbody>${rows}</tbody></table></div>`,
      [{ text: '关闭', cls: 'ghost' }]);
  },

  async rollback(el) {
    const id = el.dataset.id;
    const ok = await confirmSheet('回滚这个批次？',
      '会按相反顺序逐项还原注册表值、服务启动类型与电源方案；<br>已被外部改过的项会跳过并如实报告，不会强行覆盖。', '回滚', true);
    if (!ok) return;
    busy(el, true);
    const r = await api('/api/rollback', { id });
    busy(el, false);
    if (r.error) { handleError(r); return; }
    toast(r.message || '回滚完成', r.ok ? 'ok' : 'warn', 4600);
    S.toggles = {};
    await loadToggles();
    render();
  },

  async report() {
    const r = await api('/api/report', {});
    if (r.error) { handleError(r); return; }
    openSheet('优化报告', `<div class="sheet-sub">已生成单文件 HTML 报告，可离线查看/打印。</div>
      <pre>${esc(r.path)}</pre>`,
      [{ text: '关闭', cls: 'ghost' }, { text: '打开报告', cls: 'primary', onClick: () => api('/api/open', { target: r.path }) }]);
  },

  async 'update-restore'() {
    const ok = await confirmSheet('创建系统还原点', '会调用系统还原点接口，可能需要 1~2 分钟。', '创建');
    if (!ok) return;
    const r = await api('/api/tool', { action: 'restore_point' });
    if (r.error) { handleError(r); return; }
    toast(r.ok ? '还原点已创建' : '创建失败（系统保护可能未开启）', r.ok ? 'ok' : 'warn');
  },
};

/* ------------------------------------------------------------------ 附加弹层 */
async function dnsSheet() {
  const presets = { auto: '自动获取', ali: '阿里 DNS 223.5.5.5', dnspod: '腾讯 DNS 119.29.29.29', cf: 'Cloudflare 1.1.1.1', google: 'Google 8.8.8.8' };
  openSheet('切换 DNS',
    `<div class="sheet-sub">当前活动的物理网卡会被设置，其余网卡保持不变。</div>
     <div class="rows">${Object.entries(presets).map(([k, v]) => `
       <div class="row" style="padding:12px 4px"><div class="row-body"><div class="row-title">${v}</div></div>
       <div class="row-end"><button class="btn sm" data-dns="${k}">应用</button></div></div>`).join('')}</div>`,
    [{ text: '关闭', cls: 'ghost' }]);
  $$('[data-dns]').forEach((b) => {
    b.onclick = async () => {
      const r = await api('/api/tool', { action: 'dns_set', preset: b.dataset.dns });
      if (r.error) handleError(r); else if (r.ok) toast('DNS 已切换并刷新缓存', 'ok'); else handleError({ error: r.error || '切换失败' });
      closeSheet();
    };
  });
}

async function hostsSheet() {
  const r = await api('/api/tool', { action: 'hosts_read' });
  openSheet('编辑 hosts',
    `<div class="sheet-sub">${esc(r.path || '')} ${r.readonly ? '· 只读（需管理员）' : ''}</div>
     <textarea id="hostsText" style="width:100%;height:320px;border-radius:12px;border:1px solid var(--line);
       background:var(--fill);color:var(--fg);padding:12px;font-family:ui-monospace,Consolas,monospace;
       font-size:12px;resize:vertical">${esc(r.content || '')}</textarea>
     <div class="notice" style="margin-top:10px">${ic('alert')}<div>写入前会自动备份为 hosts.bak-时间戳，改错可直接改回。</div></div>`,
    [{ text: '取消', cls: 'ghost' }, {
      text: '保存', cls: 'primary', onClick: async () => {
        const content = $('#hostsText').value;
        const res = await api('/api/tool', { action: 'hosts_write', content });
        if (res.ok) toast('hosts 已保存并刷新 DNS', 'ok'); else handleError({ error: res.error || '保存失败' });
        return true;
      },
    }]);
}

async function junctionSheet() {
  openSheet('目录搬家（junction）',
    `<div class="sheet-sub">把占 C 盘的应用目录搬到其它盘，原位置留下一个目录联接，程序完全无感。</div>
     <div class="grid g2" style="margin-bottom:12px">
       <div><div class="muted" style="margin-bottom:6px">源目录（将被搬走）</div>
         <input id="jgSrc" placeholder="C:\\Users\\你\\AppData\\Local\\某应用" style="width:100%;height:36px;border-radius:10px;
           border:1px solid var(--line);background:var(--fill);color:var(--fg);padding:0 12px;font-family:inherit"></div>
       <div><div class="muted" style="margin-bottom:6px">目标盘根目录</div>
         <input id="jgDst" value="D:\\AppData" style="width:100%;height:36px;border-radius:10px;
           border:1px solid var(--line);background:var(--fill);color:var(--fg);padding:0 12px;font-family:inherit"></div>
     </div>
     <div class="notice">${ic('alert')}<div>搬运前请先关闭对应程序。撤销时只删 junction（<span class="mono">rmdir</span> 不带 /S），
       再把数据搬回，绝不会顺着联接删到新位置的数据。</div></div>`,
    [{ text: '取消', cls: 'ghost' }, {
      text: '开始搬家', cls: 'danger', onClick: async () => {
        const src = $('#jgSrc').value.trim(), dest = $('#jgDst').value.trim();
        if (!src || !dest) { toast('请填写源目录与目标目录', 'warn'); return false; }
        const r = await api('/api/tool', { action: 'junction_move', src, dest });
        if (r.ok) toast('搬家完成，原位置已建立联接', 'ok', 5000);
        else handleError({ error: r.error || '搬家失败' });
      },
    }]);
}

async function pollJob(jobId) {
  const tick = async () => {
    const r = await api('/api/tool', { action: 'job', id: jobId });
    if (!r || r.error) return;
    const list = (S.jobs || []).filter((j) => j.id !== r.id);
    list.unshift(r);
    S.jobs = list;
    const el = $('#jobList');
    if (el) el.innerHTML = renderJobs(S.jobs);
    if (r.status === 'running') setTimeout(tick, 1500);
    else toast(`${r.name}：${r.status === 'done' ? '完成' : '失败'}`, r.status === 'done' ? 'ok' : 'err', 4600);
  };
  setTimeout(tick, 800);
}

async function runPreset(id, el) {
  const p = (S.boot.presets || []).find((x) => x.id === id);
  const ok = await confirmSheet('执行「' + (p ? p.name : id) + '」？',
    `${esc(p ? p.desc : '')}<br><br>会先创建快照，随时可以整批回滚。`, '开始执行');
  if (!ok) return;
  if (el) busy(el, true);
  toast('正在应用…', 'warn', 1600);
  const r = await api('/api/preset', { id });
  if (el) busy(el, false);
  if (r.error) { handleError(r); return; }
  const bad = (r.steps || []).filter((s) => s.ok === false);
  toast(bad.length ? `完成 ${r.steps.length - bad.length}/${r.steps.length} 步，部分失败` : '全部步骤已生效',
    bad.length ? 'warn' : 'ok', 4200);
  await loadToggles();
  if (S.page === 'overview') render(); else render();
}

/* ------------------------------------------------------------------ 引导 */
async function loadToggles() {
  const b = await api('/api/bootstrap');
  if (!b || b.error) { handleError(b); return; }
  S.boot = b;
  S.toggles = {};
  (b.toggles || []).forEach((t) => { S.toggles[t.id] = t; });
  S.boot.power = b.power;
  const btn = $('#adminBtn');
  if (b.admin) { btn.classList.add('ok'); btn.querySelector('span').textContent = '管理员权限'; }
  else { btn.classList.add('warn'); btn.querySelector('span').textContent = '普通权限'; }
}

async function refreshToggleState(id) {
  const b = await api('/api/bootstrap');
  if (b && b.toggles) {
    S.boot = b;
    S.toggles = {};
    b.toggles.forEach((t) => { S.toggles[t.id] = t; });
    return S.toggles[id];
  }
  return null;
}

const PAGES = {
  overview: renderOverview, clean: renderClean, boost: renderBoost, startup: renderStartup,
  privacy: renderPrivacy, game: renderGame, core: renderCore, dock: renderDock,
  tools: renderTools, rollback: renderRollback,
};

async function render() {
  clearInterval(S.pollTimer);
  const page = (location.hash.replace('#/', '') || 'overview');
  S.page = page;
  $$('.nav-item').forEach((a) => a.classList.toggle('active', a.dataset.page === page));
  const fn = PAGES[page] || renderOverview;
  document.getElementById('main').scrollTop = 0;
  await fn();
}

document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]');
  if (el) {
    const act = el.dataset.act;
    const fn = ACTIONS[act];
    if (fn) { e.preventDefault(); await fn(el); return; }
    const dns = el.closest('[data-dns]');
    if (dns) return;
  }
  if (e.target.dataset.close) closeSheet();
});

window.addEventListener('hashchange', render);

$('#themeBtn').onclick = () => {
  S.theme = S.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = S.theme;
  localStorage.setItem('winopt-theme', S.theme);
  $('#themeBtn').innerHTML = `<svg class="ic"><use href="#i-${S.theme === 'light' ? 'moon' : 'sun'}"/></svg>`;
};

$('#adminBtn').onclick = async () => {
  if (S.boot && S.boot.admin) { toast('当前已是管理员权限', 'ok'); return; }
  const r = await api('/api/elevate', {});
  toast(r.message || '已请求提权', r.ok ? 'ok' : 'err', 5000);
};

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeSheet();
  if ((e.ctrlKey || e.metaKey) && e.key === 'k') { e.preventDefault(); location.hash = '#/core'; }
});

(async function boot() {
  const q = new URLSearchParams(location.search);
  if (q.get('theme') === 'dark' || q.get('theme') === 'light') S.theme = q.get('theme');
  document.documentElement.dataset.theme = S.theme;
  $('#themeBtn').innerHTML = `<svg class="ic"><use href="#i-${S.theme === 'light' ? 'moon' : 'sun'}"/></svg>`;
  await loadToggles();
  await render();
})();
