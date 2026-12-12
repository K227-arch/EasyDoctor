import { useEffect, useState } from 'react';
import { PHOTOS } from '../assets/images/index.js';
import { usePageVisible, useReducedMotion } from '../hooks/motion.js';
import Picture from './Picture.jsx';

const INTERVAL_MS = 5000;

/*
 * The background photos, each with its caption and the crop that keeps the
 * people's faces in view on the photo's visible (right-hand) side.
 */
const SLIDES = [
  { photo: PHOTOS.homeVisit, title: 'Home visits', text: 'Care where you are', position: '75% 30%' },
  { photo: PHOTOS.elderlyCare, title: 'Elderly care', text: 'Support at home', position: '60% 35%' },
  { photo: PHOTOS.woundDressing, title: 'Home nursing', text: 'Wound dressing', position: '60% 50%' },
  { photo: PHOTOS.newbornCare, title: 'Newborn care', text: 'Postnatal visits', position: '70% 30%' },
  { photo: PHOTOS.maternalCare, title: 'Newborn care', text: 'Breastfeeding support', position: '65% 30%' },
  { photo: PHOTOS.injection, title: 'Medication', text: 'Given at home', position: '50% 30%' },
];

/*
 * The home page hero: one rounded section with its photos as a full-bleed
 * background, cross-fading every 5 seconds under a dark navy overlay that
 * keeps the white text readable. `children` is a function given the current
 * slide's caption ({ title, text, key }), shown under the hero's buttons.
 * Pauses while hovered (or keyboard-focused), while the tab is hidden, or
 * with the pause button; reduced-motion visitors see the first
 * photo only. The photos are decorative: the hero's text says it all.
 * Only the first photo loads with the page; each other one is fetched
 * shortly before its turn.
 */
export default function HeroCarousel({ id, labelledBy, children }) {
  const reducedMotion = useReducedMotion();
  const pageVisible = usePageVisible();
  const [active, setActive] = useState(0);
  const [mounted, setMounted] = useState(() => new Set([0]));
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [stopped, setStopped] = useState(false);

  const playing = !reducedMotion && !stopped && pageVisible && !hovered && !focused;

  useEffect(() => {
    if (!playing) return undefined;
    // Restarts after every change, so a chosen photo also stays its full 5 seconds.
    const timer = window.setTimeout(() => setActive((i) => (i + 1) % SLIDES.length), INTERVAL_MS);
    return () => window.clearTimeout(timer);
  }, [playing, active]);

  // Fetch the current photo and the next one ahead of its turn.
  useEffect(() => {
    if (reducedMotion) return;
    setMounted((current) => {
      const next = (active + 1) % SLIDES.length;
      if (current.has(active) && current.has(next)) return current;
      return new Set([...current, active, next]);
    });
  }, [active, reducedMotion]);

  const shown = reducedMotion ? 0 : active;
  const current = SLIDES[shown];

  return (
    <section
      className="hero hero--photo"
      id={id}
      aria-labelledby={labelledBy}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      // Keyboard focus only: a tap on a dot should not stop the carousel.
      onFocus={(event) => { if (event.target.matches(':focus-visible')) setFocused(true); }}
      onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}
    >
      <div className="hero-bg" aria-hidden="true">
        {SLIDES.map((slide, index) => (
          (index === 0 || (!reducedMotion && mounted.has(index))) && (
            <div key={index} className={`hero-bg-slide${index === shown ? ' is-active' : ''}`}>
              <Picture
                photo={slide.photo}
                alt=""
                className="hero-bg-img"
                style={{ objectPosition: slide.position }}
                loading={index === 0 ? undefined : 'lazy'}
                fetchPriority={index === 0 ? 'high' : undefined}
              />
            </div>
          )
        ))}
      </div>

      {children({ title: current.title, text: current.text, key: shown })}

      <div className="hero-controls">
        <div className="container hero-controls-inner">
          {!reducedMotion ? (
            <div className="hero-dots">
              {SLIDES.map((slide, index) => (
                <button
                  key={index}
                  type="button"
                  className={`hero-dot${index === active ? ' is-active' : ''}`}
                  aria-label={`Show photo ${index + 1} of ${SLIDES.length}: ${slide.title}, ${slide.text}`}
                  aria-current={index === active ? 'true' : undefined}
                  onClick={() => setActive(index)}
                >
                  <span aria-hidden="true"></span>
                </button>
              ))}
              <button
                type="button"
                className="hero-dot-toggle"
                aria-label={stopped ? 'Play photos' : 'Pause photos'}
                onClick={() => setStopped((value) => !value)}
              >
                <i className={`bi ${stopped ? 'bi-play-fill' : 'bi-pause-fill'}`} aria-hidden="true"></i>
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}
