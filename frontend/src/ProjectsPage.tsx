import { useState } from 'react';
import { api, type AgentTarget, type BuildTask, type Credential, type Project, type Registry } from './api';
import { DfModeBadge, Icon, ProjIcon, StatusBadge, fmtTime, stripScheme, useToast } from './ui';
import { AgentModal, BuildModal, ProjectModal } from './modals';

export function ProjectsPage({ projects, builds, credentials, registries, reload, openTask }: {
  projects: Project[]; builds: BuildTask[]; credentials: Credential[]; registries: Registry[];
  reload: () => Promise<void>; openTask: (id: number) => void;
}) {
  const toast = useToast();
  const [q, setQ] = useState('');
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [projModal, setProjModal] = useState<{ open: boolean; project: Project | null }>({ open: false, project: null });
  const [agentModal, setAgentModal] = useState<{ open: boolean; project: Project | null; agent: AgentTarget | null }>({ open: false, project: null, agent: null });
  const [buildModal, setBuildModal] = useState<{ open: boolean; projectId: number | null; preselect: number[] | null }>({ open: false, projectId: null, preselect: null });

  const isExpanded = (p: Project, idx: number) => expanded[p.id] ?? idx === 0;
  const query = q.trim().toLowerCase();
  const list = projects.filter((p) => !query ||
    (p.name + ' ' + p.git_url + ' ' + p.agents.map((a) => a.name + ' ' + a.image_name).join(' ')).toLowerCase().includes(query));
  const lastOf = (pid: number, aid?: number) => builds.find((t) => t.project_id === pid && (aid === undefined || t.agent_target_id === aid));
  const regUrl = (p: Project) => stripScheme(p.registry_url) || registries[0]?.url || '—';

  const delAgent = async (p: Project, a: AgentTarget) => {
    if (!window.confirm(`确定删除 Agent「${a.name}」？历史构建记录会保留。`)) return;
    try {
      await api.deleteAgent(p.id, a.id);
      toast(`已删除 Agent「${a.name}」，历史构建记录保留`, 'info');
      await reload();
    } catch (e) {
      toast((e as Error).message, 'err');
    }
  };

  return (
    <>
      <div className="page-head">
        <div><h1>项目</h1><p>接入内网 GitLab 仓库，按 Agent 分别打包为 amd64 / arm64 镜像</p></div>
        <div className="page-acts"><button className="btn btn-primary" onClick={() => setProjModal({ open: true, project: null })}><Icon n="plus" />新建项目</button></div>
      </div>
      <div className="toolbar">
        <div className="search"><Icon n="search" /><input placeholder="搜索项目、Agent 或 Git 地址" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <span className="small muted">共 {projects.length} 个项目 · {projects.reduce((a, p) => a + p.agents.length, 0)} 个 Agent</span>
      </div>
      {!list.length && <div className="card empty">{projects.length ? '没有匹配的项目' : '还没有项目，点击「新建项目」接入 GitLab 仓库'}</div>}
      {list.map((p) => {
        const open = isExpanded(p, projects.indexOf(p));
        const last = lastOf(p.id);
        const multi = p.agents.length > 1;
        return (
          <div key={p.id} className={'card proj' + (open ? ' open' : '')}>
            <div className="proj-head" onClick={() => setExpanded((s) => ({ ...s, [p.id]: !open }))}>
              <Icon n="right" s="chev" /><ProjIcon name={p.name} id={p.id} />
              <div className="proj-main">
                <div className="proj-title"><h3>{p.name}</h3>{multi ? <span className="badge b-indigo"><Icon n="layers" s="xs" />{p.agents.length} 个 Agent</span> : <span className="badge b-gray">单目标</span>}</div>
                <div className="proj-meta">
                  <span><Icon n="git" s="sm" /><span className="mono">{stripScheme(p.git_url)}</span></span>
                  <span><Icon n="server" s="sm" /><span className="mono">{regUrl(p)}</span></span>
                  {last ? <span>最近构建 <StatusBadge s={last.status} /> <span className="muted">{fmtTime(last.created_at)}</span></span> : <span className="muted">尚未构建</span>}
                </div>
              </div>
              <div className="proj-acts" onClick={(e) => e.stopPropagation()}>
                <button className="btn btn-sm" onClick={() => setProjModal({ open: true, project: p })}><Icon n="edit" s="sm" />编辑</button>
                <button className="btn btn-sm" onClick={() => setAgentModal({ open: true, project: p, agent: null })}><Icon n="plus" s="sm" />新增 Agent</button>
                <button className="btn btn-sm btn-primary" onClick={() => setBuildModal({ open: true, projectId: p.id, preselect: null })}><Icon n="play" s="sm" />发起打包</button>
              </div>
            </div>
            {open && (
              <div className="agents">
                <div className="agents-head"><span>Agent 列表 · {p.agents.length}</span><span className="muted" style={{ fontWeight: 400 }}>每个 Agent 独立镜像名、代码目录与 Dockerfile</span></div>
                <table>
                  <thead><tr><th>Agent 名称</th><th>目标镜像名</th><th>代码目录</th><th>Dockerfile 方式</th><th>最近构建</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
                  <tbody>
                    {!p.agents.length && <tr><td colSpan={6} className="empty" style={{ padding: 24 }}>还没有 Agent，点击「新增 Agent」添加</td></tr>}
                    {p.agents.map((g) => {
                      const lt = lastOf(p.id, g.id);
                      return (
                        <tr key={g.id}>
                          <td><div className="ag-name">{g.name}</div></td>
                          <td><span className="mono" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>{regUrl(p)}/<br />{g.image_name}</span></td>
                          <td><span className="ctx">{g.build_context}</span>{g.build_context === '.' && <> <span className="small muted">仓库根目录</span></>}</td>
                          <td><DfModeBadge mode={g.dockerfile_mode} path={g.dockerfile_path} py={g.python_version} />{g.dockerfile_mode === 'auto' && <div className="ag-desc mono">{g.dependency_file}</div>}</td>
                          <td>{lt ? <><StatusBadge s={lt.status} /><div className="ag-desc">{fmtTime(lt.created_at)}</div></> : <span className="muted small">—</span>}</td>
                          <td><div className="row-actions">
                            <button className="btn btn-xs btn-soft" onClick={() => setBuildModal({ open: true, projectId: p.id, preselect: [g.id] })}><Icon n="play" s="xs" />打包</button>
                            <button className="btn btn-xs" onClick={() => setAgentModal({ open: true, project: p, agent: g })}><Icon n="edit" s="xs" />编辑</button>
                            <button className="btn btn-xs btn-ghost btn-danger-text" title="删除" onClick={() => delAgent(p, g)}><Icon n="trash" s="xs" />删除</button>
                          </div></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      })}

      <ProjectModal open={projModal.open} project={projModal.project} credentials={credentials} registries={registries}
        onClose={() => setProjModal({ open: false, project: null })}
        onSaved={async (created, id) => { if (created) setExpanded((s) => ({ ...s, [id]: true })); await reload(); }} />
      <AgentModal open={agentModal.open} project={agentModal.project} agent={agentModal.agent} registries={registries}
        onClose={() => setAgentModal({ open: false, project: null, agent: null })}
        onSaved={async (pid) => { setExpanded((s) => ({ ...s, [pid]: true })); await reload(); }} />
      <BuildModal open={buildModal.open} projects={projects} projectId={buildModal.projectId} preselect={buildModal.preselect}
        registries={registries} onClose={() => setBuildModal({ open: false, projectId: null, preselect: null })}
        onStarted={async (tasks) => { await reload(); if (tasks.length) openTask(tasks[0].id); }} />
    </>
  );
}
