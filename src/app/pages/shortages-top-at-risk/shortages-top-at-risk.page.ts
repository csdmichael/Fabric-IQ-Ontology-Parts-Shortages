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
  IonBadge,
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
  TopAtRiskPart
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
Chart.register(...registerables);

@Component({
  selector: 'app-shortages-top-at-risk-page',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    IonBadge,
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
  templateUrl: './shortages-top-at-risk.page.html',
  styleUrls: ['./shortages-top-at-risk.page.scss', '../_shared/shortages-shared.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class ShortagesTopAtRiskPage implements OnInit, AfterViewInit, OnDestroy {
  protected exportFromTrigger = exportFromTrigger;

  private readonly integrationService: IntegrationDataService = inject(IntegrationDataService);
  private readonly changeDetectorRef: ChangeDetectorRef = inject(ChangeDetectorRef);
  private readonly _exportIcons = registerExportChipIcons();

  protected topAtRisk: ReadonlyArray<TopAtRiskPart> = [];
  protected loadError: string | null = null;
  protected isLoading = true;
  protected readonly lastRefresh: string = new Date().toLocaleString();
  protected descExpanded = false;
  @ViewChild('riskDistCanvas') private riskDistCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('impactCanvas') private impactCanvas?: ElementRef<HTMLCanvasElement>;

  private chartRegistry: Chart[] = [];

  async ngOnInit(): Promise<void> {
    try {
      this.topAtRisk = await this.integrationService.getTopAtRiskParts();
    } catch (err) {
      this.loadError = `Failed to load top at-risk parts: ${(err as Error).message}`;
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

  protected percent(value: number): string {
    return `${(value * 100).toFixed(1)}%`;
  }

  protected currency(value: number): string {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value);
  }

  protected riskTone(risk: number): 'danger' | 'warning' | 'medium' {
    if (risk >= 0.8) {
      return 'danger';
    }
    if (risk >= 0.6) {
      return 'warning';
    }
    return 'medium';
  }

  protected get criticalCount(): number {
    return this.topAtRisk.filter((p) => p.risk >= 0.8).length;
  }

  protected get watchCount(): number {
    return this.topAtRisk.filter((p) => p.risk >= 0.6 && p.risk < 0.8).length;
  }

  protected get totalImpactUsd(): number {
    return this.topAtRisk.reduce((acc, p) => acc + p.impactUsd, 0);
  }

  protected get distinctPlants(): number {
    return new Set(this.topAtRisk.map((p) => p.plant)).size;
  }

  protected trackByPart(_index: number, value: TopAtRiskPart): string {
    return value.partNumber;
  }

  private renderCharts(): void {
    for (const chart of this.chartRegistry) {
      chart.destroy();
    }
    this.chartRegistry = [];
    this.renderRiskDistribution();
    this.renderImpactBar();
  }

  private renderRiskDistribution(): void {
    const canvas = this.riskDistCanvas?.nativeElement;
    if (!canvas || this.topAtRisk.length === 0) {
      return;
    }
    const bands = [
      { label: 'Critical (>=80%)', count: this.topAtRisk.filter((p) => p.risk >= 0.8).length, color: '#b6322e' },
      { label: 'Watch (60-79%)', count: this.topAtRisk.filter((p) => p.risk >= 0.6 && p.risk < 0.8).length, color: '#d6a824' },
      { label: 'Monitor (<60%)', count: this.topAtRisk.filter((p) => p.risk < 0.6).length, color: '#179a8c' }
    ];
    const chart = new Chart(canvas, {
      type: 'doughnut',
      data: {
        labels: bands.map((b) => b.label),
        datasets: [
          {
            data: bands.map((b) => b.count),
            backgroundColor: bands.map((b) => b.color),
            borderColor: '#ffffff',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '60%',
        plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } }
      }
    });
    this.chartRegistry.push(chart);
  }

  private renderImpactBar(): void {
    const canvas = this.impactCanvas?.nativeElement;
    if (!canvas || this.topAtRisk.length === 0) {
      return;
    }
    const top = [...this.topAtRisk].sort((a, b) => b.impactUsd - a.impactUsd).slice(0, 10);
    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: top.map((p) => p.partNumber),
        datasets: [
          {
            label: 'Impact (USD)',
            data: top.map((p) => p.impactUsd),
            backgroundColor: top.map((p) => (p.risk >= 0.8 ? '#b6322e' : p.risk >= 0.6 ? '#d6a824' : '#179a8c')),
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const row = top[ctx.dataIndex];
                return ` ${row.partNumber}: ${this.currency(row.impactUsd)} · risk ${this.percent(row.risk)}`;
              }
            }
          }
        },
        scales: {
          x: { beginAtZero: true, ticks: { callback: (v) => `$${Number(v).toLocaleString()}` } }
        }
      }
    });
    this.chartRegistry.push(chart);
  }
}
