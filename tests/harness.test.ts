import test from "node:test";
import assert from "node:assert/strict";
import { detectCandidates } from "../src/detect.ts";
import { checkUnit } from "../src/check.ts";
import { compileUnit } from "../src/compile.ts";
import { runSimulation, startHarness } from "../src/loop.ts";
import { buildQuotes, policy, writeScenarioFiles } from "../src/scenario.ts";

writeScenarioFiles();

test("견적 데이터에서 B1-B5 후보를 탐지한다", () => {
  const candidates = detectCandidates(buildQuotes(), policy);
  assert.deepEqual(
    candidates.map((candidate) => candidate.id),
    ["B1", "B2", "B3", "B4", "B5"],
  );
});

test("보면 안다는 답은 게시 가능한 지식 단위가 되지 않는다", () => {
  const state = startHarness("simulate");
  const candidate = state.candidates[0];
  assert.ok(candidate);
  const unit = checkUnit(
    compileUnit(candidate, [
      {
        id: "T-1",
        candidateId: candidate.id,
        expert: "한지영",
        question: candidate.question,
        evidenceIds: candidate.evidenceIds,
        answer: "고객마다 달라요. 그냥 그 고객이 어떤 고객인지 보면 됩니다.",
      },
    ]),
  );
  assert.equal(unit.status, "needs_revision");
  assert.ok(unit.gaps.length > 0);
});

test("시뮬레이션 루프가 지식 단위와 충돌을 만들고 숨긴 규칙을 회수한다", async () => {
  const state = await runSimulation();
  assert.equal(state.candidates.length, 5);
  assert.ok(state.units.some((unit) => unit.candidateId === "B2" && unit.status === "ready_for_approval"));
  assert.ok(state.conflicts.some((conflict) => conflict.id === "C-B1"));
  assert.ok(state.recovery.every((item) => item.recovered));
  assert.ok((state.applyResult?.withKnowledgeAccuracy ?? 0) > (state.applyResult?.baselineAccuracy ?? 1));
  assert.equal(state.publishedUnitIds.length, 0);
});
