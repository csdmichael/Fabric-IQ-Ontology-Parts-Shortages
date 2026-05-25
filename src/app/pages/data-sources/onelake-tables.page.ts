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
  IonItem,
  IonLabel,
  IonText,
  ToastController
} from '@ionic/angular/standalone';
import {
  IntegrationDataService,
  OneLakeTableRowsResponse,
  OneLakeTableSearchResponse,
  OneLakeTableSummary
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';

@Component({
  selector: 'app-onelake-tables-page',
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
    IonItem,
    IonLabel,
    IonText,
    LoadingPanelComponent
  ],
  templateUrl: './onelake-tables.page.html',
  styleUrl: './onelake-tables.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OneLakeTablesPage implements OnInit {
  private readonly integrationService = inject(IntegrationDataService);
  private readonly toastController = inject(ToastController);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected tables: ReadonlyArray<OneLakeTableSummary> = [];
  protected selectedTable: OneLakeTableSummary | null = null;
  protected tableRows: OneLakeTableRowsResponse | null = null;
  protected pageSize = 25;
  protected selectedUploadMode: 'replace' | 'append' = 'append';
  protected isBusy = false;
  protected jumpInput: string | number | null = '';

  // Live, client-side filter on the cards grid by table name.
  protected tableNameFilter = '';

  // Server-side keyword search across all tables. ``keywordQuery`` mirrors
  // the input; ``isSearching`` and ``searchResults`` reflect the in-flight
  // and completed states of the search.
  protected keywordQuery = '';
  protected isSearching = false;
  protected searchResults: OneLakeTableSearchResponse | null = null;
  protected searchError: string | null = null;

  async ngOnInit(): Promise<void> {
    await this.loadTables();
  }

  protected get inputCount(): number {
    return this.tables.length;
  }

  protected get filteredTables(): ReadonlyArray<OneLakeTableSummary> {
    const needle = this.tableNameFilter.trim().toLowerCase();
    if (!needle) {
      return this.tables;
    }
    return this.tables.filter((t) =>
      t.tableName.toLowerCase().includes(needle) ||
      (t.fileName ?? '').toLowerCase().includes(needle) ||
      (t.description ?? '').toLowerCase().includes(needle) ||
      (t.sourceDomain ?? '').toLowerCase().includes(needle)
    );
  }

  protected clearTableNameFilter(): void {
    this.tableNameFilter = '';
    this.changeDetectorRef.markForCheck();
  }

  protected async runKeywordSearch(): Promise<void> {
    const trimmed = this.keywordQuery.trim();
    this.searchError = null;
    if (trimmed.length < 2) {
      this.searchError = 'Enter at least 2 characters.';
      this.searchResults = null;
      this.changeDetectorRef.markForCheck();
      return;
    }
    this.isSearching = true;
    this.searchResults = null;
    try {
      const result = await this.integrationService.searchOneLakeTables(trimmed, 25);
      if (!result) {
        this.searchError = 'Search unavailable. Verify API connectivity.';
      } else {
        this.searchResults = result;
      }
    } finally {
      this.isSearching = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected clearKeywordSearch(): void {
    this.keywordQuery = '';
    this.searchResults = null;
    this.searchError = null;
    this.changeDetectorRef.markForCheck();
  }

  protected async openTableByName(physicalOrLogical: string): Promise<void> {
    const match = this.tables.find(
      (t) => t.tableName.toLowerCase() === physicalOrLogical.toLowerCase()
    );
    if (match) {
      await this.openTable(match);
    }
  }

  protected async loadTables(): Promise<void> {
    this.isBusy = true;
    try {
      this.tables = await this.integrationService.getOneLakeTables();
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async openTable(table: OneLakeTableSummary): Promise<void> {
    this.selectedTable = table;
    await this.loadRows(1);
  }

  protected async loadRows(page: number): Promise<void> {
    if (!this.selectedTable) {
      return;
    }

    this.isBusy = true;
    try {
      this.tableRows = await this.integrationService.getOneLakeTableRows(this.selectedTable.tableName, page, this.pageSize);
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
      await this.showToast('Enter a page number between 1 and the total page count.', 'danger');
      return;
    }
    await this.goToPage(parsed);
    this.jumpInput = '';
    this.changeDetectorRef.markForCheck();
  }

  /**
   * Build a compact pagination ribbon for the rows pager.
   *
   * Always includes page 1, the current ±1 window, the last page, and
   * inserts string `…` ellipsis markers when there are gaps. Returns an
   * empty list when there is no active table rows response.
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
    return this.integrationService.getOneLakeTableDownloadUrl(this.selectedTable.tableName);
  }

  protected async onFileSelected(event: Event): Promise<void> {
    if (!this.selectedTable) {
      return;
    }

    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) {
      return;
    }

    this.isBusy = true;
    let result = null;
    try {
      result = await this.integrationService.importOneLakeTableCsv(this.selectedTable.tableName, file, this.selectedUploadMode);
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }

    if (!result) {
      await this.showToast('Import failed. Verify API availability and CSV schema.', 'danger');
      return;
    }

    await this.showToast(
      `Import completed. Inserted ${result.rowsInserted}, ignored ${result.rowsIgnored}, total ${result.finalRowCount}.`,
      'success'
    );

    await this.loadTables();
    await this.loadRows(1);
    input.value = '';
    this.changeDetectorRef.markForCheck();
  }

  private async showToast(message: string, color: 'success' | 'danger'): Promise<void> {
    const toast = await this.toastController.create({
      message,
      color,
      duration: 3500,
      position: 'top'
    });
    await toast.present();
  }
}
