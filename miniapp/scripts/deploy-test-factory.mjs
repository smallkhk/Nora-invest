import {readFileSync, createReadStream} from 'node:fs';
import {createInterface} from 'node:readline/promises';
import {createPublicClient, createWalletClient, encodeDeployData, formatEther, http} from 'viem';
import {privateKeyToAccount} from 'viem/accounts';
import {bsc} from 'viem/chains';

const key = readFileSync(0, 'utf8').trim().replace(/^0x/i, '');
if (!/^[0-9a-f]{64}$/i.test(key)) throw new Error('Expected a private key from a dedicated deployment wallet.');
const account = privateKeyToAccount('0x' + key);
const {abi, bytecode, runtime} = JSON.parse(readFileSync(new URL('../src/test-token-artifact.json', import.meta.url)));
const transport = http(process.env.BSC_RPC_URL || 'https://bsc-rpc.publicnode.com');
const rpc = createPublicClient({chain: bsc, transport});
if (await rpc.getChainId() !== bsc.id) throw new Error('RPC is not BNB Smart Chain mainnet.');
const [gasEstimate, gasPrice, balance] = await Promise.all([
  rpc.estimateGas({account: account.address, data: encodeDeployData({abi, bytecode})}),
  rpc.getGasPrice(),
  rpc.getBalance({address: account.address}),
]);
const gas = gasEstimate * 120n / 100n;
if (balance < gas * gasPrice) throw new Error('The deployment wallet has insufficient BNB for gas.');
console.log('BNB Smart Chain mainnet (56) · deploying from', account.address);
console.log('Gas budget:', formatEther(gas * gasPrice), 'BNB.');
const prompt = createInterface({input: createReadStream('/dev/tty'), output: process.stderr});
const confirm = await prompt.question('Type DEPLOY to broadcast: ');
prompt.close();
if (confirm !== 'DEPLOY') process.exit(0);
const wallet = createWalletClient({chain: bsc, account, transport});
const hash = await wallet.deployContract({abi, bytecode, gas, gasPrice});
console.log('Transaction:', 'https://bscscan.com/tx/' + hash);
const receipt = await rpc.waitForTransactionReceipt({hash, confirmations: 2, timeout: 120000});
const address = receipt.contractAddress;
if (receipt.status !== 'success' || !address || await rpc.getCode({address}) !== runtime) {
  throw new Error('Factory deployment or bytecode verification did not succeed.');
}
console.log('NORA_TEST_TOKEN_FACTORY=' + address);
