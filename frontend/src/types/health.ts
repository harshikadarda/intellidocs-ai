export interface HealthChecks {
  api: string;
  config: string;
  database: string;
  ai_provider?: string;
  ai_configured?: boolean;
  openai_configured: boolean;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  phase: string;
  timestamp: string;
  max_upload_size_mb?: number;
  checks: HealthChecks;
}
