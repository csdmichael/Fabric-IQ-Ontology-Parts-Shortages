import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonItem,
  IonLabel,
  IonList,
  IonRow
} from '@ionic/angular/standalone';
import { addIcons } from 'ionicons';
import {
  cloudDownloadOutline,
  cubeOutline,
  documentTextOutline,
  layersOutline,
  sparklesOutline, archiveOutline } from 'ionicons/icons';
import { saveAs } from 'file-saver';
import JSZip from 'jszip';

import { AppConfigService } from '../../services/app-config.service';
import {
  AgentChatSuggestionKey,
  IntegrationDataService
} from '../../services/integration-data.service';

/**
 * Glyph drawn into both the 192x192 color icon and the 32x32 outline icon.
 * Each variant is a tiny dedicated function so the canvas paths stay crisp
 * at both sizes — Teams Dev Portal validates the exact pixel dimensions.
 */
type GlyphKind = 'layers' | 'sparkles' | 'cube';

// ---------------------------------------------------------------------------
// Azure Bot Service wiring. The same `foundry-privatevnet-bot` registration
// backs every Fabric IQ agent package — each agent is just a different
// `tool` value the bot's downstream Function App forwards to the API.
// `botId` MUST match `az bot show --query msaAppId` so Teams can bind the
// channel registration to the chat surface defined in this manifest.
// Keep these values in lock-step with scripts/build_agent_packages.py.
// ---------------------------------------------------------------------------
const BOT_APP_ID = '37a8fd15-4b3c-4289-9e8c-19b65120b844';
const BOT_NAME = 'foundry-privatevnet-bot';
const BOT_MESSAGING_ENDPOINT =
  'https://func-fdryvnetgw-bot-eastus.azurewebsites.net/api/messages';
const BOT_TENANT_ID = 'b158173c-91f6-4f99-b5e9-aa9bcb463863';
const BOT_FRAMEWORK_HOSTS: ReadonlyArray<string> = [
  'func-fdryvnetgw-bot-eastus.azurewebsites.net',
  'ai-gateway-apim-poc-my.azure-api.net',
  'directline.botframework.com',
  'smba.trafficmanager.net'
];

// Teams Developer Portal limits for commandLists. Keep in sync with
// _COMMAND_TITLE_MAX / _COMMAND_DESC_MAX / _COMMAND_LIST_MAX in
// scripts/build_agent_packages.py.
const COMMAND_TITLE_MAX = 32;
const COMMAND_DESC_MAX = 128;
const COMMAND_LIST_MAX = 10;

interface AgentPackageDefinition {
  readonly id: AgentChatSuggestionKey;
  readonly name: string;
  readonly toolKey: string;
  readonly icon: string;
  readonly description: string;
  readonly uiPath: string;
  readonly capabilities: ReadonlyArray<string>;
  /** Sample prompts. Loaded at runtime from agent-chat-suggestions.json. */
  readonly samplePrompts: ReadonlyArray<string>;
  /**
   * Stable Teams app GUID. Teams Developer Portal rejects packages whose
   * manifest `id` is not a plain v4 GUID and treats a changed id as a new
   * app on re-import, so these MUST stay stable per agent. Regenerate only
   * if the agent is permanently retired.
   */
  readonly teamsAppId: string;
  /** Accent colour used both in the manifest and the color icon background. */
  readonly accentColor: string;
  /** Which glyph to draw on the icons. */
  readonly glyph: GlyphKind;
}

/**
 * Static metadata for each downloadable agent package. The samplePrompts
 * field is populated at runtime from the agent-chat-suggestions.json asset
 * (see PackagingPage.ngOnInit) so that prompt copy can be edited without
 * recompiling the application.
 */
const AGENT_PACKAGES: ReadonlyArray<AgentPackageDefinition> = [
  {
    id: 'fabric-data-agent',
    name: 'Fabric Data Agent',
    toolKey: 'fabric-data-agent',
    icon: 'layers-outline',
    description:
      'Natural-language OneLake querying, shortage summarization, and ontology-aware briefings powered by Microsoft Fabric AI Skills.',
    uiPath: '/fabric-data-agent',
    capabilities: [
      'OneLake table querying via Fabric Data Agent',
      'Ontology-grounded answers (entities + relationships)',
      'Direct launch link to the Power BI AI Skill workspace'
    ],
    samplePrompts: [],
    teamsAppId: '22d4efa5-fd9f-47ad-860e-67cc1254c852',
    accentColor: '#117865',
    glyph: 'layers'
  },
  {
    id: 'recommendation-copilot',
    name: 'Recommendation Copilot',
    toolKey: 'chat-assistant',
    icon: 'sparkles-outline',
    description:
      'AI-ranked mitigation actions with a conversational SPM approval workflow and a closed feedback loop into the retraining pipeline.',
    uiPath: '/recommendation-copilot',
    capabilities: [
      'Mitigation action ranking (Path A/B/C/D)',
      'SPM approve / reject with reason capture',
      'Feedback writeback to OneLake for retraining'
    ],
    samplePrompts: [],
    teamsAppId: '22143d40-269d-4fba-b7e9-39397a546f1c',
    accentColor: '#5B2D8F',
    glyph: 'sparkles'
  },
  {
    id: 'foundry-orchestrator',
    name: 'Foundry Orchestration Agent',
    toolKey: 'foundry-orchestrator',
    icon: 'cube-outline',
    description:
      'Multi-step shortage response, escalation drafting, and mitigation path comparison orchestrated across Foundry tools.',
    uiPath: '/ai-agents',
    capabilities: [
      'Multi-step shortage triage workflow',
      'Escalation email/Teams message drafting',
      'Cross-agent context handoff (Fabric Data Agent + Copilot)'
    ],
    samplePrompts: [],
    teamsAppId: '2b489310-da29-4b53-a5a6-32347d6e78ce',
    accentColor: '#0078D4',
    glyph: 'cube'
  }
];

@Component({
  selector: 'app-packaging-page',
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
    IonCardContent,
    IonList,
    IonItem,
    IonLabel,
    IonButton,
    IonIcon,
    IonBadge,
    IonChip
  ],
  templateUrl: './packaging.page.html',
  styleUrl: './packaging.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PackagingPage implements OnInit {
  private readonly appConfigService = inject(AppConfigService);
  private readonly integrationDataService = inject(IntegrationDataService);

  protected readonly packageSteps: ReadonlyArray<string> = [
    'Click Download zip on the agent card below. The browser builds a Teams-compliant package with a v1.17 manifest (incl. bots[] wired to foundry-privatevnet-bot), a 192x192 color icon, a 32x32 outline icon, and the full prompt-lab catalog — no extra tooling required.',
    'Open Teams Developer Portal (dev.teams.microsoft.com), choose Apps, then Import app package and select the downloaded zip.',
    'Confirm the auto-imported manifest id (GUID), name, description, accent color, and that the bot App Id matches your tenant\'s foundry-privatevnet-bot registration.',
    'Click Preview in Teams to start a 1:1 multi-turn conversation, or Publish to your org catalog when ready.',
    'Optional: install the same zip into Microsoft 365 Copilot via Copilot Studio → Import to surface the agent as a Declarative Agent.'
  ];

  protected readonly packageFiles: ReadonlyArray<string> = [
    'manifest.json (Teams app manifest v1.17, plain-GUID id, bots[] wired)',
    'color.png (192x192 color icon)',
    'outline.png (32x32 transparent outline icon)',
    'prompts-catalog.json (full prompt-lab catalog — categorised samples)',
    'fabric-iq-metadata.json (Foundry endpoints + bot identity side-car)',
    'readme-agent-package.md (operator notes)'
  ];

  /**
   * Reactive agent list. Starts with the static metadata (empty samplePrompts)
   * and is replaced once the agent-chat-suggestions.json catalog has loaded.
   */
  protected readonly agents = signal<ReadonlyArray<AgentPackageDefinition>>(AGENT_PACKAGES);

  protected readonly busyAgentId = signal<string | null>(null);
  protected readonly errorMessage = signal<string | null>(null);

  constructor() {
    addIcons({cloudDownloadOutline,archiveOutline,cubeOutline,documentTextOutline,layersOutline,sparklesOutline});
  }

  async ngOnInit(): Promise<void> {
    // Combine two prompt sources so the packaging zip is rich whether or
    // not the operator has populated agent-chat-suggestions.json:
    //   1. packagingSamples (user-curated per-agent suggestions, may be empty)
    //   2. fabric-agent-prompts.json (the full prompt-lab catalog — 25+ prompts)
    // We always include all flattened prompt-lab entries; per-agent
    // packagingSamples are prepended to keep curated phrasing on top.
    const [suggestions, promptLab] = await Promise.all([
      this.integrationDataService.getAgentChatSuggestions(),
      this.integrationDataService.getDataAgentPrompts()
    ]);
    const flatPromptLab: ReadonlyArray<string> = (promptLab ?? [])
      .flatMap((group) => group?.prompts ?? [])
      .map((p) => (typeof p === 'string' ? p.trim() : ''))
      .filter((p) => p.length > 0);
    this.agents.set(
      AGENT_PACKAGES.map((agent) => {
        const curated = suggestions.packagingSamples[agent.id] ?? [];
        const merged: string[] = [];
        for (const prompt of [...curated, ...flatPromptLab]) {
          if (!merged.includes(prompt)) {
            merged.push(prompt);
          }
        }
        return { ...agent, samplePrompts: merged };
      })
    );
  }

  protected async downloadAgent(agent: AgentPackageDefinition): Promise<void> {
    if (this.busyAgentId() !== null) {
      return;
    }
    this.busyAgentId.set(agent.id);
    this.errorMessage.set(null);
    try {
      const cfg = this.appConfigService.runtimeConfig;
      const apiBaseUrl = cfg?.auth?.apiBaseUrl ?? '';
      const uiBaseUrl = cfg?.network?.uiPublicBaseUrl ?? '';
      const foundryEndpoint = cfg?.aiAgent?.foundryProjectEndpoint ?? '';
      const generatedAtUtc = new Date().toISOString();
      // Teams package version must be semver — embed a date-derived patch so
      // each re-export bumps the version cleanly and the Dev Portal "Update"
      // flow accepts the new zip without a manual edit.
      const versionStamp = generatedAtUtc.slice(0, 10).replace(/-/g, ''); // YYYYMMDD
      const teamsVersion = `1.0.${parseInt(versionStamp, 10) % 100000}`;

      // ---------------------------------------------------------------------
      // Teams app manifest (schema v1.17). This is the file Teams Developer
      // Portal validates on import — every required key must be present and
      // `id` MUST be a plain v4 GUID, not a slug. Previous versions emitted
      // a custom `schemaVersion`/`packageId` shape which triggered the
      // "manifest product ID could not be parsed" + missing "manifestVersion"
      // import errors.
      // ---------------------------------------------------------------------
      const websiteUrl = uiBaseUrl || 'https://example.com';
      const teamsManifest: Record<string, unknown> = {
        $schema:
          'https://developer.microsoft.com/en-us/json-schemas/teams/v1.17/MicrosoftTeams.schema.json',
        manifestVersion: '1.17',
        version: teamsVersion,
        id: agent.teamsAppId,
        developer: {
          name: 'Fabric IQ',
          websiteUrl,
          privacyUrl: `${websiteUrl.replace(/\/+$/, '')}/privacy`,
          termsOfUseUrl: `${websiteUrl.replace(/\/+$/, '')}/terms`
        },
        name: {
          short: agent.name.length <= 30 ? agent.name : agent.name.slice(0, 30),
          full: `Fabric IQ — ${agent.name}`
        },
        description: {
          short:
            agent.description.length <= 80
              ? agent.description
              : `${agent.description.slice(0, 77)}...`,
          full: agent.description
        },
        icons: {
          color: 'color.png',
          outline: 'outline.png'
        },
        accentColor: agent.accentColor,
        // Static tab pointing at the matching agent console in the SPA.
        // Personal scope so the agent shows up in the user's Teams sidebar
        // without requiring a team/channel install.
        staticTabs: uiBaseUrl
          ? [
              {
                entityId: `fabric-iq-${agent.id}`,
                name: agent.name,
                contentUrl: `${uiBaseUrl.replace(/\/+$/, '')}${agent.uiPath}`,
                websiteUrl: `${uiBaseUrl.replace(/\/+$/, '')}${agent.uiPath}`,
                scopes: ['personal']
              }
            ]
          : [],
        // Bot Framework wiring. `botId` binds this Teams app to the Azure
        // Bot channel registration (`foundry-privatevnet-bot`) so users get
        // a 1:1 conversation surface with persistent multi-turn context.
        // commandLists surface the first 10 sample prompts as quick-pick
        // buttons in the Teams compose box.
        bots: [this.buildBotEntry(agent.samplePrompts)],
        permissions: ['identity', 'messageTeamMembers'],
        validDomains: this.collectValidDomains(uiBaseUrl, apiBaseUrl, foundryEndpoint)
      };

      // Non-Teams metadata kept side-car so operators still have the runtime
      // endpoints / tool key in one place when wiring the M365 Copilot side.
      const fabricIqMetadata = {
        schemaVersion: '1.0',
        packageId: `fabric-iq-${agent.id}`,
        toolKey: agent.toolKey,
        foundryAgentName: agent.toolKey,
        endpoints: {
          api: apiBaseUrl,
          ui: uiBaseUrl,
          foundryProject: foundryEndpoint,
          // Same Foundry persistent agent backs the UI consoles AND any
          // Teams / M365 Copilot package built from this manifest — the
          // API routes `/agents/chat` through the threads/runs API for the
          // agent named by `tool`, so behaviour is identical across
          // surfaces.
          agentChat: apiBaseUrl ? `${apiBaseUrl}/agents/chat` : '',
          agentChatRequest: {
            method: 'POST',
            body: {
              tool: agent.toolKey,
              prompt: '<user prompt>',
              authMode: 'managed-identity'
            }
          }
        },
        botFramework: {
          // Operator side-car: bot wiring used by the Teams manifest. Lets
          // the IT admin reconcile what's in the zip with the channel
          // registration in the Azure portal without re-unpacking.
          botId: BOT_APP_ID,
          botName: BOT_NAME,
          messagingEndpoint: BOT_MESSAGING_ENDPOINT,
          channels: ['msteams', 'directline'],
          tenantId: BOT_TENANT_ID
        },
        capabilities: agent.capabilities,
        generatedAtUtc
      };

      const promptsCatalog = {
        schemaVersion: '1.0',
        agentId: agent.id,
        agentName: agent.name,
        samples: agent.samplePrompts.map((prompt, idx) => ({
          id: `${agent.id}-sample-${String(idx + 1).padStart(3, '0')}`,
          prompt
        })),
        generatedAtUtc
      };

      const readme = this.buildReadme(agent, teamsManifest, fabricIqMetadata);

      // Render the two PNG icons in the browser. Teams Dev Portal hard-checks
      // pixel dimensions (192x192 color, 32x32 outline) and rejects anything
      // that isn't a valid PNG, so we ship real raster bytes — not SVG and
      // not placeholder transparent files.
      const [colorIcon, outlineIcon] = await Promise.all([
        this.renderColorIcon(agent.accentColor, agent.glyph),
        this.renderOutlineIcon(agent.glyph)
      ]);

      const zip = new JSZip();
      zip.file('manifest.json', JSON.stringify(teamsManifest, null, 2));
      zip.file('color.png', colorIcon);
      zip.file('outline.png', outlineIcon);
      zip.file('prompts-catalog.json', JSON.stringify(promptsCatalog, null, 2));
      zip.file('fabric-iq-metadata.json', JSON.stringify(fabricIqMetadata, null, 2));
      zip.file('readme-agent-package.md', readme);

      const blob = await zip.generateAsync({ type: 'blob' });
      const stamp = generatedAtUtc.replace(/[:.]/g, '-').slice(0, 19);
      saveAs(blob, `fabric-iq-${agent.id}-${stamp}.zip`);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      this.errorMessage.set(`Failed to build package for ${agent.name}: ${message}`);
    } finally {
      this.busyAgentId.set(null);
    }
  }

  /**
   * Collect unique HTTPS hostnames from the runtime URLs so the Teams
   * manifest `validDomains` block lets the static tab actually load the
   * agent console without the Teams iframe blocking it. Bot Framework
   * hosts are always appended so the bot/DirectLine/APIM hops aren't
   * sandbox-blocked when Teams brokers the chat surface.
   */
  private collectValidDomains(...urls: ReadonlyArray<string>): ReadonlyArray<string> {
    const hosts = new Set<string>();
    for (const url of urls) {
      if (!url) {
        continue;
      }
      try {
        const parsed = new URL(url);
        if (parsed.hostname && parsed.protocol === 'https:') {
          hosts.add(parsed.hostname);
        }
      } catch {
        // Ignore non-URL config values.
      }
    }
    for (const host of BOT_FRAMEWORK_HOSTS) {
      hosts.add(host);
    }
    return Array.from(hosts);
  }

  /**
   * Build the Teams manifest `bots[0]` entry, wiring the shared Fabric IQ
   * bot registration and the per-agent command list. commandLists surface
   * the first 10 sample prompts as quick-pick buttons in the Teams compose
   * box — titles are clipped to 32 chars and descriptions to 128 chars per
   * the v1.17 manifest schema.
   */
  private buildBotEntry(
    samplePrompts: ReadonlyArray<string>
  ): Record<string, unknown> {
    const commands = samplePrompts
      .slice(0, COMMAND_LIST_MAX)
      .map((prompt) => ({
        title: this.shortenCommandTitle(prompt),
        description: this.shortenCommandDescription(prompt)
      }));
    const entry: Record<string, unknown> = {
      botId: BOT_APP_ID,
      scopes: ['personal', 'team', 'groupChat'],
      supportsFiles: false,
      isNotificationOnly: false,
      supportsCalling: false,
      supportsVideo: false
    };
    if (commands.length > 0) {
      entry['commandLists'] = [
        {
          scopes: ['personal', 'team', 'groupChat'],
          commands
        }
      ];
    }
    return entry;
  }

  /** Derive a snappy Teams suggestion-button label from a long prompt. */
  private shortenCommandTitle(prompt: string): string {
    let text = (prompt ?? '').trim();
    // Strip the long boilerplate prefix shared by most catalog prompts.
    // Matches "For ENTITY, return a markdown table with columns ",
    //         "Return a markdown table with columns ",
    //         "List the ", "Predict the ", or bare "For ".
    const boilerplate = /^(?:For [^,]+,\s*return a markdown table with columns\s+|For [^,]+,\s*return\s+|Return a markdown table with columns\s+|List the\s+|Predict the\s+)/i;
    text = text.replace(boilerplate, '');
    for (const sep of [
      ' — ',
      ' - ',
      ' as a markdown table',
      ' for the ',
      ' for ',
      ' summarising ',
      ' showing ',
      '. '
    ]) {
      const idx = text.indexOf(sep);
      if (idx > 0 && idx <= COMMAND_TITLE_MAX) {
        text = text.slice(0, idx);
        break;
      }
    }
    if (text.length > COMMAND_TITLE_MAX) {
      let clipped = text.slice(0, COMMAND_TITLE_MAX);
      const space = clipped.lastIndexOf(' ');
      if (space >= 12) {
        clipped = clipped.slice(0, space);
      }
      text = clipped.replace(/[ ,;:|]+$/, '') + '…';
    }
    return text;
  }

  private shortenCommandDescription(prompt: string): string {
    const text = (prompt ?? '').trim();
    if (text.length <= COMMAND_DESC_MAX) {
      return text;
    }
    return text.slice(0, COMMAND_DESC_MAX - 1).trimEnd() + '…';
  }

  /** Render the 192x192 color icon to a PNG Blob. */
  private async renderColorIcon(accentHex: string, glyph: GlyphKind): Promise<Blob> {
    const size = 192;
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      throw new Error('Canvas 2D context unavailable in this browser.');
    }

    // Rounded-square brand tile, no transparency. Teams renders color.png
    // against a chrome background so a solid fill reads cleaner than a
    // gradient.
    const radius = 32;
    ctx.fillStyle = accentHex;
    this.roundedRectPath(ctx, 0, 0, size, size, radius);
    ctx.fill();

    // Subtle inner highlight so the tile doesn't look flat on dark themes.
    ctx.fillStyle = 'rgba(255,255,255,0.08)';
    this.roundedRectPath(ctx, 6, 6, size - 12, (size - 12) / 2, radius - 4);
    ctx.fill();

    ctx.strokeStyle = '#ffffff';
    ctx.fillStyle = '#ffffff';
    ctx.lineWidth = 10;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    this.drawGlyph(ctx, glyph, size, /*outlineOnly*/ false);

    return await this.canvasToPng(canvas);
  }

  /** Render the 32x32 transparent outline icon to a PNG Blob. */
  private async renderOutlineIcon(glyph: GlyphKind): Promise<Blob> {
    const size = 32;
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      throw new Error('Canvas 2D context unavailable in this browser.');
    }

    // Outline icons must be white-on-transparent per Teams spec — Teams
    // re-tints them based on theme.
    ctx.clearRect(0, 0, size, size);
    ctx.strokeStyle = '#ffffff';
    ctx.fillStyle = '#ffffff';
    ctx.lineWidth = 2;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    this.drawGlyph(ctx, glyph, size, /*outlineOnly*/ true);

    return await this.canvasToPng(canvas);
  }

  /**
   * Render the agent-specific glyph centered in a `size x size` square. The
   * three glyphs map 1:1 to the same Ionicons used on the agent cards so
   * the Teams icons feel visually consistent with the in-app UI.
   */
  private drawGlyph(
    ctx: CanvasRenderingContext2D,
    glyph: GlyphKind,
    size: number,
    outlineOnly: boolean
  ): void {
    const cx = size / 2;
    const cy = size / 2;
    // Scale the glyph relative to canvas size so the same primitives work
    // for both 192px and 32px icons.
    const unit = size / 12;

    switch (glyph) {
      case 'layers': {
        // Three stacked parallelograms suggesting Lakehouse layers.
        const w = unit * 6;
        const h = unit * 1.3;
        const gap = unit * 0.9;
        for (let i = -1; i <= 1; i += 1) {
          const yTop = cy + i * (h + gap) - h / 2;
          ctx.beginPath();
          ctx.moveTo(cx - w / 2 + unit, yTop);
          ctx.lineTo(cx + w / 2, yTop + h / 2);
          ctx.lineTo(cx + w / 2 - unit, yTop + h);
          ctx.lineTo(cx - w / 2, yTop + h / 2);
          ctx.closePath();
          if (outlineOnly) {
            ctx.stroke();
          } else {
            ctx.fill();
          }
        }
        return;
      }

      case 'sparkles': {
        // One large 4-point star with two small accent stars — same idea as
        // the Ionic sparkles glyph.
        this.drawStar(ctx, cx, cy, unit * 4.2, unit * 1.4, outlineOnly);
        this.drawStar(ctx, cx + unit * 3.5, cy - unit * 3.0, unit * 1.6, unit * 0.55, outlineOnly);
        this.drawStar(ctx, cx - unit * 3.2, cy + unit * 3.0, unit * 1.4, unit * 0.5, outlineOnly);
        return;
      }

      case 'cube': {
        // Isometric cube — front, top, right faces.
        const s = unit * 4;
        const dx = s * 0.55;
        const dy = s * 0.32;
        const x = cx - s / 2;
        const y = cy - s / 2 + dy / 2;
        // Front face
        ctx.beginPath();
        ctx.rect(x, y, s, s);
        if (outlineOnly) {
          ctx.stroke();
        } else {
          ctx.fill();
        }
        // Top face (parallelogram)
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + dx, y - dy);
        ctx.lineTo(x + s + dx, y - dy);
        ctx.lineTo(x + s, y);
        ctx.closePath();
        if (outlineOnly) {
          ctx.stroke();
        } else {
          ctx.fill();
        }
        // Right face (parallelogram)
        ctx.beginPath();
        ctx.moveTo(x + s, y);
        ctx.lineTo(x + s + dx, y - dy);
        ctx.lineTo(x + s + dx, y + s - dy);
        ctx.lineTo(x + s, y + s);
        ctx.closePath();
        if (outlineOnly) {
          ctx.stroke();
        } else {
          ctx.fill();
        }
        return;
      }
    }
  }

  private drawStar(
    ctx: CanvasRenderingContext2D,
    cx: number,
    cy: number,
    outerRadius: number,
    innerRadius: number,
    outlineOnly: boolean
  ): void {
    const points = 4;
    ctx.beginPath();
    for (let i = 0; i < points * 2; i += 1) {
      const r = i % 2 === 0 ? outerRadius : innerRadius;
      const angle = (Math.PI / points) * i - Math.PI / 2;
      const px = cx + Math.cos(angle) * r;
      const py = cy + Math.sin(angle) * r;
      if (i === 0) {
        ctx.moveTo(px, py);
      } else {
        ctx.lineTo(px, py);
      }
    }
    ctx.closePath();
    if (outlineOnly) {
      ctx.stroke();
    } else {
      ctx.fill();
    }
  }

  private roundedRectPath(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    r: number
  ): void {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  private canvasToPng(canvas: HTMLCanvasElement): Promise<Blob> {
    return new Promise<Blob>((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (blob) {
          resolve(blob);
        } else {
          reject(new Error('Canvas toBlob returned null — PNG encoding failed.'));
        }
      }, 'image/png');
    });
  }

  private buildReadme(
    agent: AgentPackageDefinition,
    teamsManifest: Record<string, unknown>,
    metadata: Record<string, unknown>
  ): string {
    const capabilities = agent.capabilities.map((c) => `- ${c}`).join('\n');
    const samples = agent.samplePrompts.map((p, idx) => `${idx + 1}. ${p}`).join('\n');
    const endpoints = (metadata['endpoints'] as Record<string, unknown> | undefined) ?? {};
    const botMeta = (metadata['botFramework'] as Record<string, unknown> | undefined) ?? {};
    const bots = (teamsManifest['bots'] as ReadonlyArray<Record<string, unknown>>) ?? [];
    const commandLists =
      bots.length > 0
        ? ((bots[0]['commandLists'] as ReadonlyArray<Record<string, unknown>>) ?? [])
        : [];
    const commands =
      commandLists.length > 0
        ? ((commandLists[0]['commands'] as ReadonlyArray<unknown>) ?? [])
        : [];
    return [
      `# ${agent.name} — Fabric IQ Agent Package`,
      '',
      agent.description,
      '',
      '## Identity',
      '',
      `- Teams app id (GUID): \`${teamsManifest['id']}\``,
      `- Teams manifest version: \`${teamsManifest['manifestVersion']}\``,
      `- Teams package version: \`${teamsManifest['version']}\``,
      `- Tool key: \`${agent.toolKey}\``,
      `- UI path: \`${agent.uiPath}\``,
      `- Generated: ${metadata['generatedAtUtc']}`,
      '',
      '## Capabilities',
      '',
      capabilities,
      '',
      '## Bot Service Wiring',
      '',
      `- Azure Bot registration: \`${botMeta['botName'] ?? '<bot-name>'}\``,
      `- Bot MSA App Id (manifest \`bots[0].botId\`): \`${botMeta['botId'] ?? '<bot-app-id>'}\``,
      `- Messaging endpoint: \`${botMeta['messagingEndpoint'] ?? '<bot-messaging-endpoint>'}\``,
      `- Channels published: msteams + directline`,
      `- Multi-turn: yes (Teams conversation thread persists per user)`,
      `- Suggestion buttons surfaced in Teams: ${commands.length} (from prompts-catalog.json)`,
      '',
      'Teams ties the chat surface to the bot via `bots[].botId`. The same Azure Bot',
      'registration backs all three Fabric IQ agent packages — what differs is the',
      '`toolKey` value the bot\'s downstream Function App forwards to the API:',
      `\`${agent.toolKey}\` for this package.`,
      '',
      '## Sample Prompts',
      '',
      samples,
      '',
      '## Package Contents',
      '',
      '- `manifest.json` — Teams app manifest (schema v1.17, plain-GUID id, bots[] wired)',
      '- `color.png` — 192x192 color icon',
      '- `outline.png` — 32x32 transparent outline icon',
      '- `prompts-catalog.json` — full prompt-lab catalog (categories + prompts)',
      '- `fabric-iq-metadata.json` — Foundry endpoints + bot identity (operator side-car)',
      '- `readme-agent-package.md` — this document',
      '',
      '## How to import into Teams',
      '',
      '1. Open https://dev.teams.microsoft.com (Teams Developer Portal).',
      '2. Apps → Import app package → select this zip.',
      '3. Confirm name, description, accent color, static tab URL, and that the',
      '   bot App Id matches your tenant\'s `foundry-privatevnet-bot` registration.',
      '4. Click **Preview in Teams** to start a 1:1 multi-turn conversation.',
      '5. Publish to your tenant org catalog when ready.',
      '',
      '## Agent Parity (UI / Teams / M365 Copilot)',
      '',
      'The Fabric IQ API routes `POST /agents/chat` through the persistent Foundry',
      `agent named \`${agent.toolKey}\` using the Foundry threads/runs API. The same`,
      'agent definition (instructions + attached Microsoft Fabric data agent tool)',
      'serves the Fabric IQ UI consoles, the Teams bot, and any M365 Copilot',
      'connector built from this manifest, so answers stay identical across surfaces.',
      '',
      'Example request body the Teams bot or M365 Copilot connector must send:',
      '',
      '```json',
      JSON.stringify({ tool: agent.toolKey, prompt: '<user prompt>', authMode: 'managed-identity' }, null, 2),
      '```',
      '',
      `Wire your bot/connector to call \`${endpoints['agentChat'] ?? '<api>/agents/chat'}\` with that body.`
    ].join('\n');
  }
}
