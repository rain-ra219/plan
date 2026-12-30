// Shared response types for the console and its lazy-loaded views.
export type Module = {
  id: string;
  name: string;
  version: string;
  enabled: boolean;
  status: string;
  last_error?: string | null;
  capabilities: string[];
  manifest: { configSchema?: Record<string, string> };
};

export type Capability = {
  id: number;
  name: string;
  description: string;
  provider_module_id: string;
  fallback_module_id?: string | null;
  enabled: boolean;
};

export type ToolManifest = {
  id: string;
  name: string;
  version: string;
  type: string;
  enabled: boolean;
  description?: string;
  provides: string[];
  uses: string[];
  path: string;
  registryStatus: string;
  registryProblems: string[];
};

export type McpServer = {
  id: string;
  name: string;
  transport: string;
  endpoint_url: string;
  auth_type: string;
  has_auth_token: boolean;
  protocol_version: string;
  protocol_mode: string;
  server_info: Record<string, unknown>;
  capabilities: Record<string, unknown>;
  instructions?: string;
  enabled: boolean;
  status: string;
  last_error?: string | null;
  last_connected_at?: string | null;
  tools: Array<{
    name: string;
    description?: string;
    inputSchema?: Record<string, unknown>;
  }>;
  created_at: string;
  updated_at: string;
};

export type McpMapping = {
  id: number;
  server_id: string;
  tool_name: string;
  capability: string;
  enabled: boolean;
  chat_enabled: boolean;
  read_only: boolean;
  allowed_roles?: string[];
  created_at: string;
  updated_at: string;
};

export type McpCallLog = {
  id: number;
  server_id: string;
  tool_name: string;
  capability?: string | null;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  status: string;
  error_message?: string | null;
};

export type Dashboard = {
  reportDate: string;
  timedRuns: number;
  todayTasks: number;
  todaySuccess: number;
  todayPartialSuccess: number;
  todayFailed: number;
  avgDurationMs: number;
  abnormalModules: Array<Record<string, unknown>>;
  recentRuns: Pick<WorkflowRun, "id" | "workflow_id" | "status" | "duration_ms" | "started_at">[];
  recentLogs: TaskLog[];
};

export type WorkflowRun = {
  id: string;
  workflow_id: string;
  status: string;
  input_summary?: string;
  output_summary?: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  error_message?: string;
};

export type WorkflowDefinition = {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  definition: {
    steps?: Array<{
      capability: string;
      module: string;
      target?: string;
    }>;
  };
};

export type TaskLog = {
  id: number;
  task_id: string;
  workflow_id: string;
  workflow_run_id: string;
  module_id: string;
  capability: string;
  input_summary?: string;
  output_summary?: string;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  status: string;
  error_message?: string;
  retry_count: number;
};

export type UploadHistory = {
  workflow_run_id: string;
  workflow_id: string;
  status: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  submitted_by?: string;
  note?: string;
  submission_channel?: string;
  filename: string;
  file_id?: string;
  size_bytes: number;
  rows: number;
  lead_count: number;
  customer_count: number;
  tables: Array<{
    module_id: string;
    capability: string;
    target: string;
    rows: number;
    status: string;
    duration_ms: number;
    error_message?: string;
    created?: number;
    updated?: number;
    unmapped_created?: number;
  }>;
  error_message?: string;
};

export type FeishuBase = {
  id: string;
  name: string;
  app_token: string;
  description?: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type FeishuTableConfig = {
  id: string;
  base_id: string;
  base_name?: string;
  app_token?: string;
  name: string;
  table_id: string;
  purpose: string;
  field_mapping: Record<string, unknown>;
  created_at: string;
  updated_at: string;
};

export type IntakeListener = {
  id: string;
  name: string;
  base_id?: string | null;
  table_config_id?: string | null;
  workflow_id: string;
  enabled: boolean;
  interval_seconds: number;
  status: string;
  last_scan_at?: string;
  next_scan_at?: string;
  last_error?: string;
  status_field: string;
  file_field: string;
  submitter_field: string;
  note_field: string;
  product_name_field: string;
  product_category_field: string;
  product_image_field: string;
  prompt_field: string;
  aspect_ratio_field: string;
  reference_image_field: string;
  product_description_field: string;
  reference_style_field: string;
  final_prompt_field: string;
  result_field: string;
  run_id_field: string;
  error_field: string;
  processed_at_field: string;
  pending_value: string;
  processing_value: string;
  success_value: string;
  partial_value: string;
  failed_value: string;
  table_name?: string;
  table_id?: string;
  base_name?: string;
  app_token?: string;
};

export type IntakeRun = {
  id: string;
  listener_id: string;
  listener_name?: string;
  trigger_type: string;
  status: string;
  scanned_count: number;
  processed_count: number;
  success_count: number;
  partial_count: number;
  failed_count: number;
  skipped_count: number;
  error_message?: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  records: Array<{
    remote_record_id: string;
    filename?: string;
    submitted_by?: string;
    note?: string;
    workflow_run_id?: string;
    status: string;
    error_message?: string;
    created_at: string;
  }>;
};

export type QueueTask = {
  id: string;
  source: string;
  workflow_id: string;
  listener_id?: string | null;
  intake_run_id?: string | null;
  remote_record_id?: string | null;
  workflow_run_id?: string | null;
  status: string;
  priority: number;
  attempt_count: number;
  max_attempts: number;
  run_after?: string | null;
  created_at: string;
  updated_at: string;
  started_at?: string | null;
  ended_at?: string | null;
  error_message?: string | null;
};

export type Lead = {
  id: string;
  source_platform?: string;
  inquiry_time?: string;
  customer_name?: string;
  contact_person?: string;
  region?: string;
  contact?: string;
  product_title?: string;
  quantity?: string;
  missing_info?: string;
  intent_level?: string;
  suggested_reply?: string;
  customer_id: string;
  status: string;
};

export type Customer = {
  id: string;
  customer_name?: string;
  contact_person?: string;
  region?: string;
  contact?: string;
  source_platform?: string;
  lead_count: number;
  pending_count: number;
  latest_inquiry_time?: string;
  customer_status?: string;
  key_reason?: string;
  summary?: string;
};

export type ProductTask = {
  detail?: {
    planner?: string;
    layout?: string;
    concept: boolean;
    style?: string;
    dispatched?: boolean;
    pages: {title?: string; copy?: string; scene?: string; labels?: {position:string; text:string}[]; approved_prompt?: string; prompt?: string; url?: string; error?: string; job?: string}[];
  };
  id: string;
  product_name?: string;
  product_category?: string;
  prompt?: string;
  main_image_ratio?: string;
  has_reference?: number;
  main_image_resolution?: string | null;
  main_image_status?: string;
  copy_status?: string;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
  main_image_url?: string;
  main_image_asset?: {
    id: string;
    path: string;
    asset_type: string;
    created_at: string;
  } | null;
};
