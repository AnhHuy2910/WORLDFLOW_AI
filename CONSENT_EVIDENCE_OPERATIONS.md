# Retained consent evidence operations

This repository provides an internal evidence service, but does not provide a
production control plane or database access boundary for retained evidence.
There is intentionally no public API for reading or purging evidence.

## Subject references and keys

`HmacSubjectReferenceProvider` uses HMAC-SHA-256 with length-prefixed UTF-8
metadata, an explicit domain, source namespace, purpose, scope, entity type,
key version, and the Player UUID's 16-byte representation. It stores only the
first 128 digest bits as a UUID subject token. Research,
product-personalization, consent-history, and legacy-snapshot scopes are
separated. A token is pseudonymous, not
anonymous; timestamps and policy versions can still create re-identification
risk.

The provider receives key bytes by dependency injection. This code does not
read keys from `.env`, process environment, or source files. Trusted deployment
startup must obtain the key from an approved secret vault/KMS and call
`configure_subject_reference_provider`. No provider is installed by default,
so deletion that requires retained evidence fails closed and leaves the outer
transaction to roll back. Do not replace this with an unkeyed hash or a
hard-coded key.

For a disposable local demo/test only, the application can create an
in-memory random key when both `ENVIRONMENT` is explicitly `development` or
`test` and `ENABLE_EPHEMERAL_EVIDENCE_KEY=true`. The default environment is
`production`, and enabling the flag in production makes startup fail. The key
is never printed or persisted and changes on every process start; therefore it
must not be used for durable retained evidence or production data. Only enable
it when the application is already pointed at an isolated test/demo database.

Each new evidence row records `subject_namespace`, `subject_scope`, and
`subject_key_version`; these fields are nullable only for compatibility with
evidence created before the HMAC metadata migration. During rotation, new
transfers must use the active version. Old key versions must remain available in the
vault for any approved migration or purge workflow that needs to derive an
existing token. Cross-version linkage or re-keying is not implemented and must
not be done implicitly. Since this repository has no protected deletion
mapping, a later request that starts only with a deleted Player identity
cannot locate a retained token; a separately governed control-plane mapping
and access process is required before production retention.

## Access and purge

`retrieve_evidence` and `purge_evidence` are internal service functions and
require an injected `EvidenceAuthorizer`. Purge is purpose-scoped, uses a
non-nil request UUID for replay protection, removes withdrawals before grants,
and writes a pseudonymous operator reference to the purge audit table in the
same caller-owned transaction. No endpoint exposes subject tokens or evidence.

The service boundary is application-level only. The evidence and purge-audit
tables currently use the application's schema and database role. This is not
equivalent to PostgreSQL schema/role isolation. Deployment must establish a
separate control-plane schema/role or storage service, deny ordinary runtime
and dashboard roles access, and wire a reviewed authorization provider before
claiming the boundary is enforced.

## Retention

`EvidenceRetentionPolicy` defaults to automatic expiry disabled. Enabling it
requires an explicitly supplied positive duration; no duration is selected in
this repository. There is no scheduler or automatic purge worker. Manual purge
requires explicit authorization and produces an audit record. An approved
retention period, treatment of backups/replicas, and purge verification remain
governance decisions.

## Legacy snapshot

If legacy Research fields indicate a grant when an account is erased, the code
retains a separately scoped `legacy_snapshot` with that origin. It is not
converted into an operational consent event or complete history. A NULL legacy
timestamp is not interpreted as withdrawal. No Product Personalization
evidence is created from Research fields.
