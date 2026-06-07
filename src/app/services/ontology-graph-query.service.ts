import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { AppConfigService } from './app-config.service';

export interface OntologyGraphQueryRequest {
  readonly question: string;
}

export interface OntologyGraphQueryResponse {
  readonly question: string;
  readonly answer: string;
  readonly supportCount: number;
  readonly supportingTriples: ReadonlyArray<{
    readonly tripleId: string;
    readonly subject: string;
    readonly predicate: string;
    readonly object: string;
    readonly objectType: string;
    readonly ontologyName: string;
  }>;
}

export interface OntologyDataQueryResponse {
  readonly question: string;
  readonly answer: string;
  readonly topic: string;
  readonly rowCount: number;
  readonly rows: ReadonlyArray<Record<string, unknown>>;
}

@Injectable({ providedIn: 'root' })
export class OntologyGraphQueryService {
  private readonly http = inject(HttpClient);
  private readonly configService = inject(AppConfigService);

  async ask(question: string): Promise<OntologyGraphQueryResponse> {
    const apiBaseUrl = (this.configService.runtimeConfig.auth?.apiBaseUrl ?? '').replace(/\/$/, '');
    const endpoint = `${apiBaseUrl}/ontology/graph-query`;

    return firstValueFrom(
      this.http.post<OntologyGraphQueryResponse>(endpoint, {
        question
      } as OntologyGraphQueryRequest)
    );
  }

  async askData(question: string): Promise<OntologyDataQueryResponse> {
    const apiBaseUrl = (this.configService.runtimeConfig.auth?.apiBaseUrl ?? '').replace(/\/$/, '');
    const endpoint = `${apiBaseUrl}/ontology/data-query`;

    return firstValueFrom(
      this.http.post<OntologyDataQueryResponse>(endpoint, {
        question
      } as OntologyGraphQueryRequest)
    );
  }
}
