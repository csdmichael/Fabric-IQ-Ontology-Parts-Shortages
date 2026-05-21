import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component } from '@angular/core';
import {
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonCardSubtitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonRow
} from '@ionic/angular/standalone';

import {
  ONTOLOGY_CATALOG,
  OntologyEntityMeta,
  OntologyRelationshipMeta
} from './ontology-catalog.generated';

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
    IonChip
  ],
  templateUrl: './ontology-explorer.page.html',
  styleUrl: './ontology-explorer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyExplorerPage {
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
}
