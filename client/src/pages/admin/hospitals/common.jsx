import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError, loginUrl } from '../../../api/client.js';
import FormField, { FormErrors } from '../../../components/FormField.jsx';

export const HOSPITALS_URL = '/administration/hospitals/';
export const API_URL = '/api/administration/hospitals/';

/* Status badge, as administration/_approval_status.html. */
export function ApprovalStatus({ status, prefix = '' }) {
  const tone = { approved: 'ed-status-success', pending: 'ed-status-warning', rejected: 'ed-status-danger' }[status.value] || '';
  return <span className={`ed-status ${tone}`}>{prefix}{status.label}</span>;
}

/*
 * Load JSON for a page. 401 goes to the login page and 403 shows the
 * "access denied" page, as the other React pages do. Returns
 * [data, setData, {forbidden, notFound, reload}].
 */
export function usePageData(path, params) {
  const location = useLocation();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [state, setState] = useState({ forbidden: false, notFound: false });
  const [version, setVersion] = useState(0);
  const query = params ? params.toString() : '';

  useEffect(() => {
    let current = true;
    api(path, { params: query ? new URLSearchParams(query) : undefined })
      .then((result) => { if (current) setData(result); })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname + location.search), { replace: true });
        if (error.status === 403) setState({ forbidden: true, notFound: false });
        if (error.status === 404) setState({ forbidden: false, notFound: true });
      });
    return () => { current = false; };
    // location is only read for the login redirect
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, query, version]);

  const reload = useCallback(() => setVersion((n) => n + 1), []);
  return [data, setData, { ...state, reload }];
}

/* The hospital form fields (administration.forms.HospitalForm), grouped as on paper. */
export function HospitalFields({ form, values, onChange }) {
  const f = form.fields;
  const field = (name) => <FormField field={f[name]} value={values[name]} onChange={onChange} />;
  return (
    <>
      <FormErrors errors={form.non_field_errors} />
      <fieldset className="form-section">
        <legend className="form-section-title">Facility</legend>
        <div className="row g-3">
          <div className="col-12">{field('name')}</div>
          <div className="col-sm-6">{field('facility_type')}</div>
          <div className="col-sm-6">{field('registration_number')}</div>
        </div>
      </fieldset>
      <fieldset className="form-section">
        <legend className="form-section-title">Location</legend>
        <div className="row g-3">
          <div className="col-sm-6">{field('district')}</div>
          <div className="col-sm-6">{field('address')}</div>
          <div className="col-sm-6">{field('latitude')}</div>
          <div className="col-sm-6">{field('longitude')}</div>
        </div>
      </fieldset>
      <fieldset className="form-section">
        <legend className="form-section-title">Contact</legend>
        <div className="row g-3">
          <div className="col-sm-6">{field('phone_number')}</div>
          <div className="col-sm-6">{field('email')}</div>
          <div className="col-12">{field('website')}</div>
        </div>
      </fieldset>
      <fieldset className="form-section">
        <legend className="form-section-title">About</legend>
        {field('description')}
      </fieldset>
    </>
  );
}
