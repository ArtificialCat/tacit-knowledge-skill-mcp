import { loadHiddenRules } from "./scenario.ts";
import type { HarnessState, RecoveryResult } from "./types.ts";

export function evaluateRecovery(state: HarnessState): RecoveryResult[] {
  const unitReady = (candidateId: string) =>
    state.units.some(
      (unit) =>
        unit.candidateId === candidateId &&
        ["ready_for_approval", "approved"].includes(unit.status),
    );

  return loadHiddenRules().map((rule) => {
    const via: string[] = [];
    for (const key of rule.recoveredBy) {
      if (key.startsWith("B") && state.candidates.some((candidate) => candidate.id === key)) {
        via.push(key);
      }
      if (key.startsWith("KU-") && unitReady(key.replace("KU-", ""))) via.push(key);
      if (key.startsWith("C-") && state.conflicts.some((conflict) => conflict.id === key)) {
        via.push(key);
      }
    }
    const recovered =
      rule.id === "R5"
        ? via.includes("B5") && via.includes("C-B1")
        : via.some((item) => item.startsWith("KU-"));
    return { ruleId: rule.id, recovered, via };
  });
}
