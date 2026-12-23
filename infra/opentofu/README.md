# Kubernetes deployment

This OpenTofu root deploys a single internal service into an **existing Kubernetes namespace**. It creates API and worker Deployments, a ClusterIP Service on port 80 and a PodDisruptionBudget for the API. Defaults are two API replicas and one worker. They share the same immutable application image. The API requires a key.

## Prerequisites

Use OpenTofu 1.9 or later within the 1.x series, an explicit kubeconfig context, a namespace (default `mail-router`) and a published image address with a SHA-256 digest. The cluster must be able to pull it. Supply PostgreSQL, a reachable Ollama server with the configured model and an approved SMTP relay separately. Limit network access to those dependencies and the clients that need the internal Service.

Create two namespace-scoped Secrets through the existing secret manager. OpenTofu references their names only. Do not put credential values in OpenTofu inputs or state.

| Secret | Environment keys |
| --- | --- |
| `mail-router-api` | `DATABASE_URL` and `API_KEY`. Optionally `RATE_PER_MINUTE` and `QUEUE_CAPACITY`. |
| `mail-router-worker` | The same `DATABASE_URL`, `OLLAMA_URL`, `OLLAMA_MODEL`, `SMTP_HOST`, `SMTP_PORT` and `MAIL_FROM`. Set `SMTP_STARTTLS` with the SMTP credentials when authenticating. |

Both processes need access to the same database schema, including permission to apply the [startup migrations](../../src/mail_router/infrastructure/migrations). Secret changes supplied as environment variables take effect when pods restart. Configure an access-controlled remote state backend and your cluster's ingress, TLS, backups and network policies before production use.

## Validate and plan

From the repository root, `make infra` installs the locked provider, validates the configuration and executes mock-provider plan tests. These tests require no cluster credentials and create no cluster resources.

CI uses the OpenTofu release in [`.opentofu-version`](../../.opentofu-version) and keeps [`.terraform.lock.hcl`](.terraform.lock.hcl) read-only. After a provider change, use that CLI version to run `make infra-lock` from the repository root. This records the signed package checksums for both Linux and macOS on AMD64 and ARM64. Review the lockfile diff, run `make infra` and commit the updated lockfile with the provider change.

For an actual plan, export `TF_VAR_context` and `TF_VAR_image` with the target context and published image reference. Set `TF_VAR_namespace` or `TF_VAR_kubeconfig` if needed.

```sh
tofu -chdir=infra/opentofu init
tofu -chdir=infra/opentofu plan -out=router.tfplan
```

Review the namespace, image digest, service exposure and replica counts. Apply the reviewed plan only in the intended environment.

```sh
tofu -chdir=infra/opentofu apply router.tfplan
```

For a rollback, plan with the prior compatible image digest and review the plan again. OpenTofu does not downgrade database schemas. For diagnostics, see the [operations guide](../../OPERATIONS.md).
