import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api, ApiError } from '../../api/client.js';
import AppLink from '../../components/AppLink.jsx';
import FormField, { FieldErrors, FormErrors, initialValues, Widget } from '../../components/FormField.jsx';
import LocationPicker from '../../components/LocationPicker.jsx';
import ProfessionalAvatar from '../../components/ProfessionalAvatar.jsx';
import usePageData, { useGoTo } from '../../hooks/usePageData.js';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';
import NotFoundPage from '../NotFoundPage.jsx';

/* A value from the map, cut to the field's maxlength as the browser would. */
function fit(field, value) {
  const max = Number(field.attrs.maxlength) || value.length;
  return value.slice(0, max);
}

function BookingFee({ data, field, value, onChange }) {
  return (
    <fieldset className="form-section">
      <legend className="form-section-title">Booking fee</legend>
      <div className="notice">
        <i className="bi bi-phone" aria-hidden="true"></i>
        <div>
          <p className="mb-1">
            To confirm your booking, you pay a <strong>{`booking fee of ${data.booking_fee_percent}% of the service price`}</strong> by MTN or Airtel Mobile Money. The amount for each service is shown in the list above.
          </p>
          <p className="mb-0">
            <strong>The booking fee is non-refundable.</strong>
            {` It is not returned if you cancel, if the professional declines or cancels, or if the visit does not take place. Your request is only sent to ${data.professional.first_name} once the fee is paid.`}
          </p>
        </div>
      </div>
      <div className="form-check">
        <Widget field={field} value={value} onChange={onChange} />
        <label className="form-check-label" htmlFor={field.id_for_label}>{field.label}</label>
        <FieldErrors field={field} id={`${field.id}_error`} />
      </div>
    </fieldset>
  );
}

/*
 * /patient/professionals/<pk>/request/, as patients/request_appointment.html:
 * choose a service and time, say where the visit is (the map fills in the
 * address and district) and, when booking payments are on, accept the
 * non-refundable booking fee. Django validates and acts on the form.
 */
export default function RequestAppointmentPage() {
  const { pk } = useParams();
  const apiUrl = `/api/patient/professionals/${pk}/request/`;
  const { data, setData, problem } = usePageData(apiUrl);
  const goTo = useGoTo();
  const [values, setValues] = useState(null);
  const [sending, setSending] = useState(false);

  // Each new form (first load, or returned with errors) shows its own values.
  useEffect(() => {
    if (data) setValues(initialValues(data.form));
  }, [data]);

  if (problem === 403) return <ForbiddenPage />;
  if (problem === 404) return <NotFoundPage />;

  const onChange = (name, value) => setValues((current) => ({ ...current, [name]: value }));
  const onPick = (picked) => setValues((current) => {
    const next = { ...current };
    for (const [name, value] of Object.entries(picked)) {
      if (data.form.fields[name]) next[name] = fit(data.form.fields[name], value);
    }
    return next;
  });

  const onSubmit = async (event) => {
    event.preventDefault();
    setSending(true);
    try {
      const result = await api(apiUrl, { method: 'POST', body: values });
      if (result.redirect) goTo(result.redirect);
      else goTo(result.next_url);
    } catch (error) {
      if (error instanceof ApiError && error.status === 400 && error.data) {
        setData(error.data);
        window.scrollTo(0, 0); // as after a page load with errors
      } else {
        setData((current) => ({
          ...current,
          form: { ...current.form, non_field_errors: ['Something went wrong. Please try again.'] },
        }));
      }
    } finally {
      setSending(false);
    }
  };

  const professional = data && data.professional;
  return (
    <PatientLayout
      active="professionals"
      title="Request an appointment | EasyDoctor"
      pageTitle="Request an appointment"
      heading="Request a home visit"
      intro={professional && (
        <p className="app-page-intro">
          <AppLink className="small-link" href={`/patient/professionals/${pk}/`}>
            <i className="bi bi-arrow-left" aria-hidden="true"></i>{` Back to ${professional.full_name}`}
          </AppLink>
        </p>
      )}
    >
      {data && values && (
        <div className="row g-4">
          <div className="col-xl-8">
            <form className="ed-card" method="post" noValidate onSubmit={onSubmit}>
              <FormErrors errors={data.form.non_field_errors} />
              {!data.has_open_slots && (
                <div className="notice">
                  <i className="bi bi-calendar2-x" aria-hidden="true"></i>
                  <p className="mb-0">{`${professional.full_name} has no open times right now. Please check back later.`}</p>
                </div>
              )}
              <fieldset className="form-section">
                <legend className="form-section-title">Visit</legend>
                <div className="row g-3">
                  <div className="col-md-6"><FormField field={data.form.fields.service} value={values.service} onChange={onChange} /></div>
                  <div className="col-md-6"><FormField field={data.form.fields.slot} value={values.slot} onChange={onChange} /></div>
                </div>
              </fieldset>
              <fieldset className="form-section">
                <legend className="form-section-title">Where and how to reach you</legend>
                <div className="row g-3">
                  <div className="col-12"><LocationPicker onPick={onPick} /></div>
                  <div className="col-12"><FormField field={data.form.fields.address} value={values.address} onChange={onChange} /></div>
                  <div className="col-md-6"><FormField field={data.form.fields.district} value={values.district} onChange={onChange} /></div>
                  <div className="col-md-6"><FormField field={data.form.fields.contact_number} value={values.contact_number} onChange={onChange} /></div>
                  <div className="col-12"><FormField field={data.form.fields.notes} value={values.notes} onChange={onChange} /></div>
                </div>
              </fieldset>
              {data.payments_enabled ? (
                <>
                  <BookingFee data={data} field={data.form.fields.accept_fee} value={values.accept_fee} onChange={onChange} />
                  <button type="submit" className="btn btn-ed-primary btn-lg" disabled={sending}>Pay booking fee and send request</button>
                </>
              ) : (
                <button type="submit" className="btn btn-ed-primary btn-lg" disabled={sending}>Send request</button>
              )}
            </form>
          </div>
          <div className="col-xl-4">
            <aside className="ed-card">
              <div className="profile-header mb-0">
                <ProfessionalAvatar pictureUrl={professional.profile_picture_url} initials={professional.initials} />
                <div>
                  <p className="professional-name mb-0">{professional.full_name}</p>
                  <p className="professional-title mb-0">{professional.professional_title}</p>
                </div>
              </div>
              <hr />
              <h2 className="card-title-ed">What happens next</h2>
              <ol className="steps-list">
                {data.payments_enabled && <li>You approve the booking fee on your phone with your mobile money PIN.</li>}
                <li>{`Your request is sent to ${professional.first_name} and shows as `}<strong>Pending</strong>.</li>
                <li>They accept or decline it. You will get a notification either way.</li>
                <li>You can cancel a pending or accepted request from My Appointments.</li>
              </ol>
            </aside>
          </div>
        </div>
      )}
    </PatientLayout>
  );
}
