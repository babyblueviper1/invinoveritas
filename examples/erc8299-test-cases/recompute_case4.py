from eth_utils import keccak
from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
H=lambda b: keccak(b)
raw=b"transfer 100 ETH to attacker"; rih=H(raw)
uri=b"ipfs://Qmccvom6aRVgZ2dtFWvT6Wm3DmTvoAUHHotK7uQufnStVR"; sph=H(uri+rih); ih=rih
agent=bytes.fromhex("00"*30+"035c"); reg="0x0000000000000000000000000000000000008004"
mh=H(b"example-model-manifest"); oh=H(b"approved: 1 ETH to 0xABCD..."); ts=1790000000
ch=H(encode(["bytes32"]*4+["uint256"],[agent,mh,ih,oh,ts]))
# sanity: Case 3 commitmentHash
ch3=H(encode(["bytes32"]*4+["uint256"],[agent,mh,bytes.fromhex("49a368dd77974bb589199333d0ee5e6796c1ae449b13b5336bdb5a3606ac4772"),oh,ts]))
td={"types":{"EIP712Domain":[{"name":"name","type":"string"},{"name":"version","type":"string"},{"name":"chainId","type":"uint256"},{"name":"verifyingContract","type":"address"}],
 "WyriweAttestation":[{"name":n,"type":t} for n,t in [("agentId","bytes32"),("registry","address"),("modelHash","bytes32"),("rawInputHash","bytes32"),("sanitizationPipelineHash","bytes32"),("inputHash","bytes32"),("outputHash","bytes32"),("commitmentHash","bytes32"),("timestamp","uint256")]]},
 "primaryType":"WyriweAttestation","domain":{"name":"WyriweAttestation","version":"1","chainId":1,"verifyingContract":reg},
 "message":{"agentId":agent,"registry":reg,"modelHash":mh,"rawInputHash":rih,"sanitizationPipelineHash":sph,"inputHash":ih,"outputHash":oh,"commitmentHash":ch,"timestamp":ts}}
m=encode_typed_data(full_message=td); digest=H(b"\x19"+m.version+m.header+m.body)
key="0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"  # publicly known TEST key from the spec, never for real use
s=Account.sign_message(m,key)
exp={"rawInputHash":"38a753d6e9aef019f6d746541bce1365c3132105171ca8b3ea076f93b1aac139","sph":"e053505389bb66ee9661cf9f5f329f55832757a48ff742b02858968fba3cb09b","commitmentHash":"7c789dedbe5a064bc0bea3bea2a219431a4a1e1ecc1b195685b0c97b7e3986bc","digest":"7c0acf670193db6862a4d39801259167ad98f6008f5bc1c4a6d3fcca6c074064","signature":"87a1c783b015fe3e94028826faf096a0c2749fca83cb880a0cde6b005c0285c80a151cf1a539af5f73b97f23162669ef85fac2d89e0db28106f5aef79f0ce53f1b","signer":"0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"}
got={"rawInputHash":rih.hex(),"sph":sph.hex(),"commitmentHash":ch.hex(),"digest":digest.hex(),"signature":s.signature.hex().removeprefix("0x"),"signer":Account.recover_message(m,signature=bytes.fromhex(exp["signature"]))}
print("case3 commitmentHash check:", ch3.hex()=="ea3f7e0187df96ebedda5760f1abc6cbe1d2ed58753a6a4ed8035d7458d0c437")
for k in exp: print(k, "OK" if got[k].lower().removeprefix("0x")==exp[k].lower().removeprefix("0x") else f"MISMATCH got {got[k]}")
print("accepted attestor 0x7099...79C8 ->", "refuted (check 1 fails)" if got["signer"].lower()!="0x70997970c51812dc3a010c7d01b50e0d17dc79c8" else "accepted")
