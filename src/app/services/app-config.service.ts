import { Injectable } from '@angular/core';

export interface RuntimeConfig {
  readonly environment: string;
  readonly azure: {
    readonly subscriptionId: string;
    readonly resourceGroup: string;
    readonly location: string;
  };
  readonly network: {
    readonly privateVnetName: string;
    readonly privateDnsZone: string;
    readonly privateDnsZones?: ReadonlyArray<string>;
    readonly privateEndpointResourceIds: ReadonlyArray<string>;
    readonly uiPublicBaseUrl: string;
  };
  readonly fabric: {
    readonly workspaceId: string;
    readonly lakehouseName: string;
    readonly warehouseName: string;
    readonly semanticModelName: string;
    readonly ontologyModelPath: string;
  };
  readonly integrations: {
    readonly provider: string;
    readonly useApi: boolean;
    readonly endpoints: {
      readonly shortageSignals: string;
      readonly shortageFeedback: string;
      readonly dataAgentPrompts: string;
      readonly chatAssistant: string;
      readonly lakehouseQuery: string;
      readonly agentFeedback?: string;
    };
    readonly topics?: {
      readonly dataflowSteps?: string;
      readonly mlProblems?: string;
      readonly ingestionVolume?: string;
      readonly ingestionQuality?: string;
      readonly featureImportance?: string;
      readonly coefficientMatrix?: string;
      readonly selectedFeatures?: string;
      readonly trainingMetrics?: string;
      readonly mlPerformance?: string;
      readonly mlEfficiency?: string;
      readonly predictionsInsights?: string;
      readonly agentStages?: string;
      readonly feedbackLearning?: string;
      readonly powerBiAssets?: string;
      readonly recentFeedback?: string;
      readonly shortageKpi?: string;
      readonly shortageSeverity?: string;
      readonly shortagesByPlant?: string;
      readonly shortageTrend?: string;
      readonly topAtRiskParts?: string;
      readonly supplierHealth?: string;
      readonly actionMixQueue?: string;
      readonly pipelineHealth?: string;
    };
    readonly fallbackAssets?: {
      readonly shortageSignals?: string;
      readonly dataAgentPrompts?: string;
      readonly agentChatSuggestions?: string;
    };
  };
  readonly aiAgent: {
    readonly endpoint: string;
    readonly foundryProjectEndpoint: string;
    readonly fabricDataAgentDeepLink?: string;
    readonly modelDeployment: string;
    readonly confidenceTarget: number;
    readonly authMode: 'managed-identity' | 'api-key';
    readonly privateEndpointRequired: boolean;
    readonly publicNetworkAccessEnabled: boolean;
  };
  readonly powerBi?: {
    readonly filterTable?: string;
    readonly filterColumn?: string;
  };
  readonly auth?: AuthRuntimeConfig;
  readonly branding?: BrandingConfig;
}

export interface TechnicalOwnerConfig {
  readonly name: string;
  readonly title: string;
  readonly company: string;
  readonly footerText: string;
  readonly preparedByText: string;
  readonly linkedinUrl: string;
  readonly githubUrl: string;
  readonly supportEmail: string;
}

export interface BrandingConfig {
  readonly systemName: string;
  readonly customerName: string;
  readonly logoUrl: string;
  readonly primaryDomain: string;
  readonly technicalOwner: TechnicalOwnerConfig;
}

export interface AuthRuntimeConfig {
  readonly enabled: boolean;
  readonly tenantId: string;
  readonly authority: string;
  readonly uiClientId: string;
  readonly apiClientId: string;
  readonly apiAppIdUri: string;
  readonly scopes: ReadonlyArray<string>;
  readonly redirectUri: string;
  readonly postLogoutRedirectUri: string;
  readonly internalDomains: ReadonlyArray<string>;
  readonly apiBaseUrl: string;
  readonly otp?: {
    readonly codeLength?: number;
    readonly ttlSeconds?: number;
    readonly maxAttempts?: number;
  };
  readonly storageKey?: string;
  readonly userKey?: string;
}

@Injectable({
  providedIn: 'root'
})
export class AppConfigService {
  private config: RuntimeConfig | undefined;

  async load(): Promise<void> {
    const response: Response = await fetch('assets/config/app-config.json');
    if (!response.ok) {
      throw new Error(`Failed to load runtime configuration. Status: ${response.status}`);
    }
    this.config = (await response.json()) as RuntimeConfig;
  }

  get runtimeConfig(): RuntimeConfig {
    if (!this.config) {
      throw new Error('Runtime configuration was requested before initialization completed.');
    }
    return this.config;
  }

  /**
   * Branding metadata with safe defaults so old configs continue to work.
   * Customers can override any field via `branding.*` in app-config.json
   * (per profile). This keeps the codebase free of hardcoded owner names
   * and logos so the app can be re-skinned without code changes.
   */
  get branding(): BrandingConfig {
    const b = this.config?.branding;
    return {
      systemName: b?.systemName ?? 'Part Shortages Intelligence System',
      customerName: b?.customerName ?? '',
      logoUrl: b?.logoUrl ?? 'assets/images/microsoft-logo.png',
      primaryDomain:
        b?.primaryDomain ??
        this.config?.auth?.internalDomains?.[0] ??
        '',
      technicalOwner: {
        name: b?.technicalOwner?.name ?? '',
        title: b?.technicalOwner?.title ?? '',
        company: b?.technicalOwner?.company ?? '',
        footerText: b?.technicalOwner?.footerText ?? '',
        preparedByText: b?.technicalOwner?.preparedByText ?? '',
        linkedinUrl: b?.technicalOwner?.linkedinUrl ?? '',
        githubUrl: b?.technicalOwner?.githubUrl ?? '',
        supportEmail: b?.technicalOwner?.supportEmail ?? ''
      }
    };
  }
}
