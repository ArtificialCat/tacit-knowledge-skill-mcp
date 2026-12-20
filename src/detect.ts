import type { Candidate, Policy, Quote } from "./types.ts";

function ids(quotes: Quote[]): string[] {
  return quotes.map((quote) => quote.id);
}

export function detectCandidates(quotes: Quote[], policy: Policy): Candidate[] {
  const candidates: Candidate[] = [];

  const midBand = quotes.filter(
    (quote) =>
      quote.requestedDiscountPct >= 10 &&
      quote.requestedDiscountPct <= policy.discountLimitWithoutVp,
  );
  const outcomes = new Set(midBand.map((quote) => quote.outcome));
  if (midBand.length >= 2 && outcomes.size >= 2) {
    candidates.push({
      id: "B1",
      type: "outcome_split",
      title: "같은 할인율 구간의 결과 분기",
      question:
        "요청 할인율 10–15% 견적의 결과가 승인, 조건 변경, 반려로 갈립니다. 할인율 외에 무엇을 보았습니까?",
      evidenceIds: ids(midBand),
      priority: "high",
      assignee: ["한지영"],
      status: "open",
      probeStep: 0,
    });
  }

  const byCustomer = new Map<string, Quote[]>();
  for (const quote of quotes) {
    const list = byCustomer.get(quote.customerId) ?? [];
    list.push(quote);
    byCustomer.set(quote.customerId, list);
  }
  const repeatQuotes: Quote[] = [];
  for (const list of byCustomer.values()) {
    const competitive = list.filter(
      (quote) =>
        quote.competitorQuoteAttached &&
        quote.requestedDiscountPct >= 10 &&
        quote.outcome !== "lost",
    );
    const years = new Set(competitive.map((quote) => quote.year));
    if (years.size >= 2) repeatQuotes.push(...competitive);
  }
  if (repeatQuotes.length > 0) {
    candidates.push({
      id: "B2",
      type: "repeat_pattern",
      title: "반복되는 경쟁 견적 요청",
      question:
        "같은 고객이 여러 해에 걸쳐 경쟁 견적과 비슷한 할인을 요청하고 갱신했습니다. 이 요청을 이탈 신호와 어떻게 구분합니까?",
      evidenceIds: ids(repeatQuotes),
      priority: "high",
      assignee: ["한지영"],
      status: "open",
      probeStep: 0,
    });
  }

  const mismatchedLosses = quotes.filter((quote) => {
    const priceLoss = quote.outcome === "lost" && (quote.lossReason ?? "").includes("가격");
    const conditionMemo = /검수|위약|보관|법무/.test(quote.memo);
    return priceLoss && conditionMemo;
  });
  if (mismatchedLosses.length > 0) {
    candidates.push({
      id: "B3",
      type: "reason_mismatch",
      title: "실주 사유와 메모의 불일치",
      question:
        "CRM 실주 사유는 가격인데, 직전 메모에는 검수나 계약 조건이 남아 있습니다. 실제 패인은 무엇이었습니까?",
      evidenceIds: ids(mismatchedLosses),
      priority: "high",
      assignee: ["한지영"],
      status: "open",
      probeStep: 0,
    });
  }

  const unrecovered = quotes.filter(
    (quote) =>
      quote.nextYearBasePriceRecovered === false &&
      (quote.finalDiscountPct ?? 0) >= 10,
  );
  if (unrecovered.length > 0) {
    candidates.push({
      id: "B4",
      type: "precedent_effect",
      title: "예외 승인 후 기준가 미회복",
      question:
        "할인 예외 이후 다음 해 기준가가 회복되지 않은 고객이 있습니다. 이번 예외를 다시 열지 판단하는 기준은 무엇입니까?",
      evidenceIds: ids(
        unrecovered.filter((quote) => quote.customerId === "orion").length > 0
          ? unrecovered.filter((quote) => quote.customerId === "orion")
          : unrecovered,
      ),
      priority: "medium",
      assignee: ["한지영"],
      status: "open",
      probeStep: 0,
    });
  }

  const openedBeforeLegal = quotes.filter(
    (quote) => !quote.legalReviewStarted && quote.discountOpened,
  );
  const legalFirst = quotes.filter(
    (quote) => quote.legalReviewStarted && !quote.discountOpened,
  );
  if (openedBeforeLegal.length > 0 && legalFirst.length > 0) {
    candidates.push({
      id: "B5",
      type: "sequence_conflict",
      title: "법무 검토와 할인 오픈 순서",
      question:
        "법무 검토 전에 할인을 연 건과, 검토를 먼저 시작한 건이 함께 있습니다. 가격을 여는 시점은 어떻게 정합니까?",
      evidenceIds: ids([...openedBeforeLegal, ...legalFirst]),
      priority: "medium",
      assignee: ["한지영", "오세훈"],
      status: "open",
      probeStep: 0,
    });
  }

  return candidates;
}
