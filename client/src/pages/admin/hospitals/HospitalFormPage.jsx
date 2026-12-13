import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, ApiError } from '../../../api/client.js';
import { initialValues } from '../../../components/FormField.jsx';
import AdminLayout from '../../../layouts/AdminLayout.jsx';
import ForbiddenPage from '../../ForbiddenPage.jsx';
import { API_URL, HOSPITALS_URL, HospitalFields, usePageData } from './common.jsx';

/*
 * /administration/hospitals/new/: add a hospital by hand. It is saved as
 * Pending; approving it is a separate decision on its page.
 */
export default function HospitalFormPage() {
  const navigate = useNavigate();
  const [data, setData, { forbidden }] = usePageData(`${API_URL}form/`);
  const [values, setValues] = useState({});
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    if (data) setValues((v) => ({ ...initialValues(data.form), ...v }));
  }, [data]);

  if (forbidden) return <ForbiddenPage />;

  const onChange = (name, value) => setValues((v) => ({ ...v, [name]: value }));
  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setProblem('');
    try {
      const created = await api(API_URL, { method: 'POST', body: values });
      navigate(`${HOSPITALS_URL}${created.id}/`, { state: { message: 'Hospital added. It is Pending until an administrator approves it.' } });
    } catch (error) {
      if (error instanceof ApiError && error.data && error.data.form) setData({ form: error.data.form });
      else setProblem(error.message || 'The hospital could not be saved.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <AdminLayout active="hospitals" title="Add hospital | EasyDoctor administration" pageTitle="Hospitals"
                 heading="Add a hospital"
                 intro={<p className="app-page-intro">New hospitals are saved as Pending. Professionals can only request affiliations with approved hospitals.</p>}
                 actions={<Link className="btn btn-ed-outline" to={HOSPITALS_URL}><i className="bi bi-arrow-left" aria-hidden="true"></i> All hospitals</Link>}>
      {data && (
        <form className="ed-card" onSubmit={submit} noValidate aria-label="Hospital details">
          {problem && <div className="alert alert-danger" role="alert">{problem}</div>}
          <HospitalFields form={data.form} values={values} onChange={onChange} />
          <div className="d-flex gap-2">
            <button type="submit" className="btn btn-ed-primary" disabled={saving}>
              <i className="bi bi-check-lg" aria-hidden="true"></i> {saving ? 'Saving…' : 'Save as Pending'}
            </button>
            <Link className="btn btn-ed-outline" to={HOSPITALS_URL}>Cancel</Link>
          </div>
        </form>
      )}
    </AdminLayout>
  );
}
