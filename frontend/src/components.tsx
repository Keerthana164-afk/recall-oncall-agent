import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import type {
  DisplayedMemory,
  EvidenceReference,
  EngineerFeedback,
  Incident,
  IncidentStatus,
  InvestigationRecord,
  InvestigationResult,
  Page,
  TimelineEvent,
} from "./types";

type SidebarProps = {
  page: Page | "incident";
  memoryStatus: "checking" | "available" | "unavailable";
  onNavigate: (page: Page) => void;
};

export function Sidebar({ page, memoryStatus, onNavigate }: SidebarProps) {
  const links: Array<{ id: Page; label: string; short: string }> = [
    { id: "dashboard", label: "Overview", short: "OV" },
    { id: "new-incident", label: "New incident", short: "＋" },
    { id: "history", label: "Incident history", short: "HI" },
    { id: "learning", label: "Learning comparison", short: "LC" },
  ];

  return (
    <aside className="sidebar">
      <button className="brand" onClick={() => onNavigate("dashboard")} aria-label="RECALL overview">
        <span className="brand-mark">R</span>
        <span className="brand-copy"><strong>RECALL</strong><small>Incident intelligence</small></span>
      </button>
      <div className="sidebar-label">WORKSPACE</div>
      <nav className="side-nav" aria-label="Main navigation">
        {links.map((link) => (
          <button
            key={link.id}
            className={`nav-link ${page === link.id ? "active" : ""}`}
            onClick={() => onNavigate(link.id)}
          >
            <span className="nav-glyph">{link.short}</span>
            <span>{link.label}</span>
          </button>
        ))}
      </nav>
      <div className="sidebar-spacer" />
      <div className="connection-card">
        <div className="connection-title"><span className={`status-dot ${memoryStatus}`} />Hindsight</div>
        <p>
          {memoryStatus === "checking" && "Checking memory connection"}
          {memoryStatus === "available" && "Connected to memory"}
          {memoryStatus === "unavailable" && "Memory service unavailable"}
        </p>
      </div>
      <div className="sidebar-footer">SRE OPERATIONS · RECALL</div>
    </aside>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="page-header">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {action && <div className="page-header-action">{action}</div>}
    </div>
  );
}

export function IncidentCard({
  incident,
  active,
  onClick,
}: {
  incident: Incident;
  active?: boolean;
  onClick: (incident: Incident) => void;
}) {
  return (
    <button
      className={`incident-card ${active ? "active" : ""}`}
      onClick={() => onClick(incident)}
    >
      <div className="incident-card-top">
        <span className="incident-id">{incident.incident_id}</span>
        <span className={`severity severity-${incident.severity}`}>{incident.severity}</span>
      </div>
      <strong className="incident-service">{incident.service_name}</strong>
      <span className="incident-description">{incident.description}</span>
      <div className="incident-card-bottom">
        <span className={`status-pill status-${incident.status}`}>{incident.status}</span>
        <time dateTime={incident.created_at}>{formatDate(incident.created_at)}</time>
      </div>
    </button>
  );
}

export function EvidenceCard({
  title,
  detail,
  source,
  tone = "neutral",
}: {
  title: string;
  detail?: string | null;
  source?: string | null;
  tone?: "neutral" | "teal" | "amber" | "violet";
}) {
  return (
    <article className={`evidence-card tone-${tone}`}>
      <div className="evidence-card-title">{title}</div>
      {detail && <p>{detail}</p>}
      {source && <small>{source}</small>}
    </article>
  );
}

export function MemoryPanel({
  incident,
  result,
  investigation,
  memoryEnabled = true,
}: {
  incident: Incident;
  result: InvestigationResult | null;
  investigation: InvestigationRecord | null;
  memoryEnabled?: boolean;
}) {
  const accepted: DisplayedMemory[] = result?.accepted_memories ?? [];
  const refs: EvidenceReference[] = investigation?.evidence_references ?? [];
  const feedback: EngineerFeedback[] = investigation?.feedback ?? [];
  const currentCause = incident.actual_root_cause;
  const hypotheses = investigation?.ai_hypotheses ?? [];
  const memoryIsAvailable = result?.hindsight_status !== "unavailable";
  const memoryDisabled = result?.hindsight_status === "disabled";

  return (
    <section className="panel memory-panel">
      <div className="panel-heading">
        <div><div className="eyebrow">EVIDENCE SOURCES</div><h2>Memory &amp; evidence</h2></div>
        <span className="panel-count">{accepted.length || refs.length}</span>
      </div>
      <div className="memory-groups">
        <div className="memory-group">
          <div className="group-heading"><span className="source-key current-key" />Current incident evidence</div>
          <EvidenceCard title={`${incident.service_name} · ${incident.severity}`} detail={incident.description} source={incident.error_code ? `Error code: ${incident.error_code}` : "No error code supplied"} tone="teal" />
          {incident.logs && <EvidenceCard title="Incident logs" detail={incident.logs} tone="teal" />}
          {incident.recent_deployment && <EvidenceCard title="Recent change reported" detail="A deployment or configuration change was reported for this incident." tone="teal" />}
          {incident.deployment_id && <EvidenceCard title="Deployment identifier" detail={incident.deployment_id} tone="teal" />}
          {incident.deployment_context && <EvidenceCard title="Deployment / configuration context" detail={incident.deployment_context} tone="teal" />}
        </div>

        <div className="memory-group">
          <div className="group-heading"><span className="source-key memory-key" />Hindsight historical memories</div>
          {memoryDisabled ? (
            <div className="inline-empty">Hindsight recall was disabled for this investigation. No historical memories were supplied to the provider.</div>
          ) : !memoryEnabled ? (
            <div className="inline-empty">MEMORY OFF is selected. Run the comparison to verify an investigation with Hindsight recall disabled.</div>
          ) : !memoryIsAvailable ? (
            <div className="inline-error">{result?.hindsight_error || "Hindsight could not be reached for this investigation."}</div>
          ) : accepted.length > 0 ? (
            accepted.map((memory) => (
              <EvidenceCard
                key={memory.memory_id}
                title={`Historical memory · ${memory.memory_id}`}
                detail={memory.text}
                source={memory.source_reference}
                tone="amber"
              />
            ))
          ) : refs.length > 0 ? (
            refs.map((reference) => (
              <EvidenceCard
                key={reference.id}
                title={reference.title}
                detail={reference.excerpt}
                source={reference.relevance_reason || reference.reference_uri}
                tone="amber"
              />
            ))
          ) : !result ? (
            <div className="inline-empty">No comparison result yet. Run an investigation to retrieve actual Hindsight memories.</div>
          ) : (
            <div className="inline-empty">No recalled memories are available for this investigation.</div>
          )}
        </div>

        <div className="memory-group">
          <div className="group-heading"><span className="source-key confirmed-key" />Engineer-confirmed facts</div>
          {currentCause && <EvidenceCard title="Confirmed root cause" detail={currentCause} tone="teal" />}
          {feedback.filter((item) => item.confirmed_root_cause || item.comments).map((item) => (
            <EvidenceCard
              key={item.id}
              title={`${item.feedback_type.replaceAll("_", " ")} · ${item.confirmed_by}`}
              detail={[item.confirmed_root_cause, item.comments].filter(Boolean).join(" — ")}
              source={formatDate(item.created_at)}
              tone="teal"
            />
          ))}
          {!currentCause && feedback.length === 0 && <div className="inline-empty">No engineer-confirmed outcome recorded yet.</div>}
        </div>

        <div className="memory-group">
          <div className="group-heading"><span className="source-key hypothesis-key" />AI-generated hypotheses</div>
          {hypotheses.length > 0 ? hypotheses.map((hypothesis, index) => (
            <EvidenceCard key={`${hypothesis}-${index}`} title="AI hypothesis" detail={hypothesis} tone="violet" />
          )) : <div className="inline-empty">No AI-generated hypotheses. The temporary baseline does not infer a root cause.</div>}
        </div>
      </div>
    </section>
  );
}

export function InvestigationPanel({
  result,
  record,
  loading,
  onInvestigate,
}: {
  result: InvestigationResult | null;
  record: InvestigationRecord | null;
  loading: boolean;
  onInvestigate: () => void;
}) {
  if (loading) {
    return <section className="panel state-panel"><span className="spinner" /><h2>Investigating evidence</h2><p>Retrieving and evaluating incident history…</p></section>;
  }
  if (!result && !record) {
    return (
      <section className="panel state-panel">
        <div className="state-icon">↗</div><h2>No investigation yet</h2>
        <p>Run an investigation to compare the incident with available operational evidence.</p>
        <button className="button button-primary" onClick={onInvestigate}>Run investigation</button>
      </section>
    );
  }

  const baseline = !result || result.provider === "fallback";
  const successfulFixes = result?.successful_fixes ?? (record?.fix_attempts.filter((fix) => fix.status === "succeeded").map((fix) => ({ source_id: fix.id, description: fix.proposed_fix, outcome: fix.outcome })) ?? []);
  const failedFixes = result?.failed_fixes ?? (record?.fix_attempts.filter((fix) => fix.status === "failed").map((fix) => ({ source_id: fix.id, description: fix.proposed_fix, outcome: fix.outcome })) ?? []);
  const missing = result?.missing_information ?? [];
  const confidence = result?.provider !== "fallback" && typeof result?.confidence === "number" && Number.isFinite(result.confidence)
    ? result.confidence
    : null;

  return (
    <section className="panel investigation-panel">
      <div className="investigation-top">
        <div>
          {baseline
            ? <span className="baseline-badge"><span />TEMPORARY BASELINE · NOT AN LLM</span>
            : <span className="provider-badge">{result?.provider_label || "Investigation provider"}</span>}
          <h2>Investigation</h2>
        </div>
        {result && <span className={`hindsight-badge ${result.hindsight_status === "available" ? "connected" : result.hindsight_status === "disabled" ? "disabled" : "disconnected"}`}>Hindsight {result.hindsight_status}</span>}
      </div>
      {result?.hindsight_error && <div className="inline-error">{result.hindsight_error}</div>}
      {result ? (
        <>
          <div className="root-cause-row">
            <div><span className="micro-label">ROOT CAUSE</span><strong className={result.root_cause === "UNKNOWN" ? "unknown-cause" : ""}>{result.root_cause}</strong></div>
            {confidence !== null && <div><span className="micro-label">CONFIDENCE</span><strong>{Math.round(confidence * 100)}%</strong></div>}
          </div>
          <p className="investigation-summary">{result.summary}</p>
          {(result.matching_services.length > 0 || result.matching_error_signatures.length > 0) && (
            <div className="match-row">
              {result.matching_services.map((service) => <span className="match-chip" key={service}>Service · {service}</span>)}
              {result.matching_error_signatures.map((signature) => <span className="match-chip" key={signature}>Signature · {signature}</span>)}
            </div>
          )}
        </>
      ) : (
        <div className="inline-empty">{record?.ai_summary || "Investigation summary is not available from the persisted API response."}</div>
      )}
      <div className="fix-columns">
        <div>
          <div className="subsection-title"><span className="fix-dot success-dot" />Successful fixes</div>
          {successfulFixes.length ? successfulFixes.map((fix) => <EvidenceCard key={fix.source_id} title={fix.description} detail={fix.outcome} tone="teal" />) : <p className="subtle-text">No successful fixes in the available evidence.</p>}
        </div>
        <div>
          <div className="subsection-title"><span className="fix-dot failed-dot" />Failed fixes</div>
          {failedFixes.length ? failedFixes.map((fix) => <EvidenceCard key={fix.source_id} title={fix.description} detail={fix.outcome} tone="amber" />) : <p className="subtle-text">No failed fixes in the available evidence.</p>}
        </div>
      </div>
      {missing.length > 0 && (
        <div className="missing-box"><div className="subsection-title">Missing information</div><ul>{missing.map((item) => <li key={item}>{item}</li>)}</ul></div>
      )}
      {result && <button className="button button-quiet rerun-button" onClick={onInvestigate}>Run again</button>}
    </section>
  );
}

export function Timeline({
  events,
  loading,
}: {
  events: TimelineEvent[];
  loading: boolean;
}) {
  return (
    <section className="panel timeline-panel">
      <div className="panel-heading"><div><div className="eyebrow">AUDIT TRAIL</div><h2>Timeline</h2></div><span className="panel-count">{events.length}</span></div>
      {loading ? <div className="inline-empty">Loading timeline…</div> : events.length ? (
        <ol className="timeline">
          {events.map((event) => (
            <li className="timeline-event" key={event.id}>
              <span className={`timeline-marker actor-${event.actor_type}`} />
              <div><div className="timeline-event-heading"><strong>{event.event_type.replaceAll("_", " ")}</strong><time dateTime={event.created_at}>{formatDateTime(event.created_at)}</time></div><p>{event.message}</p><small>{event.actor_type} · {event.actor}</small></div>
            </li>
          ))}
        </ol>
      ) : <div className="inline-empty">No activity has been recorded for this incident.</div>}
    </section>
  );
}

export function FeedbackForm({
  pending,
  onSubmit,
}: {
  pending: boolean;
  onSubmit: (mode: "worked" | "failed", event: FormEvent<HTMLFormElement>) => void;
}) {
  const [mode, setMode] = useState<"worked" | "failed">("worked");
  return (
    <div>
      <div className="feedback-tabs" role="tablist" aria-label="Fix outcome">
        <button type="button" className={mode === "worked" ? "active" : ""} onClick={() => setMode("worked")}>FIX WORKED</button>
        <button type="button" className={mode === "failed" ? "active" : ""} onClick={() => setMode("failed")}>FIX FAILED</button>
      </div>
      <form className="feedback-form" onSubmit={(event) => onSubmit(mode, event)}>
        <label>Engineer name<input name="engineer" required maxLength={200} /></label>
        <label>Attempted fix<input name="attempted_fix" required /></label>
        {mode === "worked" ? (
          <>
            <label>Confirmed root cause<input name="root_cause" required /></label>
            <label>Successful resolution<textarea name="resolution" required /></label>
            <div className="form-grid">
              <label>Time to resolve (minutes)<input name="time" type="number" min="0" required /></label>
              <label>Engineer notes<input name="notes" /></label>
            </div>
          </>
        ) : (
          <>
            <label>Reason it failed<textarea name="reason" required /></label>
            <label>Additional observations<textarea name="notes" /></label>
          </>
        )}
        <button className={`button ${mode === "worked" ? "button-primary" : "button-danger"}`} type="submit" disabled={pending}>
          {pending ? "Submitting…" : mode === "worked" ? "Submit FIX WORKED" : "Submit FIX FAILED"}
        </button>
        <p className="form-note">Feedback is stored locally first. Hindsight retention is shown only after backend confirmation.</p>
      </form>
    </div>
  );
}

export function StatusPill({ status }: { status: IncidentStatus }) {
  return <span className={`status-pill status-${status}`}>{status}</span>;
}

export function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown date" : date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function formatDateTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown time" : date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}
