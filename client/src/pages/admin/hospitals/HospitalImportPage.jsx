import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, upload } from '../../../api/client.js';
import AdminLayout from '../../../layouts/AdminLayout.jsx';
import ForbiddenPage from '../../ForbiddenPage.jsx';
import { API_URL, HOSPITALS_URL, usePageData } from './common.jsx';

const IMPORT_URL = `${API_URL}import/`;
const TEMPLATE_URL = `${IMPORT_URL}template/`;

const ROW_STATUS = {
  valid: { label: 'Ready to import', tone: 'ed-status-success' },
  duplicate: { label: 'Skipped: duplicate', tone: 'ed-status-warning' },
  invalid: { label: 'Rejected: invalid', tone: 'ed-status-danger' },
};

function Counts({ result, done }) {
  const items = done
    ? [['Imported as Pending', result.imported, 'success'], ['Skipped (duplicates)', result.skipped, 'warning'], ['Rejected (invalid)', result.rejected, 'danger']]
    : [['Ready to import', result.valid, 'success'], ['Duplicates to skip', result.duplicates, 'warning'], ['Invalid rows', result.invalid, 'danger']];
  return (
    <div className="row g-3 mb-3">
      {items.map(([label, value, tone]) => (
        <div key={label} className="col-sm-4">
          <div className="ed-card text-center py-3">
            <div className={`fs-3 fw-semibold text-${tone}`}>{value}</div>
            <div className="small text-muted-ed">{label}</div>
          </div>
        </div>
      ))}
    </div>
  );
}

function RowsTable({ result, columns }) {
  const shown = ['name', 'facility_type', 'registration_number', 'district'];
  const label = (name) => (columns.find((c) => c.name === name) || { label: name }).label;
  return (
    <div className="table-responsive">
      <table className="table align-middle mb-0">
        <thead>
          <tr>
            <th scope="col">CSV row</th>
            {shown.map((name) => <th key={name} scope="col">{label(name)}</th>)}
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {result.rows.map((row) => {
            const status = ROW_STATUS[row.status];
            return (
              <tr key={row.row} className={row.status === 'invalid' ? 'table-danger' : undefined}>
                <th scope="row">{row.row}</th>
                {shown.map((name) => <td key={name}>{row.values[name] || <span className="text-muted-ed">–</span>}</td>)}
                <td>
                  <span className={`ed-status ${status.tone}`}>{row.hospital_id ? 'Imported' : status.label}</span>
                  {row.hospital_id && <Link className="small ms-2" to={`${HOSPITALS_URL}${row.hospital_id}/`}>Open</Link>}
                  {row.errors.length > 0 && (
                    <ul className="small mb-0 mt-1 ps-3">
                      {row.errors.map((error, index) => <li key={index}>{error}</li>)}
                    </ul>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* Save the server's failed-rows CSV (rejected rows and their errors) as a file. */
function downloadFailedRows(csvText) {
  const url = URL.createObjectURL(new Blob([csvText], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'easydoctor-hospitals-failed-rows.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/*
 * /administration/hospitals/import/: upload a CSV file, preview what would
 * happen to each row, then import the valid rows as Pending hospitals.
 * Django reads, checks and saves the file; this page only shows the result.
 */
export default function HospitalImportPage() {
  const [rules, , { forbidden }] = usePageData(TEMPLATE_URL, new URLSearchParams({ format: 'json' }));
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  if (forbidden) return <ForbiddenPage />;

  const reset = () => {
    setFile(null);
    setPreview(null);
    setResult(null);
    setError('');
    if (input.current) input.current.value = '';
  };

  const send = async (url, onDone) => {
    if (!file) {
      setError('Choose a CSV file first.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      onDone(await upload(url, { file }));
    } catch (problem) {
      setError(problem instanceof ApiError && problem.data && problem.data.detail ? problem.data.detail : 'The file could not be processed.');
    } finally {
      setBusy(false);
    }
  };

  const previewFile = (event) => {
    event.preventDefault();
    setResult(null);
    send(`${IMPORT_URL}preview/`, setPreview);
  };
  const importFile = () => {
    if (!window.confirm(`Import ${preview.valid} hospital${preview.valid === 1 ? '' : 's'} as Pending?`)) return;
    send(IMPORT_URL, (data) => { setResult(data); setPreview(null); });
  };

  return (
    <AdminLayout active="hospitals" title="Import hospitals | EasyDoctor administration" pageTitle="Hospitals"
                 heading="Import hospitals from CSV"
                 intro={<p className="app-page-intro">Imported hospitals are always saved as Pending, and existing hospitals are never changed. Approve each hospital on its own page.</p>}
                 actions={<Link className="btn btn-ed-outline" to={HOSPITALS_URL}><i className="bi bi-arrow-left" aria-hidden="true"></i> All hospitals</Link>}>
      {rules && (
        <div className="row g-4">
          <div className="col-xl-4 order-xl-2">
            <aside className="ed-card">
              <h2 className="card-title-ed">How to fill in the CSV</h2>
              <a className="btn btn-ed-outline btn-sm mb-3" href={TEMPLATE_URL} download>
                <i className="bi bi-download" aria-hidden="true"></i> Download CSV template
              </a>
              <ol className="small ps-3">
                <li>Download the CSV template.</li>
                <li>Open it in Excel or Google Sheets.</li>
                <li>Replace the example row with your hospitals' details, one hospital per row.</li>
                <li>Keep the column headers exactly as they are.</li>
                <li>Use one of the accepted facility types listed below.</li>
                <li>Save the file as <strong>CSV UTF-8</strong> (up to {rules.max_file_mb} MB and {rules.max_rows} rows).</li>
                <li>Upload the file here, check the preview, then import.</li>
              </ol>
              <p className="small text-muted-ed">An example row uploaded unchanged is rejected. In Excel, format the phone number column as Text first, or Excel drops the leading + or 0.</p>
              <p className="small mb-1"><strong>Columns</strong> (<span className="required-mark" aria-hidden="true">*</span> required, others optional):</p>
              <ul className="small ps-3">
                {rules.columns.map((c) => (
                  <li key={c.name}>
                    <code>{c.name}</code>{c.required && <span className="required-mark" aria-label="required">*</span>} – {c.label}
                    {rules.example && rules.example[c.name] && <span className="text-muted-ed">, e.g. {rules.example[c.name]}</span>}
                  </li>
                ))}
              </ul>
              <p className="small mb-1"><strong>Facility types</strong> (value or name):</p>
              <ul className="small ps-3 mb-3">
                {rules.facility_types.map((t) => <li key={t.value}><code>{t.value}</code> – {t.label}</li>)}
              </ul>
              <p className="small text-muted-ed mb-0">Leave the registration number blank if the facility has none; never make one up. A row with the same registration number, or the same name in the same district, as an existing hospital is skipped.</p>
            </aside>
          </div>

          <div className="col-xl-8 order-xl-1 d-grid gap-4 align-content-start">
            <form className="ed-card" onSubmit={previewFile} aria-labelledby="upload-heading">
              <h2 className="card-title-ed" id="upload-heading">1. Choose a file</h2>
              <div className="ed-field">
                <label className="form-label" htmlFor="csv-file">CSV file</label>
                <input ref={input} id="csv-file" className="form-control" type="file" accept=".csv,text/csv"
                       onChange={(event) => { setFile(event.target.files[0] || null); setPreview(null); setResult(null); setError(''); }} />
              </div>
              {error && <div className="alert alert-danger" role="alert"><i className="bi bi-exclamation-circle me-1" aria-hidden="true"></i>{error}</div>}
              <div className="d-flex gap-2">
                <button type="submit" className="btn btn-ed-primary" disabled={busy || !file}>
                  <i className="bi bi-eye" aria-hidden="true"></i> {busy && !preview ? 'Checking…' : 'Preview'}
                </button>
                {(file || result) && <button type="button" className="btn btn-ed-outline" onClick={reset}>Start again</button>}
              </div>
            </form>

            {preview && (
              <section className="ed-card" aria-labelledby="preview-heading">
                <h2 className="card-title-ed" id="preview-heading">2. Check the preview</h2>
                <p className="small text-muted-ed">{`${preview.total} row${preview.total === 1 ? '' : 's'} read. Nothing has been saved yet.`}</p>
                {preview.ignored_columns.length > 0 && (
                  <div className="alert alert-warning small" role="status">These columns are not used and will be ignored: {preview.ignored_columns.join(', ')}.</div>
                )}
                <Counts result={preview} done={false} />
                <RowsTable result={preview} columns={rules.columns} />
                <div className="d-flex gap-2 mt-3">
                  <button type="button" className="btn btn-ed-primary" disabled={busy || !preview.valid} onClick={importFile}>
                    <i className="bi bi-upload" aria-hidden="true"></i> {busy ? 'Importing…' : `Import ${preview.valid} valid row${preview.valid === 1 ? '' : 's'} as Pending`}
                  </button>
                </div>
                {!preview.valid && <p className="small text-muted-ed mt-2 mb-0">There is nothing to import. Correct the file and preview it again.</p>}
              </section>
            )}

            {result && (
              <section className="ed-card" aria-labelledby="result-heading">
                <h2 className="card-title-ed" id="result-heading">Import finished</h2>
                <p className="small text-muted-ed">{`${result.total} row${result.total === 1 ? '' : 's'} processed. Imported hospitals are Pending until an administrator approves them.`}</p>
                <Counts result={result} done />
                {result.failed_csv && (
                  <div className="alert alert-warning small d-flex flex-wrap align-items-center gap-2" role="status">
                    <span className="me-auto">{`${result.rejected} row${result.rejected === 1 ? ' was' : 's were'} rejected. Download them with their errors, correct them and upload the file again.`}</span>
                    <button type="button" className="btn btn-ed-outline btn-sm" onClick={() => downloadFailedRows(result.failed_csv)}>
                      <i className="bi bi-download" aria-hidden="true"></i> Download failed rows (CSV)
                    </button>
                  </div>
                )}
                <RowsTable result={result} columns={rules.columns} />
                <Link className="btn btn-ed-outline mt-3" to={`${HOSPITALS_URL}?status=pending`}>View pending hospitals</Link>
              </section>
            )}
          </div>
        </div>
      )}
    </AdminLayout>
  );
}
