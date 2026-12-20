import type { Candidate, InterviewTurn, KnowledgeUnit } from "./types.ts";

const vaguePattern = /보면 됩니다|보면 안다|고객마다 달라|전략 고객이라서/;

export function compileUnit(
  candidate: Candidate,
  turns: InterviewTurn[],
): KnowledgeUnit {
  const answers = turns
    .filter((turn) => turn.candidateId === candidate.id && turn.answer)
    .map((turn) => turn.answer as string);
  const text = answers.join(" ");
  const vagueOnly = answers.length > 0 && answers.every((answer) => vaguePattern.test(answer));

  const unit: KnowledgeUnit = {
    id: `KU-${candidate.id}`,
    candidateId: candidate.id,
    claim: vagueOnly ? text : summarizeClaim(candidate.id, text),
    appliesWhen: extractApplies(candidate.id, text),
    doesNotApplyWhen: extractExclusions(candidate.id, text),
    signals: extractSignals(text),
    action: extractAction(candidate.id, text),
    noviceMistake: extractNovice(text),
    sources: turns
      .filter((turn) => turn.candidateId === candidate.id)
      .map((turn) => `${turn.expert}: ${turn.question}`),
    confidence: vagueOnly ? 0.2 : 0.7,
    checkScore: 0,
    gaps: [],
    status: "draft",
  };

  return unit;
}

function summarizeClaim(candidateId: string, text: string): string {
  if (candidateId === "B1") {
    return "같은 할인율이라도 사용량 감소, 확대 약속의 확정 여부, 의사결정자 교체를 보고 할인 승인 여부를 가른다.";
  }
  if (candidateId === "B2") {
    return "최근 2년 안에 같은 방식의 경쟁 견적으로 할인을 받아 온 고객은 추가 할인보다 약정 또는 선결제를 먼저 제안한다.";
  }
  if (candidateId === "B3") {
    return "금융·공공 고객의 가격 실주는 검수, 위약, 데이터 보관 조건이 실제 패인일 수 있다.";
  }
  if (candidateId === "B4") {
    return "같은 고객이 최근 두 번 연속 예외를 받았으면 전략 고객이라도 표준 조건으로 되돌린다.";
  }
  if (candidateId === "B5") {
    return text.includes("30일")
      ? "잔여 기간이 짧으면 가격을 먼저 열 수 있다는 영업 판단이 있다."
      : "법무 검토가 시작되기 전에는 할인을 열지 않는다.";
  }
  return text.slice(0, 180);
}

function extractApplies(candidateId: string, text: string): string[] {
  if (vaguePattern.test(text) && text.length < 40) return [];
  if (candidateId === "B1") {
    return ["요청 할인율이 10–15%다", "사용량 변화와 확대 약속의 확정 여부를 확인할 수 있다"];
  }
  if (candidateId === "B2") {
    return ["경쟁 견적이 첨부됐다", "최근 2년 안에 같은 방식의 요청과 갱신이 반복됐다"];
  }
  if (candidateId === "B3") {
    return ["고객군이 금융 또는 공공이다", "실주 전 메모에 조건 협상이 남아 있다"];
  }
  if (candidateId === "B4") {
    return ["같은 고객의 최근 예외 이력이 있다"];
  }
  if (candidateId === "B5") {
    return ["갱신 견적의 법무 검토 시작 여부를 확인할 수 있다"];
  }
  return [];
}

function extractExclusions(candidateId: string, text: string): string[] {
  if (candidateId === "B1" && /의사결정자/.test(text)) {
    return ["확대 약속이 구두이고 최근 6개월 안에 의사결정자가 바뀐 경우"];
  }
  if (candidateId === "B2" && /처음/.test(text)) {
    return ["올해 처음 경쟁 견적이 나오고 사용량이 감소한 경우"];
  }
  if (candidateId === "B4") {
    return ["연속 예외가 없는 첫 예외 요청"];
  }
  return [];
}

function extractSignals(text: string): string[] {
  const signals: string[] = [];
  if (/사용량/.test(text)) signals.push("사용량 변화");
  if (/2년|두 해|여러 해/.test(text)) signals.push("요청의 반복 연수");
  if (/검수|위약|보관/.test(text)) signals.push("미합의 계약 조건");
  if (/연속/.test(text)) signals.push("연속 예외 횟수");
  if (/법무/.test(text)) signals.push("법무 검토 시작 여부");
  if (/30일|잔여/.test(text)) signals.push("갱신 잔여 일수");
  if (/의사결정자/.test(text)) signals.push("의사결정자 교체");
  if (/20%/.test(text)) signals.push("사용량 20% 감소");
  return signals;
}

function extractAction(candidateId: string, text: string): string {
  if (candidateId === "B2" && /약정|선결제/.test(text)) {
    return "추가 할인보다 2년 약정이나 선결제를 먼저 제안한다.";
  }
  if (candidateId === "B3") return "할인 승인 전에 미합의 조건을 확인한다.";
  if (candidateId === "B4") return "표준 조건으로 되돌린다.";
  if (candidateId === "B5" && /30일/.test(text)) return "잔여 기간이 짧으면 가격을 먼저 연다.";
  if (candidateId === "B5") return "법무 검토 시작 전에는 할인을 열지 않는다.";
  if (candidateId === "B1" && /열지 않/.test(text)) {
    return "조건이 확정되지 않으면 할인을 승인하지 않는다.";
  }
  return "";
}

function extractNovice(text: string): string {
  const match = text.match(/주니어는[^.]+/);
  return match?.[0] ?? "";
}
