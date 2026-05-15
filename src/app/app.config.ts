import { APP_INITIALIZER, ApplicationConfig } from '@angular/core';
import { provideRouter } from '@angular/router';
import { provideHttpClient } from '@angular/common/http';
import { provideIonicAngular } from '@ionic/angular/standalone';
import { routes } from './app.routes';
import { AppConfigService } from './services/app-config.service';

function loadRuntimeConfig(configService: AppConfigService): () => Promise<void> {
  return () => configService.load();
}

export const appConfig: ApplicationConfig = {
  providers: [
    provideRouter(routes),
    provideHttpClient(),
    provideIonicAngular(),
    {
      provide: APP_INITIALIZER,
      multi: true,
      useFactory: loadRuntimeConfig,
      deps: [AppConfigService]
    }
  ]
};
