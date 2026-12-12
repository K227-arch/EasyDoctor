import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { initialValues, Widget } from '../../../components/FormField.jsx';
import AdminLayout from '../../../layouts/AdminLayout.jsx';
import ForbiddenPage from '../../ForbiddenPage.jsx';
import { API_URL, ApprovalStatus, HOSPITALS_URL, usePageData } from './common.jsx';

const FILTERS = ['q', 'district', 'facility_type', 'status'];
const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

function Pagination({ page, searchParams }) {
  if (page.num_pages <= 1) return null;
  const link = (number) => {
    const params = new URLSearchParams(searchParams);
    params.set('page', number);
    return `?${params}`;
  };
  return (
    <nav aria-label="Hospital pages">
      <ul className="pagination justify-content-center mt-4">
        {page.number > 1 && <li className="page-item"><Link className="page-link" to={link(page.number - 1)}>Previous</Link></li>}
        <li className="page-item disabled"><span className="page-link">{`Page ${page.number} of ${page.num_pages}`}</span></li>
        {page.number < page.num_pages && <li className="page-item"><Link className="page-link" to={link(page.number + 1)}>Next</Link></li>}
      </ul>
    </nav>
  );
}

/*
 * /administration/hospitals/: every hospital, with search and filters,
 * approval status and the number of affiliated professionals.
 */
export default function HospitalListPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [data, , { forbidden }] = usePageData(API_URL, searchParams);
  const [values, setValues] = useState({});

  useEffect(() => {
    if (data) setValues(initialValues(data.filters));
  }, [data]);

  if (forbidden) return <ForbiddenPage />;

  const onChange = (name, value) => setValues((v) => ({ ...v, [name]: value }));
  const submit = (event) => {
    event.preventDefault();
    const params = new URLSearchParams();
    for (const name of FILTERS) if (values[name]) params.set(name, values[name]);
    navigate(`${HOSPITALS_URL}${params.toString() ? `?${params}` : ''}`);
  };
  const filtered = FILTERS.some((name) => searchParams.get(name));
  const can = data ? data.can : {};

  const intro = data && (
    <p className="app-page-intro">
      {data.status_counts.map((s) => `${s.count} ${s.label.toLowerCase()}`).join(' · ')}.
      {' '}Approving a hospital is separate from verifying the professionals who work there.
    </p>
  );
  const actions = data && (
    <>
      {can.add_hospital && (
        <>
          <Link className="btn btn-ed-outline" to={`${HOSPITALS_URL}import/`}>
            <i className="bi bi-upload" aria-hidden="true"></i> Import CSV
          </Link>
          <Link className="btn btn-ed-primary" to={`${HOSPITALS_URL}new/`}>
            <i className="bi bi-plus-lg" aria-hidden="true"></i> Add hospital
          </Link>
        </>
      )}
    </>
  );

  return (
    <AdminLayout active="hospitals" title="Hospitals | EasyDoctor administration" pageTitle="Hospitals"
                 heading="Hospital management" intro={intro} actions={actions}>
      {data && (
        <>
          <form className="ed-card filter-panel" onSubmit={submit} role="search" aria-label="Filter hospitals">
            <datalist id="hospital-districts">
              {data.districts.map((d) => <option key={d} value={d} />)}
            </datalist>
            <div className="row g-3 align-items-end">
              {FILTERS.map((name) => {
                const field = data.filters.fields[name];
                const props = name === 'district' ? { ...field, attrs: { ...field.attrs, list: 'hospital-districts' } } : field;
                return (
                  <div key={name} className={name === 'q' ? 'col-lg-4' : 'col-sm-6 col-lg-2'}>
                    <label className="form-label" htmlFor={field.id_for_label}>{field.label}</label>
                    <Widget field={props} value={values[name]} onChange={onChange} />
                  </div>
                );
              })}
              <div className="col-lg-2 d-flex gap-2">
                <button type="submit" className="btn btn-ed-primary flex-grow-1"><i className="bi bi-search" aria-hidden="true"></i> Filter</button>
                {filtered && <Link className="btn btn-ed-outline" to={HOSPITALS_URL}>Clear</Link>}
              </div>
            </div>
          </form>

          <div className="ed-card p-0 mt-3">
            <div className="table-responsive">
              <table className="table table-hover align-middle mb-0">
                <thead>
                  <tr>
                    <th scope="col">Hospital</th><th scope="col">Facility type</th><th scope="col">District</th>
                    <th scope="col">Registration no.</th><th scope="col">Professionals</th><th scope="col">Status</th>
                    <th scope="col">Registered</th>
                  </tr>
                </thead>
                <tbody>
                  {data.page.results.map((h) => (
                    <tr key={h.id}>
                      <td><Link to={`${HOSPITALS_URL}${h.id}/`}>{h.name}</Link></td>
                      <td className="small">{h.facility_type.label}</td>
                      <td>{h.district}</td>
                      <td>{h.registration_number || '–'}</td>
                      <td>
                        {h.approved_professionals}
                        {h.pending_affiliations > 0 && <span className="small text-muted-ed">{` (+${h.pending_affiliations} pending)`}</span>}
                      </td>
                      <td><ApprovalStatus status={h.status} /></td>
                      <td className="small">{DATE.format(new Date(h.created_at))}</td>
                    </tr>
                  ))}
                  {!data.page.results.length && (
                    <tr><td colSpan="7"><div className="empty-inline"><i className="bi bi-hospital" aria-hidden="true"></i>No hospitals match these filters.</div></td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
          <Pagination page={data.page} searchParams={searchParams} />
        </>
      )}
    </AdminLayout>
  );
}
