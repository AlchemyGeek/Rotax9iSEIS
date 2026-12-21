import { appUrl } from "./appBase";
import type { DataLocation, DataLocationAssessment, DataLocationChange, DataLocationProgress, ScanOptions } from "../types/contract";
import type {
  ActiveWorkspace,
  AircraftSummary,
  Annotation,
  AnnotationRef,
  AppSettings,
  BaselineConfig,
  ChannelRegistry,
  ChartPreset,
  ChartPresetsResult,
  CopyFiltersResult,
  Diagnostic,
  FilterTarget,
  EngineLimitsResult,
  ExclusionsResult,
  ChangedSetting,
  HostCapabilities,
  EngineStatusPage,
  StorageUsage,
  LogChannelRow,
  LogSourceFormat,
  ImportInfo,
  ImportMatchResult,
  WorkspaceExportResult,
  WorkspaceExportSource,
  WorkspaceExportSummary,
  FleetAnalysis,
  FilterHealth,
  RuleOccurrences,
  FilterListEntry,
  FilterPreview,
  FilterProposal,
  FleetSelectionResult,
  FlightAnalysis,
  JournalEntry,
  JournalSection,
  ReferenceChangeMarker,
  ReferenceState,
  LimitFilter,
  LimitFilterDraft,
  FlightTableRow,
  InsightSet,
  RuleSet,
  RuleTopic,
  ScanProgress,
  ScanResult,
  ShiftEvent,
  TopicHelpResult,
  TrendsPanel,
  UnpinPreview,
  WhatIfResult,
  WorkspaceManifest,
  WorkspaceRegistryEntry,
  WorkspaceRulesResult,
  WorkspaceSettings,
  SignalResult,
  StudySummary,
  FlightFindResult, AircraftView, AircraftRecord, AircraftWorkspaceRef, InboxStatus, InboxCandidate, InboxListing, OwnerQuestion, Pin, PinQuestionTarget, PinsListing,
  UserReference,
} from "../types/contract";
import { targetLabel } from "../types/contract";
import type { NotebookStudyView } from "../components/research/NotebookView";

// A server older than the Spec 09 v0.18 web (engine before the CAS-events
// change) names a filter's target with a top-level limit_id and no
// `target`. Read either shape, so a stale server can't crash a page.
function withTarget<T extends { target?: FilterTarget; limit_id?: string }>(x: T): T & { target: FilterTarget } {
  if (x.target) return x as T & { target: FilterTarget };
  return { ...x, target: { kind: "limit", limit_id: x.limit_id ?? "" } };
}

// Mirrors Spec 01 §7's operation envelope exactly — the same shape a
// future Pyodide Web Worker adapter will speak over postMessage instead
// of fetch (Spec 04 §9.1/§9.2): "all adapters expose the Spec 01
// operations through the same envelope, so the UI cannot tell them
// apart." This client interface is that seam.
/** Review R02: what Include did for the requested recording — never inferred
 *  from whatever else the scan found. */
export interface IncludeExcludedResult {
  filename: string;
  included: boolean;
  scan_result: ScanResult | null;
  /** The flight holding this recording, when it was filed. */
  flight_id: string | null;
  outcome?: "filed" | "needs_upload" | "changed" | "unavailable" | "not_filed";
}

export interface UploadFile {
  content: ArrayBuffer;
  filename: string;
}

export interface IngestResult {
  offer_configuration?: boolean;
  // "merged": the other AXIS log of a flight already here, kept as a second import (Spec 02 v0.16 §5.7).
  classification: "new" | "updated" | "duplicate" | "merged" | "ground_session" | "short_flight" | "corrupt_log" | "user_defined" | "unsupported";
  filename: string;
  reason?: string; // present for skipped or unsupported logs
  flight_id?: string; // present for new/duplicate
}

export interface ImportResult {
  results: IngestResult[];
  flight_count: number;
  fleet_key: string;
}

export interface FlightSummary {
  flight_id: string;
  header: FlightAnalysis["header"];
  quality: Diagnostic[];
  source_filename: string | null;
}

export interface SeriesResult {
  [channel: string]: [number, number | null][];
}

/** Seconds into the flight: a stretch of it (Spec 07 §11.3). */
export type SeriesWindowRange = { start_s: number; end_s: number };

export type ConfigView = { groups: import("../types/contract").ConfigGroup[] };

export interface EngineClient {
  aircraftConfig(params?: Record<string, unknown>, files?: UploadFile[]): Promise<ConfigView>;
  listEngines(): Promise<{ id: string; engine: string; source_status: string; hash: string }[]>;
  getEngineLimits(): Promise<EngineLimitsResult>;
  // Spec 02 v0.11 §7 — workspace export and import. An export is served as
  // a download from the local server (downloadUrl turns its path into a URL).
  exportWorkspace(options: { include_logs: boolean; anonymise: boolean }): Promise<WorkspaceExportResult>;
  // Spec 02 v0.12: where the tail number / system ID appears in the
  // sender's own text, which anonymising leaves as written.
  previewWorkspaceExport(): Promise<{ identity_mentions: { where: string; value: string }[] }>;
  downloadUrl(path: string): string;
  // Spec 02 v0.14: a chosen file (an export zip can be hundreds of MB) sent
  // to the local server as is.
  uploadFile(file: File): Promise<{ upload_id: string; filename: string; size: number }>;
  inspectWorkspaceExport(source: WorkspaceExportSource): Promise<WorkspaceExportSummary>;
  importWorkspace(source: WorkspaceExportSource, name?: string): Promise<{ manifest: WorkspaceManifest; logs_linked: boolean }>;
  matchImport(): Promise<ImportMatchResult>;
  getImportInfo(): Promise<ImportInfo>;

  // Spec 14 v0.13 §5 — settings that differ from shipped, each linked to
  // its Journal entry; reset one to shipped (from Settings or Journal).
  listChangedSettings(): Promise<{ settings: ChangedSetting[] }>;
  resetSetting(refId: string): Promise<FleetAnalysis>;
  getJournal(): Promise<{ entries: JournalEntry[]; sections?: JournalSection[] }>;
  getDefaultRules(): Promise<RuleSet>;
  ingestLog(file: UploadFile): Promise<IngestResult>;
  analyzeFlight(file: UploadFile, engine?: string): Promise<FlightAnalysis>;
  getSeries(file: UploadFile, channels: string[]): Promise<SeriesResult>;
  importFiles(files: UploadFile[], engine?: string): Promise<ImportResult>;
  listFlights(): Promise<FlightSummary[]>;
  getFlight(flightId: string): Promise<{
    flight_analysis: FlightAnalysis; insight_set: InsightSet; source_filename: string | null;
    reference_state: ReferenceState; reference_changes: ReferenceChangeMarker[];
    ident?: { start_local?: string | null; tz_abbrev?: string | null } | null;
  }>;
  getFleet(includePressureCounts?: boolean): Promise<FleetAnalysis>;
  rebuildFleet(): Promise<FleetAnalysis>;
  /** With `window`, that stretch of the flight in full detail (Spec 07 §11.3). */
  engineStatusSamples(flightId: string, request: { cursor?: string; selection?: string }): Promise<EngineStatusPage>;
  laneSamples(flightId: string, start: number, end: number, offset: number): Promise<import("../types/contract").LaneSamples>;
  getFlightSeries(flightId: string, channels: string[], window?: SeriesWindowRange): Promise<SeriesResult>;

  // Spec 02 §6.5 annotations — pilot notes on a specific insight or
  // event, never a chart point or config (Spec 03's "not a valid ref
  // target" reasoning).
  listAnnotations(flightId?: string): Promise<{ annotations: Annotation[] }>;
  saveAnnotation(args: { id?: string; flightId: string; ref: AnnotationRef; note: string }): Promise<Annotation>;
  deleteAnnotation(id: string): Promise<{ deleted: boolean }>;

  // Spec 09 limit filters (§11.5).
  listFilters(): Promise<{ filters: FilterListEntry[] }>;
  // Spec 09 v0.18: a filter targets a limit or a classified CAS alert.
  proposeFilter(target: FilterTarget): Promise<FilterProposal>;
  previewFilter(filter: LimitFilterDraft): Promise<FilterPreview>;
  saveFilter(filter: LimitFilterDraft): Promise<LimitFilter>;
  deleteFilter(id: string): Promise<{ deleted: boolean }>;
  filterHealth(): Promise<{ health: FilterHealth[]; attention_count: number }>;
  // Spec 09 v0.24 §11.2: every occurrence of each rule across the workspace's flights.
  listRuleOccurrences(rule?: string): Promise<RuleOccurrences>;
  reviewFilter(id: string): Promise<LimitFilter>;
  rebaselineFilter(id: string): Promise<LimitFilter>;
  copyFilters(sourceWorkspaceId: string): Promise<CopyFiltersResult>;

  // Spec 07 §4/§6 — the channel registry (single source of truth, D4) and
  // chart presets (shipped + user, D1). saveUserPreset with an id edits
  // that user preset in place (§6.6 rename); duplicating a shipped
  // preset is the same call with no id, seeded from its channels.
  getChannelRegistry(): Promise<ChannelRegistry>;
  getChartPresets(): Promise<ChartPresetsResult>;
  saveUserPreset(args: { id?: string; label: string; channels: string[]; description?: string }): Promise<ChartPreset>;
  deleteUserPreset(id: string): Promise<{ deleted: boolean }>;
  reorderUserPresets(order: string[]): Promise<{ presets: ChartPreset[] }>;

  // Spec 03 §5.1 Flights table + Spec 02 §6.3 FleetSelection
  listFlightsWithStatus(): Promise<{ rows: FlightTableRow[] }>;
  excludeFlight(flightId: string, reason: string): Promise<FleetSelectionResult>;
  includeFlight(flightId: string): Promise<FleetSelectionResult>;
  // Spec 14 §7.1 (v0.6) — read-only: the other flights whose verdict would
  // change if this flight were excluded from / included in the reference.
  previewReferenceMembership(flightId: string, action: "exclude" | "include"): Promise<{ changed_flight_ids: string[] }>;
  removeMissingFlight(flightId: string): Promise<{ removed: boolean }>;
  removeFlight(flightId: string): Promise<{ removed: boolean; scan_result: ScanResult | null }>;
  removeFlights(flightIds: string[]): Promise<{ removed_flight_ids: string[]; scan_result: ScanResult | null }>;

  // Spec 02 §5.11 — files that never became a
  // flight_id (ground session / short flight / corrupt log / user).
  listExclusions(enrich?: boolean): Promise<ExclusionsResult>;
  includeExcludedLog(filename: string, reason?: string): Promise<IncludeExcludedResult>;
  previewExcludedLog(filename: string): Promise<{ flight_analysis: FlightAnalysis; source_filename: string; source_format?: LogSourceFormat; filled_share?: number }>;
  // Spec 14 v0.14 §5.3 — Settings → Engine → Log channels.
  getLogChannels(): Promise<{ channels: LogChannelRow[] }>;
  // Spec 04 v0.4 §9.5 — what this host can do. No view uses it yet.
  getCapabilities(): Promise<HostCapabilities>;
  // Spec 14 v0.16 §5.2.1 — space the data root takes, walked by the host.
  getStorageUsage(): Promise<StorageUsage>;
  setChannelAssignment(raw: string, target: string | null, ignoreValue?: number | null): Promise<{ channels: LogChannelRow[] }>;
  getExcludedLogSeries(filename: string, channels: string[]): Promise<SeriesResult>;

  // Spec 02 v0.5 workspace management
  listWorkspaces(): Promise<WorkspaceRegistryEntry[]>;
  createWorkspace(name: string, engineModel: string, tailNumber?: string): Promise<WorkspaceManifest>;
  switchWorkspace(workspaceId: string): Promise<ActiveWorkspace>;
  deleteWorkspace(workspaceId: string): Promise<{ deleted: boolean; workspace_id: string }>;
  getActiveWorkspace(): Promise<ActiveWorkspace>;
  addLogFolder(path: string): Promise<WorkspaceManifest>;
  scanWorkspace(options?: ScanOptions): Promise<ScanResult>;
  getScanProgress(): Promise<ScanProgress>;
  // Spec 02 v0.10 §5.8.1 / Spec 14 v0.12 §5.2 — the data location.
  // `target` is a folder path, or { default: true } for the default folder.
  // Spec 17 — Google Drive sync: the drive_* operations, gated by
  // features.drive_sync (the browser host answers UNSUPPORTED_IN_HOST).
  drive<T>(op: DriveOp, params?: Record<string, unknown>): Promise<T>;
  getDataLocation(): Promise<DataLocation>;
  assessDataLocation(target: DataLocationTarget): Promise<DataLocationAssessment>;
  changeDataLocation(target: DataLocationTarget): Promise<DataLocationChange>;
  getDataLocationProgress(): Promise<DataLocationProgress>;
  retryDataLocation(): Promise<DataLocation>;
  getAppSettings(): Promise<AppSettings>;
  saveAppSettings(settings: AppSettings): Promise<AppSettings>;
  getWorkspaceSettings(): Promise<WorkspaceSettings>;
  saveWorkspaceSettings(settings: WorkspaceSettings): Promise<WorkspaceSettings>;

  // Spec 01 §8.8 / Spec 03 §5.2 — fetched once per engine profile and
  // rule set and cached by the caller, not per flight.
  getTopicHelp(topicIds?: string[]): Promise<TopicHelpResult>;

  // Spec 02 v0.8 §5.6/§6.6
  getAircraftSummary(): Promise<AircraftSummary>;

  // Spec 03 §5.5 rule playground — one editor, two documents
  // (rules/active.json + BaselineConfig), plus the live per-flight diff.
  getWorkspaceRules(): Promise<WorkspaceRulesResult>;
  saveWorkspaceRules(rules: RuleSet): Promise<{ rules: RuleSet }>;
  // journal_entry: the topic's entry now in force (Spec 14 v0.10), or null
  // when the edit leaves no decision standing (Enable, back to shipped).
  applyCardRuleEdit(topicId: string, topic: RuleTopic): Promise<{ rules: RuleSet; journal_entry: JournalEntry | null; changed_flight_ids: string[] }>;
  revertRuleEdit(entryId: string): Promise<{ rules: RuleSet }>;
  // Spec 14 v0.10 §6.2 — keep a decision a notice questions; edit an exclusion's reason.
  confirmJournalNotice(entryId: string, notice: string): Promise<JournalEntry>;
  updateExclusionReason(flightId: string, reason: string): Promise<unknown>;
  resetWorkspaceRules(): Promise<{ rules: RuleSet }>;
  saveBaselineConfig(baselineConfig: BaselineConfig): Promise<FleetAnalysis>;
  whatIfRules(candidate: { rules?: RuleSet; baseline_config?: BaselineConfig }): Promise<WhatIfResult>;

  // Spec 12 §11.3 (Session A) — pinned references and shift-history deletion.
  setReference(metricId: string, flightIds: string[], label?: string): Promise<BaselineConfig>;
  clearReference(metricId: string): Promise<BaselineConfig>;
  // Spec 12 §5.7.1 item 5 (Session D) — read-only: whether unpinning
  // metricId right now would change its change_summary membership.
  previewClearReference(metricId: string): Promise<UnpinPreview>;
  deleteShiftEvent(eventId: string): Promise<{ shift_history: ShiftEvent[] }>;

  // Spec 12 R3.3 (Session A) — Trends panel layout, built by the engine
  // from the topic register, not a frontend metric list (D3).
  getTrendsPanels(): Promise<{ panels: TrendsPanel[]; pressure_counts?: Record<string, number> }>;

  // Spec 16 §5 — notebooks (Spec 06 v1.0 retired hand studies and their operations).
  loadStudy(studyId: string): Promise<NotebookStudyView>;
  listStudies(): Promise<{ studies: StudySummary[] }>;
  deleteStudy(studyId: string): Promise<{ deleted: string }>;
  // A notebook (Spec 16 §5.1) exports as "zip" (default) or "html".
  exportStudy(studyId: string, format?: "zip" | "html"): Promise<{ filename: string; size: number; download_url: string }>;
  importStudy(file: File): Promise<NotebookStudyView>;
  // Spec 16 §5.1 — a notebook's re-run (D4 semantics) and its pending outputs; needs features.bench.
  // `source: "external"` keeps outputs a kernel outside EIS saved in place (D14).
  rerunStudyCells(studyId: string): Promise<NotebookRerunResult>;
  // Spec 16 Session F — flights by name and words, the aircraft record, the inbox (both hosts).
  flightSetName(flightId: string, name: string | null): Promise<{ flight_id: string; name: string | null; notes: string | null }>;
  flightsFind(description: string): Promise<FlightFindResult>;
  /** Work out the route, local times and takeoffs/landings of flights lacking them (reads each such log once). */
  identifyFlights(): Promise<number>;
  aircraftGet(aircraftId?: string): Promise<AircraftView>;
  aircraftSet(args: { aircraft_id?: string; aircraft?: Record<string, unknown>; notes?: string }): Promise<AircraftView>;
  aircraftAssign(args: { workspace_id: string; aircraft_id?: string; new_aircraft?: { name: string } }): Promise<AircraftView>;
  listAircraft(): Promise<(AircraftRecord & { workspaces: AircraftWorkspaceRef[] })[]>;
  inboxList(args?: { status?: InboxStatus[]; scan?: "auto" | "never" | "always" }): Promise<InboxListing>;
  inboxResolve(args: { candidate_id: string; status: InboxStatus; study_id?: string | null; note?: string | null }): Promise<{ candidate: InboxCandidate }>;
  // Spec 16 D16 — Mark for Claude (both hosts).
  flightPin(args: { flight_id: string; start_s: number; end_s: number; channels: string[]; note: string | null; question: PinQuestionTarget }): Promise<{ pin: Pin; question: OwnerQuestion | null; where: string }>;
  pinsList(args?: { status?: InboxStatus[] }): Promise<PinsListing>;
  questionResolve(args: { question_id: string; status: InboxStatus; study_id?: string | null; note?: string | null }): Promise<{ question: OwnerQuestion }>;
  questionEdit(args: { question_id: string; title?: string; note?: string | null }): Promise<{ question: OwnerQuestion }>;
  /** Spec 03 v0.37: the owner's tags on a notebook (one list with Claude's). Page-only. */
  studySetTags(args: { study_id: string; tags: string[] }): Promise<{ study: StudySummary }>;
  questionDelete(questionId: string): Promise<{ deleted: string; pins_unassigned: number }>;
  pinEdit(args: { pin_id: string; note?: string | null; question?: PinQuestionTarget; channels?: string[] }): Promise<{ pin: Pin; question: OwnerQuestion | null }>;
  pinDelete(pinId: string): Promise<{ deleted: string }>;
  acceptStudyCells(studyId: string, opts?: { cell_ids?: string[]; source?: "rerun" | "external" }): Promise<{ study: StudySummary; cells: string[] }>;
  discardStudyCells(studyId: string, cellIds?: string[]): Promise<{ study: StudySummary; cells: string[] }>;
  runStudyOnMyFlights(studyId: string): Promise<NotebookStudyView>;
  // Spec 16 D15 — the Flight view's Signal toggle: one flight's strips, and a window's read-out.
  analyzeSignal(args: SignalArgs): Promise<SignalResult>;
  // The Journal's Remove for a notebook's study finding (study_finish journal).
  forgetStudyFinding(refId: string): Promise<{ removed: boolean }>;
}

export interface NotebookRerunResult {
  study: StudySummary;
  cells: { cell_id: string; ran: boolean; identical?: boolean; status?: string; ran_elsewhere?: boolean }[];
}

export interface SignalArgs {
  flight_id: string;
  channels?: string[];
  window?: { start_s: number; end_s: number } | null;
  reference?: string | null;
  references?: UserReference[];
  include_strips?: boolean;
  include_values?: boolean;
  skip_onset_s?: number;
}

export class EngineRpcError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

function toBase64(buf: ArrayBuffer): string {
  let binary = "";
  const bytes = new Uint8Array(buf);
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export type DataLocationTarget = string | { default: true };

function locationParams(target: DataLocationTarget) {
  return typeof target === "string" ? { path: target } : { default: true };
}

export type DriveOp =
  | "drive_status" | "drive_link_workspace" | "drive_unlink_workspace" | "drive_sync_workspace"
  | "drive_discover_workspaces" | "drive_delete_workspace" | "drive_aircraft_documents"
  | "drive_delete_aircraft_documents" | "drive_sign_in" | "drive_sign_in_status" | "drive_sign_out"
  | "drive_browser_token" | "drive_push_pending";

let nextRequestId = 1;

// The local-server adapter (Spec 04 §9.2): POST /rpc, same envelope on
// every call. `slingology-eis serve` runs this at 127.0.0.1:<port>.
export class LocalServerClient implements EngineClient {
  private baseUrl: string;

  constructor(baseUrl: string = "http://127.0.0.1:8420") {
    this.baseUrl = baseUrl;
  }

  protected async rpc<T>(op: string, params: unknown): Promise<T> {
    const request_id = `r-${nextRequestId++}`;
    const res = await fetch(`${this.baseUrl}/rpc`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op, request_id, params }),
    });
    const envelope = await res.json();
    if (!envelope.ok) {
      throw new EngineRpcError(envelope.error?.code ?? "UNKNOWN", envelope.error?.message ?? "request failed");
    }
    return envelope.result as T;
  }

  listEngines() {
    return this.rpc<{ id: string; engine: string; source_status: string; hash: string }[]>("list_engines", {});
  }

  getEngineLimits() {
    return this.rpc<EngineLimitsResult>("get_engine_limits", {});
  }

  exportWorkspace(options: { include_logs: boolean; anonymise: boolean }) {
    return this.rpc<WorkspaceExportResult>("export_workspace", options);
  }

  previewWorkspaceExport() {
    return this.rpc<{ identity_mentions: { where: string; value: string }[] }>("preview_workspace_export", {});
  }

  downloadUrl(path: string) {
    return `${this.baseUrl}${path}`;
  }

  async uploadFile(file: File) {
    // A server started before the page was updated has no /upload: it
    // answers 404, or drops the connection mid-upload ("Failed to fetch").
    // Say what to do rather than show the browser's bare error.
    const outdated = () => new EngineRpcError(
      "SERVER_OUTDATED",
      "The local server is older than this page and can't take the file. Stop it (Ctrl-C in its terminal), start `slingology-eis serve` again, then choose the file again.",
    );
    let res: Response;
    try {
      res = await fetch(`${this.baseUrl}/upload?filename=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      });
    } catch (e) {
      const reachable = await this.rpc("list_workspaces", {}).then(() => true, () => false);
      if (reachable) throw outdated();
      throw new EngineRpcError("SERVER_UNREACHABLE", `Couldn't reach the local server (${e instanceof Error ? e.message : String(e)}). Is \`slingology-eis serve\` running?`);
    }
    if (res.status === 404) throw outdated();
    const envelope = await res.json();
    if (!envelope.ok) throw new EngineRpcError(envelope.error?.code ?? "UNKNOWN", envelope.error?.message ?? "upload failed");
    return envelope.result as { upload_id: string; filename: string; size: number };
  }

  inspectWorkspaceExport(source: WorkspaceExportSource) {
    return this.rpc<WorkspaceExportSummary>("inspect_workspace_export", source);
  }

  importWorkspace(source: WorkspaceExportSource, name?: string) {
    return this.rpc<{ manifest: WorkspaceManifest; logs_linked: boolean }>("import_workspace", { ...source, name });
  }

  matchImport() {
    return this.rpc<ImportMatchResult>("match_import", {});
  }

  getImportInfo() {
    return this.rpc<ImportInfo>("get_import_info", {});
  }

  listChangedSettings() {
    return this.rpc<{ settings: ChangedSetting[] }>("list_changed_settings", {});
  }

  resetSetting(refId: string) {
    return this.rpc<FleetAnalysis>("reset_setting", { ref_id: refId });
  }

  getJournal() {
    return this.rpc<{ entries: JournalEntry[]; sections?: JournalSection[] }>("get_journal", {});
  }

  getDefaultRules() {
    return this.rpc<RuleSet>("get_default_rules", {});
  }

  ingestLog(file: UploadFile) {
    return this.rpc<IngestResult>("ingest_log", { content_base64: toBase64(file.content), filename: file.filename });
  }

  analyzeFlight(file: UploadFile, engine?: string) {
    return this.rpc<FlightAnalysis>("analyze_flight", {
      content_base64: toBase64(file.content),
      filename: file.filename,
      engine,
    });
  }

  getSeries(file: UploadFile, channels: string[]) {
    return this.rpc<SeriesResult>("get_series", {
      content_base64: toBase64(file.content),
      filename: file.filename,
      channels,
    });
  }

  importFiles(files: UploadFile[], engine?: string) {
    return this.rpc<ImportResult>("import_files", {
      files: files.map((f) => ({ content_base64: toBase64(f.content), filename: f.filename })),
      engine,
    });
  }

  listFlights() {
    return this.rpc<FlightSummary[]>("list_flights", {});
  }

  getFlight(flightId: string) {
    return this.rpc<{
      flight_analysis: FlightAnalysis; insight_set: InsightSet; source_filename: string | null;
      reference_state: ReferenceState; reference_changes: ReferenceChangeMarker[];
      ident?: { start_local?: string | null; tz_abbrev?: string | null } | null;
    }>(
      "get_flight",
      { flight_id: flightId }
    );
  }

  // Trends gets counts with its panels. Settings and the shift badge only need the cached fleet.
  getFleet(includePressureCounts = false) {
    return this.rpc<FleetAnalysis>("get_fleet", { include_pressure_counts: includePressureCounts });
  }

  rebuildFleet() {
    return this.rpc<FleetAnalysis>("rebuild_fleet", {});
  }

  engineStatusSamples(flightId: string, request: { cursor?: string; selection?: string }) {
    return this.rpc<EngineStatusPage>("engine_status_samples", { flight_id: flightId, limit: 1000, ...request });
  }

  laneSamples(flightId: string, start: number, end: number, offset: number) {
    return this.rpc<import("../types/contract").LaneSamples>("lane_samples", { flight_id: flightId, start_s: start, end_s: end, offset });
  }

  getFlightSeries(flightId: string, channels: string[], window?: SeriesWindowRange) {
    return this.rpc<SeriesResult>("get_flight_series", { flight_id: flightId, channels, ...(window ?? {}) });
  }

  listAnnotations(flightId?: string) {
    return this.rpc<{ annotations: Annotation[] }>("list_annotations", flightId ? { flight_id: flightId } : {});
  }

  saveAnnotation(args: { id?: string; flightId: string; ref: AnnotationRef; note: string }) {
    return this.rpc<Annotation>("save_annotation", { id: args.id, flight_id: args.flightId, ref: args.ref, note: args.note });
  }

  deleteAnnotation(id: string) {
    return this.rpc<{ deleted: boolean }>("delete_annotation", { id });
  }

  async listFilters() {
    const res = await this.rpc<{ filters: FilterListEntry[] }>("list_filters", {});
    return {
      ...res,
      filters: res.filters.map((e) => {
        const filter = withTarget(e.filter);
        return { ...e, filter, target_label: e.target_label ?? targetLabel(filter.target, e.limit?.label) };
      }),
    };
  }

  async proposeFilter(target: FilterTarget) {
    const p = await this.rpc<FilterProposal>("propose_filter", { target });
    return { ...p, target: p.target ?? target, existing: p.existing ? withTarget(p.existing) : null };
  }

  previewFilter(filter: LimitFilterDraft) {
    return this.rpc<FilterPreview>("preview_filter", { filter });
  }

  async saveFilter(filter: LimitFilterDraft) {
    return withTarget(await this.rpc<LimitFilter>("save_filter", { filter }));
  }

  deleteFilter(id: string) {
    return this.rpc<{ deleted: boolean }>("delete_filter", { id });
  }

  listRuleOccurrences(rule?: string) {
    return this.rpc<RuleOccurrences>("list_rule_occurrences", rule ? { rule } : {});
  }

  async filterHealth() {
    const res = await this.rpc<{ health: FilterHealth[]; attention_count: number }>("filter_health", {});
    return { ...res, health: res.health.map((h) => withTarget(h)) };
  }

  async reviewFilter(id: string) {
    return withTarget(await this.rpc<LimitFilter>("review_filter", { id }));
  }

  async rebaselineFilter(id: string) {
    return withTarget(await this.rpc<LimitFilter>("rebaseline_filter", { id }));
  }

  async copyFilters(sourceWorkspaceId: string) {
    const res = await this.rpc<CopyFiltersResult>("copy_filters", { source_workspace_id: sourceWorkspaceId });
    return { ...res, skipped: res.skipped.map((s) => withTarget(s)) };
  }

  getChannelRegistry() {
    return this.rpc<ChannelRegistry>("get_channel_registry", {});
  }

  getChartPresets() {
    return this.rpc<ChartPresetsResult>("get_chart_presets", {});
  }

  saveUserPreset(args: { id?: string; label: string; channels: string[]; description?: string }) {
    return this.rpc<ChartPreset>("save_user_preset", { id: args.id, label: args.label, channels: args.channels, description: args.description });
  }

  deleteUserPreset(id: string) {
    return this.rpc<{ deleted: boolean }>("delete_user_preset", { id });
  }

  reorderUserPresets(order: string[]) {
    return this.rpc<{ presets: ChartPreset[] }>("reorder_user_presets", { order });
  }

  listFlightsWithStatus() {
    return this.rpc<{ rows: FlightTableRow[] }>("list_flights_with_status", {});
  }

  excludeFlight(flightId: string, reason: string) {
    return this.rpc<FleetSelectionResult>("exclude_flight", { flight_id: flightId, reason });
  }

  includeFlight(flightId: string) {
    return this.rpc<FleetSelectionResult>("include_flight", { flight_id: flightId });
  }

  previewReferenceMembership(flightId: string, action: "exclude" | "include") {
    return this.rpc<{ changed_flight_ids: string[] }>("preview_reference_membership", { flight_id: flightId, action });
  }

  removeMissingFlight(flightId: string) {
    return this.rpc<{ removed: boolean }>("remove_missing_flight", { flight_id: flightId });
  }

  removeFlight(flightId: string) {
    return this.rpc<{ removed: boolean; scan_result: ScanResult | null }>("remove_flight", { flight_id: flightId });
  }

  removeFlights(flightIds: string[]) {
    return this.rpc<{ removed_flight_ids: string[]; scan_result: ScanResult | null }>("remove_flights", { flight_ids: flightIds });
  }

  listExclusions(enrich?: boolean) {
    return this.rpc<ExclusionsResult>("list_exclusions", { enrich: !!enrich });
  }

  includeExcludedLog(filename: string, reason?: string) {
    return this.rpc<IncludeExcludedResult>(
      "include_excluded_log", { filename, reason }
    );
  }

  previewExcludedLog(filename: string) {
    return this.rpc<{ flight_analysis: FlightAnalysis; source_filename: string; source_format?: LogSourceFormat; filled_share?: number }>("preview_excluded_log", { filename });
  }

  getStorageUsage() {
    return this.rpc<StorageUsage>("get_storage_usage", {});
  }

  getCapabilities() {
    return this.rpc<HostCapabilities>("get_capabilities", {});
  }

  aircraftConfig(params: Record<string, unknown> = {}, files?: UploadFile[]) {
    return this.rpc<ConfigView>("aircraft_config", { ...params,
      files: files?.map(f => ({ filename: f.filename, content_base64: toBase64(f.content) })) });
  }

  getLogChannels() {
    return this.rpc<{ channels: LogChannelRow[] }>("get_log_channels", {});
  }

  setChannelAssignment(raw: string, target: string | null, ignoreValue: number | null = null) {
    return this.rpc<{ channels: LogChannelRow[] }>("set_channel_assignment", { raw, target, ignore_value: ignoreValue });
  }

  getExcludedLogSeries(filename: string, channels: string[]) {
    return this.rpc<SeriesResult>("get_excluded_log_series", { filename, channels });
  }

  listWorkspaces() {
    return this.rpc<WorkspaceRegistryEntry[]>("list_workspaces", {});
  }

  createWorkspace(name: string, engineModel: string, tailNumber?: string) {
    return this.rpc<WorkspaceManifest>("create_workspace", { name, engine_model: engineModel, tail_number: tailNumber });
  }

  switchWorkspace(workspaceId: string) {
    return this.rpc<ActiveWorkspace>("switch_workspace", { workspace_id: workspaceId });
  }

  deleteWorkspace(workspaceId: string) {
    return this.rpc<{ deleted: boolean; workspace_id: string }>("delete_workspace", { workspace_id: workspaceId });
  }

  getActiveWorkspace() {
    return this.rpc<ActiveWorkspace>("get_active_workspace", {});
  }

  addLogFolder(path: string) {
    return this.rpc<WorkspaceManifest>("add_log_folder", { path });
  }

  scanWorkspace(options: ScanOptions = {}) {
    return this.rpc<ScanResult>("scan_workspace", options);
  }

  getScanProgress() {
    return this.rpc<ScanProgress>("get_scan_progress", {});
  }

  drive<T>(op: DriveOp, params: Record<string, unknown> = {}) {
    return this.rpc<T>(op, params);
  }

  getDataLocation() {
    return this.rpc<DataLocation>("get_data_location", {});
  }

  assessDataLocation(target: DataLocationTarget) {
    return this.rpc<DataLocationAssessment>("assess_data_location", locationParams(target));
  }

  changeDataLocation(target: DataLocationTarget) {
    return this.rpc<DataLocationChange>("change_data_location", locationParams(target));
  }

  getDataLocationProgress() {
    return this.rpc<DataLocationProgress>("get_data_location_progress", {});
  }

  retryDataLocation() {
    return this.rpc<DataLocation>("retry_data_location", {});
  }

  getAppSettings() {
    return this.rpc<AppSettings>("get_app_settings", {});
  }

  saveAppSettings(settings: AppSettings) {
    return this.rpc<AppSettings>("save_app_settings", { settings });
  }

  getWorkspaceSettings() {
    return this.rpc<WorkspaceSettings>("get_workspace_settings", {});
  }

  saveWorkspaceSettings(settings: WorkspaceSettings) {
    return this.rpc<WorkspaceSettings>("save_workspace_settings", { settings });
  }

  getTopicHelp(topicIds?: string[]) {
    return this.rpc<TopicHelpResult>("get_topic_help", { topic_ids: topicIds });
  }

  getAircraftSummary() {
    return this.rpc<AircraftSummary>("get_aircraft_summary", {});
  }

  getWorkspaceRules() {
    return this.rpc<WorkspaceRulesResult>("get_workspace_rules", {});
  }

  saveWorkspaceRules(rules: RuleSet) {
    return this.rpc<{ rules: RuleSet }>("save_workspace_rules", { rules });
  }

  applyCardRuleEdit(topicId: string, topic: RuleTopic) {
    return this.rpc<{ rules: RuleSet; journal_entry: JournalEntry | null; changed_flight_ids: string[] }>(
      "apply_card_rule_edit", { topic_id: topicId, topic },
    );
  }

  confirmJournalNotice(entryId: string, notice: string) {
    return this.rpc<JournalEntry>("confirm_journal_notice", { entry_id: entryId, notice });
  }

  updateExclusionReason(flightId: string, reason: string) {
    return this.rpc<unknown>("update_exclusion_reason", { flight_id: flightId, reason });
  }

  revertRuleEdit(entryId: string) {
    return this.rpc<{ rules: RuleSet }>("revert_rule_edit", { entry_id: entryId });
  }

  resetWorkspaceRules() {
    return this.rpc<{ rules: RuleSet }>("reset_workspace_rules", {});
  }

  saveBaselineConfig(baselineConfig: BaselineConfig) {
    return this.rpc<FleetAnalysis>("save_baseline_config", { baseline_config: baselineConfig });
  }

  whatIfRules(candidate: { rules?: RuleSet; baseline_config?: BaselineConfig }) {
    return this.rpc<WhatIfResult>("what_if_rules", candidate);
  }

  setReference(metricId: string, flightIds: string[], label?: string) {
    return this.rpc<BaselineConfig>("set_reference", { metric_id: metricId, flight_ids: flightIds, label });
  }

  clearReference(metricId: string) {
    return this.rpc<BaselineConfig>("clear_reference", { metric_id: metricId });
  }

  previewClearReference(metricId: string) {
    return this.rpc<UnpinPreview>("preview_clear_reference", { metric_id: metricId });
  }

  deleteShiftEvent(eventId: string) {
    return this.rpc<{ shift_history: ShiftEvent[] }>("delete_shift_event", { event_id: eventId });
  }

  getTrendsPanels() {
    return this.rpc<{ panels: TrendsPanel[]; pressure_counts?: Record<string, number> }>("get_trends_panels", {});
  }

  // Spec 16 §5 — notebooks.
  loadStudy(studyId: string) {
    return this.rpc<NotebookStudyView>("load_study", { study_id: studyId });
  }
  listStudies() {
    return this.rpc<{ studies: StudySummary[] }>("list_studies", {});
  }
  deleteStudy(studyId: string) {
    return this.rpc<{ deleted: string }>("delete_study", { study_id: studyId });
  }
  exportStudy(studyId: string, format?: "zip" | "html") {
    return this.rpc<{ filename: string; size: number; download_url: string }>("export_study", { study_id: studyId, ...(format ? { format } : {}) });
  }
  rerunStudyCells(studyId: string) {
    return this.rpc<NotebookRerunResult>("study_cells_rerun", { study_id: studyId });
  }
  flightSetName(flightId: string, name: string | null) {
    return this.rpc<{ flight_id: string; name: string | null; notes: string | null }>("flight_set_name", { flight_id: flightId, name: name ?? "" });
  }
  flightsFind(description: string) {
    return this.rpc<FlightFindResult>("flights_find", { description });
  }
  async identifyFlights() {
    const rows = await this.rpc<{ ident?: unknown }[]>("list_flights", { identify: true });
    return rows.filter((r) => r.ident).length;
  }
  aircraftGet(aircraftId?: string) {
    return this.rpc<AircraftView>("aircraft_get", aircraftId ? { aircraft_id: aircraftId } : {});
  }
  aircraftSet(args: { aircraft_id?: string; aircraft?: Record<string, unknown>; notes?: string }) {
    return this.rpc<AircraftView>("aircraft_set", args);
  }
  aircraftAssign(args: { workspace_id: string; aircraft_id?: string; new_aircraft?: { name: string } }) {
    return this.rpc<AircraftView>("aircraft_assign", args);
  }
  listAircraft() {
    return this.rpc<(AircraftRecord & { workspaces: AircraftWorkspaceRef[] })[]>("list_aircraft", {});
  }
  inboxList(args: { status?: InboxStatus[]; scan?: "auto" | "never" | "always" } = {}) {
    return this.rpc<InboxListing>("inbox_list", args);
  }
  inboxResolve(args: { candidate_id: string; status: InboxStatus; study_id?: string | null; note?: string | null }) {
    return this.rpc<{ candidate: InboxCandidate }>("inbox_resolve", args);
  }
  flightPin(args: { flight_id: string; start_s: number; end_s: number; channels: string[]; note: string | null; question: PinQuestionTarget }) {
    return this.rpc<{ pin: Pin; question: OwnerQuestion | null; where: string }>("flight_pin", args);
  }
  pinsList(args: { status?: InboxStatus[] } = {}) {
    return this.rpc<PinsListing>("pins_list", args);
  }
  questionResolve(args: { question_id: string; status: InboxStatus; study_id?: string | null; note?: string | null }) {
    return this.rpc<{ question: OwnerQuestion }>("question_resolve", args);
  }
  questionEdit(args: { question_id: string; title?: string; note?: string | null }) {
    return this.rpc<{ question: OwnerQuestion }>("question_edit", args);
  }
  studySetTags(args: { study_id: string; tags: string[] }) {
    return this.rpc<{ study: StudySummary }>("study_set_tags", args);
  }
  questionDelete(questionId: string) {
    return this.rpc<{ deleted: string; pins_unassigned: number }>("question_delete", { question_id: questionId });
  }
  pinEdit(args: { pin_id: string; note?: string | null; question?: PinQuestionTarget; channels?: string[] }) {
    return this.rpc<{ pin: Pin; question: OwnerQuestion | null }>("pin_edit", args);
  }
  pinDelete(pinId: string) {
    return this.rpc<{ deleted: string }>("pin_delete", { pin_id: pinId });
  }
  acceptStudyCells(studyId: string, opts: { cell_ids?: string[]; source?: "rerun" | "external" } = {}) {
    return this.rpc<{ study: StudySummary; cells: string[] }>("study_cells_accept", { study_id: studyId, ...opts });
  }
  discardStudyCells(studyId: string, cellIds?: string[]) {
    return this.rpc<{ study: StudySummary; cells: string[] }>("study_cells_discard", { study_id: studyId, ...(cellIds ? { cell_ids: cellIds } : {}) });
  }
  async importStudy(file: File) {
    const up = await this.uploadFile(file);
    return this.rpc<NotebookStudyView>("import_study", { upload_id: up.upload_id });
  }
  runStudyOnMyFlights(studyId: string) {
    return this.rpc<NotebookStudyView>("run_study_on_my_flights", { study_id: studyId });
  }
  analyzeSignal(args: SignalArgs) {
    return this.rpc<SignalResult>("analyze_signal", args);
  }
  forgetStudyFinding(refId: string) {
    return this.rpc<{ removed: boolean }>("forget_study_finding", { ref_id: refId });
  }
}

// The switch point: today this always returns the local-server client.
// When the Pyodide Web Worker adapter (Spec 04 §9.1) exists, this becomes
// the one place that decides — e.g. "is a local server reachable at
// this origin? use LocalServerClient; otherwise (static hosting) use
// BrowserWorkerClient" — no other file needs to change.
//
// The base URL itself has two real cases, not one hardcoded port: when
// the built UI is served *by* the local server (the normal deployment —
// `slingology-eis serve`, `web/dist` and `/rpc` on the same origin),
// same-origin is correct regardless of which --port was used — a fixed
// 127.0.0.1:8420 default would silently break for anyone who ran `serve
// --port <anything else>`. Vite's dev server (`npm run dev`) is the one
// genuine exception — the page's own origin is Vite's port (5173/5174),
// never the Python server's, so dev mode needs the fixed cross-origin
// target `slingology-eis serve`'s own default binds to.
// ── Which host this page runs on (Spec 04 v0.7 §9.5) ──────────────────────
// The page fetches runtime.json before anything else: {"host":"server"} →
// LocalServerClient on the page's origin (Vite dev keeps its fixed
// target); {"host":"browser", …} → the engine in a Web Worker. Missing or
// unreadable: the installation is incomplete — said so, never guessed.

export type Runtime =
  | { host: "server" }
  | { host: "browser"; pyodide: string; pyodide_url: string; engine_wheel: string }
  | { host: "incomplete"; message: string };

let runtimePromise: Promise<{ runtime: Runtime; client: EngineClient }> | null = null;
let resolvedClient: EngineClient | null = null;

async function readRuntime(url: URL): Promise<Runtime | { retry: string }> {
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) return { retry: `${url.href}: HTTP ${res.status}` };
    const r = await res.json();
    if (r.host === "server") return { host: "server" };
    if (r.host === "browser" && r.pyodide && r.pyodide_url && r.engine_wheel) return r;
    return { host: "incomplete", message: `${url.href} names no host this page knows` };
  } catch (e) {
    return { retry: `${url.href} couldn't be read (${e instanceof Error ? e.message : String(e)})` };
  }
}

// Resolved against the app's base, not the document's URL (step 6); a
// failed fetch is tried once more after a short pause — a restored Safari
// tab has been seen to get one 404 that a reload cleared. The message
// names the URL that was tried.
async function loadRuntime(retryDelayMs = 400): Promise<Runtime> {
  const url = appUrl("runtime.json");
  let r = await readRuntime(url);
  if ("retry" in r) {
    await new Promise((ok) => setTimeout(ok, retryDelayMs));
    r = await readRuntime(url);
  }
  return "retry" in r ? { host: "incomplete", message: r.retry } : r;
}

/** Test hook: the runtime read, with no cached answer. */
export const __loadRuntimeForTest = loadRuntime;

class IncompleteClient {
  readonly message: string;
  constructor(message: string) {
    this.message = message;
  }
}

/** The chosen host and its client, once runtime.json has been read. */
export function getRuntime(): Promise<{ runtime: Runtime; client: EngineClient }> {
  if (!runtimePromise) {
    runtimePromise = loadRuntime().then(async (runtime) => {
      let client: EngineClient;
      if (runtime.host === "browser") {
        const { BrowserWorkerClient } = await import("./browserClient");
        const browser = new BrowserWorkerClient(runtime);
        client = browser;
        // Step 6: the site's offline cache — browser host only, never server mode.
        void import("./serviceWorker").then(({ registerSiteWorker }) => registerSiteWorker(() => browser.isBusy()));
      } else if (runtime.host === "server") {
        client = new LocalServerClient(import.meta.env.DEV ? "http://127.0.0.1:8420" : window.location.origin);
      } else {
        client = new IncompleteClient(runtime.message) as unknown as EngineClient;
      }
      resolvedClient = client;
      return { runtime, client };
    });
  }
  return runtimePromise;
}

const incomplete = (message: string) => new EngineRpcError(
  "INSTALLATION_INCOMPLETE", `This installation is incomplete: ${message}. Rebuild or reinstall the app.`);

// One client for every view: calls made before runtime.json has been read
// wait for it, then go to the chosen client. Synchronous members
// (downloadUrl) are only used after a call has already resolved.
const facade = new Proxy({} as EngineClient, {
  get(_t, prop: string) {
    if (resolvedClient) {
      if (resolvedClient instanceof IncompleteClient) {
        const message = resolvedClient.message;
        return () => Promise.reject(incomplete(message));
      }
      const v = (resolvedClient as unknown as Record<string, unknown>)[prop];
      return typeof v === "function" ? (v as (...a: unknown[]) => unknown).bind(resolvedClient) : v;
    }
    return (...args: unknown[]) => getRuntime().then(({ client }) => {
      if (client instanceof IncompleteClient) throw incomplete(client.message);
      const fn = (client as unknown as Record<string, (...a: unknown[]) => unknown>)[prop];
      return typeof fn === "function" ? fn.apply(client, args) : fn;
    });
  },
});

export function getEngineClient(): EngineClient {
  return facade;
}
