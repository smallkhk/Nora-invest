import {useEffect, useState} from 'react';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Fields = {
  start_price: string; end_price: string; allocation: string; seed_reserve: string; lock_days: string;
};
type Draft = Omit<Fields, 'allocation' | 'lock_days'> & {
  allocation: number; lock_days: number; estimated_proceeds: string;
  estimated_total_reserve: string; reserve_asset: string;
};
const endpoint = '/api/linked/launch-coin/curve';
const initial = {start_price: '', end_price: '', allocation: '', seed_reserve: '0', lock_days: ''};
const decimal = '[0-9]{1,12}([.][0-9]{1,18})?';

export function CurveDraft({api, chain, contract}: {api: Api; chain: string; contract: string}) {
  const [fields, setFields] = useState<Fields>(initial);
  const [draft, setDraft] = useState<Draft>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(true);
  const [ready, setReady] = useState(false);
  const unit = chain === 'ethereum' ? 'ETH' : 'BNB';

  useEffect(() => {
    let active = true;
    api<{draft: Draft | null}>(endpoint).then(({draft: saved}) => {
      if (!active) return;
      if (saved) {
        setDraft(saved);
        setFields({start_price: saved.start_price, end_price: saved.end_price,
          allocation: String(saved.allocation), seed_reserve: saved.seed_reserve,
          lock_days: String(saved.lock_days)});
      }
      setReady(true);
    }).catch(() => {
      if (active) setError('Could not load the curve draft. Reopen this panel to retry.');
    }).finally(() => {if (active) setBusy(false);});
    return () => {active = false;};
  }, [api]);

  function change(field: keyof Fields, value: string) {
    setFields(previous => ({...previous, [field]: value}));
    setDraft(undefined);
  }

  async function save() {
    setError('');
    setBusy(true);
    try {
      const result = await api<{draft: Draft}>(endpoint, {method: 'PUT', body: JSON.stringify({
        ...fields, allocation: Number(fields.allocation), lock_days: Number(fields.lock_days), chain, contract,
      })});
      setDraft(result.draft);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the curve draft.');
    } finally {
      setBusy(false);
    }
  }

  return <div className="receipt">
    <h3>Bonding curve draft</h3>
    <p className="muted">Model a linear price curve and plan the reserve and liquidity lock before an on-chain launch.</p>
    {error && <p role="alert">{error}</p>}
    <form onSubmit={event => {event.preventDefault(); void save();}}>
      <fieldset disabled={busy || !ready}>
        <label>Starting price ({unit} per token)<input required inputMode="decimal" pattern={decimal}
          value={fields.start_price} onChange={event => change('start_price', event.target.value)}/></label>
        <label>Final price ({unit} per token)<input required inputMode="decimal" pattern={decimal}
          value={fields.end_price} onChange={event => change('end_price', event.target.value)}/></label>
        <label>Tokens allocated to the curve<input required type="number" min={1} max={10 ** 12}
          value={fields.allocation} onChange={event => change('allocation', event.target.value)}/></label>
        <label>Planned seed reserve ({unit})<input required inputMode="decimal" pattern={decimal}
          value={fields.seed_reserve} onChange={event => change('seed_reserve', event.target.value)}/></label>
        <label>Planned liquidity lock after migration (days)<input required type="number" min={1} max={3650}
          value={fields.lock_days} onChange={event => change('lock_days', event.target.value)}/></label>
        <button className="primary">Save draft and calculate</button>
      </fieldset>
    </form>
    {draft && <dl>
      <dt>Proceeds at full allocation</dt><dd>{draft.estimated_proceeds} {unit}</dd>
      <dt>Reserve including planned seed</dt><dd>{draft.estimated_total_reserve} {unit}</dd>
    </dl>}
    {draft && <p className="muted">Estimates assume the full allocation sells along the curve, before fees or migration costs.</p>}
  </div>;
}
