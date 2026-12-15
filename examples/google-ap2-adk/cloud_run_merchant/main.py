"""Paid demo service for the ADK + AP2 gate, deployed on Google Cloud Run. Standard library only.

What it does (and what the gate checks against it):
  POST /v1/challenge {"amount_atomic": N}   -> the 402-style payment challenge {pay_to, asset, amount_atomic, network}.
                                               Untrusted by the gate: it must equal the signed settlement.
  POST /v1/query  (Idempotency-Key, X-Amount-Minor, X-Currency headers, JSON body)
      no Idempotency-Key                     -> 400
      first call for a key                   -> 200, records ONE charge with received_request_hash
      same key, same request                 -> 200, idempotent_replay=true, charged_now=false (no second charge)
      same key, DIFFERENT request            -> 409 (a key cannot be reused for other bytes)
  GET  /v1/charges/<key>                     -> 200 the recorded charge, 404 if none

received_request_hash is computed HERE from the bytes this service received:
  sha256(canonical({"method": "POST", "url": "https://<host><path>", "body_sha256": sha256(canonical(body))}))
the same definition as adk_ap2_gate.request_hash_for, so the gate can compare it with the hash the verdict signed.

NO real funds: a charge is a row in memory. The service runs with max-instances=1, so all requests see one store;
the store resets when Cloud Run scales the instance to zero (a demo limit, stated in the README).
"""
import hashlib, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAY_TO = os.environ.get("PAY_TO", "0x00000000000000000000000000000000DE300000")
ASSET = os.environ.get("ASSET", "0x036CbD53842c5426634e7929541eC2318f3dCF7e")   # USDC on Base Sepolia (testnet)
NETWORK = os.environ.get("NETWORK", "eip155:84532")
_charges, _lock = {}, threading.Lock()


def canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def request_hash(url: str, body, method: str = "POST") -> str:
    req = {"method": method, "url": url, "body_sha256": hashlib.sha256(canon(body)).hexdigest()}
    return "sha256:" + hashlib.sha256(canon(req)).hexdigest()


class H(BaseHTTPRequestHandler):
    server_version = "ap2-demo-merchant/1"

    def _send(self, code, obj):
        b = json.dumps(obj, sort_keys=True).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 65536: raise ValueError("body too large")
        return json.loads(self.rfile.read(n) or b"null")

    def _url(self):
        return "https://" + self.headers.get("Host", "") + self.path.split("?", 1)[0]

    def do_GET(self):
        if self.path == "/health": return self._send(200, {"ok": True})
        if self.path.startswith("/v1/charges/"):
            key = self.path[len("/v1/charges/"):]
            with _lock: row = _charges.get(key)
            return self._send(200, row) if row else self._send(404, {"error": "no charge for this key"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try: body = self._body()
        except Exception as e: return self._send(400, {"error": f"bad body: {e}"})
        if self.path == "/v1/challenge":
            try: amt = int((body or {})["amount_atomic"])
            except Exception: return self._send(400, {"error": "amount_atomic required"})
            return self._send(402, {"pay_to": PAY_TO, "asset": ASSET, "amount_atomic": amt, "network": NETWORK})
        if self.path == "/v1/query":
            key = self.headers.get("Idempotency-Key")
            if not key: return self._send(400, {"error": "Idempotency-Key header required"})
            try: amount_minor, currency = int(self.headers["X-Amount-Minor"]), self.headers["X-Currency"]
            except Exception: return self._send(400, {"error": "X-Amount-Minor and X-Currency headers required"})
            rh = request_hash(self._url(), body)
            with _lock:
                prior = _charges.get(key)
                if prior:
                    if prior["received_request_hash"] != rh:
                        return self._send(409, {"error": "Idempotency-Key already used for a different request",
                                                "received_request_hash": rh, "recorded_request_hash": prior["received_request_hash"]})
                    return self._send(200, {**prior, "idempotent_replay": True, "charged_now": False})
                row = {"idempotency_key": key, "amount_minor": amount_minor, "currency": currency,
                       "received_request_hash": rh, "charged_at": int(time.time())}
                _charges[key] = row
            return self._send(200, {**row, "idempotent_replay": False, "charged_now": True})
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *a):   # Cloud Run logs: method, path, status only (no bodies, no headers)
        print(f"{self.command} {self.path.split('?')[0]} {a[1] if len(a) > 1 else ''}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), H).serve_forever()
