import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { isReactPage } from './src/routes.js';

// The Django development server (python manage.py runserver). Another
// address can be given in DJANGO_URL, e.g. DJANGO_URL=http://127.0.0.1:8001.
// 127.0.0.1 rather than localhost: runserver listens on IPv4 only.
const DJANGO = process.env.DJANGO_URL || 'http://127.0.0.1:8080';

/*
 * Development: open http://localhost:5173. The browser only ever talks to
 * this one origin, so Django's session cookie and CSRF protection work
 * without CORS. Vite serves the React pages (src/routes.js) and passes
 * everything else to Django: the JSON API, static and media files, the
 * Django admin and every page not migrated to React yet.
 */
const toDjango = { target: DJANGO };
const pagesToDjango = {
  target: DJANGO,
  // A page React renders: let Vite answer with index.html instead.
  bypass(req) {
    const wantsHtml = req.method === 'GET' && (req.headers.accept || '').includes('text/html');
    if (wantsHtml && isReactPage(req.url)) return '/index.html';
    return undefined;
  },
};

export default defineConfig(({ command }) => ({
  plugins: [react()],
  // The production build is served by Django as static files (/static/client/).
  base: command === 'build' ? '/static/client/' : '/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // Keep the CSS exactly as written: re-minifying rounds values such as
    // Bootstrap's column widths (16.66666667% -> 16.6667%), which moves text
    // by a fraction of a pixel compared with the Django pages.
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
      // Chat photos, served by Django only to the two people in the chat.
      '/messaging': toDjango,
      // The Django admin only: a plain '/admin' key would also catch
      // /administration/... (keys are prefixes) and skip the React check below.
      '^/admin(/|$)': toDjango,
      '/accounts': pagesToDjango,
      '/patient': pagesToDjango,
      '/professional': pagesToDjango,
      '/administration': pagesToDjango,
      // The home page: React answers the page itself (see bypass above).
      '^/$': pagesToDjango,
    },
  },
}));
