# GitHub Workflows

## Required Repository Secrets

Core deployment and validation:
- `AZURE_CLIENT_ID`
- `AZURE_TENANT_ID`
- `AZURE_SUBSCRIPTION_ID`
- `AZURE_WEBAPP_NAME` (UI deployment)
- `AZURE_WEBAPP_PUBLISH_PROFILE` (UI deployment)
- `AZURE_API_WEBAPP_NAME` (API deployment)
- `AZURE_API_WEBAPP_PUBLISH_PROFILE` (API deployment)
- `FABRIC_API_ENDPOINT` (optional, used during UI config sync)
- `FABRIC_UI_BASE_URL` (optional, used during UI config sync)

Foundry private-endpoint deployment stage:
- `AZURE_FOUNDRY_PROJECT_RESOURCE_ID`
- `AZURE_FOUNDRY_PRIVATE_ENDPOINT_RESOURCE_ID`
- `AZURE_FOUNDRY_PRIVATE_DNS_ZONE_ID`
- `AZURE_FOUNDRY_UAMI_PRINCIPAL_ID`

## Numbered Workflows by Dataflow Stage

1. `01-dataflow-validate.yml`
- Validates Angular build, Python compilation, and workflow YAML linting.

2. `02-dataflow-model-train.yml`
- Runs multi-model training when OneLake extract files are available.

3. `03-dataflow-deploy-fabric.yml`
- Deploys Fabric components with optional what-if mode.

4. `04-dataflow-deploy-api.yml`
- Builds and deploys API package when `api/` exists.

5. `05-dataflow-deploy-ui.yml`
- Syncs config, builds UI, publishes artifact, and deploys web app.

6. `06-dataflow-smoke-test.yml`
- Validates config contract (including chat assistant endpoint) and optional endpoint checks.

7. `07-dataflow-deploy-foundry-agents.yml`
- Validates Foundry private endpoint, private DNS, and managed identity inputs.
- Assigns Foundry runtime RBAC for managed identity.
- Resolves Foundry endpoint/model settings and provisions Foundry agents via REST.
- Publishes Foundry deployment manifest artifact.

All workflows use `paths` filters to avoid unnecessary execution for unrelated changes.

## Bootstrap Secrets and RBAC

Use the bootstrap script to create/update all required repository secrets and enforce core Azure RBAC and networking posture:

```powershell
pwsh -File scripts/bootstrap_github_secrets_and_rbac.ps1
```

What this script configures:
- GitHub OIDC federated credential for the deployment identity.
- RBAC role assignments for deployment and Foundry runtime access.
- API App Service VNet integration and private endpoint wiring.
- API private/public access posture (API private, UI public internet).
- Required GitHub repository secrets for workflows 03, 04, 05, and 07.
