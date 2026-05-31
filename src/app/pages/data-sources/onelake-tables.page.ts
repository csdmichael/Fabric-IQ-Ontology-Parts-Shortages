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

  // Category filter chip selection. ``'all'`` shows every category;
  // ``'input' | 'output' | 'config'`` narrows the grid to a single chip.
  // Audit / users are not part of the lakehouse listing (they live in
  // Cosmos DB and surface via /admin/cosmos-tables) so 'system' is omitted.
  protected readonly categoryOptions: ReadonlyArray<'all' | 'input' | 'output' | 'config'> = [
    'all', 'input', 'output', 'config'
  ];
  protected selectedCategory: 'all' | 'input' | 'output' | 'config' = 'all';

  // Server-side keyword search across all tables. ``keywordQuery`` mirrors
  // the input; ``isSearching`` and ``searchResults`` reflect the in-flight
  // and completed states of the search.
  protected keywordQuery = '';
  protected isSearching = false;
  protected searchResults: OneLakeTableSearchResponse | null = null;
  protected searchError: string | null = null;

  // Date-window filter bound to two ``<ion-input type="date">`` controls in
  // the Table Actions card. Values are ISO ``YYYY-MM-DD`` strings (native
  // date-input format); ``loadRows`` converts them to ``YYYYMMDD`` for the
  // API and only includes them when ``detectedDateColumn`` resolves to a
  // real column on the active table. The defaults are the last 30 days so
  // the very first paint of a 30M-row shortages table doesn't accidentally
  // request a full-history scan and time out at the gateway.
  protected dateFrom = '';
  protected dateTo = '';

  /** Known date-coded column names sorted by preference. The first one
   *  that exists on the selected table wins; if none match the date
   *  filter is silently disabled for that table. */
  private static readonly KNOWN_DATE_COLUMNS: ReadonlyArray<string> = [
    'shortdate', 'zneed_dt', 'eindt', 'changed_on', 'po_final_create_date',
    'po_line_creation_date', 'nci_create_date', 'created_at', 'updated_at'
  ];

  async ngOnInit(): Promise<void> {
    await this.loadTables();
  }

  protected get inputCount(): number {
    return this.tables.length;
  }

  protected get categoryCounts(): Readonly<Record<'all' | 'input' | 'output' | 'config' | 'system', number>> {
    const counts = { all: this.tables.length, input: 0, output: 0, config: 0, system: 0 };
    for (const t of this.tables) {
      const cat = (t.tableCategory ?? 'input').toLowerCase();
      if (cat === 'output') counts.output++;
      else if (cat === 'config') counts.config++;
      else if (cat === 'system') counts.system++;
      else counts.input++;
    }
    return counts;
  }

  protected selectCategory(cat: 'all' | 'input' | 'output' | 'config'): void {
    this.selectedCategory = cat;
    this.changeDetectorRef.markForCheck();
  }

  protected categoryBadgeClass(category: string | undefined): string {
    const cat = (category ?? 'input').toLowerCase();
    if (cat === 'output') return 'cat-badge output-badge';
    if (cat === 'config') return 'cat-badge config-badge';
    if (cat === 'system') return 'cat-badge system-badge';
    return 'cat-badge input-badge';
  }

  protected categoryLabel(category: string | undefined): string {
    const cat = (category ?? 'input').toLowerCase();
    if (cat === 'output') return 'Output';
    if (cat === 'config') return 'Config';
    if (cat === 'system') return 'System';
    return 'Input';
  }

  protected get filteredTables(): ReadonlyArray<OneLakeTableSummary> {
    const needle = this.tableNameFilter.trim().toLowerCase();
    const cat = this.selectedCategory;
    return this.tables.filter((t) => {
      const rowCat = (t.tableCategory ?? 'input').toLowerCase();
      if (cat !== 'all' && rowCat !== cat) {
        return false;
      }
      if (!needle) {
        return true;
      }
      return (
        t.tableName.toLowerCase().includes(needle) ||
        (t.fileName ?? '').toLowerCase().includes(needle) ||
        (t.description ?? '').toLowerCase().includes(needle) ||
        (t.sourceDomain ?? '').toLowerCase().includes(needle)
      );
    });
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
    // Seed the date window only when the table actually has a date-coded
    // column we recognize. Otherwise leave the inputs blank so the chip
    // doesn't lie about a filter the backend will ignore.
    if (this.detectedDateColumn) {
      const today = new Date();
      const thirtyDaysAgo = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);
      this.dateFrom = OneLakeTablesPage.toIsoDate(thirtyDaysAgo);
      this.dateTo = OneLakeTablesPage.toIsoDate(today);
    } else {
      this.dateFrom = '';
      this.dateTo = '';
    }
    await this.loadRows(1);
  }

  protected async loadRows(page: number): Promise<void> {
    if (!this.selectedTable) {
      return;
    }

    this.isBusy = true;
    try {
      const dateColumn = this.detectedDateColumn;
      const dateRange = dateColumn
        ? {
            dateColumn,
            dateFrom: OneLakeTablesPage.toYyyymmdd(this.dateFrom),
            dateTo: OneLakeTablesPage.toYyyymmdd(this.dateTo)
          }
        : undefined;
      this.tableRows = await this.integrationService.getOneLakeTableRows(
        this.selectedTable.tableName,
        page,
        this.pageSize,
        '',
        {},
        dateRange
      );
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  /** First column on the selected table that matches one of the known
   *  date-coded names, or ``''`` when none match. Determined client-side
   *  from the table's column list so we never round-trip just to find out
   *  whether the filter applies. */
  protected get detectedDateColumn(): string {
    const columns = this.selectedTable?.columns ?? [];
    if (!columns.length) {
      return '';
    }
    const lookup = new Map<string, string>();
    for (const col of columns) {
      lookup.set(col.toLowerCase(), col);
    }
    for (const candidate of OneLakeTablesPage.KNOWN_DATE_COLUMNS) {
      const match = lookup.get(candidate);
      if (match) {
        return match;
      }
    }
    return '';
  }

  /** ``true`` when the page should render the date-window controls. */
  protected get hasDateFilter(): boolean {
    return !!this.detectedDateColumn;
  }

  /** Reload page 1 with the current ``dateFrom``/``dateTo`` values. */
  protected async applyDateRange(): Promise<void> {
    await this.loadRows(1);
  }

  /** Clear the date window and reload page 1 without any date predicate. */
  protected async clearDateRange(): Promise<void> {
    this.dateFrom = '';
    this.dateTo = '';
    await this.loadRows(1);
  }

  private static toIsoDate(d: Date): string {
    const y = d.getUTCFullYear();
    const m = String(d.getUTCMonth() + 1).padStart(2, '0');
    const day = String(d.getUTCDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  private static toYyyymmdd(iso: string): string | null {
    const trimmed = (iso || '').trim();
    if (!trimmed) {
      return null;
    }
    // Native ``<input type="date">`` always emits ``YYYY-MM-DD``.
    if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
      return trimmed.replace(/-/g, '');
    }
    if (/^\d{8}$/.test(trimmed)) {
      return trimmed;
    }
    return null;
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
