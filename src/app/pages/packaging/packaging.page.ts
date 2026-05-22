import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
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
  sparklesOutline
} from 'ionicons/icons';
import { saveAs } from 'file-saver';
import JSZip from 'jszip';

import { AppConfigService } from '../../services/app-config.service';

interface AgentPackageDefinition {
  readonly id: string;
  readonly name: string;
  readonly toolKey: string;
  readonly icon: string;
  readonly description: string;
  readonly uiPath: string;
  readonly capabilities: ReadonlyArray<string>;
  readonly samplePrompts: ReadonlyArray<string>;
}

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
    samplePrompts: [
      'Summarize the top 10 at-risk parts this week and group by plant.',
      'Which suppliers have the worst on-time delivery rate over the last 30 days?',
      'List shortages for material 12345 across all plants and show severity bands.'
    ]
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
    samplePrompts: [
      'Recommend a mitigation path for shortage event SHE-00042 and explain why.',
      'Compare expediting the supplier vs pulling regional buffer stock for material 67890.',
      'Why was Path C recommended for this shortage? What features drove the decision?'
    ]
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
    samplePrompts: [
      'Triage shortage SHE-00012 end-to-end: query OneLake, recommend a path, draft an escalation email.',
      'For all critical shortages today, draft a daily ops briefing for the SPM team.',
      'Compare the mitigation path the copilot recommended vs the one the SPM approved last week.'
    ]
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
export class PackagingPage {
  private readonly appConfigService = inject(AppConfigService);

  protected readonly packageSteps: ReadonlyArray<string> = [
    'Build the web app: npm install then npm run build.',
    'Create agent package folder under dist and include manifest, icons, and prompt catalog.',
    'Zip package using PowerShell: tar.exe -acf fabric-iq-agent.zip .',
    'Open Teams Developer Portal, choose Apps, then Import app package.',
    'Validate bot and messaging extensions, then publish to your tenant catalog.'
  ];

  protected readonly packageFiles: ReadonlyArray<string> = [
    'manifest.json',
    'color.png',
    'outline.png',
    'prompts-catalog.json',
    'readme-agent-package.md'
  ];

  protected readonly agents: ReadonlyArray<AgentPackageDefinition> = AGENT_PACKAGES;

  protected readonly busyAgentId = signal<string | null>(null);
  protected readonly errorMessage = signal<string | null>(null);

  constructor() {
    addIcons({ cloudDownloadOutline, cubeOutline, documentTextOutline, layersOutline, sparklesOutline });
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

      const manifest = {
        schemaVersion: '1.0',
        packageId: `fabric-iq-${agent.id}`,
        packageName: agent.name,
        toolKey: agent.toolKey,
        description: agent.description,
        uiPath: agent.uiPath,
        endpoints: {
          api: apiBaseUrl,
          ui: uiBaseUrl,
          foundryProject: foundryEndpoint,
          agentChat: apiBaseUrl ? `${apiBaseUrl}/agents/${agent.toolKey}/chat` : ''
        },
        capabilities: agent.capabilities,
        generatedAtUtc
      };

      const promptsCatalog = {
        schemaVersion: '1.0',
        agentId: agent.id,
        agentName: agent.name,
        samples: agent.samplePrompts.map((prompt, idx) => ({
          id: `${agent.id}-sample-${idx + 1}`,
          prompt
        })),
        generatedAtUtc
      };

      const readme = this.buildReadme(agent, manifest);

      const zip = new JSZip();
      zip.file('manifest.json', JSON.stringify(manifest, null, 2));
      zip.file('prompts-catalog.json', JSON.stringify(promptsCatalog, null, 2));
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

  private buildReadme(agent: AgentPackageDefinition, manifest: Record<string, unknown>): string {
    const capabilities = agent.capabilities.map((c) => `- ${c}`).join('\n');
    const samples = agent.samplePrompts.map((p, idx) => `${idx + 1}. ${p}`).join('\n');
    return [
      `# ${agent.name} — Fabric IQ Agent Package`,
      '',
      agent.description,
      '',
      '## Identity',
      '',
      `- Package ID: \`fabric-iq-${agent.id}\``,
      `- Tool key: \`${agent.toolKey}\``,
      `- UI path: \`${agent.uiPath}\``,
      `- Generated: ${manifest['generatedAtUtc']}`,
      '',
      '## Capabilities',
      '',
      capabilities,
      '',
      '## Sample Prompts',
      '',
      samples,
      '',
      '## Package Contents',
      '',
      '- `manifest.json` — agent identity, endpoints, capabilities',
      '- `prompts-catalog.json` — sample prompt catalog',
      '- `readme-agent-package.md` — this document',
      '',
      '## Next Steps',
      '',
      '1. Review the manifest and confirm the endpoints match your tenant.',
      '2. Add Teams `color.png` (192x192) and `outline.png` (32x32) icons if publishing to Microsoft Teams.',
      '3. Re-zip and import the package via Teams Developer Portal -> Apps -> Import app package.',
      '4. Validate bot, messaging extension, and tenant distribution settings before publishing.'
    ].join('\n');
  }
}
