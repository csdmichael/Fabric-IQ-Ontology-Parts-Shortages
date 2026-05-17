# Report Deployment Artifacts

Place Power BI report artifacts here for automated deployment by [fabric/deploy/deploy-fabric-components.ps1](../deploy/deploy-fabric-components.ps1).

Supported artifact type:
- `.pbix` files

Behavior:
- Each PBIX is imported into the target workspace using the file name (without extension) as report/dataset display name.
- Name conflict mode is `CreateOrOverwrite`.

Example:
- `fabric/reports/ShortageOperations.pbix` -> report name `ShortageOperations`
