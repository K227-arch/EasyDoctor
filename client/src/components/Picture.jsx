/*
 * A photo from assets/images: the WebP for browsers that support it, the
 * original file otherwise. width and height reserve the space before it loads.
 * Pass loading="lazy" for photos below the first screen.
 */
export default function Picture({ photo, className, alt = photo.alt, loading, fetchPriority, style }) {
  return (
    <picture>
      <source type="image/webp" srcSet={photo.webp} />
      <img
        src={photo.fallback}
        width={photo.width}
        height={photo.height}
        alt={alt}
        className={className}
        loading={loading}
        decoding="async"
        fetchPriority={fetchPriority}
        style={style}
      />
    </picture>
  );
}
