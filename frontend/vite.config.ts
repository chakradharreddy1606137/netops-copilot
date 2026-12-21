import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// The dev server proxies /api to the backend. Override the target when port
// 8000 is taken, e.g. in PowerShell:
//   $env:VITE_API_TARGET = 'http://localhost:8020'; npm run dev
// (or put VITE_API_TARGET=... in frontend/.env.local). Production builds are
// served by the backend itself, so this only affects `npm run dev`.
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), 'VITE_'), ...process.env }
  const target = env.VITE_API_TARGET || 'http://localhost:8000'
  return {
    plugins: [react()],
    server: {
      proxy: { '/api': { target, changeOrigin: true } },
    },
  }
})
