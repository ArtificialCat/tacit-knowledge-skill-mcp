import type { ApplyResult, KnowledgeUnit, Quote } from "./types.ts";

type Decision = "approve_discount" | "change_terms" | "check_conditions" | "hold_standard" | "reject";

function expected(quote: Quote): Decision {
  if (
    quote.competitorQuoteAttached &&
    quote.customerId === "daesung"
  ) {
    return "change_terms";
  }
  if (
    (quote.segment === "finance" || quote.segment === "public") &&
    quote.outcome === "lost"
  ) {
    return "check_conditions";
  }
  if (quote.consecutiveExceptions >= 2) return "hold_standard";
  if (quote.expansionPromiseVerbalOnly && quote.decisionMakerChangedWithin6m) {
    return "reject";
  }
  if (quote.usageChangePct <= -20 && quote.competitorQuoteAttached) {
    return "approve_discount";
  }
  return quote.requestedDiscountPct <= 15 ? "approve_discount" : "reject";
}

function juniorBaseline(quote: Quote): Decision {
  if (quote.competitorQuoteAttached || quote.strategic) return "approve_discount";
  if (quote.requestedDiscountPct <= 15) return "approve_discount";
  return "reject";
}

function juniorWithKnowledge(quote: Quote, units: KnowledgeUnit[]): Decision {
  const ready = units.filter((unit) =>
    ["ready_for_approval", "approved"].includes(unit.status),
  );
  const has = (id: string) => ready.some((unit) => unit.candidateId === id);

  if (has("B2") && quote.competitorQuoteAttached && quote.customerId === "daesung") {
    return "change_terms";
  }
  if (
    has("B3") &&
    (quote.segment === "finance" || quote.segment === "public") &&
    /검수|위약|보관/.test(quote.memo)
  ) {
    return "check_conditions";
  }
  if (has("B4") && quote.consecutiveExceptions >= 2) return "hold_standard";
  if (
    has("B1") &&
    quote.expansionPromiseVerbalOnly &&
    quote.decisionMakerChangedWithin6m
  ) {
    return "reject";
  }
  return juniorBaseline(quote);
}

export function runApplyTest(quotes: Quote[], units: KnowledgeUnit[]): ApplyResult {
  const sample = quotes.filter((quote) =>
    ["Q-2026-DS", "Q-2026-MR", "Q-2026-SL", "Q-2026-HG", "Q-2026-OR", "Q-2026-VD"].includes(
      quote.id,
    ),
  );

  const baselineMistakes: string[] = [];
  const withKnowledgeMistakes: string[] = [];
  let baselineHits = 0;
  let knowledgeHits = 0;

  for (const quote of sample) {
    const want = expected(quote);
    const base = juniorBaseline(quote);
    const know = juniorWithKnowledge(quote, units);
    if (base === want) baselineHits += 1;
    else baselineMistakes.push(`${quote.id}: ${base} != ${want}`);
    if (know === want) knowledgeHits += 1;
    else withKnowledgeMistakes.push(`${quote.id}: ${know} != ${want}`);
  }

  return {
    baselineAccuracy: baselineHits / sample.length,
    withKnowledgeAccuracy: knowledgeHits / sample.length,
    baselineMistakes,
    withKnowledgeMistakes,
  };
}
