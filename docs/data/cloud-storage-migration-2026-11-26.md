# Dataset cloud storage — 26 November 2026

Status: **complete for all available inventoried sources**, with the deleted
How2Sign ZIP explicitly excluded by the user. **1,068 unique cloud
objects** contain **5.996 GiB** of source bytes. **1,176 local
binary copies** were removed after verification. Small metadata and active demo
assets remain local. Available disk space at completion: **10.45 GiB**.

The final S3 version inventory confirmed every required object version exists.
A real training clip was restored to temporary storage and matched its original full SHA-256; the temporary copy was then removed. No holdout clip was used.
See the [completion summary](cloud-storage-migration-2026-11-26.json).

## Destination and scope

Private bucket: **`neosignis-datasets-324793866495-us-east-1`**, region `us-east-1`.
[Open the bucket in AWS](https://us-east-1.console.aws.amazon.com/s3/buckets/neosignis-datasets-324793866495-us-east-1?region=us-east-1).
Use the existing `neosignis-login` AWS CLI profile. Credentials are never stored
in this repository, the migration manifest, or the bucket.

The inventory covers PopSign originals, downloaded TAR files, training caches,
prepared data, review/evaluation bundles, and retired How2Sign/Uni-Sign research
assets. The user confirmed deleting `Downloads/val_rgb_front_clips.zip`; it is
an **intentional exclusion with no cloud copy**, not a successful migration.
The external ASL Citizen drive was not connected and could not be inventoried.

`datasets/popsign-v1/` and `datasets/research-retired/` remain separate. This
storage operation does not change any dataset license, review status, approved
training source, model quality gate, or evaluation partition.

## Integrity and local space

The immutable inventory is `data/local/cloud-migration-2026-11-26/manifest.json`.
Its cloud location is recorded in each dataset's `CLOUD_STORAGE.json` marker.
Multiple local paths with identical bytes share one content-addressed S3 object;
the manifest preserves every original path, byte count, and SHA-256 hash.

Single-request uploads are checked against S3's full-object SHA-256. Large files
use resumable 8 MiB parts. Their complete local SHA-256 is checked against the
inventory, every part receives a server-validated SHA-256, and the final S3
composite SHA-256 must match the preserved part proof. Proofs are also stored in
the bucket. Size, encryption and version identity are checked before removal.

Only verified local binary copies are removed. Small manifests, labels,
attribution, review notes and frozen holdout locks remain local, byte-for-byte.
Holdout videos are hashed for backup integrity; they are not decoded, fitted,
visually reviewed, or evaluated. The active PopSign model checkpoints and
`data/local/call-language/` assets remain local for the running demo.

The bucket blocks public access, disables ACLs, uses SSE-S3 encryption, requires
HTTPS and enables versioning. Completed objects have no automatic expiry. Only
abandoned multipart uploads are aborted after seven days. No customer-managed
KMS keys, training servers, or inference endpoints were provisioned.

## Restore one dataset

From the repository root, with a working AWS session:

```sh
PYTHONPATH=src .venv/bin/python scripts/data/migrate_datasets_s3.py restore \
  --manifest data/local/cloud-migration-2026-11-26/manifest.json \
  --scope popsign-vocabulary-15-2026-11-25 \
  --destination /Volumes/YOUR_DRIVE/Neosignis
```

This restores the original layout under
`/Volumes/YOUR_DRIVE/Neosignis/data/local/popsign-vocabulary-15-2026-11-25/`.
Choose an existing mounted drive or another destination with sufficient space.
Use the repository's absolute path as the destination to restore locally.
The command checks restored bytes against their original full SHA-256 and
refuses to overwrite a different local file. Other scope IDs are in the manifest.

If the local inventory is lost, download the matching `manifest.json` from
the bucket's `snapshots/cloud-migration-2026-11-26/` prefix first. The completion
receipt records verified version IDs and the intentional exclusion. S3 originals
are not automatically streamed by the existing training loader; restore the
selected sample to local or external storage before training.

## Resume a transfer

```sh
PYTHONPATH=src .venv/bin/python scripts/data/migrate_datasets_s3.py upload \
  --manifest data/local/cloud-migration-2026-11-26/manifest.json \
  --workers 3 --remove-verified-local --continue-missing-sources
```

Existing cloud objects are rechecked. Multipart parts already accepted by S3
are reused. Missing or changed sources remain explicit and do not authorize
deleting an unverified local file. The user's ZIP exclusion is closed separately
only after every remaining required cloud version is present.

## Cost

The checked US East (N. Virginia) Standard rate is $0.023 per binary GB-month.
The initial inventory was approximately $0.18/month before excluding the deleted
ZIP. Request charges are additional; credits and taxes affect the bill. No free
storage allowance is assumed. Current account credit was approximately $100 at
the pre-migration check. See [S3 pricing](https://aws.amazon.com/s3/pricing/).
Verified source bytes correspond to approximately **$0.14/month** in Standard storage before credits, tax and request charges. Small manifests and multipart proofs add a small amount of storage; request charges and retries are additional. The user also ran the CloudShell source-resume command: both targets were already verified, so it did not download additional source bytes.
