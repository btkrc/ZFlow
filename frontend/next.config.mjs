const api = (process.env.ZFLOW_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/$/, '')
export default {
  devIndicators: false,
  async rewrites() {
    return [{source: '/api/v1/:path*',destination: api+'/api/v1/:path*'}]
  }
}
