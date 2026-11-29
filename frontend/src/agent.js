const KEY = 'netai.agent'

export function loadAgentCfg() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}')
    return { enabled: Boolean(raw.enabled), url: raw.url || 'http://127.0.0.1:8787' }
  } catch (e) {
    return { enabled: false, url: 'http://127.0.0.1:8787' }
  }
}

export function saveAgentCfg(cfg) {
  try {
    localStorage.setItem(KEY, JSON.stringify(cfg))
  } catch (e) {
    /* 忽略 */
  }
}

export async function agentCall(base, path, body) {
  const root = String(base || '').replace(/\/+$/, '')
  let res
  try {
    res = await fetch(root + path, {
      method: body ? 'POST' : 'GET',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch (e) {
    throw new Error('本地代理未连接（' + root + '），请先在本机运行 netai_agent.py 或双击 start-agent.cmd')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || res.statusText)
  // 代理把设备侧错误放在 ok:false 里，HTTP 仍是 200，这里要主动抛
  if (data && data.ok === false) {
    const err = new Error(data.error || '设备返回错误')
    if (data.prompt) err.prompt = data.prompt
    throw err
  }
  return data
}
