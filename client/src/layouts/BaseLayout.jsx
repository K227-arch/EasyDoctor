import Chatbot from '../components/Chatbot.jsx';
import ComingSoonToast from '../components/ComingSoonToast.jsx';
import useDocumentTitle, { useBodyClass } from '../hooks/useDocumentTitle.js';

/*
 * templates/base.html: skip link, header, <main id="main-content">, footer
 * and the "coming soon" toast. The fonts, Bootstrap, Bootstrap Icons and
 * easydoctor.css are loaded by index.html and src/main.jsx.
 */
export default function BaseLayout({ title, bodyClass, navbar = null, footer = null, children }) {
  useDocumentTitle(title);
  useBodyClass(bodyClass);
  return (
    <>
      <a className="visually-hidden-focusable skip-link" href="#main-content">Skip to main content</a>
      {navbar}
      <main id="main-content">{children}</main>
      {footer}
      <ComingSoonToast />
      <Chatbot />
    </>
  );
}
