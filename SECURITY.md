# Security policy

Patronbook stores taxpayer IDs, addresses and pay information for co-op members, so we
take reports seriously.

## Supported versions

| Version | Supported |
|---|---|
| 1.x | Yes |

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's
[private vulnerability reporting](https://github.com/lobojoel2003/Patronbook/security/advisories/new)
for this repository. Include the version (shown in the page footer and at `/healthz`),
steps to reproduce, and the impact you expect.

You should get an acknowledgement within a week. We will agree a disclosure date with you
and credit you in the release notes unless you prefer otherwise.

## Running Patronbook safely

* Serve it over HTTPS only and keep `PATRONBOOK_HTTPS=1` (the default).
* Use a long random `PATRONBOOK_SECRET_KEY` and keep `.env` out of version control.
* Give staff access (`is_staff`) only to the people who run the books. Members see only
  their own statements.
* The 1099-PATR export contains full taxpayer IDs. Download it only when you file, store
  it encrypted, and delete it afterwards.
* Encrypt database backups.
