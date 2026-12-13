/*
 * The site photographs. Each has a compressed WebP (what browsers load) and
 * the original file as a fallback for browsers without WebP. width and height
 * are the files' own pixel sizes, so the browser can reserve the space
 * before the image arrives (no layout shift).
 */
import babyOnePng from './baby_1.png';
import babyOneWebp from './baby_1.webp';
import babyTwoPng from './baby_2.png';
import babyTwoWebp from './baby_2.webp';
import elderlyPng from './elderly_care.png';
import elderlyWebp from './elderly_care.webp';
import heroJpg from './hero-home-visit.jpg';
import heroWebp from './hero-home-visit.webp';
import injectionPng from './injection.png';
import injectionWebp from './injection.webp';
import woundPng from './wound_dressing.png';
import woundWebp from './wound_dressing.webp';

export const PHOTOS = {
  homeVisit: {
    webp: heroWebp, fallback: heroJpg, width: 664, height: 577,
    alt: 'A healthcare professional in scrubs checks the blood pressure of a smiling older woman seated in a wheelchair at home.',
  },
  elderlyCare: {
    webp: elderlyWebp, fallback: elderlyPng, width: 616, height: 532,
    alt: 'Two nurses in blue scrubs care for a smiling older woman in bed at home: one holds her hand while the other checks her blood pressure.',
  },
  woundDressing: {
    webp: woundWebp, fallback: woundPng, width: 930, height: 547,
    alt: 'A healthcare professional in blue gloves wraps a bandage around a patient’s ankle and foot.',
  },
  newbornCare: {
    webp: babyOneWebp, fallback: babyOnePng, width: 670, height: 559,
    alt: 'A smiling health worker with a stethoscope looks after a baby in a yellow top.',
  },
  maternalCare: {
    webp: babyTwoWebp, fallback: babyTwoPng, width: 672, height: 568,
    alt: 'A doctor listens to a laughing baby’s chest with a stethoscope while the baby’s mother holds her.',
  },
  injection: {
    webp: injectionWebp, fallback: injectionPng, width: 444, height: 552,
    alt: 'A nurse practitioner in gloves prepares a patient’s arm for an injection, with a band tied above the elbow.',
  },
};

/*
 * The photo shown on a service category card, keyed by the category name in
 * lower case (as config/presentation.py keys the icons). Categories without
 * a photo keep their icon.
 */
const CATEGORY_PHOTOS = {
  'postpartum care': { ...PHOTOS.maternalCare, position: '50% 35%' },
  'elderly care and routine checkups': { ...PHOTOS.elderlyCare, position: '50% 40%' },
  'wound care and dressing': { ...PHOTOS.woundDressing, position: '50% 50%' },
  injections: { ...PHOTOS.injection, position: '50% 45%' },
  'chronic disease follow-up': { ...PHOTOS.homeVisit, position: '50% 30%' },
  'paediatric care': { ...PHOTOS.newbornCare, position: '50% 35%' },
  // The three below reuse a photo from another card, cropped differently and
  // never on the same grid row. Swap in a dedicated photo when one exists.
  'general consultations': { ...PHOTOS.maternalCare, position: '30% 20%' },
  'clinical procedures': { ...PHOTOS.woundDressing, position: '25% 60%' },
  'post-discharge reviews': { ...PHOTOS.elderlyCare, position: '70% 30%' },
};

export function categoryPhoto(name) {
  return CATEGORY_PHOTOS[name.toLowerCase()] || null;
}
