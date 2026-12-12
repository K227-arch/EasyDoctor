import { useEffect, useState } from 'react';
import { PHOTOS } from '../assets/images/index.js';
import { usePageVisible, useReducedMotion } from '../hooks/motion.js';
import Picture from './Picture.jsx';

const INTERVAL_MS = 5000;

/* Each photo with the caption of the floating "Home visits" card. */
const SLIDES = [
  { photo: PHOTOS.homeVisit, title: 'Home visits', text: 'Care where you are' },
  { photo: PHOTOS.elderlyCare, title: 'Elderly care', text: 'Support at home', position: '50% 35%' },
  { photo: PHOTOS.woundDressing, title: 'Wound dressing', text: 'Nursing at home', position: '45% 50%' },
  { photo: PHOTOS.newbornCare, title: 'Newborn care', text: 'Postnatal visits', position: '50% 40%' },
  { photo: PHOTOS.injection, title: 'Medication', text: 'Given at home', position: '50% 40%' },
];

/*
 * The home page photo: the photos cross-fade every 5 seconds inside the same
 * rounded frame. It pauses while hovered or focused, while the tab is hidden,
 * and when paused with the button; it never plays for reduced-motion users.
 * The dots jump to a photo.
 */
export default function HeroSlideshow() {
  const reducedMotion = useReducedMotion();
  const pageVisible = usePageVisible();
  const [active, setActive] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [stopped, setStopped] = useState(false);

  const autoplay = !reducedMotion && !stopped;
  const playing = autoplay && pageVisible && !hovered && !focused;

  useEffect(() => {
    if (!playing) return undefined;
    // Restarts after every change, so a chosen photo also stays its full 5 seconds.
    const timer = window.setTimeout(() => setActive((i) => (i + 1) % SLIDES.length), INTERVAL_MS);
    return () => window.clearTimeout(timer);
  }, [playing, active]);

  const current = SLIDES[active];

  return (
    <figure
      className="hero-visual"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      // Keyboard focus only: a tap on a dot should not stop the slideshow.
      onFocus={(event) => { if (event.target.matches(':focus-visible')) setFocused(true); }}
      onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}
    >
      <div className="hero-stage">
        <div className="hero-slides">
          {SLIDES.map((slide, index) => (
            <div key={slide.title} className={`hero-slide${index === active ? ' is-active' : ''}`} aria-hidden={index !== active}>
              <Picture
                photo={slide.photo}
                className="hero-slide-img"
                style={slide.position ? { objectPosition: slide.position } : undefined}
                loading={index === 0 ? undefined : 'lazy'}
                fetchPriority={index === 0 ? 'high' : undefined}
              />
            </div>
          ))}
        </div>
        <div className="hero-badge hero-badge-top">
          <span className="hero-badge-icon"><i className="bi bi-shield-check" aria-hidden="true"></i></span>
          <span><strong>Verified</strong><small>Checked credentials</small></span>
        </div>
        <div className="hero-badge hero-badge-bottom" aria-hidden="true">
          <span className="hero-badge-icon"><i className="bi bi-house-heart" aria-hidden="true"></i></span>
          <span key={active} className="hero-badge-caption"><strong>{current.title}</strong><small>{current.text}</small></span>
        </div>
      </div>

      <div className="hero-dots">
        {SLIDES.map((slide, index) => (
          <button
            key={slide.title}
            type="button"
            className={`hero-dot${index === active ? ' is-active' : ''}`}
            aria-label={`Show photo ${index + 1} of ${SLIDES.length}: ${slide.title}`}
            aria-current={index === active ? 'true' : undefined}
            onClick={() => setActive(index)}
          >
            <span aria-hidden="true"></span>
          </button>
        ))}
        {!reducedMotion && (
          <button
            type="button"
            className="hero-dot-toggle"
            aria-label={stopped ? 'Play slideshow' : 'Pause slideshow'}
            onClick={() => setStopped((value) => !value)}
          >
            <i className={`bi ${stopped ? 'bi-play-fill' : 'bi-pause-fill'}`} aria-hidden="true"></i>
          </button>
        )}
      </div>
    </figure>
  );
}
