import {useEffect, useState, type CSSProperties} from 'react';
import {ArrowLeft, ArrowUpRight, CheckCircle2, Layers3, Pickaxe, Wallet} from 'lucide-react';
import {ReserveAddresses, type Network} from './reserve-addresses';
import './mining-pool.css';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Pool = {symbol: string; name: string; network: Network; chain: string; logo: string;
  accent: string; days: number; reserve: string};
const pools: Pool[] = [
  {symbol:'BTC', name:'Bitcoin', network:'BTC', chain:'Bitcoin', logo:'bitcoin', accent:'#ffc16d', days:30, reserve:'184,250'},
  {symbol:'ETH', name:'Ethereum', network:'ETH', chain:'Ethereum', logo:'ethereum', accent:'#aabaff', days:14, reserve:'126,850'},
  {symbol:'BNB', name:'BNB', network:'BSC', chain:'BNB Smart Chain', logo:'bnb', accent:'#f5d375', days:21, reserve:'96,400'},
  {symbol:'TRX', name:'TRON', network:'TRON', chain:'Tron', logo:'tron', accent:'#ffa1ad', days:14, reserve:'68,500'},
  {symbol:'USDT', name:'Tether', network:'TRON', chain:'Tron (TRC-20)', logo:'tether', accent:'#8ce6bf', days:7, reserve:'152,000'},
  {symbol:'USDC', name:'USD Coin', network:'ETH', chain:'Ethereum', logo:'usdc', accent:'#91d4ff', days:30, reserve:'117,600'},
];

function Coin({pool}: {pool: Pool}) {
  return <span className="pool-coin"><img src={`/coins/${pool.logo}.png`} width={34} height={34} alt=""/></span>;
}

type Membership = {pool: string; joined: number; earnings: string};
type PoolStatus = {rates: Record<string, string>; joined: Membership[]};
const endpoint = '/api/linked/mining-pools';

export function MiningPool({api, admin, goHome}: {api: Api; admin: boolean; goHome: () => void}) {
  const [pool, setPool] = useState<Pool>();
  const [step, setStep] = useState<'terms' | 'address' | 'reserve'>('terms');
  const [saved, setSaved] = useState('');
  const [reused, setReused] = useState(false);
  const [data, setData] = useState<PoolStatus>();
  const [error, setError] = useState('');
  const [adminMessage, setAdminMessage] = useState('');
  const [reload, setReload] = useState(0);
  const membership = data?.joined.find(item => item.pool === pool?.symbol);
  const rate = pool ? data?.rates[pool.symbol] : undefined;

  useEffect(() => {
    let active = true;
    api<PoolStatus>(endpoint).then(result => {if (active) setData(result);})
      .catch(() => {if (active) setError('Could not load joined pools.');});
    return () => {active = false;};
  }, [api, reload]);

  async function join(address: string, existing?: boolean) {
    if (!pool) return;
    setError('');
    try {
      const joined = await api<Membership>(endpoint + '/' + pool.symbol + '/join', {method: 'PUT'});
      setData(previous => previous && {...previous, joined: [...previous.joined.filter(item => item.pool !== joined.pool), joined]});
      setSaved(address); setReused(existing ?? false); setStep('reserve');
    } catch {
      setError('Your address is saved, but you couldn’t join the pool. Select your saved address to try again.');
    }
  }

  async function adminSave(event: React.FormEvent<HTMLFormElement>, kind: 'rate' | 'earnings') {
    event.preventDefault();
    if (!pool) return;
    const fields = new FormData(event.currentTarget);
    setAdminMessage('');
    setError('');
    try {
      const body = kind === 'rate' ? {rate: fields.get('rate')} :
        {user_id: Number(fields.get('user')), amount: fields.get('amount'), reference: fields.get('reference')};
      await api(endpoint + '/' + pool.symbol + '/' + kind, {
        method: kind === 'rate' ? 'PUT' : 'POST', body: JSON.stringify(body),
      });
      setAdminMessage(kind === 'rate' ? 'Daily estimate saved.' : 'Earnings recorded.');
      setReload(value => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the pool setting.');
    }
  }

  const reset = () => {setPool(undefined); setStep('terms'); setSaved(''); setError(''); setAdminMessage('');};

  return <div className="mining-page" style={pool ? {'--pool-accent': pool.accent} as CSSProperties : undefined}>
    <button className="pool-back" onClick={() => {
      if (step === 'address') setStep('terms');
      else if (pool) reset();
      else goHome();
    }}><ArrowLeft size={16}/> {step === 'address' ? 'Pool details' : pool ? 'All pools' : 'Home'}</button>

    {error && <p role="alert">{error} <button onClick={()=>{setError('');setReload(value=>value+1);}}>Refresh</button></p>}
    {!pool && <>
      <header className="pool-hero">
        <div><h1>Mining Pool</h1><p>Choose a pool to review its example terms and set your payout address.</p></div>
        <span className="pool-hero-mark" aria-hidden="true"><Pickaxe size={42}/></span>
      </header>
      <div className="pool-section-title"><h2>Available pools</h2><span>Daily estimates</span></div>
      <div className="pool-grid">
        {pools.map(item => <button className="pool-tile" key={item.symbol}
          style={{'--pool-accent': item.accent} as CSSProperties} onClick={() => {setPool(item); setAdminMessage('');}}>
          <div className="pool-tile-top"><Coin pool={item}/><ArrowUpRight size={17}/></div>
          <strong>{item.name}</strong><span className="pool-chain">{item.symbol} · {item.chain}</span>
          <div className="pool-tile-yield"><b>{data?.joined.some(entry=>entry.pool===item.symbol) ? 'Joined' : data?.rates[item.symbol] ? data.rates[item.symbol]+'%' : '—'}</b><span>{data?.joined.some(entry=>entry.pool===item.symbol) ? (data.joined.find(entry=>entry.pool===item.symbol)?.earnings ?? '0')+' '+item.symbol : 'per day'}</span></div>
        </button>)}
      </div>
    </>}

    {pool && <>
      <header className="pool-detail-header"><Coin pool={pool}/><div><h1>{pool.name} pool</h1><p>{pool.symbol} on {pool.chain}</p></div></header>
      <ol className="pool-steps" aria-label="Pool setup progress">
        {(['terms','address','reserve'] as const).map((part, index) =>
          <li key={part} aria-current={part === (membership ? 'reserve' : step) ? 'step' : undefined}>
            <span>{index + 1}</span> {part === 'terms' ? 'Details' : part === 'address' ? 'Address' : 'Reserve'}
          </li>)}
      </ol>
      {step === 'terms' && !membership && <section className="pool-surface">
        <h2>Pool terms</h2>
        <dl className="pool-facts"><div><dt>Daily estimate</dt><dd>{rate ? rate+'%' : 'Not set'}</dd></div>
          <div><dt>Sample term</dt><dd>{pool.days} days</dd></div><div><dt>Address setup</dt><dd>Free</dd></div></dl>
        <p className="pool-disclosure">The daily estimate is informational. Only recorded mining proceeds count as earnings.</p>
        <button className="pool-primary" disabled={!data} onClick={()=>setStep('address')}><Wallet size={17}/> Add payout address</button>
      </section>}
      {step === 'address' && !membership && <ReserveAddresses api={api} fixedNetwork={pool.network}
        onSaved={(address, existing)=>void join(address, existing)}/>}
      {(step === 'reserve' || membership) && <section className="pool-surface">
        <p className="pool-confirmed" role="status"><CheckCircle2 size={19}/> {saved && !reused ? 'Address added to reserve' : 'Pool joined'}</p>
        {saved && <p className="pool-address">{saved}</p>}
        {membership && <dl className="pool-facts">
          <div><dt>Recorded earnings</dt><dd>{membership.earnings} {pool.symbol}</dd></div>
          <div><dt>Daily estimate</dt><dd>{rate ? rate+'%' : 'Not set'}</dd></div>
          <div><dt>Joined</dt><dd>{new Date(membership.joined * 1000).toLocaleDateString()}</dd></div>
        </dl>}
        <div className="pool-preview-balance"><Layers3 size={24}/><div><h2>Reserve pool preview</h2>
          <p>Illustrative balance</p><strong>${pool.reserve}</strong></div></div>
        <p className="pool-disclosure">Sample reserve figure for the design review. No funds were moved.</p>
        <button className="pool-primary" onClick={reset}>Browse other pools</button>
      </section>}
      {admin && <section className="pool-surface" key={pool.symbol}>
        <h2>Admin pool settings</h2>
        {adminMessage && <p role="status">{adminMessage}</p>}
        <form onSubmit={event=>void adminSave(event,'rate')}>
          <label>Estimated daily percentage<input name="rate" type="number" min={0} max={100} step="0.0001"
            defaultValue={rate} required/></label>
          <button>Save daily estimate</button>
        </form>
        <form onSubmit={event=>void adminSave(event,'earnings')}>
          <label>Telegram user ID<input name="user" inputMode="numeric" pattern="[0-9]+" required/></label>
          <label>Actual proceeds ({pool.symbol})<input name="amount" inputMode="decimal" required/></label>
          <label>Mining receipt or reconciliation reference<input name="reference" minLength={3} maxLength={120} required/></label>
          <button>Record earnings</button>
        </form>
      </section>}
    </>}
  </div>;
}
