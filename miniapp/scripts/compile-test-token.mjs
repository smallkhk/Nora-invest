import {readFileSync, writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import solc from 'solc';

const require = createRequire(import.meta.url);
const source = 'contracts/NoraTestToken.sol';
const output = JSON.parse(solc.compile(JSON.stringify({
  language: 'Solidity',
  sources: {[source]: {content: readFileSync(source, 'utf8')}},
  settings: {
    optimizer: {enabled: true, runs: 200},
    evmVersion: 'paris',
    outputSelection: {'*': {'*': ['abi', 'evm.bytecode.object', 'evm.deployedBytecode.object']}},
  },
}), {import: path => ({contents: readFileSync(require.resolve(path), 'utf8')})}));
for (const error of output.errors ?? []) {
  if (error.severity === 'error') throw new Error(error.formattedMessage);
}
const {abi, evm} = output.contracts[source].NoraTestTokenFactory;
writeFileSync('src/test-token-artifact.json', JSON.stringify({abi, bytecode: '0x' + evm.bytecode.object, runtime: '0x' + evm.deployedBytecode.object}) + '\n');
