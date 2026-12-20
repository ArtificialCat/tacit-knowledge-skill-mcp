import { runApplyTest } from "./apply.ts";
import { checkUnit } from "./check.ts";
import { compileUnit } from "./compile.ts";
import { detectCandidates } from "./detect.ts";
import { scriptedAnswer } from "./experts.ts";
import { buildQuestion } from "./interview.ts";
import { hasModelKey, refineQuestion } from "./llm.ts";
import { decideNextAction, selectCandidate } from "./plan.ts";
import { reconcileUnit } from "./reconcile.ts";
import { evaluateRecovery } from "./recovery.ts";
import { loadPolicy, loadQuotes } from "./scenario.ts";
import type { HarnessState, InterviewTurn, Mode } from "./types.ts";

export function createState(mode: Mode): HarnessState {
  return {
    mode,
    started: false,
    policy: null,
    quotes: [],
    candidates: [],
    units: [],
    conflicts: [],
    turns: [],
    rounds: [],
    currentTurnId: null,
    nextAction: "reread_evidence",
    applyResult: null,
    recovery: [],
    publishedUnitIds: [],
    modelAssisted: hasModelKey(),
  };
}

export function startHarness(mode: Mode): HarnessState {
  const state = createState(mode);
  state.started = true;
  state.policy = loadPolicy();
  state.quotes = loadQuotes();
  state.candidates = detectCandidates(state.quotes, state.policy);
  state.nextAction = decideNextAction(state);
  state.rounds.push({
    index: 1,
    candidateId: null,
    action: "reread_evidence",
    note: `후보 ${state.candidates.length}건을 탐지했다.`,
  });
  return state;
}

function currentTurn(state: HarnessState): InterviewTurn | undefined {
  return state.turns.find((turn) => turn.id === state.currentTurnId);
}

function upsertUnit(state: HarnessState, candidateId: string): void {
  const candidate = state.candidates.find((item) => item.id === candidateId);
  if (!candidate) return;
  const compiled = checkUnit(compileUnit(candidate, state.turns));
  const index = state.units.findIndex((unit) => unit.candidateId === candidateId);
  if (index >= 0) state.units[index] = compiled;
  else state.units.push(compiled);
}

async function openTurn(state: HarnessState, expert: string): Promise<void> {
  const candidate = selectCandidate(state);
  if (!candidate || !state.policy) return;
  candidate.status = "interviewing";
  const built = buildQuestion(candidate, state.quotes, expert);
  const refined = await refineQuestion(built.question);
  const turn: InterviewTurn = {
    id: `T-${state.turns.length + 1}`,
    candidateId: candidate.id,
    expert,
    question: refined ?? built.question,
    evidenceIds: built.evidenceIds,
    answer: null,
  };
  state.turns.push(turn);
  state.currentTurnId = turn.id;
}

function lastAnswer(state: HarnessState, expert: string): string | null {
  const answers = state.turns
    .filter((turn) => turn.candidateId === "B5" && turn.expert === expert && turn.answer)
    .map((turn) => turn.answer as string);
  return answers.at(-1) ?? null;
}

function recordConflict(state: HarnessState): void {
  const hanAnswer = lastAnswer(state, "한지영");
  const ohAnswer = lastAnswer(state, "오세훈");
  const han = hanAnswer ? { answer: hanAnswer } : null;
  const oh = ohAnswer ? { answer: ohAnswer } : null;
  if (!han?.answer || !oh?.answer) return;
  if (state.conflicts.some((conflict) => conflict.id === "C-B1")) return;
  state.conflicts.push({
    id: "C-B1",
    candidateId: "B5",
    topic: "법무 검토 전 할인 오픈 여부",
    positions: [
      { expert: "한지영", claim: han.answer },
      { expert: "오세훈", claim: oh.answer },
    ],
    evidenceIds: ["Q-2026-HB", "Q-2026-NR"],
    status: "open",
  });
  const candidate = state.candidates.find((item) => item.id === "B5");
  if (candidate) candidate.status = "conflict";
  const unit = state.units.find((item) => item.candidateId === "B5");
  if (unit) unit.status = "blocked";
}

function settleCandidate(state: HarnessState, candidateId: string): void {
  const candidate = state.candidates.find((item) => item.id === candidateId);
  const unit = state.units.find((item) => item.candidateId === candidateId);
  if (!candidate || !unit) return;

  if (unit.status === "needs_revision") {
    candidate.probeStep += 1;
    candidate.status = candidate.probeStep >= 4 ? "held" : "interviewing";
    if (candidate.status === "held") unit.status = "blocked";
    return;
  }

  if (candidateId === "B5") {
    const ohAnswered = state.turns.some(
      (turn) => turn.candidateId === "B5" && turn.expert === "오세훈" && turn.answer,
    );
    if (!ohAnswered) {
      candidate.status = "interviewing";
      candidate.probeStep = Math.max(candidate.probeStep, 1);
      return;
    }
    recordConflict(state);
    return;
  }

  const reconciled = reconcileUnit(unit, state.quotes);
  candidate.status = reconciled.passed ? "confirmed" : "held";
  if (!reconciled.passed) unit.status = "blocked";
}

export async function advance(
  state: HarnessState,
  answer?: string,
): Promise<HarnessState> {
  if (!state.started) return startHarness(state.mode);

  const pending = currentTurn(state);
  if (pending && !pending.answer) {
    if (state.mode === "live" && !answer) return state;
    const candidate = state.candidates.find((item) => item.id === pending.candidateId);
    pending.answer =
      answer ??
      (candidate
        ? scriptedAnswer(pending.expert, candidate, state.quotes)
        : "답변 없음");
    upsertUnit(state, pending.candidateId);
    settleCandidate(state, pending.candidateId);
    state.currentTurnId = null;
  }

  const next = selectCandidate(state);
  if (next) {
    const hanReady = state.units.some(
      (unit) =>
        unit.candidateId === "B5" &&
        ["ready_for_approval", "approved", "blocked"].includes(unit.status) &&
        unit.gaps.length === 0,
    );
    const expert =
      next.id === "B5" &&
      hanReady &&
      !state.turns.some(
        (turn) => turn.candidateId === "B5" && turn.expert === "오세훈" && turn.answer,
      )
        ? "오세훈"
        : next.assignee[0] ?? "한지영";
    await openTurn(state, expert);
    if (state.mode === "simulate") {
      return advance(state);
    }
  }

  state.applyResult = runApplyTest(state.quotes, state.units);
  state.recovery = evaluateRecovery(state);
  state.nextAction = decideNextAction(state);
  state.rounds.push({
    index: state.rounds.length + 1,
    candidateId: next?.id ?? null,
    action: state.nextAction,
    note: next ? `${next.id} 인터뷰를 진행했다.` : "열린 후보가 없다.",
  });
  return state;
}

export function approveReadyUnits(state: HarnessState): HarnessState {
  for (const unit of state.units) {
    if (unit.status === "ready_for_approval") {
      unit.status = "approved";
      state.publishedUnitIds.push(unit.id);
    }
  }
  state.nextAction = decideNextAction(state);
  return state;
}

export async function runSimulation(): Promise<HarnessState> {
  let state = startHarness("simulate");
  for (let i = 0; i < 30; i += 1) {
    state = await advance(state);
    if (state.nextAction === "await_approval" || state.nextAction === "stop") break;
    if (!state.currentTurnId && selectCandidate(state) === null) break;
  }
  return state;
}
