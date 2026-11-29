// 运行时配置：部署后可直接改这个文件，无需重新构建。
// apiBase 留空 = 走同源（由 nginx 反向代理 /api 到后端）
// 填完整地址 = 前后端真正分离，前端直接跨域调用后端
window.__NETAI_CONFIG__ = {
  apiBase: ""
}
