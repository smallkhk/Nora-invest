import {useEffect, useState} from 'react';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Report = {id: number; body: string; silent: number; total: number; sent: number; failed: number};
type Overview = {audience: number; history: Report[]};
const endpoint = '/api/linked/inbox/announcements';

export function Announcements({api}: {api: Api}) {
  const [overview, setOverview] = useState<Overview>();
  const [message, setMessage] = useState('');
  const [mode, setMode] = useState<'silent' | 'normal'>('silent');
  const [operation, setOperation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState('');

  useEffect(() => {
    let active = true;
    let waiting = false;
    async function refresh() {
      if (document.hidden || waiting || busy) return;
      waiting = true;
      try {
        const current = await api<Overview>(endpoint);
        if (active) setOverview(current);
      } catch {
        if (active && !overview) setError('Could not load announcements. Retrying…');
      } finally {
        waiting = false;
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => {active = false; window.clearInterval(timer);};
  }, [api, busy, !!overview]);

  async function send() {
    setBusy(true);
    setError('');
    try {
      const queued = await api<{id: number}>(endpoint, {method: 'POST', body: JSON.stringify({
        message: message.trim(), silent: mode === 'silent', operation,
      })});
      setOperation('');
      setMessage('');
      setResult(`Announcement #${queued.id} queued for Telegram.`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not queue the announcement.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="card">
    <h2>Announcements</h2>
    {overview && <p>Audience: {overview.audience} registered Telegram accounts</p>}
    {error && <p role="alert">{error}</p>}
    {result && <p role="status">{result}</p>}
    <form onSubmit={event => {
      event.preventDefault();
      if (operation) void send();
      else if (message.trim()) {
        setError('');
        setResult('');
        setOperation(crypto.randomUUID());
      }
    }}>
      <fieldset disabled={busy || !!operation}>
        <label>Message<textarea required value={message} maxLength={2000}
          onChange={event => setMessage(event.target.value)}/></label>
        <label>Delivery<select value={mode} onChange={event => setMode(event.target.value === 'normal' ? 'normal' : 'silent')}>
          <option value="silent">Silent · notification without sound</option>
          <option value="normal">Normal · follows user notification settings</option>
        </select></label>
      </fieldset>
      {operation && <p>Send this announcement to all registered accounts using {mode} delivery?</p>}
      <button className="primary" disabled={busy || !overview || overview.audience === 0 || !message.trim()}>
        {operation ? 'Confirm broadcast' : 'Review announcement'}
      </button>
      {operation && <button type="button" disabled={busy} onClick={() => setOperation('')}>Edit</button>}
    </form>
    {!!overview?.history.length && <h3>Recent broadcasts</h3>}
    {overview?.history.map(item => <div className="receipt" key={item.id}>
      <b>#{item.id} · {item.silent ? 'Silent' : 'Normal'}</b>
      <p style={{overflowWrap: 'anywhere'}}>{item.body.slice(0, 120)}{item.body.length > 120 ? '…' : ''}</p>
      <small>{item.sent} sent · {item.total - item.sent - item.failed} pending · {item.failed} failed</small>
    </div>)}
  </section>;
}
