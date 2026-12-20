import { runSimulation } from "./loop.ts";
import { writeScenarioFiles } from "./scenario.ts";

writeScenarioFiles();

const command = process.argv[2] ?? "simulate";
if (command !== "simulate") {
  console.error("사용법: npm run simulate");
  process.exit(1);
}

const state = await runSimulation();
console.log(
  JSON.stringify(
    {
      candidates: state.candidates.map((candidate) => ({
        id: candidate.id,
        status: candidate.status,
      })),
      units: state.units.map((unit) => ({
        id: unit.id,
        status: unit.status,
        gaps: unit.gaps,
      })),
      conflicts: state.conflicts.map((conflict) => conflict.id),
      applyResult: state.applyResult,
      recovery: state.recovery,
      nextAction: state.nextAction,
    },
    null,
    2,
  ),
);
