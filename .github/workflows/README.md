# GitHub Workflows

## Required Repository Secrets

- `AZURE_CLIENT_ID`
- `AZURE_TENANT_ID`
- `AZURE_SUBSCRIPTION_ID`
- `AZURE_WEBAPP_NAME` (for UI deployment)
- `AZURE_WEBAPP_PUBLISH_PROFILE` (for UI deployment)
- `AZURE_API_WEBAPP_NAME` (for API deployment)
- `AZURE_API_WEBAPP_PUBLISH_PROFILE` (for API deployment)
- `FABRIC_API_ENDPOINT` (optional, used during UI config sync)

## Workflows

- `deploy-fabric.yml`: Deploys Fabric core items using `fabric/deploy/deploy-fabric-components.ps1`.
- `deploy-ui.yml`: Syncs Fabric API config into UI, builds Angular UI, and deploys it to Azure Web App when deploy secrets are available.
- `deploy-api.yml`: Builds and deploys API package from `api/` to Azure Web App when API deploy secrets are available.

All workflows use component-based `paths` filters, so docs-only updates (for example `docs/**` and `README.md`) do not trigger deployment pipelines.
