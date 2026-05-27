import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { AppConfigService } from './app-config.service';
import { AgentTool } from './chat-bus.service';

export interface AgentChatRequest {
  readonly prompt: string;
  readonly tool: AgentTool;
  readonly sessionId?: string;
}

export interface AgentChatCitation {
  readonly tool: string;
  readonly table: string;
  readonly tables?: ReadonlyArray<string>;
  readonly sql?: string;
  readonly rowCount?: number | null;
  readonly columns?: ReadonlyArray<string>;
  readonly sampleRow?: Readonly<Record<string, unknown>> | null;
  readonly preview?: string;
  /** Fabric AI skill / data agent deep link the Foundry Fabric Data Agent
   *  tool returned in documents[0].url. Use to open the executed thread
   *  (including the underlying T-SQL) in app.fabric.microsoft.com. */
  readonly traceUrl?: string;
  /** Short human label for the trace (documents[0].title). */
  readonly traceTitle?: string;
}

export interface AgentChatResponse {
  readonly response: string;
  readonly sessionId: string;
  readonly traceId: string;
  readonly timestamp: string;
  readonly tool?: AgentTool;
  /** "api" when Foundry returned content, "fallback" when the service degraded. */
  readonly source: 'api' | 'fallback';
  /** Cosmos document id of the persisted chat turn (echoed back by /agents/chat). */
  readonly chatId?: string;
  /** API-side accuracy heuristic, 0.0-1.0 (rounded to two decimals). */
  readonly accuracyScore?: number;
  /** Plain-English explanation of the accuracy components used. */
  readonly accuracyRationale?: string;
  /** Per-component boolean breakdown (hasContent, citesTables, ...). */
  readonly accuracyBreakdown?: Readonly<Record<string, boolean>>;
  /** Per-tool-call citations harvested from the Fabric Data Agent: table, sql, rowCount, columns, sample row. */
  readonly citations?: ReadonlyArray<AgentChatCitation>;
  /** Number of times the API invoked the Foundry agent for this prompt.
   *  >1 means the first attempt looked like a no-data refusal and the
   *  service retried because Fabric Data Agent query planning is stochastic. */
  readonly attempts?: number;
  /** True when the API retried the agent at least once. */
  readonly retried?: boolean;
}

export type AgentFeedbackRating = 'up' | 'down';

export interface AgentFeedbackRequest {
  readonly rating: AgentFeedbackRating;
  readonly prompt: string;
  readonly response: string;
  readonly tool: AgentTool;
  readonly sessionId?: string;
  readonly traceId?: string;
  /** Cosmos chatId returned by /agents/chat. Links feedback to the persisted turn. */
  readonly chatId?: string;
  readonly comments?: string;
  readonly surface?: string;
}

interface BackendChatResponse {
  readonly response?: string;
  readonly sessionId?: string;
  readonly traceId?: string;
  readonly timestamp?: string;
  readonly tool?: string;
  readonly chatId?: string;
  readonly accuracyScore?: number;
  readonly accuracyRationale?: string;
  readonly accuracyBreakdown?: Record<string, boolean>;
  readonly citations?: AgentChatCitation[] | null;
  readonly attempts?: number | null;
  readonly retried?: boolean | null;
}

/**
 * Wraps the FastAPI /agents/chat + /agents/feedback endpoints. The auth
 * interceptor attaches the Bearer token because both endpoints start with "/".
 */
@Injectable({ providedIn: 'root' })
export class AgentChatService {
  private readonly http = inject(HttpClient);
  private readonly configService = inject(AppConfigService);

  async sendPrompt(request: AgentChatRequest): Promise<AgentChatResponse> {
    const config = this.configService.runtimeConfig;
    const timestamp = new Date().toISOString();

    if (!config.integrations.useApi) {
      return {
        response: 'API mode is disabled. Enable integrations.useApi in app-config.json to call the Foundry agent.',
        sessionId: request.sessionId ?? '',
        traceId: '',
        timestamp,
        tool: request.tool,
        source: 'fallback'
      };
    }

    const endpoint = config.integrations.endpoints.chatAssistant;
    try {
      const result = await firstValueFrom(
        this.http.post<BackendChatResponse>(endpoint, {
          prompt: request.prompt,
          sessionId: request.sessionId,
          provider: 'foundry',
          modelDeployment: config.aiAgent.modelDeployment,
          projectEndpoint: config.aiAgent.foundryProjectEndpoint,
          authMode: config.aiAgent.authMode,
          tool: request.tool
        })
      );

      return {
        response: result?.response ?? 'No response returned by the assistant endpoint.',
        sessionId: result?.sessionId ?? request.sessionId ?? '',
        traceId: result?.traceId ?? '',
        timestamp: result?.timestamp ?? timestamp,
        tool: (result?.tool as AgentTool | undefined) ?? request.tool,
        source: 'api',
        chatId: result?.chatId,
        accuracyScore: typeof result?.accuracyScore === 'number' ? result.accuracyScore : undefined,
        accuracyRationale: result?.accuracyRationale,
        accuracyBreakdown: result?.accuracyBreakdown,
        citations: Array.isArray(result?.citations) ? result!.citations! : undefined,
        attempts: typeof result?.attempts === 'number' ? result.attempts : undefined,
        retried: result?.retried === true ? true : undefined
      };
    } catch {
      return {
        response:
          'The Foundry agent endpoint is unavailable. Verify the API health, managed identity role assignment, ' +
          'and Foundry project private endpoint connectivity.',
        sessionId: request.sessionId ?? '',
        traceId: '',
        timestamp,
        tool: request.tool,
        source: 'fallback'
      };
    }
  }

  async submitFeedback(payload: AgentFeedbackRequest): Promise<boolean> {
    const config = this.configService.runtimeConfig;
    if (!config.integrations.useApi) {
      return false;
    }
    const endpoint =
      config.integrations.endpoints.agentFeedback ??
      `${(config.integrations.endpoints.chatAssistant ?? '/api/agents/chat').replace(/\/chat$/, '')}/feedback`;
    try {
      await firstValueFrom(this.http.post(endpoint, payload));
      return true;
    } catch {
      return false;
    }
  }
}
