param(
    [string]$ResourceGroup = "ai-myaacoub",
    [string]$SubscriptionId = "86b37969-9445-49cf-b03f-d8866235171c",
    [string]$TenantId = "",
    [string]$UiWebAppName = "fabriciq-shortages-ui-b3",
    [string]$ApiWebAppName = "fabriciq-shortages-api-b3",
    [string]$UiPublicUrl = "https://fabriciq-shortages-ui-b3.azurewebsites.net",
    [string]$ApiBaseUrl = "https://fabriciq-shortages-api-b3.azurewebsites.net",
    [string]$VnetName = "vnet-fdryvnetgw-eastus",
    [string]$ApiIntegrationSubnetName = "appsvc-integration",
    [string]$ApiPrivateEndpointSubnetName = "private-endpoints",
    [string]$ApiPrivateEndpointName = "pe-foundry-privatevnet-api",
    [string]$FoundryAccountName = "002-ai-poc-private",
    [string]$FoundryProjectName = "proj-default",
    [string]$FoundryPrivateEndpointName = "pe-fdryvnetgwfdry-eastus",
    [string]$FoundryPrivateDnsZoneName = "privatelink.services.ai.azure.com",
    [string]$GithubOidcIdentityName = "gha-foundry-privatevnet-oidc",
    [string]$RuntimeUserAssignedIdentityName = "msi-fdryvnetgwapi-eastus",
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"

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

$resourceGroupScope = "/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup"
Ensure-RoleAssignment -AssigneeObjectId $oidcIdentity.principalId -Role "Contributor" -Scope $resourceGroupScope
Ensure-RoleAssignment -AssigneeObjectId $oidcIdentity.principalId -Role "User Access Administrator" -Scope $resourceGroupScope
Ensure-RoleAssignment -AssigneeObjectId $runtimeIdentity.principalId -Role "Cognitive Services OpenAI User" -Scope $foundryProject.id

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

Write-Host "Bootstrap complete."
Write-Host "Repository: $repoSlug"
Write-Host "UI URL: $UiPublicUrl"
Write-Host "API URL: $ApiBaseUrl"
Write-Host "Swagger URL: $ApiBaseUrl/docs"
