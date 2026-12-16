'use client';

import { MotionConfig } from 'framer-motion';

/** Framer Motion animations follow the visitor's "reduce motion" system setting. */
export default function MotionProvider({ children }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}
