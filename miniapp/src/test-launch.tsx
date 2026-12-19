import {useEffect, useState} from 'react';
import {createPublicClient, encodeFunctionData, erc20Abi, formatEther, http, decodeEventLog, toHex,
  parseAbi, parseEther, zeroAddress, type Abi, type Address, type EIP1193Provider, type Hex} from 'viem';
import {bsc} from 'viem/chains';
import {BSC_CHAIN_ID, walletChainId} from './launch-network';
import artifact from './test-token-artifact.json';

type Api = <T>(path: string, options?: RequestInit) => Promise<T>;
const router = '0x10ED43C718714eb63d5aA57B78B54704E256024E';
const usdt = '0x55d398326f99059fF775485246999027B3197955';
const totalSupply = '100000';
const supplyLabel = Number(totalSupply).toLocaleString('en-US');
const market = createPublicClient({chain: bsc, transport: http('https://bsc-rpc.publicnode.com')});
const factoryAbi = parseAbi(['function getPair(address,address) view returns (address)']);
const routerAbi = parseAbi([
  'function factory() view returns (address)',
  'function addLiquidity(address,address,uint256,uint256,uint256,uint256,address,uint256) returns (uint256,uint256,uint256)',
]);
const pairAbi = parseAbi(['function getReserves() view returns (uint112,uint112,uint32)']);
const explorer = 'https://bscscan.com/';
const decimal = /^[0-9]{1,12}(\.[0-9]{1,18})?$/;

export default function TestLaunch({api, provider, address, onBsc, onPublished}: {
  api: Api; provider?: EIP1193Provider; address?: Address; onBsc: boolean; onPublished: () => void;
}) {
  const [factory, setFactory] = useState<Address>();
  const [name, setName] = useState('');
  const [symbol, setSymbol] = useState('TEST');
  const [tokens, setTokens] = useState('10');
  const [quote, setQuote] = useState('1');
  const [logo, setLogo] = useState<File>();
  const [preview, setPreview] = useState('');
  const [token, setToken] = useState<Address>();
  const [stage, setStage] = useState('');
  const [error, setError] = useState('');
  const [deployHash, setDeployHash] = useState<Hex>();
  const [recovery, setRecovery] = useState('');
  const [liquidityHash, setLiquidityHash] = useState<Hex>();
  const [allowances, setAllowances] = useState<{token: bigint; usdt: bigint}>();
  const [approvalHash, setApprovalHash] = useState<Hex>();
  const [review, setReview] = useState<'deploy' | 'liquidity'>();
  const [published, setPublished] = useState(false);
  const receiptKey = factory && address
    ? `nora-test-deploy:${factory.toLowerCase()}:${address.toLowerCase()}` : undefined;
  const walletReady = !!provider && !!address && onBsc;
  const validAmounts = decimal.test(tokens) && decimal.test(quote) &&
    parseEther(tokens) > 0n && parseEther(tokens) <= parseEther(totalSupply) && parseEther(quote) > 0n;

  useEffect(() => {
    let active = true;
    api<{factory: Address | ''}>('/api/linked/launch-wallet').then(config => {
      if (active) setFactory(config.factory || undefined);
    }).catch(() => {if (active) setError('Could not load the factory configuration.');});
    return () => {active = false;};
  }, [api]);

  useEffect(() => {
    if (!logo) { setPreview(''); return; }
    const url = URL.createObjectURL(logo);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [logo]);

  useEffect(() => {
    if (!receiptKey) return;
    try {
      const saved = localStorage.getItem(receiptKey);
      if (saved && /^0x[0-9a-f]{64}$/i.test(saved)) setRecovery(saved);
    } catch {
      // Public transaction hashes can still be entered manually.
    }
  }, [receiptKey]);

  function rememberDeployment(hash: Hex) {
    setDeployHash(hash);
    setRecovery(hash);
    if (!receiptKey) return;
    try {localStorage.setItem(receiptKey, hash);}
    catch { /* Continue with the current session. */ }
  }

  useEffect(() => {
    if (review !== 'liquidity' || !token || !address) return;
    let active = true;
    let checking = false;
    async function refresh() {
      if (!token || !address || document.hidden || checking) return;
      checking = true;
      try {
        const current = await readAllowances(token, address);
        if (active) setAllowances(current);
      } catch {
        // Keep the last known amounts; the action checks again before sending.
      } finally {checking = false;}
    }
    setAllowances(undefined);
    void refresh();
    const timer = window.setInterval(refresh, 5000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [review, token, address]);

  async function run(task: () => Promise<void>) {
    setError('');
    setStage('Preparing…');
    try { await task(); }
    catch (failure) { setError(failure instanceof Error ? failure.message.split('\n')[0] : 'Request failed.'); }
    finally { setStage(''); }
  }

  async function wallet() {
    if (!provider || !address || !onBsc) throw new Error('Connect your wallet on BNB Smart Chain mainnet.');
    const [chain, accounts] = await Promise.all([
      provider.request({method: 'eth_chainId'}), provider.request({method: 'eth_accounts'}),
    ]);
    if (walletChainId(chain) !== BSC_CHAIN_ID || accounts[0]?.toLowerCase() !== address.toLowerCase()) {
      throw new Error('The wallet account or network changed. Reconnect before confirming.');
    }
    return {provider, owner: address};
  }

  async function readDeployment(hash: Hex) {
    if (!factory || !address) throw new Error('Connect the wallet that approved this deployment.');
    const receipt = await market.waitForTransactionReceipt({hash, confirmations: 2, timeout: 90000});
    if (receipt.to?.toLowerCase() !== factory.toLowerCase() ||
        receipt.from.toLowerCase() !== address.toLowerCase()) {
      throw new Error('This transaction must be from the connected wallet to the Nora Invest factory.');
    }
    if (receipt.status !== 'success') {
      setDeployHash(undefined);
      throw new Error('Token deployment did not succeed.');
    }
    const deploymentEvent = parseAbi(['event TokenCreated(address indexed creator, address indexed token)']);
    for (const log of receipt.logs) {
      if (log.address.toLowerCase() !== factory?.toLowerCase()) continue;
      const decoded = decodeEventLog({abi: deploymentEvent, data: log.data, topics: log.topics});
      if (decoded.args.creator.toLowerCase() === receipt.from.toLowerCase()) {
        rememberDeployment(hash);
        setToken(decoded.args.token);
        return;
      }
    }
    throw new Error('No token creation event was found. Check the transaction before retrying.');
  }

  async function sendContractCall(to: Address, data: Hex) {
    const {owner} = await wallet();
    const [estimate, nonce] = await Promise.all([
      market.estimateGas({account: owner, to, data}),
      market.getTransactionCount({address: owner, blockTag: 'pending'}),
    ]);
    const {provider} = await wallet();
    return provider.request({method: 'eth_sendTransaction', params: [{
      from: owner, to, data, chainId: toHex(BSC_CHAIN_ID), nonce: toHex(nonce),
      gas: toHex(estimate * 120n / 100n), value: '0x0',
    }]});
  }

  async function deploy() {
    if (!factory) throw new Error('The token factory is not configured.');
    const bytecode = await market.getCode({address: factory});
    if (bytecode?.toLowerCase() !== artifact.runtime.toLowerCase()) {
      throw new Error('Factory code does not match the Nora Invest build.');
    }
    const data = encodeFunctionData({
      abi: artifact.abi as Abi, functionName: 'createToken', args: [name.trim(), symbol.trim().toUpperCase()],
    });
    setStage('Confirm token deployment in your wallet…');
    const hash = await sendContractCall(factory, data);
    rememberDeployment(hash);
    setStage('Waiting for deployment confirmation…');
    await readDeployment(hash);
  }

  async function initialPool(expectedToken: Address) {
    const factory = await market.readContract({address: router, abi: routerAbi, functionName: 'factory'});
    const pair = await market.readContract({address: factory, abi: factoryAbi, functionName: 'getPair', args: [expectedToken, usdt]});
    if (pair !== zeroAddress) {
      const [first, second] = await market.readContract({address: pair, abi: pairAbi, functionName: 'getReserves'});
      if (first || second) throw new Error('This pool already has liquidity. The initial-price flow cannot be used.');
    }
  }

  async function readAllowances(asset: Address, owner: Address) {
    const [tokenAllowance, quoteAllowance] = await Promise.all(([asset, usdt] as Address[]).map(assetAddress =>
      market.readContract({address: assetAddress, abi: erc20Abi, functionName: 'allowance', args: [owner, router]})));
    return {token: tokenAllowance, usdt: quoteAllowance};
  }

  async function approve(side: 'token' | 'usdt') {
    if (!token || !validAmounts) return;
    const {owner} = await wallet();
    const current = await readAllowances(token, owner);
    setAllowances(current);
    const amount = parseEther(side === 'token' ? tokens : quote);
    if (current[side] >= amount) return;
    const asset = side === 'token' ? token : usdt;
    await initialPool(token);
    const data = encodeFunctionData({abi: erc20Abi, functionName: 'approve', args: [router, amount]});
    setStage(`Approve ${side === 'token' ? 'the launch token' : 'USDT'} in Trust Wallet, then return here…`);
    const hash = await sendContractCall(asset, data);
    setApprovalHash(hash);
    setStage('Waiting for approval confirmation…');
    const receipt = await market.waitForTransactionReceipt({hash, timeout: 25000});
    if (receipt.status !== 'success') throw new Error('PancakeSwap approval reverted.');
    setAllowances(await readAllowances(token, owner));
  }

  async function addLiquidity() {
    if (!token || !validAmounts) return;
    const {owner} = await wallet();
    const tokenAmount = parseEther(tokens);
    const quoteAmount = parseEther(quote);
    const [tokenBalance, usdtBalance] = await Promise.all([token, usdt as Address].map(asset =>
      market.readContract({address: asset, abi: erc20Abi, functionName: 'balanceOf', args: [owner]})));
    if (tokenBalance < tokenAmount || usdtBalance < quoteAmount) throw new Error('Wallet balance is too low for this deposit.');
    await initialPool(token);
    const current = await readAllowances(token, owner);
    setAllowances(current);
    if (current.token < tokenAmount || current.usdt < quoteAmount) {
      throw new Error('Both on-chain approvals must be confirmed before adding liquidity.');
    }
    const data = encodeFunctionData({
      abi: routerAbi, functionName: 'addLiquidity',
      args: [token, usdt, tokenAmount, quoteAmount, tokenAmount, quoteAmount, owner, BigInt(Math.floor(Date.now() / 1000) + 600)],
    });
    setStage('Confirm adding liquidity in your wallet…');
    const hash = await sendContractCall(router, data);
    setLiquidityHash(hash);
    setStage('Waiting for pool confirmation…');
    const receipt = await market.waitForTransactionReceipt({hash, confirmations: 2, timeout: 90000});
    if (receipt.status !== 'success') {
      setLiquidityHash(undefined);
      throw new Error('Liquidity was not added. Check the transaction before retrying.');
    }
  }

  async function publish() {
    if (!token) return;
    await api('/api/linked/launch-coin', {method: 'PUT', body: JSON.stringify({chain: 'bsc', contract: token})});
    onPublished();
    if (logo) await api('/api/linked/launch-coin/logo/bsc/' + token,
      {method: 'PUT', headers: {'Content-Type': 'application/octet-stream'}, body: logo});
    setPublished(true);
    onPublished();
  }

  const tokenApproved = !!allowances && validAmounts && allowances.token >= parseEther(tokens);
  const usdtApproved = !!allowances && validAmounts && allowances.usdt >= parseEther(quote);

  return <div className="receipt">
    <h3>Mainnet test launch</h3>
    <p>BNB Smart Chain · {supplyLabel} fixed-supply tokens · PancakeSwap V2 / USDT</p>
    <p className="muted">Deploys a plain ERC-20. Initial pool liquidity goes to your wallet unlocked. Wallet confirmations use real BNB for gas.</p>
    {!factory && <p className="muted">Connect a deployed mainnet factory to enable signing.</p>}
    {error && <p role="alert">{error}</p>}{stage && <p role="status">{stage}</p>}
    <fieldset disabled={!!stage || !!review}>
      {!deployHash && <>
        <label>Token name<input maxLength={48} value={name} placeholder="Enter your test name"
          onChange={event => setName(event.target.value)}/></label>
        <label>Ticker<input maxLength={10} value={symbol} onChange={event => setSymbol(event.target.value)}/></label>
      </>}
      <label>Logo image<input type="file" accept="image/png,image/jpeg,image/webp" onChange={event => {
        const file = event.target.files?.[0];
        if (file && file.size > 2097152) {setError('Choose a logo under 2 MB.'); event.target.value = ''; return;}
        setLogo(file); setPublished(false);
      }}/></label>
      {preview && <img src={preview} alt="Token logo preview" width={48} height={48}/>}
      <p className="muted">The logo is hosted in Nora Invest when you publish the token.</p>
      <label>Tokens for the pool<input inputMode="decimal" value={tokens} onChange={event => setTokens(event.target.value)}/></label>
      <label>USDT for the pool<input inputMode="decimal" value={quote} onChange={event => setQuote(event.target.value)}/></label>
      {validAmounts && <p>Initial quote: {formatEther(parseEther(quote) * 10n ** 18n / parseEther(tokens))} USDT per token</p>}
    </fieldset>
    {!deployHash && !review && <button disabled={!!stage || !name.trim() || !/^[A-Za-z0-9]{2,10}$/.test(symbol)}
      onClick={() => setReview('deploy')}>Review deploy</button>}
    {deployHash && <p><a href={explorer + 'tx/' + deployHash} target="_blank" rel="noreferrer">Deployment transaction ↗</a></p>}
    {deployHash && !token && !stage && <button onClick={() => void run(() => readDeployment(deployHash))}>Check deployment</button>}
    {!token && !stage && !review && <details open={recovery ? true : undefined}>
      <summary>Recover a deployment from Trust Wallet</summary>
      <form onSubmit={event => {
        event.preventDefault();
        const hash = recovery.match(/0x[0-9a-f]{64}(?![0-9a-f])/i)?.[0] as Hex | undefined;
        if (hash) void run(() => readDeployment(hash));
        else setError('Paste the transaction hash or its BscScan link from Trust Wallet.');
      }}>
        <label>Transaction hash or BscScan link<input value={recovery} onChange={event => setRecovery(event.target.value)}
          maxLength={300} placeholder="0x…"/></label>
        <button disabled={!factory || !address || !recovery.trim()}>Recover deployment</button>
      </form>
    </details>}
    {token && <p role="status">Token deployment confirmed. <a href={explorer + 'token/' + token}
      target="_blank" rel="noreferrer">{token} ↗</a></p>}
    {token && !liquidityHash && !review && <button disabled={!!stage || !validAmounts}
      onClick={() => setReview('liquidity')}>Review adding liquidity</button>}
    {liquidityHash && <p><a href={explorer + 'tx/' + liquidityHash} target="_blank" rel="noreferrer">Liquidity transaction ↗</a></p>}
    {review && <div>
      <p>{review === 'deploy' ? `Mint ${supplyLabel} ${symbol.toUpperCase()} (${name.trim()}) to your connected wallet?`
        : `Add ${tokens} tokens and ${quote} USDT, with unlocked LP tokens sent to the connected wallet?`}</p>
      {!walletReady && <p role="status">{address
        ? 'Switch to BNB Smart Chain mainnet in Launch wallet above to continue.'
        : 'Connect a wallet in Launch wallet above to continue.'}</p>}
      {review === 'deploy' ? <button className="primary" disabled={!walletReady || !!stage || !factory} onClick={() => {
        setReview(undefined); void run(deploy);
      }}>Confirm in wallet</button> : <>
        <dl><dt>Launch token</dt><dd>{allowances ? tokenApproved ? 'Approved' : 'Approval needed' : 'Checking…'}</dd>
          <dt>USDT</dt><dd>{allowances ? usdtApproved ? 'Approved' : 'Approval needed' : 'Checking…'}</dd></dl>
        {approvalHash && <p><a href={explorer + 'tx/' + approvalHash} target="_blank" rel="noreferrer">Latest approval ↗</a></p>}
        {allowances && !tokenApproved && <button disabled={!walletReady || !!stage}
          onClick={() => void run(() => approve('token'))}>Approve launch token</button>}
        {allowances && !usdtApproved && <button disabled={!walletReady || !!stage}
          onClick={() => void run(() => approve('usdt'))}>Approve USDT</button>}
        <button className="primary" disabled={!walletReady || !!stage || !!liquidityHash || !tokenApproved || !usdtApproved}
          onClick={() => void run(addLiquidity)}>Add Liquidity in Trust Wallet</button>
      </>}
      <button disabled={!!stage} onClick={() => setReview(undefined)}>Close review</button>
    </div>}
    {token && <button disabled={!!stage || !!review || published} onClick={() => {
      if (window.confirm('Replace the featured token on the Nora Invest dashboard?')) void run(publish);
    }}>{published ? 'Published' : 'Publish token and logo to Nora Invest'}</button>}
  </div>;
}
