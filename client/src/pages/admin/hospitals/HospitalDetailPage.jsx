import { useEffect, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { api, ApiError } from '../../../api/client.js';
import { initialValues } from '../../../components/FormField.jsx';
import AdminLayout from '../../../layouts/AdminLayout.jsx';
import ForbiddenPage from '../../ForbiddenPage.jsx';
import NotFoundPage from '../../NotFoundPage.jsx';
import { API_URL, ApprovalStatus, HOSPITALS_URL, HospitalFields, usePageData } from './common.jsx';

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
const MONTH = new Intl.DateTimeFormat('en-GB', { month: 'short', year: 'numeric' });
const STAMP = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });

function Details({ hospital: h }) {
  return (
    <dl className="detail-list">
      <div><dt>Facility type</dt><dd>{h.facility_type.label}</dd></div>
      <div><dt>Registration no.</dt><dd>{h.registration_number || 'Not given'}</dd></div>
      <div><dt>Email</dt><dd>{h.email}</dd></div>
      <div><dt>Phone</dt><dd>{h.phone_number}</dd></div>
      <div><dt>Website</dt><dd>{h.website ? <a href={h.website} target="_blank" rel="noopener noreferrer">{h.website}</a> : 'Not given'}</dd></div>
      <div><dt>Address</dt><dd>{`${h.address}, ${h.district}`}</dd></div>
      {h.latitude !== null && <div><dt>Coordinates</dt><dd>{`${h.latitude}, ${h.longitude}`}</dd></div>}
      <div><dt>Description</dt><dd style={{ whiteSpace: 'pre-line' }}>{h.description || '–'}</dd></div>
      <div><dt>Registered</dt><dd>{DATE.format(new Date(h.created_at))}</dd></div>
    </dl>
  );
}

/*
 * /administration/hospitals/<id>/: details, edit, approve or reject, the
 * professionals affiliated with it and the administrator activity.
 */
export default function HospitalDetailPage() {
  const { id } = useParams();
  const location = useLocation();
  const [hospital, setHospital, { forbidden, notFound }] = usePageData(`${API_URL}${id}/`);
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(location.state?.message ? { kind: 'success', text: location.state.message } : null);

  useEffect(() => {
    if (hospital && !editing) setValues(initialValues(hospital.form));
  }, [hospital, editing]);

  if (forbidden) return <ForbiddenPage />;
  if (notFound) return <NotFoundPage />;

  const onChange = (name, value) => setValues((v) => ({ ...v, [name]: value }));

  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      setHospital(await api(`${API_URL}${id}/`, { method: 'PUT', body: values }));
      setEditing(false);
      setNotice({ kind: 'success', text: 'Hospital details saved. The approval status did not change.' });
    } catch (error) {
      if (error instanceof ApiError && error.data && error.data.form) setHospital(error.data);
      else setNotice({ kind: 'danger', text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const review = async (action) => {
    const verb = action === 'approve' ? 'approve' : 'reject';
    if (!window.confirm(`Are you sure you want to ${verb} ${hospital.name}?`)) return;
    setBusy(true);
    try {
      setHospital(await api(`${API_URL}${id}/review/`, { method: 'POST', body: { action } }));
      setNotice({ kind: 'success', text: `${hospital.name} has been ${verb === 'approve' ? 'approved' : 'rejected'}.` });
    } catch (error) {
      setNotice({ kind: 'danger', text: (error.data && error.data.detail) || error.message });
    } finally {
      setBusy(false);
    }
  };

  const can = hospital ? hospital.can : {};
  const status = hospital ? hospital.status.value : '';
  const intro = hospital && (
    <p className="app-page-intro">
      {`${hospital.facility_type.label} · ${hospital.district} · `}<ApprovalStatus status={hospital.status} />
    </p>
  );

  return (
    <AdminLayout active="hospitals" title={`${hospital ? hospital.name : 'Hospital'} | EasyDoctor administration`}
                 pageTitle="Hospitals" heading={hospital ? hospital.name : 'Hospital'} intro={intro}
                 actions={<Link className="btn btn-ed-outline" to={HOSPITALS_URL}><i className="bi bi-arrow-left" aria-hidden="true"></i> All hospitals</Link>}>
      {notice && (
        <div className={`alert alert-${notice.kind} alert-dismissible`} role={notice.kind === 'danger' ? 'alert' : 'status'}>
          {notice.text}
          <button type="button" className="btn-close" aria-label="Close" onClick={() => setNotice(null)}></button>
        </div>
      )}
      {hospital && (
        <div className="row g-4">
          <div className="col-xl-8 d-grid gap-4 align-content-start">
            <section className="ed-card" aria-labelledby="hospital-heading">
              <div className="card-heading">
                <h2 className="card-title-ed mb-0" id="hospital-heading">{editing ? 'Edit hospital details' : 'Hospital registration'}</h2>
                {!editing && (
                  <div className="d-flex gap-2 flex-wrap">
                    {can.change_hospital && (
                      <button type="button" className="btn btn-ed-outline btn-sm" onClick={() => setEditing(true)}>
                        <i className="bi bi-pencil" aria-hidden="true"></i> Edit
                      </button>
                    )}
                    {can.review_hospital && status !== 'approved' && (
                      <button type="button" className="btn btn-ed-primary btn-sm" disabled={busy} onClick={() => review('approve')}>
                        <i className="bi bi-check-lg" aria-hidden="true"></i> Approve
                      </button>
                    )}
                    {can.review_hospital && status !== 'rejected' && (
                      <button type="button" className="btn btn-outline-danger btn-sm" disabled={busy} onClick={() => review('reject')}>
                        <i className="bi bi-x-lg" aria-hidden="true"></i> Reject
                      </button>
                    )}
                  </div>
                )}
              </div>
              {editing ? (
                <form onSubmit={save} noValidate>
                  <HospitalFields form={hospital.form} values={values} onChange={onChange} />
                  <div className="d-flex gap-2">
                    <button type="submit" className="btn btn-ed-primary" disabled={busy}><i className="bi bi-check-lg" aria-hidden="true"></i> Save changes</button>
                    <button type="button" className="btn btn-ed-outline" onClick={() => setEditing(false)}>Cancel</button>
                  </div>
                </form>
              ) : (
                <>
                  <Details hospital={hospital} />
                  <p className="form-text mt-3 mb-0">Affiliations can only be approved once the hospital is approved. A rejected hospital cannot take new affiliations. Approving a hospital never verifies the professionals who work there.</p>
                </>
              )}
            </section>

            <section className="ed-card" aria-labelledby="affiliations-heading">
              <h2 className="card-title-ed" id="affiliations-heading">
                Affiliated professionals <span className="small text-muted-ed">{`${hospital.approved_professionals} approved${hospital.pending_affiliations ? `, ${hospital.pending_affiliations} pending` : ''}`}</span>
              </h2>
              {hospital.affiliations.length ? (
                <div className="table-responsive">
                  <table className="table align-middle mb-0">
                    <thead><tr><th scope="col">Professional</th><th scope="col">Position</th><th scope="col">Since</th><th scope="col">Professional verified</th><th scope="col">Affiliation</th></tr></thead>
                    <tbody>
                      {hospital.affiliations.map((a) => (
                        <tr key={a.id}>
                          <td>{a.professional}<small className="d-block text-muted-ed">{a.professional_title}</small></td>
                          <td>{a.position}{a.department && <small className="d-block text-muted-ed">{a.department}</small>}</td>
                          <td className="small">{MONTH.format(new Date(a.start_date))}</td>
                          <td>{a.professional_verified ? <span className="ed-status ed-status-success">Verified</span> : <span className="ed-status">Not verified</span>}</td>
                          <td><ApprovalStatus status={a.status} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <p className="text-muted-ed small mb-0">No professionals have requested an affiliation with this hospital.</p>}
              {can.review_affiliation && hospital.pending_affiliations > 0 && (
                <a className="btn btn-ed-outline btn-sm mt-3" href="/administration/affiliations/">
                  <i className="bi bi-diagram-3" aria-hidden="true"></i> Review affiliation requests
                </a>
              )}
            </section>
          </div>
          <div className="col-xl-4">
            <section className="ed-card" aria-labelledby="history-heading">
              <h2 className="card-title-ed" id="history-heading">Administrator activity</h2>
              {hospital.history.length ? (
                <ul className="admin-history">
                  {hospital.history.map((entry, index) => (
                    <li key={index}>
                      <span className="admin-history-text">{entry.message}</span>
                      <span className="small text-muted-ed">{`${entry.user} · `}<time dateTime={entry.time}>{STAMP.format(new Date(entry.time))}</time></span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-muted-ed small mb-0">No administrator changes recorded.</p>}
            </section>
          </div>
        </div>
      )}
    </AdminLayout>
  );
}
