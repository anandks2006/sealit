import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Built into Django's static dir; Django serves index.html at /app/.
export default defineConfig({
  plugins: [react()],
  base: '/static/app/',
  build: { outDir: '../static/app', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8767' } },
})
