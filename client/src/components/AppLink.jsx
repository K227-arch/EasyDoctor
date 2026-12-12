import { Link } from 'react-router-dom';
import { isReactPage } from '../routes.js';

/*
 * A link that stays inside React when the target page is a React page
 * (src/routes.js) and is a normal full page link to a Django page otherwise.
 * Both render the same <a href="..."> markup.
 */
export default function AppLink({ href, children, ...props }) {
  if (isReactPage(href)) {
    return <Link to={href} {...props}>{children}</Link>;
  }
  return <a href={href} {...props}>{children}</a>;
}
