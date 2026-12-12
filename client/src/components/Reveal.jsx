import { useRevealOnce } from '../hooks/motion.js';

/*
 * Fades its content in and slides it up slightly the first time it scrolls
 * into view (CSS .reveal in easydoctor.css; no motion for reduced-motion
 * users). Renders `as` (default div) with the given props, so it can stand in
 * for an existing wrapper element without changing the layout.
 * `delay` (in ms) staggers cards in a row. variant="slide" slides in from
 * the side instead of rising.
 */
export default function Reveal({ as: Tag = 'div', className = '', variant = 'rise', delay = 0, style, children, ...props }) {
  const [ref, shown] = useRevealOnce();
  return (
    <Tag
      ref={ref}
      className={`reveal${variant === 'slide' ? ' reveal-slide' : ''}${shown ? ' is-visible' : ''}${className ? ` ${className}` : ''}`}
      style={delay ? { ...style, '--reveal-delay': `${delay}ms` } : style}
      {...props}
    >
      {children}
    </Tag>
  );
}
