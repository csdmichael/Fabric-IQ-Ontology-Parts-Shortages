import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  OnInit,
  inject
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  IonBadge,
  IonButton,
  IonCard,
  IonCardContent,
  IonCardHeader,
  IonCardSubtitle,
  IonCardTitle,
  IonChip,
  IonCol,
  IonContent,
  IonGrid,
  IonIcon,
  IonInput,
  IonLabel,
  IonPopover,
  IonProgressBar,
  IonRow,
  IonSegment,
  IonSegmentButton,
  IonText,
  ToastController
} from '@ionic/angular/standalone';
import {
  IntegrationDataService,
  OneLakeTableRelatedRowsResponse,
  OneLakeTableRowsResponse
} from '../../services/integration-data.service';
import { LoadingPanelComponent } from '../_shared/loading-panel.component';
import { getColumnDescription } from './column-descriptions';

/**
 * Logical descriptor for a related table that joins back to the active
 * master table. ``masterColumn`` is the column on the *master* row whose
 * value will be used to filter the related table on ``relatedColumn``.
 * ``hierarchyDepth`` controls the visual indent in the table tree so a
 * 3-level chain (header > item > detail) reads naturally.
 */
interface RelatedTableDescriptor {
  readonly tableName: string;
  readonly label: string;
  readonly relatedColumn: string;
  readonly masterColumn: string;
  readonly relationship: 'one-to-many' | 'many-to-one' | 'many-to-many';
  readonly hierarchyDepth: 0 | 1 | 2;
  readonly description: string;
}

/** A table inside a tab. Master tables are top-level entities (e.g. a
 *  supplier, a PO header, a shortage row). Related tables drill from a
 *  selected master row to its children/peers. */
interface ExplorerTable {
  readonly tableName: string;
  readonly label: string;
  readonly description: string;
  readonly isMaster: boolean;
  readonly hierarchyDepth: 0 | 1 | 2;
  /** Empty for masters; populated for detail tables so the UI can show the
   *  parent's pickable column inline. */
  readonly relatedTo?: { readonly masterTable: string; readonly relationship: 'one-to-many' | 'many-to-one' | 'many-to-many' };
}

interface ExplorerTab {
  readonly id: string;
  readonly label: string;
  readonly description: string;
  readonly icon: string;
  readonly tables: ReadonlyArray<ExplorerTable>;
  /** Drill-down rules keyed by master table name. Tells the page which
   *  tables to surface in the "Related rows" pane when a row in the
   *  master is selected, and which column to use for the filter. */
  readonly relationsByMaster: Readonly<Record<string, ReadonlyArray<RelatedTableDescriptor>>>;
}

/**
 * Tab definitions. Tables and joins are sourced from the actual OneLake
 * schema documented in [fabric/config/onelake-table-descriptions.json](fabric/config/onelake-table-descriptions.json)
 * and the join expressions used throughout
 * [api/onelake_queries.py](api/onelake_queries.py).
 */
const EXPLORER_TABS: ReadonlyArray<ExplorerTab> = [
  {
    id: 'shortages',
    label: 'Shortages & Procurement',
    description:
      'The shortage fact table and the procurement / quality bridges that feed supplier health and OTD.',
    icon: 'pulse-outline',
    tables: [
      { tableName: 'ecc.zspm_shortages', label: 'Shortages (zspm_shortages)', description: 'Per-shortage fact table — one row per material + plant + need date.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'scm.rpt_purchase_orders', label: 'Purchase order lines (rpt_purchase_orders)', description: 'PO lines used to compute supplier OTD.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'quality.rpt_nci_legacy', label: 'Non-conformance items (rpt_nci_legacy)', description: 'Quality incidents joined back via material number.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.ekko', label: 'PO header (ekko)', description: 'SAP PO document header — joins to zspm_shortages.ebeln.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'scm.rpt_purchase_orders', relationship: 'one-to-many' } }
    ],
    relationsByMaster: {
      'ecc.zspm_shortages': [
        { tableName: 'scm.rpt_purchase_orders', label: 'PO lines for this PO number', relatedColumn: 'po_number', masterColumn: 'ebeln', relationship: 'one-to-many', hierarchyDepth: 1, description: 'PO lines from rpt_purchase_orders matching this shortage\u2019s ebeln (po_number).' },
        { tableName: 'quality.rpt_nci_legacy', label: 'Open NCIs for this material', relatedColumn: 'part_number', masterColumn: 'matnr', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Quality non-conformance items matched on material / part number.' },
        { tableName: 'ecc.ekko', label: 'PO header (ekko)', relatedColumn: 'ebeln', masterColumn: 'ebeln', relationship: 'many-to-one', hierarchyDepth: 1, description: 'SAP PO document header for this shortage row.' },
        { tableName: 'ecc.marc', label: 'Material \u00d7 plant master (marc)', relatedColumn: 'matnr', masterColumn: 'matnr', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Plant-specific safety stock, MRP controller, buyer group.' },
        { tableName: 'ecc.mbew', label: 'On-hand valuation (mbew)', relatedColumn: 'matnr', masterColumn: 'matnr', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Current valuated stock for this material.' },
        { tableName: 'ecc.zmmforecast', label: 'Demand forecast (zmmforecast)', relatedColumn: 'matnr', masterColumn: 'matnr', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Consumption rate / forecast for this material.' }
      ],
      'scm.rpt_purchase_orders': [
        { tableName: 'ecc.zspm_shortages', label: 'Shortages tied to this PO', relatedColumn: 'ebeln', masterColumn: 'po_number', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Shortage rows whose ebeln matches this purchase order.' },
        { tableName: 'ecc.ekko', label: 'PO header (ekko)', relatedColumn: 'ebeln', masterColumn: 'po_number', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Header data for this PO document.' }
      ],
      'quality.rpt_nci_legacy': [
        { tableName: 'ecc.zspm_shortages', label: 'Shortages for this part', relatedColumn: 'matnr', masterColumn: 'part_number', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Shortage rows for the same material as this NCI.' }
      ]
    }
  },
  {
    id: 'production',
    label: 'Production Planning',
    description: 'Production order routing — header > item > detail and the supporting product / POM lookups.',
    icon: 'flask-outline',
    tables: [
      { tableName: 'ecc.zpp_lpr_mch_head', label: 'Machine header (zpp_lpr_mch_head)', description: 'Production order header keyed on knum.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.zpp_lpr_mch_item', label: 'Machine items (zpp_lpr_mch_item)', description: 'Production items for a header — many per knum.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'ecc.zpp_lpr_mch_head', relationship: 'one-to-many' } },
      { tableName: 'ecc.zpp_lpr_mch_detl', label: 'Machine details (zpp_lpr_mch_detl)', description: 'Milestone-level detail rows — many per knum.', isMaster: false, hierarchyDepth: 2, relatedTo: { masterTable: 'ecc.zpp_lpr_mch_head', relationship: 'one-to-many' } },
      { tableName: 'ecc.zpp_lpr_product', label: 'Product rollup (zpp_lpr_product)', description: 'Product lookup referenced from zpp_lpr_mch_item.product.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.zpp_lpr_pom', label: 'POM lookup (zpp_lpr_pom)', description: 'Production-order material description lookup.', isMaster: true, hierarchyDepth: 0 }
    ],
    relationsByMaster: {
      'ecc.zpp_lpr_mch_head': [
        { tableName: 'ecc.zpp_lpr_mch_item', label: 'Items in this order', relatedColumn: 'knum', masterColumn: 'knum', relationship: 'one-to-many', hierarchyDepth: 1, description: 'All production items for this header — typical 1:N.' },
        { tableName: 'ecc.zpp_lpr_mch_detl', label: 'Milestone detail rows', relatedColumn: 'knum', masterColumn: 'knum', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Detail / milestone rows for this header.' }
      ],
      'ecc.zpp_lpr_mch_item': [
        { tableName: 'ecc.zpp_lpr_pom', label: 'POM description', relatedColumn: 'pom', masterColumn: 'pom', relationship: 'many-to-one', hierarchyDepth: 1, description: 'POM lookup row for this item.' },
        { tableName: 'ecc.zpp_lpr_product', label: 'Product rollup', relatedColumn: 'product', masterColumn: 'product', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Product rollup for this item.' }
      ]
    }
  },
  {
    id: 'mrp',
    label: 'MRP & Reservations',
    description: 'MRP planning runs and dependent / sales demand that draw down on-hand stock.',
    icon: 'git-network-outline',
    tables: [
      { tableName: 'ecc.mdkp', label: 'MRP run header (mdkp)', description: 'One row per MRP run — snapshot metadata.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.mdtb', label: 'MRP run line items (mdtb)', description: 'Supply / demand elements produced by an MRP run.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'ecc.mdkp', relationship: 'one-to-many' } },
      { tableName: 'ecc.resb', label: 'Reservations (resb)', description: 'BOM allocations / dependent requirements by material.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.vbap', label: 'Sales order lines (vbap)', description: 'Downstream customer demand pulling stock.', isMaster: true, hierarchyDepth: 0 }
    ],
    relationsByMaster: {
      'ecc.mdkp': [
        { tableName: 'ecc.mdtb', label: 'MRP run line items', relatedColumn: 'dtnum', masterColumn: 'dtnum', relationship: 'one-to-many', hierarchyDepth: 1, description: 'All supply/demand rows produced by this MRP run.' }
      ],
      'ecc.resb': [
        { tableName: 'ecc.zspm_shortages', label: 'Shortages on this material', relatedColumn: 'matnr', masterColumn: 'matnr', relationship: 'many-to-many', hierarchyDepth: 1, description: 'Shortage rows for the same material as this reservation (many-to-many through matnr).' }
      ],
      'ecc.vbap': [
        { tableName: 'ecc.zspm_shortages', label: 'Shortages backing this sales order', relatedColumn: 'vbeln', masterColumn: 'vbeln', relationship: 'many-to-many', hierarchyDepth: 1, description: 'Shortage rows referencing this sales order (when populated).' }
      ]
    }
  },
  {
    id: 'master-data',
    label: 'Master Data',
    description: 'Supplier and engineering reference data.',
    icon: 'people-outline',
    tables: [
      { tableName: 'mdm.supplier', label: 'Supplier master (supplier)', description: 'Supplier master — business manager, SQAD lead, commodity head.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'ecc.zsupp_code_mstr', label: 'Supplier code lookup (zsupp_code_mstr)', description: 'Custom supplier code → description lookup.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'eng.zt_iplm_part_pr', label: 'Part / PR records (zt_iplm_part_pr)', description: 'Engineering part / problem-report mapping.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'eng.zt_iplm_problem_report', label: 'Problem reports (zt_iplm_problem_report)', description: 'Engineering problem reports.', isMaster: true, hierarchyDepth: 0 }
    ],
    relationsByMaster: {
      'mdm.supplier': [
        { tableName: 'ecc.zspm_shortages', label: 'Shortages from this supplier', relatedColumn: 'lifnr', masterColumn: 'supplier_code', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Shortages whose supplier code matches this master record.' },
        { tableName: 'scm.rpt_purchase_orders', label: 'PO lines from this supplier', relatedColumn: 'lifnr', masterColumn: 'supplier_code', relationship: 'one-to-many', hierarchyDepth: 1, description: 'PO lines whose lifnr matches this supplier master row.' }
      ],
      'eng.zt_iplm_part_pr': [
        { tableName: 'eng.zt_iplm_problem_report', label: 'Problem reports for this part', relatedColumn: 'name', masterColumn: 'pr_name', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Problem reports referenced by this part record.' }
      ]
    }
  },
  {
    id: 'ml-outputs',
    label: 'ML Outputs',
    description: 'Predictions and recommendations produced by the ML pipeline (dual-written to Lakehouse).',
    icon: 'sparkles-outline',
    tables: [
      { tableName: 'mlout.pred_shortage_insights', label: 'Shortage insights (pred_shortage_insights)', description: 'Composite rollup — risk + supplier + quality + recommendation per shortage.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlout.pred_shortage_risk', label: 'Shortage risk (pred_shortage_risk)', description: 'Risk scores by part × plant.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlout.pred_action_recommendation', label: 'Action recommendations (pred_action_recommendation)', description: 'Recommended action path A/B/C/D per shortage.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlout.pred_demand_forecast', label: 'Demand forecast (pred_demand_forecast)', description: 'Weekly demand forecast by part × plant.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlout.ml_model_registry', label: 'Model registry (ml_model_registry)', description: 'Versions, status and metrics for each trained model.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlout.ml_feature_importance', label: 'Feature importance (ml_feature_importance)', description: 'Per-model feature rankings.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } },
      { tableName: 'mlout.ml_coefficient_matrix', label: 'Coefficient matrix (ml_coefficient_matrix)', description: 'Per-model coefficients.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } },
      { tableName: 'mlout.ml_selected_features', label: 'Selected features (ml_selected_features)', description: 'Per-model selected feature set.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } },
      { tableName: 'mlout.ml_training_metrics', label: 'Training metrics (ml_training_metrics)', description: 'Loss, F1, precision, recall per training run.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } },
      { tableName: 'mlout.ml_performance', label: 'Performance (ml_performance)', description: 'Live model performance metrics.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } },
      { tableName: 'mlout.ml_efficiency', label: 'Efficiency (ml_efficiency)', description: 'Training / inference efficiency.', isMaster: false, hierarchyDepth: 1, relatedTo: { masterTable: 'mlout.ml_model_registry', relationship: 'one-to-many' } }
    ],
    relationsByMaster: {
      'mlout.pred_shortage_insights': [
        { tableName: 'mlout.pred_shortage_risk', label: 'Risk score for this shortage', relatedColumn: 'shortage_id', masterColumn: 'shortage_id', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Risk score detail joined on shortage_id.' },
        { tableName: 'mlout.pred_action_recommendation', label: 'Recommended actions for this shortage', relatedColumn: 'shortage_id', masterColumn: 'shortage_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Recommendation rows that resolved to this composite insight.' },
        { tableName: 'mlout.pred_demand_forecast', label: 'Demand forecast for this part', relatedColumn: 'part_number', masterColumn: 'part_number', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Weekly forecast rows for the same part.' },
        { tableName: 'ecc.zspm_shortages', label: 'Source shortage row', relatedColumn: 'matnr', masterColumn: 'part_number', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Raw shortage rows from OneLake that this insight summarises.' }
      ],
      'mlout.pred_shortage_risk': [
        { tableName: 'mlout.pred_action_recommendation', label: 'Actions associated with this risk', relatedColumn: 'shortage_id', masterColumn: 'shortage_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Action recommendations sharing this shortage id.' },
        { tableName: 'ecc.zspm_shortages', label: 'Source shortage row', relatedColumn: 'matnr', masterColumn: 'part_number', relationship: 'many-to-one', hierarchyDepth: 1, description: 'Raw shortage rows for the scored part.' }
      ],
      'mlout.ml_model_registry': [
        { tableName: 'mlout.ml_feature_importance', label: 'Feature importance', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Importance rows for this model version.' },
        { tableName: 'mlout.ml_coefficient_matrix', label: 'Coefficient matrix', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Coefficient rows for this model version.' },
        { tableName: 'mlout.ml_selected_features', label: 'Selected features', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Feature-selection rows for this model version.' },
        { tableName: 'mlout.ml_training_metrics', label: 'Training metrics', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Training metric rows for this model version.' },
        { tableName: 'mlout.ml_performance', label: 'Performance metrics', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Live performance rows for this model version.' },
        { tableName: 'mlout.ml_efficiency', label: 'Efficiency metrics', relatedColumn: 'model_version_id', masterColumn: 'model_version_id', relationship: 'one-to-many', hierarchyDepth: 1, description: 'Training / inference efficiency rows for this model version.' }
      ]
    }
  },
  {
    id: 'ml-config',
    label: 'ML Configuration',
    description: 'Pipeline configuration — feature engineering, model selection, training params, action paths.',
    icon: 'construct-outline',
    tables: [
      { tableName: 'mlcfg.ml_config_action_paths', label: 'Action paths (ml_config_action_paths)', description: 'Action playbook configuration consumed by the recommender.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlcfg.ml_config_feature_engineering', label: 'Feature engineering (ml_config_feature_engineering)', description: 'Feature engineering knobs per dataset.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlcfg.ml_config_model_selection', label: 'Model selection (ml_config_model_selection)', description: 'Active model selection per task.', isMaster: true, hierarchyDepth: 0 },
      { tableName: 'mlcfg.ml_config_training_params', label: 'Training params (ml_config_training_params)', description: 'Training hyperparameters per model.', isMaster: true, hierarchyDepth: 0 }
    ],
    relationsByMaster: {}
  }
];

/** A drill-down result paired with its descriptor so the template can
 *  render the relationship label and pager controls independently per
 *  related table. */
interface RelatedPanel {
  readonly descriptor: RelatedTableDescriptor;
  rows: OneLakeTableRelatedRowsResponse | null;
  isBusy: boolean;
  error: string | null;
}

@Component({
  selector: 'app-data-explorer-page',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IonContent,
    IonGrid,
    IonRow,
    IonCol,
    IonCard,
    IonCardHeader,
    IonCardTitle,
    IonCardSubtitle,
    IonCardContent,
    IonButton,
    IonBadge,
    IonChip,
    IonInput,
    IonLabel,
    IonPopover,
    IonProgressBar,
    IonText,
    IonIcon,
    IonSegment,
    IonSegmentButton,
    LoadingPanelComponent
  ],
  templateUrl: './data-explorer.page.html',
  styleUrl: './data-explorer.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DataExplorerPage implements OnInit {
  private readonly integrationService = inject(IntegrationDataService);
  private readonly toastController = inject(ToastController);
  private readonly changeDetectorRef = inject(ChangeDetectorRef);

  protected readonly tabs = EXPLORER_TABS;
  protected activeTabId: string = EXPLORER_TABS[0].id;
  protected selectedTableName: string | null = null;
  protected masterRows: OneLakeTableRowsResponse | null = null;
  protected pageSize = 25;
  protected isBusy = false;
  protected loadError: string | null = null;
  protected jumpInput: string | number | null = '';

  /** Row of the master table that the user clicked. Drives the related
   *  panels rendered underneath. */
  protected selectedRow: Readonly<Record<string, string>> | null = null;
  protected selectedRowIndex: number | null = null;

  /** Free-text "find anywhere in this table" filter applied to the
   *  currently-selected master table. The backend casts every column to
   *  NVARCHAR and runs ``LOWER(...) = LOWER(?)`` so the search is an
   *  exact value match (case-insensitive) across any column. Empty /
   *  shorter-than-2-chars means no filter. */
  protected searchKeyword = '';
  private searchDebounceHandle: ReturnType<typeof setTimeout> | null = null;

  /** Active per-column filters keyed by column name. Each entry is an
   *  exact-equals (case-insensitive) match the backend AND-s with the
   *  global keyword search. Edited via the funnel icon in each column
   *  header; cleared per-column via the chip row or globally via
   *  ``clearAllColumnFilters()``. */
  protected columnFilters: Record<string, string> = {};

  /** Column whose filter popover is currently open (``null`` when
   *  closed). Drives the ``[isOpen]`` binding on the single shared
   *  ``<ion-popover>``. */
  protected editingFilterColumn: string | null = null;
  /** Working copy of the filter value being edited in the popover. */
  protected editingFilterValue = '';
  /** Click event used to anchor the popover under the funnel icon that
   *  triggered it. Ionic's popover needs the original DOM event to
   *  position itself next to the clicked element. */
  protected filterAnchorEvent: Event | undefined;

  /** One panel per relation declared for the active master table. */
  protected relatedPanels: ReadonlyArray<RelatedPanel> = [];

  async ngOnInit(): Promise<void> {
    // Auto-select the first master table of the first tab so the page
    // never looks empty on first load.
    const firstMaster = this.tabs[0].tables.find((t) => t.isMaster);
    if (firstMaster) {
      await this.selectTable(firstMaster.tableName);
    }
  }

  protected get activeTab(): ExplorerTab {
    return this.tabs.find((t) => t.id === this.activeTabId) ?? this.tabs[0];
  }

  protected get activeTableLabel(): string {
    const t = this.activeTab.tables.find((x) => x.tableName === this.selectedTableName);
    return t?.label ?? this.selectedTableName ?? '';
  }

  protected get activeTableDescription(): string {
    const t = this.activeTab.tables.find((x) => x.tableName === this.selectedTableName);
    return t?.description ?? '';
  }

  protected get activeRelations(): ReadonlyArray<RelatedTableDescriptor> {
    if (!this.selectedTableName) {
      return [];
    }
    return this.activeTab.relationsByMaster[this.selectedTableName] ?? [];
  }

  /** Tooltip text for a column header — surfaced as a `title` attribute
   *  on the info icon next to every `<th>`. */
  protected columnTooltip(tableName: string | null | undefined, column: string): string {
    return getColumnDescription(tableName ?? '', column);
  }

  protected async onTabChange(tabId: string | undefined): Promise<void> {
    if (!tabId || tabId === this.activeTabId) {
      return;
    }
    this.activeTabId = tabId;
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    this.masterRows = null;
    this.searchKeyword = '';
    this.columnFilters = {};
    this.closeColumnFilterPopover();
    // Auto-select the first master table of the new tab.
    const firstMaster = this.activeTab.tables.find((t) => t.isMaster);
    if (firstMaster) {
      await this.selectTable(firstMaster.tableName);
    } else {
      this.selectedTableName = null;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async selectTable(tableName: string): Promise<void> {
    this.selectedTableName = tableName;
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    this.loadError = null;
    // Reset the keyword + per-column filters when switching tables —
    // filters meaningful on one table rarely make sense on another, and
    // silently inheriting them would make the new table look empty.
    this.searchKeyword = '';
    this.columnFilters = {};
    this.closeColumnFilterPopover();
    await this.loadMasterRows(1);
  }

  /** Bound to the search textbox's ``ionInput``. Just captures the
   *  current keyword into component state — the actual query is fired
   *  explicitly by [runSearchNow]{@link DataExplorerPage.runSearchNow}
   *  (Search button / Enter key) so the user is always in control of
   *  when an expensive cross-column LIKE scan executes. */
  protected onSearchKeywordChange(value: string | null | undefined): void {
    this.searchKeyword = (value ?? '').toString();
    this.changeDetectorRef.markForCheck();
  }

  /** Fired by the Search button and by pressing Enter in the textbox.
   *  Cancels any pending debounce, resets selection state (the previously
   *  selected row may not be in the filtered result set anymore) and
   *  reloads the master table from page 1. */
  protected async runSearchNow(): Promise<void> {
    if (this.searchDebounceHandle) {
      clearTimeout(this.searchDebounceHandle);
      this.searchDebounceHandle = null;
    }
    const needle = (this.searchKeyword || '').trim();
    if (needle.length === 1) {
      // Backend treats 1-char as "no filter", so don't bother firing a
      // round-trip — surface a hint instead (template handles the copy).
      return;
    }
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    await this.loadMasterRows(1);
  }

  /** Clears the search box and reloads the table from page 1. */
  protected async clearSearchKeyword(): Promise<void> {
    if (this.searchDebounceHandle) {
      clearTimeout(this.searchDebounceHandle);
      this.searchDebounceHandle = null;
    }
    const hadFilter = (this.searchKeyword || '').trim().length >= 2
      || (this.masterRows?.searchKeyword ?? '').length > 0;
    this.searchKeyword = '';
    if (!hadFilter) {
      // Nothing to reload — the textbox was already empty.
      this.changeDetectorRef.markForCheck();
      return;
    }
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    await this.loadMasterRows(1);
  }

  // ---------------------------------------------------------------------
  // Per-column filter helpers
  // ---------------------------------------------------------------------

  /** ``true`` when the named column has an active server-applied filter. */
  protected hasColumnFilter(column: string): boolean {
    if (!column) {
      return false;
    }
    const echoed = this.masterRows?.columnFilters?.[column];
    if (echoed && echoed.length > 0) {
      return true;
    }
    const local = this.columnFilters[column];
    return !!local && local.trim().length > 0;
  }

  /** Current filter value for the named column, or an empty string. */
  protected getColumnFilter(column: string): string {
    return (
      this.masterRows?.columnFilters?.[column]
      ?? this.columnFilters[column]
      ?? ''
    );
  }

  /** ``true`` when any per-column filter is currently active. */
  protected get hasAnyColumnFilter(): boolean {
    if (this.masterRows?.columnFilters) {
      for (const v of Object.values(this.masterRows.columnFilters)) {
        if (v && v.length > 0) {
          return true;
        }
      }
    }
    for (const v of Object.values(this.columnFilters)) {
      if (v && v.trim().length > 0) {
        return true;
      }
    }
    return false;
  }

  /** List of ``[column, value]`` pairs for the active-filter chips row.
   *  Prefers the server's echoed filters (canonical column casing) and
   *  falls back to the local working copy. */
  protected get activeColumnFilterEntries(): ReadonlyArray<[string, string]> {
    const merged: Record<string, string> = {};
    if (this.masterRows?.columnFilters) {
      for (const [col, val] of Object.entries(this.masterRows.columnFilters)) {
        if (val && val.length > 0) {
          merged[col] = val;
        }
      }
    }
    for (const [col, val] of Object.entries(this.columnFilters)) {
      const trimmed = (val || '').trim();
      if (trimmed.length > 0 && !(col in merged)) {
        merged[col] = trimmed;
      }
    }
    return Object.entries(merged);
  }

  /** Opens the shared filter popover anchored under the funnel icon
   *  for the named column. The popover seeds itself with the current
   *  filter value so editing feels in-place rather than additive. */
  protected openColumnFilter(column: string, event: Event): void {
    if (!column) {
      return;
    }
    event.stopPropagation();
    this.filterAnchorEvent = event;
    this.editingFilterColumn = column;
    this.editingFilterValue = this.getColumnFilter(column);
    this.changeDetectorRef.markForCheck();
  }

  /** Mirrors textbox input into ``editingFilterValue`` (OnPush). */
  protected onColumnFilterInput(value: string | null | undefined): void {
    this.editingFilterValue = (value ?? '').toString();
  }

  /** Applies the currently-edited per-column filter and reloads page 1.
   *  Empty values are treated as "clear this column's filter". */
  protected async applyColumnFilter(): Promise<void> {
    const column = this.editingFilterColumn;
    if (!column) {
      return;
    }
    const value = (this.editingFilterValue || '').trim();
    if (value.length === 0) {
      await this.clearColumnFilter(column);
      return;
    }
    this.columnFilters = { ...this.columnFilters, [column]: value };
    this.closeColumnFilterPopover();
    // The previously-selected row may not be in the filtered set.
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    await this.loadMasterRows(1);
  }

  /** Removes the filter for a single column (called from the popover's
   *  Clear button and from the chip's X) and reloads page 1 if the
   *  removed filter was actually active. */
  protected async clearColumnFilter(column: string): Promise<void> {
    if (!column) {
      return;
    }
    const wasActive = this.hasColumnFilter(column);
    const next: Record<string, string> = { ...this.columnFilters };
    delete next[column];
    this.columnFilters = next;
    if (this.editingFilterColumn === column) {
      this.closeColumnFilterPopover();
    }
    if (!wasActive) {
      this.changeDetectorRef.markForCheck();
      return;
    }
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    await this.loadMasterRows(1);
  }

  /** Clears every per-column filter at once (the "Clear all filters"
   *  button on the active-filter chip row). The keyword search is left
   *  alone — users tend to want one but not both reset at a time. */
  protected async clearAllColumnFilters(): Promise<void> {
    if (!this.hasAnyColumnFilter) {
      return;
    }
    this.columnFilters = {};
    this.closeColumnFilterPopover();
    this.selectedRow = null;
    this.selectedRowIndex = null;
    this.relatedPanels = [];
    await this.loadMasterRows(1);
  }

  /** Dismisses the popover without applying any pending edit. Bound to
   *  the popover's ``(didDismiss)`` and the popover's Cancel button. */
  protected closeColumnFilterPopover(): void {
    this.editingFilterColumn = null;
    this.editingFilterValue = '';
    this.filterAnchorEvent = undefined;
    this.changeDetectorRef.markForCheck();
  }

  private async loadMasterRows(page: number): Promise<void> {
    if (!this.selectedTableName) {
      return;
    }
    this.isBusy = true;
    this.changeDetectorRef.markForCheck();
    try {
      const value = await this.integrationService.getOneLakeTableRows(
        this.selectedTableName,
        page,
        this.pageSize,
        this.searchKeyword,
        this.columnFilters
      );
      if (value && Array.isArray(value.rows)) {
        this.masterRows = value;
        this.loadError = null;
      } else {
        this.masterRows = null;
        this.loadError = 'No rows returned from the lakehouse for this table.';
      }
    } catch (err) {
      this.masterRows = null;
      this.loadError = err instanceof Error ? err.message : String(err);
    } finally {
      this.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async onSelectRow(row: Record<string, string>, index: number): Promise<void> {
    this.selectedRow = row;
    this.selectedRowIndex = index;
    // Build a fresh panel array — one per declared relation — and start
    // loading the first page of each in parallel.
    const panels: RelatedPanel[] = this.activeRelations.map((descriptor) => ({
      descriptor,
      rows: null,
      isBusy: true,
      error: null
    }));
    this.relatedPanels = panels;
    this.changeDetectorRef.markForCheck();
    await Promise.all(panels.map((panel) => this.loadRelatedPanel(panel, 1)));
  }

  private async loadRelatedPanel(panel: RelatedPanel, page: number): Promise<void> {
    const filterValue = this.selectedRow?.[panel.descriptor.masterColumn] ?? '';
    if (!filterValue) {
      panel.rows = null;
      panel.isBusy = false;
      panel.error = `Master column '${panel.descriptor.masterColumn}' is empty on this row.`;
      this.changeDetectorRef.markForCheck();
      return;
    }
    panel.isBusy = true;
    panel.error = null;
    this.changeDetectorRef.markForCheck();
    try {
      const value = await this.integrationService.getOneLakeTableRelatedRows(
        panel.descriptor.tableName,
        panel.descriptor.relatedColumn,
        filterValue,
        page,
        this.pageSize
      );
      panel.rows = value;
      if (!value) {
        panel.error = 'Backend unreachable — try again later.';
      }
    } catch (err) {
      panel.rows = null;
      panel.error = err instanceof Error ? err.message : String(err);
    } finally {
      panel.isBusy = false;
      this.changeDetectorRef.markForCheck();
    }
  }

  protected async relatedGoToPage(panel: RelatedPanel, page: number | string): Promise<void> {
    const target = typeof page === 'string' ? Number.parseInt(page, 10) : page;
    if (!Number.isFinite(target) || !panel.rows) {
      return;
    }
    const safe = Math.min(Math.max(1, Math.trunc(target)), panel.rows.totalPages);
    if (safe === panel.rows.page) {
      return;
    }
    await this.loadRelatedPanel(panel, safe);
  }

  protected async previousPage(): Promise<void> {
    if (!this.masterRows || this.masterRows.page <= 1) return;
    await this.loadMasterRows(this.masterRows.page - 1);
  }

  protected async nextPage(): Promise<void> {
    if (!this.masterRows || this.masterRows.page >= this.masterRows.totalPages) return;
    await this.loadMasterRows(this.masterRows.page + 1);
  }

  protected async goToPage(page: number | string): Promise<void> {
    if (!this.masterRows) return;
    const target = typeof page === 'string' ? Number.parseInt(page, 10) : page;
    if (!Number.isFinite(target)) return;
    const safe = Math.min(Math.max(1, Math.trunc(target)), this.masterRows.totalPages);
    if (safe === this.masterRows.page) return;
    await this.loadMasterRows(safe);
  }

  protected async jumpToPage(): Promise<void> {
    if (!this.masterRows || this.jumpInput === '' || this.jumpInput === null) {
      return;
    }
    const parsed = Number(this.jumpInput);
    if (!Number.isFinite(parsed) || parsed < 1) {
      const t = await this.toastController.create({
        message: 'Enter a page number between 1 and the total page count.',
        duration: 3000,
        color: 'danger'
      });
      await t.present();
      return;
    }
    await this.goToPage(parsed);
    this.jumpInput = '';
    this.changeDetectorRef.markForCheck();
  }

  /** Compact pagination ribbon for the master pager — mirrors the
   *  pattern used by [the OneLake Tables page](src/app/pages/data-sources/onelake-tables.page.ts). */
  protected get pageNumbers(): ReadonlyArray<number | '…'> {
    return DataExplorerPage.buildPageNumbers(
      this.masterRows?.page ?? 1,
      this.masterRows?.totalPages ?? 1
    );
  }

  protected relatedPageNumbers(panel: RelatedPanel): ReadonlyArray<number | '…'> {
    if (!panel.rows) return [];
    return DataExplorerPage.buildPageNumbers(panel.rows.page, panel.rows.totalPages);
  }

  private static buildPageNumbers(current: number, total: number): ReadonlyArray<number | '…'> {
    if (total <= 1) {
      return [];
    }
    if (total <= 7) {
      return Array.from({ length: total }, (_, i) => i + 1);
    }
    const pages: Array<number | '…'> = [];
    const window = 1;
    const start = Math.max(2, current - window);
    const end = Math.min(total - 1, current + window);
    const add = (v: number | '…'): void => {
      if (pages.length === 0 || pages[pages.length - 1] !== v) {
        pages.push(v);
      }
    };
    add(1);
    if (start > 2) add('…');
    for (let p = start; p <= end; p++) add(p);
    if (end < total - 1) add('…');
    add(total);
    return pages;
  }

  protected relationToneClass(relationship: 'one-to-many' | 'many-to-one' | 'many-to-many'): string {
    if (relationship === 'many-to-many') return 'rel-badge rel-many-many';
    if (relationship === 'many-to-one') return 'rel-badge rel-many-one';
    return 'rel-badge rel-one-many';
  }

  protected trackByTableName(_index: number, table: ExplorerTable): string {
    return table.tableName;
  }

  protected trackByPanelTable(_index: number, panel: RelatedPanel): string {
    return panel.descriptor.tableName;
  }

  protected trackByColumn(_index: number, column: string): string {
    return column;
  }

  protected trackByRow(index: number, _row: Record<string, string>): number {
    return index;
  }
}
