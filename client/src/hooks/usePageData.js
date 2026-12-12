import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError, loginUrl } from '../api/client.js';
import { isReactPage } from '../routes.js';

/*
 * Go to a URL the API gave: inside React when it is a React page, with a
 * full page load when it is still a Django page.
 */
export function useGoTo() {
  const navigate = useNavigate();
  return useCallback((url, options = {}) => {
    if (isReactPage(url)) navigate(url, options);
    else if (options.replace) window.location.replace(url);
    else window.location.assign(url);
  }, [navigate]);
}

/*
 * Load a page's data from the API, again whenever the URL changes, as the
 * old pages did on every load. Not signed in: to the login page. Not
 * allowed or not found: `problem` is 403 or 404 for the page to show.
 * An answer with `redirect` (e.g. "complete your profile first") is followed.
 */
export default function usePageData(path) {
  const location = useLocation();
  const navigate = useNavigate();
  const goTo = useGoTo();
  const [data, setData] = useState(null);
  const [problem, setProblem] = useState(null);

  useEffect(() => {
    let current = true;
    setProblem(null);
    api(path, { params: new URLSearchParams(location.search) })
      .then((result) => {
        if (!current) return;
        if (result && result.redirect) goTo(result.redirect, { replace: true });
        else setData(result);
      })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname + location.search), { replace: true });
        else if (error.status === 403 || error.status === 404) setProblem(error.status);
      });
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, location.key]);

  return { data, setData, problem };
}
