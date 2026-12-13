import { useT } from '../i18n/TranslationContext.jsx';
import { LOGO_MARK } from '../assets/images/index.js';
import AppLink from './AppLink.jsx';

/* The public site footer, as partials/_footer.html. */
export default function Footer() {
  const { t } = useT();
  return (
    <footer className="site-footer">
      <div className="container">
        <div className="row g-4 g-lg-5">
          <div className="col-lg-4">
            <a className="brand brand-light mb-3" href="/">
              <img src={LOGO_MARK} alt="" width="36" height="36" />
              <span>EasyDoctor</span>
            </a>
            <p className="footer-text">
              {t('Trusted at-home healthcare in Uganda. We connect patients with verified healthcare professionals who bring quality care to the home.')}
            </p>
          </div>

          <div className="col-6 col-md-4 col-lg-2 offset-lg-1">
            <h2 className="footer-heading">{t('Explore')}</h2>
            <ul className="footer-links">
              <li><a href="/#top">{t('Home')}</a></li>
              <li><a href="/#about">{t('About')}</a></li>
              <li><a href="/#services">{t('Services')}</a></li>
              <li><a href="/#how-it-works">{t('How It Works')}</a></li>
            </ul>
          </div>

          <div className="col-6 col-md-4 col-lg-2">
            <h2 className="footer-heading">{t('Get started')}</h2>
            <ul className="footer-links">
              <li><a href="/#services">{t('Find Healthcare')}</a></li>
              <li><a className="" href="/accounts/register/professional/">{t('Join as a Professional')}</a></li>
              <li><AppLink className="" href="/accounts/login/">{t('Login')}</AppLink></li>
            </ul>
          </div>

          <div className="col-md-4 col-lg-3">
            <h2 className="footer-heading">{t('Contact')}</h2>
            {/* Placeholders: replace with EasyDoctor's real contact details once confirmed. */}
            <ul className="footer-contact">
              <li><i className="bi bi-telephone" aria-hidden="true"></i><span>Phone: <em>to be announced</em></span></li>
              <li><i className="bi bi-envelope" aria-hidden="true"></i><span>Email: <em>to be announced</em></span></li>
              <li><i className="bi bi-geo-alt" aria-hidden="true"></i><span>Address: <em>to be announced</em></span></li>
            </ul>
          </div>
        </div>

        <div className="footer-bottom">
          <p className="mb-0">&copy; {new Date().getFullYear()} EasyDoctor. All rights reserved.</p>
          <p className="mb-0">{t('Home healthcare, made simple.')}</p>
        </div>
      </div>
    </footer>
  );
}
