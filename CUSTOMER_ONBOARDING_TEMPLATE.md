# Customer Onboarding Template (Existing Fabric and OneLake)

Use this template when onboarding a customer that already has a Fabric workspace, OneLake data, and existing operational tables.

## 1. Customer Profile
- Customer name:
- Environment: dev / test / prod
- Date:
- Owner:
- Approver:

## 2. Source Repository
- Repo URL:
- Branch created for customer config:
- Commit/tag baseline:

## 3. Customer Fabric Targets
- Fabric workspace name:
- Fabric workspace ID:
- Power BI workspace URL:
- Tenant ID:
- Subscription ID:

## 4. Existing OneLake and Data Targets
- Existing Lakehouse name:
- Existing Warehouse name:
- Existing semantic model name (optional):
- Existing report name (optional):
- Data zones to preserve (no overwrite):

## 5. Minimal Config Changes
Update these files only:

1. fabric/config/deployment.target.json
- workspaceId:
- tenantId:
- subscriptionId:
- powerBiUrl:
- fabricItems.lakehouse:
- fabricItems.warehouse:
- fabricItems.semanticModel (optional):

2. fabric/config/runtime.config.json
- workspace.fabricWorkspaceId:
- workspace.lakehouse:
- workspace.warehouse:
- workspace.semanticModel (optional):
- azure.subscriptionId:
- azure.resourceGroup:
- azure.location:
- foundry.projectEndpoint (optional):

3. src/assets/config/app-config.json
- endpoints.apiBaseUrl:
- endpoints.uiBaseUrl:
- tenant/environment display values:

4. src/assets/config/profiles/dev.app-config.json
- apiBaseUrl:
- uiBaseUrl:

5. src/assets/config/profiles/prod.app-config.json
- apiBaseUrl:
- uiBaseUrl:

## 6. Identity and Access Checklist
- GitHub OIDC principal added to Fabric workspace (Admin or Contributor)
- Tenant setting allows service principal API access for Fabric/Power BI
- Azure role assignments completed for deployment and runtime identities
- Foundry runtime roles assigned (if Foundry is enabled)

## 7. Workflow Tags and Modes
Workflow: .github/workflows/03-dataflow-deploy-fabric.yml

- [CUSTOMER-SAFE] default
  - Mock data generation disabled
  - Intended for onboarding against existing customer OneLake data

- [NON-CUSTOMER/DEMO]
  - Enable workflow_dispatch input: enable_mock_data=true
  - Generates synthetic objects and uploads them under deployment/output/objects
  - Do not use for customer production onboarding without explicit approval

Workflow: .github/workflows/08-dataflow-demo-populate-lakehouse.yml
- [NON-CUSTOMER/DEMO]
  - Generates mock CSVs and loads them into Lakehouse Delta tables via Fabric notebook job
  - Use for demo/sandbox seeding only
  - Do not run in customer production onboarding unless explicitly approved

## 8. Safe Validation and Deployment Order
1. Run workflow 01 validate
2. Run workflow 03 with what_if=true (customer-safe dry run)
3. Review output and confirm no destructive operations
4. Run workflow 03 actual deploy (customer-safe mode)
5. Run workflows 04, 05, 06
6. Run workflow 07 only if Foundry integration is in scope

## 9. Acceptance Sign-Off
- Config review complete:
- Security review complete:
- What-if reviewed and approved:
- Production deployment approved:
- Smoke tests passed:
- Final sign-off name/date:
