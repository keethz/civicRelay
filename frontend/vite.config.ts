import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Page navigations (Accept: text/html) go to the SPA; API calls go to the backend.
const api = {
  target: 'http://localhost:8000',
  bypass: (req: { headers: { accept?: string } }) =>
    req.headers.accept?.includes('text/html') ? '/index.html' : undefined,
}

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/reports': api,
      '/work-orders': api,
      '/alerts': api,
      '/triage': api,
      '/uploads': api,
      '/health': api,
      '/accountability': api,
      '/impact': api,
      '/auth': api,
    },
  },
})
