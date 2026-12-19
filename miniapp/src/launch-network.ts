export const BSC_CHAIN_ID = 56;
export const BSC_CHAIN_HEX = '0x38';

export function walletChainId(value: unknown): number | undefined {
  const id = typeof value === 'number' ? value : typeof value === 'string' &&
    /^(?:eip155:)?(?:0x[0-9a-f]+|[0-9]+)$/i.test(value)
    ? Number(value.replace(/^eip155:/i, '')) : undefined;
  return typeof id === 'number' && Number.isSafeInteger(id) && id > 0 ? id : undefined;
}
