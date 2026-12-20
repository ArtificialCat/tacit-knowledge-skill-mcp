import type { KnowledgeUnit } from "./types.ts";

const vaguePattern = /보면 됩니다|보면 안다|고객마다 달라|전략 고객이라서/;

export function checkUnit(unit: KnowledgeUnit): KnowledgeUnit {
  const gaps: string[] = [];
  if (!unit.claim || vaguePattern.test(unit.claim)) gaps.push("주장이 관찰 가능한 판단으로 내려오지 않았다");
  if (unit.appliesWhen.length === 0) gaps.push("적용 조건이 없다");
  if (unit.signals.length === 0) gaps.push("관찰 신호가 없다");
  if (!unit.action) gaps.push("우선 행동이 없다");
  if (!unit.noviceMistake) gaps.push("초보자 오류가 없다");
  if (unit.sources.length === 0) gaps.push("출처가 없다");

  const checkScore = Math.max(0, 6 - gaps.length);
  const status =
    gaps.length === 0 ? "ready_for_approval" : "needs_revision";

  return {
    ...unit,
    gaps,
    checkScore,
    status,
    confidence: gaps.length === 0 ? 0.86 : 0.35,
  };
}
