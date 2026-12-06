import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The browser only ever calls /api on this dev server; Vite forwards it to FastAPI.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
