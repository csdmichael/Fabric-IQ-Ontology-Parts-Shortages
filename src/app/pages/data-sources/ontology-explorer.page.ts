import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  ViewChild,
  inject
} from '@angular/core';
import {
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCardSubtitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonRow,
  IonSpinner
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import { documentTextOutline, downloadOutline, gridOutline, documentOutline } from 'ionicons/icons';
import { registerExportChipIcons } from '../_shared/export-chip-icons';

import { exportFromTrigger } from '../_shared/asset-export.util';
import {
  ONTOLOGY_CATALOG,
  OntologyEntityMeta,
  OntologyRelationshipMeta
} from './ontology-catalog.generated';
import { OntologyDocumentService } from './ontology-document.service';

@Component({
  selector: 'app-ontology-explorer-page',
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
    IonChip,
    IonButton,
    IonIcon,
    IonSpinner
  ],
  templateUrl: './ontology-explorer.page.html',
  styleUrl: './ontology-explorer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyExplorerPage {
  protected exportFromTrigger = exportFromTrigger;

  private readonly documentService = inject(OntologyDocumentService);
  private readonly cdr = inject(ChangeDetectorRef);

  @ViewChild('erdSvg', { static: false }) erdSvgRef?: ElementRef<SVGSVGElement>;

  protected readonly ontologyName = ONTOLOGY_CATALOG.ontologyName;
  protected readonly ontologyDescription = ONTOLOGY_CATALOG.description;
  protected readonly namespace = ONTOLOGY_CATALOG.namespace;
  protected readonly lakehouse = ONTOLOGY_CATALOG.lakehouse;

  protected readonly entities: ReadonlyArray<OntologyEntityMeta> = ONTOLOGY_CATALOG.entities;
  protected readonly relationships: ReadonlyArray<OntologyRelationshipMeta> = ONTOLOGY_CATALOG.relationships;

  protected readonly diagramWidth = ONTOLOGY_CATALOG.diagramWidth;
  protected readonly diagramHeight = ONTOLOGY_CATALOG.diagramHeight;
  protected readonly entityPositions = ONTOLOGY_CATALOG.entityPositions;
  protected readonly entityBoxWidth = ONTOLOGY_CATALOG.entityBoxWidth;
  protected readonly entityBoxHeight = ONTOLOGY_CATALOG.entityBoxHeight;

  protected isGeneratingDoc = false;
  protected docError: string | null = null;

  protected isGeneratingV2Doc = false;
  protected v2DocError: string | null = null;

  constructor() {
    addIcons({documentTextOutline,downloadOutline,gridOutline,documentOutline});
    registerExportChipIcons();
  }

  protected getEntityColor(name: string): string {
    return this.entities.find((e) => e.name === name)?.color ?? '#0078d4';
  }

  protected getTypeColor(valueType: string): string {
    switch (valueType) {
      case 'String': return '#0078d4';
      case 'DateTime': return '#8764b8';
      case 'BigInt': return '#107c10';
      case 'Double': return '#d83b01';
      case 'Boolean': return '#ca5010';
      default: return '#605e5c';
    }
  }

  protected async downloadDocumentation(): Promise<void> {
    if (this.isGeneratingDoc) {
      return;
    }
    this.isGeneratingDoc = true;
    this.docError = null;
    this.cdr.markForCheck();
    try {
      await this.documentService.generateAndDownload(this.erdSvgRef?.nativeElement ?? null);
    } catch (err: unknown) {
      this.docError = err instanceof Error ? err.message : 'Failed to generate document.';
    } finally {
      this.isGeneratingDoc = false;
      this.cdr.markForCheck();
    }
  }

  protected async downloadDocumentationV2(): Promise<void> {
    if (this.isGeneratingV2Doc) {
      return;
    }
    this.isGeneratingV2Doc = true;
    this.v2DocError = null;
    this.cdr.markForCheck();
    try {
      await this.documentService.generateAndDownloadV2(this.erdSvgRef?.nativeElement ?? null);
    } catch (err: unknown) {
      this.v2DocError = err instanceof Error ? err.message : 'Failed to generate v2 document.';
    } finally {
      this.isGeneratingV2Doc = false;
      this.cdr.markForCheck();
    }
  }
}
