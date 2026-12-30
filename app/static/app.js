const resultNode = document.querySelector('#result');
const badgeNode = document.querySelector('#result-badge');
const configNode = document.querySelector('#config-status');
const draftsNode = document.querySelector('#drafts');
const logsNode = document.querySelector('#logs');

async function getJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (response.status === 401) {
    window.location.href = '/login';
  }
  return { response, data };
}

async function loadConfig() {
  if (!configNode) return;
  const { data } = await getJson('/api/config');
  configNode.textContent = data.has_wechat_credentials
    ? `已发现公众号配置：${data.appid}，当前用户：${data.user}`
    : `未发现公众号配置，请填写项目根目录 .env。当前用户：${data.user}`;
}

async function loadDrafts() {
  if (!draftsNode) return;
  const { data } = await getJson('/api/drafts/local');
  if (!data.items.length) {
    draftsNode.innerHTML = '<p class="muted">暂无本地记录。</p>';
    return;
  }
  draftsNode.innerHTML = `<table><thead><tr><th>标题</th><th>作者</th><th>更新时间</th><th>media_id</th></tr></thead><tbody>${data.items.map(item =>
    `<tr><td>${escapeHtml(item.title)}</td><td>${escapeHtml(item.author)}</td><td>${item.update_time || '-'}</td><td>${escapeHtml(item.media_id)}</td></tr>`
  ).join('')}</tbody></table>`;
}

async function loadLogs() {
  if (!logsNode) return;
  const { data } = await getJson('/api/logs');
  if (!data.items.length) {
    logsNode.innerHTML = '<p class="muted">暂无接口调用记录。</p>';
    return;
  }
  logsNode.innerHTML = `<table><thead><tr><th>时间</th><th>操作</th><th>结果</th><th>错误</th></tr></thead><tbody>${data.items.map(item =>
    `<tr><td>${escapeHtml(item.created_at)}</td><td>${escapeHtml(item.operation)}</td><td>${item.success ? '成功' : '失败'}</td><td>${escapeHtml(item.error_message || '-')}</td></tr>`
  ).join('')}</tbody></table>`;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[character]));
}

const checkForm = document.querySelector('#check-form');
if (checkForm) {
  checkForm.addEventListener('submit', async event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = {
      offset: Number(form.get('offset') || 0),
      count: Number(form.get('count') || 1),
      no_content: form.get('no_content') ? 1 : 0,
    };
    badgeNode.textContent = '调用中';
    badgeNode.className = 'badge';
    resultNode.textContent = '正在请求微信接口...';
    try {
      const { data } = await getJson('/api/wechat/drafts/batchget', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      resultNode.textContent = JSON.stringify(data, null, 2);
      badgeNode.textContent = data.ok ? '成功' : '失败';
      badgeNode.className = `badge ${data.ok ? 'ok' : 'error'}`;
      if (data.ok) {
        await loadDrafts();
        await loadLogs();
      }
    } catch (error) {
      badgeNode.textContent = '请求失败';
      badgeNode.className = 'badge error';
      resultNode.textContent = String(error);
    }
  });
}

const refreshLocal = document.querySelector('#refresh-local');
if (refreshLocal) refreshLocal.addEventListener('click', loadDrafts);
const refreshLogs = document.querySelector('#refresh-logs');
if (refreshLogs) refreshLogs.addEventListener('click', loadLogs);

loadConfig();
loadDrafts();
loadLogs();

