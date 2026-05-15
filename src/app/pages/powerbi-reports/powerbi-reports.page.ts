import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { IonButton, IonCard, IonCardContent, IonCardHeader, IonCardTitle, IonContent, IonGrid, IonCol, IonRow } from '@ionic/angular/standalone';
import { PipelineJourneyService, PowerBiAsset } from '../../services/pipeline-journey.service';

@Component({
  selector: 'app-powerbi-reports-page',
  standalone: true,
  imports: [CommonModule, IonContent, IonGrid, IonRow, IonCol, IonCard, IonCardHeader, IonCardTitle, IonCardContent, IonButton],
  templateUrl: './powerbi-reports.page.html',
  styleUrl: './powerbi-reports.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class PowerBiReportsPage {
  private readonly pipelineService: PipelineJourneyService = inject(PipelineJourneyService);
  private readonly sanitizer: DomSanitizer = inject(DomSanitizer);

  protected readonly assets: ReadonlyArray<PowerBiAsset> = this.pipelineService.getPowerBiAssets();

  protected trustedEmbedUrl(url: string): SafeResourceUrl {
    return this.sanitizer.bypassSecurityTrustResourceUrl(url);
  }
}
