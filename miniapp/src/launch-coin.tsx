import {useEffect, useState} from 'react';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Coin = {
  status: 'unconfigured' | 'awaiting_pool' | 'unavailable' | 'live';
  chain?: 'ethereum' | 'bsc'; contract?: string; symbol?: string; price?: string;
  change?: number; volume?: number; liquidity?: number; updated?: number; chart?: string;
};

const endpoint = '/api/linked/launch-coin';
const usd = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
const money = (value?: number) => value == null ? '—' : usd.format(value);

export function LaunchCoin({api, admin}: {api: Api; admin: boolean}) {
  const [coin, setCoin] = useState<Coin>();
  const [editing, setEditing] = useState(false);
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

  if (!admin && (!coin || coin.status === 'unconfigured')) return null;
  return <section className="card">
    <div className="section-head"><h2>📈 Launch coin</h2>{admin && <button onClick={() => {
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
    {coin?.status === 'live' && <>
      <h3>{coin.symbol} · ${coin.price}</h3>
      <dl><dt>24h change</dt><dd>{coin.change == null ? '—' : `${coin.change}%`}</dd>
      <dt>24h volume</dt><dd>{money(coin.volume)}</dd>
      <dt>Pool liquidity</dt><dd>{money(coin.liquidity)}</dd></dl>
       {coin.chart && <>
        <iframe key={coin.chart} title={`${coin.symbol || 'Launch coin'} live price chart`}
          src={coin.chart + '?embed=1&theme=dark&info=0&trades=0'}
          loading="lazy" referrerPolicy="no-referrer" width="100%" height={300} style={{border: 0}}/>
        <a href={coin.chart} target="_blank" rel="noreferrer">Open full chart ↗</a>
      </>}
      {coin.updated && <p className="muted">DEX Screener · Checked {new Date(coin.updated * 1000).toLocaleTimeString()}</p>}
    </>}
    {coin?.status === 'awaiting_pool' && <p className="muted">Waiting for an indexed trading pool.</p>}
    {coin?.status === 'unavailable' && <p className="muted">Market data is temporarily unavailable.</p>}
    {coin?.status === 'unconfigured' && <p className="muted">Add the coin’s contract when it’s available.</p>}
  </section>;
}
