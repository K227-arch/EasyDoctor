import { useEffect, useRef, useState } from 'react';

const REDUCED_MOTION = '(prefers-reduced-motion: reduce)';

/** True while the visitor has asked their system for reduced motion. */
export function useReducedMotion() {
  const [reduced, setReduced] = useState(() => window.matchMedia(REDUCED_MOTION).matches);
  useEffect(() => {
    const query = window.matchMedia(REDUCED_MOTION);
    const update = () => setReduced(query.matches);
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);
  return reduced;
}

/** True while the browser tab is visible. */
export function usePageVisible() {
  const [visible, setVisible] = useState(() => !document.hidden);
  useEffect(() => {
    const update = () => setVisible(!document.hidden);
    document.addEventListener('visibilitychange', update);
    return () => document.removeEventListener('visibilitychange', update);
  }, []);
  return visible;
}

/*
 * One shared IntersectionObserver for every revealed element: it marks an
 * element visible the first time it scrolls into view, then stops watching it.
 */
let observer = null;
const callbacks = new WeakMap();

function sharedObserver() {
  if (!observer) {
    observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        callbacks.get(entry.target)?.();
        callbacks.delete(entry.target);
        observer.unobserve(entry.target);
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.12 });
  }
  return observer;
}

/**
 * A ref and a flag: the flag turns true once the element has scrolled into
 * view (once only). Without IntersectionObserver it is true straight away.
 */
export function useRevealOnce() {
  const ref = useRef(null);
  const [shown, setShown] = useState(() => typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    const element = ref.current;
    if (shown || !element) return undefined;
    callbacks.set(element, () => setShown(true));
    sharedObserver().observe(element);
    return () => {
      callbacks.delete(element);
      sharedObserver().unobserve(element);
    };
  }, [shown]);
  return [ref, shown];
}
