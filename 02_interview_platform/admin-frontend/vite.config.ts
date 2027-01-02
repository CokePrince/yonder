import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { participantFrame } from './tools/participant-frame.mjs'

export default defineConfig({
  plugins: [react(), participantFrame()],
  base: './',
  build: { rollupOptions: { input: ['index.html', 'login.html'] } },
  server: {
    host: '127.0.0.1',
    port: 5186,
    strictPort: true,
    watch: { ignored: ['**/test-results/**'] },
    proxy: {
      '/api': {
        target: process.env.API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
