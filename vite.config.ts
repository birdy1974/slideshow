import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Accept the dynamic Arena preview host. The production container will be served
// behind the Synology host/reverse proxy and will use its own allow-list policy.
// The minute this process started reading sources, as a string the app can print. See
// src/buildStamp.ts for why the answer has to be visible on screen at all.
const BUILD_STAMP = new Date().toISOString().slice(0, 16).replace('T', ' ')

// Injected by a plugin rather than by `define`, because `define` does not reach the dev server's
// transforms: `vite serve` handed back the bare token and the app printed 'unbuilt' — in exactly the
// mode where someone is staring at a screen wondering whether the change has arrived yet.
const buildStamp = () => ({
  name: 'build-stamp',
  transform(code: string, id: string) {
    if (!id.endsWith('src/buildStamp.ts')) return null
    return { code: code.replaceAll('__BUILD__', JSON.stringify(BUILD_STAMP)), map: null }
  },
})

export default defineConfig({
  plugins: [react(), buildStamp()],
  server: {
    host: '0.0.0.0',
    allowedHosts: true,
    proxy: {
      // Browser code always uses relative URLs. In development Vite forwards
      // them to FastAPI; in Docker both API and SPA share port 8080.
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
