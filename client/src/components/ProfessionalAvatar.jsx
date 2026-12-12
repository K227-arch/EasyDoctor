/* Profile photo, or initials when there is none (patients/_professional_avatar.html). */
export default function ProfessionalAvatar({ pictureUrl, initials, size = 'md' }) {
  if (pictureUrl) {
    return <img className={`avatar avatar-${size}`} src={pictureUrl} alt="" />;
  }
  return <span className={`avatar avatar-${size}`} aria-hidden="true">{initials}</span>;
}
