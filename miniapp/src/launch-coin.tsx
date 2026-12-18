import {LaunchWallet} from './launch-wallet';
import {useEffect, useState} from 'react';
import {CurveDraft} from './curve-draft';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Candle = [number, number, number, number, number];
type Coin = {
  status: 'unconfigured' | 'awaiting_pool' | 'unavailable' | 'live';
  chain?: 'ethereum' | 'bsc'; contract?: string; logo_revision?: string | null; name?: string; symbol?: string; candles?: Candle[]; price?: string;
  source?: string; quote_asset?: string; curve_reserve?: string;
  change?: number; volume?: number; liquidity?: number; updated?: number; chart?: string;
};

const endpoint = '/api/linked/launch-coin';
const usd = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
const money = (value?: number) => value == null ? '—' : usd.format(value);

function CandleChart({candles, symbol, quote = 'USD'}: {candles: Candle[]; symbol: string; quote?: string}) {
  const low = Math.min(...candles.map(candle => candle[3]));
  const high = Math.max(...candles.map(candle => candle[2]));
  const padding = high === low ? Math.max(high * 0.01, Number.MIN_VALUE) : 0;
  const ceiling = high + padding;
  const range = ceiling - Math.max(0, low - padding);
  const y = (price: number) => 18 + (ceiling - price) / range * 153;
  const step = 276 / candles.length;
  const label = new Intl.NumberFormat('en-US', {maximumSignificantDigits: 5, notation: high < 0.0001 ? 'scientific' : 'standard'});
  return <svg viewBox="0 0 352 205" width="100%" role="img" aria-label={`${symbol} 15-minute ${quote} candlestick chart`}>
    {[0, 0.5, 1].map(level => {
      const price = ceiling - range * level;
      return <g key={level}>
        <path d={`M 8 ${y(price)} H 286`} stroke="currentColor" opacity=".18"/>
        <text x="294" y={y(price) + 4} fill="currentColor" fontSize="9">{label.format(price)}</text>
      </g>;
    })}
    {candles.map(([time, open, max, min, close], index) => {
      const x = 8 + step * (index + 0.5);
      const width = Math.min(step * 0.64, 10);
      const color = close >= open ? '#34d399' : '#fb7185';
      return <g key={time} fill={color} stroke={color}>
        <line x1={x} x2={x} y1={y(max)} y2={y(min)}/>
        {min === max ? <circle cx={x} cy={y(close)} r={4}/> :
          <rect x={x - width / 2} y={Math.min(y(open), y(close))} width={width}
            height={Math.max(Math.abs(y(open) - y(close)), 1)} rx="1"/>}
      </g>;
    })}
  </svg>;
}

export function LaunchCoin({api, admin}: {api: Api; admin: boolean}) {
  const [coin, setCoin] = useState<Coin>();
  const [editing, setEditing] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [chain, setChain] = useState('ethereum');
  const [contract, setContract] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      if (document.hidden) return;
      try {
        const current = await api<Coin>(endpoint);
        if (active) setCoin(current);
      } catch {
        if (active) setCoin(previous => ({...previous, status: 'unavailable'}));
      }
    };
    void poll();
    const timer = window.setInterval(poll, 30000);
    return () => { active = false; window.clearInterval(timer); };
  }, [api]);

  async function changeConfig(method: 'PUT' | 'DELETE') {
    setSaving(true);
    setError('');
    try {
      await api(endpoint, {method, ...(method === 'PUT' && {body: JSON.stringify({chain, contract: contract.trim()})})});
      setCoin(await api<Coin>(endpoint));
      setEditing(false);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update the coin.');
    } finally {
      setSaving(false);
    }
  }

  const logoPath = coin?.chain && coin.contract ? `/api/token-logos/${coin.chain}/${coin.contract}.png` : '';
  async function uploadLogo(file: File) {
    if (!coin?.chain || !coin.contract) return;
    setError('');
    if (file.size > 2 * 1024 * 1024) {
      setError('Choose an image that is 2 MB or smaller.');
      return;
    }
    setSaving(true);
    try {
      const saved = await api<{logo_revision: string}>(
        `/api/linked/launch-coin/logo/${coin.chain}/${coin.contract}`,
        {method: 'PUT', headers: {'Content-Type': 'application/octet-stream'}, body: file},
      );
      setCoin(previous => previous && {...previous, logo_revision: saved.logo_revision});
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not upload the logo.');
    } finally {
      setSaving(false);
    }
  }

  if (!admin && (!coin || coin.status === 'unconfigured')) return null;
  return <section className="card">
    <div className="section-head"><h2 style={{display: 'flex', gap: 8, alignItems: 'center'}}>
      {coin?.logo_revision && <img src={logoPath + '?v=' + coin.logo_revision} width={32} height={32} alt=""/>}
      {coin?.name || coin?.symbol || 'Featured token'}
    </h2>{admin && <button onClick={() => {
      setChain(coin?.chain ?? 'ethereum'); setContract(coin?.contract ?? ''); setEditing(!editing);
    }}>{editing ? 'Cancel' : 'Configure'}</button>}</div>
    {editing && <form onSubmit={event => {event.preventDefault(); void changeConfig('PUT');}}>
      <label>Network <select value={chain} onChange={event => setChain(event.target.value)}>
        <option value="ethereum">Ethereum</option><option value="bsc">BNB Smart Chain</option>
      </select></label>
      <label>Token contract <input required value={contract} onChange={event => setContract(event.target.value)}
        pattern="0x[0-9a-fA-F]{40}" placeholder="0x…" /></label>
      <button className="primary" disabled={saving}>Save coin</button>
      {coin?.contract && <button type="button" disabled={saving} onClick={() => void changeConfig('DELETE')}>Remove coin</button>}
      {error && <p role="alert">{error}</p>}
    </form>}
    {admin && editing && logoPath && <div className="receipt">
      <label>Token logo<input type="file" accept="image/png,image/jpeg,image/webp" disabled={saving}
        onChange={event => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (file) void uploadLogo(file);
        }}/></label>
      <p className="muted">PNG, JPEG, or WebP · up to 2 MB</p>
      {coin?.logo_revision && <label>Public logo URL<input readOnly value={window.location.origin + logoPath}
        onFocus={event => event.target.select()}/></label>}
    </div>}
    {admin && <LaunchWallet api={api} onPublished={() => {void api<Coin>(endpoint).then(setCoin).catch(() => {});}}/>}
    {admin && coin?.chain && coin.contract && <>
      <button aria-expanded={planning} onClick={() => setPlanning(!planning)}>
        {planning ? 'Hide curve setup' : 'Bonding curve setup'}
      </button>
      {planning && <CurveDraft key={coin.chain + coin.contract} api={api} chain={coin.chain} contract={coin.contract}/>}
    </>}
    {coin?.status === 'live' && coin.source === 'flap' && <>
      <h3>{coin.symbol} · {coin.price} {coin.quote_asset}</h3>
      {coin.curve_reserve != null && <dl><dt>Curve reserve</dt><dd>{coin.curve_reserve} {coin.quote_asset}</dd></dl>}
      {coin.candles?.length ? <>
        <CandleChart candles={coin.candles} symbol={coin.symbol || 'Token'} quote={coin.quote_asset}/>
        <p className="muted">Flap.sh · {coin.candles.length === 1 ? '1 verified interval' : '15-minute trade candles'} · Last interval {new Date(coin.candles[coin.candles.length - 1][0] * 1000).toLocaleString()}</p>
      </> : <p className="muted">No recent Flap.sh trades found for the chart.</p>}
      <p className="muted">Flap.sh bonding curve · On-chain quote</p>
    </>}
    {coin?.status === 'live' && coin.source !== 'flap' && <>
      <h3>{coin.symbol} · ${coin.price}</h3>
      <dl><dt>24h change</dt><dd>{coin.change == null ? '—' : `${coin.change}%`}</dd>
      <dt>24h volume</dt><dd>{money(coin.volume)}</dd>
      <dt>Pool liquidity</dt><dd>{money(coin.liquidity)}</dd></dl>
       {coin.candles?.length ? <>
        <CandleChart candles={coin.candles} symbol={coin.symbol || 'Token'}/>
        <p className="muted">15-minute candles · USD · GeckoTerminal</p>
      </> : <p className="muted">Candlestick data is unavailable for this token.</p>}
      {coin.updated && <p className="muted">DEX Screener · Checked {new Date(coin.updated * 1000).toLocaleTimeString()}</p>}
    </>}
    {coin?.status === 'awaiting_pool' && <p className="muted">Waiting for an indexed trading pool.</p>}
    {coin?.status === 'unavailable' && <p className="muted">Market data is temporarily unavailable.</p>}
    {coin?.status === 'unconfigured' && <p className="muted">Add the coin’s contract when it’s available.</p>}
  </section>;
}
