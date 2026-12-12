import { useState } from 'react';
import { useAuth } from '../auth/AuthContext.jsx';

/*
 * Django's flash messages, as partials/_messages.html (public pages, in a
 * container) and partials/_messages_inline.html (dashboard pages).
 * Closing is done by React (not data-bs-dismiss, which would remove a node
 * React owns), with the same fade as Bootstrap's alert.
 */
function Alert({ message, onClose }) {
  const [shown, setShown] = useState(true);
  const close = () => {
    setShown(false);
    window.setTimeout(onClose, 150); // Bootstrap's .fade transition
  };
  return (
    <div className={`alert alert-${message.level} alert-dismissible fade${shown ? ' show' : ''}`} role="alert">
      {message.text}
      <button type="button" className="btn-close" aria-label="Close" onClick={close}></button>
    </div>
  );
}

function Alerts() {
  const { messages, dismissMessage } = useAuth();
  return messages.map((message, index) => (
    <Alert key={`${index}-${message.text}`} message={message} onClose={() => dismissMessage(index)} />
  ));
}

export function PublicMessages() {
  const { messages } = useAuth();
  if (!messages.length) return null;
  return <div className="container pt-4"><Alerts /></div>;
}

export function InlineMessages() {
  return <Alerts />;
}
