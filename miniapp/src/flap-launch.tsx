import {useState} from 'react';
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
const blockedBrand = /tether|usdt|usdc|usdcoin|binance|pancakeswap|trustwallet|dai|busd|fdusd|usde|trueusd|bitcoin|ethereum/;

function ownBrand(name: string, ticker: string) {
  if (!/^[A-Za-z][A-Za-z0-9 ._-]{1,47}$/.test(name) || !/^[A-Za-z][A-Za-z0-9]{1,9}$/.test(ticker)) return false;
  return ![name, ticker].some(value => blockedBrand.test(value.toLowerCase().replace(/[^a-z0-9]/g, '')));
}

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

export default function FlapLaunch({provider, address, onBsc}: {
  provider?: EIP1193Provider; address?: Address; onBsc: boolean;
}) {
  const [name, setName] = useState('');
  const [ticker, setTicker] = useState('');
  const [cid, setCid] = useState('');
  const [review, setReview] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [hash, setHash] = useState<Hex>();
  const [token, setToken] = useState<Address>();
  const [confirmed, setConfirmed] = useState(false);
  const safeName = name.trim();
  const symbol = ticker.trim().toUpperCase();
  const metadata = cid.trim();
  const valid = ownBrand(safeName, symbol) && /^(?:b[a-z2-7]{30,100}|Qm[1-9A-HJ-NP-Za-km-z]{44})$/.test(metadata);

  async function verify(tx: Hex, expected: Address) {
    const receipt = await rpc.waitForTransactionReceipt({hash: tx, confirmations: 2, timeout: 90000});
    if (receipt.status !== 'success' || receipt.to?.toLowerCase() !== portal ||
        receipt.from.toLowerCase() !== address?.toLowerCase() || !await rpc.getCode({address: expected})) {
      throw new Error('Flap launch could not be confirmed. Check the transaction before retrying.');
    }
    setConfirmed(true);
  }

  async function launch() {
    if (!provider || !address || !valid || !onBsc || hash) return;
    const owner = address;
    setError('');
    setStatus('Preparing the Flap launch…');
    try {
      const {address: expected, salt} = await candidate();
      const params = {name: safeName, symbol, meta: metadata, dexThresh: 1, salt, migratorType: 3,
        quoteToken: zeroAddress, quoteAmt: 0n, permitData: '0x', extensionID: zeroHash, extensionData: '0x',
        dexId: 0, buyTaxRate: 0, sellTaxRate: 0, taxDuration: 0n, antiFarmerDuration: 0n,
        commissionReceiver: zeroAddress, tokenVersion: 7,
        feeConfigs: [{...emptyFee, feeType: 2, bps: 10000, minimumShareBalance: parseEther('10000')},
          emptyFee, emptyFee, emptyFee]} as const;
      const data = encodeFunctionData({abi, functionName: 'newTokenV7', args: [params]});
      const simulation = await rpc.simulateContract({address: portal, abi, functionName: 'newTokenV7',
        args: [params], account: owner, value: 0n});
      if (simulation.result.toLowerCase() !== expected.toLowerCase()) throw new Error('Flap returned an unexpected token address.');
      const [gas, nonce, chain, accounts] = await Promise.all([
        rpc.estimateGas({account: owner, to: portal, data, value: 0n}),
        rpc.getTransactionCount({address: owner, blockTag: 'pending'}),
        provider.request({method: 'eth_chainId'}), provider.request({method: 'eth_accounts'}),
      ]);
      if (walletChainId(chain) !== BSC_CHAIN_ID || accounts[0]?.toLowerCase() !== owner.toLowerCase()) {
        throw new Error('The connected wallet or network changed. Reconnect on BNB Smart Chain.');
      }
      setToken(expected);
      setStatus('Review the Flap transaction in your wallet…');
      const tx = await provider.request({method: 'eth_sendTransaction', params: [{
        from: owner, to: portal, data, value: '0x0', chainId: BSC_CHAIN_HEX,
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
    <h3>Launch a non-tax token on Flap</h3>
    <p className="muted">BNB Smart Chain · 1 billion supply · BNB curve · no creator buy · PancakeSwap Infinity after graduation</p>
    <fieldset disabled={!!status || review || !!hash}>
      <label>Token name<input maxLength={48} value={name} onChange={e => setName(e.target.value)}/></label>
      <label>Ticker<input maxLength={10} value={ticker} onChange={e => setTicker(e.target.value)}/></label>
      <label>Flap metadata CID<input maxLength={110} value={cid} onChange={e => setCid(e.target.value)}/></label>
    </fieldset>
    <p className="muted">Use distinct branding and the CID returned by Flap’s metadata upload. Gas is paid in BNB.</p>
    {review && !hash && <p>Launch {safeName} ({symbol}) with original branding? The wallet will show the mainnet transaction.</p>}
    {!review && !hash && <button disabled={!valid} onClick={() => setReview(true)}>Review Flap launch</button>}
    {review && !hash && <>
      <button disabled={!onBsc || !address || !!status} onClick={() => void launch()}>Confirm in wallet</button>
      <button disabled={!!status} onClick={() => setReview(false)}>Edit</button>
    </>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
    {hash && <p><a href={`https://bscscan.com/tx/${hash}`} target="_blank" rel="noreferrer">Launch transaction ↗</a></p>}
    {confirmed && token && <p>Token confirmed: <a href={`https://bscscan.com/token/${token}`} target="_blank" rel="noreferrer">{token}</a></p>}
    {hash && token && !confirmed && !status && <button onClick={async () => {
      setStatus('Checking confirmation…');
      setError('');
      try {await verify(hash, token);}
      catch {setError('Confirmation is still unavailable. Check the transaction link.');}
      finally {setStatus('');}
    }}>Check confirmation</button>}
  </section>;
}
