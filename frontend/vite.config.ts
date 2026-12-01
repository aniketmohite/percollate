import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: the SPA and API share one origin (localhost:5173) through this proxy, so the session cookie is first-party.
// PERCOLLATE_API_URL overrides the backend target (used by the Playwright e2e run on separate ports).
declare const process: { env: Record<string, string | undefined> }   // Node global; avoids pulling Node types into the app build
const api = process.env.PERCOLLATE_API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': { target: api, changeOrigin: false } },
  },
  preview: { port: 4173, proxy: { '/api': { target: api } } },
})
