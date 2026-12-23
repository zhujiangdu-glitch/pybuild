// PyBuild 后端 API 客户端（类型化）

export type CredentialType = 'gitlab_token' | 'ssh_key' | 'registry';
export type DockerfileMode = 'custom' | 'auto';
export type BuildStatus = 'pending' | 'cloning' | 'building' | 'pushing' | 'succeeded' | 'failed' | 'canceled';

export interface Registry {
  id: number;
  name: string;
  url: string;
  namespace: string | null;
  username: string | null;
  insecure_http: boolean;
  has_password: boolean;
  created_at: string;
}

export interface Credential {
  id: number;
  name: string;
  type: CredentialType;
  username: string | null;
  masked_preview: string;
  created_at: string;
}

export interface AgentTarget {
  id: number;
  project_id: number;
  name: string;
  image_name: string;
  build_context: string;
  dockerfile_mode: DockerfileMode;
  dockerfile_path: string | null;
  python_version: string | null;
  dependency_file: string | null;
  pip_index_url: string | null;
  start_command: string | null;
  created_at: string;
}

export interface AgentTargetInput {
  name: string;
  image_name?: string;
  build_context?: string;
  dockerfile_mode?: DockerfileMode;
  dockerfile_path?: string | null;
  python_version?: string | null;
  dependency_file?: string | null;
  pip_index_url?: string | null;
  start_command?: string | null;
}

export interface Project {
  id: number;
  name: string;
  git_url: string;
  credential_id: number | null;
  registry_id: number | null;
  default_branch: string;
  created_at: string;
  agents: AgentTarget[];
  registry_url: string | null;
  registry_name: string | null;
}

export interface ProjectInput {
  name: string;
  git_url: string;
  credential_id?: number | null;
  registry_id?: number | null;
  default_branch?: string;
}

export interface GitRef {
  name: string;
  kind: 'branch' | 'tag';
  sha: string;
}

export interface RefsResponse {
  default_branch: string;
  refs: GitRef[];
  dry_run: boolean;
}

export interface ConnTestResult {
  ok: boolean;
  message: string;
  detail?: Record<string, unknown> | null;
}

export interface DockerfilePreview {
  filename: string;
  source: 'generated' | 'repository';
  content: string;
}

export interface BuildTask {
  id: number;
  project_id: number | null;
  agent_target_id: number | null;
  ref: string;
  commit_sha: string | null;
  platforms: string[];
  image_tag: string;
  full_image_uri: string;
  status: BuildStatus;
  digests: Record<string, string>;
  duration_sec: number | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  batch_id: string | null;
  retry_of: number | null;
  project_name: string | null;
  agent_name: string | null;
  build_context: string | null;
  dockerfile_mode: string | null;
  dockerfile_path: string | null;
  python_version: string | null;
  dependency_file: string | null;
}

export interface BuildLogLine {
  seq: number;
  stage: string;
  content: string;
  created_at: string;
}

export interface BuildCreateInput {
  project_id: number;
  agent_target_ids: number[];
  ref: string;
  platforms: string[];
  image_tag?: string | null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let msg = `请求失败（${res.status}）`;
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg?: string }) => d.msg).join('；');
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
const put = <T,>(path: string, body: unknown) => request<T>(path, { method: 'PUT', body: JSON.stringify(body) });
const del = (path: string) => request<void>(path, { method: 'DELETE' });

export const api = {
  health: () => request<{ status: string; dry_run: boolean }>('/api/health'),

  listProjects: () => request<Project[]>('/api/projects'),
  createProject: (data: ProjectInput) => post<Project>('/api/projects', data),
  updateProject: (id: number, data: Partial<ProjectInput>) => put<Project>(`/api/projects/${id}`, data),
  deleteProject: (id: number) => del(`/api/projects/${id}`),
  testGit: (git_url: string, credential_id?: number | null) =>
    post<ConnTestResult>('/api/projects/test-git', { git_url, credential_id: credential_id ?? null }),
  refs: (projectId: number) => request<RefsResponse>(`/api/projects/${projectId}/refs`),

  createAgent: (projectId: number, data: AgentTargetInput) => post<AgentTarget>(`/api/projects/${projectId}/agents`, data),
  updateAgent: (projectId: number, agentId: number, data: Partial<AgentTargetInput>) =>
    put<AgentTarget>(`/api/projects/${projectId}/agents/${agentId}`, data),
  deleteAgent: (projectId: number, agentId: number) => del(`/api/projects/${projectId}/agents/${agentId}`),
  dockerfilePreview: (data: Partial<AgentTargetInput> & { dockerfile_mode: DockerfileMode }) =>
    post<DockerfilePreview>('/api/dockerfile/preview', data),

  listBuilds: () => request<BuildTask[]>('/api/builds'),
  getBuild: (id: number) => request<BuildTask>(`/api/builds/${id}`),
  createBuilds: (data: BuildCreateInput) => post<BuildTask[]>('/api/builds', data),
  cancelBuild: (id: number) => post<BuildTask>(`/api/builds/${id}/cancel`),
  retryBuild: (id: number) => post<BuildTask>(`/api/builds/${id}/retry`),
  logs: (id: number) => request<BuildLogLine[]>(`/api/builds/${id}/logs`),
  streamUrl: (id: number) => `/api/builds/${id}/logs/stream`,

  listRegistries: () => request<Registry[]>('/api/registries'),
  createRegistry: (data: { name: string; url: string; namespace?: string | null; username?: string | null; password?: string | null; credential_id?: number | null; insecure_http?: boolean }) =>
    post<Registry>('/api/registries', data),
  testRegistry: (id: number) => post<ConnTestResult>(`/api/registries/${id}/test`),
  testRegistryAdhoc: (data: { url: string; username?: string | null; password?: string | null; credential_id?: number | null }) =>
    post<ConnTestResult>('/api/registries/test', data),
  deleteRegistry: (id: number) => del(`/api/registries/${id}`),

  listCredentials: () => request<Credential[]>('/api/credentials'),
  createCredential: (data: { name: string; type: CredentialType; username?: string | null; secret: string }) =>
    post<Credential>('/api/credentials', data),
  deleteCredential: (id: number) => del(`/api/credentials/${id}`),
};

export const isActive = (s: BuildStatus) => s === 'pending' || s === 'cloning' || s === 'building' || s === 'pushing';
