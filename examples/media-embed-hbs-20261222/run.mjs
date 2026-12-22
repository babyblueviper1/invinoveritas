// npm i --ignore-scripts @tunnckocore/hbs@0.5.1 sharp && node run.mjs make && node run.mjs check itxt.png pixel.png pixel_screenshot.png
import {readFileSync as R,writeFileSync as W} from "node:fs"; import sharp from "sharp";
import {encodeHbs,decodeHbs} from "@tunnckocore/hbs"; import {encodeHbsImage,decodeHbsImage} from "@tunnckocore/hbs/img";
import {HIGHSCRIPT} from "./node_modules/@tunnckocore/hbs/dist/bitmaps/highscript.js";
import zlib from "node:zlib";
const H=(process.env.H||".")+"/", mode=process.argv[2];
const sha="e81b0d573337e3b9b8ef36d727fc77801545ce25121eb6f9f60557f1bbcc5dd2";
const P={schema:"invinoveritas.media_registration_pointer.v1",sha256:sha,btc_block:980577,signature_event_id:"76ec67b4d6caf6457a02faab597f69e21d8263372bacc9957ce63f45d7c59fc6",check:"https://api.babyblueviper.com/media/"+sha};
const KW="invinoveritas:media-registration", O={bitmap:HIGHSCRIPT,size:2,gap:3};
const chunks=b=>{let o=8,r=[];while(o<b.length){const n=b.readUInt32BE(o);r.push([b.toString("latin1",o+4,o+8),b.subarray(o+8,o+8+n),o]);o+=12+n}return r};
const itxt=b=>{if(b.toString("latin1",1,4)!=="PNG")return null;const c=chunks(b).find(c=>c[0]==="iTXt"&&c[1].subarray(0,c[1].indexOf(0)).toString("latin1")===KW);return c?decodeHbs(c[1].subarray(c[1].indexOf(0)+5).toString("utf8")):null};
if(mode==="make"){
  const t=encodeHbs(P); console.log("hbs chars",t.length,t.slice(0,60));
  const png=await sharp(R(H+"original.jpg")).png().toBuffer(), d=Buffer.concat([Buffer.from(KW,"latin1"),Buffer.alloc(5),Buffer.from(t,"utf8")]);
  const td=Buffer.concat([Buffer.from("iTXt"),d]),l=Buffer.alloc(4),c=Buffer.alloc(4); l.writeUInt32BE(d.length); c.writeUInt32BE(zlib.crc32(td));
  const e=chunks(png).find(c=>c[0]==="IEND")[2]; W(H+"itxt.png",Buffer.concat([png.subarray(0,e),l,td,c,png.subarray(e)]));
  const m=await sharp(R(H+"original.jpg")).metadata(); console.log("orig",m.width,m.height);
  const base=await sharp(R(H+"original.jpg")).resize(40,40,{fit:"cover"}).png().toBuffer();
  const r=await encodeHbsImage(P,{...O,baseImage:base}); W(H+"pixel.png",r.image); console.log("pixel",r.gridWidth,r.gridHeight,r.outputWidth,r.outputHeight);
} else for(const f of process.argv.slice(3)){
  const b=R(H+f); let i=null,p=null; try{i=itxt(b)}catch(e){i={err:e.message}} try{p=await decodeHbsImage(b,O)}catch(e){p={err:e.message.slice(0,60)}}
  const ok=x=>x?.err?("error: "+x.err):!x?"none":(x.valid&&!x.truncated&&(q=>q?.sha256===sha&&Number(q?.btc_block)===980577)(x.payload??x.data??x.value)?"VALID, digest+block match":"INVALID "+JSON.stringify(x).slice(0,420));
  console.log(f.padEnd(26),"iTXt:",ok(i),"| pixel:",ok(p));
}
