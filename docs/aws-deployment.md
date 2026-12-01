# AWS PostgreSQL deployment

## Current instance settings

As of November 21, 2026. The sections below this one are dated records of
earlier changes, newest first, followed by the provisioning procedure.

| Setting | Value |
| --- | --- |
| Instance | `sec-filings` in `us-east-1`, `db.t4g.micro` (2 vCPU, 1 GiB memory), Single-AZ, PostgreSQL 17 |
| Storage | 70 GiB encrypted gp3, 3,000 IOPS, 125 MiB/s, autoscaling off. Raised from 20 to 50 GiB on October 29 and from 50 to 70 GiB on November 19, 2026; the second change applied in about three minutes without a restart. |
| Parameter group | `sec-filings-postgres17` (family `postgres17`) with `shared_buffers` at 5,893 pages (46 MiB), in place of the class default of 180 MiB. Applied on November 18, 2026 with a reboot of under a minute. To undo it, attach `default.postgres17` again and reboot. |
| Database size | 45.2 GiB on November 30, unchanged since November 21. About 4.3 GiB of the volume was in use outside the database on November 19. |
| Importer cutoff | `-MaxDatabaseGiB 55` in the loads since November 19. The launchers' default is still 14 GiB. |
| Schema | Migrations 001–017. Migrations 011–017 were applied on November 12, 2026. |
| Monitoring | Performance Insights is on and exposes operating-system metrics. CloudWatch `EBSByteBalance%`, `EBSIOBalance%`, `CPUSurplusCreditBalance` and `FreeStorageSpace` are the values to read before and during a load. |

The smaller `shared_buffers` is what lets this instance class take a load. With
the default, the 1 GiB host ran short of memory, kept re-reading its own root
volume and emptied the disk burst allowance; see
[several workers at once](automated-backfill.md#several-workers-at-once) for
the measurements. The account is on the AWS free plan, which did not accept an
instance class above micro when this was checked in November 2026.

At the published gp3 rate of $0.115 per GB-month, 70 GiB is about
**$8.05 a month for storage**, before credits, taxes, compute, and other
charges. The instance runs in unlimited CPU credit mode: a load borrows surplus
credits, 288 of them free, and AWS then bills $0.075 per vCPU-hour. Loading the
October 13 queue cost about $0.53 this way.

## Storage increase: October 29, 2026

The owner approved increasing `sec-filings` in `us-east-1` from **20 to 50 GiB**.
The RDS console accepted the change with **Apply immediately**. Verification
confirmed **50 GiB** in the Configuration tab. The instance status was
**Storage-optimization**, with the storage operation **Optimizing** at 0%;
the larger allocation is active while background optimization continues.

The storage remains encrypted gp3 with 3,000 IOPS and 125 MiB/s
throughput. Storage autoscaling remains disabled. At the published Single-AZ
PostgreSQL gp3 rate of $0.115 per GB-month in this Region, 50 GiB is approximately
**$5.75/month for storage**, $3.45 above 20 GiB, before credits, taxes, compute,
and other charges. [AWS price catalog](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/us-east-1/index.json).

The importer cutoff chosen for that allocation was 40 GiB. Both values were
raised again on November 19; see the current settings above and the
[launch commands](automated-backfill.md#run-and-resume). No import was started
as part of this storage change.

## Financial browsing schema: October 22, 2026

Migration `010_finance_browsing.sql` adds **14 read-only views in `finance`**.
Start with `company`, `filing`, `income_statement`, `balance_sheet`, and
`cash_flow_statement`; use `metric_value` and `metric_evidence` for traceability.
See the [financial browsing guide and diagram](database-finance.md).

The change was rehearsed on an isolated PostgreSQL 17.11 restore of a fresh
custom-format backup, then applied to shared RDS in one transaction. A fresh
`verify-full` TLS connection verified the migration checksum, all new view
names, sample financial values, and effective reader permissions.
The final targeted PostgreSQL regression run passed **93 tests and 77 subtests**,
including 17 finance-view cases. The three Microsoft statement queries completed
in 0.03-0.06 seconds on the local restored dataset; these are local timings,
not a shared-RDS performance guarantee.

Preservation checks compared row counts and whole-row content fingerprints:
**25 original data tables containing 1,579,784 rows were unchanged**, and all
**19 existing `sec` view definitions** were unchanged. The nine historical
migration checksums were preserved. No preferred processing selection was
created or replaced. At verification, there were **320 companies, 448 filings,
582 legacy processing sets, 10 source-family processing sets, and zero legacy
preferred selections**. These are October 22 observations, not live counters.

`sec_reader` and its **11 member roles** have schema USAGE and SELECT on all 14
new views, with no schema CREATE or data-write privileges. Queries under
`SET LOCAL ROLE` succeeded; teammate-machine login tests were not performed.

The reader sample reproduced the stored Microsoft nine-month figures ending
March 31, 2026: USD 241.832 billion revenue, 127.494 billion operating cash flow,
80.146 billion cash PP&E purchases, and 47.348 billion derived free cash flow.
These checks establish stored-source agreement, not independent accounting
review or universal metric coverage. Missing/conflicting/review-required
metrics remain NULL, with status and evidence available.

Backup: `backups/sec-before-finance-20261022T042514Z.dump`, SHA-256
`34cf068dbd8a5ca96704c72618cb9541092cc295f8038f38e67a811ec2ed42b0`.
The local verification receipt is
`backups/finance-schema-deployment-20261022.json`. Backup files and receipts
remain local and are not committed.


The shared `sec` schema is already deployed in the `sec_filings` database on Amazon RDS for PostgreSQL, with the local database and original SEC files retained. This guide records the completed setup and retains the deployment procedures for maintenance and recovery reference. Current team work uses the existing instance; outstanding teammate access is tracked separately from AWS setup.

**For teammates:** use the [database access guide](../readme.md). The provisioning, restore, and account-administration steps below are maintainer procedures; joining the project does not require creating or restoring a database.

## Schema upgrade: October 13, 2026

The shared `sec_filings` database was upgraded from migration 001 through **005**, using the migration files from repository commit `2b8ed25` (the merged database-browsing update). PostgreSQL reported **17.11**, and the fresh verification connection used **`verify-full` with TLS 1.3**. The `sec` schema now contains **15 tables and 10 views**.

| Migration | Added structure |
| --- | --- |
| `002_report_sections.sql` | Section vocabulary, report sections, and optional chunk-to-section links |
| `003_processing_sets.sql` | Explicit processing versions, preferred selections, coverage/validation metadata, and browsing catalogs |
| `004_table_cells.sql` | Relational statement cells, accepted cell-to-fact links, and cell views |
| `005_document_identity.sql` | Unique filing/source-URL identity, optional document display/storage fields, and company name as filed |

Before applying the update, a PostgreSQL 17.11 custom-format dump of the live `sec` schema was restored into an isolated local database. All four migrations passed there, including a repeat run that applied nothing. The existing database contract tests passed: **48 tests and 41 subtests**, covering populated upgrades, rollback on conflicting source identities, sections, processing sets, and statement cells.

The AWS migration batch and reader SELECT grants were committed in one transaction after checking preservation of every original field and UUID. A new connection then verified the five migration checksums, original row hashes and citation-view definitions/results, chunk text slices, and catalog behavior. The existing **1 company, 1 filing, 4 source documents, 24 facts, 3 statement excerpts, 24 table-to-fact links, 1 report excerpt, and 6 chunks** were preserved.

Migration 002 imported **2 legacy sections**, retaining `unknown` classification and `unverified` status. `table_cells`, `cell_fact_links`, `filing_processing_sets`, and `preferred_processing_sets` are empty. `filing_overview` returns the filing with NULL selected-set fields; the preferred catalogs return no rows. The upgrade does not load the full filing or select the manual example as preferred. That was the state on October 13; the [README](../readme.md#current-status) describes what the database holds now.

`sec_reader` and all **11 member roles** (`sec_jace`, `sec_bryce`, `sec_jazzy`, `sec_emma`, `sec_ruby`, `sec_sally`, `rag`, `graphrag`, `agents`, `evaluation`, and `ui`) passed SELECT queries against every table/view. Effective permissions still deny data writes and schema creation. These checks used `SET LOCAL ROLE` through the maintainer connection; they do not prove login or connectivity from teammates' own machines. The existing default SELECT grant for future objects created by `postgres` remains in place.

Local recovery and verification files are retained under ignored `backups/`:

- `sec_filings-before-schema-005-20261013.dump` — pre-upgrade custom-format archive, SHA-256 `978794a62087e263b011e3c9817316716950277109eebb04fe60c969e8dac841`.
- `rds-schema-001-before-20261013.json` — original records, per-relation hashes, and view definitions.
- `rds-schema-005-rehearsal-20261013.json` — successful restore/upgrade rehearsal and preservation checks.
- `rds-schema-005-aws-20261013.json` — committed AWS verification, migration hashes, counts, and reader checks.

### Applying future schema updates

1. Review the pending migration files and confirm the intended `.env.aws` target. Take a fresh, uniquely named `pg_dump --schema=sec -Fc` backup and rehearse its restore/upgrade in an isolated database. Do not restore over the populated shared database.
2. Apply the packaged migrations using the maintainer account, then check status:

   ```powershell
   .\.venv\Scripts\python.exe -m sec_pipeline.db_cli --env-file .env.aws migrate
   .\.venv\Scripts\python.exe -m sec_pipeline.db_cli --env-file .env.aws status
   ```

3. Check reader SELECT access to new tables/views. If necessary, run `GRANT SELECT ON ALL TABLES IN SCHEMA sec TO sec_reader;` as the administrator; do not grant reader write access. Default privileges apply to the role that creates the objects.
4. Reconnect and compare original IDs, values, text, source evidence, and citation results against the backup. Check the new objects and migration hashes. Preserve the backup and verification receipt.

`sec-db migrate` checks historical migration hashes and applies its pending batch atomically. Merging repository code does not run it on AWS. On the verified October 13 state, a repeat migration applies nothing. Choosing a preferred processing set is a separate, explicit [validation and selection step](database-browsing.md#explicit-processing-sets).

## Deployment and access history: October 6–7, 2026

The October 6 deployment record showed **Available** for the `sec-filings` RDS instance in `us-east-1`: PostgreSQL 17.11, `db.t4g.micro`, 20 GiB encrypted gp3 storage, one-day automated backups, and deletion protection. At that initial verification, its security group allowed TCP 5432 from the maintainer's public IPv4 `/32`. A connection using the ignored `.env.aws` file succeeded with `verify-full` and TLS 1.3. The actual master username is `postgres`. These instance and connection results are from October 6; check the live configuration before maintenance.

On October 7, AWS confirmed the saved inbound rule on `sec-filings-access` (`sg-013b476361af0d709`): **PostgreSQL TCP 5432 from `0.0.0.0/0` (Anywhere-IPv4)**. Individual IPv4 approval is no longer required. The earlier `/32` rules remain, but the broader rule makes IPv4 access unrestricted at this security group. No IPv6 Anywhere rule (`::/0`) was added. Any IPv4 host can attempt a database login; valid database credentials and permissions are still required. Keep clients on `verify-full` TLS with the AWS CA certificate.

The initial import is complete. A fresh snapshot of local schema `sec` was restored transactionally into RDS. At that point, all nine tables (including the migration ledger) and three citation views matched by canonical full-row SHA-256 hashes; UUIDs and every stored field were included. View definitions and the relation inventory also matched. A fresh local comparison confirmed the source was unchanged, and the migration checksum check found no pending migrations. The manual sample added afterward means current cloud and local content are no longer expected to match.

The initial cloud import contained one company, one filing, four source documents, and no processed content. On October 6, 2026, a separate, manually prepared `manual-example-v1` sample added **24 financial facts, 3 statement excerpts, 24 table-to-fact links, 1 report excerpt with 2 sections, and 6 chunks** to RDS. The sample was committed in one transaction and verified through a fresh TLS connection; existing metadata was unchanged. Six sample queries passed under all six reader roles using the administrator's existing connection. Those role checks do not establish connectivity from teammates' own networks. The sample was partial example data, not pipeline output, and its rows were removed from the shared database on October 13, 2026. The original source files and separate local database remain unchanged.

The retained migration backup is `backups/sec_filings-rds-20261006T200820Z-030a1bf5.dump`. Its companion `.verification.json` records the backup hash, per-relation counts and hashes, TLS result, and final cloud status. Both are local and ignored by Git. Docker was recovered by preserving only its stale socket-only runtime directories and restarting; the PostgreSQL volume and Docker settings were retained.

The October 6 account setup recorded in "Clarify teammate AWS database access" created and verified six individual logins in the `sec_reader` group: `sec_jace`, `sec_bryce`, `sec_jazzy`, `sec_emma`, `sec_ruby`, and `sec_sally`. All six logins were tested from the already-allowed network and can read the SEC tables/views without shared-data write or schema-creation permissions. Credentials are shared privately.

AWS network configuration is complete for direct IPv4 connections. Successful logins from the teammates' own machines remain unverified; test each connection before marking onboarding complete. Reader accounts and their permissions are unchanged and do not need to be recreated. Michael retains shared writes initially; restricted loader permissions can be considered after local implementation and review.

For the maintainer to check live status from this checkout, after completing [local setup](developer-usage.md):

```powershell
.\.venv\Scripts\python.exe -m sec_pipeline.db_cli --env-file .env.aws status
```

## 1. Sign in and check billing

Open the [AWS console](https://console.aws.amazon.com/console/home). Complete sign-in or account creation directly in AWS. Keep passwords, payment information, and verification codes out of chat and tracked files.

In Billing and Cost Management, check the account plan, Free Tier status, credit balance, and expiration dates. Set a monthly cost budget with email alerts before creating the database; a budget alert does not cap spending. Free-plan credits and eligibility are account-specific. Sharing PostgreSQL credentials does not require inviting teams into AWS Organizations.

## 2. Review the instance configuration

For provisioning or recovery, use RDS **Standard create** so the settings are visible. Select a Free tier template if the account offers it; otherwise use the development/sandbox option and review every value. Console labels may differ by account plan. The table retains the initial instance baseline and includes the October 7 network access change.

| Setting | Configuration |
| --- | --- |
| Region | US East (N. Virginia), `us-east-1` |
| Engine | PostgreSQL 17, current supported minor version |
| Deployment | Single-AZ DB instance |
| Identifier | `sec-filings` |
| Initial database name | `sec_filings` |
| Master username | `postgres` |
| Instance | `db.t4g.micro` |
| Storage | 20 GiB gp3, encrypted |
| Storage autoscaling | Off initially; monitor free space and increase deliberately |
| Port | 5432 |
| Connectivity | No additional EC2 instance or RDS Proxy |
| Public access | Yes, for direct laptop connections |
| Security group | `sec-filings-access`: PostgreSQL TCP 5432 from `0.0.0.0/0` (Anywhere-IPv4) |
| Credentials | Self managed for this starter estimate; enter and retain the password directly in a password manager |
| Automated backups | 1 day for the Free plan; use longer retention only if the account plan allows it |
| Deletion protection | Enabled |
| Monitoring | Basic/standard options; review charges before enabling additional monitoring |

Public accessibility provides the endpoint, and the current security group permits incoming IPv4 connections on TCP 5432 without individual IP rules. Database authentication, read-only role permissions, and verified TLS remain part of the connection setup. This setting does not open other ports or add IPv6 access. A later move to restricted IPs or a private network would require updating these connection instructions.

The October 6 planning estimate for 730 running hours in `us-east-1` was approximately $11.68 compute + $2.30 storage + $3.65 for one public IPv4 address = **$17.63/month before credits**. This is a dated baseline, not a cap or a current quote. Taxes, CPU bursting, additional backup storage, traffic, and optional services can add charges. Review AWS's current pricing and creation summary before submission. No NAT gateway, VPN, EC2 instance, proxy, or paid support is included in this estimate.

After creation, wait for **Available**, then record the endpoint hostname. Verify the final security-group rule and configuration before connecting.

## 3. Configure a verified TLS connection

Use a separate ignored file named `.env.aws`; leave the local `.env` unchanged. Replace the placeholders below with the selected RDS endpoint and credentials. Use literal values, with no inline comments or variable interpolation. Keep the file private.

```dotenv
PGHOST=REPLACE_WITH_RDS_ENDPOINT
PGPORT=5432
PGDATABASE=sec_filings
PGUSER=postgres
PGPASSWORD=CHANGE_ME
PGSSLMODE=verify-full
PGSSLROOTCERT=.cache/aws-rds/us-east-1-bundle.pem
```

Run commands from the repository root so the certificate path resolves correctly. Process environment values override file values; check for old `PG*` settings if the connection targets an unexpected database. `DATABASE_URL` is not consumed by the current connection helper.

The regional CA bundle can be downloaded from AWS without any account credentials:

```powershell
New-Item -ItemType Directory -Force .cache\aws-rds | Out-Null
Invoke-WebRequest -Uri 'https://truststore.pki.rds.amazonaws.com/us-east-1/us-east-1-bundle.pem' -OutFile .cache\aws-rds\us-east-1-bundle.pem
```

`verify-full` validates both the issuing CA and the endpoint hostname. Keep it enabled. A different region needs the matching regional CA bundle.

## 4. Copy the existing database

This procedure is for a new, empty destination during deployment or recovery. It is not a refresh procedure for the populated shared RDS database.

Start Docker Desktop and the existing local database. Use the [backup workflow](database.md#backup) to produce a fresh, uniquely named custom-format dump after confirming local status. Preserve all existing backups.

Scope the fresh archive to **schema `sec`** using `pg_dump --schema=sec -Fc`, then restore that entire scoped archive into the new, empty RDS database using PostgreSQL 17 `pg_restore` and verified TLS. Use `--no-owner --no-privileges --exit-on-error --single-transaction`. Omit `--schema` from the restore command so the archive's `CREATE SCHEMA` entry is included. The local administrator role and grants should not be copied into RDS. The existing Docker container supplies a compatible client if none is installed on Windows. Copy the dump and CA bundle into that container before restoring from it, and use the corresponding container paths.

Supply passwords using an interactive password prompt or a private credential mechanism, never a command argument or connection URL. Do not use `--clean`, overwrite another populated database, or seed before restoring. Dump/restore preserves existing UUIDs, provenance, processed records, and the migration ledger.

For a new restore, run the maintainer migration and status commands:

```powershell
.\.venv\Scripts\python.exe -m sec_pipeline.db_cli --env-file .env.aws migrate
.\.venv\Scripts\python.exe -m sec_pipeline.db_cli --env-file .env.aws status
```

For a current-schema dump, `migrate` should apply nothing and validate the existing migration hashes; if migrations are pending, this command applies them. Compare all table counts, record IDs, and citation views against the source used for that dump. The initial metadata-only import contained one company, one filing, four source documents, and no processed content. The shared RDS database has since been loaded by the backfill, so use fresh counts from the actual source and destination for a new restore. Check `pg_stat_ssl` for the active connection and test reconnecting.

The source files and `source_manifest.json` are not contained in the database. Retain matching local copies for each loader until shared object storage and its file-resolution support are implemented.

## 5. Share controlled access

The six teammate logins and five team/service logins listed in the October 13 verification already belong to the read-only `sec_reader` group. Reuse these accounts for onboarding. For future people or services, create separate logins and assign appropriate group roles. Reserve schema migrations, role administration, and database ownership for Michael. Keep shared imports with Michael until a reviewed loader needs a restricted write role; scope any grant to its actual tables and operations, without schema administration or overwriting source provenance.

Each team needs the endpoint, port, database name, its own login, the CA bundle, and instructions to use `verify-full`. Share credentials privately. Under the current Anywhere-IPv4 rule, teammates do not need to submit public IP addresses. Verify login and a reader query from each teammate's machine before calling onboarding complete; local success alone does not prove another team's network can connect.

## References

- [RDS creation settings](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_CreateDBInstance.html)
- [RDS networking](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_VPC.WorkingWithRDSInstanceinaVPC.html)
- [RDS certificate bundles](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html)
- [Regional RDS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/us-east-1/index.json)
- [Public IPv4 pricing](https://aws.amazon.com/vpc/pricing/)
- [Free Tier rules](https://aws.amazon.com/free/free-tier-faqs/)
