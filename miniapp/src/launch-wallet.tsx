import {lazy, Suspense, useEffect, useRef, useState} from 'react';

import type {Address, EIP1193Provider} from 'viem';
import {BSC_CHAIN_HEX, BSC_CHAIN_ID, walletChainId} from './launch-network';
const TestLaunch = lazy(() => import('./test-launch'));
const FlapLaunch = lazy(() => import('./flap-launch'));
type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
type Wallet = {
  request(args: {method: string; params?: unknown[]}): Promise<unknown>;
  on?(event: string, callback: () => void): void;
  removeListener?(event: string, callback: () => void): void;
  disconnect?(): Promise<void>;
};
type Connection = {wallet: Wallet; remote: boolean};

async function identity(wallet: Wallet) {
  const [accounts, chain] = await Promise.all([
    wallet.request({method: 'eth_accounts'}),
    wallet.request({method: 'eth_chainId'}),
  ]);
  const address = Array.isArray(accounts) ? accounts[0] : null;
  if (typeof address !== 'string' || !/^0x[0-9a-fA-F]{40}$/.test(address)) return;
  const network = walletChainId(chain);
  return {address, network, onBsc: network === BSC_CHAIN_ID};
}

export function LaunchWallet({api, onPublished}: {api: Api; onPublished: () => void}) {
  const [showTest, setShowTest] = useState(false);
  const [showFlap, setShowFlap] = useState(true);
  const [connection, setConnection] = useState<Connection>();
  const [account, setAccount] = useState<Awaited<ReturnType<typeof identity>>>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(false);
  const current = useRef<Connection | undefined>(undefined);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      const connected = current.current;
      if (connected?.remote) void connected.wallet.disconnect?.().catch(() => {});
    };
  }, []);

  useEffect(() => {
    if (!connection) return;
    let listening = true;
    const {wallet} = connection;
    let revision = 0;
    const update = async () => {
      const request = ++revision;
      try {
        const value = await identity(wallet);
        if (listening && request === revision) setAccount(value);
      } catch {
        if (listening && request === revision) setAccount(undefined);
      }
    };
    const resume = () => {if (!document.hidden) void update();};
    const disconnected = () => {
      ++revision;
      current.current = undefined;
      setConnection(undefined);
      setAccount(undefined);
    };
    wallet.on?.('accountsChanged', update);
    wallet.on?.('chainChanged', update);
    wallet.on?.('disconnect', disconnected);
    window.addEventListener('focus', resume);
    document.addEventListener('visibilitychange', resume);
    return () => {
      listening = false;
      window.removeEventListener('focus', resume);
      document.removeEventListener('visibilitychange', resume);
      wallet.removeListener?.('accountsChanged', update);
      wallet.removeListener?.('chainChanged', update);
      wallet.removeListener?.('disconnect', disconnected);
    };
  }, [connection]);

  async function connect() {
    setBusy(true);
    setError('');
    let next: Connection | undefined;
    try {
      const injected = (window as Window & {ethereum?: Wallet}).ethereum;
      if (injected) {
        next = {wallet: injected, remote: false};
        await injected.request({method: 'eth_requestAccounts'});
      } else {
        const config = await api<{project_id: string}>('/api/linked/launch-wallet');
        if (!config.project_id) throw new Error('WalletConnect needs a project ID on the server.');
        const {EthereumProvider} = await import('@walletconnect/ethereum-provider');
        const provider = await EthereumProvider.init({
          projectId: config.project_id,
          chains: [BSC_CHAIN_ID],
          showQrModal: true,
          metadata: {name: 'Nora Invest', description: 'Admin token launch',
            url: window.location.origin, icons: []},
        });
        next = {wallet: provider, remote: true};
        if (!provider.session) await provider.connect();
      }
      const value = await identity(next.wallet);
      if (!value) throw new Error('The wallet did not share an account.');
      if (active.current) {
        current.current = next;
        setConnection(next);
        setAccount(value);
        return;
      }
    } catch (failure) {
      if (active.current) setError(failure instanceof Error ? failure.message : 'Could not connect wallet.');
    } finally {
      if (active.current) setBusy(false);
    }
    if (next?.remote) await next.wallet.disconnect?.().catch(() => {});
  }

  async function switchNetwork() {
    if (!connection) return;
    setBusy(true);
    setError('');
    try {
      await connection.wallet.request({method: 'wallet_switchEthereumChain', params: [{chainId: BSC_CHAIN_HEX}]});
      setAccount(await identity(connection.wallet));
    } catch {
      setError('Switch to BNB Smart Chain mainnet in your wallet, then return here.');
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    if (connection?.remote) await connection.wallet.disconnect?.().catch(() => {});
    current.current = undefined;
    setConnection(undefined);
    setAccount(undefined);
    setError('');
  }

  return <div className="receipt">
    <h3>Launch wallet</h3>
    {account && <>
      <p style={{overflowWrap: 'anywhere'}}>{account.address}</p>
      <p>{account.onBsc ? 'BNB Smart Chain mainnet (56)' : `Wallet reports chain ${account.network ?? 'unknown'}. Launch requires BNB Smart Chain mainnet (56).`}</p>
    </>}
    {error && <p role="alert">{error}</p>}
    {connection ? <>
      {!account?.onBsc && <button disabled={busy} onClick={() => void switchNetwork()}>Switch network</button>}
      <button disabled={busy} onClick={async () => {
        setBusy(true); setError('');
        try {setAccount(await identity(connection.wallet));}
        catch {setError('Could not read the wallet network. Reconnect and try again.');}
        finally {setBusy(false);}
      }}>Check network</button>
      <button disabled={busy} onClick={() => void disconnect()}>Disconnect</button>
    </> : <button disabled={busy} onClick={() => void connect()}>
      {busy ? 'Connecting…' : 'Connect wallet'}
    </button>}
    <button aria-expanded={showTest} onClick={() => setShowTest(!showTest)}>
      {showTest ? 'Hide mainnet test launch' : 'Mainnet test launch'}
    </button>
    {showTest && <Suspense fallback={<p>Loading launch form…</p>}>
      <TestLaunch api={api} provider={connection?.wallet as EIP1193Provider | undefined}
        address={account?.address as Address | undefined} onBsc={account?.onBsc === true} onPublished={onPublished}/>
    </Suspense>}
    <button aria-expanded={showFlap} onClick={() => setShowFlap(!showFlap)}>
      {showFlap ? 'Hide curve launch' : 'Launch on bonding curve'}
    </button>
    {showFlap && <Suspense fallback={<p>Loading curve launch…</p>}>
      <FlapLaunch api={api} provider={connection?.wallet as EIP1193Provider | undefined}
        address={account?.address as Address | undefined} onBsc={account?.onBsc === true}/>
    </Suspense>}
  </div>;
}
