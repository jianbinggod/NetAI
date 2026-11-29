const cfg = (typeof window !== 'undefined' && window.__NETAI_CONFIG__) || {}

// 去掉末尾斜杠，避免拼接出 //
export const API_BASE = String(cfg.apiBase || '').replace(/\/+$/, '')

export function api(path) {
  return API_BASE + path
}
