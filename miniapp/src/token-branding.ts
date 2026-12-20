import {rectifyConfusion} from 'unicode-confusables';

const protectedLabels = ['Tether', 'USDT', 'USDC', 'USD Coin', 'Binance', 'PancakeSwap',
  'Trust Wallet', 'DAI', 'BUSD', 'FDUSD', 'USDE', 'TrueUSD', 'Bitcoin', 'Ethereum'];
const plain = (value: string) => value.normalize('NFKD').replace(/\p{M}/gu, '')
  .toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
const skeleton = (value: string) => plain(rectifyConfusion(
  value.normalize('NFKD').replace(/[^\p{L}\p{N}]/gu, ''),
));
const protectedKeys = new Set(protectedLabels.flatMap(label => [
  plain(label), skeleton(label), skeleton(label.toUpperCase()), skeleton(label.toLowerCase()),
]));

export function tokenBrandError(name: string, ticker: string): string | undefined {
  const nameLength = Array.from(name).length;
  const tickerLength = Array.from(ticker).length;
  if (nameLength < 1 || nameLength > 48 || !/[\p{L}\p{N}]/u.test(name) || /\p{C}/u.test(name)) {
    return 'Enter a visible token name of up to 48 characters.';
  }
  if (tickerLength < 2 || tickerLength > 10 || !/^[\p{L}\p{N}][\p{L}\p{M}\p{N}]*$/u.test(ticker)) {
    return 'Enter a ticker with 2–10 letters or numbers in your language, without spaces.';
  }
  const resemblesExisting = [name, ticker].some(value =>
    [plain(value), skeleton(value), skeleton(value.toUpperCase()), skeleton(value.toLowerCase())]
      .some(key => [...protectedKeys].some(protectedKey => protectedKey.length > 3
        ? key.includes(protectedKey) : key === protectedKey)));
  if (resemblesExisting) return 'Choose original branding distinct from existing assets.';
}
