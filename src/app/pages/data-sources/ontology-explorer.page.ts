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
  IonCol,
  IonContent,
  IonGrid,
  IonInput,
  IonItem,
  IonLabel,
  IonRow,
  IonText
} from '@ionic/angular/standalone';
import {
  IntegrationDataService,
  OntologyBrowseResponse,
  OntologySearchResponse,
  OntologyTripleRow
} from '../../services/integration-data.service';

@Component({
  selector: 'app-ontology-explorer-page',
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
    IonItem,
    IonLabel,
    IonInput,
    IonButton,
    IonChip,
    IonText
  ],
  templateUrl: './ontology-explorer.page.html',
  styleUrl: './ontology-explorer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyExplorerPage implements OnInit {
  private readonly integrationService = inject(IntegrationDataService);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected rows: ReadonlyArray<OntologyTripleRow> = [];
  protected page = 1;
  protected pageSize = 50;
  protected totalRows = 0;
  protected totalPages = 1;
  protected predicateFilter = '';
  protected subjectFilter = '';
  protected searchText = '';
  protected searchStats: OntologySearchResponse | null = null;
  protected isBusy = false;

  async ngOnInit(): Promise<void> {
    await this.loadBrowse();
  }

  protected async loadBrowse(page = 1): Promise<void> {
    this.isBusy = true;
    let payload: OntologyBrowseResponse | null = null;
    try {
      payload = await this.integrationService.browseOntologyTriples(
        page,
        this.pageSize,
        this.predicateFilter,
        this.subjectFilter
      );
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }

    if (!payload) {
      this.rows = [];
      this.page = 1;
      this.totalRows = 0;
      this.totalPages = 1;
      this.changeDetectorRef.markForCheck();
      return;
    }

    this.rows = payload.rows;
    this.page = payload.page;
    this.totalRows = payload.totalRows;
    this.totalPages = payload.totalPages;
    this.changeDetectorRef.markForCheck();
  }

  protected async runSearch(): Promise<void> {
    if (!this.searchText.trim()) {
      this.searchStats = null;
      await this.loadBrowse(1);
      return;
    }

    this.isBusy = true;
    try {
      this.searchStats = await this.integrationService.searchOntologyTriples(this.searchText, 200);
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }

    if (this.searchStats) {
      this.rows = this.searchStats.rows;
      this.totalRows = this.searchStats.totalMatches;
      this.totalPages = 1;
      this.page = 1;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async clearSearch(): Promise<void> {
    this.searchText = '';
    this.searchStats = null;
    await this.loadBrowse(1);
  }

  protected async applyFilters(): Promise<void> {
    this.searchStats = null;
    await this.loadBrowse(1);
  }

  protected async previousPage(): Promise<void> {
    if (this.page <= 1 || this.searchStats) {
      return;
    }
    await this.loadBrowse(this.page - 1);
  }

  protected async nextPage(): Promise<void> {
    if (this.page >= this.totalPages || this.searchStats) {
      return;
    }
    await this.loadBrowse(this.page + 1);
  }
}
