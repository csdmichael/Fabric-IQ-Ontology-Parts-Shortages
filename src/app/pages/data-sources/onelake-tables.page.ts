import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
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
  IonItem,
  IonLabel,
  IonText,
  ToastController
} from '@ionic/angular/standalone';
import {
  IntegrationDataService,
  OneLakeTableCategory,
  OneLakeTableRowsResponse,
  OneLakeTableSummary
} from '../../services/integration-data.service';

@Component({
  selector: 'app-onelake-tables-page',
  standalone: true,
  imports: [
    CommonModule,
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
    IonItem,
    IonLabel,
    IonText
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
  protected categoryFilter: OneLakeTableCategory | 'all' = 'all';

  async ngOnInit(): Promise<void> {
    await this.loadTables();
  }

  protected get filteredTables(): ReadonlyArray<OneLakeTableSummary> {
    if (this.categoryFilter === 'all') {
      return this.tables;
    }
    return this.tables.filter((t) => t.tableCategory === this.categoryFilter);
  }

  protected get inputCount(): number {
    return this.tables.filter((t) => t.tableCategory === 'input').length;
  }

  protected get outputCount(): number {
    return this.tables.filter((t) => t.tableCategory === 'output').length;
  }

  protected setCategoryFilter(filter: OneLakeTableCategory | 'all'): void {
    this.categoryFilter = filter;
    this.changeDetectorRef.markForCheck();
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
