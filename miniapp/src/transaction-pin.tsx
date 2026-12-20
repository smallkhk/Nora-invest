import {useEffect, useState, type ReactNode} from 'react';
import {ShieldCheck} from 'lucide-react';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
const endpoint = '/api/linked/transaction-pin';

export function TransactionPinSetup({required, api, children}: {required: boolean; api: Api; children: ReactNode}) {
  const [configured, setConfigured] = useState<boolean>();
  const [pin, setPin] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setConfigured(undefined);
    setError('');
    setPin('');
    setConfirmation('');
    if (required) {
      api<{configured: boolean}>(endpoint).then(data => {
        if (active) setConfigured(data.configured);
      }).catch(() => {if (active) setError('Could not check your transaction PIN.');});
    }
    return () => {active = false;};
  }, [api, required, attempt]);

  if (!required || configured) return children;

  async function create() {
    setError('');
    if (pin !== confirmation) {setError('The PINs do not match.'); return;}
    setBusy(true);
    try {
      const response = await api<{configured: boolean}>(endpoint, {
        method: 'POST', body: JSON.stringify({pin}),
      });
      setConfigured(response.configured);
      setPin('');
      setConfirmation('');
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not create your transaction PIN.');
    } finally {setBusy(false);}
  }

  return <div className="shell"><main><section className="card">
    <ShieldCheck size={24}/>
    <h1>Create your transaction PIN</h1>
    <p>Choose six digits. You’ll enter this PIN before saving or changing a reserve payout address.</p>
    {error && <p role="alert">{error}</p>}
    {configured === undefined ? (error
      ? <button onClick={() => setAttempt(value => value + 1)}>Try again</button>
      : <p role="status">Checking your PIN setup…</p>)
      : <form onSubmit={event => {event.preventDefault(); void create();}}>
        <label>New PIN<input type="password" autoComplete="new-password" inputMode="numeric"
          maxLength={6} pattern="[0-9]{6}" required value={pin} onChange={event => setPin(event.target.value)}/></label>
        <label>Confirm PIN<input type="password" autoComplete="new-password" inputMode="numeric"
          maxLength={6} pattern="[0-9]{6}" required value={confirmation} onChange={event => setConfirmation(event.target.value)}/></label>
        <button className="primary" disabled={busy || pin.length !== 6 || confirmation.length !== 6}>Create PIN</button>
      </form>}
  </section></main></div>;
}
