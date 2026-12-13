import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api, ApiError } from '../api/client.js';
import FormField, { FormErrors, initialValues } from '../components/FormField.jsx';
import { useT } from '../i18n/TranslationContext.jsx';
import PublicLayout, { AuthCard } from '../layouts/PublicLayout.jsx';

/*
 * /accounts/login/ (accounts/login.html). The form comes from the API
 * (EmailLoginForm), and so do the errors. After logging in, the browser
 * goes where Django's LoginView would send it: a safe ?next=, otherwise
 * /accounts/dashboard/, which redirects each role to its dashboard.
 */
export default function LoginPage() {
  const { t } = useT();
  const [searchParams] = useSearchParams();
  const next = searchParams.get('next') || '';
  const [form, setForm] = useState(null);
  const [values, setValues] = useState({});
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    api('/api/auth/login/').then((data) => {
      if (data.redirect) {
        window.location.replace(data.redirect); // already signed in
        return;
      }
      setForm(data.form);
      setValues(initialValues(data.form));
    });
  }, []);

  const onChange = (name, value) => setValues((current) => ({ ...current, [name]: value }));

  const onSubmit = async (event) => {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    try {
      const data = await api('/api/auth/login/', {
        method: 'POST',
        body: { username: values.username, password: values.password, next },
      });
      window.location.assign(data.redirect);
    } catch (error) {
      if (error instanceof ApiError && error.status === 400 && error.data?.form) {
        // As the old page re-rendered: errors shown, email kept, password cleared.
        setForm(error.data.form);
        setValues(initialValues(error.data.form));
      }
      setSubmitting(false);
    }
  };

  return (
    <PublicLayout title="Log in | EasyDoctor">
      <AuthCard heading={t('Welcome back')} intro={<p className="auth-intro">{t('Log in to your EasyDoctor account.')}</p>}>
        {form && (
          <form method="post" noValidate onSubmit={onSubmit}>
            <FormErrors errors={form.non_field_errors} />
            <FormField field={form.fields.username} value={values.username} onChange={onChange} />
            <FormField field={form.fields.password} value={values.password} onChange={onChange} password />
            <div className="text-end mb-4">
              <a className="small-link" href="/accounts/password-reset/">{t('Forgot your password?')}</a>
            </div>
            {next && <input type="hidden" name="next" value={next} />}
            <button type="submit" className="btn btn-ed-primary btn-lg w-100">{t('Log in')}</button>
          </form>
        )}
        <p className="auth-footnote">{t('New to EasyDoctor?')} <a href="/accounts/register/">{t('Create an account')}</a></p>
      </AuthCard>
    </PublicLayout>
  );
}
