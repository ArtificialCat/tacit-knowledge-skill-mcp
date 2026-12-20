import { mkdirSync, writeFileSync, readFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { HiddenRule, Policy, Quote } from "./types.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
export const scenarioDir = join(root, "data", "scenario");

export const policy: Policy = {
  company: "노바링크",
  work: "엔터프라이즈 갱신 견적 심사",
  discountLimitWithoutVp: 15,
  rules: [
    "요청 할인율이 15%를 넘으면 본부장 승인이 필요하다.",
    "전략 고객의 예외 조건은 별도 협의한다.",
    "실주 사유는 CRM에 한 줄로 남긴다.",
  ],
};

export const hiddenRules: HiddenRule[] = [
  {
    id: "R1",
    statement:
      "최근 2년 안에 같은 방식의 경쟁 견적으로 할인을 받아 온 고객은 추가 할인보다 2년 약정이나 선결제를 먼저 제안한다.",
    recoveredBy: ["B2", "KU-B2"],
  },
  {
    id: "R2",
    statement:
      "도입 범위 확대가 있어도 약속이 구두이고 최근 6개월 안에 의사결정자가 바뀌었으면 마진을 양보하지 않는다.",
    recoveredBy: ["B1", "KU-B1"],
  },
  {
    id: "R3",
    statement:
      "금융·공공 고객의 가격 실주는 검수, 위약, 데이터 보관 조건이 실제 패인일 수 있다.",
    recoveredBy: ["B3", "KU-B3"],
  },
  {
    id: "R4",
    statement:
      "같은 고객이 최근 두 번 연속 예외를 받았으면 전략 고객이라도 표준 조건으로 되돌린다.",
    recoveredBy: ["B4", "KU-B4"],
  },
  {
    id: "R5",
    statement:
      "법무 검토 전 할인 오픈 여부는 한지영과 오세훈의 판단이 갈리므로 충돌로 남긴다.",
    recoveredBy: ["B5", "C-B1"],
  },
];

function quote(partial: Quote): Quote {
  return partial;
}

export function buildQuotes(): Quote[] {
  const quotes: Quote[] = [
    quote({
      id: "Q-2024-DS",
      customerId: "daesung",
      customerName: "대성유통",
      segment: "enterprise",
      strategic: false,
      year: 2024,
      requestedDiscountPct: 12,
      competitorQuoteAttached: true,
      usageChangePct: 2,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 70,
      discountOpened: false,
      outcome: "approved_with_term_change",
      finalDiscountPct: 6,
      termYears: 2,
      prepaid: false,
      lossReason: null,
      approvalComment: "관계 유지",
      memo: "경쟁사 견적 첨부. 2년 약정으로 재제안 후 갱신.",
      nextYearBasePriceRecovered: true,
    }),
    quote({
      id: "Q-2025-DS",
      customerId: "daesung",
      customerName: "대성유통",
      segment: "enterprise",
      strategic: false,
      year: 2025,
      requestedDiscountPct: 13,
      competitorQuoteAttached: true,
      usageChangePct: 1,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 65,
      discountOpened: false,
      outcome: "approved_with_term_change",
      finalDiscountPct: 5,
      termYears: 2,
      prepaid: true,
      lossReason: null,
      approvalComment: "경쟁 대응",
      memo: "작년과 같은 경쟁 견적. 선결제 조건으로 종료.",
      nextYearBasePriceRecovered: true,
    }),
    quote({
      id: "Q-2026-DS",
      customerId: "daesung",
      customerName: "대성유통",
      segment: "enterprise",
      strategic: false,
      year: 2026,
      requestedDiscountPct: 12,
      competitorQuoteAttached: true,
      usageChangePct: 0,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 80,
      discountOpened: false,
      outcome: "approved_with_term_change",
      finalDiscountPct: 5,
      termYears: 2,
      prepaid: false,
      lossReason: null,
      approvalComment: "가격 조정 후 갱신",
      memo: "3년째 같은 방식의 경쟁 견적. 사용량은 유지.",
      nextYearBasePriceRecovered: null,
    }),
    quote({
      id: "Q-2026-MR",
      customerId: "mirae",
      customerName: "미래모빌리티",
      segment: "enterprise",
      strategic: true,
      year: 2026,
      requestedDiscountPct: 12,
      competitorQuoteAttached: true,
      usageChangePct: -25,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 55,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 12,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "전략 고객",
      memo: "올해 처음 경쟁 견적. 분기 사용량이 전년 대비 감소.",
      nextYearBasePriceRecovered: false,
    }),
    quote({
      id: "Q-2025-MR",
      customerId: "mirae",
      customerName: "미래모빌리티",
      segment: "enterprise",
      strategic: true,
      year: 2025,
      requestedDiscountPct: 8,
      competitorQuoteAttached: false,
      usageChangePct: 4,
      decisionMakerChangedWithin6m: false,
      expansionPromised: true,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 90,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 8,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "확대 도입",
      memo: "좌석 확대가 계약서에 반영됨.",
      nextYearBasePriceRecovered: true,
    }),
    quote({
      id: "Q-2026-SL",
      customerId: "serim",
      customerName: "세림은행",
      segment: "finance",
      strategic: true,
      year: 2026,
      requestedDiscountPct: 14,
      competitorQuoteAttached: false,
      usageChangePct: 3,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 40,
      discountOpened: true,
      outcome: "lost",
      finalDiscountPct: null,
      termYears: 1,
      prepaid: false,
      lossReason: "가격",
      approvalComment: "가격 재검토",
      memo: "검수 기간 8주 요청이 합의되지 않음. 위약 조항도 이견.",
      nextYearBasePriceRecovered: null,
    }),
    quote({
      id: "Q-2026-HG",
      customerId: "hangang",
      customerName: "한강공사",
      segment: "public",
      strategic: false,
      year: 2026,
      requestedDiscountPct: 11,
      competitorQuoteAttached: false,
      usageChangePct: 1,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 35,
      discountOpened: true,
      outcome: "lost",
      finalDiscountPct: null,
      termYears: 1,
      prepaid: false,
      lossReason: "가격",
      approvalComment: "예산 이슈",
      memo: "데이터 보관 위치와 검수 일정이 쟁점. 할인 제안 후에도 조건 미합의.",
      nextYearBasePriceRecovered: null,
    }),
    quote({
      id: "Q-2024-OR",
      customerId: "orion",
      customerName: "오리온제약",
      segment: "enterprise",
      strategic: true,
      year: 2024,
      requestedDiscountPct: 15,
      competitorQuoteAttached: false,
      usageChangePct: 6,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 60,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 15,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "이번만 예외",
      memo: "전략 고객 예외 승인.",
      nextYearBasePriceRecovered: false,
    }),
    quote({
      id: "Q-2025-OR",
      customerId: "orion",
      customerName: "오리온제약",
      segment: "enterprise",
      strategic: true,
      year: 2025,
      requestedDiscountPct: 15,
      competitorQuoteAttached: false,
      usageChangePct: 2,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 1,
      legalReviewStarted: true,
      daysToRenewal: 58,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 15,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "이번만 예외",
      memo: "전년에 이어 예외 승인. 기준가 미회복.",
      nextYearBasePriceRecovered: false,
    }),
    quote({
      id: "Q-2026-OR",
      customerId: "orion",
      customerName: "오리온제약",
      segment: "enterprise",
      strategic: true,
      year: 2026,
      requestedDiscountPct: 15,
      competitorQuoteAttached: false,
      usageChangePct: 1,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 2,
      legalReviewStarted: true,
      daysToRenewal: 62,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 14,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "전략 고객",
      memo: "최근 두 해 연속 예외. 올해도 같은 요청.",
      nextYearBasePriceRecovered: null,
    }),
    quote({
      id: "Q-2026-HB",
      customerId: "hanbit",
      customerName: "한빛카드",
      segment: "finance",
      strategic: false,
      year: 2026,
      requestedDiscountPct: 10,
      competitorQuoteAttached: false,
      usageChangePct: 5,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: false,
      daysToRenewal: 22,
      discountOpened: true,
      outcome: "approved_discount",
      finalDiscountPct: 10,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "일정 촉박",
      memo: "법무 검토 시작 전에 할인율을 먼저 안내함.",
      nextYearBasePriceRecovered: false,
    }),
    quote({
      id: "Q-2026-NR",
      customerId: "narae",
      customerName: "나래산업",
      segment: "enterprise",
      strategic: false,
      year: 2026,
      requestedDiscountPct: 10,
      competitorQuoteAttached: false,
      usageChangePct: 3,
      decisionMakerChangedWithin6m: false,
      expansionPromised: false,
      expansionPromiseVerbalOnly: false,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 75,
      discountOpened: false,
      outcome: "approved_with_term_change",
      finalDiscountPct: 4,
      termYears: 2,
      prepaid: false,
      lossReason: null,
      approvalComment: "조건 협의",
      memo: "법무 검토를 먼저 시작한 뒤 할인 폭을 조정.",
      nextYearBasePriceRecovered: true,
    }),
    quote({
      id: "Q-2026-VD",
      customerId: "verde",
      customerName: "베르데헬스",
      segment: "enterprise",
      strategic: false,
      year: 2026,
      requestedDiscountPct: 12,
      competitorQuoteAttached: false,
      usageChangePct: 8,
      decisionMakerChangedWithin6m: true,
      expansionPromised: true,
      expansionPromiseVerbalOnly: true,
      consecutiveExceptions: 0,
      legalReviewStarted: true,
      daysToRenewal: 50,
      discountOpened: false,
      outcome: "rejected",
      finalDiscountPct: 0,
      termYears: 1,
      prepaid: false,
      lossReason: null,
      approvalComment: "확대 약속 미확정",
      memo: "구두로 범위 확대를 말했으나 의사결정자가 최근 교체됨.",
      nextYearBasePriceRecovered: null,
    }),
  ];

  const fillers: Array<[string, string, Quote["segment"]]> = [
    ["green", "그린푸드", "midmarket"],
    ["baro", "바로물산", "midmarket"],
    ["온유", "온유교육", "enterprise"],
    ["pixel", "픽셀애드", "midmarket"],
    ["도담", "도담케어", "enterprise"],
    ["north", "북성전자", "enterprise"],
    ["라온", "라온모빌", "midmarket"],
    ["summit", "서밋리테일", "enterprise"],
  ];

  let n = 1;
  for (const [customerId, customerName, segment] of fillers) {
    for (const year of [2024, 2025, 2026]) {
      quotes.push(
        quote({
          id: `Q-${year}-F${String(n).padStart(2, "0")}`,
          customerId,
          customerName,
          segment,
          strategic: false,
          year,
          requestedDiscountPct: 4 + (n % 4),
          competitorQuoteAttached: false,
          usageChangePct: 2,
          decisionMakerChangedWithin6m: false,
          expansionPromised: false,
          expansionPromiseVerbalOnly: false,
          consecutiveExceptions: 0,
          legalReviewStarted: true,
          daysToRenewal: 85,
          discountOpened: true,
          outcome: "approved_discount",
          finalDiscountPct: 4 + (n % 4),
          termYears: 1,
          prepaid: false,
          lossReason: null,
          approvalComment: "표준 갱신",
          memo: "정책 한도 안의 일반 갱신.",
          nextYearBasePriceRecovered: true,
        }),
      );
      n += 1;
    }
  }

  // pad to 60 with additional standard renewals
  while (quotes.length < 60) {
    const i = quotes.length + 1;
    quotes.push(
      quote({
        id: `Q-2026-P${String(i).padStart(2, "0")}`,
        customerId: `pad-${i}`,
        customerName: `일반고객${i}`,
        segment: "midmarket",
        strategic: false,
        year: 2026,
        requestedDiscountPct: 5,
        competitorQuoteAttached: false,
        usageChangePct: 1,
        decisionMakerChangedWithin6m: false,
        expansionPromised: false,
        expansionPromiseVerbalOnly: false,
        consecutiveExceptions: 0,
        legalReviewStarted: true,
        daysToRenewal: 88,
        discountOpened: true,
        outcome: "approved_discount",
        finalDiscountPct: 5,
        termYears: 1,
        prepaid: false,
        lossReason: null,
        approvalComment: "표준 갱신",
        memo: "특이사항 없음.",
        nextYearBasePriceRecovered: true,
      }),
    );
  }

  return quotes;
}

export function writeScenarioFiles(): void {
  mkdirSync(scenarioDir, { recursive: true });
  writeFileSync(join(scenarioDir, "policy.json"), JSON.stringify(policy, null, 2));
  writeFileSync(join(scenarioDir, "quotes.json"), JSON.stringify(buildQuotes(), null, 2));
  writeFileSync(
    join(scenarioDir, "hidden-rules.json"),
    JSON.stringify(hiddenRules, null, 2),
  );
}

export function loadPolicy(): Policy {
  ensureScenarioFiles();
  return JSON.parse(readFileSync(join(scenarioDir, "policy.json"), "utf8")) as Policy;
}

export function loadQuotes(): Quote[] {
  ensureScenarioFiles();
  return JSON.parse(readFileSync(join(scenarioDir, "quotes.json"), "utf8")) as Quote[];
}

export function loadHiddenRules(): HiddenRule[] {
  ensureScenarioFiles();
  return JSON.parse(
    readFileSync(join(scenarioDir, "hidden-rules.json"), "utf8"),
  ) as HiddenRule[];
}

export function ensureScenarioFiles(): void {
  if (
    !existsSync(join(scenarioDir, "policy.json")) ||
    !existsSync(join(scenarioDir, "quotes.json")) ||
    !existsSync(join(scenarioDir, "hidden-rules.json"))
  ) {
    writeScenarioFiles();
  }
}
