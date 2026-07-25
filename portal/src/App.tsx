import {FormEvent, useCallback, useEffect, useMemo, useState} from 'react';
import {
  Activity, AlertTriangle, BarChart3, CalendarDays, Check, ChevronRight,
  CirclePause, CirclePlay, Clock3, Database, Film, Gauge, HardDrive, KeyRound,
  LayoutDashboard, ListVideo, LogOut, Menu, Plus, Radio, RefreshCw, Rocket,
  Search, Settings, ShieldCheck, Sparkles, UploadCloud, Wifi, X, XCircle,
} from 'lucide-react';
import {api, AuthState, del, post, put, setCsrf} from './api';

type Page = 'dashboard' | 'sources' | 'jobs' | 'clips' | 'calendar' | 'analytics' | 'settings';
type Job = {id: string; kind: string; status: string; phase: string; progress: number; error?: string; created_at: string};
type Clip = {id: number; title: string; score: number; status: string; rendered_path?: string; source_title?: string; caption?: string};
type System = {publishing_paused: boolean; queue_count: number; candidate_count: number; running_job?: Job; disk: {free: number; total: number}; checks: {name: string; ok: boolean; detail: string}[]};

const nav: {id: Page; label: string; icon: typeof Gauge}[] = [
  {id: 'dashboard', label: 'Übersicht', icon: LayoutDashboard},
  {id: 'sources', label: 'Quellen', icon: Radio},
  {id: 'jobs', label: 'Produktion', icon: Activity},
  {id: 'clips', label: 'Clips', icon: Film},
  {id: 'calendar', label: 'Kalender & Queue', icon: CalendarDays},
  {id: 'analytics', label: 'Analyse', icon: BarChart3},
  {id: 'settings', label: 'Einstellungen', icon: Settings},
];
const jobNames: Record<string, string> = {auto: 'Komplette Produktion', find: 'Podcast analysieren', edit: 'Clips rendern', upload: 'Jetzt veröffentlichen', schedule: 'Tag einplanen', stats: 'Kennzahlen aktualisieren', scout: 'Trends auffrischen', compile: 'Wochenepisode', trainer: 'Playbooks trainieren'};
const statusNames: Record<string, string> = {queued: 'Wartet', running: 'Läuft', completed: 'Fertig', failed: 'Fehlgeschlagen', interrupted: 'Unterbrochen', cancelled: 'Abgebrochen', candidate: 'Kandidat', approved: 'Freigegeben', rejected: 'Abgelehnt', edited: 'Bereit', uploaded: 'Veröffentlicht'};

const bytes = (n: number) => `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
const formatDate = (s?: string) => s ? new Intl.DateTimeFormat('de-DE', {dateStyle: 'short', timeStyle: 'short'}).format(new Date(s)) : '–';

function App() {
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [page, setPage] = useState<Page>('dashboard');
  const [mobileNav, setMobileNav] = useState(false);
  const [system, setSystem] = useState<System | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [clips, setClips] = useState<Clip[]>([]);
  const [toast, setToast] = useState('');

  const refresh = useCallback(async () => {
    try {
      const [sys, jobList, clipList] = await Promise.all([
        api<System>('/system'), api<Job[]>('/jobs'), api<Clip[]>('/clips'),
      ]);
      setSystem(sys); setJobs(jobList); setClips(clipList);
    } catch (e) {
      if ((e as Error).message.includes('Anmeldung')) setAuth(a => a ? {...a, authenticated: false} : a);
    }
  }, []);

  useEffect(() => {
    api<AuthState>('/auth/status').then(a => {setAuth(a); setCsrf(a.csrf);});
  }, []);
  useEffect(() => {
    if (!auth?.authenticated) return;
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => window.clearInterval(timer);
  }, [auth?.authenticated, refresh]);

  const notify = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(''), 2800);
  };
  const mutate = async (fn: () => Promise<unknown>, message: string) => {
    try { await fn(); notify(message); await refresh(); }
    catch (e) { notify((e as Error).message); }
  };

  if (!auth) return <div className="splash"><div className="pulse-logo"><Sparkles /></div></div>;
  if (!auth.authenticated) return <AuthScreen state={auth} onAuth={a => {setCsrf(a.csrf); setAuth(a);}} />;

  const current = nav.find(n => n.id === page)!;
  return (
    <div className="app-shell">
      <aside className={mobileNav ? 'sidebar open' : 'sidebar'}>
        <div className="brand"><div className="brand-mark"><Radio /></div><div><b>Shorts Factory</b><span>Control Room</span></div></div>
        <nav>{nav.map(item => <button key={item.id} className={page === item.id ? 'active' : ''} onClick={() => {setPage(item.id); setMobileNav(false);}}><item.icon /><span>{item.label}</span>{item.id === 'jobs' && jobs.filter(j => j.status === 'queued').length > 0 && <i>{jobs.filter(j => j.status === 'queued').length}</i>}</button>)}</nav>
        <div className="sidebar-foot">
          <div className="lan-status"><Wifi /><div><b>LAN-Portal aktiv</b><span>Nur im vertrauenswürdigen Netz</span></div></div>
          <button className="logout" onClick={() => mutate(() => post('/auth/logout'), 'Abgemeldet').then(() => location.reload())}><LogOut />Abmelden</button>
        </div>
      </aside>
      {mobileNav && <button className="scrim" aria-label="Navigation schließen" onClick={() => setMobileNav(false)} />}
      <main>
        <header>
          <button className="menu-button" onClick={() => setMobileNav(true)}><Menu /></button>
          <div><span className="eyebrow">Podcast Shorts Factory</span><h1>{current.label}</h1></div>
          <div className="header-actions">
            <div className={system?.publishing_paused ? 'mode paused' : 'mode live'}><span />{system?.publishing_paused ? 'Publishing pausiert' : 'Automatik aktiv'}</div>
            <button className="icon-button" onClick={refresh} title="Aktualisieren"><RefreshCw /></button>
          </div>
        </header>

        {page === 'dashboard' && <Dashboard system={system} jobs={jobs} clips={clips} mutate={mutate} setPage={setPage} />}
        {page === 'sources' && <Sources mutate={mutate} />}
        {page === 'jobs' && <Jobs jobs={jobs} mutate={mutate} />}
        {page === 'clips' && <Clips clips={clips} mutate={mutate} />}
        {page === 'calendar' && <Calendar clips={clips} jobs={jobs} mutate={mutate} />}
        {page === 'analytics' && <Analytics />}
        {page === 'settings' && <SettingsPage mutate={mutate} />}
      </main>
      {toast && <div className="toast"><Check />{toast}</div>}
    </div>
  );
}

function AuthScreen({state, onAuth}: {state: AuthState; onAuth: (a: AuthState) => void}) {
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setError('');
    try {
      const path = state.setup_required ? '/auth/setup' : '/auth/login';
      const result = await post<{csrf: string}>(path, {username, password});
      onAuth({setup_required: false, authenticated: true, username, csrf: result.csrf});
    } catch (err) { setError((err as Error).message); }
  };
  return <div className="auth-page">
    <section className="auth-story">
      <div className="story-logo"><Radio /></div>
      <span className="eyebrow">Podcast Shorts Factory</span>
      <h1>Dein Content.<br /><em>Im Takt.</em></h1>
      <p>Zehn spezialisierte Agenten verwandeln lange Gespräche in veröffentlichungsfertige Shorts – gesteuert aus einem Kontrollraum.</p>
      <div className="agent-ribbon">{['Finder', 'Editor', 'Planner', 'Manager', 'Uploader'].map((a, i) => <span key={a}><i>{i + 1}</i>{a}</span>)}</div>
      <div className="local-note"><ShieldCheck /><span><b>Bleibt bei dir</b>Medien, Schlüssel und Daten verlassen deinen Factory-Rechner nur für konfigurierte Dienste.</span></div>
    </section>
    <section className="auth-panel">
      <div className="auth-card">
        <div className="mobile-brand"><Radio /><b>Shorts Factory</b></div>
        <span className="step">{state.setup_required ? 'ERSTEINRICHTUNG' : 'WILLKOMMEN ZURÜCK'}</span>
        <h2>{state.setup_required ? 'Kontrollraum einrichten' : 'Im Portal anmelden'}</h2>
        <p>{state.setup_required ? 'Lege das einzige Administratorkonto für dieses Portal an.' : 'Melde dich mit deinem lokalen Administratorkonto an.'}</p>
        <form onSubmit={submit}>
          <label>Benutzername<input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /></label>
          <label>Passwort<input type="password" minLength={state.setup_required ? 10 : undefined} value={password} onChange={e => setPassword(e.target.value)} autoComplete={state.setup_required ? 'new-password' : 'current-password'} placeholder={state.setup_required ? 'Mindestens 10 Zeichen' : '••••••••••'} /></label>
          {error && <div className="form-error"><AlertTriangle />{error}</div>}
          <button className="primary wide" type="submit">{state.setup_required ? 'Portal aktivieren' : 'Anmelden'}<ChevronRight /></button>
        </form>
        <small><Wifi /> HTTP-Zugriff nur in einem vertrauenswürdigen lokalen Netzwerk verwenden.</small>
      </div>
    </section>
  </div>;
}

function Dashboard({system, jobs, clips, mutate, setPage}: {system: System | null; jobs: Job[]; clips: Clip[]; mutate: (f: () => Promise<unknown>, m: string) => void; setPage: (p: Page) => void}) {
  const recent = jobs.slice(0, 4);
  const ready = clips.filter(c => c.status === 'edited');
  const [url, setUrl] = useState('');
  const start = () => {
    if (!url.trim()) return;
    mutate(() => post('/jobs', {kind: 'auto', url: url.trim()}), 'Produktion wurde eingereiht');
    setUrl('');
  };
  return <div className="page dashboard-page">
    {system?.publishing_paused && <div className="alert-banner"><CirclePause /><div><b>Veröffentlichungen sind pausiert</b><span>Produktion läuft weiter, aber nichts wird geplant oder hochgeladen.</span></div><button onClick={() => mutate(() => post('/system/publishing', {paused: false}), 'Publishing fortgesetzt')}>Fortsetzen</button></div>}
    <section className="hero-panel">
      <div className="hero-copy"><span className="eyebrow">NEUE PRODUKTION</span><h2>Vom Gespräch zum<br /><em>Scroll-Stopper.</em></h2><p>Podcast-Link einsetzen. Die Factory findet, schneidet, prüft und veröffentlicht die stärksten Momente.</p>
        <div className="url-composer"><ListVideo /><input aria-label="YouTube-Link" value={url} onChange={e => setUrl(e.target.value)} placeholder="YouTube-Link hier einfügen …" onKeyDown={e => e.key === 'Enter' && start()} /><button onClick={start}>Produktion starten<Rocket /></button></div>
      </div>
      <div className="hero-orbit"><div className="orbit-center"><Sparkles /><b>10</b><span>Agenten</span></div><span className="dot d1">F</span><span className="dot d2">E</span><span className="dot d3">Q</span><span className="dot d4">U</span></div>
    </section>
    <section className="stats-grid">
      <Stat icon={Film} label="Clips bereit" value={system?.queue_count ?? 0} note="in der Publishing-Queue" color="lime" />
      <Stat icon={Search} label="Kandidaten" value={system?.candidate_count ?? 0} note="zur Verarbeitung" color="violet" />
      <Stat icon={HardDrive} label="Freier Speicher" value={system ? bytes(system.disk.free) : '–'} note={system ? `von ${bytes(system.disk.total)}` : ''} color="blue" />
      <Stat icon={Gauge} label="System" value={system?.checks.every(c => c.ok) ? 'Bereit' : 'Prüfen'} note={`${system?.checks.filter(c => c.ok).length ?? 0}/${system?.checks.length ?? 0} Checks erfolgreich`} color="orange" />
    </section>
    <div className="dashboard-columns">
      <section className="card"><CardHead title="Aktuelle Produktion" action="Alle Läufe" onClick={() => setPage('jobs')} />
        {system?.running_job ? <RunningJob job={system.running_job} /> : <div className="empty compact"><CirclePlay /><b>Die Factory wartet auf den nächsten Auftrag</b><span>Starte oben eine neue Produktion.</span></div>}
      </section>
      <section className="card"><CardHead title="Letzte Aktivitäten" />
        <div className="activity-list">{recent.length ? recent.map(j => <div className="activity-row" key={j.id}><StatusIcon status={j.status} /><div><b>{jobNames[j.kind] || j.kind}</b><span>{j.phase}</span></div><time>{formatDate(j.created_at)}</time></div>) : <div className="empty compact">Noch keine Aktivitäten</div>}</div>
      </section>
    </div>
    {ready.length > 0 && <section className="card queue-preview"><CardHead title="Bereit für die Welt" action={`${ready.length} Clips öffnen`} onClick={() => setPage('clips')} /><div className="clip-strip">{ready.slice(0, 4).map(c => <div className="mini-clip" key={c.id}><div className="clip-poster"><Film /><span>{Math.round(c.score)}</span></div><b>{c.title}</b><span>{c.source_title || 'Podcast'}</span></div>)}</div></section>}
  </div>;
}

function Stat({icon: Icon, label, value, note, color}: {icon: typeof Film; label: string; value: string | number; note: string; color: string}) {
  return <div className={`stat-card ${color}`}><div className="stat-icon"><Icon /></div><div><span>{label}</span><strong>{value}</strong><small>{note}</small></div></div>;
}
function CardHead({title, action, onClick}: {title: string; action?: string; onClick?: () => void}) {
  return <div className="card-head"><h3>{title}</h3>{action && <button onClick={onClick}>{action}<ChevronRight /></button>}</div>;
}
function RunningJob({job}: {job: Job}) {
  return <div className="running-job"><div className="job-ring" style={{'--p': `${job.progress * 3.6}deg`} as React.CSSProperties}><span>{job.progress}%</span></div><div><span className="live-pill"><i />LIVE</span><h4>{jobNames[job.kind] || job.kind}</h4><p>{job.phase}</p><div className="progress"><i style={{width: `${job.progress}%`}} /></div></div></div>;
}
function StatusIcon({status}: {status: string}) {
  if (status === 'completed' || status === 'uploaded') return <span className="status-icon success"><Check /></span>;
  if (status === 'failed') return <span className="status-icon failed"><X /></span>;
  if (status === 'running') return <span className="status-icon running"><RefreshCw /></span>;
  return <span className="status-icon waiting"><Clock3 /></span>;
}

function Sources({mutate}: {mutate: (f: () => Promise<unknown>, m: string) => void}) {
  const [data, setData] = useState<{configured: string[]; processed: {id: number; title: string; channel: string; clip_count: number; created_at: string}[]}>({configured: [], processed: []});
  const [url, setUrl] = useState('');
  const load = useCallback(() => api<typeof data>('/sources').then(setData), []);
  useEffect(() => { load(); }, [load]);
  return <div className="page">
    <div className="page-intro"><div><span className="eyebrow">INPUT</span><h2>Podcast-Quellen</h2><p>Kanäle und Playlists, aus denen die Factory automatisch neue Episoden auswählt.</p></div></div>
    <section className="card source-add"><div className="url-composer"><Radio /><input value={url} onChange={e => setUrl(e.target.value)} placeholder="Kanal-, Playlist- oder Video-URL …" /><button onClick={() => {if (url) mutate(() => post('/sources', {url}).then(load), 'Quelle hinzugefügt'); setUrl('');}}><Plus />Quelle hinzufügen</button></div></section>
    <section className="card"><CardHead title={`Aktive Quellen · ${data.configured.length}`} />
      <div className="source-list">{data.configured.map((source, i) => <div className="source-row" key={source}><div className="source-number">{String(i + 1).padStart(2, '0')}</div><div><b>{source.includes('@') ? source.split('@')[1].split('/')[0] : 'Podcast-Quelle'}</b><span>{source}</span></div><button className="danger-icon" title="Entfernen" onClick={() => mutate(() => del(`/sources/${i}`).then(load), 'Quelle entfernt')}><X /></button></div>)}
      {!data.configured.length && <div className="empty"><Radio /><b>Noch keine Quellen</b><span>Füge oben einen Kanal oder eine Playlist hinzu.</span></div>}</div>
    </section>
    <section className="card"><CardHead title="Zuletzt verarbeitet" />
      <div className="table"><div className="tr th"><span>Episode</span><span>Kanal</span><span>Clips</span><span>Datum</span></div>{data.processed.map(s => <div className="tr" key={s.id}><b>{s.title}</b><span>{s.channel || '–'}</span><span>{s.clip_count}</span><span>{formatDate(s.created_at)}</span></div>)}</div>
    </section>
  </div>;
}

function Jobs({jobs, mutate}: {jobs: Job[]; mutate: (f: () => Promise<unknown>, m: string) => void}) {
  return <div className="page"><div className="page-intro"><div><span className="eyebrow">PIPELINE</span><h2>Produktionsläufe</h2><p>Live-Fortschritt, Warteschlange und vollständige Laufhistorie.</p></div><button className="secondary" onClick={() => mutate(() => post('/jobs', {kind: 'scout'}), 'Trend-Scan eingereiht')}><Sparkles />Trends scannen</button></div>
    <section className="card job-list">{jobs.length ? jobs.map(j => <article className="job-row" key={j.id}><StatusIcon status={j.status} /><div className="job-main"><div><b>{jobNames[j.kind] || j.kind}</b><span className={`badge ${j.status}`}>{statusNames[j.status] || j.status}</span></div><p>{j.phase}{j.error ? ` · ${j.error}` : ''}</p>{j.status === 'running' && <div className="progress"><i style={{width: `${j.progress}%`}} /></div>}</div><div className="job-meta"><time>{formatDate(j.created_at)}</time><span>{j.progress}%</span></div><div className="row-actions">{['failed', 'cancelled', 'interrupted'].includes(j.status) && <button title="Erneut starten" onClick={() => mutate(() => post(`/jobs/${j.id}/retry`), 'Auftrag erneut eingereiht')}><RefreshCw /></button>}{['queued', 'running'].includes(j.status) && <button title="Abbrechen" onClick={() => mutate(() => post(`/jobs/${j.id}/cancel`), 'Abbruch angefordert')}><XCircle /></button>}</div></article>) : <div className="empty"><Activity /><b>Noch keine Produktionsläufe</b></div>}</section>
  </div>;
}

function Clips({clips, mutate}: {clips: Clip[]; mutate: (f: () => Promise<unknown>, m: string) => void}) {
  const [filter, setFilter] = useState('all');
  const visible = filter === 'all' ? clips : clips.filter(c => c.status === filter);
  return <div className="page"><div className="page-intro"><div><span className="eyebrow">OUTPUT</span><h2>Clip-Bibliothek</h2><p>Prüfen, freigeben, neu rendern und zur Veröffentlichung einplanen.</p></div></div>
    <div className="filter-tabs">{[['all','Alle'], ['candidate','Kandidaten'], ['approved','Freigegeben'], ['edited','Bereit'], ['uploaded','Veröffentlicht'], ['rejected','Abgelehnt']].map(([id, label]) => <button className={filter === id ? 'active' : ''} onClick={() => setFilter(id)} key={id}>{label}<span>{id === 'all' ? clips.length : clips.filter(c => c.status === id).length}</span></button>)}</div>
    <section className="clip-grid">{visible.map(c => <article className="clip-card" key={c.id}><div className="clip-media">{c.rendered_path ? <video controls preload="metadata" src={`/api/v1/clips/${c.id}/media`} /> : <div className="video-placeholder"><Film /><span>Vorschau nach Rendering</span></div>}<div className="score">{Math.round(c.score)}<small>Score</small></div></div><div className="clip-body"><span className={`badge ${c.status}`}>{statusNames[c.status] || c.status}</span><h3>{c.title}</h3><p>{c.caption || c.source_title || 'Noch keine Beschreibung'}</p><div className="clip-actions">{c.status === 'candidate' && <><button className="primary small" onClick={() => mutate(() => post(`/clips/${c.id}/status`, {status: 'approved'}), 'Clip freigegeben')}><Check />Freigeben</button><button className="ghost small" onClick={() => mutate(() => post(`/clips/${c.id}/status`, {status: 'rejected'}), 'Clip abgelehnt')}><X />Ablehnen</button></>}{['approved','rejected'].includes(c.status) && <button className="secondary small" onClick={() => mutate(() => post(`/clips/${c.id}/render`), 'Rendering eingereiht')}><RefreshCw />Neu rendern</button>}{c.status === 'edited' && <button className="primary small" onClick={() => mutate(() => post('/jobs', {kind: 'schedule'}), 'Scheduling eingereiht')}><UploadCloud />Einplanen</button>}</div></div></article>)}
      {!visible.length && <div className="empty wide-empty"><Film /><b>Keine Clips in dieser Ansicht</b><span>Neue Produktionen erscheinen automatisch hier.</span></div>}</section>
  </div>;
}

function Calendar({clips, jobs, mutate}: {clips: Clip[]; jobs: Job[]; mutate: (f: () => Promise<unknown>, m: string) => void}) {
  const ready = clips.filter(c => c.status === 'edited');
  const uploaded = clips.filter(c => c.status === 'uploaded').slice(0, 8);
  return <div className="page"><div className="page-intro"><div><span className="eyebrow">PUBLISHING</span><h2>Kalender & Queue</h2><p>Der nächste Veröffentlichungszyklus auf einen Blick.</p></div><button className="primary" disabled={!ready.length} onClick={() => mutate(() => post('/jobs', {kind: 'schedule'}), 'Tagesplanung eingereiht')}><CalendarDays />Tag einplanen</button></div>
    <div className="calendar-layout"><section className="card"><CardHead title={`Publishing-Queue · ${ready.length}`} /><div className="queue-list">{ready.map((c, i) => <div className="queue-row" key={c.id}><span className="queue-time">{['09:00','14:00','19:00'][i % 3]}</span><div className="queue-thumb"><Film /></div><div><b>{c.title}</b><span>YouTube · TikTok Export · Instagram Export</span></div><span className="badge edited">Bereit</span></div>)}{!ready.length && <div className="empty compact"><Check /><b>Queue ist leer</b><span>Alle vorbereiteten Clips sind verarbeitet.</span></div>}</div></section>
      <section className="card"><CardHead title="Publishing-Automatik" /><div className="automation-card"><div className="automation-visual"><Clock3 /></div><h3>3× täglich</h3><p>09:00 · 14:00 · 19:00 Uhr</p><span>{jobs.some(j => j.kind === 'schedule' && j.status === 'running') ? 'Planung läuft' : 'Serverseitige YouTube-Planung'}</span></div></section></div>
    <section className="card"><CardHead title="Zuletzt veröffentlicht" /><div className="table"><div className="tr th"><span>Clip</span><span>Status</span><span>Score</span><span>Ziel</span></div>{uploaded.map(c => <div className="tr" key={c.id}><b>{c.title}</b><span><i className="online-dot" />Veröffentlicht</span><span>{Math.round(c.score)}</span><span>YouTube Shorts</span></div>)}</div></section>
  </div>;
}

function Analytics() {
  const [data, setData] = useState<{summary: Record<string, number>; uploads: {id: number; title: string; views: number; likes: number; comments: number; avg_watch_pct: number}[]; learnings: string}>({summary: {}, uploads: [], learnings: ''});
  useEffect(() => { api<typeof data>('/analytics').then(setData); }, []);
  const top = useMemo(() => [...data.uploads].sort((a,b) => b.views-a.views).slice(0,6), [data.uploads]);
  return <div className="page"><div className="page-intro"><div><span className="eyebrow">PERFORMANCE</span><h2>Analyse</h2><p>Was funktioniert – und was die Factory daraus gelernt hat.</p></div></div>
    <section className="stats-grid"><Stat icon={ListVideo} label="Uploads" value={data.summary.uploads || 0} note="über alle Plattformen" color="violet" /><Stat icon={BarChart3} label="Aufrufe" value={(data.summary.views || 0).toLocaleString('de-DE')} note="kumuliert" color="lime" /><Stat icon={Activity} label="Interaktionen" value={((data.summary.likes || 0)+(data.summary.comments || 0)).toLocaleString('de-DE')} note="Likes + Kommentare" color="blue" /><Stat icon={Gauge} label="Watch-Rate" value={`${Math.round(data.summary.avg_watch_pct || 0)}%`} note="durchschnittlich" color="orange" /></section>
    <div className="dashboard-columns"><section className="card"><CardHead title="Stärkste Clips" /><div className="ranking">{top.map((u,i) => <div key={u.id}><b>{i+1}</b><span>{u.title}<small>{u.views.toLocaleString('de-DE')} Aufrufe · {Math.round(u.avg_watch_pct)}% Watch-Rate</small></span><i style={{width: `${top[0]?.views ? Math.max(8,u.views/top[0].views*100) : 8}%`}} /></div>)}{!top.length && <div className="empty compact">Noch keine Kennzahlen vorhanden</div>}</div></section><section className="card learning-card"><CardHead title="Manager-Learnings" /><div><Sparkles /><p>{data.learnings || 'Sobald veröffentlichte Clips Kennzahlen liefern, schreibt der Manager seine Erkenntnisse hier fortlaufend zusammen.'}</p></div></section></div>
  </div>;
}

function SettingsPage({mutate}: {mutate: (f: () => Promise<unknown>, m: string) => void}) {
  const [settings, setSettings] = useState<Record<string, any> | null>(null);
  const [secretDraft, setSecretDraft] = useState<Record<string, string>>({});
  const load = useCallback(() => api<Record<string, any>>('/settings').then(setSettings), []);
  useEffect(() => {load();}, [load]);
  if (!settings) return <div className="page"><div className="empty">Einstellungen werden geladen …</div></div>;
  const save = () => mutate(
    () => put('/settings', {...settings, secrets: secretDraft}).then(() => {
      setSecretDraft({});
      return load();
    }),
    'Einstellungen gespeichert',
  );
  return <div className="page"><div className="page-intro"><div><span className="eyebrow">KONFIGURATION</span><h2>Einstellungen</h2><p>KI, Publishing und kreatives Profil der Factory.</p></div><button className="primary" onClick={save}><Check />Änderungen speichern</button></div>
    <div className="settings-grid"><section className="card setting-section"><div className="setting-title"><Sparkles /><div><h3>KI & Modelle</h3><p>Provider und Modelle für die Agenten.</p></div></div><label>Provider<select value={settings.provider || ''} onChange={e => setSettings({...settings, provider: e.target.value})}>{['anthropic','openrouter','groq','nvidia','gemini','ollama','openai'].map(x => <option key={x}>{x}</option>)}</select></label><label>Textmodell<input value={settings.model || ''} onChange={e => setSettings({...settings, model: e.target.value})} /></label><label>Vision-Modell<input value={settings.vision_model || ''} onChange={e => setSettings({...settings, vision_model: e.target.value})} /></label></section>
      <section className="card setting-section"><div className="setting-title"><UploadCloud /><div><h3>Publishing</h3><p>Sichtbarkeit und Tagesrhythmus.</p></div></div><label>YouTube-Sichtbarkeit<select value={settings.privacy || 'private'} onChange={e => setSettings({...settings, privacy: e.target.value})}><option value="private">Privat</option><option value="unlisted">Nicht gelistet</option><option value="public">Öffentlich</option></select></label><label>Posting-Zeiten<input value={(settings.post_times || []).join(', ')} onChange={e => setSettings({...settings, post_times: e.target.value.split(',').map((x:string) => x.trim()).filter(Boolean)})} /></label><label>Clips pro Lauf<input type="number" min="1" max="20" value={settings.auto_approve_top || 3} onChange={e => setSettings({...settings, auto_approve_top: Number(e.target.value)})} /></label></section>
      <section className="card setting-section"><div className="setting-title"><Film /><div><h3>Kreatives Profil</h3><p>Ton und Abschluss der Clips.</p></div></div><label>Call-to-Action<input value={settings.cta_text || ''} onChange={e => setSettings({...settings, cta_text: e.target.value})} /></label><label>Nische<textarea rows={4} value={settings.trend_niche || ''} onChange={e => setSettings({...settings, trend_niche: e.target.value})} /></label></section>
      <section className="card setting-section"><div className="setting-title"><KeyRound /><div><h3>Zugänge</h3><p>Neue Schlüssel werden gespeichert und danach nur noch maskiert.</p></div></div><div className="secret-list">{Object.entries(settings.secrets || {}).map(([name, value]: [string, any]) => <div className="secret-edit" key={name}><span><b>{name.replace('_API_KEY','')}</b><small>{value.configured ? `Aktuell ••••${value.ending}` : 'Nicht konfiguriert'}</small></span><input type="password" value={secretDraft[name] || ''} onChange={e => setSecretDraft({...secretDraft, [name]: e.target.value})} placeholder={value.configured ? 'Neuen Schlüssel einsetzen' : 'Schlüssel einsetzen'} autoComplete="off" /><i className={value.configured ? 'ok' : ''}>{value.configured ? <Check /> : <X />}</i></div>)}</div></section>
    </div>
  </div>;
}

export default App;
