import type { Candidate, HarnessState, NextAction } from "./types.ts";

export function selectCandidate(state: HarnessState): Candidate | null {
  const rank = (candidate: Candidate) => {
    if (candidate.status === "interviewing") return 0;
    if (candidate.status === "drafted") return 1;
    if (candidate.status === "open" && candidate.priority === "high") return 2;
    if (candidate.status === "open" && candidate.priority === "medium") return 3;
    return 9;
  };

  return (
    [...state.candidates]
      .filter((candidate) => rank(candidate) < 9)
      .sort((a, b) => rank(a) - rank(b) || a.id.localeCompare(b.id))[0] ?? null
  );
}

export function decideNextAction(state: HarnessState): NextAction {
  const openConflict = state.conflicts.some((conflict) => conflict.status === "open");
  const pendingApproval = state.units.some(
    (unit) => unit.status === "ready_for_approval",
  );
  const unfinished = state.candidates.some((candidate) =>
    ["open", "interviewing", "drafted"].includes(candidate.status),
  );
  const needsRevision = state.units.some((unit) => unit.status === "needs_revision");

  if (needsRevision) return "ask_same_expert";
  if (unfinished) {
    const current = selectCandidate(state);
    if (current?.id === "B5" && current.probeStep >= 1) return "cross_check";
    return "ask_same_expert";
  }
  if (pendingApproval || openConflict) return "await_approval";
  if (state.candidates.length === 0) return "reread_evidence";
  return "stop";
}
