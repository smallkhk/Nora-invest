import {useState, type CSSProperties} from 'react';
import {ArrowLeft, ArrowUpRight, CheckCircle2, Layers3, Pickaxe, Wallet} from 'lucide-react';
import {ReserveAddresses, type Network} from './reserve-addresses';
import './mining-pool.css';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Pool = {symbol: string; name: string; network: Network; chain: string; logo: string;
  accent: string; rate: string; days: number; reserve: string};
const pools: Pool[] = [
  {symbol:'BTC', name:'Bitcoin', network:'BTC', chain:'Bitcoin', logo:'bitcoin', accent:'#ffc16d', rate:'2.40', days:30, reserve:'184,250'},
  {symbol:'ETH', name:'Ethereum', network:'ETH', chain:'Ethereum', logo:'ethereum', accent:'#aabaff', rate:'1.65', days:14, reserve:'126,850'},
  {symbol:'BNB', name:'BNB', network:'BSC', chain:'BNB Smart Chain', logo:'bnb', accent:'#f5d375', rate:'1.80', days:21, reserve:'96,400'},
  {symbol:'TRX', name:'TRON', network:'TRON', chain:'Tron', logo:'tron', accent:'#ffa1ad', rate:'1.10', days:14, reserve:'68,500'},
  {symbol:'USDT', name:'Tether', network:'TRON', chain:'Tron (TRC-20)', logo:'tether', accent:'#8ce6bf', rate:'0.75', days:7, reserve:'152,000'},
  {symbol:'USDC', name:'USD Coin', network:'ETH', chain:'Ethereum', logo:'usdc', accent:'#91d4ff', rate:'1.25', days:30, reserve:'117,600'},
];

function Coin({pool}: {pool: Pool}) {
  return <span className="pool-coin"><img src={`/coins/${pool.logo}.png`} width={34} height={34} alt=""/></span>;
}

export function MiningPool({api, goHome}: {api: Api; goHome: () => void}) {
  const [pool, setPool] = useState<Pool>();
  const [step, setStep] = useState<'terms' | 'address' | 'reserve'>('terms');
  const [saved, setSaved] = useState('');
  const [reused, setReused] = useState(false);
  const reset = () => {setPool(undefined); setStep('terms'); setSaved('');};

  return <div className="mining-page" style={pool ? {'--pool-accent': pool.accent} as CSSProperties : undefined}>
    <button className="pool-back" onClick={() => {
      if (step === 'address') setStep('terms');
      else if (pool) reset();
      else goHome();
    }}><ArrowLeft size={16}/> {step === 'address' ? 'Pool details' : pool ? 'All pools' : 'Home'}</button>

    {!pool && <>
      <header className="pool-hero">
        <div><h1>Mining Pool</h1><p>Choose a pool to review its example terms and set your payout address.</p></div>
        <span className="pool-hero-mark" aria-hidden="true"><Pickaxe size={42}/></span>
      </header>
      <div className="pool-section-title"><h2>Available pools</h2><span>Sample terms</span></div>
      <div className="pool-grid">
        {pools.map(item => <button className="pool-tile" key={item.symbol}
          style={{'--pool-accent': item.accent} as CSSProperties} onClick={() => setPool(item)}>
          <div className="pool-tile-top"><Coin pool={item}/><ArrowUpRight size={17}/></div>
          <strong>{item.name}</strong><span className="pool-chain">{item.symbol} · {item.chain}</span>
          <div className="pool-tile-yield"><b>{item.rate}%</b><span>{item.days} days</span></div>
        </button>)}
      </div>
    </>}

    {pool && <>
      <header className="pool-detail-header"><Coin pool={pool}/><div><h1>{pool.name} pool</h1><p>{pool.symbol} on {pool.chain}</p></div></header>
      <ol className="pool-steps" aria-label="Pool setup progress">
        {(['terms','address','reserve'] as const).map((part, index) =>
          <li key={part} aria-current={part === step ? 'step' : undefined}>
            <span>{index + 1}</span> {part === 'terms' ? 'Details' : part === 'address' ? 'Address' : 'Reserve'}
          </li>)}
      </ol>
      {step === 'terms' && <section className="pool-surface">
        <h2>Pool terms</h2>
        <dl className="pool-facts"><div><dt>Sample return</dt><dd>{pool.rate}%</dd></div>
          <div><dt>Sample term</dt><dd>{pool.days} days</dd></div><div><dt>Address setup</dt><dd>Free</dd></div></dl>
        <p className="pool-disclosure">Design preview. The sample return is illustrative. No earnings accrue.</p>
        <button className="pool-primary" onClick={()=>setStep('address')}><Wallet size={17}/> Add payout address</button>
      </section>}
      {step === 'address' && <ReserveAddresses api={api} fixedNetwork={pool.network}
        onSaved={(address, existing)=>{setSaved(address);setReused(existing ?? false);setStep('reserve');}}/>}
      {step === 'reserve' && <section className="pool-surface">
        <p className="pool-confirmed" role="status"><CheckCircle2 size={19}/> {reused ? 'Using saved reserve address' : 'Address added to reserve'}</p>
        <p className="pool-address">{saved}</p>
        <div className="pool-preview-balance"><Layers3 size={24}/><div><h2>Reserve pool preview</h2>
          <p>Illustrative balance</p><strong>${pool.reserve}</strong></div></div>
        <p className="pool-disclosure">Sample reserve figure for the design review. No funds were moved.</p>
        <button className="pool-primary" onClick={reset}>Browse other pools</button>
      </section>}
    </>}
  </div>;
}
