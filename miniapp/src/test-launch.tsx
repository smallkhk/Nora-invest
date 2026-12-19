import {useEffect, useState} from 'react';
import {createPublicClient, createWalletClient, custom, erc20Abi, formatEther, http,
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
  const [liquidityHash, setLiquidityHash] = useState<Hex>();
  const [review, setReview] = useState<'deploy' | 'liquidity'>();
  const [published, setPublished] = useState(false);
  const walletReady = !!provider && !!address && onBsc;
  const validAmounts = decimal.test(tokens) && decimal.test(quote) &&
    parseEther(tokens) > 0n && parseEther(tokens) <= parseEther(totalSupply) && parseEther(quote) > 0n;

  useEffect(() => {
    if (!logo) { setPreview(''); return; }
    const url = URL.createObjectURL(logo);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [logo]);

  async function run(task: () => Promise<void>) {
    setError('');
    setStage('Preparing…');
    try { await task(); }
    catch (failure) { setError(failure instanceof Error ? failure.message.split('\n')[0] : 'Request failed.'); }
    finally { setStage(''); }
  }

  async function wallet() {
    if (!provider || !address || !onBsc) throw new Error('Connect your wallet on BNB Smart Chain mainnet.');
    const client = createWalletClient({chain: bsc, account: address, transport: custom(provider)});
    const [chain, accounts] = await Promise.all([provider.request({method: 'eth_chainId'}), client.getAddresses()]);
    if (walletChainId(chain) !== BSC_CHAIN_ID || accounts[0]?.toLowerCase() !== address.toLowerCase()) {
      throw new Error('The wallet account or network changed. Reconnect before confirming.');
    }
    return {client, owner: address};
  }

  async function readDeployment(hash: Hex) {
    const receipt = await market.waitForTransactionReceipt({hash, confirmations: 2, timeout: 90000});
    if (receipt.status !== 'success' || !receipt.contractAddress) {
      setDeployHash(undefined);
      throw new Error('Token deployment did not succeed.');
    }
    setToken(receipt.contractAddress);
  }

  async function deploy() {
    const {client, owner} = await wallet();
    const abi = artifact.abi as Abi;
    const data = artifact.bytecode as Hex;
    const args = [name.trim(), symbol.trim().toUpperCase()];
    const {encodeDeployData} = await import('viem');
    const gas = await market.estimateGas({account: owner, data: encodeDeployData({abi, bytecode: data, args})});
    setStage('Confirm token deployment in your wallet…');
    const hash = await client.deployContract({abi, bytecode: data, args, gas: gas * 120n / 100n});
    setDeployHash(hash);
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

  async function approve(asset: Address, amount: bigint) {
    const {client, owner} = await wallet();
    const allowance = await market.readContract({address: asset, abi: erc20Abi, functionName: 'allowance', args: [owner, router]});
    if (allowance >= amount) return;
    const {request} = await market.simulateContract({address: asset, abi: erc20Abi,
      functionName: 'approve', args: [router, amount], account: owner});
    const hash = await client.writeContract(request);
    const receipt = await market.waitForTransactionReceipt({hash, timeout: 90000});
    if (receipt.status !== 'success') throw new Error('PancakeSwap approval failed.');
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
    setStage('Approve the exact token amount in your wallet…');
    await approve(token, tokenAmount);
    setStage('Approve the exact USDT amount in your wallet…');
    await approve(usdt, quoteAmount);
    await initialPool(token);
    const {client} = await wallet();
    const {request} = await market.simulateContract({
      address: router, abi: routerAbi, functionName: 'addLiquidity', account: owner,
      args: [token, usdt, tokenAmount, quoteAmount, tokenAmount, quoteAmount, owner, BigInt(Math.floor(Date.now() / 1000) + 600)],
    });
    setStage('Confirm adding liquidity in your wallet…');
    const hash = await client.writeContract(request);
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

  return <div className="receipt">
    <h3>Mainnet test launch</h3>
    <p>BNB Smart Chain · {supplyLabel} fixed-supply tokens · PancakeSwap V2 / USDT</p>
    <p className="muted">Deploys a plain ERC-20. Initial pool liquidity goes to your wallet unlocked. Wallet confirmations use real BNB for gas.</p>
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
    {token && <p><a href={explorer + 'token/' + token} target="_blank" rel="noreferrer">Token contract ↗</a></p>}
    {token && !liquidityHash && !review && <button disabled={!!stage || !validAmounts}
      onClick={() => setReview('liquidity')}>Review adding liquidity</button>}
    {liquidityHash && <p><a href={explorer + 'tx/' + liquidityHash} target="_blank" rel="noreferrer">Liquidity transaction ↗</a></p>}
    {review && <div>
      <p>{review === 'deploy' ? `Mint ${supplyLabel} ${symbol.toUpperCase()} (${name.trim()}) to your connected wallet?`
        : `Add ${tokens} tokens and ${quote} USDT, with unlocked LP tokens sent to the connected wallet?`}</p>
      {!walletReady && <p role="status">{address
        ? 'Switch to BNB Smart Chain mainnet in Launch wallet above to continue.'
        : 'Connect a wallet in Launch wallet above to continue.'}</p>}
      <button className="primary" disabled={!walletReady || !!stage} onClick={() => {
        const action = review === 'deploy' ? deploy : addLiquidity;
        setReview(undefined); void run(action);
      }}>Confirm in wallet</button>
      <button onClick={() => setReview(undefined)}>Cancel</button>
    </div>}
    {token && <button disabled={!!stage || !!review || published} onClick={() => {
      if (window.confirm('Replace the featured token on the Nora Invest dashboard?')) void run(publish);
    }}>{published ? 'Published' : 'Publish token and logo to Nora Invest'}</button>}
  </div>;
}
