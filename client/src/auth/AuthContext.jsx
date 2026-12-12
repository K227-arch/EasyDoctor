import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api } from '../api/client.js';

/*
 * Who is signed in, the layout data for their role (unread notifications,
 * pending requests, admin sections...) and Django's flash messages.
 *
 * Loaded again whenever the page (path) changes, as the old pages computed
 * these on every page load; the messages shown are the ones waiting then.
 */
const AuthContext = createContext(null);

export const ROLES = {
  PATIENT: 'patient',
  PROFESSIONAL: 'healthcare_professional',
  ADMINISTRATOR: 'administrator',
};

export function AuthProvider({ children }) {
  const { pathname } = useLocation();
  const [state, setState] = useState({ loading: true, authenticated: false, user: null, shell: {} });
  const [messages, setMessages] = useState([]);

  const refresh = useCallback(async () => {
    try {
      const data = await api('/api/auth/me/');
      setState({ loading: false, authenticated: data.authenticated, user: data.user || null, shell: data.shell || {} });
      setMessages(data.messages || []);
    } catch {
      setState({ loading: false, authenticated: false, user: null, shell: {} });
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [pathname, refresh]);

  const dismissMessage = useCallback((index) => {
    setMessages((current) => current.filter((_, i) => i !== index));
  }, []);

  return (
    <AuthContext.Provider value={{ ...state, messages, dismissMessage, refresh }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
