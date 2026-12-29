# Security policy

## Supported version

EffectOnce is a pre-public release candidate (`0.1.x`, tag `v0.1.0-rc`). It has no remote,
no published package and no hosted service. No version is supported for production use.

## You should not use it with real payment credentials

This project is a local test harness and guard prototype, not a payment processor or
production security control. Do not point it at live payment credentials or real customer
data. Its documented limits include:

- `Intent.authorized` is a trusted boolean; the guard does not authenticate an approver.
- Provider receipts are checked for key, target order and amount, but are not
  cryptographically verified and do not prove money moved.
- Callbacks passed to `Guard.on_receipt` are unauthenticated; webhook signature
  verification belongs in the caller.
- The SQLite ledger is local and not tamper-proof against filesystem access.
- Log redaction is pattern-based defense in depth; never log or trace secrets, headers,
  bodies or payment card numbers.
- The provider double and local HTTP stub are teaching/test doubles, not real payment
  integrations.

Read [docs/ADVERSARIAL.md](docs/ADVERSARIAL.md) and [docs/PROVIDER_EXAMPLE.md](docs/PROVIDER_EXAMPLE.md)
before adapting anything.

## Reporting a vulnerability

Once the repository is public, report vulnerabilities privately through GitHub's private
vulnerability reporting on the repository's Security tab. Do not open a public issue with
exploit details, tokens, real payment data or private traces.

Include the affected file or command, a minimal synthetic reproduction, the observed
impact and the commit or tag you tested. Until the repository has a public URL, do not
send secrets or private data to any address; this project has no deployed service to
attack.
