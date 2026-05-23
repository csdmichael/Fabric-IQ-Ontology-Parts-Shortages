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

interface ScreenshotAsset {
  readonly label: string;
  readonly url: string;
  readonly caption: string;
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

const HEADER_FILL = '0078D4';
const HEADER_TEXT = 'FFFFFF';
const ALT_ROW_FILL = 'F4F7FB';
const HAIRLINE = 'D0D7DE';
const SYSTEM_NAME = 'Fabric IQ — Part Shortages Intelligence System';
const FOOTER_PREPARED_BY = 'prepared by Michael Yaacoub | Sr Solution Engineer';
const MICROSOFT_LOGO_URL = 'assets/images/microsoft-logo.png';
const SCREENSHOT_BASE = 'assets/docs-screenshots';

// URL-encode the path part of each screenshot so spaces and special chars
// survive the static-file fetch from the SPA host.
function shotUrl(relativePath: string): string {
  const cleaned = relativePath.replace(/\\/g, '/');
  return `${SCREENSHOT_BASE}/${cleaned.split('/').map((seg) => encodeURIComponent(seg)).join('/')}`;
}

const ROLE_ROWS: ReadonlyArray<RoleRow> = [
  {
    role: 'app_owner',
    sections: 'Business · Admin/IT · System Documentation · Users Admin',
    persona: 'Solution owner / power user. Full access including user lifecycle and role assignment.'
  },
  {
    role: 'admin',
    sections: 'Business · Admin/IT · System Documentation',
    persona: 'Platform administrator. Manages ML pipeline, monitors ingestion and model performance.'
  },
  {
    role: 'business_user',
    sections: 'Business',
    persona: 'Supplier Business Manager (SPM). Reviews shortages, applies AI recommendations, approves mitigation paths.'
  },
  {
    role: 'it_user',
    sections: 'Admin/IT · System Documentation',
    persona: 'IT operator / data engineer. Operates the data + ML pipeline; no business-decision rights.'
  }
];

const AUTH_METHODS: ReadonlyArray<{ readonly name: string; readonly description: string }> = [
  {
    name: 'Entra ID Single Sign-On (SSO)',
    description:
      'Internal users sign in via Microsoft Entra ID using their corporate identity. PKCE-based OAuth 2.0 with MSAL. No password is exchanged with the application.'
  },
  {
    name: 'One-Time Passcode (OTP) over email',
    description:
      'External or guest users request a one-time passcode sent to their registered email. Codes are short-lived and limited to a small number of attempts before lockout.'
  }
];

const SECTION_LOGIN: UserGuideSection = {
  heading: '1. Login, Authentication, and User Roles',
  intro:
    'The system supports two authentication methods so both internal Microsoft identities and external collaborators can use the application. After sign-in, the user role determines which sections of the navigation are exposed.',
  screenshots: [
    {
      label: 'Login via SSO or OTP',
      url: shotUrl('UI/Login via SSO or OTP.png'),
      caption:
        'Sign-in surface. Internal users pick "Sign in with Microsoft" (Entra ID SSO). External users enter their email and receive a one-time passcode.'
    }
  ]
};

const SECTION_BUSINESS: UserGuideSection = {
  heading: '2. Business Operations',
  intro:
    'The Business Operations area is for Supplier Business Managers (SPMs) and business stakeholders. It exposes the executive dashboards, the operational shortage queues, the AI assistants, and the feedback learning loop. This area is available to the business_user, admin, and app_owner roles.',
  screenshots: [
    // Dashboards and Reports
    {
      label: 'Business Operations menu',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/01. Menu.png'),
      caption: 'Left-rail navigation showing the Business Operations sections: dashboards, reports, AI assistants, and feedback learning.'
    },
    {
      label: 'Part Shortages — Executive Dashboard',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/02. Part Shortages - Executive Dashboard.png'),
      caption: 'Top-line shortage KPIs, severity mix, and recent trend. The entry point for SPMs and executives.'
    },
    {
      label: 'Top At-Risk Parts',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/03. Top At Risk Parts.png'),
      caption: 'Ranked list of materials with the highest predicted shortage risk, with recommended mitigation paths inline.'
    },
    {
      label: 'Shortages by Severity',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/04.a. Shortages by Severity.png'),
      caption: 'Severity-banded view (BRICKRED / BLACK / RED / YELLOW / GREEN) of all open shortage events.'
    },
    {
      label: 'Shortages by Severity — Detail List',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/04.b. Shortages by Severity - List.png'),
      caption: 'Drill-through detail grid behind each severity band, with material, supplier, plant, and predicted recovery.'
    },
    {
      label: 'Shortage Resolution Paths',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/05. Shortage Resolution different Path.png'),
      caption: 'Side-by-side comparison of mitigation paths (A: expedite, B: alt source, C: buffer, D: redesign) ranked by the recommender.'
    },
    {
      label: 'Shortages by Plant',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/06. Shortages by Plant.png'),
      caption: 'Plant-level breakdown showing where shortages concentrate and where capacity is most exposed.'
    },
    {
      label: 'Supplier Health — On-Time Delivery',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/07.a. Supplier Health OTD.png'),
      caption: 'Supplier-level on-time-delivery rate, quality score, and risk band rolled up from purchase-order history.'
    },
    {
      label: 'Supplier Health — Detail',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/07.b. Supplier Health - Detail.png'),
      caption: 'Per-supplier detail panel with PO line history, NCR / problem-report counts, and quality trend.'
    },
    {
      label: 'Operational Report',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/08. Operational Report.png'),
      caption: 'Operational daily report combining shortages, PO escalations, and SPM-approved actions over the last 24 hours.'
    },
    {
      label: 'Executive Dashboard',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/09. Executive Dashboard.png'),
      caption: 'Executive scorecard with shortage volume, exposure by severity, and supplier risk concentration over time.'
    },
    {
      label: 'Predictions and Recommendations',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/10.a. Predictions and recommendations.png'),
      caption: 'ML-generated risk scores, recommended action paths, and confidence bands per shortage event.'
    },
    {
      label: 'Predictions Feed',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/10.b. Predictions Feed.png'),
      caption: 'Streaming feed of new predictions as the ML pipeline publishes them to OneLake.'
    },
    {
      label: 'Feedback Learning Cycle',
      url: shotUrl('UI/1. Business Operations/Dashboards and Reports/11. Feedback Learning Cycle.png'),
      caption: 'Closed-loop view: SPM approve / reject events flow back into the training set and drive the next retraining run.'
    },
    // AI Assistants
    {
      label: 'Operations Data Assistant — Try',
      url: shotUrl('UI/1. Business Operations/AI Assistants/01.a. Operations Data Assistant - Try.png'),
      caption: 'Conversational interface for the Fabric Data Agent. Ask natural-language questions about shortages, suppliers, and forecasts.'
    },
    {
      label: 'Operations Data Assistant — Trace',
      url: shotUrl('UI/1. Business Operations/AI Assistants/01.b. Operations Data Assistant - Trace.png'),
      caption: 'Per-turn trace showing tool calls, generated KQL/SQL, and source tables used to answer.'
    },
    {
      label: 'Operations Data Assistant — Feedback',
      url: shotUrl('UI/1. Business Operations/AI Assistants/01.c. Operations Data Assistant - Feedback.png'),
      caption: 'Thumbs up/down feedback captured per response and persisted to OneLake for evaluation and retraining.'
    },
    {
      label: 'Recommendation Copilot',
      url: shotUrl('UI/1. Business Operations/AI Assistants/02. Recommendation Copilot Assistant.png'),
      caption: 'Conversational SPM workflow: explain a recommended mitigation path, compare alternatives, and approve or reject.'
    },
    {
      label: 'Operations Orchestration Assistant',
      url: shotUrl('UI/1. Business Operations/AI Assistants/03. Operations Orchestration Assistant.png'),
      caption: 'Foundry orchestrator that chains the Data Agent + Copilot to triage a shortage end-to-end and draft escalations.'
    },
    {
      label: 'Agent Prompt Lab — Samples',
      url: shotUrl('UI/1. Business Operations/AI Assistants/04.a. Agent Prompt Lab - Samples.png'),
      caption: 'Curated library of sample prompts per agent, sourced from the prompts catalog and tied to the underlying tool keys.'
    },
    {
      label: 'Agent Prompt Lab — Try in Chat',
      url: shotUrl('UI/1. Business Operations/AI Assistants/04.b. Agent Prompt Lab - Try in Chat.png'),
      caption: 'One-click launch of any sample prompt directly into the matching agent chat surface.'
    }
  ]
};

const SECTION_ADMIN: UserGuideSection = {
  heading: '3. Admin / IT Operations',
  intro:
    'The Admin / IT area exposes the data pipeline, feature engineering, model training, model performance, and the prediction outputs. It is the operations cockpit for the platform. This area is available to the admin, it_user, and app_owner roles.',
  screenshots: [
    {
      label: 'Admin / IT menu',
      url: shotUrl('UI/2. Admin IT Operations/01. Menu.png'),
      caption: 'Left-rail navigation for the Admin / IT area: Data Ingestion, Feature Engineering, Model Training, ML Performance, Predictions & Insights.'
    },
    {
      label: 'Data Ingestion',
      url: shotUrl('UI/2. Admin IT Operations/02. Data Ingestion.png'),
      caption: 'Ingestion pipeline status: source tables, last refresh time, row counts, and quality flags.'
    },
    {
      label: 'Feature Engineering',
      url: shotUrl('UI/2. Admin IT Operations/03.a. Feature Engineering.png'),
      caption: 'Feature-engineering view showing the derived feature set, encoders, and feature importance scores.'
    },
    {
      label: 'Feature Engineering — Selected Features',
      url: shotUrl('UI/2. Admin IT Operations/03.b. Feature Engineering - Selected Features.png'),
      caption: 'The features that survived selection and feed the trained models, with their importance and signal type.'
    },
    {
      label: 'Model Training',
      url: shotUrl('UI/2. Admin IT Operations/04. Model Training.png'),
      caption: 'Model training console: per-ensemble training metrics, run history, and registry version IDs.'
    },
    {
      label: 'ML Model Performance — Action Recommender',
      url: shotUrl('UI/2. Admin IT Operations/05.a. ML Model Performance - Action Recommender.png'),
      caption: 'Live accuracy, F1, and per-class metrics for the mitigation-path recommender (Path A/B/C/D).'
    },
    {
      label: 'ML Model Performance — Demand Forecaster',
      url: shotUrl('UI/2. Admin IT Operations/05.b. ML Model Performance - Demand Forecaster.png'),
      caption: 'MAE, R², and forecast-vs-actual curves for the demand-forecast ensemble.'
    },
    {
      label: 'ML Model Performance — Shortage Risk Calculator',
      url: shotUrl('UI/2. Admin IT Operations/05.c. ML Model Performance - Shortage Risk Calculator.png'),
      caption: 'Accuracy and F1 for the shortage-risk classifier, plus calibration curves per risk band.'
    },
    {
      label: 'Predictions and Insights',
      url: shotUrl('UI/2. Admin IT Operations/06. Predictions and Insights.png'),
      caption: 'Inventory of published predictions across risk, action, and forecast tables, with model version ID and write timestamps.'
    }
  ]
};

const SECTION_SYSTEM: UserGuideSection = {
  heading: '4. System Documentation',
  intro:
    'The System Documentation area exposes the technical architecture, the dataflow, the ML algorithm choices, the application URLs, and the underlying OneLake tables and ontology. This area is available to the admin, it_user, and app_owner roles.',
  screenshots: [
    {
      label: 'System Documentation menu',
      url: shotUrl('UI/3. System Design and Documentation/01. Menu.png'),
      caption: 'Left-rail navigation for the System Documentation area.'
    },
    {
      label: 'Architecture',
      url: shotUrl('UI/3. System Design and Documentation/02. Architecture.png'),
      caption: 'End-to-end architecture diagram: ingestion, OneLake, ML pipeline, agent layer, BI surface.'
    },
    {
      label: 'Solution Dataflow',
      url: shotUrl('UI/3. System Design and Documentation/03. Solution Dataflow.png'),
      caption: 'Numbered dataflow with the canonical order of operations from ingestion to feedback.'
    },
    {
      label: 'ML Algorithms',
      url: shotUrl('UI/3. System Design and Documentation/04. ML Algos.png'),
      caption: 'Algorithm comparison and selection rationale for each ML track.'
    },
    {
      label: 'Application URLs',
      url: shotUrl('UI/3. System Design and Documentation/05. App Urls.png'),
      caption: 'Quick links to the Fabric workspace, the API Swagger, and the GitHub README.'
    },
    {
      label: 'OneLake Tables',
      url: shotUrl('UI/3. System Design and Documentation/06. OneLake Tables.png'),
      caption: 'Browser over the source OneLake tables backing the solution, with schema and row counts.'
    },
    {
      label: 'ML Output Tables',
      url: shotUrl('UI/3. System Design and Documentation/07. ML Output Tables.png'),
      caption: 'The pred_* and ml_* output tables published by the ML pipeline.'
    },
    {
      label: 'OneLake Drill-through — Shortages',
      url: shotUrl('UI/3. System Design and Documentation/08. Drill through OneLake Table - Shortages.png'),
      caption: 'Row-level drill into the shortages table for ad-hoc validation.'
    },
    {
      label: 'Fabric Ontology Explorer',
      url: shotUrl('UI/3. System Design and Documentation/09.a. Fabric Ontology Explorer.png'),
      caption: 'Interactive Ontology Explorer showing entities, relationships, and the OneLake binding for each entity.'
    },
    {
      label: 'Fabric Ontology Explorer — Relationships',
      url: shotUrl('UI/3. System Design and Documentation/09.b. Fabric Ontology Explorer - Relationships.png'),
      caption: 'Relationships panel listing every directed relationship and its join keys.'
    },
    {
      label: 'Fabric Ontology Explorer — Entities & Attributes',
      url: shotUrl('UI/3. System Design and Documentation/09.c. Fabric Ontology Explorer - Entities and Attrs.png'),
      caption: 'Per-entity attribute catalog with ID columns, types, and descriptions.'
    }
  ]
};

const SECTION_FOUNDRY: UserGuideSection = {
  heading: '5. Microsoft Foundry — Agents',
  intro:
    'Three Foundry agents power the AI surface of the system. Each agent has its own purpose, its own toolset, and is invoked from the AI Assistants area of the application.',
  screenshots: [
    {
      label: 'Foundry Orchestrator Agent',
      url: shotUrl('Foundry Agents/01. Foundry Orchestrator Agent.png'),
      caption: 'Orchestration agent that chains tool calls across the Data Agent and Recommendation Copilot to triage shortages end-to-end.'
    },
    {
      label: 'Fabric Data Agent',
      url: shotUrl('Foundry Agents/02. Fabric Data Agent.png'),
      caption: 'Fabric Data Agent: natural-language querying of OneLake tables, ontology-grounded answers.'
    },
    {
      label: 'Chat Assistant Agent',
      url: shotUrl('Foundry Agents/03. Chat Assistant Agent.png'),
      caption: 'Recommendation Copilot chat agent: explains and ranks mitigation paths and captures SPM approval / rejection.'
    }
  ]
};

const SECTION_FABRIC: UserGuideSection = {
  heading: '6. Microsoft Fabric — Items & Ontology',
  intro:
    'The Fabric workspace hosts every persistent artifact of the solution: lakehouse, semantic model, dashboards, reports, and the ontology. The screenshots below show the workspace inventory and the ontology entities as they are defined inside Fabric.',
  screenshots: [
    {
      label: 'Fabric Items',
      url: shotUrl('Fabric/01. Fabric Items.png'),
      caption: 'Fabric workspace inventory: lakehouse, warehouse, semantic model, reports, and notebooks for the solution.'
    },
    {
      label: 'ShortageEvent — Ontology',
      url: shotUrl('Fabric IQ Ontology/ShortageEvent.png'),
      caption: 'ShortageEvent entity in the Fabric ontology. Root domain object that links materials, suppliers, POs, and machine configurations.'
    },
    {
      label: 'MaterialPlant — Ontology',
      url: shotUrl('Fabric IQ Ontology/MaterialPlant.png'),
      caption: 'MaterialPlant entity: the canonical material master at a plant, anchoring inventory, valuation, forecasts, and quality records.'
    },
    {
      label: 'MachineConfigHeader — Ontology',
      url: shotUrl('Fabric IQ Ontology/MachineConfigHeader.png'),
      caption: 'MachineConfigHeader entity: production configuration anchored to a sales order, parent for configuration items and milestones.'
    }
  ]
};

const ALL_SECTIONS: ReadonlyArray<UserGuideSection> = [
  SECTION_LOGIN,
  SECTION_BUSINESS,
  SECTION_ADMIN,
  SECTION_SYSTEM,
  SECTION_FOUNDRY,
  SECTION_FABRIC
];

@Injectable({ providedIn: 'root' })
export class UserGuideService {
  private readonly appConfigService = inject(AppConfigService);

  private get systemUrl(): string {
    const base = this.appConfigService.runtimeConfig?.network?.uiPublicBaseUrl ?? '';
    return base.endsWith('/') ? base : `${base}/`;
  }

  async generateAndDownload(): Promise<void> {
    const msLogoBytes = await this.fetchPngBytes(MICROSOFT_LOGO_URL);

    // Pre-fetch every screenshot in parallel.
    const flatShots = ALL_SECTIONS.flatMap((s) => s.screenshots);
    const imageBytes = await Promise.all(flatShots.map((s) => this.fetchPngBytes(s.url)));
    const bytesByUrl = new Map<string, Uint8Array | null>();
    flatShots.forEach((s, i) => bytesByUrl.set(s.url, imageBytes[i]));

    const docChildren: Array<Paragraph | Table> = [
      ...this.buildTitlePage(),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildLoginSection(bytesByUrl),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildSection(SECTION_BUSINESS, bytesByUrl, 2),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildSection(SECTION_ADMIN, bytesByUrl, 3),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildSection(SECTION_SYSTEM, bytesByUrl, 4),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildSection(SECTION_FOUNDRY, bytesByUrl, 5),
      new Paragraph({ children: [new PageBreak()] }),
      ...this.buildSection(SECTION_FABRIC, bytesByUrl, 6)
    ];

    const doc = new Document({
      creator: 'Fabric IQ User Guide Generator',
      title: 'Fabric IQ — User Guide',
      description: 'End-to-end user guide for the Part Shortages Intelligence System.',
      styles: {
        default: {
          document: { run: { font: 'Segoe UI', size: 22 } },
          heading1: {
            run: { font: 'Segoe UI', size: 36, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 320, after: 160 } }
          },
          heading2: {
            run: { font: 'Segoe UI', size: 28, bold: true, color: '1A3A5C' },
            paragraph: { spacing: { before: 280, after: 120 } }
          },
          heading3: {
            run: { font: 'Segoe UI', size: 22, bold: true, color: '0078D4' },
            paragraph: { spacing: { before: 180, after: 80 } }
          }
        }
      },
      sections: [
        {
          properties: {},
          headers: { default: new Header({ children: [this.buildHeaderParagraph(msLogoBytes)] }) },
          footers: {
            default: new Footer({
              children: [this.buildFooterMetaParagraph(), this.buildFooterPageNumberParagraph()]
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
  // Title + chrome
  // -----------------------------------------------------------------------

  private buildTitlePage(): Paragraph[] {
    const generatedAt = new Date().toUTCString();
    return [
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 2400, after: 240 },
        children: [new TextRun({ text: 'Fabric IQ', bold: true, size: 56, color: '1A3A5C' })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 120 },
        children: [new TextRun({ text: 'User Guide', bold: true, size: 44, color: '0078D4' })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 480 },
        children: [
          new TextRun({ text: 'Part Shortages Intelligence System', italics: true, size: 32, color: '5A7A9A' })
        ]
      }),
      this.titleMetaLine('Sections', '6 — Login, Business, Admin, System, Foundry, Fabric'),
      this.titleMetaLine('User roles', '4 — app_owner, admin, business_user, it_user'),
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

  private buildFooterMetaParagraph(): Paragraph {
    return new Paragraph({
      alignment: AlignmentType.CENTER,
      children: [
        new TextRun({ text: SYSTEM_NAME, color: '5A7A9A', size: 18 }),
        new TextRun({ text: '  ·  ', color: '5A7A9A', size: 18 }),
        new TextRun({ text: FOOTER_PREPARED_BY, italics: true, color: '5A7A9A', size: 18 })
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

  private buildLoginSection(bytesByUrl: Map<string, Uint8Array | null>): Array<Paragraph | Table> {
    const blocks: Array<Paragraph | Table> = [
      new Paragraph({ heading: HeadingLevel.HEADING_1, text: SECTION_LOGIN.heading }),
      new Paragraph({
        spacing: { after: 160 },
        children: [new TextRun({ text: SECTION_LOGIN.intro })]
      }),
      new Paragraph({ heading: HeadingLevel.HEADING_2, text: '1.1 Authentication Methods' })
    ];

    AUTH_METHODS.forEach((m) => {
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

    blocks.push(
      new Paragraph({ heading: HeadingLevel.HEADING_2, text: '1.2 Sign-In Screen' }),
      ...this.buildScreenshotBlock(SECTION_LOGIN.screenshots[0], bytesByUrl, 1)
    );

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
    blocks.push(this.buildRoleTable());

    return blocks;
  }

  private buildRoleTable(): Table {
    const headerRow = this.headerRow(['Role', 'Accessible sections', 'Persona']);
    const dataRows = ROLE_ROWS.map((r, idx) => this.dataRow([r.role, r.sections, r.persona], idx));
    return new Table({
      width: { size: 100, type: WidthType.PERCENTAGE },
      rows: [headerRow, ...dataRows],
      columnWidths: [1800, 3800, 4400]
    });
  }

  // -----------------------------------------------------------------------
  // Generic section renderer (sections 2..6)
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
    return [
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 80, after: 80 },
        children: [
          new ImageRun({
            ...this.imageBytesArg(bytes),
            transformation: { width, height }
          })
        ]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 240 },
        children: [
          new TextRun({
            text: `Figure ${figureIndex} — ${shot.caption}`,
            italics: true,
            color: '5A7A9A'
          })
        ]
      })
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
