import { useEffect, useState } from 'react';
import { api, type Credential, type CredentialType, type Registry } from './api';
import { Icon, Modal, fmtTime, stripScheme, useToast } from './ui';

const CRED_LABEL: Record<CredentialType, string> = { gitlab_token: 'GitLab Access Token', ssh_key: 'SSH Key', registry: 'Harbor Robot 账号' };
const CRED_USE: Record<CredentialType, string> = { gitlab_token: 'Git 拉取', ssh_key: 'Git 拉取', registry: '镜像推送' };

export function ConfigPage({ registries, credentials, reload }: { registries: Registry[]; credentials: Credential[]; reload: () => Promise<void> }) {
  const toast = useToast();
  const [testing, setTesting] = useState<Record<number, boolean>>({});
  const [status, setStatus] = useState<Record<number, 'ok' | 'bad'>>({});
  const [regOpen, setRegOpen] = useState(false);
  const [credOpen, setCredOpen] = useState(false);

  const test = async (r: Registry) => {
    setTesting((s) => ({ ...s, [r.id]: true }));
    try {
      const res = await api.testRegistry(r.id);
      setStatus((s) => ({ ...s, [r.id]: res.ok ? 'ok' : 'bad' }));
      toast(res.ok ? `${r.name} 连接正常` : `${r.name}：${res.message}`, res.ok ? 'ok' : 'err');
    } catch (e) {
      setStatus((s) => ({ ...s, [r.id]: 'bad' }));
      toast((e as Error).message, 'err');
    } finally {
      setTesting((s) => ({ ...s, [r.id]: false }));
    }
  };

  return (
    <>
      <div className="page-head"><div><h1>基础配置</h1><p>管理私有镜像仓库与 Git / 仓库访问凭证</p></div></div>
      <div className="card cfg-card">
        <div className="cfg-head"><div><h2><Icon n="server" />私有镜像仓库</h2><p>打包完成后推送镜像的目标仓库</p></div>
          <button className="btn btn-primary btn-sm" onClick={() => setRegOpen(true)}><Icon n="plus" s="sm" />新增仓库</button></div>
        <table>
          <thead><tr><th>名称</th><th>地址</th><th>访问账号</th><th>状态</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
          <tbody>
            {!registries.length && <tr><td colSpan={5} className="empty">还没有镜像仓库</td></tr>}
            {registries.map((r) => (
              <tr key={r.id}>
                <td style={{ fontWeight: 600 }}>{r.name}</td>
                <td className="mono" style={{ fontSize: 12.5 }}>{stripScheme(r.url)}{r.namespace ? '/' + r.namespace : ''}</td>
                <td>{r.username || <span className="muted">—</span>}</td>
                <td>{testing[r.id] ? <span className="badge b-blue"><span className="spinner" />测试中</span>
                  : status[r.id] === 'ok' ? <span className="badge b-green"><Icon n="check" s="xs" />连接正常</span>
                    : status[r.id] === 'bad' ? <span className="badge b-red"><Icon n="x" s="xs" />连接失败</span>
                      : <span className="badge b-gray">未测试</span>}</td>
                <td><div className="row-actions"><button className="btn btn-xs" disabled={testing[r.id]} onClick={() => test(r)}>测试连通性</button></div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card cfg-card">
        <div className="cfg-head"><div><h2><Icon n="key" />Git 与仓库凭证</h2><p>用于拉取内网 GitLab 代码与推送镜像</p></div>
          <button className="btn btn-primary btn-sm" onClick={() => setCredOpen(true)}><Icon n="plus" s="sm" />新增凭证</button></div>
        <table>
          <thead><tr><th>名称</th><th>类型</th><th>用途</th><th>凭证内容</th><th>创建时间</th></tr></thead>
          <tbody>
            {!credentials.length && <tr><td colSpan={5} className="empty">还没有凭证</td></tr>}
            {credentials.map((c) => (
              <tr key={c.id}>
                <td style={{ fontWeight: 600 }}>{c.name}</td>
                <td><span className="badge b-gray">{CRED_LABEL[c.type]}</span></td>
                <td>{CRED_USE[c.type]}</td>
                <td><span className="mono" style={{ fontSize: 12.5 }}><Icon n="lock" s="xs" /> {c.masked_preview}</span></td>
                <td>{fmtTime(c.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="cfg-note"><Icon n="shield" s="sm" />所有凭证使用 AES-GCM 加密存储，页面不显示明文，仅在构建时由服务端解密使用。</div>
      </div>
      <RegistryModal open={regOpen} credentials={credentials} onClose={() => setRegOpen(false)} onSaved={reload} />
      <CredentialModal open={credOpen} onClose={() => setCredOpen(false)} onSaved={reload} />
    </>
  );
}

function RegistryModal({ open, credentials, onClose, onSaved }: { open: boolean; credentials: Credential[]; onClose: () => void; onSaved: () => Promise<void> }) {
  const toast = useToast();
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [ns, setNs] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [cred, setCred] = useState('');
  const [insecure, setInsecure] = useState(false);
  const [invalid, setInvalid] = useState({ name: false, url: false });
  const [conn, setConn] = useState<{ state: string; msg: string }>({ state: 'idle', msg: '' });
  const regCreds = credentials.filter((c) => c.type === 'registry');

  useEffect(() => {
    if (!open) return;
    setName(''); setUrl(''); setNs(''); setUsername(''); setPassword(''); setCred(''); setInsecure(false);
    setInvalid({ name: false, url: false }); setConn({ state: 'idle', msg: '' });
  }, [open]);

  const test = async () => {
    if (!url.trim()) { setInvalid((s) => ({ ...s, url: true })); return; }
    setConn({ state: 'testing', msg: `正在连接 ${url.trim()} …` });
    try {
      const r = await api.testRegistryAdhoc({ url: url.trim(), username: username || null, password: password || null, credential_id: !password && cred ? Number(cred) : null });
      setConn({ state: r.ok ? 'ok' : 'bad', msg: r.message });
    } catch (e) { setConn({ state: 'bad', msg: (e as Error).message }); }
  };
  const save = async () => {
    const bad = { name: !name.trim(), url: !url.trim() };
    setInvalid(bad);
    if (bad.name || bad.url) return;
    try {
      await api.createRegistry({ name: name.trim(), url: url.trim(), namespace: ns.trim() || null, username: username.trim() || null, password: password || null,
        credential_id: !password && cred ? Number(cred) : null, insecure_http: insecure });
      toast('镜像仓库已添加', 'ok');
      await onSaved();
      onClose();
    } catch (e) { toast((e as Error).message, 'err'); }
  };

  return (
    <Modal open={open} onClose={onClose} title="新增镜像仓库" sub="Harbor 或 Docker Registry"
      foot={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" onClick={save}>保存</button></>}>
      <div className="form-grid">
        <div className={'field' + (invalid.name ? ' invalid' : '')}><label>名称<span className="req">*</span></label><input placeholder="例如 Harbor 主仓库" value={name} onChange={(e) => setName(e.target.value)} /><div className="err">请输入名称</div></div>
        <div className="field"><label>命名空间（可选）</label><input className="mono" placeholder="例如 ai-platform" value={ns} onChange={(e) => setNs(e.target.value)} /></div>
        <div className={'field full' + (invalid.url ? ' invalid' : '')}><label>仓库地址<span className="req">*</span></label>
          <div className="input-btn"><input className="mono" placeholder="harbor.internal.corp" value={url} onChange={(e) => setUrl(e.target.value)} /><button type="button" className="btn" onClick={test}>测试连通性</button></div>
          <div className="err">请输入仓库地址</div>
          {conn.state !== 'idle' && <div className={'conn-result ' + (conn.state === 'ok' ? 'ok' : conn.state === 'bad' ? 'bad' : '')}>{conn.state === 'testing' ? <span className="spinner" /> : <Icon n={conn.state === 'ok' ? 'check' : 'alert'} s="sm" />}{conn.msg}</div>}
        </div>
        <div className="field"><label>用户名（可选）</label><input className="mono" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="robot$pybuild+pusher" /></div>
        <div className="field"><label>密码 / Token（可选）</label><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="加密保存，不回显" /></div>
        {!password && regCreds.length > 0 && <div className="field full"><label>或引用已有仓库凭证</label>
          <select value={cred} onChange={(e) => setCred(e.target.value)}><option value="">不使用</option>{regCreds.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></div>}
        <div className="field full"><label style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 400 }}><input type="checkbox" checked={insecure} onChange={(e) => setInsecure(e.target.checked)} />使用 HTTP（非 HTTPS）访问</label></div>
      </div>
    </Modal>
  );
}

function CredentialModal({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => Promise<void> }) {
  const toast = useToast();
  const [name, setName] = useState('');
  const [type, setType] = useState<CredentialType>('gitlab_token');
  const [username, setUsername] = useState('');
  const [secret, setSecret] = useState('');
  const [invalid, setInvalid] = useState({ name: false, secret: false });
  useEffect(() => { if (open) { setName(''); setType('gitlab_token'); setUsername(''); setSecret(''); setInvalid({ name: false, secret: false }); } }, [open]);
  const save = async () => {
    const bad = { name: !name.trim(), secret: !secret.trim() };
    setInvalid(bad);
    if (bad.name || bad.secret) return;
    try {
      await api.createCredential({ name: name.trim(), type, username: username.trim() || null, secret });
      toast('凭证已加密保存', 'ok');
      await onSaved();
      onClose();
    } catch (e) { toast((e as Error).message, 'err'); }
  };
  return (
    <Modal open={open} onClose={onClose} title="新增凭证" sub="凭证保存后将加密存储，不再显示明文"
      foot={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" onClick={save}>保存凭证</button></>}>
      <div className="form-grid">
        <div className={'field full' + (invalid.name ? ' invalid' : '')}><label>凭证名称<span className="req">*</span></label><input placeholder="例如 GitLab 团队只读 Token" value={name} onChange={(e) => setName(e.target.value)} /><div className="err">请输入凭证名称</div></div>
        <div className="field"><label>类型</label>
          <select value={type} onChange={(e) => setType(e.target.value as CredentialType)}>
            <option value="gitlab_token">GitLab Access Token</option><option value="ssh_key">SSH Key</option><option value="registry">Harbor Robot 账号</option>
          </select></div>
        <div className="field"><label>用途</label><input value={CRED_USE[type]} readOnly /></div>
        {type !== 'gitlab_token' && <div className="field full"><label>用户名（可选）</label><input className="mono" value={username} onChange={(e) => setUsername(e.target.value)} placeholder={type === 'ssh_key' ? 'git' : 'robot$pybuild+pusher'} /></div>}
        <div className={'field full' + (invalid.secret ? ' invalid' : '')}><label>{type === 'ssh_key' ? 'SSH 私钥' : type === 'registry' ? 'Robot Token' : 'Token'}<span className="req">*</span></label>
          {type === 'ssh_key'
            ? <textarea className="mono" rows={5} value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="粘贴私钥内容，保存后仅以掩码形式展示" />
            : <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="输入后仅以掩码形式展示" />}
          <div className="err">请输入凭证内容</div></div>
      </div>
    </Modal>
  );
}
