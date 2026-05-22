import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  inject
} from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonRow
} from '@ionic/angular/standalone';
import { Chart, registerables } from 'chart.js';
import {
  IntegrationDataService,
  ShortageByPlant
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-shortages-by-plant-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonCard,
    IonCardContent,
    IonCardHeader,
    IonCardTitle,
    IonCol,
    IonContent,
    IonGrid,
    IonIcon,
    IonRow,
    LoadingPanelComponent
  ],
  templateUrl: './shortages-by-plant.page.html',
  styleUrls: ['./shortages-by-plant.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesByPlantPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected plantRows: ReadonlyArray<ShortageByPlant> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  @ViewChild('plantCanvas') private plantCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('exposureCanvas') private exposureCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      this.plantRows = await this.integrationService.getShortagesByPlant();
    } catch (err) {
      this.loadError = `Failed to load shortages by plant: ${(err as Error).message}`;
    } finally {
      this.isLoading = false;
      this.changeDetectorRef.markForCheck();
      setTimeout(() => this.renderCharts(), 0);
    }
  }

  ngAfterViewInit(): void {
    this.renderCharts();
  }

  ngOnDestroy(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
  }

  protected get totalOpen(): number {
    return this.plantRows.reduce((acc, r) => acc + r.open, 0);
  }

  protected get totalAtRisk(): number {
    return this.plantRows.reduce((acc, r) => acc + r.atRisk, 0);
  }

  protected get totalResolved7d(): number {
    return this.plantRows.reduce((acc, r) => acc + r.resolved7d, 0);
  }

  protected get worstPlant(): string {
    if (this.plantRows.length === 0) {
      return '–';
    }
    return [...this.plantRows].sort((a, b) => (b.open + b.atRisk) - (a.open + a.atRisk))[0].plant;
  }

  protected trackByPlant(_index: number, value: ShortageByPlant): string {
    return value.plant;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderPlantBar();
    this.renderExposureDonut();
  }

  private renderPlantBar(): void {
    const canvas = this.plantCanvas?.nativeElement;
    if (!canvas || this.plantRows.length === 0) {
      return;
    }
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: this.plantRows.map((row) => row.plant),
        datasets: [
          {
            label: 'Open',
            data: this.plantRows.map((row) => row.open),
            backgroundColor: '#0e7879',
            stack: 'shortages'
          },
          {
            label: 'At-risk',
            data: this.plantRows.map((row) => row.atRisk),
            backgroundColor: '#b75d2a',
            stack: 'shortages'
          },
          {
            label: 'Resolved (7d)',
            data: this.plantRows.map((row) => row.resolved7d),
            backgroundColor: '#5e6e9b',
            stack: 'resolution'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: { legend: { position: 'bottom' } },
        scales: {
          x: { beginAtZero: true, title: { display: true, text: 'Parts' }, stacked: false },
          y: { stacked: false }
        }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderExposureDonut(): void {
    const canvas = this.exposureCanvas?.nativeElement;
    if (!canvas || this.plantRows.length === 0) {
      return;
    }
    const palette = ['#0e7879', '#b75d2a', '#5e6e9b', '#d6a824', '#7c3aed', '#10b981', '#6366f1'];
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: this.plantRows.map((row) => row.plant),
        datasets: [
          {
            data: this.plantRows.map((row) => row.open + row.atRisk),
            backgroundColor: this.plantRows.map((_, i) => palette[i % palette.length]),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '58%',
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }
}
