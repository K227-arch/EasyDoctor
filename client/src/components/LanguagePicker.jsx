import { useState } from 'react';
import { useAuth } from '../auth/AuthContext.jsx';
import { LANG_LABELS } from '../i18n/TranslationContext.jsx';
import { getCookie } from '../api/client.js';

export default function LanguagePicker() {
  const { user, refresh } = useAuth();
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');

  if (!user) return null;

  const handleChange = async (event) => {
    const lang = event.target.value;
    setSaving(true);
    setMessage('');
    // Invalidate the localStorage cache for the old language so the new one is fetched fresh
    try {
      localStorage.removeItem('ed_translations_' + user.preferred_language);
    } catch { /* ignore */ }
    try {
      await fetch('/api/accounts/set-language/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken'),
        },
        credentials: 'same-origin',
        body: JSON.stringify({ preferred_language: lang }),
      });
      await refresh();
      setMessage('Language updated');
    } catch {
      setMessage('Could not save language.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="language-picker d-flex align-items-center gap-2">
      <i className="bi bi-translate text-muted-ed" aria-hidden="true"></i>
      <select
        className="form-select form-select-sm"
        value={user.preferred_language}
        onChange={handleChange}
        disabled={saving}
        aria-label="Preferred language"
        style={{width: 'auto', minWidth: '130px'}}
      >
        {Object.entries(LANG_LABELS).map(([code, label]) => (
          <option key={code} value={code}>{label}</option>
        ))}
      </select>
      {message && <span className="small text-muted-ed">{message}</span>}
    </div>
  );
}
