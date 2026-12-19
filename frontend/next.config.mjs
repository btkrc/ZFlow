const api = (process.env.ZFLOW_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/$/, '')
// 仅本机回环部署保留管理接口。远程部署交给服务端只读路由。
const local = !process.env.VERCEL && !process.env.ZFLOW_WEB_TOKEN && !process.env.ZFLOW_VIEW_PASSWORD &&
  /^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(api)
export default {
  devIndicators: false,
  env: { NEXT_PUBLIC_ZFLOW_READ_ONLY: local ? '0' : '1' },
  async rewrites() {
    return {beforeFiles: local ? [{source: '/api/v1/:path*',destination: api+'/api/v1/:path*'}] : []}
  }
}
