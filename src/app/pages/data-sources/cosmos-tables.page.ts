import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonContent,
  IonGrid,
  IonCol,
  IonRow,
  IonInput,
  IonText
} from '@ionic/angular/standalone';
import {
  CosmosTableContainer,
  CosmosTableRowsResponse,
  CosmosTableSummary,
  IntegrationDataService
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

interface CosmosContainerGroup {
  readonly container: CosmosTableContainer;
  readonly label: string;
  readonly description: string;
  readonly tables: ReadonlyArray<CosmosTableSummary>;
}

const CONTAINER_LABELS: Record<CosmosTableContainer, { label: string; description: string }> = {
  users: {
    label: 'Users',
    description: 'Directory of authenticated users and their assigned roles (partition key: /email).'
  },
  audit: {
    label: 'Audit Log',
    description: 'Sign-in and role-change events for compliance reporting (partition key: /email).'
  },
  agentchat: {
    label: 'Agent Chat',
    description: 'Every prompt + response from the three agents, with the user who ran it, an API-computed accuracy score (0-1), and thumbs up/down feedback (partition key: /tool).'
  },
  mlconfig: {
    label: 'ML Config',
    description: 'Customer-editable model selection, feature engineering, action paths, and training params (partition key: /table).'
  },
  mloutput: {
    label: 'ML Output',
    description: 'Model registry, training metrics, feature importance, predictions, and recommendations (partition key: /table).'
  }
};

const CONTAINER_ORDER: ReadonlyArray<CosmosTableContainer> = [
  'mloutput',
  'mlconfig',
  'agentchat',
  'users',
  'audit'
];

@Component({
  selector: 'app-cosmos-tables-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardSubtitle,
    IonCardContent,
    IonButton,
    IonChip,
    IonInput,
    IonText,
    LoadingPanelComponent
  ],
  templateUrl: './cosmos-tables.page.html',
  styleUrl: './cosmos-tables.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class CosmosTablesPage implements OnInit {
  private readonly integrationService = inject(IntegrationDataService);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected tables: ReadonlyArray<CosmosTableSummary> = [];
  protected selectedTable: CosmosTableSummary | null = null;
  protected tableRows: CosmosTableRowsResponse | null = null;
  protected pageSize = 25;
  protected isBusy = false;
  protected jumpInput: string | number | null = '';

  async ngOnInit(): Promise<void> {
    await this.loadTables();
  }

  protected get groups(): ReadonlyArray<CosmosContainerGroup> {
    const buckets = new Map<CosmosTableContainer, CosmosTableSummary[]>();
    for (const t of this.tables) {
      const existing = buckets.get(t.container);
      if (existing) {
        existing.push(t);
      } else {
        buckets.set(t.container, [t]);
      }
    }
    const result: CosmosContainerGroup[] = [];
    for (const container of CONTAINER_ORDER) {
      const rows = buckets.get(container);
      if (!rows || rows.length === 0) {
        continue;
      }
      const meta = CONTAINER_LABELS[container];
      result.push({
        container,
        label: meta.label,
        description: meta.description,
        tables: [...rows].sort((a, b) => a.tableName.localeCompare(b.tableName))
      });
    }
    return result;
  }

  protected async loadTables(): Promise<void> {
    this.isBusy = true;
    try {
      this.tables = await this.integrationService.getCosmosTables();
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async openTable(table: CosmosTableSummary): Promise<void> {
    this.selectedTable = table;
    await this.loadRows(1);
  }

  protected async loadRows(page: number): Promise<void> {
    if (!this.selectedTable) {
      return;
    }
    this.isBusy = true;
    try {
      this.tableRows = await this.integrationService.getCosmosTableRows(
        this.selectedTable.tableName,
        page,
        this.pageSize
      );
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async previousPage(): Promise<void> {
    if (!this.tableRows || this.tableRows.page <= 1) {
      return;
    }
    await this.loadRows(this.tableRows.page - 1);
  }

  protected async nextPage(): Promise<void> {
    if (!this.tableRows || this.tableRows.page >= this.tableRows.totalPages) {
      return;
    }
    await this.loadRows(this.tableRows.page + 1);
  }

  protected async goToPage(page: number | string): Promise<void> {
    if (!this.tableRows) {
      return;
    }
    const target = typeof page === 'string' ? Number.parseInt(page, 10) : page;
    if (!Number.isFinite(target)) {
      return;
    }
    const safe = Math.min(Math.max(1, Math.trunc(target)), this.tableRows.totalPages);
    if (safe === this.tableRows.page) {
      return;
    }
    await this.loadRows(safe);
  }

  protected async jumpToPage(): Promise<void> {
    const raw = String(this.jumpInput ?? '').trim();
    if (!raw) {
      return;
    }
    const parsed = Number.parseInt(raw, 10);
    if (!Number.isFinite(parsed) || parsed < 1) {
      return;
    }
    await this.goToPage(parsed);
    this.jumpInput = '';
    this.changeDetectorRef.markForCheck();
  }

  /**
   * Build a compact pagination ribbon for the rows pager. Mirrors the
   * OneLake tables page so the two browsers feel identical.
   */
  protected get pageNumbers(): ReadonlyArray<number | '…'> {
    const rows = this.tableRows;
    if (!rows || rows.totalPages <= 1) {
      return [];
    }
    const total = rows.totalPages;
    const current = rows.page;
    const window = 1;

    if (total <= 7) {
      return Array.from({ length: total }, (_, i) => i + 1);
    }

    const pages: Array<number | '…'> = [];
    const add = (value: number | '…'): void => {
      if (pages.length === 0 || pages[pages.length - 1] !== value) {
        pages.push(value);
      }
    };

    const start = Math.max(2, current - window);
    const end = Math.min(total - 1, current + window);

    add(1);
    if (start > 2) {
      add('…');
    }
    for (let p = start; p <= end; p++) {
      add(p);
    }
    if (end < total - 1) {
      add('…');
    }
    add(total);
    return pages;
  }

  protected goBackToCards(): void {
    this.selectedTable = null;
    this.tableRows = null;
    this.changeDetectorRef.markForCheck();
  }

  protected getDownloadUrl(): string {
    if (!this.selectedTable) {
      return '#';
    }
    return this.integrationService.getCosmosTableDownloadUrl(this.selectedTable.tableName);
  }

  protected containerBadgeClass(container: CosmosTableContainer): string {
    return `cosmos-badge cosmos-badge-${container}`;
  }
}
