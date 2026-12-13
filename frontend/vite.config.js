import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const backend = process.env.PTSIM_BACKEND || 'http://127.0.0.1:8765'

// `npm run dev` proxies the API and WebSockets to the Python backend.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': backend,
      '/ws': { target: backend.replace('http', 'ws'), ws: true },
    },
  },
  build: { chunkSizeWarningLimit: 1500 },
})
