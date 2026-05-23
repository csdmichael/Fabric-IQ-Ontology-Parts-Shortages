import { Injectable, inject } from '@angular/core';
import { saveAs } from 'file-saver';
import {
  AlignmentType,
  BorderStyle,
  Document,
  ExternalHyperlink,
  Footer,
  Header,
  HeadingLevel,
  ImageRun,
  PageBreak,
  PageNumber,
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

import { AppConfigService } from '../../services/app-config.service';

// ---------------------------------------------------------------------------
// Public types (the in-memory shape used by the renderer)
// ---------------------------------------------------------------------------

interface ScreenshotAsset {
  readonly label: string;
  /** Fully-qualified URL relative to the SPA root (already encoded). */
  readonly url: string;
  readonly caption: string;
  /**
   * Optional descriptive paragraphs rendered below the figure caption.
   * Used to explain each screenshot in depth (especially the AI Assistants).
   */
  readonly details?: ReadonlyArray<string>;
}

interface UserGuideSection {
  readonly heading: string;
  readonly intro: string;
  readonly screenshots: ReadonlyArray<ScreenshotAsset>;
}

interface RoleRow {
  readonly role: string;
  readonly sections: string;
  readonly persona: string;
}

interface AuthMethod {
  readonly name: string;
  readonly description: string;
}

interface UserGuideConfig {
  readonly systemName: string;
  readonly footerPreparedBy: string;
  readonly microsoftLogoUrl: string;
  readonly title: string;
  readonly subtitle: string;
  readonly tagline: string;
  readonly authMethods: ReadonlyArray<AuthMethod>;
  readonly roles: ReadonlyArray<RoleRow>;
  readonly sections: ReadonlyArray<UserGuideSection>;
}

// ---------------------------------------------------------------------------
// Raw JSON shape (what we read from disk) — kept separate from the in-memory
// shape so the renderer can stay strict about required fields.
// ---------------------------------------------------------------------------

interface RawScreenshotAsset {
  label: string;
  path: string;
  caption: string;
  details?: string[];
}

interface RawSection {
  heading: string;
  intro: string;
  screenshots: RawScreenshotAsset[];
}

interface RawConfig {
  systemName: string;
  /**
   * Optional — when omitted, the renderer falls back to
   * `branding.technicalOwner.preparedByText` from app-config.json so that
   * customer rebrands don't require editing this file.
   */
  footerPreparedBy?: string;
  /**
   * Optional — when omitted, the renderer falls back to `branding.logoUrl`
   * from app-config.json. Kept here only for backward compatibility.
   */
  microsoftLogoUrl?: string;
  screenshotBase: string;
  title: string;
  subtitle: string;
  tagline: string;
  authMethods: AuthMethod[];
  roles: RoleRow[];
  sections: RawSection[];
}

// ---------------------------------------------------------------------------
// Visual constants (chrome only — content comes from JSON)
// ---------------------------------------------------------------------------

const USER_GUIDE_CONFIG_URL = 'assets/config/user-guide.json';
const HEADER_FILL = '0078D4';
const HEADER_TEXT = 'FFFFFF';
const ALT_ROW_FILL = 'F4F7FB';
const HAIRLINE = 'D0D7DE';

@Injectable({ providedIn: 'root' })
export class UserGuideService {
  private readonly appConfigService = inject(AppConfigService);

  private cachedConfig: UserGuideConfig | null = null;

  private get systemUrl(): string {
    const base = this.appConfigService.runtimeConfig?.network?.uiPublicBaseUrl ?? '';
    return base.endsWith('/') ? base : `${base}/`;
  }

  // -----------------------------------------------------------------------
  // Public entry
  // -----------------------------------------------------------------------

  async generateAndDownload(): Promise<void> {
    const config = await this.loadConfig();
    const msLogoBytes = await this.fetchPngBytes(config.microsoftLogoUrl);

    // Pre-fetch every screenshot in parallel.
    const flatShots = config.sections.flatMap((s) => s.screenshots);
    const imageBytes = await Promise.all(flatShots.map((s) => this.fetchPngBytes(s.url)));
    const bytesByUrl = new Map<string, Uint8Array | null>();
    flatShots.forEach((s, i) => bytesByUrl.set(s.url, imageBytes[i]));

    const [loginSection, ...restSections] = config.sections;
    const docChildren: Array<Paragraph | Table> = [
      ...this.buildTitlePage(config),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildLoginSection(config, loginSection, bytesByUrl)
    ];
    restSections.forEach((section, idx) => {
      docChildren.push(new Paragraph({ children: [new PageBreak()] }));
      docChildren.push(...this.buildSection(section, bytesByUrl, idx + 2));
    });

    const doc = new Document({
      creator: 'Fabric IQ User Guide Generator',
      title: `${config.title} \u2014 ${config.subtitle}`,
      description: `End-to-end user guide for the ${config.tagline}.`,
      styles: {
        default: {
          document: { run: { font: 'Segoe UI', size: 22 } },
          heading1: {
            run: { font: 'Segoe UI', size: 36, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 320, after: 160 }, keepNext: true, keepLines: true }
          },
          heading2: {
            run: { font: 'Segoe UI', size: 28, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, keepLines: true }
          },
          heading3: {
            run: { font: 'Segoe UI', size: 22, bold: true, color: '0078D4' },
            paragraph: { spacing: { before: 180, after: 80 }, keepNext: true, keepLines: true }
          }
        }
      },
      sections: [
        {
          properties: {},
          headers: { default: new Header({ children: [this.buildHeaderParagraph(msLogoBytes)] }) },
          footers: {
            default: new Footer({
              children: [this.buildFooterMetaParagraph(config), this.buildFooterPageNumberParagraph()]
            })
          },
          children: docChildren
        }
      ]
    });

    const blob = await Packer.toBlob(doc);
    const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    saveAs(blob, `fabric-iq-user-guide-${stamp}.docx`);
  }

  // -----------------------------------------------------------------------
  // Config loader
  // -----------------------------------------------------------------------

  private async loadConfig(): Promise<UserGuideConfig> {
    if (this.cachedConfig) {
      return this.cachedConfig;
    }
    const response = await fetch(USER_GUIDE_CONFIG_URL, { cache: 'no-cache' });
    if (!response.ok) {
      throw new Error(
        `Failed to load user-guide config from ${USER_GUIDE_CONFIG_URL} (HTTP ${response.status}).`
      );
    }
    const raw = (await response.json()) as RawConfig;
    this.validateRawConfig(raw);

    const base = (raw.screenshotBase ?? 'assets/docs-screenshots').replace(/\/+$/, '');
    const buildUrl = (relPath: string) => {
      const cleaned = String(relPath).replace(/\\/g, '/').replace(/^\/+/, '');
      return `${base}/${cleaned.split('/').map((seg) => encodeURIComponent(seg)).join('/')}`;
    };

    const sections: UserGuideSection[] = raw.sections.map((sec) => ({
      heading: sec.heading,
      intro: sec.intro,
      screenshots: sec.screenshots.map((s) => ({
        label: s.label,
        url: buildUrl(s.path),
        caption: s.caption,
        details: s.details && s.details.length > 0 ? [...s.details] : undefined
      }))
    }));

    this.cachedConfig = {
      systemName: raw.systemName,
      footerPreparedBy:
        raw.footerPreparedBy?.trim() ||
        this.brandingOwner()?.preparedByText ||
        '',
      microsoftLogoUrl:
        raw.microsoftLogoUrl?.trim() ||
        this.appConfigService.branding?.logoUrl ||
        'assets/images/microsoft-logo.png',
      title: raw.title,
      subtitle: raw.subtitle,
      tagline: raw.tagline,
      authMethods: raw.authMethods,
      roles: raw.roles,
      sections
    };
    return this.cachedConfig;
  }

  private brandingOwner() {
    try {
      return this.appConfigService.branding?.technicalOwner;
    } catch {
      return undefined;
    }
  }

  private validateRawConfig(raw: RawConfig): void {
    if (!raw || typeof raw !== 'object') {
      throw new Error('User-guide config: payload is not an object.');
    }
    if (!Array.isArray(raw.sections) || raw.sections.length === 0) {
      throw new Error('User-guide config: at least one section is required.');
    }
    if (!Array.isArray(raw.authMethods) || raw.authMethods.length === 0) {
      throw new Error('User-guide config: authMethods is required.');
    }
    if (!Array.isArray(raw.roles) || raw.roles.length === 0) {
      throw new Error('User-guide config: roles is required.');
    }
  }

  // -----------------------------------------------------------------------
  // Title + chrome
  // -----------------------------------------------------------------------

  private buildTitlePage(config: UserGuideConfig): Paragraph[] {
    const generatedAt = new Date().toUTCString();
    const roleList = config.roles.map((r) => r.role).join(', ');
    const sectionHeadings = config.sections
      .map((s) => s.heading.replace(/^\d+\.\s*/, '').split(/[\u2014\-]/)[0].trim())
      .join(', ');
    return [
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 2400, after: 240 },
        children: [new TextRun({ text: config.title, bold: true, size: 56, color: '1A3A5C' })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 120 },
        children: [new TextRun({ text: config.subtitle, bold: true, size: 44, color: '0078D4' })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 480 },
        children: [
          new TextRun({ text: config.tagline, italics: true, size: 32, color: '5A7A9A' })
        ]
      }),
      this.titleMetaLine('Sections', `${config.sections.length} \u2014 ${sectionHeadings}`),
      this.titleMetaLine('User roles', `${config.roles.length} \u2014 ${roleList}`),
      this.titleMetaLine('Generated', generatedAt),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 720, after: 120 },
        children: [
          new TextRun({ text: 'Generated from the live application at ', color: '2A4A6A' }),
          new ExternalHyperlink({
            link: this.systemUrl,
            children: [
              new TextRun({
                text: this.systemUrl,
                color: '0078D4',
                underline: { type: 'single', color: '0078D4' }
              })
            ]
          })
        ]
      })
    ];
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
    return new Paragraph({
      alignment: AlignmentType.RIGHT,
      children: [new TextRun({ text: 'Microsoft', bold: true, color: '1A3A5C', size: 22 })]
    });
  }

  private buildFooterMetaParagraph(config: UserGuideConfig): Paragraph {
    return new Paragraph({
      alignment: AlignmentType.CENTER,
      children: [
        new TextRun({ text: config.systemName, color: '5A7A9A', size: 18 }),
        new TextRun({ text: '  \u00b7  ', color: '5A7A9A', size: 18 }),
        new TextRun({ text: config.footerPreparedBy, italics: true, color: '5A7A9A', size: 18 })
      ]
    });
  }

  private buildFooterPageNumberParagraph(): Paragraph {
    return new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 40 },
      children: [
        new TextRun({
          color: '5A7A9A',
          size: 18,
          children: ['Page ', PageNumber.CURRENT, ' of ', PageNumber.TOTAL_PAGES]
        })
      ]
    });
  }

  // -----------------------------------------------------------------------
  // Section 1 — Login + auth + roles (special: includes role table + auth list)
  // -----------------------------------------------------------------------

  private buildLoginSection(
    config: UserGuideConfig,
    section: UserGuideSection,
    bytesByUrl: Map<string, Uint8Array | null>
  ): Array<Paragraph | Table> {
    const blocks: Array<Paragraph | Table> = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: section.heading }),
      new Paragraph({
        spacing: { after: 160 },
        children: [new TextRun({ text: section.intro })]
      }),
      new Paragraph({ heading: HeadingLevel.HEADING_2, text: '1.1 Authentication Methods' })
    ];

    config.authMethods.forEach((m) => {
      blocks.push(
        new Paragraph({
          spacing: { before: 80, after: 40 },
          children: [new TextRun({ text: m.name, bold: true, color: '1A3A5C' })]
        }),
        new Paragraph({
          spacing: { after: 120 },
          children: [new TextRun({ text: m.description })]
        })
      );
    });

    if (section.screenshots.length > 0) {
      blocks.push(new Paragraph({ heading: HeadingLevel.HEADING_2, text: '1.2 Sign-In Screen' }));
      blocks.push(...this.buildScreenshotBlock(section.screenshots[0], bytesByUrl, 1));
    }

    blocks.push(new Paragraph({ heading: HeadingLevel.HEADING_2, text: '1.3 User Roles & Access' }));
    blocks.push(
      new Paragraph({
        spacing: { after: 160 },
        children: [
          new TextRun({
            text:
              'The application uses four roles. The role determines which top-level sections of the navigation are exposed to the user. Role assignment is managed by the Users Admin (app_owner) from the Admin area.'
          })
        ]
      })
    );
    blocks.push(this.buildRoleTable(config.roles));

    return blocks;
  }

  private buildRoleTable(roles: ReadonlyArray<RoleRow>): Table {
    const headerRow = this.headerRow(['Role', 'Accessible sections', 'Persona']);
    const dataRows = roles.map((r, idx) => this.dataRow([r.role, r.sections, r.persona], idx));
    return new Table({
      width: { size: 100, type: WidthType.PERCENTAGE },
      rows: [headerRow, ...dataRows],
      columnWidths: [1800, 3800, 4400]
    });
  }

  // -----------------------------------------------------------------------
  // Generic section renderer (sections 2..N)
  // -----------------------------------------------------------------------

  private buildSection(
    section: UserGuideSection,
    bytesByUrl: Map<string, Uint8Array | null>,
    sectionNumber: number
  ): Array<Paragraph | Table> {
    const blocks: Array<Paragraph | Table> = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: section.heading }),
      new Paragraph({
        spacing: { after: 160 },
        children: [new TextRun({ text: section.intro })]
      })
    ];

    section.screenshots.forEach((shot, idx) => {
      blocks.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_3,
          text: `${sectionNumber}.${idx + 1} ${shot.label}`
        }),
        ...this.buildScreenshotBlock(shot, bytesByUrl, idx + 1)
      );
    });

    return blocks;
  }

  private buildScreenshotBlock(
    shot: ScreenshotAsset,
    bytesByUrl: Map<string, Uint8Array | null>,
    figureIndex: number
  ): Paragraph[] {
    const bytes = bytesByUrl.get(shot.url) ?? null;
    if (!bytes) {
      return [
        new Paragraph({
          spacing: { after: 240 },
          children: [
            new TextRun({
              text: `[Screenshot "${shot.label}" could not be loaded from ${shot.url}.]`,
              italics: true,
              color: '5A7A9A'
            })
          ]
        })
      ];
    }
    const { width, height } = this.fitScreenshotSize(bytes);
    const detailParagraphs = shot.details ?? [];
    const hasDetails = detailParagraphs.length > 0;
    return [
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 80, after: 80 },
        keepNext: true,
        keepLines: true,
        children: [
          new ImageRun({
            ...this.imageBytesArg(bytes),
            transformation: { width, height }
          })
        ]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: hasDetails ? 120 : 240 },
        keepNext: hasDetails,
        keepLines: true,
        children: [
          new TextRun({
            text: `Figure ${figureIndex} \u2014 ${shot.caption}`,
            italics: true,
            color: '5A7A9A'
          })
        ]
      }),
      ...detailParagraphs.map(
        (paragraphText, idx) =>
          new Paragraph({
            alignment: AlignmentType.LEFT,
            spacing: { after: idx === detailParagraphs.length - 1 ? 240 : 120 },
            children: [new TextRun({ text: paragraphText, color: '243042' })]
          })
      )
    ];
  }

  // -----------------------------------------------------------------------
  // Table helpers
  // -----------------------------------------------------------------------

  private headerRow(labels: ReadonlyArray<string>): TableRow {
    return new TableRow({
      tableHeader: true,
      children: labels.map(
        (label) =>
          new TableCell({
            shading: { type: ShadingType.CLEAR, color: 'auto', fill: HEADER_FILL },
            borders: this.cellBorders(),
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
            children: [new Paragraph({ children: [new TextRun({ text: value })] })]
          })
      )
    });
  }

  private cellBorders() {
    const side = { style: BorderStyle.SINGLE, size: 4, color: HAIRLINE };
    return { top: side, bottom: side, left: side, right: side };
  }

  private imageBytesArg(bytes: Uint8Array): IImageOptions {
    return { data: bytes, type: 'png', transformation: { width: 1, height: 1 } } as unknown as IImageOptions;
  }

  /**
   * Read the intrinsic width/height (in pixels) from a PNG byte buffer.
   * PNG layout: 8-byte signature, then IHDR chunk where bytes 16..19 = width
   * and bytes 20..23 = height, both big-endian uint32. Returns null when the
   * buffer is not a valid PNG.
   */
  private pngDimensions(bytes: Uint8Array): { width: number; height: number } | null {
    if (!bytes || bytes.length < 24) {
      return null;
    }
    // PNG signature: 89 50 4E 47 0D 0A 1A 0A
    if (
      bytes[0] !== 0x89 ||
      bytes[1] !== 0x50 ||
      bytes[2] !== 0x4e ||
      bytes[3] !== 0x47 ||
      bytes[4] !== 0x0d ||
      bytes[5] !== 0x0a ||
      bytes[6] !== 0x1a ||
      bytes[7] !== 0x0a
    ) {
      return null;
    }
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const width = view.getUint32(16, false);
    const height = view.getUint32(20, false);
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
      return null;
    }
    return { width, height };
  }

  /**
   * Compute the on-page width/height for a screenshot so it fits inside the
   * available column box (MAX_W x MAX_H) while preserving the source aspect
   * ratio. Falls back to a sane 600x360 box when the PNG header cannot be
   * parsed so layout never collapses.
   */
  private fitScreenshotSize(bytes: Uint8Array): { width: number; height: number } {
    const MAX_W = 600;
    const MAX_H = 720;
    const natural = this.pngDimensions(bytes);
    if (!natural) {
      return { width: 600, height: 360 };
    }
    const scale = Math.min(MAX_W / natural.width, MAX_H / natural.height, 1);
    const width = Math.max(1, Math.round(natural.width * scale));
    const height = Math.max(1, Math.round(natural.height * scale));
    return { width, height };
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
