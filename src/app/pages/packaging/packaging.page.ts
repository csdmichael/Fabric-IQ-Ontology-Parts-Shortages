import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component } from '@angular/core';
import {
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardTitle,
  IonContent,
  IonGrid,
  IonRow,
  IonCol,
  IonItem,
  IonLabel,
  IonList
} from '@ionic/angular/standalone';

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
    IonLabel
  ],
  templateUrl: './packaging.page.html',
  styleUrl: './packaging.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PackagingPage {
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
}
