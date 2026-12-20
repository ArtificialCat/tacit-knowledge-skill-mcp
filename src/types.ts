export type Segment = "enterprise" | "finance" | "public" | "midmarket";

export type QuoteOutcome =
  | "approved_discount"
  | "approved_with_term_change"
  | "rejected"
  | "lost";

export type CandidateStatus =
  | "open"
  | "interviewing"
  | "drafted"
  | "confirmed"
  | "conflict"
  | "held";

export type UnitStatus =
  | "draft"
  | "needs_revision"
  | "ready_for_approval"
  | "approved"
  | "blocked";

export type NextAction =
  | "ask_same_expert"
  | "cross_check"
  | "reread_evidence"
  | "await_approval"
  | "stop";

export type Mode = "simulate" | "live";

export interface Policy {
  company: string;
  work: string;
  discountLimitWithoutVp: number;
  rules: string[];
}

export interface Quote {
  id: string;
  customerId: string;
  customerName: string;
  segment: Segment;
  strategic: boolean;
  year: number;
  requestedDiscountPct: number;
  competitorQuoteAttached: boolean;
  usageChangePct: number;
  decisionMakerChangedWithin6m: boolean;
  expansionPromised: boolean;
  expansionPromiseVerbalOnly: boolean;
  consecutiveExceptions: number;
  legalReviewStarted: boolean;
  daysToRenewal: number;
  discountOpened: boolean;
  outcome: QuoteOutcome;
  finalDiscountPct: number | null;
  termYears: number;
  prepaid: boolean;
  lossReason: string | null;
  approvalComment: string;
  memo: string;
  nextYearBasePriceRecovered: boolean | null;
}

export interface HiddenRule {
  id: string;
  statement: string;
  recoveredBy: string[];
}

export interface Candidate {
  id: string;
  type:
    | "outcome_split"
    | "repeat_pattern"
    | "reason_mismatch"
    | "precedent_effect"
    | "sequence_conflict";
  title: string;
  question: string;
  evidenceIds: string[];
  priority: "high" | "medium";
  assignee: string[];
  status: CandidateStatus;
  probeStep: number;
}

export interface KnowledgeUnit {
  id: string;
  candidateId: string;
  claim: string;
  appliesWhen: string[];
  doesNotApplyWhen: string[];
  signals: string[];
  action: string;
  noviceMistake: string;
  sources: string[];
  confidence: number;
  checkScore: number;
  gaps: string[];
  status: UnitStatus;
}

export interface Conflict {
  id: string;
  candidateId: string;
  topic: string;
  positions: Array<{ expert: string; claim: string }>;
  evidenceIds: string[];
  status: "open" | "resolved";
}

export interface InterviewTurn {
  id: string;
  candidateId: string;
  expert: string;
  question: string;
  evidenceIds: string[];
  answer: string | null;
}

export interface ApplyResult {
  baselineAccuracy: number;
  withKnowledgeAccuracy: number;
  baselineMistakes: string[];
  withKnowledgeMistakes: string[];
}

export interface RecoveryResult {
  ruleId: string;
  recovered: boolean;
  via: string[];
}

export interface RoundLog {
  index: number;
  candidateId: string | null;
  action: NextAction;
  note: string;
}

export interface HarnessState {
  mode: Mode;
  started: boolean;
  policy: Policy | null;
  quotes: Quote[];
  candidates: Candidate[];
  units: KnowledgeUnit[];
  conflicts: Conflict[];
  turns: InterviewTurn[];
  rounds: RoundLog[];
  currentTurnId: string | null;
  nextAction: NextAction;
  applyResult: ApplyResult | null;
  recovery: RecoveryResult[];
  publishedUnitIds: string[];
  modelAssisted: boolean;
}
