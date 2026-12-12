import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';

export const LANG_LABELS = {
  eng: 'English',
  ach: 'Acholi',
  lgg: 'Lugbara',
  lug: 'Luganda',
  nyn: 'Runyankole',
  teo: 'Ateso',
};

const UI_KEYS = [
  'Home', 'About', 'Services', 'How It Works', 'Login', 'Log out', 'Get Started',
  'My dashboard', 'Admin', 'EasyDoctor website', 'Open menu', 'Close menu', 'Notifications',
  'Overview', 'Find Healthcare', 'Find Professionals', 'My Appointments', 'My Profile',
  'Appointments', 'My Availability', 'My Services', 'Hospital Affiliations',
  'Users', 'Verification', 'Hospitals', 'Affiliations', 'Reports', 'Administration',
  'Upcoming visits', 'View all', 'No upcoming visits', 'Book a home visit',
  'Upcoming', 'Pending', 'Completed',
  'Home healthcare services', 'Mark all as read', 'All', 'Unread',
  'Explore', 'Get started', 'Contact',
  'Join as a Professional', 'Change password',
  'Trusted at-home healthcare in Uganda. We connect patients with verified healthcare professionals who bring quality care to the home.',
  'Home healthcare, made simple.',
];

const TranslationContext = createContext(null);
const STORAGE_PREFIX = 'ed_translations_';

export function TranslationProvider({ children }) {
  const { authenticated, user } = useAuth();
  const [translations, setTranslations] = useState({});
  const [loading, setLoading] = useState(false);

  const fetchTranslations = useCallback(async (lang) => {
    if (!lang || lang === 'eng') {
      setTranslations({});
      return;
    }
    // Check localStorage cache
    try {
      const cached = localStorage.getItem(STORAGE_PREFIX + lang);
      if (cached) {
        setTranslations(JSON.parse(cached));
        return;
      }
    } catch {
      // ignore
    }
    setLoading(true);
    try {
      const data = await api('/api/translate/', {
        params: { lang, keys: UI_KEYS.join(',') },
      });
      const result = data.translations || {};
      setTranslations(result);
      try {
        localStorage.setItem(STORAGE_PREFIX + lang, JSON.stringify(result));
      } catch {
        // ignore storage quota errors
      }
    } catch {
      setTranslations({});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!authenticated || !user) {
      setTranslations({});
      return;
    }
    fetchTranslations(user.preferred_language);
  }, [authenticated, user?.preferred_language, fetchTranslations]);

  const t = useCallback((key) => {
    if (!key) return key;
    const lang = user?.preferred_language;
    if (!lang || lang === 'eng') return key;
    return translations[key] ?? key;
  }, [translations, user?.preferred_language]);

  return (
    <TranslationContext.Provider value={{ t, loading, translations }}>
      {children}
    </TranslationContext.Provider>
  );
}

export function useT() {
  return useContext(TranslationContext);
}
