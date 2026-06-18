import { type ReactNode, useEffect, useRef, useState } from "react";
import { NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { create } from "zustand";
import {
  Activity,
  ArrowLeft,
  BriefcaseBusiness,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  Gauge,
  Globe2,
  Languages,
  LayoutDashboard,
  LetterText,
  LoaderCircle,
  LogOut,
  Pencil,
  Play,
  Plus,
  Save,
  Search,
  Settings,
  Sparkles,
  Trash2,
  Upload,
  UserRound
} from "lucide-react";

type AnyRecord = Record<string, any>;

type AuthState = {
  token: string;
  user: AnyRecord | null;
  profile: AnyRecord | null;
  setAuth: (token: string, user?: AnyRecord | null, profile?: AnyRecord | null) => void;
  setMe: (user: AnyRecord | null, profile: AnyRecord | null) => void;
  logout: () => void;
};

const useAuth = create<AuthState>((set) => ({
  token: localStorage.getItem("careerDashboardToken") || "",
  user: null,
  profile: null,
  setAuth: (token, user = null, profile = null) => {
    localStorage.setItem("careerDashboardToken", token);
    set({ token, user, profile });
  },
  setMe: (user, profile) => set({ user, profile }),
  logout: () => {
    localStorage.removeItem("careerDashboardToken");
    set({ token: "", user: null, profile: null });
  }
}));

type ApiOptions = Omit<RequestInit, "body" | "headers"> & {
  body?: unknown;
  headers?: Record<string, string>;
};

async function api<T = AnyRecord>(path: string, options: ApiOptions = {}): Promise<T> {
  const token = useAuth.getState().token;
  const isFormData = options.body instanceof FormData;
  const headers: Record<string, string> = { ...(isFormData ? {} : { "content-type": "application/json" }), ...(options.headers || {}) };
  if (token) headers.authorization = `Bearer ${token}`;
  const body = isFormData ? (options.body as BodyInit) : options.body === undefined || typeof options.body === "string" ? options.body : JSON.stringify(options.body);
  const response = await fetch(path, {
    ...options,
    headers,
    body
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new Error(data?.error || `HTTP ${response.status}`);
  return data;
}

function toList(value: string): string[] {
  return String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function fromJsonList(raw?: string): string {
  try {
    const parsed = JSON.parse(raw || "[]");
    return Array.isArray(parsed) ? parsed.join(", ") : "";
  } catch {
    return "";
  }
}

function jsonBullets(raw?: string): string[] {
  try {
    const parsed = JSON.parse(raw || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function pill(text?: string, kind = "") {
  return <span className={`pill ${kind}`}>{text || "Unmarked"}</span>;
}

function Metric({ value, label }: { value: string | number; label: string }) {
  return (
    <div className="metric">
      <strong>{value}</strong>
      <span>{label}</span>
    </div>
  );
}

function PageTitle({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="topbar">
      <div>
        <h1>{title}</h1>
        {subtitle ? <p className="muted">{subtitle}</p> : null}
      </div>
    </div>
  );
}

function Notice({ error, notice }: { error?: string; notice?: string }) {
  return (
    <>
      {notice ? <div className="notice">{notice}</div> : null}
      {error ? <div className="error">{error}</div> : null}
    </>
  );
}

function AiProgressOverlay({ title, stage, note, elapsed, icon }: { title: string; stage: string; note: string; elapsed: number; icon: ReactNode }) {
  return (
    <div className="resume-processing-overlay" role="dialog" aria-modal="true" aria-labelledby="ai-progress-title">
      <div className="resume-processing-panel" role="status" aria-live="polite">
        <div className="resume-processing-icon" aria-hidden="true">{icon}<LoaderCircle className="upload-spinner" size={22} /></div>
        <div className="resume-processing-copy">
          <span className="processing-label">LOCAL QWEN</span>
          <h2 id="ai-progress-title">{title}</h2>
          <p>{stage}</p>
        </div>
        <div className="progress-track" aria-hidden="true"><span className="progress-indicator" /></div>
        <div className="resume-processing-meta"><span>Please keep this page open</span><strong>{elapsed}s</strong></div>
        <p className="resume-processing-note">{note}</p>
      </div>
    </div>
  );
}

function useMe() {
  const token = useAuth((s) => s.token);
  const setMe = useAuth((s) => s.setMe);
  return useQuery({
    queryKey: ["me", token],
    queryFn: async () => {
      const me = await api<AnyRecord>("/api/auth/me");
      setMe(me.user, me.profile);
      return me;
    },
    enabled: Boolean(token),
    retry: false
  });
}

const navItems = [
  ["/", "Dashboard", LayoutDashboard],
  ["/setup", "Career-Ops Setup", Settings],
  ["/profile", "Profile", UserRound],
  ["/resumes", "Resumes", FileText],
  ["/resume/import", "Resume Import", Upload],
  ["/resume/wizard", "Resume Wizard", CheckCircle2],
  ["/cover", "Cover Letters", LetterText],
  ["/job-search", "Job Search", Search],
  ["/jobs", "Jobs", BriefcaseBusiness],
  ["/batch", "Batch Apply", Activity]
] as const;

export default function App() {
  const token = useAuth((s) => s.token);
  const logout = useAuth((s) => s.logout);
  const user = useAuth((s) => s.user);
  const me = useMe();

  useEffect(() => {
    if (me.isError) logout();
  }, [me.isError, logout]);

  if (!token) return <AuthPage />;
  if (me.isLoading) return <div className="auth-page"><div className="card">Loading your workspace...</div></div>;

  return (
    <div className="shell">
      <aside className="sidebar">
        <p className="brand">Career Dashboard</p>
        <p className="side-note">{user?.email || "Local MVP"}</p>
        <nav className="nav">
          {navItems.map(([to, label, Icon]) => (
            <NavLink key={to} to={to} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon size={16} />
              <span>{label}</span>
            </NavLink>
          ))}
          <button onClick={logout}>
            <LogOut size={16} />
            <span>Logout</span>
          </button>
        </nav>
      </aside>
      <main className="main">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/setup" element={<Setup />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/resumes" element={<Resumes />} />
          <Route path="/resumes/:id/edit/:section" element={<ResumeEditor />} />
          <Route path="/resume/import" element={<ResumeImport />} />
          <Route path="/resume/wizard" element={<ResumeWizard />} />
          <Route path="/resumes/preview/:generatedId" element={<ResumePreview />} />
          <Route path="/cover" element={<CoverLetters />} />
          <Route path="/job-search" element={<JobSearch />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/jobs/:id" element={<JobDetail />} />
          <Route path="/batch" element={<Batch />} />
        </Routes>
      </main>
    </div>
  );
}

function AuthPage() {
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const setAuth = useAuth((s) => s.setAuth);
  const loginForm = useForm({ defaultValues: { email: "demo@example.com", password: "password123" } });
  const registerForm = useForm({ defaultValues: { email: "", password: "", displayName: "" } });

  async function finish(result: AnyRecord, route: string) {
    setAuth(result.token, result.user);
    navigate(route);
  }

  return (
    <div className="auth-page">
      <div className="auth-box">
        <section className="hero">
          <h1>Career-Ops Personal Dashboard</h1>
          <p className="muted">
            本地优先的一期 MVP：管理简历、导入职位、生成 Career-Ops prompt、同步 tracker/reports/output、排序职位、准备海投和重点职位材料。
          </p>
          <div className="notice">不会自动登录 SEEK / LinkedIn，不会自动提交申请。所有申请动作保留人工确认。</div>
        </section>
        <section className="card stack">
          {error ? <div className="error">{error}</div> : null}
          <h2>Login</h2>
          <form
            className="stack"
            onSubmit={loginForm.handleSubmit(async (values) => {
              try {
                setError("");
                await finish(await api("/api/auth/login", { method: "POST", body: values }), "/");
              } catch (err) {
                setError(String((err as Error).message || err));
              }
            })}
          >
            <label>Email <input type="email" {...loginForm.register("email", { required: true })} /></label>
            <label>Password <input type="password" {...loginForm.register("password", { required: true })} /></label>
            <button>Login</button>
          </form>
          <hr />
          <h2>Register</h2>
          <form
            className="stack"
            onSubmit={registerForm.handleSubmit(async (values) => {
              try {
                setError("");
                await finish(await api("/api/auth/register", { method: "POST", body: values }), "/profile");
              } catch (err) {
                setError(String((err as Error).message || err));
              }
            })}
          >
            <label>Email <input type="email" {...registerForm.register("email", { required: true })} /></label>
            <label>Password <input type="password" {...registerForm.register("password", { required: true })} /></label>
            <label>Display name <input {...registerForm.register("displayName")} /></label>
            <button className="secondary">Create account</button>
          </form>
        </section>
      </div>
    </div>
  );
}

function Dashboard() {
  const { data, error } = useQuery({ queryKey: ["dashboard"], queryFn: () => api<AnyRecord>("/api/dashboard/summary") });
  if (!data) return <><PageTitle title="Dashboard" /><div className="card">{error ? String((error as Error).message) : "Loading..."}</div></>;
  const counts = data.counts || {};
  return (
    <>
      <PageTitle title="Dashboard" subtitle="今天该处理什么，一眼看完。" />
      <div className="grid cols-4">
        <Metric value={counts.totalJobs || 0} label="Total jobs" />
        <Metric value={counts.evaluatedJobs || 0} label="Evaluated" />
        <Metric value={counts.priorityJobs || 0} label="Priority" />
        <Metric value={counts.readyToApply || 0} label="Ready to apply" />
      </div>
      <div className="grid cols-2" style={{ marginTop: 16 }}>
        <section className="card">
          <h2>Next actions</h2>
          <ul>{(data.nextActions || []).map((item: string) => <li key={item}>{item}</li>)}</ul>
        </section>
        <section className="card">
          <h2>Summary</h2>
          <p>{data.weeklyAdvice}</p>
          <p className="muted">{data.bestFitSummary}</p>
        </section>
      </div>
      <section className="card" style={{ marginTop: 16 }}>
        <h2>Top jobs</h2>
        <JobTable jobs={data.topJobs || []} compact />
      </section>
    </>
  );
}

function Setup() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const settingsQuery = useQuery({ queryKey: ["settings"], queryFn: () => api<AnyRecord>("/api/settings") });
  const healthQuery = useQuery({ queryKey: ["career-ops-health"], queryFn: () => api<AnyRecord>("/api/career-ops/health") });
  const runsQuery = useQuery({ queryKey: ["career-ops-runs"], queryFn: () => api<AnyRecord[]>("/api/career-ops/runs") });
  const form = useForm<AnyRecord>({ values: settingsQuery.data || {} });

  async function act(fn: () => Promise<AnyRecord>, message: (result: AnyRecord) => string) {
    try {
      setError("");
      const result = await fn();
      setNotice(message(result));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["settings"] }),
        queryClient.invalidateQueries({ queryKey: ["career-ops-health"] }),
        queryClient.invalidateQueries({ queryKey: ["career-ops-runs"] })
      ]);
    } catch (err) {
      setError(String((err as Error).message || err));
    }
  }

  const settings = settingsQuery.data || {};
  const health = healthQuery.data || {};
  const checks = health.checks || {};
  const runs = runsQuery.data || [];

  return (
    <>
      <PageTitle title="Career-Ops Setup" subtitle="配置 Career-Ops、AI adapter、CLI runner，并同步输出。" />
      <Notice notice={notice} error={error} />
      <div className="split">
        <section className="card">
          <h2>Settings</h2>
          <form
            className="stack"
            onSubmit={form.handleSubmit((values) =>
              act(() => api("/api/settings", { method: "PUT", body: values }), () => "Settings saved.")
            )}
          >
            <label>Career-Ops Root Path <input {...form.register("career_ops_root_path")} defaultValue={settings.career_ops_root_path} /></label>
            <label>CLI Command <input {...form.register("cli_command")} defaultValue={settings.cli_command || "claude"} /></label>
            <label>CLI Arguments <input {...form.register("cli_arguments")} defaultValue={settings.cli_arguments || ""} /></label>
            <label>Node Command <input {...form.register("node_command")} defaultValue={settings.node_command || "node"} /></label>
            <label>NPM Command <input {...form.register("npm_command")} defaultValue={settings.npm_command || "npm"} /></label>
            <label>Default CV Path <input {...form.register("default_cv_path")} defaultValue={settings.default_cv_path || "cv.md"} /></label>
            <label>Profile Path <input {...form.register("profile_path")} defaultValue={settings.profile_path || "config/profile.yml"} /></label>
            <label>Tracker Path <input {...form.register("tracker_path")} defaultValue={settings.tracker_path || "data/applications.md"} /></label>
            <label>Reports Path <input {...form.register("reports_path")} defaultValue={settings.reports_path || "reports"} /></label>
            <label>Output Path <input {...form.register("output_path")} defaultValue={settings.output_path || "output"} /></label>
            <h3>AI Model Routing</h3>
            <p className="muted">Manage the shared model connection here. Feature models inherit the default when left blank.</p>
            <label>AI Provider <input {...form.register("ai_provider")} defaultValue={settings.ai_provider || "OpenAICompatible"} /></label>
            <label>AI API Base <input {...form.register("ai_api_base")} defaultValue={settings.ai_api_base || "https://api.openai.com/v1"} /></label>
            <label>AI API Key <input type="password" {...form.register("ai_api_key")} placeholder={settings.ai_api_key ? "Configured; leave blank to keep" : "Optional"} /></label>
            <label>Default AI Model <input {...form.register("ai_model")} defaultValue={settings.ai_model || "gpt-4o-mini"} /></label>
            <label>Job Matching Model <input {...form.register("ai_job_match_model")} defaultValue={settings.ai_job_match_model || ""} placeholder="Inherit default model" /></label>
            <label>JD Translation Model <input {...form.register("ai_jd_translation_model")} defaultValue={settings.ai_jd_translation_model || ""} placeholder="Inherit default model" /></label>
            <label>Job URL Analysis Model <input {...form.register("ai_job_url_model")} defaultValue={settings.ai_job_url_model || ""} placeholder="Inherit default model" /></label>
            <label>Resume Parsing Model <input {...form.register("ai_resume_parser_model")} defaultValue={settings.ai_resume_parser_model || ""} placeholder="Inherit default model" /></label>
            <button>Save settings</button>
          </form>
        </section>
        <section className="card">
          <h2>Health</h2>
          <p>{pill(health.configured ? "Configured" : "Missing", health.configured ? "success" : "danger")}</p>
          <p>{health.message}</p>
          <div className="row">
            <button onClick={() => act(() => api("/api/career-ops/health"), () => "Health check complete.")}>Check Health</button>
            <button className="secondary" onClick={() => act(() => api("/api/career-ops/health?runDoctor=true"), () => "Doctor command finished.")}>Run npm doctor</button>
            <button className="secondary" onClick={() => act(() => api("/api/career-ops/sync-profile", { method: "POST", body: {} }), (r) => `Profile synced to ${r.path}`)}>Sync Profile</button>
            <button className="secondary" onClick={() => act(() => api("/api/career-ops/sync-results", { method: "POST", body: {} }), (r) => `Synced reports ${r.reportsSynced || 0}, outputs ${r.outputsLinked || 0}`)}>Sync Results</button>
          </div>
          <table style={{ marginTop: 12 }}><tbody>{Object.entries(checks).map(([key, value]) => <tr key={key}><td>{key}</td><td>{value ? "Yes" : "No"}</td></tr>)}</tbody></table>
        </section>
      </div>
      <section className="card" style={{ marginTop: 16 }}>
        <h2>Recent CareerOpsRun</h2>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Status</th><th>Command</th><th>Started</th><th>Message</th></tr></thead>
            <tbody>{runs.map((run) => <tr key={run.id}><td>{run.run_type}</td><td>{run.status}</td><td>{run.command} {run.arguments}</td><td>{run.started_at}</td><td>{run.error_message || run.stdout}</td></tr>)}</tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function Profile() {
  const queryClient = useQueryClient();
  const user = useAuth((s) => s.user) || {};
  const profile = useAuth((s) => s.profile) || {};
  const setMe = useAuth((s) => s.setMe);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const form = useForm<AnyRecord>({
    values: {
      displayName: user.display_name || "",
      preferredLanguage: user.preferred_language || "zh-CN",
      currentTitle: profile.current_title || "",
      targetLocations: fromJsonList(profile.target_locations_json),
      targetTitles: fromJsonList(profile.target_titles_json),
      coreSkills: fromJsonList(profile.core_skills_json),
      careerStory: profile.career_story || "",
      jobSearchGoal: profile.job_search_goal || "",
      strengths: profile.strengths || "",
      weaknesses: profile.weaknesses || "",
      avoidRoles: profile.avoid_roles || ""
    }
  });

  return (
    <>
      <PageTitle title="Profile" subtitle="语言偏好、目标职位、技能和职业故事会同步给 Career-Ops。" />
      <Notice notice={notice} error={error} />
      <section className="card">
        <form
          className="grid cols-2"
          onSubmit={form.handleSubmit(async (values) => {
            try {
              setError("");
              const result = await api<AnyRecord>("/api/profile", {
                method: "PUT",
                body: {
                  displayName: values.displayName,
                  preferredLanguage: values.preferredLanguage,
                  currentTitle: values.currentTitle,
                  targetLocations: toList(values.targetLocations),
                  targetTitles: toList(values.targetTitles),
                  coreSkills: toList(values.coreSkills),
                  careerStory: values.careerStory,
                  jobSearchGoal: values.jobSearchGoal,
                  strengths: values.strengths,
                  weaknesses: values.weaknesses,
                  avoidRoles: values.avoidRoles
                }
              });
              setMe(result.user, result.profile);
              queryClient.invalidateQueries({ queryKey: ["me"] });
              setNotice("Profile saved.");
            } catch (err) {
              setError(String((err as Error).message || err));
            }
          })}
        >
          <label>Display name <input {...form.register("displayName")} /></label>
          <label>Preferred language <select {...form.register("preferredLanguage")}><option>zh-CN</option><option>en</option><option>zh-TW</option></select></label>
          <label>Current title <input {...form.register("currentTitle")} /></label>
          <label>Target locations <input {...form.register("targetLocations")} /></label>
          <label>Target titles <input {...form.register("targetTitles")} /></label>
          <label>Core skills <input {...form.register("coreSkills")} /></label>
          <label>Career story <textarea {...form.register("careerStory")} /></label>
          <label>Job search goal <textarea {...form.register("jobSearchGoal")} /></label>
          <label>Strengths <textarea {...form.register("strengths")} /></label>
          <label>Weaknesses <textarea {...form.register("weaknesses")} /></label>
          <label>Avoid roles <textarea {...form.register("avoidRoles")} /></label>
          <div><button>Save profile</button></div>
        </form>
      </section>
    </>
  );
}

function Resumes() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState("");
  const newResumeFormRef = useRef<HTMLFormElement>(null);
  const resumesQuery = useQuery({ queryKey: ["resumes"], queryFn: () => api<AnyRecord[]>("/api/resumes") });
  const data = resumesQuery.data || [];

  async function refresh(message = "") {
    await queryClient.invalidateQueries({ queryKey: ["resumes"] });
    if (message) setNotice(message);
  }

  async function generateResume(resumeId: string, outputFormat: "html" | "pdf") {
    try {
      setError("");
      setBusyId(`${resumeId}:${outputFormat}`);
      const result = await api<AnyRecord>("/api/resume/generate", {
        method: "POST",
        body: { templateKey: "nz-ats-classic", resumeId, jobId: null, outputFormat }
      });
      if (outputFormat === "pdf" && result.pdfUrl) {
        window.open(result.pdfUrl, "_blank", "noopener,noreferrer");
        setNotice("PDF generated.");
      } else {
        navigate(`/resumes/preview/${result.generatedResumeId}`);
      }
    } catch (err) {
      setError(String((err as Error).message || err));
    } finally {
      setBusyId("");
    }
  }

  async function createResume() {
    const formElement = newResumeFormRef.current;
    if (!formElement) return;
    const formData = new FormData(formElement);
    const name = String(formData.get("name") || "").trim();
    if (!name) {
      setError("Resume name is required.");
      return;
    }
    try {
      setError("");
      const result = await api<AnyRecord>("/api/resumes", {
        method: "POST",
        body: {
          name,
          type: String(formData.get("type") || "General"),
          contentMarkdown: JSON.stringify(emptyResumeImportData(), null, 2),
          isDefault: false
        }
      });
      formElement.reset();
      await refresh("Resume created.");
      navigate(`/resumes/${result.id}/edit/basic`);
    } catch (err) {
      setError(String((err as Error).message || err));
    }
  }

  if (resumesQuery.isFetching) {
    return <><PageTitle title="Resume Manager" /><section className="card">Loading resumes...</section></>;
  }

  return (
    <>
      <PageTitle title="Resume Manager" subtitle="维护 Master / General / Tailored 简历，并同步到 Career-Ops cv.md。" />
      <Notice notice={notice} error={error} />
      <div className="stack">
        <section className="card stack">
          <h2>New Resume</h2>
          <form
            ref={newResumeFormRef}
            className="grid cols-2"
            onSubmit={(event) => {
              event.preventDefault();
              createResume();
            }}
          >
            <label>Name <input required name="name" /></label>
            <label>Type <select name="type" defaultValue="General"><option>Master</option><option>General</option><option>Tailored</option></select></label>
            <div><button type="button" onClick={createResume}><Plus size={16} /> Create and edit</button></div>
          </form>
        </section>
        <section className="card">
          <h2>Resumes</h2>
          {data.length ? data.map((item) => (
            <div className="card" style={{ boxShadow: "none", marginBottom: 10 }} key={item.id}>
              <div className="row"><strong>{item.name}</strong>{pill(item.type)}{item.is_default ? pill("Default", "success") : null}{item.synced_to_career_ops ? pill("Synced", "success") : pill("Unsynced", "warn")}</div>
              <p className="muted">{item.updated_at}</p>
              <div className="row">
                <button className="secondary" onClick={() => navigate(`/resumes/${item.id}/edit/basic`)}><Pencil size={16} /> Edit</button>
                <button className="secondary" disabled={busyId === `${item.id}:html`} onClick={() => generateResume(item.id, "html")}><Eye size={16} /> Preview</button>
                <button disabled={busyId === `${item.id}:pdf`} onClick={() => generateResume(item.id, "pdf")}><Download size={16} /> Export PDF</button>
                <button className="secondary" onClick={() => api(`/api/resumes/${item.id}/set-default`, { method: "POST", body: {} }).then(() => refresh("Default resume updated.")).catch((err) => setError(String(err.message || err)))}>Set Default</button>
                <button onClick={() => confirm("Sync this resume to Career-Ops cv.md?") && api(`/api/resumes/${item.id}/sync-to-career-ops`, { method: "POST", body: {} }).then((r: AnyRecord) => refresh(`Resume synced to ${r.path}`)).catch((err) => setError(String(err.message || err)))}>Sync</button>
                <button className="danger" onClick={() => confirm("Delete this resume?") && api(`/api/resumes/${item.id}`, { method: "DELETE" }).then(() => refresh("Resume deleted.")).catch((err) => setError(String(err.message || err)))}>Delete</button>
              </div>
            </div>
          )) : <p className="muted">No resumes yet.</p>}
        </section>
      </div>
    </>
  );
}

function ResumePreview() {
  const { generatedId } = useParams();
  const navigate = useNavigate();
  const { data, error } = useQuery({
    queryKey: ["generated-resume", generatedId],
    queryFn: () => api<AnyRecord>(`/api/resume/generated/${generatedId}`),
    enabled: Boolean(generatedId)
  });

  return (
    <>
      <PageTitle title="Resume Preview" subtitle="NZ ATS Classic - A4 single column, black and white, ATS-friendly." />
      <Notice error={error ? String((error as Error).message || error) : ""} />
      <section className="card">
        <div className="row">
          <button className="secondary" onClick={() => navigate("/resumes")}>Back</button>
          {data?.pdf_url ? <a className="button-link" href={data.pdf_url} target="_blank" rel="noreferrer">Download PDF</a> : null}
        </div>
      </section>
      <section className="card" style={{ marginTop: 16, padding: 0, overflow: "auto" }}>
        {data?.rendered_html ? (
          <iframe
            title="Rendered resume preview"
            srcDoc={data.rendered_html}
            style={{ width: "100%", minHeight: "1050px", border: 0, background: "#f4f4f4" }}
          />
        ) : (
          <p className="muted" style={{ padding: 20 }}>Loading preview...</p>
        )}
      </section>
    </>
  );
}

function emptyResumeImportData(): AnyRecord {
  return {
    basicInfo: {
      fullName: "",
      email: "",
      phone: "",
      location: "",
      linkedInUrl: "",
      githubUrl: "",
      portfolioUrl: "",
      professionalTitle: ""
    },
    summary: "",
    workExperiences: [],
    education: [],
    skillGroups: [],
    projects: [],
    certifications: []
  };
}

function csv(value: unknown): string {
  return Array.isArray(value) ? value.join(", ") : "";
}

function lines(value: unknown): string {
  return Array.isArray(value) ? value.join("\n") : "";
}

function splitLines(value: string): string[] {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}

function splitCsv(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function ResumeImport() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [importData, setImportData] = useState<AnyRecord | null>(null);
  const [parsed, setParsed] = useState<AnyRecord>(emptyResumeImportData());
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadFileName, setUploadFileName] = useState("");
  const [uploadElapsed, setUploadElapsed] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [replaceApproved, setReplaceApproved] = useState(false);

  useEffect(() => {
    if (!uploading) return;
    const startedAt = Date.now();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    setUploadElapsed(0);
    const timer = window.setInterval(() => setUploadElapsed(Math.floor((Date.now() - startedAt) / 1000)), 1000);
    return () => {
      window.clearInterval(timer);
      document.body.style.overflow = previousOverflow;
    };
  }, [uploading]);

  async function uploadFile(file?: File) {
    if (!file || uploading) return;
    try {
      setError("");
      setNotice("");
      setUploadFileName(file.name);
      setUploading(true);
      const formData = new FormData();
      formData.append("file", file);
      const result = await api<AnyRecord>("/api/resume/import/upload", { method: "POST", body: formData });
      setImportData(result);
      setParsed(result.parsedJson || emptyResumeImportData());
      setReplaceApproved(false);
      setNotice(`Parsed ${result.fileName}. Review each section before saving.`);
    } catch (err) {
      setError(String((err as Error).message || err));
    } finally {
      setUploading(false);
    }
  }

  function updateBasic(field: string, value: string) {
    setParsed((current) => ({ ...current, basicInfo: { ...(current.basicInfo || {}), [field]: value } }));
  }

  function updateField(field: string, value: unknown) {
    setParsed((current) => ({ ...current, [field]: value }));
  }

  function updateArray(section: string, index: number, patch: AnyRecord) {
    setParsed((current) => {
      const items = [...(current[section] || [])];
      items[index] = { ...(items[index] || {}), ...patch };
      return { ...current, [section]: items };
    });
  }

  function addArray(section: string, item: AnyRecord) {
    setParsed((current) => ({ ...current, [section]: [...(current[section] || []), item] }));
  }

  function removeArray(section: string, index: number) {
    setParsed((current) => ({ ...current, [section]: (current[section] || []).filter((_: unknown, itemIndex: number) => itemIndex !== index) }));
  }

  async function cancelImport() {
    try {
      if (importData?.importId) {
        await api(`/api/resume/import/${importData.importId}`, { method: "DELETE" });
      }
      navigate("/resumes");
    } catch (err) {
      setError(String((err as Error).message || err));
    }
  }

  async function confirmImport() {
    if (!importData?.importId) return;
    if (importData.hasExistingResumeData && !replaceApproved) {
      setError("Existing resume data found. Choose Replace existing resume data or Cancel before confirming.");
      return;
    }
    try {
      setError("");
      setConfirming(true);
      const result = await api<AnyRecord>(`/api/resume/import/${importData.importId}/confirm`, {
        method: "POST",
        body: { structuredData: parsed, replaceExisting: replaceApproved || !importData.hasExistingResumeData }
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["resumes"] }),
        queryClient.invalidateQueries({ queryKey: ["me"] })
      ]);
      const preview = await api<AnyRecord>("/api/resume/generate", {
        method: "POST",
        body: { templateKey: "nz-ats-classic", resumeId: result.resumeId, jobId: null, outputFormat: "html" }
      });
      navigate(`/resumes/preview/${preview.generatedResumeId}`);
    } catch (err) {
      setError(String((err as Error).message || err));
    } finally {
      setConfirming(false);
    }
  }

  const data = parsed || emptyResumeImportData();
  const basic = data.basicInfo || {};
  const uploadStage = uploadElapsed < 5
    ? "Uploading and reading your file"
    : uploadElapsed < 15
      ? "Extracting resume text"
      : "Qwen is structuring your resume";

  return (
    <>
      <PageTitle title="Resume Import" subtitle="Upload an existing resume, review the extracted structure, then save it into Resume Manager." />
      <Notice notice={notice} error={error} />
      {uploading ? (
        <div className="resume-processing-overlay" role="dialog" aria-modal="true" aria-labelledby="resume-processing-title">
          <div className="resume-processing-panel" role="status" aria-live="polite">
            <div className="resume-processing-icon" aria-hidden="true">
              <FileText size={28} />
              <LoaderCircle className="upload-spinner" size={22} />
            </div>
            <div className="resume-processing-copy">
              <span className="processing-label">RESUME IMPORT</span>
              <h2 id="resume-processing-title">Processing your resume</h2>
              <p>{uploadStage}</p>
            </div>
            <div className="progress-track" aria-hidden="true">
              <span className="progress-indicator" />
            </div>
            <div className="resume-processing-meta">
              <span>{uploadFileName}</span>
              <strong>{uploadElapsed}s</strong>
            </div>
            <p className="resume-processing-note">Qwen is carefully mapping your experience into the resume template. This may take about a minute. Please keep this page open.</p>
          </div>
        </div>
      ) : null}
      <section
        className={`card upload-zone${uploading ? " is-uploading" : ""}`}
        aria-busy={uploading}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          if (!uploading) uploadFile(event.dataTransfer.files?.[0]);
        }}
      >
        <div className="upload-copy">
          <h2>Upload resume</h2>
          <p className="muted">Supported formats: PDF, DOCX, TXT, Markdown.</p>
        </div>
        <label
          className={`button-link${uploading ? " is-disabled" : ""}`}
          htmlFor="resume-import-file"
          aria-disabled={uploading}
          onClick={(event) => uploading && event.preventDefault()}
        >
          {uploading ? <LoaderCircle className="upload-spinner" size={16} /> : <Upload size={16} />}
          {uploading ? "Parsing..." : "Choose file"}
        </label>
        <input
          id="resume-import-file"
          className="visually-hidden"
          type="file"
          disabled={uploading}
          accept=".pdf,.docx,.txt,.md,.markdown,application/pdf,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(event) => uploadFile(event.target.files?.[0])}
        />
      </section>

      {importData ? (
        <div className="stack" style={{ marginTop: 16 }}>
          <section className="card">
            <div className="row">
              <strong>{importData.fileName}</strong>
              {pill(importData.status, importData.status === "Parsed" ? "success" : "warn")}
              {pill(importData.fileType?.toUpperCase?.() || "FILE")}
            </div>
            <p className="muted">{importData.errorMessage}</p>
            {importData.hasExistingResumeData ? (
              <div className="error stack">
                <strong>Existing resume data found.</strong>
                <p>Import will not save until you explicitly choose how to handle existing data.</p>
                <div className="row">
                  <button className={replaceApproved ? "" : "secondary"} onClick={() => setReplaceApproved(true)}>Replace existing resume data</button>
                  <button className="danger" onClick={cancelImport}>Cancel</button>
                </div>
              </div>
            ) : null}
          </section>

          <section className="card stack">
            <h2>Basic Info</h2>
            <div className="grid cols-2">
              <label>Full name <input value={basic.fullName || ""} onChange={(event) => updateBasic("fullName", event.target.value)} /></label>
              <label>Professional title <input value={basic.professionalTitle || ""} onChange={(event) => updateBasic("professionalTitle", event.target.value)} /></label>
              <label>Email <input value={basic.email || ""} onChange={(event) => updateBasic("email", event.target.value)} /></label>
              <label>Phone <input value={basic.phone || ""} onChange={(event) => updateBasic("phone", event.target.value)} /></label>
              <label>Location <input value={basic.location || ""} onChange={(event) => updateBasic("location", event.target.value)} /></label>
              <label>LinkedIn <input value={basic.linkedInUrl || ""} onChange={(event) => updateBasic("linkedInUrl", event.target.value)} /></label>
              <label>GitHub <input value={basic.githubUrl || ""} onChange={(event) => updateBasic("githubUrl", event.target.value)} /></label>
              <label>Portfolio <input value={basic.portfolioUrl || ""} onChange={(event) => updateBasic("portfolioUrl", event.target.value)} /></label>
            </div>
            <label>Summary <textarea value={data.summary || ""} onChange={(event) => updateField("summary", event.target.value)} /></label>
          </section>

          <section className="card stack">
            <div className="toolbar"><h2>Skills</h2><button className="secondary" onClick={() => addArray("skillGroups", { name: "Skills", skills: [] })}>Add group</button></div>
            {(data.skillGroups || []).map((group: AnyRecord, index: number) => (
              <div className="section-panel" key={index}>
                <div className="grid cols-2">
                  <label>Group <input value={group.name || ""} onChange={(event) => updateArray("skillGroups", index, { name: event.target.value })} /></label>
                  <label>Skills <input value={csv(group.skills)} onChange={(event) => updateArray("skillGroups", index, { skills: splitCsv(event.target.value) })} /></label>
                </div>
                <button className="danger" onClick={() => removeArray("skillGroups", index)}>Remove</button>
              </div>
            ))}
          </section>

          <section className="card stack">
            <div className="toolbar"><h2>Work Experience</h2><button className="secondary" onClick={() => addArray("workExperiences", { company: "", jobTitle: "", location: "", startDate: "", endDate: "", isCurrent: false, description: "", achievements: [], techStack: [] })}>Add work</button></div>
            {(data.workExperiences || []).map((item: AnyRecord, index: number) => (
              <div className="section-panel" key={index}>
                <div className="grid cols-2">
                  <label>Job title <input value={item.jobTitle || ""} onChange={(event) => updateArray("workExperiences", index, { jobTitle: event.target.value })} /></label>
                  <label>Company <input value={item.company || ""} onChange={(event) => updateArray("workExperiences", index, { company: event.target.value })} /></label>
                  <label>Location <input value={item.location || ""} onChange={(event) => updateArray("workExperiences", index, { location: event.target.value })} /></label>
                  <label>Start date <input value={item.startDate || ""} onChange={(event) => updateArray("workExperiences", index, { startDate: event.target.value })} /></label>
                  <label>End date <input value={item.endDate || ""} onChange={(event) => updateArray("workExperiences", index, { endDate: event.target.value })} /></label>
                  <label>Tech stack <input value={csv(item.techStack)} onChange={(event) => updateArray("workExperiences", index, { techStack: splitCsv(event.target.value) })} /></label>
                </div>
                <label>Description <textarea value={item.description || ""} onChange={(event) => updateArray("workExperiences", index, { description: event.target.value })} /></label>
                <label>Achievements <textarea value={lines(item.achievements)} onChange={(event) => updateArray("workExperiences", index, { achievements: splitLines(event.target.value) })} /></label>
                <button className="danger" onClick={() => removeArray("workExperiences", index)}>Remove</button>
              </div>
            ))}
          </section>

          <section className="card stack">
            <div className="toolbar"><h2>Projects</h2><button className="secondary" onClick={() => addArray("projects", { name: "", role: "", description: "", achievements: [], techStack: [], url: "" })}>Add project</button></div>
            {(data.projects || []).map((item: AnyRecord, index: number) => (
              <div className="section-panel" key={index}>
                <div className="grid cols-2">
                  <label>Name <input value={item.name || ""} onChange={(event) => updateArray("projects", index, { name: event.target.value })} /></label>
                  <label>Role <input value={item.role || ""} onChange={(event) => updateArray("projects", index, { role: event.target.value })} /></label>
                  <label>URL <input value={item.url || ""} onChange={(event) => updateArray("projects", index, { url: event.target.value })} /></label>
                  <label>Tech stack <input value={csv(item.techStack)} onChange={(event) => updateArray("projects", index, { techStack: splitCsv(event.target.value) })} /></label>
                </div>
                <label>Description <textarea value={item.description || ""} onChange={(event) => updateArray("projects", index, { description: event.target.value })} /></label>
                <label>Achievements <textarea value={lines(item.achievements)} onChange={(event) => updateArray("projects", index, { achievements: splitLines(event.target.value) })} /></label>
                <button className="danger" onClick={() => removeArray("projects", index)}>Remove</button>
              </div>
            ))}
          </section>

          <section className="card stack">
            <div className="toolbar"><h2>Education</h2><button className="secondary" onClick={() => addArray("education", { institution: "", degree: "", fieldOfStudy: "", location: "", startDate: "", endDate: "", description: "" })}>Add education</button></div>
            {(data.education || []).map((item: AnyRecord, index: number) => (
              <div className="section-panel" key={index}>
                <div className="grid cols-2">
                  <label>Institution <input value={item.institution || ""} onChange={(event) => updateArray("education", index, { institution: event.target.value })} /></label>
                  <label>Degree <input value={item.degree || ""} onChange={(event) => updateArray("education", index, { degree: event.target.value })} /></label>
                  <label>Field <input value={item.fieldOfStudy || ""} onChange={(event) => updateArray("education", index, { fieldOfStudy: event.target.value })} /></label>
                  <label>Location <input value={item.location || ""} onChange={(event) => updateArray("education", index, { location: event.target.value })} /></label>
                </div>
                <label>Description <textarea value={item.description || ""} onChange={(event) => updateArray("education", index, { description: event.target.value })} /></label>
                <button className="danger" onClick={() => removeArray("education", index)}>Remove</button>
              </div>
            ))}
          </section>

          <section className="card stack">
            <div className="toolbar"><h2>Certifications</h2><button className="secondary" onClick={() => addArray("certifications", { name: "", issuer: "", issueDate: "", expiryDate: "", credentialUrl: "" })}>Add certification</button></div>
            {(data.certifications || []).map((item: AnyRecord, index: number) => (
              <div className="section-panel" key={index}>
                <div className="grid cols-2">
                  <label>Name <input value={item.name || ""} onChange={(event) => updateArray("certifications", index, { name: event.target.value })} /></label>
                  <label>Issuer <input value={item.issuer || ""} onChange={(event) => updateArray("certifications", index, { issuer: event.target.value })} /></label>
                  <label>Issue date <input value={item.issueDate || ""} onChange={(event) => updateArray("certifications", index, { issueDate: event.target.value })} /></label>
                  <label>Credential URL <input value={item.credentialUrl || ""} onChange={(event) => updateArray("certifications", index, { credentialUrl: event.target.value })} /></label>
                </div>
                <button className="danger" onClick={() => removeArray("certifications", index)}>Remove</button>
              </div>
            ))}
          </section>

          <section className="card">
            <div className="row">
              <button disabled={confirming || (importData.hasExistingResumeData && !replaceApproved)} onClick={confirmImport}>
                {confirming ? "Saving..." : "Confirm Import"}
              </button>
              <button className="secondary" onClick={cancelImport}>Cancel</button>
            </div>
          </section>
        </div>
      ) : null}
    </>
  );
}

function parseResumeContentClient(content?: string): AnyRecord {
  try {
    const parsed = JSON.parse(content || "{}");
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return { summary: content || "" };
  }
}

const resumeEditorSections = [
  { id: "basic", label: "Personal Details" },
  { id: "summary", label: "Professional Summary" },
  { id: "work", label: "Work Experience" },
  { id: "education", label: "Education" },
  { id: "skills", label: "Skills" },
  { id: "projects", label: "Projects" },
  { id: "certifications", label: "Certifications" }
];

function resumeEditorData(content?: string): AnyRecord {
  const empty = emptyResumeImportData();
  const parsed = parseResumeContentClient(content);
  return {
    ...empty,
    ...parsed,
    basicInfo: { ...empty.basicInfo, ...(parsed.basicInfo || {}) },
    workExperiences: Array.isArray(parsed.workExperiences) ? parsed.workExperiences : Array.isArray(parsed.workExperience) ? parsed.workExperience : [],
    education: Array.isArray(parsed.education) ? parsed.education : [],
    skillGroups: Array.isArray(parsed.skillGroups) ? parsed.skillGroups : [],
    projects: Array.isArray(parsed.projects) ? parsed.projects : [],
    certifications: Array.isArray(parsed.certifications) ? parsed.certifications : []
  };
}

function ResumeEditor() {
  const { id = "", section = "basic" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<AnyRecord>(emptyResumeImportData());
  const [resumeName, setResumeName] = useState("");
  const [resumeType, setResumeType] = useState("General");
  const [isDefault, setIsDefault] = useState(false);
  const [loadedId, setLoadedId] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const resumeQuery = useQuery({
    queryKey: ["resume", id],
    queryFn: () => api<AnyRecord>(`/api/resumes/${id}`),
    enabled: Boolean(id)
  });
  const resume = resumeQuery.data;
  const activeSection = resumeEditorSections.find((item) => item.id === section) || resumeEditorSections[0];

  useEffect(() => {
    if (!resume?.id || resume.id === loadedId) return;
    setDraft(resumeEditorData(resume.content_markdown));
    setResumeName(resume.name || "Untitled Resume");
    setResumeType(resume.type || "General");
    setIsDefault(Boolean(resume.is_default));
    setLoadedId(resume.id);
  }, [resume, loadedId]);

  function updateBasic(field: string, value: string) {
    setDraft((current) => ({ ...current, basicInfo: { ...(current.basicInfo || {}), [field]: value } }));
  }

  function updateField(field: string, value: unknown) {
    setDraft((current) => ({ ...current, [field]: value }));
  }

  function addItem(field: string, value: AnyRecord) {
    setDraft((current) => ({ ...current, [field]: [...(current[field] || []), value] }));
  }

  function updateItem(field: string, index: number, patch: AnyRecord) {
    setDraft((current) => {
      const items = [...(current[field] || [])];
      items[index] = { ...(items[index] || {}), ...patch };
      return { ...current, [field]: items };
    });
  }

  function removeItem(field: string, index: number) {
    setDraft((current) => ({ ...current, [field]: (current[field] || []).filter((_: unknown, itemIndex: number) => itemIndex !== index) }));
  }

  async function saveDraft(showNotice = true) {
    setError("");
    setBusy("save");
    try {
      const result = await api<AnyRecord>(`/api/resumes/${id}`, {
        method: "PUT",
        body: { name: resumeName, type: resumeType, isDefault, structuredData: draft }
      });
      queryClient.setQueryData(["resume", id], result);
      await queryClient.invalidateQueries({ queryKey: ["resumes"] });
      if (showNotice) setNotice("Resume changes saved.");
      return result;
    } catch (err) {
      setError(String((err as Error).message || err));
      throw err;
    } finally {
      setBusy("");
    }
  }

  async function generate(outputFormat: "html" | "pdf") {
    try {
      setNotice("");
      await saveDraft(false);
      setBusy(outputFormat);
      const result = await api<AnyRecord>("/api/resume/generate", {
        method: "POST",
        body: { templateKey: "nz-ats-classic", resumeId: id, jobId: null, outputFormat }
      });
      if (outputFormat === "pdf" && result.pdfUrl) {
        window.open(result.pdfUrl, "_blank", "noopener,noreferrer");
        setNotice("PDF generated from the latest saved changes.");
      } else {
        navigate(`/resumes/preview/${result.generatedResumeId}`);
      }
    } catch {
      // saveDraft or generate already reports the actionable error.
    } finally {
      setBusy("");
    }
  }

  const sectionCounts: Record<string, number | null> = {
    basic: null,
    summary: null,
    work: (draft.workExperiences || []).length,
    education: (draft.education || []).length,
    skills: (draft.skillGroups || []).length,
    projects: (draft.projects || []).length,
    certifications: (draft.certifications || []).length
  };

  function emptySection(message: string) {
    return <div className="resume-editor-empty"><p>{message}</p></div>;
  }

  let sectionContent: ReactNode;
  if (activeSection.id === "basic") {
    const basic = draft.basicInfo || {};
    sectionContent = (
      <div className="grid cols-2">
        <label>Full name <input value={basic.fullName || ""} onChange={(event) => updateBasic("fullName", event.target.value)} /></label>
        <label>Professional title <input value={basic.professionalTitle || ""} onChange={(event) => updateBasic("professionalTitle", event.target.value)} /></label>
        <label>Email <input type="email" value={basic.email || ""} onChange={(event) => updateBasic("email", event.target.value)} /></label>
        <label>Phone <input value={basic.phone || ""} onChange={(event) => updateBasic("phone", event.target.value)} /></label>
        <label>Location <input value={basic.location || ""} onChange={(event) => updateBasic("location", event.target.value)} /></label>
        <label>LinkedIn <input value={basic.linkedInUrl || ""} onChange={(event) => updateBasic("linkedInUrl", event.target.value)} /></label>
        <label>GitHub <input value={basic.githubUrl || ""} onChange={(event) => updateBasic("githubUrl", event.target.value)} /></label>
        <label>Portfolio <input value={basic.portfolioUrl || ""} onChange={(event) => updateBasic("portfolioUrl", event.target.value)} /></label>
      </div>
    );
  } else if (activeSection.id === "summary") {
    sectionContent = <label>Professional summary <textarea className="resume-long-text" value={draft.summary || ""} onChange={(event) => updateField("summary", event.target.value)} /></label>;
  } else if (activeSection.id === "work") {
    sectionContent = (
      <div className="stack">
        <div className="editor-section-actions"><button onClick={() => addItem("workExperiences", { company: "", jobTitle: "", location: "", startDate: "", endDate: "", isCurrent: false, description: "", achievements: [], techStack: [] })}><Plus size={16} /> Add work experience</button></div>
        {(draft.workExperiences || []).length ? (draft.workExperiences || []).map((item: AnyRecord, index: number) => (
          <article className="section-panel" key={index}>
            <div className="editor-item-heading"><strong>Experience {index + 1}</strong><button className="danger" aria-label={`Remove work experience ${index + 1}`} onClick={() => removeItem("workExperiences", index)}><Trash2 size={16} /> Remove</button></div>
            <div className="grid cols-2">
              <label>Job title <input value={item.jobTitle || ""} onChange={(event) => updateItem("workExperiences", index, { jobTitle: event.target.value })} /></label>
              <label>Company <input value={item.company || ""} onChange={(event) => updateItem("workExperiences", index, { company: event.target.value })} /></label>
              <label>Location <input value={item.location || ""} onChange={(event) => updateItem("workExperiences", index, { location: event.target.value })} /></label>
              <label>Start date <input value={item.startDate || ""} onChange={(event) => updateItem("workExperiences", index, { startDate: event.target.value })} /></label>
              <label>End date <input disabled={Boolean(item.isCurrent)} value={item.endDate || ""} onChange={(event) => updateItem("workExperiences", index, { endDate: event.target.value })} /></label>
              <label className="row"><input style={{ width: "auto" }} type="checkbox" checked={Boolean(item.isCurrent)} onChange={(event) => updateItem("workExperiences", index, { isCurrent: event.target.checked, endDate: event.target.checked ? "" : item.endDate })} /> Current role</label>
            </div>
            <label>Description <textarea value={item.description || ""} onChange={(event) => updateItem("workExperiences", index, { description: event.target.value })} /></label>
            <label>Achievements, one per line <textarea value={lines(item.achievements)} onChange={(event) => updateItem("workExperiences", index, { achievements: splitLines(event.target.value) })} /></label>
            <label>Technology stack, comma separated <input value={csv(item.techStack)} onChange={(event) => updateItem("workExperiences", index, { techStack: splitCsv(event.target.value) })} /></label>
          </article>
        )) : emptySection("No work experience yet. Add each role as a separate entry.")}
      </div>
    );
  } else if (activeSection.id === "education") {
    sectionContent = (
      <div className="stack">
        <div className="editor-section-actions"><button onClick={() => addItem("education", { institution: "", degree: "", fieldOfStudy: "", location: "", startDate: "", endDate: "", description: "" })}><Plus size={16} /> Add education</button></div>
        {(draft.education || []).length ? (draft.education || []).map((item: AnyRecord, index: number) => (
          <article className="section-panel" key={index}>
            <div className="editor-item-heading"><strong>Education {index + 1}</strong><button className="danger" aria-label={`Remove education ${index + 1}`} onClick={() => removeItem("education", index)}><Trash2 size={16} /> Remove</button></div>
            <div className="grid cols-2">
              <label>Institution <input value={item.institution || ""} onChange={(event) => updateItem("education", index, { institution: event.target.value })} /></label>
              <label>Degree <input value={item.degree || ""} onChange={(event) => updateItem("education", index, { degree: event.target.value })} /></label>
              <label>Field of study <input value={item.fieldOfStudy || ""} onChange={(event) => updateItem("education", index, { fieldOfStudy: event.target.value })} /></label>
              <label>Location <input value={item.location || ""} onChange={(event) => updateItem("education", index, { location: event.target.value })} /></label>
              <label>Start date <input value={item.startDate || ""} onChange={(event) => updateItem("education", index, { startDate: event.target.value })} /></label>
              <label>End date <input value={item.endDate || ""} onChange={(event) => updateItem("education", index, { endDate: event.target.value })} /></label>
            </div>
            <label>Description <textarea value={item.description || ""} onChange={(event) => updateItem("education", index, { description: event.target.value })} /></label>
          </article>
        )) : emptySection("No education entries yet.")}
      </div>
    );
  } else if (activeSection.id === "skills") {
    sectionContent = (
      <div className="stack">
        <div className="editor-section-actions"><button onClick={() => addItem("skillGroups", { name: "", skills: [] })}><Plus size={16} /> Add skill group</button></div>
        {(draft.skillGroups || []).length ? (draft.skillGroups || []).map((item: AnyRecord, index: number) => (
          <article className="section-panel" key={index}>
            <div className="editor-item-heading"><strong>Skill group {index + 1}</strong><button className="danger" aria-label={`Remove skill group ${index + 1}`} onClick={() => removeItem("skillGroups", index)}><Trash2 size={16} /> Remove</button></div>
            <label>Group name <input value={item.name || ""} onChange={(event) => updateItem("skillGroups", index, { name: event.target.value })} /></label>
            <label>Skills, comma separated <textarea value={csv(item.skills)} onChange={(event) => updateItem("skillGroups", index, { skills: splitCsv(event.target.value) })} /></label>
          </article>
        )) : emptySection("No skill groups yet. Group related skills for easier scanning.")}
      </div>
    );
  } else if (activeSection.id === "projects") {
    sectionContent = (
      <div className="stack">
        <div className="editor-section-actions"><button onClick={() => addItem("projects", { name: "", role: "", description: "", achievements: [], techStack: [], url: "" })}><Plus size={16} /> Add project</button></div>
        {(draft.projects || []).length ? (draft.projects || []).map((item: AnyRecord, index: number) => (
          <article className="section-panel" key={index}>
            <div className="editor-item-heading"><strong>Project {index + 1}</strong><button className="danger" aria-label={`Remove project ${index + 1}`} onClick={() => removeItem("projects", index)}><Trash2 size={16} /> Remove</button></div>
            <div className="grid cols-2">
              <label>Project name <input value={item.name || ""} onChange={(event) => updateItem("projects", index, { name: event.target.value })} /></label>
              <label>Role <input value={item.role || ""} onChange={(event) => updateItem("projects", index, { role: event.target.value })} /></label>
              <label>Project URL <input value={item.url || ""} onChange={(event) => updateItem("projects", index, { url: event.target.value })} /></label>
              <label>Technology stack <input value={csv(item.techStack)} onChange={(event) => updateItem("projects", index, { techStack: splitCsv(event.target.value) })} /></label>
            </div>
            <label>Description <textarea value={item.description || ""} onChange={(event) => updateItem("projects", index, { description: event.target.value })} /></label>
            <label>Achievements, one per line <textarea value={lines(item.achievements)} onChange={(event) => updateItem("projects", index, { achievements: splitLines(event.target.value) })} /></label>
          </article>
        )) : emptySection("No projects yet.")}
      </div>
    );
  } else {
    sectionContent = (
      <div className="stack">
        <div className="editor-section-actions"><button onClick={() => addItem("certifications", { name: "", issuer: "", issueDate: "", expiryDate: "", credentialUrl: "" })}><Plus size={16} /> Add certification</button></div>
        {(draft.certifications || []).length ? (draft.certifications || []).map((item: AnyRecord, index: number) => (
          <article className="section-panel" key={index}>
            <div className="editor-item-heading"><strong>Certification {index + 1}</strong><button className="danger" aria-label={`Remove certification ${index + 1}`} onClick={() => removeItem("certifications", index)}><Trash2 size={16} /> Remove</button></div>
            <div className="grid cols-2">
              <label>Name <input value={item.name || ""} onChange={(event) => updateItem("certifications", index, { name: event.target.value })} /></label>
              <label>Issuer <input value={item.issuer || ""} onChange={(event) => updateItem("certifications", index, { issuer: event.target.value })} /></label>
              <label>Issue date <input value={item.issueDate || ""} onChange={(event) => updateItem("certifications", index, { issueDate: event.target.value })} /></label>
              <label>Expiry date <input value={item.expiryDate || ""} onChange={(event) => updateItem("certifications", index, { expiryDate: event.target.value })} /></label>
            </div>
            <label>Credential URL <input value={item.credentialUrl || ""} onChange={(event) => updateItem("certifications", index, { credentialUrl: event.target.value })} /></label>
          </article>
        )) : emptySection("No certifications yet.")}
      </div>
    );
  }

  if (resumeQuery.isLoading) return <><PageTitle title="Resume Editor" /><section className="card">Loading resume...</section></>;
  if (resumeQuery.error || !resume?.id) return <><PageTitle title="Resume Editor" /><Notice error={resumeQuery.error ? String((resumeQuery.error as Error).message) : "Resume not found."} /></>;

  return (
    <>
      <PageTitle title="Resume Editor" subtitle="Edit one template section at a time, then preview or export the latest saved version." />
      <Notice notice={notice} error={error} />
      <div className="resume-editor-layout">
        <aside className="resume-editor-sidebar">
          <button className="secondary resume-back-button" onClick={() => navigate("/resumes")}><ArrowLeft size={16} /> Resume Manager</button>
          <div className="resume-editor-settings">
            <label>Resume name <input value={resumeName} onChange={(event) => setResumeName(event.target.value)} /></label>
            <label>Type <select value={resumeType} onChange={(event) => setResumeType(event.target.value)}><option>Master</option><option>General</option><option>Tailored</option></select></label>
            <label className="row"><input style={{ width: "auto" }} type="checkbox" checked={isDefault} onChange={(event) => setIsDefault(event.target.checked)} /> Default resume</label>
          </div>
          <nav className="resume-section-menu" aria-label="Resume template sections">
            {resumeEditorSections.map((item) => (
              <NavLink key={item.id} to={`/resumes/${id}/edit/${item.id}`} className={item.id === activeSection.id ? "active" : ""}>
                <span>{item.label}</span>
                {sectionCounts[item.id] !== null ? <small>{sectionCounts[item.id]}</small> : null}
              </NavLink>
            ))}
          </nav>
        </aside>
        <main className="resume-editor-workspace">
          <header className="resume-editor-header">
            <div><span className="processing-label">NZ ATS CLASSIC</span><h2>{activeSection.label}</h2></div>
            <div className="row">
              <button className="secondary" disabled={Boolean(busy)} onClick={() => generate("html")}><Eye size={16} /> Preview</button>
              <button className="secondary" disabled={Boolean(busy)} onClick={() => generate("pdf")}><Download size={16} /> PDF</button>
              <button disabled={Boolean(busy)} onClick={() => saveDraft()}><Save size={16} /> {busy === "save" ? "Saving..." : "Save changes"}</button>
            </div>
          </header>
          <div className="resume-editor-content">{sectionContent}</div>
        </main>
      </div>
    </>
  );
}

function ResumeWizard() {
  const navigate = useNavigate();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const { data = [] } = useQuery({ queryKey: ["resumes"], queryFn: () => api<AnyRecord[]>("/api/resumes") });
  const resume = data.find((item) => item.is_default) || data[0];
  const structured = parseResumeContentClient(resume?.content_markdown);
  const basic = structured.basicInfo || {};

  async function generate(outputFormat: "html" | "pdf") {
    if (!resume?.id) return;
    try {
      setError("");
      setBusy(outputFormat);
      const result = await api<AnyRecord>("/api/resume/generate", {
        method: "POST",
        body: { templateKey: "nz-ats-classic", resumeId: resume.id, jobId: null, outputFormat }
      });
      if (outputFormat === "pdf" && result.pdfUrl) {
        window.open(result.pdfUrl, "_blank", "noopener,noreferrer");
        setNotice("PDF generated.");
      } else {
        navigate(`/resumes/preview/${result.generatedResumeId}`);
      }
    } catch (err) {
      setError(String((err as Error).message || err));
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <PageTitle title="Resume Wizard" subtitle="Review the saved structured resume before generating application documents." />
      <Notice notice={notice} error={error} />
      {!resume ? (
        <section className="card stack">
          <p className="muted">No resume data yet.</p>
          <button onClick={() => navigate("/resume/import")}>Import resume</button>
        </section>
      ) : (
        <div className="stack">
          <section className="card">
            <div className="row">
              <strong>{resume.name}</strong>
              {pill(resume.type)}
              {resume.is_default ? pill("Default", "success") : null}
            </div>
            <div className="row" style={{ marginTop: 12 }}>
              <button className="secondary" disabled={busy === "html"} onClick={() => generate("html")}><Eye size={16} /> Preview</button>
              <button disabled={busy === "pdf"} onClick={() => generate("pdf")}><Download size={16} /> Export PDF</button>
              <button className="secondary" onClick={() => navigate("/resume/import")}>Import another</button>
            </div>
          </section>
          <section className="card stack">
            <h2>Basic Info</h2>
            <div className="grid cols-2">
              <p><strong>Name</strong><br />{basic.fullName || basic.name || "Not set"}</p>
              <p><strong>Title</strong><br />{basic.professionalTitle || basic.title || "Not set"}</p>
              <p><strong>Email</strong><br />{basic.email || "Not set"}</p>
              <p><strong>Location</strong><br />{basic.location || "Not set"}</p>
            </div>
          </section>
          <section className="card">
            <h2>Summary</h2>
            <p>{structured.summary || structured.professionalSummary || "Not set"}</p>
          </section>
          <section className="card">
            <h2>Skills</h2>
            {(structured.skillGroups || []).length ? (
              <ul>{structured.skillGroups.map((group: AnyRecord, index: number) => <li key={index}><strong>{group.name || "Skills"}:</strong> {csv(group.skills)}</li>)}</ul>
            ) : <p className="muted">No skills saved.</p>}
          </section>
          <section className="card">
            <h2>Work Experience</h2>
            {(structured.workExperiences || structured.workExperience || []).length ? (
              <ul>{(structured.workExperiences || structured.workExperience || []).map((item: AnyRecord, index: number) => <li key={index}>{item.jobTitle || item.title || "Experience"} {item.company ? `at ${item.company}` : ""}</li>)}</ul>
            ) : <p className="muted">No work experience saved.</p>}
          </section>
        </div>
      )}
    </>
  );
}

function CoverLetters() {
  const queryClient = useQueryClient();
  const [edit, setEdit] = useState<AnyRecord | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const { data = [] } = useQuery({ queryKey: ["covers"], queryFn: () => api<AnyRecord[]>("/api/cover-letter-templates") });
  const form = useForm<AnyRecord>({ values: edit || { name: "", contentMarkdown: "", isDefault: false } });

  async function refresh(message = "") {
    await queryClient.invalidateQueries({ queryKey: ["covers"] });
    if (message) setNotice(message);
  }

  return (
    <>
      <PageTitle title="Cover Letter Manager" subtitle="维护通用模板，用于海投和本地 fallback 生成。" />
      <Notice notice={notice} error={error} />
      <div className="split">
        <section className="card">
          <h2>{edit?.id ? "Edit Template" : "New Template"}</h2>
          <form
            className="stack"
            onSubmit={form.handleSubmit(async (values) => {
              try {
                setError("");
                await api(edit?.id ? `/api/cover-letter-templates/${edit.id}` : "/api/cover-letter-templates", {
                  method: edit?.id ? "PUT" : "POST",
                  body: { ...values, isDefault: Boolean(values.isDefault) }
                });
                setEdit(null);
                await refresh("Template saved.");
              } catch (err) {
                setError(String((err as Error).message || err));
              }
            })}
          >
            <label>Name <input {...form.register("name", { required: true })} /></label>
            <label>Markdown <textarea style={{ minHeight: 320 }} {...form.register("contentMarkdown")} placeholder="Dear Hiring Team... {{title}} {{company}}" /></label>
            <label className="row"><input style={{ width: "auto" }} type="checkbox" {...form.register("isDefault")} /> Default template</label>
            <button>Save template</button>
          </form>
        </section>
        <section className="card">
          <h2>Templates</h2>
          {data.length ? data.map((item) => (
            <div className="card" style={{ boxShadow: "none", marginBottom: 10 }} key={item.id}>
              <div className="row"><strong>{item.name}</strong>{item.is_default ? pill("Default", "success") : null}</div>
              <p className="muted">{item.updated_at}</p>
              <div className="row">
                <button className="secondary" onClick={() => setEdit({ id: item.id, name: item.name, contentMarkdown: item.content_markdown, isDefault: Boolean(item.is_default) })}>Edit</button>
                <button className="secondary" onClick={() => api(`/api/cover-letter-templates/${item.id}/set-default`, { method: "POST", body: {} }).then(() => refresh("Default template updated.")).catch((err) => setError(String(err.message || err)))}>Set Default</button>
                <button className="danger" onClick={() => confirm("Delete this template?") && api(`/api/cover-letter-templates/${item.id}`, { method: "DELETE" }).then(() => refresh("Template deleted.")).catch((err) => setError(String(err.message || err)))}>Delete</button>
              </div>
            </div>
          )) : <p className="muted">No templates yet.</p>}
        </section>
      </div>
    </>
  );
}

function JobSearch() {
  const navigate = useNavigate();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [generatedUrl, setGeneratedUrl] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisElapsed, setAnalysisElapsed] = useState(0);
  const [analysis, setAnalysis] = useState<AnyRecord | null>(null);
  const urlForm = useForm({ defaultValues: { source: "SEEK", keywords: "", location: "" } });
  const jobForm = useForm({ defaultValues: { source: "Website", sourceUrl: "", applyUrl: "", title: "", company: "", location: "", workMode: "", salaryText: "", originalDescription: "" } });

  useEffect(() => {
    if (!analyzing) return;
    const startedAt = Date.now();
    setAnalysisElapsed(0);
    const timer = window.setInterval(() => setAnalysisElapsed(Math.floor((Date.now() - startedAt) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [analyzing]);

  async function analyzeUrl() {
    const sourceUrl = String(jobForm.getValues("sourceUrl") || "").trim();
    if (!sourceUrl) {
      setError("Paste a job URL first.");
      return;
    }
    try {
      setError("");
      setNotice("");
      setAnalysis(null);
      setAnalyzing(true);
      const result = await api<AnyRecord>("/api/job-search/analyze-url", { method: "POST", body: { url: sourceUrl } });
      jobForm.reset({
        source: result.source || "Website",
        sourceUrl: result.sourceUrl || sourceUrl,
        applyUrl: result.applyUrl || result.sourceUrl || sourceUrl,
        title: result.title || "",
        company: result.company || "",
        location: result.location || "",
        workMode: result.workMode || "",
        salaryText: result.salaryText || "",
        originalDescription: result.originalDescription || ""
      });
      setAnalysis(result.analysis || null);
      setNotice("Job page analyzed. Review the populated fields, then import the job.");
    } catch (err) {
      setError(String((err as Error).message || err));
    } finally {
      setAnalyzing(false);
    }
  }

  const analysisStage = analysisElapsed < 5
    ? "Fetching and validating the job page"
    : analysisElapsed < 10
      ? "Removing navigation and page noise"
      : "Qwen is extracting the job details";

  return (
    <>
      <PageTitle title="Job Search" subtitle="Paste a job URL to fetch, clean, and structure the advertisement with local AI." />
      <Notice notice={notice} error={error} />
      {analyzing ? (
        <div className="resume-processing-overlay" role="dialog" aria-modal="true" aria-labelledby="job-analysis-title">
          <div className="resume-processing-panel" role="status" aria-live="polite">
            <div className="resume-processing-icon" aria-hidden="true"><Globe2 size={28} /><LoaderCircle className="upload-spinner" size={22} /></div>
            <div className="resume-processing-copy">
              <span className="processing-label">JOB URL IMPORT</span>
              <h2 id="job-analysis-title">Analyzing job advertisement</h2>
              <p>{analysisStage}</p>
            </div>
            <div className="progress-track" aria-hidden="true"><span className="progress-indicator" /></div>
            <div className="resume-processing-meta"><span>{jobForm.getValues("sourceUrl")}</span><strong>{analysisElapsed}s</strong></div>
            <p className="resume-processing-note">The program fetches the page first, removes irrelevant content, then sends only the useful job text to your local Qwen model.</p>
          </div>
        </div>
      ) : null}
      <section className="card job-url-import">
        <div>
          <span className="processing-label">AUTOMATIC IMPORT</span>
          <h2>Paste a job URL</h2>
          <p className="muted">The page is fetched locally, cleaned, and analyzed before any fields are filled.</p>
        </div>
        <form className="job-url-form" onSubmit={(event) => { event.preventDefault(); analyzeUrl(); }}>
          <label className="job-url-field">Job URL <input type="url" placeholder="https://www.seek.co.nz/job/..." {...jobForm.register("sourceUrl")} /></label>
          <button disabled={analyzing}><Sparkles size={16} /> Analyze URL</button>
        </form>
        {analysis ? (
          <div className="job-analysis-summary">
            <span>{analysis.parserMode === "ai" ? "Qwen analysis" : "Metadata fallback"}</span>
            <span>{analysis.rawChars?.toLocaleString?.() || analysis.rawChars} raw characters</span>
            <span>{analysis.contextChars?.toLocaleString?.() || analysis.contextChars} sent to AI</span>
            <span>{analysis.discardedPercent}% noise removed</span>
            {analysis.hasJobPostingJsonLd ? <span>JobPosting data found</span> : null}
            {analysis.warning ? <strong>{analysis.warning}</strong> : null}
          </div>
        ) : null}
      </section>
      <div className="grid cols-2">
        <section className="card">
          <h2>Generate search URL</h2>
          <form className="stack" onSubmit={urlForm.handleSubmit(async (values) => {
            try {
              setGeneratedUrl((await api<AnyRecord>("/api/job-search/generate-url", { method: "POST", body: values })).url);
            } catch (err) {
              setError(String((err as Error).message || err));
            }
          })}>
            <label>Source <select {...urlForm.register("source")}><option>SEEK</option><option>LinkedIn</option></select></label>
            <label>Keywords <input {...urlForm.register("keywords")} /></label>
            <label>Location <input {...urlForm.register("location")} /></label>
            <button>Generate URL</button>
          </form>
          {generatedUrl ? <p><a href={generatedUrl} target="_blank" rel="noreferrer">{generatedUrl}</a></p> : null}
        </section>
        <section className="card">
          <h2>Review and import</h2>
          <form className="stack" onSubmit={jobForm.handleSubmit(async (values) => {
            try {
              const job = await api<AnyRecord>("/api/job-search/import-text", { method: "POST", body: values });
              setNotice("Job imported.");
              navigate(`/jobs/${job.id}`);
            } catch (err) {
              setError(String((err as Error).message || err));
            }
          })}>
            <label>Source <select {...jobForm.register("source")}><option>Website</option><option>Manual</option><option>SEEK</option><option>LinkedIn</option><option>Indeed</option><option>CareerOpsScanner</option></select></label>
            <label>Apply URL <input {...jobForm.register("applyUrl")} /></label>
            <label>Title <input {...jobForm.register("title", { required: true })} /></label>
            <label>Company <input {...jobForm.register("company")} /></label>
            <label>Location <input {...jobForm.register("location")} /></label>
            <label>Work mode <input {...jobForm.register("workMode")} /></label>
            <label>Salary <input {...jobForm.register("salaryText")} /></label>
            <label>JD / Description <textarea {...jobForm.register("originalDescription", { required: true })} /></label>
            <button disabled={analyzing}>Import Job</button>
          </form>
        </section>
      </div>
    </>
  );
}

function Jobs() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const { data = [] } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<AnyRecord[]>("/api/jobs"),
    refetchInterval: (query) => {
      const jobs = query.state.data as AnyRecord[] | undefined;
      return jobs?.some((job) => ["Pending", "Processing"].includes(job.translation_status) || ["Pending", "Processing"].includes(job.analysis_status)) ? 2000 : false;
    }
  });

  return (
    <>
      <PageTitle title="Jobs" subtitle="按匹配分排序，标记海投、重点或跳过。" />
      <Notice notice={notice} error={error} />
      <section className="card">
        <div className="toolbar">
          <div className="row">
            <button onClick={() => api("/api/career-ops/sync-tracker", { method: "POST", body: {} }).then((r: AnyRecord) => { setNotice(`Tracker sync: imported ${r.imported}, updated ${r.updated}.`); queryClient.invalidateQueries({ queryKey: ["jobs"] }); }).catch((err) => setError(String(err.message || err)))}>Sync Career-Ops Tracker</button>
            <button className="secondary" onClick={() => api("/api/career-ops/sync-results", { method: "POST", body: {} }).then((r: AnyRecord) => { setNotice(`Result sync: reports ${r.reportsSynced}, outputs ${r.outputsLinked}.`); queryClient.invalidateQueries({ queryKey: ["jobs"] }); }).catch((err) => setError(String(err.message || err)))}>Sync Reports/Output</button>
          </div>
        </div>
        <JobTable jobs={data} />
      </section>
    </>
  );
}

function JobTable({ jobs, compact = false }: { jobs: AnyRecord[]; compact?: boolean }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [analyzingJobId, setAnalyzingJobId] = useState("");
  const [analysisElapsed, setAnalysisElapsed] = useState(0);
  const [analysisError, setAnalysisError] = useState("");

  useEffect(() => {
    if (!analyzingJobId) return;
    const startedAt = Date.now();
    setAnalysisElapsed(0);
    const timer = window.setInterval(() => setAnalysisElapsed(Math.floor((Date.now() - startedAt) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [analyzingJobId]);

  if (!jobs.length) return <p className="muted">No jobs yet.</p>;

  async function mark(id: string, tag: string) {
    await api(`/api/jobs/${id}/mark`, { method: "POST", body: { tag } });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    queryClient.invalidateQueries({ queryKey: ["batch"] });
  }

  async function evaluate(id: string) {
    try {
      setAnalysisError("");
      setAnalyzingJobId(id);
      await api(`/api/jobs/${id}/evaluate-local`, { method: "POST", body: {} });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["jobs"] }),
        queryClient.invalidateQueries({ queryKey: ["dashboard"] })
      ]);
    } catch (err) {
      setAnalysisError(String((err as Error).message || err));
    } finally {
      setAnalyzingJobId("");
    }
  }

  const analysisStage = analysisElapsed < 4
    ? "Loading your profile, resume, and job description"
    : analysisElapsed < 10
      ? "Comparing requirements, skills, and experience"
      : "Preparing the match score, strengths, and gaps";

  return (
    <div className="table-wrap">
      {analyzingJobId ? <AiProgressOverlay title="Analyzing job match" stage={analysisStage} elapsed={analysisElapsed} icon={<Gauge size={28} />} note="Qwen is comparing this job with your default resume. Results will appear in the score and grade columns." /> : null}
      {analysisError ? <div className="error">{analysisError}</div> : null}
      <table>
        <thead><tr><th>Score</th><th>Grade</th><th>Title</th><th>Company</th><th>Source</th><th>Location</th><th>Tag</th><th>Status</th>{compact ? null : <><th>Translation</th><th>Analysis</th><th>Actions</th></>}</tr></thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id}>
              <td><strong>{job.match_score || 0}</strong></td>
              <td>{job.match_grade}</td>
              <td>{job.title}</td>
              <td>{job.company}</td>
              <td>{job.source}</td>
              <td>{job.location}</td>
              <td>{pill(job.tag)}</td>
              <td>{pill(job.status, job.status === "Applied" ? "success" : job.status === "Error" ? "danger" : "")}</td>
              {compact ? null : (
                <>
                <td title={job.translation_error || ""}>{pill(job.translation_status || "Pending", job.translation_status === "Completed" ? "success" : job.translation_status === "Failed" ? "danger" : "warn")}</td>
                <td title={job.analysis_error || ""}>{pill(job.analysis_status || "Pending", job.analysis_status === "Completed" ? "success" : job.analysis_status === "Failed" ? "danger" : "warn")}</td>
                <td><div className="row">
                  <button className="secondary" onClick={() => navigate(`/jobs/${job.id}`)}>View</button>
                  <button className="secondary" disabled={Boolean(analyzingJobId)} onClick={() => evaluate(job.id)}>{analyzingJobId === job.id ? "Analyzing..." : "Analyze Match"}</button>
                  <button className="secondary" onClick={() => mark(job.id, "MassApply")}>Mass</button>
                  <button className="secondary" onClick={() => mark(job.id, "Priority")}>Priority</button>
                  <button className="secondary" onClick={() => mark(job.id, "Skip")}>Skip</button>
                </div></td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function JobDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [prompt, setPrompt] = useState<AnyRecord | null>(null);
  const [aiAction, setAiAction] = useState<"translate" | "match" | "">("");
  const [aiElapsed, setAiElapsed] = useState(0);
  const jobQuery = useQuery({
    queryKey: ["job", id],
    queryFn: () => api<AnyRecord>(`/api/jobs/${id}`),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const current = query.state.data as AnyRecord | undefined;
      return current && (["Pending", "Processing"].includes(current.translation_status) || ["Pending", "Processing"].includes(current.analysis_status)) ? 2000 : false;
    }
  });
  const materialsQuery = useQuery({ queryKey: ["materials", id], queryFn: () => api<AnyRecord[]>(`/api/jobs/${id}/materials`), enabled: Boolean(id) });
  const job = jobQuery.data;
  const form = useForm<AnyRecord>({ values: job ? {
    source: job.source || "Manual",
    sourceUrl: job.source_url || "",
    applyUrl: job.apply_url || "",
    title: job.title || "",
    company: job.company || "",
    location: job.location || "",
    originalDescription: job.original_description || ""
  } : {} });

  useEffect(() => {
    if (!aiAction) return;
    const startedAt = Date.now();
    setAiElapsed(0);
    const timer = window.setInterval(() => setAiElapsed(Math.floor((Date.now() - startedAt) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [aiAction]);

  async function refresh(message?: string) {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["job", id] }),
      queryClient.invalidateQueries({ queryKey: ["materials", id] }),
      queryClient.invalidateQueries({ queryKey: ["jobs"] }),
      queryClient.invalidateQueries({ queryKey: ["dashboard"] })
    ]);
    if (message) setNotice(message);
  }

  async function act(fn: () => Promise<AnyRecord>, message: (result: AnyRecord) => string) {
    try {
      setError("");
      const result = await fn();
      if (result.prompt) setPrompt(result);
      setNotice(message(result));
      await refresh();
    } catch (err) {
      setError(String((err as Error).message || err));
    }
  }

  async function runAiAction(action: "translate" | "match") {
    setAiAction(action);
    try {
      if (action === "translate") {
        await act(() => api(`/api/jobs/${id}/translate`, { method: "POST", body: {} }), (r) => `Translation ${r.mode}.`);
      } else {
        await act(
          () => api(`/api/jobs/${id}/evaluate-local`, { method: "POST", body: {} }),
          (r) => r.evaluation_mode === "ai" ? `Qwen matching complete (${r.evaluation_model}).` : `Rule fallback used: ${r.evaluation_warning || "AI unavailable"}`
        );
      }
    } finally {
      setAiAction("");
    }
  }

  if (!job) return <><PageTitle title="Job Detail" /><div className="card">Loading...</div></>;
  const materials = materialsQuery.data || [];
  const aiStage = aiAction === "translate"
    ? aiElapsed < 5 ? "Reading the original job description" : aiElapsed < 12 ? "Translating with technical terms preserved" : "Formatting and saving the translated JD"
    : aiElapsed < 4 ? "Loading your profile, resume, and job description" : aiElapsed < 10 ? "Comparing requirements, skills, and experience" : "Preparing the match score, strengths, and gaps";

  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}>
        <button className="secondary" onClick={() => navigate("/jobs")}>← Back to Jobs</button>
      </div>
      <PageTitle title={job.title || "Job Detail"} subtitle={`${job.company || ""} ${job.location || ""}`} />
      <Notice notice={notice} error={error} />
      <div className="row" style={{ marginBottom: 12 }}>
        <strong>Translation:</strong>{pill(job.translation_status || "Pending", job.translation_status === "Completed" ? "success" : job.translation_status === "Failed" ? "danger" : "warn")}
        <strong>Analysis:</strong>{pill(job.analysis_status || "Pending", job.analysis_status === "Completed" ? "success" : job.analysis_status === "Failed" ? "danger" : "warn")}
      </div>
      {aiAction ? (
        <AiProgressOverlay
          title={aiAction === "translate" ? "Translating job description" : "Analyzing job match"}
          stage={aiStage}
          elapsed={aiElapsed}
          icon={aiAction === "translate" ? <Languages size={28} /> : <Gauge size={28} />}
          note={aiAction === "translate" ? "Qwen is translating the complete JD without summarizing it." : "Qwen is comparing this job with your default resume and profile."}
        />
      ) : null}
      <div className="row" style={{ marginBottom: 16 }}>
        <button disabled={Boolean(aiAction)} onClick={() => runAiAction("translate")}><Languages size={16} /> {aiAction === "translate" ? "Translating..." : "Translate JD"}</button>
        <button disabled={Boolean(aiAction)} onClick={() => runAiAction("match")}><Gauge size={16} /> {aiAction === "match" ? "Analyzing..." : "Analyze Match"}</button>
        <button onClick={() => act(() => api(`/api/jobs/${id}/generate-career-ops-prompt`, { method: "POST", body: {} }), (r) => `Prompt generated at ${r.promptPath}`)}><FileText size={16} /> Generate Prompt</button>
        <button onClick={() => act(() => api(`/api/jobs/${id}/run-career-ops-cli`, { method: "POST", body: {} }), (r) => r.mode === "cli" ? `CLI finished with exit code ${r.exitCode}.` : `CLI fallback: ${r.reason}`)}><Play size={16} /> Run CLI</button>
        <button onClick={() => act(() => api(`/api/jobs/${id}/sync-career-ops-result`, { method: "POST", body: {} }), (r) => `Synced reports ${r.reportsSynced || 0}, outputs ${r.outputsLinked || 0}.`)}><Activity size={16} /> Sync Result</button>
        <button onClick={() => act(() => api(`/api/jobs/${id}/generate-cover-career-ops`, { method: "POST", body: {} }), () => "Cover letter draft generated.")}>Generate Cover</button>
        <button onClick={() => act(() => api(`/api/jobs/${id}/generate-tailored-cv-career-ops`, { method: "POST", body: {} }), () => "Tailored CV notes generated.")}>Generate CV</button>
        <button className="secondary" onClick={() => act(() => api(`/api/jobs/${id}/status`, { method: "POST", body: { status: "ReadyToApply" } }), () => "Marked ready.")}>Ready</button>
        <button className="secondary" onClick={() => act(() => api(`/api/jobs/${id}/status`, { method: "POST", body: { status: "Applied" } }), () => "Marked applied.")}><CheckCircle2 size={16} /> Applied</button>
      </div>
      <div className="grid cols-3">
        <Metric value={job.match_score || 0} label="Match score" />
        <Metric value={job.match_grade || "-"} label="Career-Ops grade" />
        <Metric value={job.tag || "Unmarked"} label="Tag" />
      </div>
      <div className="grid cols-2" style={{ marginTop: 16 }}>
        <section className="card">
          <h2>Edit job</h2>
          <form className="stack" onSubmit={form.handleSubmit(async (values) => {
            await api(`/api/jobs/${id}`, { method: "PUT", body: values });
            await refresh("Job saved.");
          })}>
            <label>Source <input {...form.register("source")} /></label>
            <label>Source URL <input {...form.register("sourceUrl")} /></label>
            <label>Apply URL <input {...form.register("applyUrl")} /></label>
            <label>Title <input {...form.register("title")} /></label>
            <label>Company <input {...form.register("company")} /></label>
            <label>Location <input {...form.register("location")} /></label>
            <label>Original JD <textarea style={{ minHeight: 260 }} {...form.register("originalDescription")} /></label>
            <button>Save job</button>
          </form>
        </section>
        <section className="card">
          <h2>Analysis</h2>
          <p><strong>Status:</strong> {pill(job.status)}</p>
          <p><strong>Recommendation:</strong> {pill(job.recommendation || job.tag)}</p>
          <p>{job.match_summary || "No evaluation yet."}</p>
          <h3>Strengths</h3>
          <ul>{jsonBullets(job.strengths_json).length ? jsonBullets(job.strengths_json).map((x) => <li key={x}>{x}</li>) : <li className="muted">None yet.</li>}</ul>
          <h3>Gaps</h3>
          <ul>{jsonBullets(job.gaps_json).length ? jsonBullets(job.gaps_json).map((x) => <li key={x}>{x}</li>) : <li className="muted">None yet.</li>}</ul>
          <h3>Translated JD</h3>
          <div className="pre">{job.translated_description || "No translation yet."}</div>
        </section>
      </div>
      <section className="card" style={{ marginTop: 16 }}>
        <h2>Career-Ops Files</h2>
        <p><strong>Report:</strong> {job.career_ops_report_path || "No report linked yet."}</p>
        <p><strong>Output:</strong> {job.career_ops_output_path || "No output linked yet."}</p>
        {job.latest_career_ops_report ? (
          <>
            <h3>Saved report summary</h3>
            <p>{job.latest_career_ops_report.summary || "No summary extracted."}</p>
            <details><summary>Raw markdown</summary><div className="pre">{job.latest_career_ops_report.content_markdown}</div></details>
          </>
        ) : <p className="muted">Run Sync Career-Ops Result after Career-Ops creates files in reports/output.</p>}
      </section>
      {prompt ? <section className="card" style={{ marginTop: 16 }}><h2>Manual Prompt</h2><p className="muted">{prompt.promptPath}</p><div className="pre">{prompt.prompt}</div></section> : null}
      <section className="card" style={{ marginTop: 16 }}>
        <h2>Materials</h2>
        {materials.length ? materials.map((material) => (
          <div className="card" style={{ boxShadow: "none", marginBottom: 12 }} key={material.id}>
            <div className="row"><strong>{material.status}</strong><span className="muted">{material.updated_at}</span><button className="secondary" onClick={() => api(`/api/materials/${material.id}/approve`, { method: "POST", body: {} }).then(() => refresh("Material approved."))}>Approve</button></div>
            {material.ai_notes ? <p>{material.ai_notes}</p> : null}
            {material.resume_draft_markdown ? <><h3>Resume draft</h3><div className="pre">{material.resume_draft_markdown}</div></> : null}
            {material.cover_letter_draft_markdown ? <><h3>Cover letter draft</h3><div className="pre">{material.cover_letter_draft_markdown}</div></> : null}
          </div>
        )) : <p className="muted">No materials yet.</p>}
      </section>
    </>
  );
}

function Batch() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const { data = [] } = useQuery({ queryKey: ["batch"], queryFn: async () => (await api<AnyRecord[]>("/api/jobs")).filter((job) => job.tag === "MassApply" && job.status !== "Applied") });
  const selectedSet = new Set(selectedIds);
  const activeIds = data.map((job) => String(job.id));
  const selectedActiveIds = selectedIds.filter((id) => activeIds.includes(id));

  async function run(path: string, label: string) {
    try {
      setError("");
      const result = await api<AnyRecord>(path, { method: "POST", body: selectedActiveIds.length ? { jobIds: selectedActiveIds } : {} });
      setNotice(`${label}: ${result.count ?? result.results?.length ?? 0} jobs.`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["batch"] }),
        queryClient.invalidateQueries({ queryKey: ["jobs"] }),
        queryClient.invalidateQueries({ queryKey: ["dashboard"] })
      ]);
    } catch (err) {
      setError(String((err as Error).message || err));
    }
  }

  return (
    <>
      <PageTitle title="Batch Apply" subtitle="只处理 MassApply 且未申请职位，批量准备材料，但仍由你人工提交。" />
      <Notice notice={notice} error={error} />
      <section className="card">
        <div className="row">
          <button onClick={() => run("/api/jobs/batch-evaluate-career-ops", "Batch evaluated")}>Batch Evaluate</button>
          <button onClick={() => run("/api/jobs/batch-generate-cover-career-ops", "Cover letters generated")}>Batch Generate Cover Letters</button>
          <button className="secondary" onClick={() => setSelectedIds(activeIds)}>Select All</button>
          <button className="secondary" onClick={() => setSelectedIds([])}>Clear</button>
          <span className="muted">{selectedActiveIds.length ? `${selectedActiveIds.length} selected` : "All queued jobs"}</span>
        </div>
      </section>
      <section className="card" style={{ marginTop: 16 }}>
        <h2>MassApply queue</h2>
        <div className="table">
          <div className="thead">
            <span>Select</span>
            <span>Score</span>
            <span>Role</span>
            <span>Tag</span>
            <span>Status</span>
            <span>Action</span>
          </div>
          {data.map((job) => (
            <div className="tr" key={String(job.id)}>
              <span>
                <input
                  aria-label={`Select ${job.title} at ${job.company}`}
                  checked={selectedSet.has(String(job.id))}
                  type="checkbox"
                  onChange={(event) => {
                    const id = String(job.id);
                    setSelectedIds((current) => event.target.checked ? [...new Set([...current, id])] : current.filter((item) => item !== id));
                  }}
                />
              </span>
              <span><strong>{job.matchScore ?? 0}</strong><small>{job.matchGrade || "N/A"}</small></span>
              <span><strong>{job.title}</strong><small>{job.company} · {job.location}</small></span>
              <span>{job.tag}</span>
              <span>{job.status}</span>
              <span><button className="secondary" onClick={() => navigate(`/jobs/${job.id}`)}>View</button></span>
            </div>
          ))}
          {data.length === 0 ? <p className="muted">No MassApply jobs waiting for batch preparation.</p> : null}
        </div>
      </section>
    </>
  );
}
