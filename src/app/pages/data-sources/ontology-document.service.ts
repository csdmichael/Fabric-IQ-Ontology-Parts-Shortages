import { Injectable, inject } from '@angular/core';
import { saveAs } from 'file-saver';
import { AppConfigService } from '../../services/app-config.service';
import {
  AlignmentType,
  BorderStyle,
  Document,
  ExternalHyperlink,
  Footer,
  Header,
  HeadingLevel,
  ImageRun,
  LevelFormat,
  PageBreak,
  PageOrientation,
  Packer,
  Paragraph,
  ShadingType,
  Table,
  TableCell,
  TableRow,
  TextRun,
  WidthType,
  type IImageOptions
} from 'docx';

import {
  ONTOLOGY_CATALOG,
  type OntologyCatalogMeta,
  type OntologyEntityMeta,
  type OntologyPropertyMeta
} from './ontology-catalog.generated';
import { ONTOLOGY_CATALOG_V2 } from './ontology-catalog-v2.generated';

// ---------------------------------------------------------------------------
// External JSON config (loaded once at first render)
// ---------------------------------------------------------------------------

const ONTOLOGY_DOCUMENT_CONFIG_URL = 'assets/config/ontology-document.json';

interface ScreenshotAsset {
  readonly label: string;
  readonly url: string;
  readonly caption: string;
}

type ProcKind = 'master' | 'bridge' | 'event';

interface ProcessNode {
  readonly id: string;
  readonly title: string;
  readonly subtitle: string;
  readonly cx: number;
  readonly cy: number;
  readonly kind: ProcKind;
}

interface ProcessEdge {
  readonly from: string;
  readonly to: string;
  readonly label: string;
  readonly subLabel?: string;
  readonly style: 'solid' | 'dashed-coral';
}

interface DiagramPalette {
  readonly navy: string;
  readonly teal: string;
  readonly coral: string;
  readonly background: string;
  readonly ink: string;
  readonly subtle: string;
}

interface DiagramConfig {
  readonly width: number;
  readonly height: number;
  readonly palette: DiagramPalette;
  readonly boxSize: { readonly width: number; readonly height: number };
  readonly nodes: ReadonlyArray<ProcessNode>;
  readonly edges: ReadonlyArray<ProcessEdge>;
  readonly derivedProperties: ReadonlyArray<string>;
}

interface OntologyDocumentConfig {
  readonly title: { readonly main: string; readonly subtitle: string };
  readonly screenshots: ReadonlyArray<ScreenshotAsset>;
  readonly diagram: DiagramConfig;
}

// Built-in fallback used only when the JSON cannot be fetched (e.g., file
// missing on disk during local dev). Keeps the generator functional but
// strips customer-specific content.
const FALLBACK_CONFIG: OntologyDocumentConfig = {
  title: { main: 'Parts Shortages Ontology', subtitle: 'Entities, relationships, and the reasoning surface' },
  screenshots: [],
  diagram: {
    width: 1230,
    height: 820,
    palette: {
      navy: '#1a3a5c',
      teal: '#0fa39a',
      coral: '#f47c6c',
      background: '#f5f7fa',
      ink: '#1a3a5c',
      subtle: '#5a7a9a'
    },
    boxSize: { width: 178, height: 64 },
    nodes: [],
    edges: [],
    derivedProperties: []
  }
};

const HEADER_FILL = '0078D4';
const HEADER_TEXT = 'FFFFFF';
const ALT_ROW_FILL = 'F4F7FB';
const HAIRLINE = 'D0D7DE';

// Default branding values used only when AppConfigService has not loaded yet
// (e.g., when the service is invoked from a unit test). Real branding â€”
// system name, technical owner footer, and the logo shown in every header â€”
// is read from `branding.*` in app-config.json at render time so customers
// can re-skin the generated Word doc without touching code.
const DEFAULT_SYSTEM_NAME = 'Part Shortages Intelligence System';
const DEFAULT_FOOTER_PREPARED_BY = '';
const DEFAULT_LOGO_URL = 'assets/images/microsoft-logo.png';

// Landscape A4 page: ~16838 twips wide, with ~720-twip margins on each side
// leaves ~15400 twips of printable column-width budget. The previous
// portrait layout (~9000 twips printable) caused long descriptions to wrap
// poorly and column words to truncate. Landscape gives all detail tables
// the room they need without changing fonts.
const PAGE_LANDSCAPE_WIDTH = 16838;
const PAGE_LANDSCAPE_HEIGHT = 11906;
const PAGE_MARGIN = 720; // 0.5 in
const PRINTABLE_WIDTH_TWIPS = PAGE_LANDSCAPE_WIDTH - 2 * PAGE_MARGIN; // 15398

// Standard cell margins so text never butts against the cell border.
const CELL_MARGIN = { top: 80, bottom: 80, left: 120, right: 120 } as const;

@Injectable({ providedIn: 'root' })
export class OntologyDocumentService {
  private readonly appConfigService = inject(AppConfigService);

  /** Cached config from ontology-document.json, loaded lazily on first render. */
  private cachedConfig: OntologyDocumentConfig | null = null;

  /**
   * Catalog used by all helper methods during a single document-generation
   * pass. Set at the top of generateAndDownloadInternal so v1 (ONTOLOGY_CATALOG)
   * and v2 (ONTOLOGY_CATALOG_V2) share the same helper code.
   */
  private activeCatalog: OntologyCatalogMeta = ONTOLOGY_CATALOG;

  /**
   * Load the ontology-document.json once and cache it. All visual data â€”
   * screenshots, palette colors, diagram dimensions, process nodes/edges,
   * and derived-property labels â€” comes from this file so customers can
   * re-skin the generated Word doc without touching code.
   */
  private async loadDocConfig(): Promise<OntologyDocumentConfig> {
    if (this.cachedConfig) {
      return this.cachedConfig;
    }
    try {
      const res = await fetch(ONTOLOGY_DOCUMENT_CONFIG_URL, { cache: 'no-store' });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const json = (await res.json()) as OntologyDocumentConfig;
      // Minimal shape check â€” fall back if any required block is missing.
      if (!json?.diagram?.palette || !Array.isArray(json?.diagram?.nodes)) {
        throw new Error('Invalid ontology-document.json shape');
      }
      this.cachedConfig = json;
      return json;
    } catch (err) {
      // Non-fatal: log and use the built-in fallback so the export still works.
      // eslint-disable-next-line no-console
      console.warn('[OntologyDocumentService] Failed to load ontology-document.json, using fallback.', err);
      this.cachedConfig = FALLBACK_CONFIG;
      return FALLBACK_CONFIG;
    }
  }

  private get systemUrl(): string {
    const base = this.appConfigService.runtimeConfig?.network?.uiPublicBaseUrl ?? '';
    return base.endsWith('/') ? base : `${base}/`;
  }

  /**
   * System name shown in the body of the title page. Reads from
   * `branding.systemName` and falls back to a generic default so the
   * generator never emits a hardcoded customer/product name.
   */
  private get systemName(): string {
    try {
      return this.appConfigService.branding.systemName || DEFAULT_SYSTEM_NAME;
    } catch {
      return DEFAULT_SYSTEM_NAME;
    }
  }

  /**
   * Footer attribution line. Reads from
   * `branding.technicalOwner.preparedByText` so the owner can be rebranded
   * via config without code changes.
   */
  private get footerPreparedBy(): string {
    try {
      return this.appConfigService.branding.technicalOwner.preparedByText || DEFAULT_FOOTER_PREPARED_BY;
    } catch {
      return DEFAULT_FOOTER_PREPARED_BY;
    }
  }

  /**
   * URL of the logo placed in the document header. Reads from
   * `branding.logoUrl` so customers can swap the logo without rebuilding.
   */
  private get logoUrl(): string {
    try {
      return this.appConfigService.branding.logoUrl || DEFAULT_LOGO_URL;
    } catch {
      return DEFAULT_LOGO_URL;
    }
  }

  /**
   * Short company / brand text used as a header fallback when the logo image
   * fails to load. Reads from `branding.technicalOwner.company` and falls
   * back to the customer name.
   */
  private get headerFallbackText(): string {
    try {
      const b = this.appConfigService.branding;
      return b.technicalOwner.company || b.customerName || '';
    } catch {
      return '';
    }
  }

  async generateAndDownload(svg: SVGSVGElement | null): Promise<void> {
    return this.generateAndDownloadInternal(svg, ONTOLOGY_CATALOG);
  }

  /**
   * v2 export â€” uses the materialized business ontology (10 entities + 14
   * relationships, with first-class ClearingEvent and ML signals inlined on
   * PartShortage / Supplier360). Same Word template as v1 â€” only the entity /
   * relationship tables and the ERD content differ.
   */
  async generateAndDownloadV2(svg: SVGSVGElement | null): Promise<void> {
    return this.generateAndDownloadInternal(svg, ONTOLOGY_CATALOG_V2);
  }

  private async generateAndDownloadInternal(
    svg: SVGSVGElement | null,
    catalog: OntologyCatalogMeta
  ): Promise<void> {
    this.activeCatalog = catalog;
    const docConfig = await this.loadDocConfig();
    const erdImage = svg ? await this.svgToPngBytes(svg, 2) : null;
    const processDiagramImage = await this.svgStringToPngBytes(
      this.buildProcessDiagramSvgString(docConfig),
      docConfig.diagram.width,
      docConfig.diagram.height,
      2
    );
    const screenshotBytes = await Promise.all(
      docConfig.screenshots.map((s) => this.fetchPngBytes(s.url))
    );
    const msLogoBytes = await this.fetchPngBytes(this.logoUrl);

    const sections = [
      {
        properties: {
          page: {
            size: {
              width: PAGE_LANDSCAPE_WIDTH,
              height: PAGE_LANDSCAPE_HEIGHT,
              orientation: PageOrientation.LANDSCAPE
            },
            margin: {
              top: PAGE_MARGIN,
              right: PAGE_MARGIN,
              bottom: PAGE_MARGIN,
              left: PAGE_MARGIN
            }
          }
        },
        headers: {
          default: new Header({
            children: [this.buildHeaderParagraph(msLogoBytes)]
          })
        },
        footers: {
          default: new Footer({
            children: [this.buildFooterParagraph()]
          })
        },
        children: [
          ...this.buildTitlePage(),
          new Paragraph({ children: [new PageBreak()] }),
          ...this.buildOverviewSection(),
          ...this.buildProcessDiagramSection(processDiagramImage, docConfig),
          ...this.buildErdSection(erdImage),
          ...this.buildScreenshotsSection(screenshotBytes, docConfig),
          ...this.buildBoundTablesSection(),
          ...this.buildRelationshipsSection(),
          ...this.buildEntitiesSection()
        ]
      }
    ];

    const doc = new Document({
      creator: 'Fabric IQ Ontology Explorer',
      title: `${this.activeCatalog.ontologyName} â€” Ontology Documentation`,
      description: this.activeCatalog.description,
      styles: {
        default: {
          document: {
            run: { font: 'Segoe UI', size: 22 }
          },
          heading1: {
            run: { font: 'Segoe UI', size: 36, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 320, after: 160 } }
          },
          heading2: {
            run: { font: 'Segoe UI', size: 28, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 280, after: 120 } }
          },
          heading3: {
            run: { font: 'Segoe UI', size: 24, bold: true, color: '0078D4' },
            paragraph: { spacing: { before: 220, after: 100 } }
          }
        }
      },
      numbering: {
        config: [
          {
            reference: 'ontology-bullets',
            levels: [
              {
                level: 0,
                format: LevelFormat.BULLET,
                text: '\u2022',
                alignment: AlignmentType.LEFT,
                style: { paragraph: { indent: { left: 360, hanging: 240 } } }
              }
            ]
          }
        ]
      },
      sections
    });

    const blob = await Packer.toBlob(doc);
    const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    saveAs(blob, `fabric-iq-ontology-${this.activeCatalog.ontologyName}-${stamp}.docx`);
  }

  private buildTitlePage(): Paragraph[] {
    const generatedAt = new Date().toUTCString();
    return [
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 2400, after: 240 },
        children: [
          new TextRun({
            text: 'Fabric IQ',
            bold: true,
            size: 56,
            color: '1A3A5C'
          })
        ]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 120 },
        children: [
          new TextRun({
            text: 'Ontology Documentation',
            bold: true,
            size: 44,
            color: '0078D4'
          })
        ]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 480 },
        children: [
          new TextRun({
            text: this.activeCatalog.ontologyName,
            italics: true,
            size: 32,
            color: '5A7A9A'
          })
        ]
      }),
      this.titleMetaLine('Namespace', this.activeCatalog.namespace),
      this.titleMetaLine('Lakehouse', this.activeCatalog.lakehouse),
      this.titleMetaLine('Entities', String(this.activeCatalog.entities.length)),
      this.titleMetaLine('Relationships', String(this.activeCatalog.relationships.length)),
      this.titleMetaLine('Generated', generatedAt),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 720, after: 120 },
        children: [
          new TextRun({
            text: 'This document was generated by ',
            color: '2A4A6A'
          }),
          new TextRun({
            text: this.systemName,
            bold: true,
            color: '1A3A5C'
          }),
          new TextRun({ text: '  (', color: '2A4A6A' }),
          new ExternalHyperlink({
            link: this.systemUrl,
            children: [
              new TextRun({
                text: this.systemUrl,
                color: '0078D4',
                underline: { type: 'single', color: '0078D4' }
              })
            ]
          }),
          new TextRun({ text: ').', color: '2A4A6A' })
        ]
      })
    ];
  }

  private buildHeaderParagraph(logoBytes: Uint8Array | null): Paragraph {
    if (logoBytes) {
      return new Paragraph({
        alignment: AlignmentType.RIGHT,
        children: [
          new ImageRun({
            ...this.imageBytesArg(logoBytes),
            transformation: { width: 110, height: 24 }
          })
        ]
      });
    }
    const fallback = this.headerFallbackText;
    return new Paragraph({
      alignment: AlignmentType.RIGHT,
      children: fallback
        ? [
            new TextRun({
              text: fallback,
              bold: true,
              color: '1A3A5C',
              size: 22
            })
          ]
        : []
    });
  }

  private buildFooterParagraph(): Paragraph {
    return new Paragraph({
      alignment: AlignmentType.CENTER,
      children: [
        new TextRun({
          text: this.footerPreparedBy,
          italics: true,
          color: '5A7A9A',
          size: 18
        })
      ]
    });
  }

  private titleMetaLine(label: string, value: string): Paragraph {
    return new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 80 },
      children: [
        new TextRun({ text: `${label}: `, bold: true, color: '1A3A5C' }),
        new TextRun({ text: value, color: '2A4A6A' })
      ]
    });
  }

  private buildOverviewSection(): Paragraph[] {
    return [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '1. Overview' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [new TextRun({ text: this.activeCatalog.description })]
      }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'This document is generated directly from the Fabric IQ ontology catalog used by the UI. ' +
              'Every entity is bound to a real OneLake / Direct Lake table in the lakehouse, and every ' +
              'relationship is a verifiable join expressed in the underlying SAP / quality / supplier data.'
          })
        ]
      })
    ];
  }

  private buildErdSection(erdImage: Uint8Array | null): Paragraph[] {
    const paragraphs: Paragraph[] = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '3. Entity Relationship Diagram' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'The diagram below mirrors the live Ontology Explorer view in the Fabric IQ UI. Boxes are ' +
              'entities (color-coded by domain), dashed arrows are directed relationships, and the source ' +
              'OneLake table is labelled under each entity.'
          })
        ]
      })
    ];

    if (erdImage) {
      paragraphs.push(
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { before: 200, after: 120 },
          children: [
            new ImageRun({
              ...this.imageBytesArg(erdImage),
              transformation: { width: 620, height: 228 }
            })
          ]
        }),
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: `Figure 2 â€” ${this.activeCatalog.ontologyName} entity relationship diagram.`,
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
    } else {
      paragraphs.push(
        new Paragraph({
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: '[Diagram unavailable â€” open the Ontology Explorer in the UI to view the live ERD.]',
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
    }

    return paragraphs;
  }

  private buildScreenshotsSection(
    screenshotBytes: ReadonlyArray<Uint8Array | null>,
    docConfig: OntologyDocumentConfig
  ): Paragraph[] {
    const paragraphs: Paragraph[] = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '4. Fabric IQ Ontology â€” Screenshots' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'The following screenshots show how the ontology is realised inside Microsoft Fabric. ' +
              'They are captured from the Fabric workspace where each entity is defined and bound to ' +
              'its lakehouse table.'
          })
        ]
      })
    ];

    docConfig.screenshots.forEach((shot, index) => {
      const bytes = screenshotBytes[index];
      paragraphs.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_3,
          text: shot.label
        })
      );
      if (bytes) {
        paragraphs.push(
          new Paragraph({
            alignment: AlignmentType.CENTER,
            spacing: { before: 80, after: 80 },
            children: [
              new ImageRun({
                ...this.imageBytesArg(bytes),
                transformation: { width: 600, height: 360 }
              })
            ]
          })
        );
      } else {
        paragraphs.push(
          new Paragraph({
            spacing: { after: 80 },
            children: [
              new TextRun({
                text: `[Screenshot ${shot.label} could not be loaded.]`,
                italics: true,
                color: '5A7A9A'
              })
            ]
          })
        );
      }
      paragraphs.push(
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: `Figure ${index + 3} â€” ${shot.caption}`,
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
    });

    return paragraphs;
  }

  private buildBoundTablesSection(): Array<Paragraph | Table> {
    const headerRow = this.headerRow(['#', 'Entity', 'OneLake Table', 'Domain', 'Description']);
    const dataRows = this.activeCatalog.entities.map((entity, idx) =>
      this.dataRow(
        [
          String(idx + 1),
          `${entity.label} (${entity.name})`,
          entity.sourceTable,
          entity.domain,
          entity.description
        ],
        idx
      )
    );

    return [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '5. Bound OneLake Tables' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'Each ontology entity is bound to exactly one OneLake / Direct Lake table in the ' +
              `${this.activeCatalog.lakehouse} lakehouse. The table below is the canonical entity-to-table mapping ` +
              'used by the API, the agent layer, and the UI.'
          })
        ]
      }),
      new Table({
        width: { size: 100, type: WidthType.PERCENTAGE },
        rows: [headerRow, ...dataRows],
        columnWidths: [800, 3000, 3000, 1800, 6800]
      })
    ];
  }

  private buildRelationshipsSection(): Array<Paragraph | Table> {
    const headerRow = this.headerRow(['Relationship', 'From', 'To', 'Source Table', 'Description']);
    const dataRows = this.activeCatalog.relationships.map((rel, idx) =>
      this.dataRow([rel.name, rel.from, rel.to, rel.sourceTable, rel.description], idx)
    );

    return [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '6. Relationships' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text: `${this.activeCatalog.relationships.length} directed relationships connect the ontology graph. ` +
              'Each relationship is implemented as a verifiable join in OneLake.'
          })
        ]
      }),
      new Table({
        width: { size: 100, type: WidthType.PERCENTAGE },
        rows: [headerRow, ...dataRows],
        columnWidths: [3200, 2400, 2400, 2800, 4598]
      }),
      ...this.buildRelationshipKeysSection()
    ];
  }

  private buildRelationshipKeysSection(): Paragraph[] {
    const paragraphs: Paragraph[] = [
      new Paragraph({
        heading: HeadingLevel.HEADING_2,
        text: '5.1 Join Keys'
      })
    ];

    this.activeCatalog.relationships.forEach((rel) => {
      const keysText = rel.keys.map((k) => `${rel.from}.${k.source} â†’ ${rel.to}.${k.target}`).join('; ');
      paragraphs.push(
        new Paragraph({
          numbering: { reference: 'ontology-bullets', level: 0 },
          children: [
            new TextRun({ text: `${rel.name}: `, bold: true, color: '1A3A5C' }),
            new TextRun({ text: keysText, color: '2A4A6A' })
          ]
        })
      );
    });

    return paragraphs;
  }

  private buildEntitiesSection(): Array<Paragraph | Table> {
    const children: Array<Paragraph | Table> = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '7. Entities and Attributes' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'Each entity below lists its full attribute catalog. ID columns are marked with â€œ(ID)â€. ' +
              'Types follow the ontology value-type vocabulary (String, DateTime, Double, BigInt, Boolean).'
          })
        ]
      })
    ];

    this.activeCatalog.entities.forEach((entity, idx) => {
      children.push(...this.buildEntityBlock(entity, idx));
    });

    return children;
  }

  private buildEntityBlock(entity: OntologyEntityMeta, idx: number): Array<Paragraph | Table> {
    const blocks: Array<Paragraph | Table> = [
      new Paragraph({
        heading: HeadingLevel.HEADING_2,
        text: `6.${idx + 1} ${entity.label}`
      }),
      new Paragraph({
        spacing: { after: 80 },
        children: [
          new TextRun({ text: 'Entity name: ', bold: true }),
          new TextRun({ text: entity.name, color: '0078D4' }),
          new TextRun({ text: '   â€¢   Source table: ', bold: true }),
          new TextRun({ text: entity.sourceTable, color: '0078D4' }),
          new TextRun({ text: '   â€¢   Domain: ', bold: true }),
          new TextRun({ text: entity.domain, color: '0078D4' })
        ]
      }),
      new Paragraph({
        spacing: { after: 120 },
        children: [new TextRun({ text: entity.description })]
      })
    ];

    if (entity.properties.length === 0) {
      blocks.push(
        new Paragraph({
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: 'No properties declared for this entity in the current ontology catalog.',
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
      return blocks;
    }

    const headerRow = this.headerRow(['Field', 'Type', 'Description']);
    const dataRows = entity.properties.map((p, propIdx) => this.propertyRow(p, propIdx));

    blocks.push(
      new Table({
        width: { size: 100, type: WidthType.PERCENTAGE },
        rows: [headerRow, ...dataRows],
        columnWidths: [3800, 2200, 9398]
      }),
      new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: '' })] })
    );

    return blocks;
  }

  private headerRow(labels: ReadonlyArray<string>): TableRow {
    return new TableRow({
      tableHeader: true,
      children: labels.map(
        (label) =>
          new TableCell({
            shading: { type: ShadingType.CLEAR, color: 'auto', fill: HEADER_FILL },
            borders: this.cellBorders(),
            margins: { ...CELL_MARGIN },
            children: [
              new Paragraph({
                children: [new TextRun({ text: label, bold: true, color: HEADER_TEXT })]
              })
            ]
          })
      )
    });
  }

  private dataRow(values: ReadonlyArray<string>, idx: number): TableRow {
    const fill = idx % 2 === 1 ? ALT_ROW_FILL : 'FFFFFF';
    return new TableRow({
      children: values.map(
        (value) =>
          new TableCell({
            shading: { type: ShadingType.CLEAR, color: 'auto', fill },
            borders: this.cellBorders(),
            margins: { ...CELL_MARGIN },
            children: [new Paragraph({ children: [new TextRun({ text: value })] })]
          })
      )
    });
  }

  private propertyRow(property: OntologyPropertyMeta, idx: number): TableRow {
    const fill = idx % 2 === 1 ? ALT_ROW_FILL : 'FFFFFF';
    const nameRuns: TextRun[] = [
      new TextRun({ text: property.name, bold: true, font: 'Consolas', color: '0078D4' })
    ];
    if (property.isId) {
      nameRuns.push(new TextRun({ text: '  (ID)', bold: true, color: 'B26A00' }));
    }

    return new TableRow({
      children: [
        new TableCell({
          shading: { type: ShadingType.CLEAR, color: 'auto', fill },
          borders: this.cellBorders(),
          margins: { ...CELL_MARGIN },
          children: [new Paragraph({ children: nameRuns })]
        }),
        new TableCell({
          shading: { type: ShadingType.CLEAR, color: 'auto', fill },
          borders: this.cellBorders(),
          margins: { ...CELL_MARGIN },
          children: [
            new Paragraph({
              children: [
                new TextRun({
                  text: property.valueType,
                  color: this.typeColor(property.valueType)
                })
              ]
            })
          ]
        }),
        new TableCell({
          shading: { type: ShadingType.CLEAR, color: 'auto', fill },
          borders: this.cellBorders(),
          margins: { ...CELL_MARGIN },
          children: [new Paragraph({ children: [new TextRun({ text: property.description })] })]
        })
      ]
    });
  }

  private typeColor(valueType: string): string {
    switch (valueType) {
      case 'String':
        return '0078D4';
      case 'DateTime':
        return '8764B8';
      case 'BigInt':
        return '107C10';
      case 'Double':
        return 'D83B01';
      case 'Boolean':
        return 'CA5010';
      default:
        return '605E5C';
    }
  }

  private cellBorders() {
    const side = { style: BorderStyle.SINGLE, size: 4, color: HAIRLINE };
    return { top: side, bottom: side, left: side, right: side };
  }

  // ---------------------------------------------------------------------------
  // Process diagram (Contoso-style colour-coded ontology overview)
  // ---------------------------------------------------------------------------

  private buildProcessDiagramSection(image: Uint8Array | null, docConfig: OntologyDocumentConfig): Paragraph[] {
    const paragraphs: Paragraph[] = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: '2. Ontology Process Diagram' }),
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'A higher-level view of the ontology grouped by role. Navy boxes are master / dimension ' +
              'entities, teal boxes are bridge / relationship-bearing entities, and coral boxes are ' +
              'operational / event entities. Solid arrows are required relationships; dashed coral ' +
              'arrows are optional or polymorphic. The lower-left panel lists properties that are ' +
              'computed on top of the ontology (severity bands, risk scores, recommended paths).'
          })
        ]
      })
    ];

    if (image) {
      paragraphs.push(
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { before: 200, after: 120 },
          children: [
            new ImageRun({
              ...this.imageBytesArg(image),
              transformation: {
                width: 620,
                height: Math.round((620 * docConfig.diagram.height) / docConfig.diagram.width)
              }
            })
          ]
        }),
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: `Figure 1 â€” ${this.activeCatalog.ontologyName} ontology process diagram (entities, relationships, and the reasoning surface).`,
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
    } else {
      paragraphs.push(
        new Paragraph({
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: '[Process diagram unavailable in this runtime.]',
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      );
    }

    return paragraphs;
  }

  private buildProcessDiagramSvgString(docConfig: OntologyDocumentConfig): string {
    const diagram = docConfig.diagram;
    const palette = diagram.palette;
    const boxW = diagram.boxSize.width;
    const boxH = diagram.boxSize.height;
    const W = diagram.width;
    const H = diagram.height;
    const nodes = new Map(diagram.nodes.map((n) => [n.id, n]));

    // Customer prefix comes from branding so the diagram title re-skins
    // automatically when a customer overrides `branding.customerName`.
    let customerName = '';
    try {
      customerName = this.appConfigService.branding.customerName ?? '';
    } catch {
      customerName = '';
    }
    const diagramTitle = customerName
      ? `${customerName} â€” ${docConfig.title.main}`
      : docConfig.title.main;

    const borderFor = (k: ProcKind): string =>
      k === 'event' ? palette.coral : k === 'bridge' ? palette.teal : palette.navy;

    const escape = (s: string): string =>
      s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

    // Compute an edge endpoint that meets a box border instead of its centre.
    const edgePoint = (fromCx: number, fromCy: number, target: ProcessNode): { x: number; y: number } => {
      const dx = fromCx - target.cx;
      const dy = fromCy - target.cy;
      const hw = boxW / 2;
      const hh = boxH / 2;
      if (dx === 0 && dy === 0) return { x: target.cx, y: target.cy };
      const sx = dx === 0 ? Infinity : Math.abs(hw / dx);
      const sy = dy === 0 ? Infinity : Math.abs(hh / dy);
      const s = Math.min(sx, sy);
      return { x: target.cx + dx * s, y: target.cy + dy * s };
    };

    // Box renderer.
    const boxes = diagram.nodes.map((n) => {
      const x = n.cx - boxW / 2;
      const y = n.cy - boxH / 2;
      const stroke = borderFor(n.kind);
      const dash = n.kind === 'event' ? ' stroke-dasharray="0"' : '';
      return `
        <g>
          <rect x="${x}" y="${y}" width="${boxW}" height="${boxH}" rx="6" ry="6"
                fill="#ffffff" stroke="${stroke}" stroke-width="2.4"${dash} />
          <text x="${n.cx}" y="${y + 24}" text-anchor="middle"
                font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="${palette.ink}">${escape(n.title)}</text>
          <text x="${n.cx}" y="${y + 44}" text-anchor="middle"
                font-family="Segoe UI, Arial, sans-serif" font-size="10" font-style="italic" fill="${palette.subtle}">${escape(n.subtitle)}</text>
        </g>`;
    }).join('');

    // Edge renderer.
    const edges = diagram.edges.map((e, idx) => {
      const src = nodes.get(e.from);
      const tgt = nodes.get(e.to);
      if (!src || !tgt) return '';
      const a = edgePoint(tgt.cx, tgt.cy, src);
      const b = edgePoint(src.cx, src.cy, tgt);
      const isDashed = e.style === 'dashed-coral';
      const stroke = isDashed ? palette.coral : palette.navy;
      const dashAttr = isDashed ? ' stroke-dasharray="7,5"' : '';
      const markerId = isDashed ? 'arrowCoral' : 'arrowNavy';
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      const labelOffset = e.subLabel ? -6 : 4;
      const subTspan = e.subLabel
        ? `<text x="${mx}" y="${my + 10}" text-anchor="middle"
                  font-family="Segoe UI, Arial, sans-serif" font-size="9" font-style="italic" fill="${palette.subtle}">${escape(e.subLabel)}</text>`
        : '';
      return `
        <g key="e${idx}">
          <line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"
                stroke="${stroke}" stroke-width="1.8"${dashAttr}
                marker-end="url(#${markerId})" />
          <rect x="${mx - 60}" y="${my + labelOffset - 11}" width="120" height="14" fill="${palette.background}" opacity="0.92" rx="2" ry="2" />
          <text x="${mx}" y="${my + labelOffset}" text-anchor="middle"
                font-family="Segoe UI, Arial, sans-serif" font-size="10" font-weight="700" fill="${palette.ink}" letter-spacing="0.5">${escape(e.label)}</text>
          ${subTspan}
        </g>`;
    }).join('');

    // Derived-properties panel (bottom-left).
    const panelX = 40;
    const panelY = 620;
    const panelW = 560;
    const panelH = 170;
    const derivedItems = diagram.derivedProperties.map(
      (d, i) =>
        `<text x="${panelX + 26}" y="${panelY + 60 + i * 22}" font-family="Consolas, monospace" font-size="11" fill="${palette.ink}">â€¢ ${escape(d)}</text>`
    ).join('');
    const derivedPanel = `
      <g>
        <rect x="${panelX}" y="${panelY}" width="${panelW}" height="${panelH}" rx="8" ry="8"
              fill="#ffffff" stroke="${palette.teal}" stroke-width="2" />
        <text x="${panelX + 18}" y="${panelY + 28}" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="${palette.ink}">Derived properties (computed by the ontology)</text>
        ${derivedItems}
      </g>`;

    // Legend panel (bottom-right).
    const legX = 660;
    const legY = 620;
    const legW = 530;
    const legH = 170;
    const legend = `
      <g>
        <rect x="${legX}" y="${legY}" width="${legW}" height="${legH}" rx="8" ry="8"
              fill="#ffffff" stroke="${palette.navy}" stroke-width="2" />
        <text x="${legX + legW / 2}" y="${legY + 26}" text-anchor="middle"
              font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="${palette.ink}">Legend</text>

        <line x1="${legX + 22}" y1="${legY + 55}" x2="${legX + 82}" y2="${legY + 55}" stroke="${palette.navy}" stroke-width="2" marker-end="url(#arrowNavy)" />
        <text x="${legX + 96}" y="${legY + 59}" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="${palette.ink}">Solid arrow â€” required relationship</text>

        <line x1="${legX + 22}" y1="${legY + 80}" x2="${legX + 82}" y2="${legY + 80}" stroke="${palette.coral}" stroke-width="2" stroke-dasharray="7,5" marker-end="url(#arrowCoral)" />
        <text x="${legX + 96}" y="${legY + 84}" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="${palette.ink}">Dashed coral â€” optional / polymorphic</text>

        <rect x="${legX + 22}" y="${legY + 100}" width="28" height="16" fill="#ffffff" stroke="${palette.navy}" stroke-width="2" rx="3" ry="3" />
        <text x="${legX + 62}" y="${legY + 113}" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="${palette.ink}">Navy border â€” master / dimension entity</text>

        <rect x="${legX + 22}" y="${legY + 124}" width="28" height="16" fill="#ffffff" stroke="${palette.teal}" stroke-width="2" rx="3" ry="3" />
        <text x="${legX + 62}" y="${legY + 137}" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="${palette.ink}">Teal border â€” bridge / relationship-bearing entity</text>

        <rect x="${legX + 22}" y="${legY + 148}" width="28" height="16" fill="#ffffff" stroke="${palette.coral}" stroke-width="2" rx="3" ry="3" />
        <text x="${legX + 62}" y="${legY + 161}" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="${palette.ink}">Coral border â€” operational / event entity</text>
      </g>`;

    return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <defs>
    <marker id="arrowNavy" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="${palette.navy}" />
    </marker>
    <marker id="arrowCoral" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="${palette.coral}" />
    </marker>
  </defs>
  <rect x="0" y="0" width="${W}" height="${H}" fill="${palette.background}" />
  <text x="${W / 2}" y="48" text-anchor="middle"
        font-family="Segoe UI, Arial, sans-serif" font-size="26" font-weight="700" fill="${palette.ink}">${escape(diagramTitle)}</text>
  <text x="${W / 2}" y="78" text-anchor="middle"
        font-family="Segoe UI, Arial, sans-serif" font-size="14" font-style="italic" fill="${palette.subtle}">${escape(docConfig.title.subtitle)}</text>
  ${edges}
  ${boxes}
  ${derivedPanel}
  ${legend}
</svg>`;
  }

  private async svgStringToPngBytes(
    svgString: string,
    width: number,
    height: number,
    scale: number
  ): Promise<Uint8Array | null> {
    try {
      const blob = new Blob([svgString], { type: 'image/svg+xml;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      try {
        const img = await this.loadImage(url);
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.floor(width * scale));
        canvas.height = Math.max(1, Math.floor(height * scale));
        const ctx = canvas.getContext('2d');
        if (!ctx) return null;
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        const out: Blob | null = await new Promise((resolve) =>
          canvas.toBlob((b) => resolve(b), 'image/png')
        );
        if (!out) return null;
        return new Uint8Array(await out.arrayBuffer());
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch {
      return null;
    }
  }

  // Returns an object compatible with the docx ImageRun constructor across versions:
  // older versions accept { data: Uint8Array }, while v9+ requires { data, type }.
  private imageBytesArg(bytes: Uint8Array): IImageOptions {
    // The docx package's type union expects `type` for non-SVG images; PNG is the safe default here.
    return { data: bytes, type: 'png', transformation: { width: 1, height: 1 } } as unknown as IImageOptions;
  }

  private async svgToPngBytes(svg: SVGSVGElement, scale: number): Promise<Uint8Array | null> {
    try {
      const cloned = svg.cloneNode(true) as SVGSVGElement;
      const widthAttr = svg.getAttribute('width');
      const heightAttr = svg.getAttribute('height');
      const viewBox = svg.getAttribute('viewBox');
      let width = Number(widthAttr) || svg.clientWidth || 1600;
      let height = Number(heightAttr) || svg.clientHeight || 600;
      if (viewBox) {
        const parts = viewBox.split(/\s+/).map(Number);
        if (parts.length === 4 && parts[2] > 0 && parts[3] > 0) {
          width = parts[2];
          height = parts[3];
        }
      }
      cloned.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
      cloned.setAttribute('width', String(width));
      cloned.setAttribute('height', String(height));

      const xml = new XMLSerializer().serializeToString(cloned);
      const svgBlob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
      const url = URL.createObjectURL(svgBlob);

      try {
        const img = await this.loadImage(url);
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.floor(width * scale));
        canvas.height = Math.max(1, Math.floor(height * scale));
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          return null;
        }
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        const blob: Blob | null = await new Promise((resolve) =>
          canvas.toBlob((b) => resolve(b), 'image/png')
        );
        if (!blob) {
          return null;
        }
        return new Uint8Array(await blob.arrayBuffer());
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch {
      return null;
    }
  }

  private loadImage(url: string): Promise<HTMLImageElement> {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('Failed to load image'));
      img.src = url;
    });
  }

  private async fetchPngBytes(url: string): Promise<Uint8Array | null> {
    try {
      const response = await fetch(url, { cache: 'no-cache' });
      if (!response.ok) {
        return null;
      }
      const buffer = await response.arrayBuffer();
      return new Uint8Array(buffer);
    } catch {
      return null;
    }
  }
}
