import { useEffect } from 'react';

/** The page's <title>, as the {% block title %} of each template. */
export default function useDocumentTitle(title) {
  useEffect(() => {
    document.title = title;
  }, [title]);
}

/** A class on <body>, as the {% block body_class %} of a template. */
export function useBodyClass(className) {
  useEffect(() => {
    if (!className) return undefined;
    document.body.classList.add(className);
    return () => document.body.classList.remove(className);
  }, [className]);
}
