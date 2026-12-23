import { useEffect, useRef, useState } from 'react';
import { api, isActive, type BuildLogLine, type BuildStatus, type BuildTask } from './api';
import { ArchBadges, DfModeBadge, Icon, StatusBadge, copyText, fmtDuration, fmtTime, logClass, useToast } from './ui';

type Filter = 'all' | 'active' | 'succeeded' | 'failed' | 'canceled';
const TF: [Filter, string][] = [['all', '全部'], ['active', '构建中'], ['succeeded', '成功'], ['failed', '失败'], ['canceled', '已取消']];
const matchTf = (t: BuildTask, f: Filter) => (f === 'all' ? true : f === 'active' ? isActive(t.status) : t.status === f);

export function RecordsPage({ builds, reload, drawerId, setDrawerId }: {
  builds: BuildTask[]; reload: () => Promise<void>; drawerId: number | null; setDrawerId: (id: number | null) => void;
}) {
  const toast = useToast();
  const [tf, setTf] = useState<Filter>('all');
  const [q, setQ] = useState('');
  const query = q.trim().toLowerCase();
  const list = builds.filter((t) => matchTf(t, tf) && (!query ||
    (`#${t.id} ${t.project_name || ''} ${t.agent_name || ''} ${t.full_image_uri} ${t.ref}`).toLowerCase().includes(query)));

  const cancel = async (id: number) => {
    try { await api.cancelBuild(id); toast(`任务 #${id} 已取消`, 'info'); await reload(); }
    catch (e) { toast((e as Error).message, 'err'); }
  };
  const retry = async (id: number) => {
    try {
      const t = await api.retryBuild(id);
      toast(`已重新发起任务 #${t.id}（重试自 #${id}）`, 'ok');
      await reload();
      setDrawerId(t.id);
    } catch (e) { toast((e as Error).message, 'err'); }
  };

  return (
    <>
      <div className="page-head"><div><h1>构建记录</h1><p>查看打包任务的状态、镜像地址与实时日志</p></div></div>
      <div className="card">
        <div className="filters">
          <div className="tabs">
            {TF.map(([f, label]) => (
              <button key={f} className={'tab' + (tf === f ? ' active' : '')} onClick={() => setTf(f)}>{label}<span className="n">{builds.filter((t) => matchTf(t, f)).length}</span></button>
            ))}
          </div>
          <div className="search" style={{ flexBasis: 300 }}><Icon n="search" /><input placeholder="搜索任务号、项目、Agent 或镜像" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
        {!list.length ? <div className="empty">暂无构建记录</div> : (
          <table className="rec-table">
            <thead><tr><th>任务号</th><th>项目 / Agent</th><th>分支 / Commit</th><th>架构</th><th>镜像地址</th><th>状态</th><th>耗时</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
            <tbody>
              {list.map((t) => (
                <tr key={t.id} onClick={() => setDrawerId(t.id)}>
                  <td><span className="task-id">#{t.id}</span><div className="cell-sub">{fmtTime(t.created_at)}</div></td>
                  <td><div style={{ fontWeight: 600 }}>{t.project_name || '—'}</div><div style={{ marginTop: 3 }}><span className="badge b-indigo mono">{t.agent_name || '—'}</span></div></td>
                  <td><span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}><Icon n={/^v\d/.test(t.ref) ? 'tag' : 'branch'} s="sm" /><span className="mono">{t.ref}</span></span>
                    <div className="cell-sub mono">{(t.commit_sha || '').slice(0, 7)}</div></td>
                  <td><ArchBadges platforms={t.platforms} /></td>
                  <td><div className="img-cell">{t.full_image_uri}</div></td>
                  <td><StatusBadge s={t.status} /></td>
                  <td className="mono" style={{ fontSize: 12 }}>{isActive(t.status) ? '—' : fmtDuration(t.duration_sec)}</td>
                  <td><div className="row-actions" onClick={(e) => e.stopPropagation()}>
                    <button className="btn btn-xs" onClick={() => setDrawerId(t.id)}>查看日志</button>
                    {isActive(t.status)
                      ? <button className="btn btn-xs btn-ghost btn-danger-text" onClick={() => cancel(t.id)}>取消</button>
                      : <button className="btn btn-xs btn-ghost" onClick={() => retry(t.id)}><Icon n="retry" s="xs" />重试</button>}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <TaskDrawer taskId={drawerId} builds={builds} onClose={() => setDrawerId(null)} reload={reload} onOpen={setDrawerId} />
    </>
  );
}

type LogFilter = 'all' | 'clone' | 'build' | 'push' | 'error';
const LF: [LogFilter, string][] = [['all', '全部'], ['clone', '拉取代码'], ['build', '构建'], ['push', '推送'], ['error', '错误']];

function stepIndex(status: BuildStatus, logs: BuildLogLine[]): number {
  if (status === 'succeeded') return 4;
  if (status === 'pending') return -1;
  const stages = logs.map((l) => l.stage);
  if (stages.includes('done')) return 3;
  if (status === 'pushing' || stages.includes('push')) return 2;
  if (status === 'building' || stages.includes('build')) return 1;
  return 0;
}

function Steps({ task, logs }: { task: BuildTask; logs: BuildLogLine[] }) {
  const names = ['拉取代码', '多架构构建', '推送仓库', '完成'];
  const cur = stepIndex(task.status, logs);
  return (
    <div className="steps">
      {names.map((n, i) => {
        let cls = '';
        if (task.status === 'succeeded' || i < cur) cls = 'done';
        else if (i === cur) cls = task.status === 'failed' ? 'fail' : task.status === 'canceled' ? 'cancel' : isActive(task.status) ? 'active' : '';
        return (
          <div key={n} className={'step ' + cls}>
            <div className="c">{cls === 'done' ? <Icon n="check" s="sm" /> : cls === 'fail' ? <Icon n="x" s="sm" /> : cls === 'cancel' ? <Icon n="stop" s="xs" /> : cls === 'active' ? <span className="spinner" /> : String(i + 1)}</div>
            <span>{n}</span>
          </div>
        );
      })}
    </div>
  );
}

function TaskDrawer({ taskId, builds, onClose, reload, onOpen }: {
  taskId: number | null; builds: BuildTask[]; onClose: () => void; reload: () => Promise<void>; onOpen: (id: number) => void;
}) {
  const toast = useToast();
  const [task, setTask] = useState<BuildTask | null>(null);
  const [logs, setLogs] = useState<BuildLogLine[]>([]);
  const [filter, setFilter] = useState<LogFilter>('all');
  const bodyRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const open = taskId != null;

  useEffect(() => {
    if (taskId == null) return;
    setLogs([]);
    setFilter('all');
    stick.current = true;
    let es: EventSource | null = null;
    let closed = false;
    const addLogs = (items: BuildLogLine[]) => setLogs((prev) => {
      const have = new Set(prev.map((l) => l.seq));
      const add = items.filter((l) => !have.has(l.seq));
      if (!add.length) return prev;
      return [...prev, ...add].sort((a, b) => a.seq - b.seq);
    });
    api.getBuild(taskId).then((t) => { if (!closed) setTask(t); }).catch(() => {});
    es = new EventSource(api.streamUrl(taskId));
    es.addEventListener('task', (e) => { try { setTask(JSON.parse((e as MessageEvent).data)); } catch { /* ignore */ } });
    es.addEventListener('log', (e) => { try { addLogs([JSON.parse((e as MessageEvent).data)]); } catch { /* ignore */ } });
    es.addEventListener('status', () => { api.getBuild(taskId).then((t) => { if (!closed) setTask(t); }).catch(() => {}); });
    es.addEventListener('end', (e) => {
      try {
        const d = JSON.parse((e as MessageEvent).data);
        if (d.task) setTask(d.task);
        else api.getBuild(taskId).then((t) => { if (!closed) setTask(t); }).catch(() => {});
      } catch { /* ignore */ }
      es?.close();
      reload();
    });
    es.onerror = () => {
      // 连接中断时退回一次性拉取
      api.logs(taskId).then((ls) => { if (!closed) addLogs(ls); }).catch(() => {});
      api.getBuild(taskId).then((t) => { if (!closed) setTask(t); }).catch(() => {});
    };
    return () => { closed = true; es?.close(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskId]);

  // 列表轮询时同步任务状态（例如其他地方取消）
  useEffect(() => {
    if (taskId == null) return;
    const b = builds.find((x) => x.id === taskId);
    if (b && task && b.status !== task.status) setTask(b);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [builds]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape' && open) onClose(); };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [open, onClose]);

  useEffect(() => {
    const el = bodyRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [logs, filter]);

  const t = task && task.id === taskId ? task : builds.find((x) => x.id === taskId) || null;
  const active = t ? isActive(t.status) : false;
  const shown = logs.filter((l) => {
    const cls = logClass(l.stage, l.content);
    if (filter === 'all') return true;
    if (filter === 'error') return cls === 'err' || cls === 'warn';
    return l.stage === filter;
  });

  const cancel = async () => {
    if (!t) return;
    try { await api.cancelBuild(t.id); toast(`任务 #${t.id} 已取消`, 'info'); setTask(await api.getBuild(t.id)); await reload(); }
    catch (e) { toast((e as Error).message, 'err'); }
  };
  const retry = async () => {
    if (!t) return;
    try { const n = await api.retryBuild(t.id); toast(`已重新发起任务 #${n.id}（重试自 #${t.id}）`, 'ok'); await reload(); onOpen(n.id); }
    catch (e) { toast((e as Error).message, 'err'); }
  };

  const digests = t ? Object.entries(t.digests || {}) : [];
  return (
    <>
      <div className={'drawer-mask' + (open ? ' open' : '')} onClick={onClose} />
      <aside className={'drawer' + (open ? ' open' : '')}>
        {t && (
          <>
            <div className="drawer-head">
              <button className="icon-btn" title="关闭" onClick={onClose}><Icon n="x" /></button>
              <h2>#{t.id}</h2><span style={{ fontWeight: 600 }}>{t.project_name}</span>
              <span className="badge b-indigo mono">{t.agent_name}</span><StatusBadge s={t.status} /><span className="sp" />
              {active
                ? <button className="btn btn-sm btn-danger-text" onClick={cancel}><Icon n="stop" s="sm" />取消构建</button>
                : <button className="btn btn-sm" onClick={retry}><Icon n="retry" s="sm" />重新构建</button>}
            </div>
            <div className="drawer-body">
              <Steps task={t} logs={logs} />
              <div className="d-grid">
                <div className="term">
                  <div className="term-bar">
                    <span className="dots"><i /><i /><i /></span>
                    <span className="ttl">build #{t.id} · {t.agent_name} · {t.platforms.join(', ')}</span>
                    <span style={{ flex: 1 }} />
                    {LF.map(([f, label]) => <button key={f} className={'term-btn' + (filter === f ? ' on' : '')} onClick={() => setFilter(f)}>{label}</button>)}
                    <button className="term-btn" onClick={() => copyText(logs.map((l) => l.content).join('\n'), toast)}><Icon n="copy" s="xs" />复制日志</button>
                  </div>
                  <div className="term-body" ref={bodyRef} onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
                    {shown.map((l) => (
                      <div key={l.seq} className={'ln ' + logClass(l.stage, l.content)}>
                        <span className="no">{l.seq}</span><span className="ts">{fmtTime(l.created_at, true)}</span><span className="tx">{l.content}</span>
                      </div>
                    ))}
                    {active && filter === 'all' && <div className="ln"><span className="no" /><span className="cursor" /></div>}
                  </div>
                  <div className="term-foot"><span>{logs.length} 行</span><span>{active ? '实时流式输出中' : '已结束'}</span></div>
                </div>
                <div>
                  <div className="info-card"><h3><Icon n="info" s="sm" />任务信息</h3><div className="bd">
                    <div className="kv"><span>项目</span><span>{t.project_name}</span></div>
                    <div className="kv"><span>Agent</span><span className="mono">{t.agent_name}</span></div>
                    <div className="kv"><span>代码目录</span><span className="mono">{t.build_context || '.'}</span></div>
                    <div className="kv"><span>Dockerfile</span><span><DfModeBadge mode={t.dockerfile_mode} path={t.dockerfile_path} py={t.python_version} /></span></div>
                    <div className="kv"><span>分支 / Commit</span><span className="mono">{t.ref} @ {(t.commit_sha || '').slice(0, 7)}</span></div>
                    <div className="kv"><span>架构</span><span><ArchBadges platforms={t.platforms} /></span></div>
                    <div className="kv"><span>开始时间</span><span>{fmtTime(t.started_at || t.created_at)}</span></div>
                    <div className="kv"><span>耗时</span><span className="mono">{active ? '—' : fmtDuration(t.duration_sec)}</span></div>
                    {t.retry_of && <div className="kv"><span>重试自</span><span className="mono">#{t.retry_of}</span></div>}
                    {t.error_message && t.status === 'failed' && <div className="kv"><span>错误</span><span style={{ color: 'var(--failed)' }}>{t.error_message}</span></div>}
                  </div></div>
                  <div className="info-card"><h3><Icon n="box" s="sm" />镜像产物</h3><div className="bd">
                    <div className="small muted" style={{ margin: '4px 0 6px' }}>完整镜像地址</div>
                    <div className="copy-row"><span>{t.full_image_uri}</span><button className="icon-btn" title="复制" onClick={() => copyText(t.full_image_uri, toast)}><Icon n="copy" s="sm" /></button></div>
                    <div style={{ marginTop: 10 }}>
                      {t.status === 'succeeded' && digests.length ? digests.map(([k, v]) => (
                        <div key={k} style={{ marginBottom: 6 }}>
                          <span className="badge b-arch">{k === 'index' ? 'manifest list' : k.replace(/^linux\//, '')}</span>
                          <div className="digest" style={{ cursor: 'pointer' }} title="点击复制" onClick={() => copyText(v, toast)}>{v}</div>
                        </div>
                      )) : <div className="small muted">{active ? '构建完成后生成各架构 Digest' : '无产物'}</div>}
                    </div>
                  </div></div>
                </div>
              </div>
            </div>
          </>
        )}
      </aside>
    </>
  );
}
