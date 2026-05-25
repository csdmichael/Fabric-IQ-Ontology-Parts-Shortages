param(
    [string]$ResourceGroup,
    [string]$SubscriptionId,
    [string]$TenantId = "",
    [string]$UiWebAppName,
    [string]$ApiWebAppName,
    [string]$UiPublicUrl,
    [string]$ApiBaseUrl,
    [string]$VnetName,
    [string]$ApiIntegrationSubnetName,
    [string]$ApiPrivateEndpointSubnetName,
    [string]$ApiPrivateEndpointName,
    [string]$FoundryAccountName,
    [string]$FoundryProjectName,
    [string]$FoundryPrivateEndpointName,
    [string]$FoundryPrivateDnsZoneName = "privatelink.services.ai.azure.com",
    [string]$FabricWorkspaceId,
    [ValidateSet("Admin", "Member", "Contributor", "Viewer")]
    [string]$FabricWorkspaceAccessRight = "Admin",
    [string]$GithubOidcIdentityName,
    [string]$RuntimeUserAssignedIdentityName,
    [string]$CosmosAccountName,
    [string]$ApiSystemMiPrincipalId,
    [string]$AzureConfigPath = "deployments/config/azure.config.json",
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"

# Load Azure resource coordinates from deployments/config/azure.config.json so
# nothing is hardcoded. Caller-supplied parameters always win over the file.
if (Test-Path $AzureConfigPath) {
    try {
        $azCfg = Get-Content $AzureConfigPath -Raw | ConvertFrom-Json
        if (-not $ResourceGroup    -and $azCfg.resourceGroup)              { $ResourceGroup = $azCfg.resourceGroup }
        if (-not $SubscriptionId   -and $azCfg.subscriptionId)             { $SubscriptionId = $azCfg.subscriptionId }
        if (-not $TenantId         -and $azCfg.tenantId)                   { $TenantId = $azCfg.tenantId }
        if (-not $UiWebAppName     -and $azCfg.apps.ui.name)               { $UiWebAppName = $azCfg.apps.ui.name }
        if (-not $ApiWebAppName    -and $azCfg.apps.api.name)              { $ApiWebAppName = $azCfg.apps.api.name }
        if (-not $UiPublicUrl      -and $azCfg.apps.ui.publicUrl)          { $UiPublicUrl = $azCfg.apps.ui.publicUrl }
        if (-not $ApiBaseUrl       -and $azCfg.apps.api.publicUrl)         { $ApiBaseUrl = $azCfg.apps.api.publicUrl }
        if (-not $FoundryAccountName -and $azCfg.foundry.accountName)      { $FoundryAccountName = $azCfg.foundry.accountName }
        if (-not $FoundryProjectName -and $azCfg.foundry.projectName)      { $FoundryProjectName = $azCfg.foundry.projectName }
        if (-not $FabricWorkspaceId  -and $azCfg.fabric.workspaceId)       { $FabricWorkspaceId = $azCfg.fabric.workspaceId }
        if (-not $CosmosAccountName  -and $azCfg.cosmos.accountName)       { $CosmosAccountName = $azCfg.cosmos.accountName }
        if (-not $VnetName           -and $azCfg.networking.vnet.name)     { $VnetName = $azCfg.networking.vnet.name }
        if (-not $ApiIntegrationSubnetName     -and $azCfg.networking.subnets.appservice.name)       { $ApiIntegrationSubnetName     = $azCfg.networking.subnets.appservice.name }
        if (-not $ApiPrivateEndpointSubnetName -and $azCfg.networking.subnets.privateEndpoints.name) { $ApiPrivateEndpointSubnetName = $azCfg.networking.subnets.privateEndpoints.name }
        $peCfg = if ($azCfg.networking.PSObject.Properties.Name -contains 'privateEndpoints') { $azCfg.networking.privateEndpoints } else { $null }
        if (-not $ApiPrivateEndpointName     -and $peCfg -and $peCfg.api)     { $ApiPrivateEndpointName     = $peCfg.api }
        if (-not $FoundryPrivateEndpointName -and $peCfg -and $peCfg.foundry) { $FoundryPrivateEndpointName = $peCfg.foundry }
        if (-not $GithubOidcIdentityName          -and $azCfg.identities.githubOidc.name) { $GithubOidcIdentityName          = $azCfg.identities.githubOidc.name }
        if (-not $RuntimeUserAssignedIdentityName -and $azCfg.identities.runtime.name)    { $RuntimeUserAssignedIdentityName = $azCfg.identities.runtime.name }
        if (-not $ApiSystemMiPrincipalId -and $azCfg.managedIdentity.appServicePrincipalId) {
            $ApiSystemMiPrincipalId = $azCfg.managedIdentity.appServicePrincipalId
        }
    } catch {
        throw "Failed to parse ${AzureConfigPath}: $_"
    }
}

foreach ($required in @('ResourceGroup','SubscriptionId','UiWebAppName','ApiWebAppName','UiPublicUrl','ApiBaseUrl','FoundryAccountName','FoundryProjectName','FabricWorkspaceId','VnetName','ApiIntegrationSubnetName','ApiPrivateEndpointSubnetName','ApiPrivateEndpointName','FoundryPrivateEndpointName','GithubOidcIdentityName','RuntimeUserAssignedIdentityName','CosmosAccountName')) {
    if ([string]::IsNullOrWhiteSpace((Get-Variable -Name $required -ValueOnly))) {
        throw "Missing required parameter '$required'. Pass it explicitly or populate $AzureConfigPath."
    }
}

function Require-Command {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command not found: $Name"
    }
}

function Set-GitHubSecret {
    param(
        [string]$Name,
        [string]$Value
    )
    if ([string]::IsNullOrWhiteSpace($Value)) {
        throw "Cannot set empty secret value for $Name"
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] gh secret set $Name"
        return
    }

    $Value | gh secret set $Name
    Write-Host "Updated GitHub secret: $Name"
}

function Set-GitHubVariable {
    # GitHub Actions repository variable (non-secret). Used for non-sensitive
    # config values referenced as ${{ vars.NAME }} in workflows — e.g. the
    # Fabric data agent connection ID picked up by workflow 07.
    param(
        [string]$Name,
        [string]$Value
    )
    if ([string]::IsNullOrWhiteSpace($Value)) {
        throw "Cannot set empty variable value for $Name"
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] gh variable set $Name --body <value>"
        return
    }

    gh variable set $Name --body $Value | Out-Null
    Write-Host "Updated GitHub repo variable: $Name"
}

function Ensure-RoleAssignment {
    param(
        [string]$AssigneeObjectId,
        [string]$Role,
        [string]$Scope,
        [string]$PrincipalType = "ServicePrincipal"
    )

    $existsRaw = az role assignment list --assignee $AssigneeObjectId --scope $Scope --query "[?roleDefinitionName=='$Role'] | length(@)" -o tsv 2>$null
    $exists = 0
    if ($existsRaw -match '^\d+$') {
        $exists = [int]$existsRaw
    }

    if ($exists -gt 0) {
        Write-Host "Role assignment already exists: $Role on $Scope"
        return
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] az role assignment create --assignee-object-id $AssigneeObjectId --role '$Role' --scope $Scope"
        return
    }

    az role assignment create --assignee-object-id $AssigneeObjectId --assignee-principal-type $PrincipalType --role $Role --scope $Scope --only-show-errors | Out-Null
    Write-Host "Created role assignment: $Role on $Scope"
}

function Ensure-FederatedCredential {
    param(
        [string]$IdentityResourceGroup,
        [string]$IdentityName,
        [string]$CredentialName,
        [string]$Subject
    )

    $exists = az identity federated-credential list --resource-group $IdentityResourceGroup --identity-name $IdentityName --query "[?name=='$CredentialName'] | length(@)" -o tsv
    if ($exists -and [int]$exists -gt 0) {
        Write-Host "Federated credential exists: $CredentialName"
        return
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] az identity federated-credential create --name $CredentialName"
        return
    }

    az identity federated-credential create `
        --name $CredentialName `
        --resource-group $IdentityResourceGroup `
        --identity-name $IdentityName `
        --issuer "https://token.actions.githubusercontent.com" `
        --subject $Subject `
        --audiences "api://AzureADTokenExchange" `
        --only-show-errors | Out-Null

    Write-Host "Created federated credential: $CredentialName"
}

function Ensure-FabricWorkspaceAccess {
    param(
        [string]$WorkspaceId,
        [string]$PrincipalAppId,
        [string]$AccessRight
    )

    if ([string]::IsNullOrWhiteSpace($WorkspaceId)) {
        throw "Fabric workspace ID is required."
    }

    if ([string]::IsNullOrWhiteSpace($PrincipalAppId)) {
        throw "Principal app ID is required for Fabric workspace access assignment."
    }

    $pbiToken = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
    if ([string]::IsNullOrWhiteSpace($pbiToken)) {
        throw "Failed to acquire Power BI/Fabric access token."
    }

    $headers = @{ Authorization = "Bearer $pbiToken" }
    $usersUri = "https://api.powerbi.com/v1.0/myorg/groups/$WorkspaceId/users"
    try {
        $current = Invoke-RestMethod -Method Get -Uri $usersUri -Headers $headers
    } catch {
        throw "Unable to read Fabric workspace users for '$WorkspaceId'. Ensure this caller is Fabric/Power BI workspace admin and tenant setting allows service principal API access. Original error: $($_.Exception.Message)"
    }
    $existing = $current.value | Where-Object { $_.principalType -eq "App" -and $_.identifier -eq $PrincipalAppId } | Select-Object -First 1

    if ($null -ne $existing -and $existing.groupUserAccessRight -eq $AccessRight) {
        Write-Host "Fabric workspace access already exists: App $PrincipalAppId as $AccessRight on workspace $WorkspaceId"
        return
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] Would grant Fabric workspace access: App $PrincipalAppId as $AccessRight on workspace $WorkspaceId"
        return
    }

    $body = @{
        identifier = $PrincipalAppId
        principalType = "App"
        groupUserAccessRight = $AccessRight
    } | ConvertTo-Json

    try {
        Invoke-RestMethod -Method Post -Uri $usersUri -Headers $headers -ContentType "application/json" -Body $body | Out-Null
    } catch {
        throw "Failed to grant Fabric workspace access for app '$PrincipalAppId' on workspace '$WorkspaceId'. Ensure your caller is workspace admin and tenant setting allows service principals. Original error: $($_.Exception.Message)"
    }
    Write-Host "Granted Fabric workspace access: App $PrincipalAppId as $AccessRight on workspace $WorkspaceId"
}

function Ensure-WebAppVnetIntegration {
    param(
        [string]$WebAppName,
        [string]$Vnet,
        [string]$Subnet
    )

    $integration = az webapp vnet-integration list --name $WebAppName --resource-group $ResourceGroup --query "[?subnetResourceId!=null] | length(@)" -o tsv
    if ($integration -and [int]$integration -gt 0) {
        Write-Host "VNet integration already configured for $WebAppName"
        return
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] az webapp vnet-integration add --name $WebAppName --vnet $Vnet --subnet $Subnet"
        return
    }

    az webapp vnet-integration add --name $WebAppName --resource-group $ResourceGroup --vnet $Vnet --subnet $Subnet --only-show-errors | Out-Null
    Write-Host "Configured VNet integration for $WebAppName"
}

function Ensure-ApiPrivateEndpoint {
    param(
        [string]$WebAppName,
        [string]$PrivateEndpointName,
        [string]$Vnet,
        [string]$Subnet,
        [string]$PrivateDnsZoneName
    )

    $webAppId = az webapp show --name $WebAppName --resource-group $ResourceGroup --query id -o tsv
    $peExists = ""
    try {
        $peExists = az network private-endpoint show --name $PrivateEndpointName --resource-group $ResourceGroup --query id -o tsv 2>$null
    } catch {
        $peExists = ""
    }

    if (-not [string]::IsNullOrWhiteSpace($peExists)) {
        Write-Host "Private endpoint already exists: $PrivateEndpointName"
    } elseif ($WhatIf) {
        Write-Host "[WhatIf] az network private-endpoint create --name $PrivateEndpointName"
    } else {
        az network private-endpoint create `
            --name $PrivateEndpointName `
            --resource-group $ResourceGroup `
            --vnet-name $Vnet `
            --subnet $Subnet `
            --private-connection-resource-id $webAppId `
            --group-id sites `
            --connection-name "$PrivateEndpointName-conn" `
            --only-show-errors | Out-Null
        Write-Host "Created private endpoint: $PrivateEndpointName"
    }

    $zoneExists = ""
    try {
        $zoneExists = az network private-dns zone show --name $PrivateDnsZoneName --resource-group $ResourceGroup --query id -o tsv 2>$null
    } catch {
        $zoneExists = ""
    }
    if ([string]::IsNullOrWhiteSpace($zoneExists)) {
        if ($WhatIf) {
            Write-Host "[WhatIf] az network private-dns zone create --name $PrivateDnsZoneName"
        } else {
            az network private-dns zone create --resource-group $ResourceGroup --name $PrivateDnsZoneName --only-show-errors | Out-Null
            Write-Host "Created private DNS zone: $PrivateDnsZoneName"
        }
    }

    $zoneLinkPrefix = ($PrivateDnsZoneName -replace '\\.', '-')
    $zoneLinkName = "$zoneLinkPrefix-link"
    $zoneLinkExists = ""
    try {
        $zoneLinkExists = az network private-dns link vnet show --resource-group $ResourceGroup --zone-name $PrivateDnsZoneName --name $zoneLinkName --query id -o tsv 2>$null
    } catch {
        $zoneLinkExists = ""
    }
    if ([string]::IsNullOrWhiteSpace($zoneLinkExists)) {
        if ($WhatIf) {
            Write-Host "[WhatIf] az network private-dns link vnet create --name $zoneLinkName"
        } else {
            az network private-dns link vnet create `
                --resource-group $ResourceGroup `
                --zone-name $PrivateDnsZoneName `
                --name $zoneLinkName `
                --virtual-network $Vnet `
                --registration-enabled false `
                --only-show-errors | Out-Null
            Write-Host "Linked private DNS zone to VNet: $PrivateDnsZoneName"
        }
    }

    $zoneGroupName = "${PrivateEndpointName}-zonegroup"
    if ($WhatIf) {
        Write-Host "[WhatIf] az network private-endpoint dns-zone-group create --name $zoneGroupName"
        return
    }

    $zoneId = az network private-dns zone show --name $PrivateDnsZoneName --resource-group $ResourceGroup --query id -o tsv
    $zoneGroupExists = ""
    try {
        $zoneGroupExists = az network private-endpoint dns-zone-group show --resource-group $ResourceGroup --endpoint-name $PrivateEndpointName --name $zoneGroupName --query name -o tsv 2>$null
    } catch {
        $zoneGroupExists = ""
    }

    if (-not [string]::IsNullOrWhiteSpace($zoneGroupExists)) {
        Write-Host "Private endpoint DNS zone group already exists: $zoneGroupName"
    } else {
        az network private-endpoint dns-zone-group create `
            --resource-group $ResourceGroup `
            --endpoint-name $PrivateEndpointName `
            --name $zoneGroupName `
            --private-dns-zone $zoneId `
            --zone-name "privatelink-azurewebsites" `
            --only-show-errors | Out-Null
        Write-Host "Linked private endpoint to DNS zone: $PrivateDnsZoneName"
    }
}

Require-Command az
Require-Command gh
Require-Command git

az account show | Out-Null
$ghAuth = gh auth status 2>&1 | Out-String
if ($ghAuth -notmatch "Active account: true") {
    throw "GitHub CLI is not authenticated. Run: gh auth login"
}

az account set --subscription $SubscriptionId
if ([string]::IsNullOrWhiteSpace($TenantId)) {
    $TenantId = az account show --query tenantId -o tsv
}

$remoteUrl = git config --get remote.origin.url
if ([string]::IsNullOrWhiteSpace($remoteUrl)) {
    throw "Could not determine git remote origin URL"
}

$repoSlug = ""
if ($remoteUrl -match "github.com[:/](.+?)(\.git)?$") {
    $repoSlug = $matches[1]
}
if ([string]::IsNullOrWhiteSpace($repoSlug)) {
    throw "Could not parse GitHub repository slug from remote URL: $remoteUrl"
}

$oidcIdentity = az identity show --name $GithubOidcIdentityName --resource-group $ResourceGroup | ConvertFrom-Json
$runtimeIdentity = az identity show --name $RuntimeUserAssignedIdentityName --resource-group $ResourceGroup | ConvertFrom-Json
$foundryProjectId = "/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.CognitiveServices/accounts/$FoundryAccountName/projects/$FoundryProjectName"
$foundryProject = az resource show --ids $foundryProjectId | ConvertFrom-Json
$foundryPrivateEndpoint = az network private-endpoint show --name $FoundryPrivateEndpointName --resource-group $ResourceGroup | ConvertFrom-Json
$foundryPrivateDnsZone = az network private-dns zone show --name $FoundryPrivateDnsZoneName --resource-group $ResourceGroup | ConvertFrom-Json

$federatedCredentialName = "github-actions-main"
$subject = "repo:$repoSlug:ref:refs/heads/main"
Ensure-FederatedCredential -IdentityResourceGroup $ResourceGroup -IdentityName $GithubOidcIdentityName -CredentialName $federatedCredentialName -Subject $subject
Ensure-FabricWorkspaceAccess -WorkspaceId $FabricWorkspaceId -PrincipalAppId $oidcIdentity.clientId -AccessRight $FabricWorkspaceAccessRight

$resourceGroupScope = "/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup"
Ensure-RoleAssignment -AssigneeObjectId $oidcIdentity.principalId -Role "Contributor" -Scope $resourceGroupScope
Ensure-RoleAssignment -AssigneeObjectId $oidcIdentity.principalId -Role "User Access Administrator" -Scope $resourceGroupScope
Ensure-RoleAssignment -AssigneeObjectId $runtimeIdentity.principalId -Role "Cognitive Services OpenAI User" -Scope $foundryProject.id

# Cosmos DB SQL data-plane RBAC. The API uses its system-assigned MI to read/write
# the users, audit, agentchat, mlconfig, and mloutput containers. "Cosmos DB Built-in Data
# Contributor" (id 00000000-0000-0000-0000-000000000002) is a Cosmos-specific
# role assigned via `az cosmosdb sql role assignment create`, NOT `az role
# assignment create`.
if (-not [string]::IsNullOrWhiteSpace($CosmosAccountName) -and -not [string]::IsNullOrWhiteSpace($ApiSystemMiPrincipalId)) {
    $cosmosAccountScope = "/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.DocumentDB/databaseAccounts/$CosmosAccountName"
    $cosmosDataContributorRoleId = "00000000-0000-0000-0000-000000000002"
    $existingRaw = az cosmosdb sql role assignment list --account-name $CosmosAccountName --resource-group $ResourceGroup --query "[?principalId=='$ApiSystemMiPrincipalId' && roleDefinitionId=='$cosmosAccountScope/sqlRoleDefinitions/$cosmosDataContributorRoleId'] | length(@)" -o tsv 2>$null
    $existing = 0
    if ($existingRaw -match '^\d+$') { $existing = [int]$existingRaw }
    if ($existing -gt 0) {
        Write-Host "Cosmos data-plane role already assigned to API MI on $CosmosAccountName"
    } elseif ($WhatIf) {
        Write-Host "[WhatIf] az cosmosdb sql role assignment create --account-name $CosmosAccountName --principal-id $ApiSystemMiPrincipalId --role-definition-id $cosmosDataContributorRoleId --scope $cosmosAccountScope"
    } else {
        az cosmosdb sql role assignment create --account-name $CosmosAccountName --resource-group $ResourceGroup --scope $cosmosAccountScope --principal-id $ApiSystemMiPrincipalId --role-definition-id $cosmosDataContributorRoleId --only-show-errors | Out-Null
        Write-Host "Created Cosmos data-plane role: Built-in Data Contributor on $CosmosAccountName for API system MI"
    }
} else {
    Write-Host "Skipping Cosmos data-plane RBAC (CosmosAccountName or ApiSystemMiPrincipalId not provided)." -ForegroundColor Yellow
}

Ensure-WebAppVnetIntegration -WebAppName $ApiWebAppName -Vnet $VnetName -Subnet $ApiIntegrationSubnetName
Ensure-ApiPrivateEndpoint -WebAppName $ApiWebAppName -PrivateEndpointName $ApiPrivateEndpointName -Vnet $VnetName -Subnet $ApiPrivateEndpointSubnetName -PrivateDnsZoneName "privatelink.azurewebsites.net"

if ($WhatIf) {
    Write-Host "[WhatIf] Skipping App Service access restriction changes"
} else {
    az webapp config access-restriction set --resource-group $ResourceGroup --name $ApiWebAppName --default-action Deny --use-same-restrictions-for-scm-site true --only-show-errors | Out-Null
    az webapp config access-restriction set --resource-group $ResourceGroup --name $UiWebAppName --default-action Allow --use-same-restrictions-for-scm-site true --only-show-errors | Out-Null
    Write-Host "Configured API as private (deny public) and UI as public (allow)."
}

$apiPublishProfile = az webapp deployment list-publishing-profiles --resource-group $ResourceGroup --name $ApiWebAppName --xml
$uiPublishProfile = az webapp deployment list-publishing-profiles --resource-group $ResourceGroup --name $UiWebAppName --xml

Set-GitHubSecret -Name "AZURE_CLIENT_ID" -Value $oidcIdentity.clientId
Set-GitHubSecret -Name "AZURE_TENANT_ID" -Value $TenantId
Set-GitHubSecret -Name "AZURE_SUBSCRIPTION_ID" -Value $SubscriptionId
Set-GitHubSecret -Name "AZURE_WEBAPP_NAME" -Value $UiWebAppName
Set-GitHubSecret -Name "AZURE_WEBAPP_PUBLISH_PROFILE" -Value $uiPublishProfile
Set-GitHubSecret -Name "AZURE_API_WEBAPP_NAME" -Value $ApiWebAppName
Set-GitHubSecret -Name "AZURE_API_WEBAPP_PUBLISH_PROFILE" -Value $apiPublishProfile
Set-GitHubSecret -Name "FABRIC_API_ENDPOINT" -Value $ApiBaseUrl
Set-GitHubSecret -Name "AZURE_FOUNDRY_PROJECT_RESOURCE_ID" -Value $foundryProject.id
Set-GitHubSecret -Name "AZURE_FOUNDRY_PRIVATE_ENDPOINT_RESOURCE_ID" -Value $foundryPrivateEndpoint.id
Set-GitHubSecret -Name "AZURE_FOUNDRY_PRIVATE_DNS_ZONE_ID" -Value $foundryPrivateDnsZone.id
Set-GitHubSecret -Name "AZURE_FOUNDRY_UAMI_PRINCIPAL_ID" -Value $runtimeIdentity.principalId

# Discover the Microsoft Fabric data agent connection on the Foundry project so
# workflow 07 (provision_foundry_agents) can wire the fabric_dataagent_preview
# tool onto every agent without the operator having to look this up manually.
# Auto-discovery prefers an explicit override in azure.config.json, then a
# name match starting with "fabric_dataagent_preview_" on the project's
# connections list.
$fabricConnectionId = $null
if ($azCfg -and $azCfg.foundry.PSObject.Properties.Name -contains 'fabricDataAgentConnectionId') {
    $fabricConnectionId = [string]$azCfg.foundry.fabricDataAgentConnectionId
}
if ([string]::IsNullOrWhiteSpace($fabricConnectionId)) {
    try {
        $connectionsUri = "https://management.azure.com$($foundryProject.id)/connections?api-version=2025-04-01-preview"
        $connectionsJson = az rest --method get --uri $connectionsUri --only-show-errors 2>$null
        if ($connectionsJson) {
            $connections = ($connectionsJson | ConvertFrom-Json).value
            $fabricConn = $connections | Where-Object { $_.name -like 'fabric_dataagent_preview*' } | Select-Object -First 1
            if ($fabricConn) { $fabricConnectionId = $fabricConn.id }
        }
    } catch {
        Write-Host "WARN: Could not auto-discover Fabric data agent connection on project ($_)." -ForegroundColor Yellow
    }
}
if (-not [string]::IsNullOrWhiteSpace($fabricConnectionId)) {
    Set-GitHubVariable -Name "FABRIC_DATAAGENT_CONNECTION_ID" -Value $fabricConnectionId
    Set-GitHubVariable -Name "FOUNDRY_PROJECT_ENDPOINT" -Value ("https://$FoundryAccountName.services.ai.azure.com/api/projects/$FoundryProjectName")
} else {
    Write-Host "WARN: FABRIC_DATAAGENT_CONNECTION_ID not set. Create a Microsoft Fabric data agent connection on the Foundry project (Portal -> AI Foundry -> Project -> Connections -> Add -> Microsoft Fabric data agent) and re-run, OR set azCfg.foundry.fabricDataAgentConnectionId in deployments/config/azure.config.json. Workflow 07 will refuse to provision agents without it." -ForegroundColor Yellow
}
Write-Host "Repository: $repoSlug"
Write-Host "UI URL: $UiPublicUrl"
Write-Host "API URL: $ApiBaseUrl"
Write-Host "Swagger URL: $ApiBaseUrl/docs"
