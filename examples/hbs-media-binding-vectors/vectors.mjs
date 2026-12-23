// npm i --ignore-scripts @tunnckocore/hbs@0.5.1 sharp && node vectors.mjs        (checks every file against expected.json)
// node vectors.mjs make   rebuilds the four carriers (PNG bytes can differ with another sharp version; the outcomes must not)
import {readFileSync as R,writeFileSync as W} from "node:fs"; import {createHash} from "node:crypto"; import zlib from "node:zlib"; import sharp from "sharp";
import {encodeHbs,decodeHbs} from "@tunnckocore/hbs"; import {encodeHbsImage,decodeHbsImage} from "@tunnckocore/hbs/img";
import {HIGHSCRIPT} from "./node_modules/@tunnckocore/hbs/dist/bitmaps/highscript.js";
const KW="hbs:media-binding-vector", O={bitmap:HIGHSCRIPT,size:2,gap:3}, sha=b=>createHash("sha256").update(b).digest("hex");
const chunks=b=>{let o=8,r=[];while(o<b.length){const n=b.readUInt32BE(o);r.push([b.toString("latin1",o+4,o+8),b.subarray(o+8,o+8+n),o]);o+=12+n}return r};
const addItxt=(png,text)=>{const td=Buffer.concat([Buffer.from("iTXt"+KW,"latin1"),Buffer.alloc(5),Buffer.from(text,"utf8")]),l=Buffer.alloc(4),c=Buffer.alloc(4);
  l.writeUInt32BE(td.length-4); c.writeUInt32BE(zlib.crc32(td)); const e=chunks(png).find(c=>c[0]==="IEND")[2]; return Buffer.concat([png.subarray(0,e),l,td,c,png.subarray(e)])};
const readItxt=b=>{const c=chunks(b).find(c=>c[0]==="iTXt"&&c[1].subarray(0,c[1].indexOf(0)).toString("latin1")===KW); return c?decodeHbs(c[1].subarray(c[1].indexOf(0)+5).toString("utf8")):null};

// The two outcomes, kept apart. `registered` is the registered file's bytes, or null when the verifier does not have it.
export async function verify(carrier,registered){
  let d=null; try{d=readItxt(carrier)??await decodeHbsImage(carrier,O)}catch{}
  const integrity=d&&d.valid&&!d.truncated?"pass":"fail", claim=(d?.payload??d?.data??d?.value)?.media_sha256;
  const identity=integrity!=="pass"?"NOT_EVALUATED":!registered||!/^[0-9a-f]{64}$/.test(claim??"")?"UNVERIFIABLE":sha(registered)===claim?"match":"mismatch";
  return {payload_integrity:integrity,media_identity:identity,media_sha256:claim??null};
}
if(process.argv[2]==="make"){
  const reg=R("original.jpg"), small=await sharp(reg).resize(480).png().toBuffer(), mini=await sharp(reg).resize(40,40,{fit:"cover"}).png().toBuffer();
  const good={vector:"match",media_sha256:sha(reg)}, badI={vector:"carrier-hash",media_sha256:sha(small)}, badP={vector:"carrier-hash",media_sha256:sha(mini)};
  W("carrier_itxt_before_embedding.png",small); W("carrier_pixel_before_embedding.png",mini);
  W("match_itxt.png",addItxt(small,encodeHbs(good))); W("match_pixel.png",(await encodeHbsImage(good,{...O,baseImage:mini})).image);
  W("carrier_hash_itxt.png",addItxt(small,encodeHbs(badI))); W("carrier_hash_pixel.png",(await encodeHbsImage(badP,{...O,baseImage:mini})).image);
} else {
  const E=JSON.parse(R("expected.json")); let bad=0;
  for(const [f,h] of Object.entries(E.files)) if(sha(R(f))!==h){bad++;console.log("FILE CHANGED",f)}
  for(const v of E.vectors){const r=await verify(R(v.carrier),v.registered_file?R(v.registered_file):null);
    const ok=r.payload_integrity===v.payload_integrity&&r.media_identity===v.media_identity&&r.media_sha256===v.media_sha256; bad+=!ok; console.log(ok?"ok  ":"FAIL",v.id.padEnd(28),JSON.stringify(r))}
  console.log(bad?bad+" failed":"all "+E.vectors.length+" passed"); process.exit(bad?1:0);
}
