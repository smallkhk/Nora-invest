import {tokenBrandError} from './token-branding';
import {useEffect, useState} from 'react';
import {createPublicClient, encodeFunctionData, getContractAddress, http, keccak256,
  parseAbi, parseEther, toHex, zeroAddress, zeroHash, type Address, type EIP1193Provider, type Hex} from 'viem';
import {bsc} from 'viem/chains';
import {BSC_CHAIN_ID, BSC_CHAIN_HEX, walletChainId} from './launch-network';

const portal = '0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0';
const implementation = '88881b6f03090462a969ec7f48385744eeb63333';
const cloneCode = ('0x3d602d80600a3d3981f3363d3d373d3d3d363d73' + implementation +
  '5af43d82803e903d91602b57fd5bf3') as Hex;
const cloneHash = keccak256(cloneCode);
const rpc = createPublicClient({chain: bsc, transport: http('https://bsc-rpc.publicnode.com')});
const abi = parseAbi([
  'function newTokenV7((string name,string symbol,string meta,uint8 dexThresh,bytes32 salt,uint8 migratorType,address quoteToken,uint256 quoteAmt,bytes permitData,bytes32 extensionID,bytes extensionData,uint8 dexId,uint16 buyTaxRate,uint16 sellTaxRate,uint64 taxDuration,uint64 antiFarmerDuration,address commissionReceiver,uint8 tokenVersion,(uint8 feeType,uint16 bps,address marketingAddress,address dividendToken,uint256 minimumShareBalance)[4] feeConfigs) params) payable returns (address)',
]);
const emptyFee = {feeType: 0, bps: 0, marketingAddress: zeroAddress, dividendToken: zeroAddress, minimumShareBalance: 0n};
async function candidate() {
  const random = crypto.getRandomValues(new Uint8Array(32));
  let salt = toHex(random);
  for (let step = 0; step < 1_000_000; step++) {
    const address = getContractAddress({from: portal, salt, bytecodeHash: cloneHash, opcode: 'CREATE2'});
    if (address.toLowerCase().endsWith('8888') && !await rpc.getCode({address})) return {address, salt};
    if (step % 8192 === 8191) await new Promise(resolve => setTimeout(resolve, 0));
    salt = keccak256(salt);
  }
  throw new Error('No launch address found. Try again.');
}

export default function FlapLaunch({api, provider, address, onBsc}: {
  api: <T>(path: string, options?: RequestInit) => Promise<T>;
  provider?: EIP1193Provider; address?: Address; onBsc: boolean;
}) {
  const [name, setName] = useState('');
  const [ticker, setTicker] = useState('');
  const [logo, setLogo] = useState<File>();
  const [preview, setPreview] = useState('');
  const [description, setDescription] = useState('');
  const [firstBuy, setFirstBuy] = useState('0');
  const [uploaded, setUploaded] = useState<{key: string; cid: string}>();
  const [review, setReview] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [hash, setHash] = useState<Hex>();
  const [token, setToken] = useState<Address>();
  const [confirmed, setConfirmed] = useState(false);
  const safeName = name.trim().normalize('NFC');
  const symbol = ticker.trim().normalize('NFC');
  const brandingKey = JSON.stringify([address, description.trim(), logo?.name, logo?.lastModified, logo?.size]);
  const metadata = uploaded?.key === brandingKey ? uploaded.cid : undefined;
  const validBuy = /^[0-9]{1,8}(\.[0-9]{1,18})?$/.test(firstBuy.trim());
  const brandIssue = tokenBrandError(safeName, symbol);
  const reviewIssue = brandIssue || (!logo ? 'Choose a token logo.' : !validBuy
    ? 'Enter a valid BNB amount, or 0 to skip the first buy.' : !address
    ? 'Connect your wallet above.' : !onBsc ? 'Switch your wallet to BNB Smart Chain mainnet.' : undefined);
  const valid = !brandIssue && !!logo && validBuy;

  useEffect(() => {
    if (!logo) {setPreview(''); return;}
    const url = URL.createObjectURL(logo);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [logo]);

  async function prepareBranding() {
    if (!logo || !address || !valid) return;
    setError('');
    if (metadata) {setReview(true); return;}
    setStatus('Uploading your token branding…');
    try {
      const search = new URLSearchParams({creator: address, description: description.trim()});
      const result = await api<{cid: string}>('/api/linked/launch-wallet/flap-metadata?' + search, {
        method: 'POST', body: logo, headers: {'Content-Type': 'application/octet-stream'},
      });
      setUploaded({key: brandingKey, cid: result.cid});
      setReview(true);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Flap could not receive the branding.');
    } finally {setStatus('');}
  }

  async function verify(tx: Hex, expected: Address) {
    const receipt = await rpc.waitForTransactionReceipt({hash: tx, confirmations: 2, timeout: 90000});
    if (receipt.status !== 'success' || receipt.to?.toLowerCase() !== portal ||
        receipt.from.toLowerCase() !== address?.toLowerCase() || !await rpc.getCode({address: expected})) {
      throw new Error('Flap launch could not be confirmed. Check the transaction before retrying.');
    }
    setConfirmed(true);
  }

  async function launch() {
    if (!provider || !address || !valid || !metadata || !onBsc || hash) return;
    const owner = address;
    const purchase = parseEther(firstBuy.trim());
    setError('');
    setStatus('Preparing the launch…');
    try {
      const {address: expected, salt} = await candidate();
      const params = {name: safeName, symbol, meta: metadata, dexThresh: 1, salt, migratorType: 3,
        quoteToken: zeroAddress, quoteAmt: purchase, permitData: '0x', extensionID: zeroHash, extensionData: '0x',
        dexId: 0, buyTaxRate: 0, sellTaxRate: 0, taxDuration: 0n, antiFarmerDuration: 0n,
        commissionReceiver: zeroAddress, tokenVersion: 7,
        feeConfigs: [{...emptyFee, feeType: 2, bps: 10000, minimumShareBalance: parseEther('10000')},
          emptyFee, emptyFee, emptyFee]} as const;
      const data = encodeFunctionData({abi, functionName: 'newTokenV7', args: [params]});
      const simulation = await rpc.simulateContract({address: portal, abi, functionName: 'newTokenV7',
        args: [params], account: owner, value: purchase});
      if (simulation.result.toLowerCase() !== expected.toLowerCase()) throw new Error('Flap returned an unexpected token address.');
      const [gas, nonce, chain, accounts] = await Promise.all([
        rpc.estimateGas({account: owner, to: portal, data, value: purchase}),
        rpc.getTransactionCount({address: owner, blockTag: 'pending'}),
        provider.request({method: 'eth_chainId'}), provider.request({method: 'eth_accounts'}),
      ]);
      if (walletChainId(chain) !== BSC_CHAIN_ID || accounts[0]?.toLowerCase() !== owner.toLowerCase()) {
        throw new Error('The connected wallet or network changed. Reconnect on BNB Smart Chain.');
      }
      setToken(expected);
      setStatus('Review the Flap transaction in your wallet…');
      const tx = await provider.request({method: 'eth_sendTransaction', params: [{
        from: owner, to: portal, data, value: toHex(purchase), chainId: BSC_CHAIN_HEX,
        nonce: toHex(nonce), gas: toHex(gas * 120n / 100n),
      }]});
      setHash(tx);
      setStatus('Waiting for BNB Smart Chain confirmation…');
      await verify(tx, expected);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message.split('\n')[0] : 'Flap launch failed.');
    } finally {setStatus('');}
  }

  return <section className="receipt">
    <h3>Launch a non-tax token</h3>
    <p className="muted">BNB Smart Chain · 1 billion supply · BNB curve · PancakeSwap Infinity after graduation</p>
    <fieldset disabled={!!status || review || !!hash}>
      <label>Token name<input value={name} onChange={e => setName(e.target.value)}/></label>
      <label>Ticker<input value={ticker} onChange={e => setTicker(e.target.value)}/></label>
      <label>Token logo<input key={hash ?? 'new-launch'} type="file" accept="image/png,image/jpeg,image/webp" onChange={e => {
        const file = e.target.files?.[0];
        setUploaded(undefined);
        if (file && file.size > 2 * 1024 * 1024) {
          e.target.value = ''; setLogo(undefined); setError('Choose an image under 2 MB.'); return;
        }
        setError(''); setLogo(file);
      }}/></label>
      {preview && <img src={preview} alt="Token logo preview" width={72} height={72}/>}
      <label>Description<textarea maxLength={100} value={description} onChange={e => setDescription(e.target.value)}/></label>
      <label>Optional first buy (BNB)<input inputMode="decimal" value={firstBuy} onChange={e => setFirstBuy(e.target.value)}/></label>
    </fieldset>
    <p className="muted">Use distinct branding. Nora Invest uploads your logo and description automatically. Enter 0 to skip the first buy. BNB gas is separate.</p>
    {review && !hash && <p>Launch {safeName} ({symbol}) with a first buy of {firstBuy.trim()} BNB? Your wallet will show the gas fee and the Flap Portal destination.</p>}
    {!review && !hash && <>
      {reviewIssue && <p className="muted" role="status">{reviewIssue}</p>}
      <button disabled={!!reviewIssue || !!status} onClick={() => void prepareBranding()}>Upload branding and review</button>
    </>}
    {review && !hash && <>
      <button disabled={!onBsc || !address || !!status} onClick={() => void launch()}>Confirm in wallet</button>
      <button disabled={!!status} onClick={() => setReview(false)}>Edit</button>
    </>}
    {metadata && <p className="muted">Branding uploaded.</p>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
    {hash && <p><a href={`https://bscscan.com/tx/${hash}`} target="_blank" rel="noreferrer">Launch transaction ↗</a></p>}
    {confirmed && token && <p>Token confirmed: <a href={`https://bscscan.com/token/${token}`} target="_blank" rel="noreferrer">{token}</a></p>}
    {confirmed && <button onClick={() => {
      setName(''); setTicker(''); setDescription(''); setFirstBuy('0');
      setLogo(undefined); setUploaded(undefined); setReview(false);
      setHash(undefined); setToken(undefined); setConfirmed(false); setError('');
    }}>Launch another token</button>}
    {hash && token && !confirmed && !status && <button onClick={async () => {
      setStatus('Checking confirmation…');
      setError('');
      try {await verify(hash, token);}
      catch {setError('Confirmation is still unavailable. Check the transaction link.');}
      finally {setStatus('');}
    }}>Check confirmation</button>}
  </section>;
}
