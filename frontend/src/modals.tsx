import { useEffect, useMemo, useState } from 'react';
import { api, type AgentTarget, type BuildTask, type Credential, type DockerfileMode, type GitRef, type Project, type Registry } from './api';
import { DfModeBadge, Icon, Modal, highlightDockerfile, stripScheme, useToast } from './ui';

type Conn = { state: 'idle' | 'testing' | 'ok' | 'bad'; msg: string };

function ConnResult({ c }: { c: Conn }) {
  if (c.state === 'idle') return null;
  if (c.state === 'testing') return <div className="conn-result"><span className="spinner" />{c.msg}</div>;
  return <div className={'conn-result ' + (c.state === 'ok' ? 'ok' : 'bad')}><Icon n={c.state === 'ok' ? 'check' : 'alert'} s="sm" />{c.msg}</div>;
}

// ---------------- 项目 ----------------
export function ProjectModal({ open, project, credentials, registries, onClose, onSaved }: {
  open: boolean; project: Project | null; credentials: Credential[]; registries: Registry[];
  onClose: () => void; onSaved: (created: boolean, id: number) => Promise<void>;
}) {
  const toast = useToast();
  const [name, setName] = useState('');
  const [git, setGit] = useState('');
  const [cred, setCred] = useState('');
  const [reg, setReg] = useState('');
  const [invalid, setInvalid] = useState({ name: false, git: false });
  const [conn, setConn] = useState<Conn>({ state: 'idle', msg: '' });
  const [saving, setSaving] = useState(false);
  const gitCreds = credentials.filter((c) => c.type !== 'registry');

  useEffect(() => {
    if (!open) return;
    setName(project?.name || '');
    setGit(project?.git_url || '');
    setCred(project?.credential_id ? String(project.credential_id) : gitCreds[0] ? String(gitCreds[0].id) : '');
    setReg(project?.registry_id ? String(project.registry_id) : registries[0] ? String(registries[0].id) : '');
    setInvalid({ name: false, git: false });
    setConn({ state: 'idle', msg: '' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, project]);

  const test = async () => {
    if (!git.trim()) { setInvalid((s) => ({ ...s, git: true })); return; }
    setInvalid((s) => ({ ...s, git: false }));
    setConn({ state: 'testing', msg: `正在连接 ${git.trim()} …` });
    try {
      const r = await api.testGit(git.trim(), cred ? Number(cred) : null);
      setConn({ state: r.ok ? 'ok' : 'bad', msg: r.message });
    } catch (e) {
      setConn({ state: 'bad', msg: (e as Error).message });
    }
  };

  const save = async () => {
    const bad = { name: !name.trim(), git: !git.trim() };
    setInvalid(bad);
    if (bad.name || bad.git) return;
    setSaving(true);
    try {
      const data = { name: name.trim(), git_url: git.trim(), credential_id: cred ? Number(cred) : null, registry_id: reg ? Number(reg) : null };
      if (project) {
        await api.updateProject(project.id, data);
        toast('项目已保存', 'ok');
        await onSaved(false, project.id);
      } else {
        const p = await api.createProject(data);
        toast('项目已创建，已生成默认构建目标，可继续新增 Agent', 'ok');
        await onSaved(true, p.id);
      }
      onClose();
    } catch (e) {
      toast((e as Error).message, 'err');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={project ? '编辑项目' : '新建项目'} sub="接入一个内网 GitLab 仓库；Agent 构建目标可在创建后添加"
      foot={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" disabled={saving} onClick={save}>保存项目</button></>}>
      <div className="form-grid">
        <div className={'field full' + (invalid.name ? ' invalid' : '')}><label>项目名称<span className="req">*</span></label>
          <input className="mono" placeholder="例如 enterprise-agent-hub" value={name} onChange={(e) => setName(e.target.value)} autoFocus /><div className="err">请输入项目名称</div></div>
        <div className={'field full' + (invalid.git ? ' invalid' : '')}><label>内网 Git 地址<span className="req">*</span></label>
          <div className="input-btn"><input className="mono" placeholder="git.internal.corp/group/repo.git" value={git} onChange={(e) => setGit(e.target.value)} />
            <button type="button" className="btn" onClick={test}>测试连通性</button></div>
          <div className="err">请输入 Git 地址</div><ConnResult c={conn} /></div>
        <div className="field"><label>Git 凭证</label>
          <select value={cred} onChange={(e) => setCred(e.target.value)}>
            <option value="">无需凭证（公开仓库）</option>
            {gitCreds.map((c) => <option key={c.id} value={c.id}>{c.name} · {c.type === 'ssh_key' ? 'SSH Key' : 'GitLab Access Token'}</option>)}
          </select></div>
        <div className="field"><label>目标镜像仓库</label>
          <select value={reg} onChange={(e) => setReg(e.target.value)}>
            <option value="">默认</option>
            {registries.map((r) => <option key={r.id} value={r.id}>{r.name} · {stripScheme(r.url)}</option>)}
          </select></div>
      </div>
    </Modal>
  );
}

// ---------------- Agent ----------------
export function AgentModal({ open, project, agent, registries, onClose, onSaved }: {
  open: boolean; project: Project | null; agent: AgentTarget | null; registries: Registry[];
  onClose: () => void; onSaved: (pid: number) => Promise<void>;
}) {
  const toast = useToast();
  const [name, setName] = useState('');
  const [image, setImage] = useState('');
  const [ctx, setCtx] = useState('.');
  const [mode, setMode] = useState<DockerfileMode>('custom');
  const [dfPath, setDfPath] = useState('Dockerfile');
  const [py, setPy] = useState('3.11-slim');
  const [dep, setDep] = useState('requirements.txt');
  const [cmd, setCmd] = useState('');
  const [pip, setPip] = useState('');
  const [invalid, setInvalid] = useState(false);
  const [preview, setPreview] = useState<{ filename: string; source: string; content: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setName(agent?.name || '');
    setImage(agent?.image_name || '');
    setCtx(agent?.build_context || '.');
    setMode(agent?.dockerfile_mode || 'custom');
    setDfPath(agent?.dockerfile_path || 'Dockerfile');
    setPy(agent?.python_version || '3.11-slim');
    setDep(agent?.dependency_file || 'requirements.txt');
    setCmd(agent?.start_command && agent.start_command !== 'python main.py' ? agent.start_command : agent ? agent.start_command || '' : '');
    setPip(agent?.pip_index_url || '');
    setInvalid(false);
  }, [open, agent]);

  useEffect(() => {
    if (!open) return;
    const h = setTimeout(() => {
      api.dockerfilePreview({
        name: name.trim() || 'agent', dockerfile_mode: mode, dockerfile_path: dfPath.trim() || 'Dockerfile',
        python_version: py, dependency_file: dep.trim() || 'requirements.txt', start_command: cmd.trim() || 'python main.py',
        pip_index_url: pip.trim() || null, build_context: ctx.trim() || '.',
      }).then(setPreview).catch(() => setPreview(null));
    }, 200);
    return () => clearTimeout(h);
  }, [open, name, mode, dfPath, py, dep, cmd, pip, ctx]);

  if (!project) return null;
  const regUrl = stripScheme(project.registry_url) || stripScheme(registries[0]?.url) || 'registry';
  const effImage = image.trim() || 'ai-platform/' + (name.trim() || 'agent-name');

  const save = async () => {
    if (!name.trim()) { setInvalid(true); return; }
    if (project.agents.some((a) => a.name === name.trim() && a.id !== agent?.id)) {
      setInvalid(true); toast('该项目下已存在同名 Agent', 'err'); return;
    }
    const data = {
      name: name.trim(), image_name: effImage, build_context: ctx.trim() || '.', dockerfile_mode: mode,
      dockerfile_path: dfPath.trim() || 'Dockerfile', python_version: py, dependency_file: dep.trim() || 'requirements.txt',
      pip_index_url: pip.trim() || null, start_command: cmd.trim() || 'python main.py',
    };
    try {
      if (agent) { await api.updateAgent(project.id, agent.id, data); toast(`Agent「${name.trim()}」已保存`, 'ok'); }
      else { await api.createAgent(project.id, data); toast(`已新增 Agent「${name.trim()}」`, 'ok'); }
      await onSaved(project.id);
      onClose();
    } catch (e) {
      toast((e as Error).message, 'err');
    }
  };

  return (
    <Modal open={open} onClose={onClose} size="lg" title={agent ? '编辑 Agent' : '新增 Agent'} sub={`所属项目：${project.name} · ${stripScheme(project.git_url)}`}
      foot={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" onClick={save}>保存</button></>}>
      <div className="split">
        <div className="form-grid">
          <div className={'field' + (invalid ? ' invalid' : '')}><label>Agent 名称<span className="req">*</span></label>
            <input className="mono" placeholder="例如 sales-agent" value={name} onChange={(e) => { setName(e.target.value); setInvalid(false); }} /><div className="err">请输入 Agent 名称</div></div>
          <div className="field"><label>镜像名</label>
            <input className="mono" placeholder={'ai-platform/' + (name.trim() || 'agent-name')} value={image} onChange={(e) => setImage(e.target.value)} />
            <div className="hint">完整地址：<span className="mono">{regUrl}/{effImage}:&lt;tag&gt;</span></div></div>
          <div className="field full"><label>代码目录（Build Context）</label>
            <input className="mono" value={ctx} onChange={(e) => setCtx(e.target.value)} list="amCtxList" />
            <datalist id="amCtxList"><option value="." /><option value="agents/xxx" /></datalist>
            <div className="hint">根目录填 <span className="mono">.</span>（可复用仓库公共代码），独立子目录如 <span className="mono">agents/support</span></div></div>
          <div className="field full"><label>Dockerfile 方式</label>
            <div className="choice-row">
              <button type="button" className={'choice' + (mode === 'custom' ? ' active' : '')} onClick={() => setMode('custom')}><span className="radio" /><span><b>项目自带</b><span className="d">使用仓库中已有的 Dockerfile</span></span></button>
              <button type="button" className={'choice' + (mode === 'auto' ? ' active' : '')} onClick={() => setMode('auto')}><span className="radio" /><span><b>自动生成</b><span className="d">按 Python 版本、依赖与启动命令生成</span></span></button>
            </div></div>
          {mode === 'custom' && <div className="field full"><label>Dockerfile 路径（相对仓库根目录）</label><input className="mono" value={dfPath} onChange={(e) => setDfPath(e.target.value)} /></div>}
          {mode === 'auto' && <>
            <div className="field"><label>Python 版本</label>
              <select value={py} onChange={(e) => setPy(e.target.value)}>{['3.9-slim', '3.10-slim', '3.11-slim', '3.12-slim'].map((v) => <option key={v}>{v}</option>)}</select></div>
            <div className="field"><label>依赖文件（相对代码目录）</label>
              <input className="mono" value={dep} onChange={(e) => setDep(e.target.value)} list="amDepList" />
              <datalist id="amDepList"><option value="requirements.txt" /><option value="pyproject.toml" /></datalist></div>
            <div className="field full"><label>启动命令</label><input className="mono" placeholder="例如 python -m agents.rag.server" value={cmd} onChange={(e) => setCmd(e.target.value)} /></div>
          </>}
        </div>
        <div>
          <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--text-2)', marginBottom: 6 }}>Dockerfile 预览</div>
          <div className="editor" style={{ minHeight: 330, maxHeight: 420 }}>
            <div className="editor-bar"><span style={{ display: 'flex', alignItems: 'center' }}><span className="dots"><i /><i /><i /></span>
              <span>{preview?.filename || (mode === 'custom' ? dfPath : '.pybuild/Dockerfile.' + (name || 'agent'))}</span></span>
              <span>{mode === 'custom' ? '来自仓库' : '平台生成'}</span></div>
            <pre>{preview ? highlightDockerfile(preview.content) : '加载中…'}</pre>
          </div>
        </div>
      </div>
    </Modal>
  );
}

// ---------------- 发起打包 ----------------
export function BuildModal({ open, projects, projectId, preselect, registries, onClose, onStarted }: {
  open: boolean; projects: Project[]; projectId: number | null; preselect: number[] | null; registries: Registry[];
  onClose: () => void; onStarted: (tasks: BuildTask[]) => Promise<void>;
}) {
  const toast = useToast();
  const [pid, setPid] = useState<number | null>(projectId);
  const [refs, setRefs] = useState<GitRef[]>([]);
  const [refIdx, setRefIdx] = useState(0);
  const [sel, setSel] = useState<number[]>([]);
  const [amd, setAmd] = useState(true);
  const [arm, setArm] = useState(true);
  const [tag, setTag] = useState('');
  const [tagTouched, setTagTouched] = useState(false);
  const [starting, setStarting] = useState(false);
  const project = projects.find((p) => p.id === pid) || null;

  useEffect(() => {
    if (!open) return;
    const p = projects.find((x) => x.id === projectId) || projects[0];
    setPid(p ? p.id : null);
    setSel(preselect ? preselect.slice() : p ? p.agents.map((a) => a.id) : []);
    setAmd(true); setArm(true); setTagTouched(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, projectId]);

  useEffect(() => {
    if (!open || !pid) return;
    let alive = true;
    setRefs([]);
    api.refs(pid).then((r) => { if (alive) { setRefs(r.refs); setRefIdx(0); } })
      .catch((e) => { if (alive) toast('读取分支失败：' + (e as Error).message, 'err'); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, pid]);

  const ref = refs[refIdx];
  const defaultTag = useMemo(() => (ref ? ref.name.replace(/\//g, '-') + '-' + ref.sha : ''), [ref]);
  useEffect(() => { if (!tagTouched) setTag(defaultTag); }, [defaultTag, tagTouched]);

  if (!project) {
    return <Modal open={open} onClose={onClose} title="发起打包" foot={<button className="btn" onClick={onClose}>关闭</button>}><div className="empty">请先创建项目</div></Modal>;
  }
  const regUrl = stripScheme(project.registry_url) || stripScheme(registries[0]?.url) || 'registry';
  const selected = project.agents.filter((a) => sel.includes(a.id));
  const effTag = tag.trim() || defaultTag;
  const canStart = selected.length > 0 && (amd || arm) && !starting;

  const changeProject = (id: number) => {
    const p = projects.find((x) => x.id === id);
    setPid(id);
    setSel(p ? p.agents.map((a) => a.id) : []);
    setTagTouched(false);
  };
  const toggle = (id: number, on: boolean) => setSel((s) => (on ? [...s, id] : s.filter((x) => x !== id)));

  const start = async () => {
    if (!canStart) return;
    setStarting(true);
    try {
      const platforms = [...(amd ? ['linux/amd64'] : []), ...(arm ? ['linux/arm64'] : [])];
      const tasks = await api.createBuilds({ project_id: project.id, agent_target_ids: selected.map((a) => a.id), ref: ref?.name || project.default_branch, platforms, image_tag: effTag || null });
      onClose();
      toast(tasks.length > 1 ? `已创建 ${tasks.length} 个打包任务：` + selected.map((a) => a.name).join('、') : `已创建打包任务 #${tasks[0].id}`, 'ok');
      await onStarted(tasks);
    } catch (e) {
      toast((e as Error).message, 'err');
    } finally {
      setStarting(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} size="md" title="发起打包" sub={`${project.name} · ${stripScheme(project.git_url)}`}
      footLeft={selected.length > 1 ? `将创建 ${selected.length} 个独立任务并分别记录日志` : '推送到 ' + (project.registry_name || '默认镜像仓库')}
      foot={<><button className="btn" onClick={onClose}>取消</button>
        <button className="btn btn-primary" disabled={!canStart} onClick={start}><Icon n="play" />{selected.length > 1 ? `批量打包 ${selected.length} 个 Agent` : '开始打包'}</button></>}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div className="bm-grid">
          <div className="field"><label>项目</label>
            <select value={project.id} onChange={(e) => changeProject(Number(e.target.value))}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}{p.agents.length > 1 ? `（${p.agents.length} 个 Agent）` : ''}</option>)}
            </select></div>
          <div className="field"><label>分支 / Tag</label>
            <select value={refIdx} onChange={(e) => { setRefIdx(Number(e.target.value)); setTagTouched(false); }} disabled={!refs.length}>
              {!refs.length && <option>读取中…</option>}
              {refs.map((r, i) => <option key={r.kind + r.name} value={i}>{r.name} · {r.kind === 'tag' ? 'Tag' : '分支'} · {r.sha}</option>)}
            </select></div>
        </div>
        <div>
          <div className="sec-label"><span>选择要打包的 Agent <span className="muted" style={{ fontWeight: 400 }}>已选 {selected.length} / {project.agents.length}</span></span>
            {project.agents.length > 1 && <span className="acts">
              <button type="button" className="btn btn-xs btn-ghost" onClick={() => setSel(project.agents.map((a) => a.id))}>全选</button>
              <button type="button" className="btn btn-xs btn-ghost" onClick={() => setSel([])}>清空</button></span>}
          </div>
          <div className={'agent-pick' + (project.agents.length <= 1 ? ' one' : '')}>
            {!project.agents.length && <div className="muted small">该项目还没有 Agent，请先新增</div>}
            {project.agents.map((g) => {
              const on = sel.includes(g.id);
              return (
                <label key={g.id} className={'ap-item' + (on ? ' on' : '')}>
                  <input type="checkbox" checked={on} onChange={(e) => toggle(g.id, e.target.checked)} />
                  <span style={{ minWidth: 0, flex: 1 }}>
                    <span className="nm">{g.name} <DfModeBadge mode={g.dockerfile_mode} path={g.dockerfile_path} py={g.python_version} /></span>
                    <span className="ds" style={{ display: 'block' }}>ctx: {g.build_context} · {g.image_name}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </div>
        <div>
          <div className="sec-label"><span>目标架构</span></div>
          <div className="arch-opts">
            <label className={'arch-opt' + (amd ? ' on' : '')}><input type="checkbox" checked={amd} onChange={(e) => setAmd(e.target.checked)} /><span><span className="an">linux/amd64</span><div className="ad">x86_64 服务器</div></span></label>
            <label className={'arch-opt' + (arm ? ' on' : '')}><input type="checkbox" checked={arm} onChange={(e) => setArm(e.target.checked)} /><span><span className="an">linux/arm64</span><div className="ad">鲲鹏 / Ampere / 边缘设备</div></span></label>
          </div>
          {amd && arm ? <div className="note"><Icon n="layers" s="sm" />自动合并多架构镜像</div>
            : !amd && !arm ? <div className="note warn"><Icon n="alert" s="sm" />请至少选择一个架构</div>
              : <div className="note" style={{ color: 'var(--text-3)' }}>仅构建 {amd ? 'linux/amd64' : 'linux/arm64'}</div>}
        </div>
        <div className="field"><label>镜像 Tag</label><input className="mono" value={tag} onChange={(e) => { setTag(e.target.value); setTagTouched(true); }} />
          <div className="hint">默认按「分支-短 Commit」自动生成，可直接修改</div></div>
        <div>
          <div className="sec-label"><span>将推送的镜像</span></div>
          <div className="uri-box">
            {selected.length ? selected.map((g) => (
              <div key={g.id} className="uri-row"><span className="ag">{g.name}</span><span className="u">{regUrl}/{g.image_name}:<b>{effTag}</b></span></div>
            )) : <div className="small muted" style={{ padding: '6px 0' }}>请至少勾选一个 Agent</div>}
          </div>
        </div>
      </div>
    </Modal>
  );
}
