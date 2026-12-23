import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import type { BuildStatus } from './api';

const P: Record<string, ReactNode> = {
  box: (<><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></>),
  list: (<><line x1="8" y1="6" x2="21" y2="6" /><line x1="8" y1="12" x2="21" y2="12" /><line x1="8" y1="18" x2="21" y2="18" /><line x1="3" y1="6" x2="3.01" y2="6" /><line x1="3" y1="12" x2="3.01" y2="12" /><line x1="3" y1="18" x2="3.01" y2="18" /></>),
  sliders: (<><line x1="4" y1="21" x2="4" y2="14" /><line x1="4" y1="10" x2="4" y2="3" /><line x1="12" y1="21" x2="12" y2="12" /><line x1="12" y1="8" x2="12" y2="3" /><line x1="20" y1="21" x2="20" y2="16" /><line x1="20" y1="12" x2="20" y2="3" /><line x1="1" y1="14" x2="7" y2="14" /><line x1="9" y1="8" x2="15" y2="8" /><line x1="17" y1="16" x2="23" y2="16" /></>),
  plus: (<><line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></>),
  play: <polygon points="6 3 20 12 6 21 6 3" />,
  edit: (<><path d="M12 20h9" /><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" /></>),
  trash: (<><polyline points="3 6 5 6 21 6" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /></>),
  right: <polyline points="9 18 15 12 9 6" />,
  git: (<><line x1="6" y1="3" x2="6" y2="15" /><circle cx="18" cy="6" r="3" /><circle cx="6" cy="18" r="3" /><path d="M18 9a9 9 0 0 1-9 9" /></>),
  branch: (<><line x1="6" y1="3" x2="6" y2="15" /><circle cx="18" cy="6" r="3" /><circle cx="6" cy="18" r="3" /><path d="M18 9a9 9 0 0 1-9 9" /></>),
  tag: (<><path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" /><line x1="7" y1="7" x2="7.01" y2="7" /></>),
  server: (<><rect x="2" y="2" width="20" height="8" rx="2" /><rect x="2" y="14" width="20" height="8" rx="2" /><line x1="6" y1="6" x2="6.01" y2="6" /><line x1="6" y1="18" x2="6.01" y2="18" /></>),
  key: (<><path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4" /></>),
  search: (<><circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></>),
  x: (<><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></>),
  check: <polyline points="20 6 9 17 4 12" />,
  copy: (<><rect x="9" y="9" width="13" height="13" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></>),
  retry: (<><polyline points="23 4 23 10 17 10" /><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" /></>),
  stop: <rect x="5" y="5" width="14" height="14" rx="2" />,
  file: (<><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /></>),
  wand: (<><path d="m15 4-1 1 1 1-1 1" /><path d="m19 8 1-1-1-1 1-1" /><path d="M3 21 14 10" /><path d="m12.5 7.5 4 4" /></>),
  info: (<><circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12" y2="12" /><line x1="12" y1="8" x2="12.01" y2="8" /></>),
  layers: (<><polygon points="12 2 2 7 12 12 22 7 12 2" /><polyline points="2 17 12 22 22 17" /><polyline points="2 12 12 17 22 12" /></>),
  shield: <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />,
  lock: (<><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></>),
  alert: (<><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" /></>),
};

export function Icon({ n, s }: { n: string; s?: 'sm' | 'xs' | 'chev' }) {
  return (
    <svg className={'ic ' + (s || '')} viewBox="0 0 24 24">
      {P[n]}
    </svg>
  );
}

// ---------------- toast ----------------
type ToastType = 'ok' | 'err' | 'info';
const ToastCtx = createContext<(msg: string, type?: ToastType) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; msg: string; type: ToastType }[]>([]);
  const toast = useCallback((msg: string, type: ToastType = 'info') => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs, { id, msg, type }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 3000);
  }, []);
  return (
    <ToastCtx.Provider value={toast}>
      {children}
      <div className="toasts">
        {items.map((t) => (
          <div key={t.id} className={'toast ' + t.type}>
            <Icon n={t.type === 'ok' ? 'check' : t.type === 'err' ? 'alert' : 'info'} />
            <span>{t.msg}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export async function copyText(s: string, toast?: (m: string, t?: ToastType) => void) {
  try {
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(s);
    else {
      const ta = document.createElement('textarea');
      ta.value = s;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    toast?.('已复制到剪贴板', 'ok');
  } catch {
    toast?.('复制失败', 'err');
  }
}

// ---------------- modal ----------------
export function Modal({ open, onClose, size, title, sub, children, foot, footLeft }: {
  open: boolean; onClose: () => void; size?: 'md' | 'lg'; title: string; sub?: ReactNode;
  children: ReactNode; foot: ReactNode; footLeft?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="overlay open" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className={'modal ' + (size || '')} role="dialog" aria-modal="true">
        <div className="modal-head">
          <div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>
          <button className="icon-btn" onClick={onClose}><Icon n="x" /></button>
        </div>
        <div className="modal-body">{children}</div>
        <div className="modal-foot">{footLeft && <span className="small muted">{footLeft}</span>}<div className="right">{foot}</div></div>
      </div>
    </div>
  );
}

// ---------------- badges ----------------
export function StatusBadge({ s }: { s: BuildStatus }) {
  const active = s === 'cloning' || s === 'building' || s === 'pushing';
  const m: Record<BuildStatus, [string, string]> = {
    succeeded: ['b-green', '成功'], pending: ['b-violet', '排队中'], cloning: ['b-blue', '构建中'],
    building: ['b-blue', '构建中'], pushing: ['b-blue', '构建中'], failed: ['b-red', '失败'], canceled: ['b-gray', '已取消'],
  };
  const [cls, label] = m[s] || ['b-gray', s];
  return (
    <span className={'badge ' + cls}>
      {active && <span className="spinner" />}
      {s === 'succeeded' && <Icon n="check" s="xs" />}
      {s === 'failed' && <Icon n="x" s="xs" />}
      {label}
    </span>
  );
}

export function ArchBadges({ platforms }: { platforms: string[] }) {
  const a = platforms.map((p) => p.replace(/^linux\//, ''));
  return (
    <>
      {a.map((x) => <span key={x} className="badge b-arch">{x}</span>)}
      {a.length > 1 && <> <span className="badge b-indigo">multi</span></>}
    </>
  );
}

export function DfModeBadge({ mode, path, py }: { mode: string | null; path?: string | null; py?: string | null }) {
  return mode === 'auto' ? (
    <span className="badge b-amber"><Icon n="wand" s="xs" />自动生成: Python {py || '3.11-slim'}</span>
  ) : (
    <span className="badge b-indigo"><Icon n="file" s="xs" />自带: {path || 'Dockerfile'}</span>
  );
}

const COLORS = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ec4899', '#8b5cf6'];
export function ProjIcon({ name, id }: { name: string; id: number }) {
  const ini = name.replace(/[^a-z0-9]/gi, '').slice(0, 2).toUpperCase() || 'PB';
  return <div className="proj-ico" style={{ background: COLORS[id % COLORS.length] }}>{ini}</div>;
}

export function highlightDockerfile(src: string): ReactNode[] {
  const kw = /^(FROM|ENV|WORKDIR|COPY|RUN|CMD|EXPOSE|ARG|ENTRYPOINT|USER|LABEL)$/;
  return src.split('\n').map((line, i) => {
    let node: ReactNode = line;
    if (/^\s*#/.test(line)) node = <span className="tk-c">{line}</span>;
    else {
      const m = line.match(/^(\s*)([A-Z]+)(\s.*)?$/);
      if (m && kw.test(m[2])) node = <>{m[1]}<span className="tk-k">{m[2]}</span>{m[3] && <span className="tk-s">{m[3]}</span>}</>;
    }
    return <span key={i}>{node}{i < src.split('\n').length - 1 ? '\n' : ''}</span>;
  });
}

export function logClass(stage: string, text: string): string {
  if (/ERROR|error:|失败|failed/i.test(text) && !/0 failed/.test(text)) return 'err';
  if (/取消|warn/i.test(text)) return 'warn';
  if (text.startsWith('━━')) return 'stage';
  if (text.startsWith('$ ')) return 'cmd';
  if (/成功|pushed|checkout ok/.test(text)) return 'ok';
  if (/^\[manifest\]|^\[target\]/.test(text)) return 'info';
  if (/^\s|^\[pybuild\]|^\[dockerfile\]|digest:/.test(text)) return 'dim';
  return '';
}

export function fmtTime(iso: string | null | undefined, withSeconds = false): string {
  if (!iso) return '—';
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + 'Z');
  const now = new Date();
  const pad = (n: number) => (n < 10 ? '0' : '') + n;
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}` + (withSeconds ? `:${pad(d.getSeconds())}` : '');
  if (withSeconds) return hm;
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return '今天 ' + hm;
  if (diff === 1) return '昨天 ' + hm;
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
}

export function fmtDuration(sec: number | null | undefined): string {
  if (sec == null) return '—';
  const s = Math.round(sec);
  return `${Math.floor(s / 60)}m ${(s % 60 < 10 ? '0' : '') + (s % 60)}s`;
}

export function stripScheme(u: string | null | undefined) {
  return (u || '').replace(/^https?:\/\//, '');
}
