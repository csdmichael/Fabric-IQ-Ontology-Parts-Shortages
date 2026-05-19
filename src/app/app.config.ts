import { APP_INITIALIZER, ApplicationConfig } from '@angular/core';
import { provideRouter } from '@angular/router';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { provideIonicAngular } from '@ionic/angular/standalone';
import { routes } from './app.routes';
import { AppConfigService } from './services/app-config.service';
import { authInterceptor } from './services/auth.interceptor';

function loadRuntimeConfig(configService: AppConfigService): () => Promise<void> {
  return () => configService.load();
}

export const appConfig: ApplicationConfig = {
  providers: [
    provideRouter(routes),
    provideHttpClient(withInterceptors([authInterceptor])),
    provideIonicAngular(),
    {
      provide: APP_INITIALIZER,
      multi: true,
      useFactory: loadRuntimeConfig,
      deps: [AppConfigService]
    }
  ]
};
