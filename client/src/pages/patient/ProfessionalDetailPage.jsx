import { Fragment } from 'react';
import { useParams } from 'react-router-dom';
import AppLink from '../../components/AppLink.jsx';
import ProfessionalAvatar from '../../components/ProfessionalAvatar.jsx';
import usePageData from '../../hooks/usePageData.js';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';
import NotFoundPage from '../NotFoundPage.jsx';

const ugx = (amount) => `UGX ${Number(amount).toLocaleString('en-US')}`;

function ServicePrices({ services }) {
  return (
    <ul className="service-price-list mb-3">
      {services.map((service) => (
        <li key={service.id}>
          <span>{service.name}</span>
          {service.price ? (
            <span className="text-end">
              <strong>{ugx(service.price)}</strong><br />
              <span className="text-muted-ed small">{`Booking fee ${ugx(service.booking_fee)}`}</span>
            </span>
          ) : (
            <span className="text-muted-ed small">Not available to book yet</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/*
 * /patient/professionals/<pk>/, as patients/professional_detail.html: the
 * professional's profile, the services they offer (with prices and booking
 * fees when booking payments are on) and their open times.
 */
export default function ProfessionalDetailPage() {
  const { pk } = useParams();
  const { data: p, problem } = usePageData(`/api/patient/professionals/${pk}/`);
  const requestUrl = `/patient/professionals/${pk}/request/`;

  if (problem === 403) return <ForbiddenPage />;
  if (problem === 404) return <NotFoundPage />;

  const years = p ? `${p.years_of_experience} year${p.years_of_experience === 1 ? '' : 's'}` : '';
  return (
    <PatientLayout
      active="professionals"
      title={`${p ? p.full_name : 'Professional profile'} | EasyDoctor`}
      pageTitle="Professional profile"
      heading={p ? p.full_name : ''}
      intro={(
        <p className="app-page-intro">
          <AppLink className="small-link" href="/patient/professionals/"><i className="bi bi-arrow-left" aria-hidden="true"></i> Back to professionals</AppLink>
        </p>
      )}
      actions={(
        <AppLink className="btn btn-ed-primary btn-lg" href={requestUrl}>
          <i className="bi bi-calendar2-plus" aria-hidden="true"></i> Request an appointment
        </AppLink>
      )}
    >
      {p && (
        <div className="row g-4">
          <div className="col-xl-8">
            <section className="ed-card mb-4" aria-labelledby="about-heading">
              <div className="profile-header">
                <ProfessionalAvatar pictureUrl={p.profile_picture_url} initials={p.initials} size="lg" />
                <div>
                  <p className="professional-title mb-1">{p.professional_title}</p>
                  <span className="ed-status ed-status-success">Verified by EasyDoctor</span>
                </div>
              </div>
              <h2 className="card-title-ed" id="about-heading">About</h2>
              {p.bio ? (
                <p className="profile-bio">
                  {p.bio.split('\n').map((line, index) => <Fragment key={index}>{index > 0 && <br />}{line}</Fragment>)}
                </p>
              ) : (
                <p className="text-muted-ed">This professional has not added a biography yet.</p>
              )}
              <dl className="detail-list">
                <div><dt>Qualification</dt><dd>{p.qualification}</dd></div>
                <div><dt>Experience</dt><dd>{years}</dd></div>
                <div><dt>District</dt><dd>{p.district}</dd></div>
                <div><dt>Practice</dt><dd>{p.practice_type}</dd></div>
              </dl>
            </section>

            {p.affiliations.length > 0 && (
              <section className="ed-card mb-4" aria-labelledby="hospital-heading">
                <h2 className="card-title-ed" id="hospital-heading">Hospital affiliation</h2>
                <ul className="affiliation-list">
                  {p.affiliations.map((a) => (
                    <li key={`${a.hospital}-${a.position}`}>
                      <i className="bi bi-hospital" aria-hidden="true"></i>
                      <div>
                        <strong>{a.hospital}</strong>
                        <span className="text-muted-ed">{`${a.facility_type}, ${a.district}`}</span>
                        <span>{a.department ? `${a.position}, ${a.department}` : a.position}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <section className="ed-card" aria-labelledby="services-heading">
              <h2 className="card-title-ed" id="services-heading">Services offered</h2>
              {p.payments_enabled && (
                <p className="text-muted-ed small">
                  Prices are per home visit. To confirm a booking you pay a <strong>{`non-refundable booking fee of ${p.booking_fee_percent}%`}</strong> of the price by mobile money when you request it.
                </p>
              )}
              {p.service_groups.map((group) => (
                <Fragment key={group.category}>
                  <h3 className="service-group-title">{group.category}</h3>
                  {p.payments_enabled ? (
                    <ServicePrices services={group.services} />
                  ) : (
                    <ul className="tag-list mb-3">
                      {group.services.map((service) => <li className="tag" key={service.id}>{service.name}</li>)}
                    </ul>
                  )}
                </Fragment>
              ))}
            </section>
          </div>

          <div className="col-xl-4">
            <section className="ed-card slots-card" aria-labelledby="slots-heading">
              <h2 className="card-title-ed" id="slots-heading">Available times</h2>
              <p className="text-muted-ed small">Times are in Kampala time (EAT).</p>
              {p.slots.length ? (
                <ul className="slot-list">
                  {p.slots.map((slot) => (
                    <li key={slot.id}>
                      <span>
                        <strong>{slot.date}</strong>
                        {` ${slot.start_time}–${slot.end_time}`}
                      </span>
                      <AppLink className="btn btn-ed-outline btn-sm" href={`${requestUrl}?slot=${slot.id}`}>
                        Request<span className="visually-hidden">{` ${slot.long_date} at ${slot.start_time}`}</span>
                      </AppLink>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mb-0">No open times right now. Please check back later.</p>
              )}
              <AppLink className="btn btn-ed-primary w-100 mt-3" href={requestUrl}>Request an appointment</AppLink>
            </section>
          </div>
        </div>
      )}
    </PatientLayout>
  );
}
