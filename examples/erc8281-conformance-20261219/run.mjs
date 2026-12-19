import { verify, httpProvider } from './verify.mjs';
const env = {"version":"erc8281/1","digest":"0xb8f2e95de76f2b1c55494b13308f18754b407a58f5d59f7df39a7e036b74f874","hash_function":"sha2-256","chain_id":"84532","contract":"0xf29588e8dCCf6fD54857B49512c2Bd6EBA7Be641","tx_hash":"0x86619f4da15d38f40a8e7b06b92b5cb7cbbb76ea187c27663ab44f27f75dfe69","block_number":"73680399","receipt_log_position":"0","committer":"0xC26F2197Fb1A7dF7f4785e25b6a429CbD295450D"};
const obs = new TextEncoder().encode("ERC-8281 first commitment on the Base Sepolia reference deployment 0xf29588e8dCCf6fD54857B49512c2Bd6EBA7Be641");
const out = {observation_bytes: obs.length};
for (const rpc of ["https://sepolia.base.org", "https://base-sepolia-rpc.publicnode.com"]) {
  const p = httpProvider(rpc);
  const r1 = await verify(env, obs, p);
  const t = Uint8Array.from(obs); t[0] ^= 1;
  const r2 = await verify(env, t, p);
  const e3 = {...env, tx_hash: env.tx_hash.slice(0,-1) + (env.tx_hash.endsWith('9') ? '8' : '9')};
  const r3 = await verify(e3, obs, p);
  out[rpc] = {genuine: r1, observation_bit_flip: r2, tx_hash_last_nibble_changed: r3};
}
console.log(JSON.stringify(out, null, 1));
