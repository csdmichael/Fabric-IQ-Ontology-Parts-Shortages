import { addIcons } from 'ionicons';
import {
  alertCircleOutline,
  analyticsOutline,
  arrowBackOutline,
  arrowForwardOutline,
  cloudDownloadOutline,
  closeCircleOutline,
  documentTextOutline,
  filterOutline,
  pieChartOutline,
  refreshOutline,
  shieldCheckmarkOutline,
  timeOutline
} from 'ionicons/icons';

/**
 * Icon registration is in a separate module to avoid the VS Code Ionic
 * extension occasionally duplicating addIcons() arguments inside component
 * files when it auto-formats imports.
 */
export function registerLoginAuditIcons(): void {
  addIcons({
    alertCircleOutline,
    analyticsOutline,
    arrowBackOutline,
    arrowForwardOutline,
    cloudDownloadOutline,
    closeCircleOutline,
    documentTextOutline,
    filterOutline,
    pieChartOutline,
    refreshOutline,
    shieldCheckmarkOutline,
    timeOutline
  });
}
