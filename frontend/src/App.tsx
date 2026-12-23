import { useCallback, useEffect, useState } from 'react';
import { api, isActive, type BuildTask, type Credential, type Project, type Registry } from './api';
import { Icon, ToastProvider } from './ui';
import { ProjectsPage } from './ProjectsPage';
import { RecordsPage } from './RecordsPage';
import { ConfigPage } from './ConfigPage';

type View = 'projects' | 'records' | 'config';
const VIEWS: Record<View, string> = { projects: '项目', records: '构建记录', config: '基础配置' };
const NAV: [View, string][] = [['projects', 'box'], ['records', 'list'], ['config', 'sliders']];

function Shell() {
  const [view, setView] = useState<View>('projects');
  const [projects, setProjects] = useState<Project[]>([]);
  const [builds, setBuilds] = useState<BuildTask[]>([]);
  const [registries, setRegistries] = useState<Registry[]>([]);
  const [credentials, setCredentials] = useState<Credential[]>([]);
  const [drawerId, setDrawerId] = useState<number | null>(null);
  const [dryRun, setDryRun] = useState<boolean | null>(null);
  const [offline, setOffline] = useState(false);

  const reload = useCallback(async () => {
    try {
      const [p, b, r, c] = await Promise.all([api.listProjects(), api.listBuilds(), api.listRegistries(), api.listCredentials()]);
      setProjects(p); setBuilds(b); setRegistries(r); setCredentials(c);
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => {
    reload();
    api.health().then((h) => setDryRun(h.dry_run)).catch(() => {});
  }, [reload]);

  const running = builds.filter((t) => isActive(t.status)).length;
  useEffect(() => {
    const timer = setInterval(reload, running > 0 ? 1500 : 6000);
    return () => clearInterval(timer);
  }, [running, reload]);

  const go = (v: View) => { setView(v); window.scrollTo(0, 0); };
  const openTask = (id: number) => { setView('records'); setDrawerId(id); };
  const harborOk = registries.length > 0;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></svg></div>
          <div><div className="brand-name">PyBuild</div><div className="brand-sub">Python 多架构镜像打包平台</div></div>
        </div>
        <nav className="nav">
          {NAV.map(([v, icon]) => (
            <button key={v} className={'nav-item' + (view === v ? ' active' : '')} onClick={() => go(v)}>
              <Icon n={icon} /><span>{VIEWS[v]}</span>
              {v === 'records' && <span className="nav-badge">{running || ''}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <span className="dot" style={offline ? { background: '#ef4444' } : undefined} />{offline ? '后端服务未连接' : '构建服务运行中'}<br />
          <span className="mono" style={{ fontSize: 11 }}>{dryRun ? '演示模式 · dry-run' : '内网环境'}</span>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="crumb">PyBuild <span className="muted">/</span> <b>{VIEWS[view]}</b></div>
          <div className="top-right">
            {harborOk && <span className="badge b-green"><span className="dot" style={{ margin: 0, width: 6, height: 6, boxShadow: 'none' }} />{registries[0].name} 已配置</span>}
            <div className="user"><div className="avatar">江</div>江都 朱</div>
          </div>
        </header>
        <main className="content">
          {view === 'projects' && <ProjectsPage projects={projects} builds={builds} credentials={credentials} registries={registries} reload={reload} openTask={openTask} />}
          {view === 'records' && <RecordsPage builds={builds} reload={reload} drawerId={drawerId} setDrawerId={setDrawerId} />}
          {view === 'config' && <ConfigPage registries={registries} credentials={credentials} reload={reload} />}
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return <ToastProvider><Shell /></ToastProvider>;
}
