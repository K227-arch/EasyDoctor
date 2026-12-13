// The same styles as templates/base.html, in the same order: Bootstrap
// 5.3.3, Bootstrap Icons 1.11.3, then the EasyDoctor design system, imported
// unchanged from the Django static folder (one shared file, not a copy).
import 'bootstrap/dist/css/bootstrap.min.css';
import 'bootstrap-icons/font/bootstrap-icons.min.css';
import './styles/easydoctor.css';
// Bootstrap's own JavaScript; importing it turns on its data-bs-* handlers.
import 'bootstrap';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App.jsx';
import { AuthProvider } from './auth/AuthContext.jsx';
import { TranslationProvider } from './i18n/TranslationContext.jsx';
import { startKeepAlive } from './utils/keepAlive.js';

// Ping the Render backend every 14 minutes to prevent free-tier sleep.
startKeepAlive();

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <TranslationProvider>
          <App />
        </TranslationProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
