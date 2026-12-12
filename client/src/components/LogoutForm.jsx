import { getCookie } from '../api/client.js';

/*
 * Logging out is a POST with the CSRF token, never a plain link, exactly as
 * in the templates: the form posts to Django's /accounts/logout/, which
 * ends the session and redirects to the home page with a message.
 */
export default function LogoutForm({ className, children }) {
  return (
    <form className={className} method="post" action="/accounts/logout/">
      <input type="hidden" name="csrfmiddlewaretoken" value={getCookie('csrftoken')} />
      {children}
    </form>
  );
}
