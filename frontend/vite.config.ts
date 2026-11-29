import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/reports': 'http://localhost:8000',
      '/work-orders': 'http://localhost:8000',
      '/alerts': 'http://localhost:8000',
      '/triage': 'http://localhost:8000',
      '/uploads': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '/accountability': 'http://localhost:8000',
      '/impact': 'http://localhost:8000',
      '/auth': 'http://localhost:8000',
    },
  },
})
