import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

function resolveApiTarget(): string {
  if (process.env.VITE_API_TARGET) return process.env.VITE_API_TARGET
  const runtimeFile = path.resolve(fileURLToPath(new URL('../server/data/runtime.json', import.meta.url)))
  try {
    if (fs.existsSync(runtimeFile)) {
      const runtime = JSON.parse(fs.readFileSync(runtimeFile, 'utf-8')) as { port?: number }
      if (runtime.port) return `http://127.0.0.1:${runtime.port}`
    }
  } catch {
    // 运行期文件损坏时退回默认端口
  }
  return 'http://127.0.0.1:8000'
}

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: resolveApiTarget(),
        changeOrigin: true,
      },
    },
  },
})
