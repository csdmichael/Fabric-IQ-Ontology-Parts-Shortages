import { addIcons } from 'ionicons';
import {
  documentOutline,
  documentTextOutline,
  gridOutline
} from 'ionicons/icons';

let registered = false;

/**
 * Ensure the export-format-chip ion-icons (Excel/PDF/Word) are registered in
 * the @ionic/angular/standalone icon registry. Pages that render the
 * `.export-format-chip` markup must call this once (e.g. from the
 * constructor) to guarantee the glyphs paint even if the global registration
 * in `AppComponent` has not yet been instantiated at first render.
 */
export function registerExportChipIcons(): void {
  if (registered) {
    return;
  }
  addIcons({
    'grid-outline': gridOutline,
    'document-outline': documentOutline,
    'document-text-outline': documentTextOutline
  });
  registered = true;
}
