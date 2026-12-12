/*
 * Bootstrap 5.3.3's own JavaScript (not react-bootstrap), so the HTML,
 * classes and spacing stay exactly as in the Django templates.
 *
 * Importing 'bootstrap' (src/main.jsx) turns on its data API: clicks on
 * data-bs-toggle="collapse|dropdown|offcanvas" are handled at document
 * level and work after React re-renders. These hooks add what the data API
 * cannot do in a single-page app: dispose each component's instance when
 * React removes its element, and close the offcanvas menu when the page
 * changes without a full reload.
 */
import { useEffect } from 'react';
import { Collapse, Dropdown, Offcanvas } from 'bootstrap';

/** Dispose a Bootstrap component's instance when the element unmounts. */
function useDispose(ref, Component, options) {
  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    Component.getOrCreateInstance(element, options);
    return () => Component.getInstance(element)?.dispose();
    // options are read once, like the data-bs-* attributes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref, Component]);
}

/**
 * A collapse panel. `onChange(open)` reports when it has finished opening
 * or closing, so React can keep its own state (and the class names it
 * renders) the same as what Bootstrap did to the element.
 */
export function useCollapse(ref, onChange) {
  useDispose(ref, Collapse, { toggle: false });
  useEffect(() => {
    const element = ref.current;
    if (!element || !onChange) return undefined;
    const shown = (event) => event.target === element && onChange(true);
    const hidden = (event) => event.target === element && onChange(false);
    element.addEventListener('shown.bs.collapse', shown);
    element.addEventListener('hidden.bs.collapse', hidden);
    return () => {
      element.removeEventListener('shown.bs.collapse', shown);
      element.removeEventListener('hidden.bs.collapse', hidden);
    };
  }, [ref, onChange]);
}

export function showCollapse(element) {
  if (element) Collapse.getOrCreateInstance(element, { toggle: false }).show();
}

export function hideCollapse(element) {
  if (element) Collapse.getOrCreateInstance(element, { toggle: false }).hide();
}

/** The account menu dropdown (the toggle button's ref). */
export function useDropdown(ref) {
  useDispose(ref, Dropdown);
}

/** The dashboard sidebar (offcanvas below lg). Closed when `closeKey` (the URL) changes. */
export function useOffcanvas(ref, closeKey) {
  useDispose(ref, Offcanvas);
  useEffect(() => {
    const element = ref.current;
    if (element && element.classList.contains('show')) Offcanvas.getInstance(element)?.hide();
  }, [ref, closeKey]);
}
