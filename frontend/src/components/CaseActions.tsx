import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { CaseAction, CaseDetail, NextAction, QueueItem, TransitionBody } from "../api/types";
import { ACTION_LABEL, CASE_ACTION_LABEL, FALSE_POSITIVE_REASONS, RESOLUTION_CODES } from "../format";
import { ConfirmDialog } from "./ConfirmDialog";
import { READ_ONLY_HINT, useReadOnly } from "../readOnly";

const NEXT_STEPS = Object.keys(ACTION_LABEL) as NextAction[];
const NOTE_REQUIRED: CaseAction[] = ["false_positive", "escalate"];

interface Props {
  detail: CaseDetail;
  item: QueueItem | undefined; // current queue item for the case's DMA (recommendation, review flag)
}

/** Buttons for the actions the current role may take, each with its own small form (plan 6.5, 6.8). */
export function CaseActions({ detail, item }: Props) {
  const [action, setAction] = useState<CaseAction | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string; warnings?: string[] } | null>(null);
  const readOnly = useReadOnly();
  if (readOnly) {
    return (
      <div className="case-actions">
        <p className="error-text">{READ_ONLY_HINT}</p>
      </div>
    );
  }
  return (
    <div className="case-actions">
      {detail.allowed_actions.length === 0 && (
        <p className="muted small">No actions for your role on a case in status “{detail.status.replace("_", " ")}”.</p>
      )}
      <div className="action-buttons">
        {detail.allowed_actions.map((a) => (
          <button
            key={a}
            className={`btn ${action === a ? "btn-on" : ""} ${a === "escalate" || a === "false_positive" ? "btn-warn-outline" : ""}`}
            onClick={() => {
              setAction(action === a ? null : a);
              setResult(null);
            }}
          >
            {CASE_ACTION_LABEL[a]}
          </button>
        ))}
      </div>
      {action && (
        <ActionForm
          key={`${detail.case_id}-${action}`}
          action={action}
          detail={detail}
          item={item}
          onDone={(r) => {
            setResult(r);
            if (r.ok) setAction(null);
          }}
        />
      )}
      {result && (
        <div className={result.ok ? "notice-ok" : "error-text"} role="status">
          {result.text}
          {result.warnings?.map((w) => (
            <div key={w} className="warn-line">
              ⚠ {w}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ActionForm({ action, detail, item, onDone }: { action: CaseAction; detail: CaseDetail; item: QueueItem | undefined; onDone: (r: { ok: boolean; text: string; warnings?: string[] }) => void }) {
  const qc = useQueryClient();
  const crews = useQuery({ queryKey: ["crews"], queryFn: api.crews, enabled: action === "assign" });
  const recommended = item?.next_step.crew_recommendation ?? null;
  const [assignee, setAssignee] = useState<string>(recommended ?? detail.assignee ?? "");
  const [nextStep, setNextStep] = useState<NextAction>(item?.next_step.action ?? detail.next_step ?? "acoustic_survey");
  const [note, setNote] = useState("");
  const [override, setOverride] = useState("");
  const [code, setCode] = useState(action === "resolve" ? RESOLUTION_CODES[0] : FALSE_POSITIVE_REASONS[0]);
  const [confirming, setConfirming] = useState(false);

  const reviewRequired = !!item?.review_required;
  const offRecommendation = action === "assign" && !!assignee && assignee !== recommended;
  const needsOverride = action === "assign" && (reviewRequired || offRecommendation);
  const crew = crews.data?.crews.find((c) => c.crew_id === assignee);

  const send = useMutation({
    mutationFn: (body: TransitionBody) => api.transition(detail.case_id, body),
    onSuccess: (res) => {
      qc.invalidateQueries();
      onDone({ ok: true, text: `${CASE_ACTION_LABEL[action]}: case is now ${res.status.replace("_", " ")}.`, warnings: res.warnings });
    },
    onError: (e: Error) => onDone({ ok: false, text: e instanceof ApiError ? e.message : String(e) }),
  });

  const body = (): TransitionBody => {
    const b: TransitionBody = { action };
    if (note.trim()) b.note = note.trim();
    if (action === "assign") {
      b.assignee = assignee;
      b.next_step = nextStep;
      if (needsOverride) b.override_reason = override.trim();
    }
    if (action === "resolve") b.resolution_code = code;
    if (action === "false_positive") b.reason_code = code;
    return b;
  };
  const missing =
    (action === "assign" && (!assignee || (needsOverride && !override.trim()))) ||
    (NOTE_REQUIRED.includes(action) && !note.trim());

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (needsOverride) setConfirming(true);
    else send.mutate(body());
  };

  return (
    <form className="action-form" onSubmit={submit}>
      {action === "assign" && (
        <>
          <label>
            Crew
            <select value={assignee} onChange={(e) => setAssignee(e.target.value)} aria-label="Crew">
              <option value="">— choose a crew —</option>
              {crews.data?.crews.map((c) => (
                <option key={c.crew_id} value={c.crew_id}>
                  {c.crew_id} · {c.crew_type} · {c.status_now}
                  {c.cases_held.length ? ` · holds ${c.cases_held.length}/${c.max_jobs_per_shift ?? "?"}` : ""}
                  {c.crew_id === recommended ? " · recommended" : ""}
                </option>
              ))}
            </select>
          </label>
          {crew && crew.status_now !== "available" && <div className="warn-line">⚠ {crew.crew_id} is {crew.status_now} now.</div>}
          <label>
            Next step
            <select value={nextStep} onChange={(e) => setNextStep(e.target.value as NextAction)} aria-label="Next step">
              {NEXT_STEPS.map((s) => (
                <option key={s} value={s}>
                  {ACTION_LABEL[s]}
                  {s === item?.next_step.action ? " (recommended)" : ""}
                </option>
              ))}
            </select>
          </label>
          {needsOverride && (
            <label>
              <span>
                Override reason <span className="req">required</span>
              </span>
              <span className="muted small hint">
                {[reviewRequired && "the item is REVIEW REQUIRED", offRecommendation && `${assignee} is not the recommended crew (${recommended ?? "none recommended"})`]
                  .filter(Boolean)
                  .join("; ")}
              </span>
              <textarea value={override} onChange={(e) => setOverride(e.target.value)} rows={2} maxLength={500} aria-label="Override reason" />
            </label>
          )}
        </>
      )}
      {(action === "resolve" || action === "false_positive") && (
        <label>
          {action === "resolve" ? "Resolution code" : "Reason code"}
          <select value={code} onChange={(e) => setCode(e.target.value)} aria-label={action === "resolve" ? "Resolution code" : "Reason code"}>
            {(action === "resolve" ? RESOLUTION_CODES : FALSE_POSITIVE_REASONS).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        <span>
          Note {NOTE_REQUIRED.includes(action) ? <span className="req">required</span> : <span className="muted small opt">optional</span>}
        </span>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} aria-label="Note" />
      </label>
      <button className="btn btn-primary" type="submit" disabled={missing || send.isPending}>
        {send.isPending ? "Saving…" : `Confirm: ${CASE_ACTION_LABEL[action]}`}
      </button>
      {confirming && (
        <ConfirmDialog
          title="Confirm a manual assignment"
          confirmLabel={`Assign ${assignee} anyway`}
          busy={send.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            send.mutate(body());
          }}
        >
          <p>
            <strong>Low confidence — human review required. The system will not dispatch automatically.</strong>
          </p>
          <p>
            You are assigning <strong>{assignee}</strong> to {detail.dma_id} for “{ACTION_LABEL[nextStep]}”.
          </p>
          <p className="muted">Your override reason is recorded in the audit trail: “{override.trim()}”</p>
        </ConfirmDialog>
      )}
    </form>
  );
}
