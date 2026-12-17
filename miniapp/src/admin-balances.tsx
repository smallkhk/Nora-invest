import {useState} from 'react';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Account = {id: number; telegram_name: string | null; username: string | null};
type Network = 'BTC' | 'ETH' | 'BSC';
type Balance = {amount: string; units: string};
const root = '/api/linked/inbox/users';
const asset = (network: Network) => network === 'BSC' ? 'BNB' : network;

export function AdminBalances({api}: {api: Api}) {
  const [search, setSearch] = useState('');
  const [accounts, setAccounts] = useState<Account[]>();
  const [account, setAccount] = useState<Account>();
  const [balances, setBalances] = useState<Record<Network, Balance>>();
  const [network, setNetwork] = useState<Network>('BTC');
  const [direction, setDirection] = useState('add');
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [operation, setOperation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState('');

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError('');
    setResult('');
    try { await task(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not update the account.'); }
    finally { setBusy(false); }
  }

  const label = (person: Account) => person.telegram_name || (person.username ? '@' + person.username : 'Telegram user');
  const current = balances?.[network];
  return <section className="card">
    <h2>Adjust a user balance</h2>
    {error && <p role="alert">{error}</p>}
    {result && <p role="status">{result}</p>}
    <form onSubmit={event => {event.preventDefault(); void run(async () => {
      setAccount(undefined); setOperation('');
      setAccounts(await api<Account[]>(root + '?q=' + encodeURIComponent(search)));
    });}}>
      <label>Find an account<input value={search} maxLength={100} onChange={event => setSearch(event.target.value)}
        placeholder="Name, username, or Telegram ID"/></label>
      <button disabled={busy}>Search</button>
    </form>
    {accounts?.length === 0 && <p>No matching accounts.</p>}
    {accounts?.map(person => <button className="item" key={person.id} disabled={busy}
      aria-pressed={account?.id === person.id} onClick={() => void run(async () => {
        setAccount(undefined); setOperation('');
        setBalances(await api(root + '/' + person.id + '/balances'));
        setAccount(person); setAmount(''); setReason('');
      })}><span><b>{label(person)}</b><small>{person.id}</small></span></button>)}
    {account && current && <form onSubmit={event => {
      event.preventDefault();
      if (!operation) {
        setError('');
        setOperation(crypto.randomUUID());
        return;
      }
      void run(async () => {
        const updated = await api<Balance>(root + '/' + account.id + '/balances', {
          method: 'POST', body: JSON.stringify({network, direction, amount: amount.trim(),
            reason: reason.trim(), operation, expected: current.units}),
        });
        setBalances(previous => previous && {...previous, [network]: updated});
        setAmount(''); setReason(''); setOperation('');
        setResult(`Adjustment recorded. Available now: ${updated.amount} ${asset(network)}.`);
      });
    }}>
      <h3>{label(account)} · {account.id}</h3>
      <p>Available: {current.amount} {asset(network)}</p>
      <fieldset disabled={busy || !!operation}>
        <label>Asset<select value={network} onChange={event => setNetwork(event.target.value as Network)}>
          <option value="BTC">Bitcoin · BTC</option><option value="ETH">Ethereum · ETH</option>
          <option value="BSC">BNB Smart Chain · BNB</option>
        </select></label>
        <label>Action<select value={direction} onChange={event => setDirection(event.target.value)}>
          <option value="add">Add balance</option><option value="subtract">Subtract balance</option>
        </select></label>
        <label>Amount<input required inputMode="decimal" pattern="[0-9]+([.][0-9]+)?" maxLength={32}
          value={amount} onChange={event => setAmount(event.target.value)}/></label>
        <label>Reason<input required minLength={3} maxLength={200} value={reason}
          onChange={event => setReason(event.target.value)}/></label>
      </fieldset>
      {operation && <p>{direction === 'add' ? 'Add' : 'Subtract'} {amount} {asset(network)} · {reason}</p>}
      <button className="primary" disabled={busy}>{operation ? 'Confirm adjustment' : 'Review adjustment'}</button>
      {operation && <button type="button" disabled={busy} onClick={() => setOperation('')}>Edit</button>}
    </form>}
  </section>;
}
