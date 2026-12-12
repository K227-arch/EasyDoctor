import { categoryPhoto } from '../assets/images/index.js';
import Picture from './Picture.jsx';

/*
 * The top of a service category card: the category's photo when it has one
 * (fixed height, cropped to fill, lazy-loaded), otherwise its icon tile.
 */
export default function CategoryMedia({ category }) {
  const photo = categoryPhoto(category.name);
  if (!photo) {
    return <span className="icon-tile"><i className={`bi ${category.icon}`} aria-hidden="true"></i></span>;
  }
  return (
    <div className="service-card-media">
      <Picture photo={photo} className="service-card-img" loading="lazy" style={{ objectPosition: photo.position }} />
    </div>
  );
}
