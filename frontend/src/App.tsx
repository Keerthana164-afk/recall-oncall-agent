import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, errorMessage } from "./api";
import {
  FeedbackForm,
  IncidentCard,
  InvestigationPanel,
  MemoryPanel,
  PageHeader,
  Sidebar,
  StatusPill,
  Timeline,
  formatDate,
  formatDateTime,
} from "./components";
import { LEARNING_INCIDENT_IDS } from "./types";
import type {
  Incident,
  IncidentDetails,
  InvestigationRecord,
  InvestigationResult,
  Page,
  RetentionResult,
  TimelineEvent,
  HistoryRecord,
} from "./types";

type CountResponse = { total: number };
type ItemResponse<T> = { items: T[]; total: number };
type DashboardData = {
  active: number;
  resolved: number;
  total: number;
  recent: Incident[];
  activity: Array<{ incidentId: string; event: TimelineEvent }>;
};
type FeedbackResponse = {
  incident_status: string;
  hindsight_status: string;
  hindsight_error: string | null;
  investigation: InvestigationResult | null;
};
type Toast = { tone: "success" | "warning" | "error"; message: string } | null;
const HISTORY_PAGE_SIZE = 20;

const emptyDashboard: DashboardData = {
  active: 0,
  resolved: 0,
  total: 0,
  recent: [],
  activity: [],
};

function App() {
  const [page, setPage] = useState<Page | "incident">("dashboard");
  const [dashboard, setDashboard] = useState<DashboardData>(emptyDashboard);
  const [dashboardLoading, setDashboardLoading] = useState(true);
  const [dashboardError, setDashboardError] = useState("");
  const [history, setHistory] = useState<HistoryRecord[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [memoryStatus, setMemoryStatus] = useState<"checking" | "available" | "unavailable">("checking");
  const [selectedIncident, setSelectedIncident] = useState<Incident | null>(null);
  const [details, setDetails] = useState<IncidentDetails | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [detailsError, setDetailsError] = useState("");
  const [investigationResult, setInvestigationResult] = useState<InvestigationResult | null>(null);
  const [investigationLoading, setInvestigationLoading] = useState(false);
  const [learningIncidents, setLearningIncidents] = useState<Incident[]>([]);
  const [learningResults, setLearningResults] = useState<Record<string, InvestigationResult>>({});
  const [learningErrors, setLearningErrors] = useState<Record<string, string>>({});
  const [learningLoading, setLearningLoading] = useState(false);
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [pending, setPending] = useState(false);
  const [toast, setToast] = useState<Toast>(null);
  const [createLoading, setCreateLoading] = useState(false);
  const pageRequest = useRef(0);

  const refreshDashboard = useCallback(async () => {
    setDashboardLoading(true);
    setDashboardError("");
    try {
      const [open, investigating, mitigated, resolved, closed, total, recent, recentHistory] =
        await Promise.all([
          api<CountResponse>("/incidents?status=open&limit=1"),
          api<CountResponse>("/incidents?status=investigating&limit=1"),
          api<CountResponse>("/incidents?status=mitigated&limit=1"),
          api<CountResponse>("/incidents?status=resolved&limit=1"),
          api<CountResponse>("/incidents?status=closed&limit=1"),
          api<ItemResponse<unknown>>("/history?limit=1"),
          api<ItemResponse<Incident>>("/incidents?limit=6"),
          api<ItemResponse<HistoryRecord>>("/history?limit=20"),
        ]);
      const activity = recentHistory.items
        .flatMap((record) =>
          record.timeline.map((event) => ({
            incidentId: record.incident.incident_id,
            event,
          })),
        )
        .sort((left, right) => Date.parse(right.event.created_at) - Date.parse(left.event.created_at))
        .slice(0, 8);
      setDashboard({
        active: open.total + investigating.total + mitigated.total,
        resolved: resolved.total + closed.total,
        total: recentHistory.total ?? total.total,
        recent: recent.items,
        activity,
      });
    } catch (error) {
      setDashboardError(errorMessage(error));
    } finally {
      setDashboardLoading(false);
    }
  }, []);

  const refreshMemoryStatus = useCallback(async () => {
    setMemoryStatus("checking");
    try {
      const result = await api<{ connected: boolean }>("/memory/status");
      setMemoryStatus(result.connected ? "available" : "unavailable");
    } catch {
      setMemoryStatus("unavailable");
    }
  }, []);

  useEffect(() => {
    void refreshDashboard();
    void refreshMemoryStatus();
  }, [refreshDashboard, refreshMemoryStatus]);

  const loadHistory = useCallback(async (offset = 0) => {
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const result = await api<ItemResponse<HistoryRecord>>(`/history?limit=${HISTORY_PAGE_SIZE}&offset=${offset}`);
      setHistory(result.items);
      setHistoryTotal(result.total);
      setHistoryOffset(offset);
    } catch (error) {
      setHistoryError(errorMessage(error));
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  async function loadIncident(incident: Incident) {
    const requestId = ++pageRequest.current;
    setPage("incident");
    setSelectedIncident(incident);
    setDetails(null);
    setTimeline([]);
    setDetailsLoading(true);
    setDetailsError("");
    setInvestigationResult(null);

    try {
      const [incidentDetails, events] = await Promise.all([
        api<IncidentDetails>(`/incidents/${encodeURIComponent(incident.incident_id)}`),
        api<TimelineEvent[]>(`/incidents/${encodeURIComponent(incident.incident_id)}/timeline`),
      ]);
      if (requestId !== pageRequest.current) return;
      setSelectedIncident(incidentDetails.incident);
      setDetails(incidentDetails);
      setTimeline(events);
    } catch (error) {
      if (requestId !== pageRequest.current) return;
      setDetailsError(errorMessage(error));
    } finally {
      if (requestId === pageRequest.current) {
        setDetailsLoading(false);
      }
    }
  }

  async function navigate(nextPage: Page) {
    setToast(null);
    setPage(nextPage);
    if (nextPage === "history") await loadHistory();
    if (nextPage === "dashboard") await refreshDashboard();
    if (nextPage === "learning") {
      setLearningIncidents([]);
      setLearningResults({});
      setLearningErrors({});
      setLearningLoading(false);
      try {
        const result = await api<ItemResponse<Incident>>("/incidents?limit=100");
        setLearningIncidents(result.items);
      } catch (error) {
        setToast({ tone: "error", message: errorMessage(error) });
      }
    }
  }

  async function createIncident(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setCreateLoading(true);
    setToast(null);
    const data = new FormData(event.currentTarget);
    const payload = {
      incident_id: String(data.get("incident_id") || "").trim(),
      service_name: String(data.get("service_name") || "").trim(),
      description: String(data.get("description") || "").trim(),
      error_code: String(data.get("error_code") || "").trim() || null,
      severity: String(data.get("severity") || "high"),
      logs: String(data.get("logs") || "").trim() || null,
      recent_deployment: data.get("recent_change") === "on",
      deployment_id: String(data.get("deployment_id") || "").trim() || null,
      deployment_context: String(data.get("deployment_context") || "").trim() || null,
    };

    try {
      const result = await api<{ incident: Incident; memory: RetentionResult }>("/incidents", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const confirmed = result.memory?.status === "retained" && result.memory.result?.success === true;
      setToast(confirmed
        ? { tone: "success", message: "Hindsight confirmed incident retention." }
        : { tone: "warning", message: result.memory?.error || "Incident saved. Hindsight did not confirm memory retention." });
      await refreshDashboard();
      await loadIncident(result.incident);
    } catch (error) {
      setToast({ tone: "error", message: errorMessage(error) });
    } finally {
      setPending(false);
      setCreateLoading(false);
    }
  }

  async function runInvestigation() {
    if (!selectedIncident) return;
    setInvestigationLoading(true);
    setToast(null);
    try {
      const result = await api<InvestigationResult>(
        `/incidents/${encodeURIComponent(selectedIncident.incident_id)}/investigate`,
        { method: "POST" },
      );
      setInvestigationResult(result);
      const [updated, events] = await Promise.all([
        api<IncidentDetails>(`/incidents/${encodeURIComponent(selectedIncident.incident_id)}`),
        api<TimelineEvent[]>(`/incidents/${encodeURIComponent(selectedIncident.incident_id)}/timeline`),
      ]);
      setDetails(updated);
      setSelectedIncident(updated.incident);
      setTimeline(events);
      await refreshDashboard();
    } catch (error) {
      setToast({ tone: "error", message: errorMessage(error) });
    } finally {
      setInvestigationLoading(false);
    }
  }

  async function submitFeedback(mode: "worked" | "failed", event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedIncident) return;
    setPending(true);
    setToast(null);
    const data = new FormData(event.currentTarget);
    const submissionId = crypto.randomUUID();
    const payload = mode === "worked"
      ? {
          submission_id: submissionId,
          investigation_id: details?.investigations[0]?.id ?? null,
          attempted_fix: String(data.get("attempted_fix") || ""),
          successful_resolution: String(data.get("resolution") || ""),
          confirmed_root_cause: String(data.get("root_cause") || ""),
          time_to_resolve_minutes: Number(data.get("time")),
          engineer_notes: String(data.get("notes") || ""),
          confirmed_by: String(data.get("engineer") || ""),
        }
      : {
          submission_id: submissionId,
          investigation_id: details?.investigations[0]?.id ?? null,
          attempted_fix: String(data.get("attempted_fix") || ""),
          reason_for_failure: String(data.get("reason") || ""),
          additional_observations: String(data.get("notes") || ""),
          performed_by: String(data.get("engineer") || ""),
        };
    try {
      const result = await api<FeedbackResponse>(
        `/incidents/${encodeURIComponent(selectedIncident.incident_id)}/${mode === "worked" ? "resolve" : "fail"}`,
        { method: "POST", body: JSON.stringify(payload) },
      );
      if (result.investigation) setInvestigationResult(result.investigation);
      if (result.hindsight_status === "retained" || result.hindsight_status === "already_retained") {
        setToast({ tone: "success", message: "Backend confirmed the feedback memory was retained." });
      } else {
        setToast({
          tone: "warning",
          message: result.hindsight_error || "Feedback was saved, but Hindsight did not confirm memory retention.",
        });
      }
      const [updated, events] = await Promise.all([
        api<IncidentDetails>(`/incidents/${encodeURIComponent(selectedIncident.incident_id)}`),
        api<TimelineEvent[]>(`/incidents/${encodeURIComponent(selectedIncident.incident_id)}/timeline`),
      ]);
      setDetails(updated);
      setSelectedIncident(updated.incident);
      setTimeline(events);
      await refreshDashboard();
    } catch (error) {
      setToast({ tone: "error", message: errorMessage(error) });
    } finally {
      setPending(false);
    }
  }

  async function runLearningInvestigation() {
    const targets = LEARNING_INCIDENT_IDS
      .map((incidentId) => learningIncidents.find((item) => item.incident_id === incidentId))
      .filter((incident): incident is Incident => incident !== undefined);
    if (targets.length !== LEARNING_INCIDENT_IDS.length) {
      setToast({
        tone: "warning",
        message: "Seed the synthetic incident dataset before running this comparison.",
      });
      return;
    }
    setLearningLoading(true);
    setToast(null);
    setLearningResults({});
    setLearningErrors({});
    const results = await Promise.allSettled(
      targets.map(async (incident) => {
        const result = await api<InvestigationResult>(
          `/incidents/${encodeURIComponent(incident.incident_id)}/investigate?memory_enabled=${memoryEnabled}`,
          { method: "POST" },
        );
        return { incidentId: incident.incident_id, result };
      }),
    );
    const successful: Record<string, InvestigationResult> = {};
    const failed: Record<string, string> = {};
    results.forEach((result, index) => {
      const incident = targets[index]!;
      if (result.status === "fulfilled") {
        successful[result.value.incidentId] = result.value.result;
      } else {
        failed[incident.incident_id] = errorMessage(result.reason);
      }
    });
    setLearningResults(successful);
    setLearningErrors(failed);
    setLearningLoading(false);
    if (Object.keys(failed).length > 0) {
      setToast({
        tone: "warning",
        message: `${Object.keys(successful).length} of ${targets.length} investigations completed. See per-incident errors below.`,
      });
    }
  }

  const currentRecord: InvestigationRecord | null = details?.investigations[0] ?? null;
  const activePage = page === "incident" ? "incident" : page;

  const historyIncidents = useMemo(() => history.map((record) => record.incident), [history]);

  return (
    <div className="app-shell">
      <Sidebar page={activePage} memoryStatus={memoryStatus} onNavigate={(target) => void navigate(target)} />
      <main className="main-shell">
        <header className="topbar">
          <div className="breadcrumb"><span>RECALL</span><i>/</i>{page === "incident" ? "Incident details" : pageTitle(page)}</div>
          <div className="topbar-right">
            <div className="topbar-connection"><span className={`status-dot ${memoryStatus}`} />{memoryStatus === "available" ? "Hindsight connected" : memoryStatus === "checking" ? "Checking Hindsight" : "Hindsight unavailable"}</div>
            <button className="button button-primary button-small" onClick={() => void navigate("new-incident")}>＋ New incident</button>
          </div>
        </header>

        {toast && (
          <div className={`toast toast-${toast.tone}`} role="status">
            <span>{toast.tone === "success" ? "✓" : toast.tone === "warning" ? "!" : "×"}</span>
            <p>{toast.message}</p><button aria-label="Dismiss notification" onClick={() => setToast(null)}>×</button>
          </div>
        )}

        <div className="page-content">
          {page === "dashboard" && (
            <Dashboard
              data={dashboard}
              memoryStatus={memoryStatus}
              loading={dashboardLoading}
              error={dashboardError}
              onRetry={() => void refreshDashboard()}
              onNavigate={(target) => void navigate(target)}
              onSelect={(incident) => void loadIncident(incident)}
            />
          )}

          {page === "new-incident" && (
            <NewIncidentPage pending={pending} loading={createLoading} onSubmit={createIncident} onCancel={() => void navigate("dashboard")} />
          )}

          {page === "history" && (
            <HistoryPage
              records={history}
              incidents={historyIncidents}
              total={historyTotal}
              offset={historyOffset}
              pageSize={HISTORY_PAGE_SIZE}
              loading={historyLoading}
              error={historyError}
              onRetry={() => void loadHistory(historyOffset)}
              onPage={(offset) => void loadHistory(offset)}
              onSelect={(incident) => void loadIncident(incident)}
            />
          )}

          {page === "incident" && (
            <IncidentDetailsPage
              incident={selectedIncident}
              record={currentRecord}
              result={investigationResult}
              timeline={timeline}
              loading={detailsLoading}
              investigationLoading={investigationLoading}
              timelineLoading={detailsLoading}
              pending={pending}
              error={detailsError}
              onRetry={() => selectedIncident && void loadIncident(selectedIncident)}
              onInvestigate={() => void runInvestigation()}
              onFeedback={(mode, event) => void submitFeedback(mode, event)}
              onHistory={() => void navigate("history")}
            />
          )}

          {page === "learning" && (
            <LearningComparisonPage
              incidents={learningIncidents}
              results={learningResults}
              errors={learningErrors}
              loading={learningLoading}
              memoryEnabled={memoryEnabled}
              onToggleMemory={() => {
                setMemoryEnabled((enabled) => !enabled);
                setLearningResults({});
                setLearningErrors({});
              }}
              onInvestigate={() => void runLearningInvestigation()}
            />
          )}
        </div>
      </main>
    </div>
  );
}

function pageTitle(page: Page | "incident"): string {
  const titles: Record<Page, string> = {
    dashboard: "Overview",
    "new-incident": "New incident",
    history: "Incident history",
    learning: "Learning comparison",
  };
  return page === "incident" ? "Incident details" : titles[page];
}

function Dashboard({
  data,
  memoryStatus,
  loading,
  error,
  onRetry,
  onNavigate,
  onSelect,
}: {
  data: DashboardData;
  memoryStatus: "checking" | "available" | "unavailable";
  loading: boolean;
  error: string;
  onRetry: () => void;
  onNavigate: (page: Page) => void;
  onSelect: (incident: Incident) => void;
}) {
  return (
    <>
      <PageHeader
        eyebrow="SRE OPERATIONS"
        title="Operations overview"
        description="A live view of incident response and operational learning."
        action={<button className="button button-primary" onClick={() => onNavigate("new-incident")}>＋ Record incident</button>}
      />
      {error && <ErrorState message={error} onRetry={onRetry} />}
      {loading ? <LoadingState label="Loading operational data…" /> : !error && (
        <>
          <section className="metric-grid" aria-label="Incident statistics">
            <MetricCard label="Active incidents" value={data.active} caption="Open · investigating · mitigated" tone="cyan" />
            <MetricCard label="Resolved incidents" value={data.resolved} caption="Resolved and closed" tone="green" />
            <MetricCard label="Historical incidents" value={data.total} caption="Recorded in the incident store" tone="violet" />
            <MetricCard label="Hindsight memory" value={null} caption={memoryStatus === "available" ? "Connected" : memoryStatus === "checking" ? "Checking connection" : "Unavailable"} tone="teal" status />
          </section>
          <div className="dashboard-grid">
            <section className="panel recent-panel">
              <div className="panel-heading">
                <div><div className="eyebrow">LIVE QUEUE</div><h2>Recent incidents</h2></div>
                <button className="text-button" onClick={() => onNavigate("history")}>View history →</button>
              </div>
              {data.recent.length ? <div className="recent-list">{data.recent.map((incident) => <IncidentCard key={incident.id} incident={incident} onClick={onSelect} />)}</div> : <EmptyState title="No incidents recorded" description="Create an incident to start an evidence-based investigation." action={<button className="button button-primary button-small" onClick={() => onNavigate("new-incident")}>New incident</button>} />}
            </section>
            <section className="panel activity-panel">
              <div className="panel-heading"><div><div className="eyebrow">AUDIT TRAIL</div><h2>Recent activity</h2></div><span className="panel-count">{data.activity.length}</span></div>
              {data.activity.length ? <ol className="activity-list">{data.activity.map(({ incidentId, event }) => (
                <li key={event.id}><span className={`timeline-marker actor-${event.actor_type}`} /><div><div className="activity-head"><strong>{event.event_type.replaceAll("_", " ")}</strong><time>{formatDateTime(event.created_at)}</time></div><p>{event.message}</p><button className="activity-incident" onClick={() => onNavigate("history")}>{incidentId}</button></div></li>
              ))}</ol> : <EmptyState title="No activity yet" description="Investigation and feedback actions will appear here once recorded." />}
            </section>
          </div>
        </>
      )}
    </>
  );
}

function MetricCard({
  label,
  value,
  caption,
  tone,
  status = false,
}: {
  label: string;
  value: number | null;
  caption: string;
  tone: string;
  status?: boolean;
}) {
  return (
    <article className={`metric-card metric-${tone}`}>
      <div className="metric-head"><span>{label}</span><i /></div>
      {status ? <strong className="metric-connection">Live status</strong> : <strong className="metric-value">{value?.toLocaleString()}</strong>}
      <small>{caption}</small>
    </article>
  );
}

function NewIncidentPage({
  pending,
  loading,
  onSubmit,
  onCancel,
}: {
  pending: boolean;
  loading: boolean;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onCancel: () => void;
}) {
  return (
    <>
      <PageHeader eyebrow="INCIDENT INTAKE" title="New incident" description="Capture the observed symptoms and operational context. No remediation runs automatically." />
      {loading && <LoadingState label="Saving incident and requesting memory retention confirmation…" />}
      <div className="form-page-grid">
        <section className="panel form-panel">
          <div className="panel-heading"><div><div className="eyebrow">INCIDENT RECORD</div><h2>Incident details</h2></div><span className="required-note">* Required</span></div>
          <form className="standard-form" onSubmit={onSubmit}>
            <div className="form-grid">
              <label>Incident ID <em>*</em><input name="incident_id" required maxLength={128} placeholder="e.g. INC-2048" /></label>
              <label>Service name <em>*</em><input name="service_name" required maxLength={200} placeholder="e.g. payments-api" /></label>
            </div>
            <label>Description <em>*</em><textarea name="description" rows={4} required placeholder="Describe the observed impact, symptoms, and when they began." /></label>
            <div className="form-grid">
              <label>Error code / signature<input name="error_code" maxLength={128} placeholder="e.g. POOL_TIMEOUT" /></label>
              <label>Severity <em>*</em><select name="severity" defaultValue="high"><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></label>
            </div>
            <label>Logs / technical evidence<textarea name="logs" rows={6} placeholder="Paste relevant log excerpts, metrics, or traces." /></label>
            <label className="checkbox-field"><input type="checkbox" name="recent_change" /><span><strong>Recent deployment or configuration change</strong><small>Check this when a recent change is relevant.</small></span></label>
            <div className="form-grid">
              <label>Deployment identifier<input name="deployment_id" maxLength={200} placeholder="e.g. checkout-2026.11.14.2" /></label>
              <label>Deployment / configuration context<input name="deployment_context" placeholder="What changed?" /></label>
            </div>
            <div className="form-actions"><button className="button button-quiet" type="button" onClick={onCancel}>Cancel</button><button className="button button-primary" disabled={pending}>{pending ? "Saving…" : "Create incident"}</button></div>
          </form>
        </section>
        <aside className="panel form-aside">
          <div className="eyebrow">WHAT HAPPENS NEXT</div>
          <h2>Evidence first</h2>
          <ol className="steps-list"><li><span>01</span><p>Incident details are saved to the RECALL database.</p></li><li><span>02</span><p>Hindsight retention is requested; the UI reports the backend confirmation.</p></li><li><span>03</span><p>Run an investigation to compare the incident with historical memories.</p></li></ol>
          <div className="baseline-note"><strong>TEMPORARY BASELINE</strong><p>The configured provider is evidence-based and does not infer a root cause or issue remediation commands.</p></div>
        </aside>
      </div>
    </>
  );
}

function HistoryPage({
  records,
  incidents,
  total,
  offset,
  pageSize,
  loading,
  error,
  onRetry,
  onPage,
  onSelect,
}: {
  records: HistoryRecord[];
  incidents: Incident[];
  total: number;
  offset: number;
  pageSize: number;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onPage: (offset: number) => void;
  onSelect: (incident: Incident) => void;
}) {
  const recordById = new Map(records.map((record) => [record.incident.id, record]));
  return (
    <>
      <PageHeader eyebrow="INCIDENT ARCHIVE" title="Incident history" description="Historical incidents and their recorded investigation and activity." />
      {error && <ErrorState message={error} onRetry={onRetry} />}
      {loading ? <LoadingState label="Loading incident history…" /> : !error && (
        <section className="panel history-panel">
          <div className="panel-heading"><div><div className="eyebrow">ALL RECORDED INCIDENTS</div><h2>History</h2></div><span className="panel-count">{total}</span></div>
          {incidents.length ? (
            <div className="history-table-wrap"><table className="history-table"><thead><tr><th>Incident</th><th>Service</th><th>Severity</th><th>Status</th><th>Investigations</th><th>Activity</th><th>Created</th><th /></tr></thead><tbody>
              {incidents.map((incident) => {
                const record = recordById.get(incident.id);
                return <tr key={incident.id} onClick={() => onSelect(incident)} tabIndex={0} onKeyDown={(event) => { if (event.key === "Enter") onSelect(incident); }}>
                  <td><strong className="incident-id">{incident.incident_id}</strong><span className="table-description">{incident.description}</span></td>
                  <td>{incident.service_name}</td><td><span className={`severity severity-${incident.severity}`}>{incident.severity}</span></td>
                  <td><StatusPill status={incident.status} /></td>
                  <td>{record?.investigations.length ?? 0}</td><td>{record?.timeline.length ?? 0}</td><td>{formatDate(incident.created_at)}</td><td><span className="row-arrow">↗</span></td>
                </tr>;
              })}
            </tbody></table></div>
          ) : <EmptyState title="No historical incidents" description="Incidents you record will appear in this history." />}
          {total > 0 && <div className="pagination-bar"><p>Showing {offset + 1}–{Math.min(offset + records.length, total)} of {total} incidents</p><div><button className="button button-quiet button-small" disabled={offset === 0 || loading} onClick={() => onPage(Math.max(0, offset - pageSize))}>Previous</button><button className="button button-quiet button-small" disabled={offset + records.length >= total || loading} onClick={() => onPage(offset + pageSize)}>Next</button></div></div>}
        </section>
      )}
    </>
  );
}

function IncidentDetailsPage({
  incident,
  record,
  result,
  timeline,
  loading,
  investigationLoading,
  timelineLoading,
  pending,
  error,
  onRetry,
  onInvestigate,
  onFeedback,
  onHistory,
}: {
  incident: Incident | null;
  record: InvestigationRecord | null;
  result: InvestigationResult | null;
  timeline: TimelineEvent[];
  loading: boolean;
  investigationLoading: boolean;
  timelineLoading: boolean;
  pending: boolean;
  error: string;
  onRetry: () => void;
  onInvestigate: () => void;
  onFeedback: (mode: "worked" | "failed", event: FormEvent<HTMLFormElement>) => void;
  onHistory: () => void;
}) {
  if (loading) return <LoadingState label="Loading incident details…" />;
  if (error) return <ErrorState message={error} onRetry={onRetry} />;
  if (!incident) return <EmptyState title="Select an incident" description="Choose an incident from the dashboard or history." />;

  const canSubmitFeedback = incident.status !== "resolved" && incident.status !== "closed";
  return (
    <>
      <PageHeader
        eyebrow={`INCIDENT / ${incident.incident_id}`}
        title={incident.service_name}
        description={incident.description}
        action={<div className="detail-header-actions"><StatusPill status={incident.status} /><button className="button button-primary" onClick={onInvestigate} disabled={investigationLoading}>{investigationLoading ? "Investigating…" : "Run investigation"}</button></div>}
      />
      <section className="incident-summary panel">
        <div className="summary-cell"><span>Severity</span><strong className={`severity-text severity-text-${incident.severity}`}>{incident.severity}</strong></div>
        <div className="summary-cell"><span>Error code</span><strong>{incident.error_code || "Not provided"}</strong></div>
        <div className="summary-cell"><span>Recent change</span><strong>{incident.recent_deployment ? "Reported" : "Not reported"}</strong></div>
        {incident.deployment_id && <div className="summary-cell"><span>Deployment ID</span><strong>{incident.deployment_id}</strong></div>}
        <div className="summary-cell"><span>Created</span><strong>{formatDateTime(incident.created_at)}</strong></div>
        {incident.actual_root_cause && <div className="summary-cell confirmed-cell"><span>Engineer-confirmed root cause</span><strong>{incident.actual_root_cause}</strong></div>}
      </section>
      <div className="detail-grid">
        <div className="detail-main-column">
          <InvestigationPanel result={result} record={record} loading={investigationLoading} onInvestigate={onInvestigate} />
          <MemoryPanel incident={incident} result={result} investigation={record} />
        </div>
        <div className="detail-side-column">
          <Timeline events={timeline} loading={timelineLoading} />
          {canSubmitFeedback && record ? (
            <section className="panel feedback-panel">
              <div className="panel-heading"><div><div className="eyebrow">ENGINEER INPUT</div><h2>Record an outcome</h2></div></div>
              <p className="panel-intro">Only your confirmed outcome can mark this incident resolved. Failed attempts remain open and trigger a fresh investigation.</p>
              <FeedbackForm pending={pending} onSubmit={onFeedback} />
            </section>
          ) : canSubmitFeedback ? (
            <section className="panel state-panel">
              <div className="state-icon">!</div><h2>Investigation required</h2>
              <p>Run an investigation before recording an outcome. Feedback is linked to an investigation record.</p>
              <button className="button button-primary" onClick={onInvestigate} disabled={investigationLoading}>{investigationLoading ? "Investigating…" : "Run investigation"}</button>
            </section>
          ) : (
            <section className="panel resolved-panel"><span className="resolved-check">✓</span><div><h2>Incident resolved</h2><p>Outcome is recorded. Open history for the complete audit trail.</p><button className="text-button" onClick={onHistory}>View history →</button></div></section>
          )}
        </div>
      </div>
    </>
  );
}

function LearningComparisonPage({
  incidents,
  results,
  errors,
  loading,
  memoryEnabled,
  onToggleMemory,
  onInvestigate,
}: {
  incidents: Incident[];
  results: Record<string, InvestigationResult>;
  errors: Record<string, string>;
  loading: boolean;
  memoryEnabled: boolean;
  onToggleMemory: () => void;
  onInvestigate: () => void;
}) {
  const targets = LEARNING_INCIDENT_IDS.map((incidentId, index) => ({
    incidentId,
    label: `Incident ${[1, 5, 20][index]}`,
    incident: incidents.find((item) => item.incident_id === incidentId) ?? null,
    result: results[incidentId] ?? null,
    error: errors[incidentId] ?? "",
  }));
  const allPresent = targets.every((target) => target.incident !== null);
  const resultCount = targets.filter((target) => target.result !== null).length;
  return (
    <>
      <PageHeader eyebrow="SYNTHETIC LEARNING DEMONSTRATION" title="Learning progression" description="Compare the seeded incident 1, incident 5, and incident 20 using actual SQLite records and Hindsight recall results." />
      <section className="panel comparison-toolbar">
        <div className="comparison-toggle">
          <div><strong>Hindsight memory {memoryEnabled ? "ON" : "OFF"}</strong><small>{memoryEnabled ? "Run actual Hindsight recall" : "Skip recall; send no historical memories"}</small></div>
          <button type="button" role="switch" aria-checked={memoryEnabled} className={`switch ${memoryEnabled ? "on" : ""}`} onClick={onToggleMemory}><span /></button>
        </div>
        <div className="comparison-run">
          {resultCount > 0 && <span>{resultCount} / {targets.length} investigations loaded</span>}
          <button className="button button-primary" disabled={!allPresent || loading} onClick={onInvestigate}>{loading ? "Investigating…" : `Run ${memoryEnabled ? "MEMORY ON" : "MEMORY OFF"} comparison`}</button>
        </div>
      </section>
      <div className="comparison-note"><span>i</span><p>Every value below comes from the incident and investigation APIs. MEMORY ON calls Hindsight recall. MEMORY OFF invokes the same configured provider with recall disabled and an empty historical-evidence list. Results are not estimated or hardcoded.</p></div>
      {!allPresent && (
        <div className="page-error"><strong>Synthetic seed data not found</strong><p>Run <code>python -m app.seed_incidents</code> from the backend directory, then reload this page. The demonstration does not generate substitute incidents.</p></div>
      )}
      {loading && <LoadingState label={`Running ${targets.length} investigations with Hindsight memory ${memoryEnabled ? "enabled" : "disabled"}…`} />}
      <div className="progression-grid">
        {targets.map(({ incidentId, label, incident, result, error }) => (
          <section className="progression-card panel" key={incidentId}>
            <div className="progression-heading">
              <div><div className="eyebrow">{label.toUpperCase()}</div><h2>{incident?.service_name || "Seed record unavailable"}</h2></div>
              {incident && <span className={`severity severity-${incident.severity}`}>{incident.severity}</span>}
            </div>
            {incident ? (
              <>
                <div className="progression-meta"><span>{incident.incident_id}</span><StatusPill status={incident.status} /></div>
                  {result && <div className="context-counts"><span>{result.accepted_memories.length} recalled memories</span><span>{result.successful_fixes.length} successful fixes</span><span>{result.failed_fixes.length} failed fixes</span><span>Hindsight {result.hindsight_status}</span></div>}
                {error ? <div className="inline-error">{error}</div> : null}
                {!result && !error && !loading && <div className="inline-empty">No comparison result yet. Run the comparison to fetch this incident's evidence.</div>}
                <MemoryPanel incident={incident} result={result} investigation={null} memoryEnabled={memoryEnabled} />
                <InvestigationPanel result={result} record={null} loading={false} onInvestigate={onInvestigate} />
              </>
            ) : <div className="inline-empty">This synthetic incident is not present in the backend database.</div>}
          </section>
        ))}
      </div>
    </>
  );
}

function LoadingState({ label }: { label: string }) {
  return <div className="page-state"><span className="spinner" /><p>{label}</p></div>;
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <div className="page-error"><strong>Unable to load data</strong><p>{message}</p><button className="button button-secondary button-small" onClick={onRetry}>Retry</button></div>;
}

function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return <div className="empty-state"><span className="empty-state-mark">R</span><h3>{title}</h3><p>{description}</p>{action}</div>;
}

export default App;
