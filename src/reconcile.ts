import type { KnowledgeUnit, Quote } from "./types.ts";

export function reconcileUnit(unit: KnowledgeUnit, quotes: Quote[]): {
  passed: boolean;
  note: string;
} {
  if (unit.candidateId === "B2") {
    const repeats = quotes.filter(
      (quote) =>
        quote.customerId === "daesung" &&
        quote.competitorQuoteAttached &&
        quote.outcome === "approved_with_term_change",
    );
    return {
      passed: repeats.length >= 2,
      note: `대성유통의 조건 변경 갱신 ${repeats.length}건과 대조했다.`,
    };
  }

  if (unit.candidateId === "B3") {
    const losses = quotes.filter(
      (quote) =>
        quote.outcome === "lost" &&
        (quote.segment === "finance" || quote.segment === "public") &&
        /검수|위약|보관/.test(quote.memo),
    );
    return {
      passed: losses.length >= 2,
      note: `금융·공공 조건 실주 ${losses.length}건과 대조했다.`,
    };
  }

  if (unit.candidateId === "B4") {
    const orion = quotes.filter((quote) => quote.customerId === "orion");
    return {
      passed: orion.some((quote) => quote.consecutiveExceptions >= 2),
      note: "오리온제약의 연속 예외 이력과 대조했다.",
    };
  }

  if (unit.candidateId === "B1") {
    const split = quotes.filter(
      (quote) => quote.id === "Q-2026-MR" || quote.id === "Q-2026-VD",
    );
    return {
      passed: split.length === 2 && split[0]?.outcome !== split[1]?.outcome,
      note: "같은 12% 요청의 결과 분기와 대조했다.",
    };
  }

  return { passed: true, note: "순서 충돌 후보는 재대조보다 교차 확인을 우선한다." };
}
