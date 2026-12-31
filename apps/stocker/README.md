## Stocker

The Stocker application uses a custom container that runs a Python application.
The application queries the Finnhub API for a stock price.

A Kubernetes cronjob runs the container and specifies what stock symbol to query.
The stock symbol, price, and time is stored in a Postgres service running in k8s.

The job exits non-zero if the API, the data, or the database fails, so Kubernetes marks it as failed.

## Container

The small Python application runs in a container I created. GitHub Actions tests, scans, publishes and signs it.

- Signed images: `ghcr.io/mikebarkas/homelab-stocker` (1.1.0 and newer)
- Older images, unsigned: https://hub.docker.com/r/mikebarkas/homelab-stocker/tags

```mermaid
flowchart LR
    pr([Pull request]) --> test["Tests"]
    pr --> scan["Build and scan<br/>Trivy"]
    tag([Tag stocker-x.y.z]) --> test
    tag --> scan
    test --> publish["Build amd64 and arm64<br/>SBOM and provenance"]
    scan --> publish
    publish -->|tags only| ghcr[("GHCR")]
    ghcr --> sign["Sign the digest<br/>Cosign"]
```

### Release

Push a tag from the commit to release. The workflow summary shows the image digest to use in the CronJobs.

```bash
git tag -a stocker-1.1.0 -m "Stocker 1.1.0"
git push <remote> stocker-1.1.0
```

### Check the signature

This proves the image was built by this repo's workflow from that tag. It needs [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/).

```bash
cosign verify ghcr.io/mikebarkas/homelab-stocker:1.1.0 \
  --certificate-identity https://github.com/mikebarkas/homelab/.github/workflows/stocker-image.yml@refs/tags/stocker-1.1.0 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

### Run the tests

```bash
cd apps/stocker
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest
```

### Design decisions

- **No stored registry password or signing key.** GitHub gives each run a short-lived token for GHCR, and Cosign signs with the workflow's OIDC identity.
- **Actions are pinned to commits, and base and tool images to digests.** Tags can be moved: in March 2026 attackers pointed [Trivy's action tags](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23) at malicious code. The trade-off is that updates have to be made on purpose.
- **The scan fails only on HIGH and CRITICAL vulnerabilities that have a fix.** Failing on ones with no fix would block releases with nothing to do about it.
- **The scan covers the amd64 image.** The arm64 image is built from the same files but is not scanned separately.
- **The final image has no pip.** The app never installs packages, and pip's bundled libraries had vulnerabilities of their own.

## Sync to Supabase

For the data to be public available to the dashboard, the k8s postgres data is synced to
Supabase with a cronjob.

The `stocker-sync` CronJob copies new rows from the `stock` table to Supabase for the
stocker dashboard. It runs at :40 past each hour, 10:40-16:40 ET, after the collectors.

- Code and image: https://github.com/mikebarkas/stocker-dashboard (`sync/`)
- `cron-sync.yaml`: the CronJob, image `ghcr.io/mikebarkas/stocker-sync`
- `secret-sync.yaml`: template for the `stocker-sync-env` secret (fill in locally, never commit values)
- `configmap-supabase-ca.yaml`: Supabase's public CA certificate, used to verify the TLS connection

The sync reads homelab Postgres as the read-only role `stocker_sync`, not `postgres`.
