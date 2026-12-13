import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api, ApiError, apiForm } from '../api/client.js';
import AppLink from '../components/AppLink.jsx';
import ProfessionalAvatar from '../components/ProfessionalAvatar.jsx';
import usePageData from '../hooks/usePageData.js';
import PatientLayout from '../layouts/PatientLayout.jsx';
import ProfessionalLayout from '../layouts/ProfessionalLayout.jsx';
import NotFoundPage from './NotFoundPage.jsx';

const CHECK_EVERY_MS = 4000;
const STATUS_CLASS = {
  accepted: 'ed-status-success',
  completed: 'ed-status-premium',
  cancelled: 'ed-status-danger',
};

/* Is the list scrolled (nearly) to the newest message? */
function atBottom(element) {
  return !element || element.scrollHeight - element.scrollTop - element.clientHeight < 80;
}

function MessageBubble({ message: m, canChange, onEdit, onDelete }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(m.text);
  const [busy, setBusy] = useState(false);

  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    if (await onEdit(m, text)) setEditing(false);
    setBusy(false);
  };

  return (
    <li className={`chat-message${m.mine ? ' chat-message-mine' : ''}`}>
      <div className={`chat-bubble${m.deleted ? ' chat-bubble-deleted' : ''}`}>
        {m.deleted ? (
          <p className="chat-text"><i className="bi bi-slash-circle" aria-hidden="true"></i> This message was deleted</p>
        ) : (
          <>
            {m.photo_url && (
              <a className="chat-photo" href={m.photo_url} target="_blank" rel="noopener noreferrer">
                <img src={m.photo_url} alt={`Photo from ${m.mine ? 'you' : m.sender}`} loading="lazy" />
              </a>
            )}
            {editing ? (
              <form className="chat-edit" onSubmit={save}>
                <label className="visually-hidden" htmlFor={`edit-${m.id}`}>Edit message</label>
                <textarea id={`edit-${m.id}`} className="form-control" rows="2" value={text}
                          onChange={(event) => setText(event.target.value)} autoFocus />
                <div className="chat-edit-actions">
                  <button type="button" className="btn btn-link btn-sm" onClick={() => { setEditing(false); setText(m.text); }}>Cancel</button>
                  <button type="submit" className="btn btn-ed-primary btn-sm" disabled={busy}>Save</button>
                </div>
              </form>
            ) : (
              m.text && <p className="chat-text">{m.text}</p>
            )}
          </>
        )}
        <span className="chat-meta">
          <time dateTime={m.created_at}>{m.time}</time>
          {m.edited && ' · edited'}
          {m.mine && !m.deleted && (m.read ? ' · Seen' : ' · Sent')}
        </span>
      </div>
      {m.mine && !m.deleted && canChange && !editing && (
        <div className="chat-message-actions">
          <button type="button" className="btn btn-link btn-sm" onClick={() => { setText(m.text); setEditing(true); }}>Edit</button>
          <button type="button" className="btn btn-link btn-sm" onClick={() => onDelete(m)}>Delete</button>
        </div>
      )}
    </li>
  );
}

function Composer({ chat, onSent }) {
  const [text, setText] = useState('');
  const [photo, setPhoto] = useState(null);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const fileInput = useRef(null);

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const choosePhoto = (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
      setError('Choose a JPG, PNG or WebP photo.');
      return;
    }
    if (file.size > chat.max_photo_mb * 1024 * 1024) {
      setError(`Photos must be ${chat.max_photo_mb} MB or smaller.`);
      return;
    }
    setError('');
    setPhoto(file);
    setPreview(URL.createObjectURL(file));
  };

  const removePhoto = () => {
    setPhoto(null);
    setPreview(null);
  };

  const send = async (event) => {
    event.preventDefault();
    if (!text.trim() && !photo) return;
    const form = new FormData();
    form.append('text', text);
    if (photo) form.append('photo', photo);
    setSending(true);
    setError('');
    try {
      await apiForm(`/api/appointments/${chat.appointment.id}/chat/`, form);
      setText('');
      removePhoto();
      onSent();
    } catch (err) {
      setError((err instanceof ApiError && err.data && err.data.detail) || 'The message could not be sent. Please try again.');
    } finally {
      setSending(false);
    }
  };

  return (
    <form className="chat-composer" onSubmit={send}>
      {error && <div className="invalid-feedback d-block mb-2"><i className="bi bi-exclamation-circle" aria-hidden="true"></i> {error}</div>}
      {preview && (
        <div className="chat-composer-preview">
          <img src={preview} alt="Photo to send" />
          <button type="button" className="btn-close" aria-label="Remove photo" onClick={removePhoto}></button>
        </div>
      )}
      <div className="chat-composer-row">
        <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" className="d-none" onChange={choosePhoto} />
        <button type="button" className="chat-composer-photo" onClick={() => fileInput.current.click()} aria-label="Add a photo" title="Add a photo">
          <i className="bi bi-image" aria-hidden="true"></i>
        </button>
        <label className="visually-hidden" htmlFor="chatMessage">Message</label>
        <textarea id="chatMessage" className="form-control chat-composer-text" rows="1" maxLength={chat.max_text_length}
                  placeholder="Write a message" value={text} onChange={(event) => setText(event.target.value)}
                  onKeyDown={(event) => {
                    // Enter sends; Shift+Enter starts a new line.
                    if (event.key === 'Enter' && !event.shiftKey) send(event);
                  }} />
        <button type="submit" className="btn btn-ed-primary chat-composer-send" disabled={sending || (!text.trim() && !photo)}>
          <i className="bi bi-send" aria-hidden="true"></i><span className="visually-hidden">Send</span>
        </button>
      </div>
    </form>
  );
}

function Chat({ chat, reload }) {
  const list = useRef(null);
  const stick = useRef(true); // follow new messages while the reader is at the bottom
  const [error, setError] = useState('');
  const lastId = chat.messages.length ? chat.messages[chat.messages.length - 1].id : 0;

  useLayoutEffect(() => {
    if (stick.current && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [lastId, chat.messages.length]);

  const onEdit = async (message, text) => {
    setError('');
    try {
      await api(`/api/messages/${message.id}/`, { method: 'PATCH', body: { text } });
      reload();
      return true;
    } catch (err) {
      setError((err instanceof ApiError && err.data && err.data.detail) || 'The message could not be changed.');
      return false;
    }
  };

  const onDelete = async (message) => {
    // eslint-disable-next-line no-alert
    if (!window.confirm('Delete this message? It will be removed for both of you.')) return;
    setError('');
    try {
      await api(`/api/messages/${message.id}/`, { method: 'DELETE' });
      reload();
    } catch (err) {
      setError((err instanceof ApiError && err.data && err.data.detail) || 'The message could not be deleted.');
    }
  };

  let day = null;
  return (
    <div className="ed-card chat-card">
      <header className="chat-header">
        <ProfessionalAvatar pictureUrl={chat.other.picture_url} initials={chat.other.initials} />
        <div className="chat-header-body">
          <p className="chat-header-name">{chat.other.full_name}</p>
          <p className="chat-header-role">{chat.other.role}</p>
        </div>
        <span className={`ed-status ${STATUS_CLASS[chat.appointment.status] || ''}`}>{chat.appointment.status_label}</span>
      </header>

      <ol className="chat-messages" ref={list} aria-live="polite" aria-label="Messages"
          onScroll={() => { stick.current = atBottom(list.current); }}>
        {chat.messages.length === 0 && (
          <li className="chat-empty">
            <i className="bi bi-chat-heart" aria-hidden="true"></i>
            <p className="mb-0">{chat.can_send
              ? `No messages yet. Say hello to ${chat.other.full_name.split(' ')[0]}, or share anything that helps with the visit.`
              : 'No messages were sent in this chat.'}</p>
          </li>
        )}
        {chat.messages.map((m) => {
          const newDay = m.day !== day;
          day = m.day;
          return (
            <Fragment key={m.id}>
              {newDay && <li className="chat-day" aria-hidden="true"><span>{m.day}</span></li>}
              <MessageBubble message={m} canChange={chat.can_send} onEdit={onEdit} onDelete={onDelete} />
            </Fragment>
          );
        })}
      </ol>

      {error && <div className="invalid-feedback d-block px-3"><i className="bi bi-exclamation-circle" aria-hidden="true"></i> {error}</div>}
      {chat.can_send ? (
        <Composer chat={chat} onSent={() => { stick.current = true; reload(); }} />
      ) : (
        <p className="chat-closed"><i className="bi bi-lock" aria-hidden="true"></i> {chat.closed_reason}</p>
      )}
    </div>
  );
}

/*
 * /patient/appointments/<id>/chat/ and /professional/appointments/<id>/chat/:
 * the patient and the professional of an accepted appointment message each
 * other. The page asks the API for the chat every few seconds while it is
 * visible, so new messages, edits and deletions appear without WebSockets.
 */
export default function ChatPage({ role }) {
  const { pk } = useParams();
  const apiUrl = `/api/appointments/${pk}/chat/`;
  const { data, setData, problem } = usePageData(apiUrl);
  const Layout = role === 'professional' ? ProfessionalLayout : PatientLayout;

  const reload = useCallback(() => {
    api(apiUrl).then(setData).catch(() => {});
  }, [apiUrl, setData]);

  useEffect(() => {
    if (!data) return undefined;
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') reload();
    }, CHECK_EVERY_MS);
    const onVisible = () => { if (document.visibilityState === 'visible') reload(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [Boolean(data), reload]); // eslint-disable-line react-hooks/exhaustive-deps

  if (problem === 404) return <NotFoundPage />;

  const backUrl = data ? data.back_url : `/${role === 'professional' ? 'professional' : 'patient'}/appointments/`;
  return (
    <Layout
      active="appointments"
      title="Messages | EasyDoctor"
      pageTitle="Messages"
      heading={data ? `Chat with ${data.other.full_name}` : 'Messages'}
      intro={(
        <p className="app-page-intro">
          <AppLink className="small-link" href={backUrl}><i className="bi bi-arrow-left" aria-hidden="true"></i> Back to appointments</AppLink>
          {data && <span className="chat-intro-visit">{` · ${data.appointment.service}, ${data.appointment.when}`}</span>}
        </p>
      )}
    >
      {problem === 403 && (
        <div className="notice">
          <i className="bi bi-chat-dots" aria-hidden="true"></i>
          <p className="mb-0">The chat opens when the professional accepts the appointment.</p>
        </div>
      )}
      {data && <Chat chat={data} reload={reload} />}
    </Layout>
  );
}
