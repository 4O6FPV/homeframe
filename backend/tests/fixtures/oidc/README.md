# Provider discovery fixtures

Discovery documents (`/.well-known/openid-configuration`) in the shape three
common self-hosted providers publish, cut down to the fields Homeframe reads
plus a few it must ignore. Hostnames are examples. They are written from each
provider's published format, not captured from a live server, and a provider's
next release may add or drop a field: `backend/tests/unit/test_oidc_providers.py`
pins what Homeframe does with each shape, and `docs/OIDC-PROVIDERS.md` says the
same in words.
