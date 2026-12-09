import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// 版本号单一来源：hoyo_usm/__init__.py（pyproject 动态读取同一个值）
const initPy = readFileSync(fileURLToPath(new URL('../hoyo_usm/__init__.py', import.meta.url)), 'utf-8')
const version = initPy.match(/__version__\s*=\s*["']([^"']+)["']/)?.[1] ?? '0.0.0'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  define: {
    __APP_VERSION__: JSON.stringify(version),
  },
  build: {
    outDir: '../hoyo_usm/gui/dist',
    emptyOutDir: true,
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8788' },
  },
})
