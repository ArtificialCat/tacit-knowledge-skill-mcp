import type { Candidate, Quote } from "./types.ts";

export function buildQuestion(
  candidate: Candidate,
  quotes: Quote[],
  expert: string,
): { question: string; evidenceIds: string[] } {
  const evidence = quotes.filter((quote) => candidate.evidenceIds.includes(quote.id));
  const pair = pickContrastPair(evidence);
  const evidenceIds = pair.map((quote) => quote.id);

  if (candidate.probeStep === 0) {
    return {
      question: `${candidate.question} 관련 견적: ${pair
        .map((quote) => `${quote.id} ${quote.customerName} ${quote.requestedDiscountPct}% ${quote.outcome}`)
        .join(" / ")}`,
      evidenceIds: candidate.evidenceIds.slice(0, 4),
    };
  }

  if (candidate.id === "B5" && expert === "오세훈") {
    return {
      question:
        "한지영은 법무 검토 전에 할인을 열지 않는다고 했습니다. 한빛카드처럼 잔여 기간이 짧은 건에서는 어떻게 판단합니까?",
      evidenceIds: candidate.evidenceIds,
    };
  }

  if (candidate.probeStep === 1) {
    return {
      question: `결과가 다른 두 견적을 비교해 주십시오. ${pair
        .map(
          (quote) =>
            `${quote.customerName}: 할인 ${quote.requestedDiscountPct}%, 경쟁견적 ${quote.competitorQuoteAttached ? "있음" : "없음"}, 사용량 ${quote.usageChangePct}%, 결과 ${quote.outcome}, 메모 ${quote.memo}`,
        )
        .join(" | ")} 무엇이 달랐고, 다른 사람이 확인할 수 있는 신호는 무엇입니까?`,
      evidenceIds,
    };
  }

  return {
    question:
      "같은 행동을 하지 않는 조건과, 주니어가 이 상황에서 흔히 하는 실수를 말해 주십시오.",
    evidenceIds: candidate.evidenceIds.slice(0, 4),
  };
}

function pickContrastPair(evidence: Quote[]): Quote[] {
  for (let i = 0; i < evidence.length; i += 1) {
    for (let j = i + 1; j < evidence.length; j += 1) {
      if (evidence[i]?.outcome !== evidence[j]?.outcome) {
        return [evidence[i]!, evidence[j]!];
      }
    }
  }
  return evidence.slice(0, 2);
}
