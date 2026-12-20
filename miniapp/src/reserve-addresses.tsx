import {useEffect, useState} from 'react';
import {walletChainId} from './launch-network';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
export type Network = 'ETH' | 'BSC' | 'BTC' | 'TRON';
type AddressRow = {network: Network; address: string};
type Wallet = {request(args: {method: string}): Promise<unknown>};
const endpoint = '/api/linked/reserve-addresses';
const labels = {ETH: 'Ethereum', BSC: 'BNB Smart Chain', BTC: 'Bitcoin', TRON: 'Tron (TRC-20)'};
const ids = {ETH: 1, BSC: 56};

export function ReserveAddresses({api, fixedNetwork, onSaved}: {
  api: Api; fixedNetwork?: Network; onSaved?: (address: string, existing?: boolean) => void;
}) {
  const [network, setNetwork] = useState<Network>(fixedNetwork ?? 'ETH');
  const [addresses, setAddresses] = useState<AddressRow[]>([]);
  const [projectId, setProjectId] = useState('');
  const [address, setAddress] = useState('');
  const [review, setReview] = useState(false);
  const [pin, setPin] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<AddressRow>();

  useEffect(() => {
    let mounted = true;
    api<{addresses: AddressRow[]; project_id: string}>(endpoint).then(result => {
      if (mounted) {setAddresses(result.addresses); setProjectId(result.project_id);}
    }).catch(() => {if (mounted) setError('Could not load saved addresses.');});
    return () => {mounted = false;};
  }, [api]);

  async function connect() {
    if (network !== 'ETH' && network !== 'BSC') return;
    const chain = ids[network];
    setBusy(true);
    setError('');
    setSaved(undefined);
    try {
      const injected = (window as Window & {ethereum?: Wallet}).ethereum;
      let accounts: unknown;
      let networkId: unknown;
      if (injected) {
        accounts = await injected.request({method: 'eth_requestAccounts'});
        networkId = await injected.request({method: 'eth_chainId'});
      } else {
        if (!projectId) throw new Error('WalletConnect is unavailable. Paste your address to continue.');
        const {EthereumProvider} = await import('@walletconnect/ethereum-provider');
        const provider = await EthereumProvider.init({
          projectId, chains: [chain], methods: ['eth_accounts', 'eth_chainId'], optionalMethods: [],
          showQrModal: true,
          metadata: {name: 'Nora Invest', description: 'Read a reserve payout address',
            url: window.location.origin, icons: []},
        });
        if (!provider.session) await provider.connect();
        accounts = await provider.request({method: 'eth_accounts'});
        networkId = await provider.request({method: 'eth_chainId'});
      }
      if (walletChainId(networkId) !== chain) throw new Error('Switch your wallet to ' + labels[network] + ' and try again.');
      const selected = Array.isArray(accounts) ? accounts[0] : undefined;
      if (typeof selected !== 'string' || !/^0x[0-9a-f]{40}$/i.test(selected)) {
        throw new Error('The wallet did not share a valid address.');
      }
      setAddress(selected);
      setReview(true);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not read the wallet address.');
    } finally {setBusy(false);}
  }

  async function saveAddress() {
    setBusy(true);
    setError('');
    try {
      const result = await api<AddressRow>(endpoint, {
        method: 'PUT', body: JSON.stringify({network, address: address.trim(), pin}),
      });
      setAddresses(previous => [...previous.filter(row => row.network !== result.network), result]);
      setSaved(result);
      setReview(false);
      setAddress('');
      onSaved?.(result.address);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the address.');
    } finally {setPin(''); setBusy(false);}
  }

  const savedForPool = fixedNetwork && addresses.find(row => row.network === fixedNetwork);

  return <section className="card">
    {fixedNetwork ? <h2>Add payout address</h2> : <h1>Reserve payout addresses</h1>}
    <p className="muted">Save a destination for future payouts. No fee and no funds move when you save.</p>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status"><b>Address added to reserve</b> · {labels[saved.network]}</p>}
    {savedForPool && !review && <div className="receipt">
      <b>Saved payout address</b>
      <p style={{overflowWrap: 'anywhere'}}>{savedForPool.address}</p>
      <button type="button" disabled={busy} onClick={() => onSaved?.(savedForPool.address, true)}>
        Use saved address
      </button>
    </div>}
    <form onSubmit={event => {
      event.preventDefault();
      if (review) void saveAddress();
      else if (address.trim()) {setError(''); setReview(true);}
    }}>
      {fixedNetwork ? <p><b>{labels[network]}</b> mainnet</p> : <label>Network<select disabled={busy || review} value={network} onChange={event => {
        setNetwork(event.target.value as Network); setAddress(''); setError(''); setSaved(undefined);
      }}>
        {Object.entries(labels).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
      </select></label>}
      <label>Payout address<input required maxLength={100} autoComplete="off" spellCheck={false}
        readOnly={review || busy} value={address} onChange={event => {setAddress(event.target.value); setSaved(undefined);}}/></label>
      {!review && (network === 'ETH' || network === 'BSC') && <button type="button" disabled={busy} onClick={() => void connect()}>Connect wallet</button>}
      {review && <p>Confirm this address on <b>{labels[network]} mainnet</b>.</p>}
      {review && <label>Transaction PIN<input type="password" inputMode="numeric" autoComplete="off"
        required pattern="[0-9]{6}" maxLength={6} value={pin} onChange={event => setPin(event.target.value)}/></label>}
      <button className="primary" disabled={busy || !address.trim() || (review && !/^[0-9]{6}$/.test(pin))}>{review ? 'Save address' : 'Review address'}</button>
      {review && <button type="button" disabled={busy} onClick={() => {setReview(false); setPin('');}}>Edit address</button>}
    </form>
    {!fixedNetwork && !!addresses.length && <div className="stack">
      <h2>Saved addresses</h2>
      {addresses.map(row => <div className="receipt" key={row.network}><b>{labels[row.network]}</b>
        <p style={{overflowWrap: 'anywhere'}}>{row.address}</p></div>)}
    </div>}
  </section>;
}
