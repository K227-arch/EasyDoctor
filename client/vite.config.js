import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { isReactPage } from './src/routes.js';

const DJANGO = process.env.DJANGO_URL || 'http://127.0.0.1:8080';

const toDjango = { target: DJANGO };
const pagesToDjango = {
  target: DJANGO,
  bypass(req) {
    const wantsHtml = req.method === 'GET' && (req.headers.accept || '').includes('text/html');
    if (wantsHtml && isReactPage(req.url)) return '/index.html';
    return undefined;
  },
};

export default defineConfig({
  plugins: [react()],
  // base '/' works for both Vercel and local dev.
  base: '/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    cssMinify: false,
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': toDjango,
      '/static': toDjango,
      '/media': toDjango,
      '/messaging': toDjango,
      '/admin': toDjango,
      '/accounts': pagesToDjango,
      '/patient': pagesToDjango,
      '/professional': pagesToDjango,
      '/administration': pagesToDjango,
      '^/$': pagesToDjango,
    },
  },
});
