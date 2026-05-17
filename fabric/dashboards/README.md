# Dashboard Deployment Definitions

Place dashboard definition files here for automated dashboard creation by [fabric/deploy/deploy-fabric-components.ps1](../deploy/deploy-fabric-components.ps1).

Supported artifact type:
- `.json` files

Supported JSON fields:
- `displayName` (preferred)
- `name` (fallback)

If neither `displayName` nor `name` is provided, the dashboard file name is used.

Example file:

```json
{
  "displayName": "Shortages Executive Dashboard"
}
```
