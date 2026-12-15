# Paid demo service on Google Cloud Run

The paid service the ADK + AP2 gate calls, deployed on Cloud Run (standard library only, `main.py`).
Live: `https://ap2-demo-merchant-934984998111.us-central1.run.app` (us-central1, max 1 instance).

- `POST /v1/challenge {"amount_atomic": N}` -> 402 with `{pay_to, asset, amount_atomic, network}` (Base Sepolia USDC; untrusted by the gate, which compares it with the signed settlement).
- `POST /v1/query` with `Idempotency-Key`, `X-Amount-Minor`, `X-Currency` -> one charge per key; the same key and bytes replay the first result with no second charge; the same key with different bytes -> 409.
- `GET /v1/charges/<key>` -> the recorded charge, or 404.

`received_request_hash` is computed by the service from the bytes it received, with the same definition as
`adk_ap2_gate.request_hash_for`. Checked live 2026-12-14: for body `{"q":"x"}` both give
`sha256:fdbdaa39360cf8cc9ced900d0d7cf30fa0fb7629843c8ad73ea86d90c3735a9e`.

Limits: no real funds (a charge is an in-memory row); the store resets when Cloud Run scales to zero; the payment
authorization itself is not verified by this service yet (the gate verifies it before calling).

Deploy: `gcloud run deploy ap2-demo-merchant --source . --region us-central1 --allow-unauthenticated --max-instances 1`
