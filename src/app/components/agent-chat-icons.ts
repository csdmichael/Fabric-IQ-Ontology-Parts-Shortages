import { addIcons } from 'ionicons';
import * as ionIcons from 'ionicons/icons';

/**
 * Centralized icon registration for the agent surfaces (floating chat + inline
 * console). Registers icons under their kebab-case names so templates can use
 * the standard `<ion-icon name="copy-outline">` syntax.
 *
 * NOTE: this lives in its own file (no @Component decorator) to avoid an
 * Ionic VS Code extension auto-formatter that rewrites addIcons calls inside
 * component constructors and introduces duplicate object keys on save.
 */
let registered = false;

export function registerAgentChatIcons(): void {
  if (registered) {
    return;
  }
  registered = true;
  addIcons({
    'chatbubbles-outline': ionIcons.chatbubblesOutline,
    'close-outline': ionIcons.closeOutline,
    'copy-outline': ionIcons.copyOutline,
    'finger-print-outline': ionIcons.fingerPrintOutline,
    'send-outline': ionIcons.sendOutline,
    'server-outline': ionIcons.serverOutline,
    'sparkles-outline': ionIcons.sparklesOutline,
    'thumbs-down-outline': ionIcons.thumbsDownOutline,
    'thumbs-up-outline': ionIcons.thumbsUpOutline,
    'trash-outline': ionIcons.trashOutline
  });
}
