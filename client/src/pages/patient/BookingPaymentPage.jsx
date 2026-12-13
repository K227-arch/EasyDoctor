                                                          import { useEffect, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../../api/client.js';
import usePageData, { useGoTo } from '../../hooks/usePageData.js';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';
import NotFoundPage from '../NotFoundPage.jsx';

const ugx = (amount) => `UGX ${Number(amount).toLocaleString('en-US')}`;
const CHECK_EVERY_MS = 4000;
const CHECK_AFTER_TIME_UP_MS = 1000; // once time is up, so the page moves on promptly

/* Help line for payment problems, as partials/_payment_support.html. */
function PaymentSupport({ support, reference }) {
  const quote = reference && <> and quote reference <strong>{reference}</strong></>;
  return (
    <p className="text-muted-ed small mb-0">
      {'Need help with a payment? Contact EasyDoctor support'}
      {support.phone && <> on <a href={`tel:${support.phone}`}>{support.phone}</a></>}
      {support.phone && support.email && ' or'}
      {support.email && <> at <a href={`mailto:${support.email}`}>{support.email}</a></>}
      {quote}.
    </p>
  );
}

function formatLeft(seconds) {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${rest < 10 ? '0' : ''}${rest}`;
}

/*
 * /patient/payments/<reference>/, as patients/booking_payment.html: the
 * patient approves the booking fee on their phone. The page asks the API
 * every few seconds; paid goes on to My Appointments, failed (declined,
 * or not approved within the time limit) goes back to the booking form.
 */
export default function BookingPaymentPage() {
  const { reference } = useParams();
  const apiUrl = `/api/patient/payments/${reference}/`;
  const { data, setData, problem } = usePageData(apiUrl);
  const goTo = useGoTo();
  const deadline = useRef(null);
  const [secondsLeft, setSecondsLeft] = useState(null);

  // Follow the payment's outcome; while waiting, check again soon.
  useEffect(() => {
    if (!data) return undefined;
    if ((data.state === 'paid' || data.state === 'failed') && data.next_url) {
      goTo(data.next_url, { replace: true });
      return undefined;
    }
    if (data.state !== 'waiting') return undefined;
    deadline.current = Date.now() + (data.seconds_left || 0) * 1000;
    const timeUp = Date.now() >= deadline.current;
    const timer = window.setTimeout(() => {
      api(apiUrl).then(setData).catch(() => setData({ ...data })); // try again on a network error
    }, timeUp ? CHECK_AFTER_TIME_UP_MS : CHECK_EVERY_MS);
    return () => window.clearTimeout(timer);
  }, [data, apiUrl, goTo, setData]);

  // The countdown, once a second; at zero, ask straight away.
  useEffect(() => {
    if (!data || data.state !== 'waiting') return undefined;
    const tick = () => {
      const left = Math.max(0, Math.round((deadline.current - Date.now()) / 1000));
      setSecondsLeft(left);
      return left;
    };
    tick();
    const ticker = window.setInterval(() => {
      if (tick() === 0) {
        window.clearInterval(ticker);
        api(apiUrl).then(setData).catch(() => {});
      }
    }, 1000);
    return () => window.clearInterval(ticker);
  }, [data, apiUrl, setData]);

  if (problem === 403) return <ForbiddenPage />;
  if (problem === 404) return <NotFoundPage />;

  const waiting = data && data.state === 'waiting';
  const unbooked = data && data.state === 'paid_unbooked';
  return (
    <PatientLayout active="professionals" title="Booking fee | EasyDoctor" pageTitle="Booking fee" heading="Confirm your booking">
      {data && (
        <div className="row g-4">
          <div className="col-xl-8">
            <div className="ed-card">
              {waiting && (
                <div className="d-flex align-items-center gap-3 mb-3">
                  <div className="spinner-border text-secondary" role="status" aria-hidden="true"></div>
                  <h2 className="card-title-ed mb-0">Approve the payment on your phone</h2>
                </div>
              )}
              {unbooked && (
                <h2 className="card-title-ed"><i className="bi bi-exclamation-triangle" aria-hidden="true"></i> Payment received, booking not made</h2>
              )}

              <p role="status" aria-live="polite">{data.message}</p>

              {waiting && (
                <div>
                  <p className="mb-2"><strong>{'Time left to approve: '}<span>{formatLeft(secondsLeft ?? data.seconds_left ?? 0)}</span></strong></p>
                  <p className="text-muted-ed small">No request on your phone yet? Make sure it is on and has network, and that this number is registered for MTN MoMo or Airtel Money. If it is not approved within a minute, the payment fails and you can try again.</p>
                </div>
              )}
              {unbooked && (
                <div>
                  <hr />
                  <PaymentSupport support={data.support} reference={data.reference} />
                </div>
              )}
            </div>
          </div>
          <div className="col-xl-4">
            <aside className="ed-card">
              <h2 className="card-title-ed">Booking</h2>
              <dl className="mb-0">
                <dt>Professional</dt><dd>{data.professional}</dd>
                <dt>Service</dt><dd>{data.service}</dd>
                <dt>Time</dt><dd>{data.when}</dd>
                <dt>Booking fee</dt><dd>{`${ugx(data.amount)} (${data.fee_percent}% of ${ugx(data.service_price)}), non-refundable`}</dd>
                <dt>Payment reference</dt><dd>{data.reference}</dd>
              </dl>
            </aside>
          </div>
        </div>
      )}
    </PatientLayout>
  );
}
