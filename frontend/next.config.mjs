import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const backendUrl = (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')

/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    unoptimized: true,
  },
  turbopack: {
    root: path.resolve(__dirname)
  },
  // The chat button is at the bottom right (spec 0005, AC-1), so the dev badge goes left.
  devIndicators: { position: 'bottom-left' },
  // Compression can hold back stream events, and gains nothing on localhost.
  compress: false,
  // One origin for the login cookies (spec 0014).
  async rewrites() {
    return [{ source: '/api/v1/:path*', destination: `${backendUrl}/api/v1/:path*` }]
  },
  experimental: {
    // Test case generation may take 20 minutes. The default is 30 seconds.
    proxyTimeout: 1_800_000,
    // A longer body is cut off without an error. FastAPI enforces its own limit.
    proxyClientMaxBodySize: '100mb',
  },
}

export default nextConfig
