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
  IonRow,
  IonText
} from '@ionic/angular/standalone';

interface OntologyProperty {
  readonly name: string;
  readonly valueType: string;
  readonly description: string;
  readonly isId?: boolean;
}

interface OntologyEntity {
  readonly name: string;
  readonly label: string;
  readonly description: string;
  readonly sourceTable: string;
  readonly color: string;
  readonly properties: ReadonlyArray<OntologyProperty>;
}

interface OntologyRelationship {
  readonly name: string;
  readonly from: string;
  readonly to: string;
  readonly description: string;
}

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
    IonText
  ],
  templateUrl: './ontology-explorer.page.html',
  styleUrl: './ontology-explorer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class OntologyExplorerPage {
  protected readonly ontologyName = 'on_part_shortages';
  protected readonly ontologyDescription =
    'Fabric IQ business ontology for part shortages: entities, properties, and data bindings to the Direct Lake-backed lakehouse tables.';
  protected readonly namespace = 'usertypes (Custom)';
  protected readonly lakehouse = 'lh_part_shortages';

  protected readonly entities: ReadonlyArray<OntologyEntity> = [
    {
      name: 'ShortageEvent',
      label: 'Shortage Event',
      description:
        'A predicted or detected shortage instance for a (material, supplier, plant) on a specific date, with severity, probability, and a recommended clearing path.',
      sourceTable: 'zspm_shortages',
      color: '#0078d4',
      properties: [
        { name: 'shortage_id', valueType: 'String', description: 'Unique identifier for the shortage event.', isId: true },
        { name: 'event_date', valueType: 'DateTime', description: 'Date the shortage event was detected or predicted.' },
        { name: 'material_id', valueType: 'String', description: 'Foreign key to Material entity.' },
        { name: 'supplier_id', valueType: 'String', description: 'Foreign key to Supplier entity.' },
        { name: 'plant', valueType: 'String', description: 'Foreign key to Plant entity.' },
        { name: 'demand_qty', valueType: 'BigInt', description: 'Required demand quantity.' },
        { name: 'onhand_qty', valueType: 'BigInt', description: 'Current on-hand inventory quantity.' },
        { name: 'lead_time_days', valueType: 'BigInt', description: 'Supplier lead time in days.' },
        { name: 'quality_risk_score', valueType: 'BigInt', description: 'Quality risk score derived from NCE/NCI events.' },
        { name: 'logistics_risk_score', valueType: 'BigInt', description: 'Logistics risk score from TMS/PO data.' },
        { name: 'shortage_probability', valueType: 'Double', description: 'ML-predicted probability of a material shortage.' },
        { name: 'severity', valueType: 'String', description: 'Risk severity level: low, medium, high, or critical.' },
        { name: 'recommended_path', valueType: 'String', description: 'ML-recommended mitigation path.' },
        { name: 'is_shortage', valueType: 'Boolean', description: 'Flag indicating whether a shortage is confirmed.' }
      ]
    },
    {
      name: 'ShortageFeedback',
      label: 'Shortage Feedback',
      description:
        'SPM (Supplier Business Manager) approval/rejection decision for a shortage\'s recommended path, with outcome status and free-text comments.',
      sourceTable: 'zspm_shortages_feedback',
      color: '#5c2d91',
      properties: [
        { name: 'feedback_id', valueType: 'String', description: 'Unique identifier for the feedback record.', isId: true },
        { name: 'shortage_id', valueType: 'String', description: 'Foreign key to ShortageEvent.' },
        { name: 'approved_path', valueType: 'String', description: 'The path approved by the SPM.' },
        { name: 'approved_by', valueType: 'String', description: 'User ID of the approving SPM.' },
        { name: 'comments', valueType: 'String', description: 'Free-text rationale or correction notes.' },
        { name: 'approved_at', valueType: 'DateTime', description: 'Timestamp of the approval decision.' },
        { name: 'outcome_status', valueType: 'String', description: 'Outcome of the approved path after execution.' }
      ]
    },
    {
      name: 'Material',
      label: 'Material',
      description:
        'A SKU procured or manufactured for production. Linked to the master material list and used as the unit of demand and supply.',
      sourceTable: 'material',
      color: '#107c10',
      properties: [
        { name: 'material_id', valueType: 'String', description: 'Unique material/SKU identifier.', isId: true },
        { name: 'material_desc', valueType: 'String', description: 'Human-readable description of the material.' },
        { name: 'commodity', valueType: 'String', description: 'Commodity category for procurement grouping.' },
        { name: 'abc_class', valueType: 'String', description: 'ABC classification for inventory prioritization.' },
        { name: 'shelf_life_days', valueType: 'BigInt', description: 'Shelf life in days, relevant for expiry risk.' }
      ]
    },
    {
      name: 'Supplier',
      label: 'Supplier',
      description:
        'A vendor that supplies materials. Used to evaluate shortage risk attribution and remediation paths.',
      sourceTable: 'supplier',
      color: '#d83b01',
      properties: [
        { name: 'supplier_id', valueType: 'String', description: 'Unique supplier/vendor identifier.', isId: true },
        { name: 'supplier_name', valueType: 'String', description: 'Supplier display name.' },
        { name: 'risk_tier', valueType: 'String', description: 'Risk tier: low, medium, or high.' },
        { name: 'preferred_flag', valueType: 'Boolean', description: 'Indicates if this is a preferred supplier.' },
        { name: 'lead_time_days', valueType: 'BigInt', description: 'Standard lead time in days.' }
      ]
    },
    {
      name: 'Plant',
      label: 'Plant',
      description:
        'A manufacturing or distribution site where materials are planned, stocked, or consumed. Sourced from SAP T001W master.',
      sourceTable: 't001w',
      color: '#008272',
      properties: [
        { name: 'plant', valueType: 'String', description: 'Unique plant code.', isId: true },
        { name: 'plant_name', valueType: 'String', description: 'Plant display name.' },
        { name: 'region', valueType: 'String', description: 'Geographic region of the plant.' },
        { name: 'country', valueType: 'String', description: 'Country where the plant is located.' }
      ]
    },
    {
      name: 'OntologyTriple',
      label: 'Ontology Triple',
      description:
        'RDF-style subject/predicate/object triple materialized from the TTL ontology. Used by AI agents to reason over business semantics.',
      sourceTable: 'ontology_triples',
      color: '#ca5010',
      properties: [
        { name: 'triple_id', valueType: 'String', description: 'Unique triple identifier.', isId: true },
        { name: 'subject', valueType: 'String', description: 'RDF subject (entity reference).' },
        { name: 'predicate', valueType: 'String', description: 'RDF predicate (relationship type).' },
        { name: 'object', valueType: 'String', description: 'RDF object (value or entity reference).' },
        { name: 'object_type', valueType: 'String', description: 'Indicates iri or literal.' },
        { name: 'subject_prefix', valueType: 'String', description: 'Namespace prefix for subject.' },
        { name: 'predicate_prefix', valueType: 'String', description: 'Namespace prefix for predicate.' },
        { name: 'object_prefix', valueType: 'String', description: 'Namespace prefix for object.' },
        { name: 'ontology_name', valueType: 'String', description: 'Source ontology name.' },
        { name: 'loaded_at_utc', valueType: 'DateTime', description: 'Timestamp when the triple was loaded.' }
      ]
    }
  ];

  protected readonly relationships: ReadonlyArray<OntologyRelationship> = [
    { name: 'forMaterial', from: 'ShortageEvent', to: 'Material', description: 'A shortage event is raised for a specific material SKU.' },
    { name: 'atPlant', from: 'ShortageEvent', to: 'Plant', description: 'A shortage event occurs at a specific plant.' },
    { name: 'fromSupplier', from: 'ShortageEvent', to: 'Supplier', description: 'A shortage event is attributed to a specific supplier.' },
    { name: 'reviews', from: 'ShortageFeedback', to: 'ShortageEvent', description: 'A feedback record reviews and approves/rejects a shortage event\'s recommended path.' },
    { name: 'providedBy', from: 'Material', to: 'Supplier', description: 'A material is supplied by a supplier (derived from shortage events).' },
    { name: 'locatedAt', from: 'Material', to: 'Plant', description: 'A material is planned/stocked at a plant (derived from shortage events).' }
  ];

  protected readonly diagramWidth = 900;
  protected readonly diagramHeight = 460;

  // Entity positions in the SVG diagram
  protected readonly entityPositions: Readonly<Record<string, { x: number; y: number }>> = {
    ShortageEvent:    { x: 380, y: 90 },
    ShortageFeedback: { x: 120, y: 90 },
    Material:         { x: 240, y: 310 },
    Supplier:         { x: 560, y: 310 },
    Plant:            { x: 700, y: 90 },
    OntologyTriple:   { x: 720, y: 310 }
  };

  protected readonly entityBoxWidth = 130;
  protected readonly entityBoxHeight = 38;

  protected getEntityColor(name: string): string {
    return this.entities.find((e) => e.name === name)?.color ?? '#0078d4';
  }

  protected getRelationshipMidpoint(rel: OntologyRelationship): { x: number; y: number; label: string } {
    const from = this.entityPositions[rel.from];
    const to = this.entityPositions[rel.to];
    if (!from || !to) {
      return { x: 0, y: 0, label: rel.name };
    }
    return {
      x: (from.x + to.x) / 2,
      y: (from.y + to.y) / 2,
      label: rel.name
    };
  }

  protected getArrowPath(rel: OntologyRelationship): string {
    const from = this.entityPositions[rel.from];
    const to = this.entityPositions[rel.to];
    if (!from || !to) {
      return '';
    }
    const hw = this.entityBoxWidth / 2;
    const hh = this.entityBoxHeight / 2;
    const cx1 = from.x + hw;
    const cy1 = from.y + hh;
    const cx2 = to.x + hw;
    const cy2 = to.y + hh;
    return `M ${cx1} ${cy1} L ${cx2} ${cy2}`;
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
