import { useEffect, useRef } from 'react';
import { Toast } from 'bootstrap';

/*
 * partials/_coming_soon_toast.html with main.js initComingSoonLinks: a click
 * on any link with data-coming-soon="<feature>" shows "<feature> will be
 * available soon." instead of jumping to the top of the page.
 */
export default function ComingSoonToast() {
  const element = useRef(null);
  const message = useRef(null);

  useEffect(() => {
    const toast = Toast.getOrCreateInstance(element.current, { delay: 4000 });
    const onClick = (event) => {
      const link = event.target.closest('[data-coming-soon]');
      if (!link) return;
      event.preventDefault();
      message.current.textContent = `${link.dataset.comingSoon} will be available soon.`;
      toast.show();
    };
    document.addEventListener('click', onClick);
    return () => {
      document.removeEventListener('click', onClick);
      toast.dispose();
    };
  }, []);

  return (
    <div className="toast-container position-fixed bottom-0 end-0 p-3">
      <div id="comingSoonToast" className="toast ed-toast" role="status" aria-live="polite" aria-atomic="true" ref={element}>
        <div className="d-flex">
          <div className="toast-body">
            <i className="bi bi-hourglass-split me-2" aria-hidden="true"></i>
            <span data-toast-message ref={message}>This page is coming soon.</span>
          </div>
          <button type="button" className="btn-close me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
        </div>
      </div>
    </div>
  );
}
