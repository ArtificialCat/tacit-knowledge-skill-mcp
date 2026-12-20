const statusEl = document.getElementById("status");
const candidatesEl = document.getElementById("candidates");
const interviewEl = document.getElementById("interview");
const unitsEl = document.getElementById("units");
const reviewEl = document.getElementById("review");

async function api(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.error || "요청에 실패했습니다.");
  }
  return payload;
}

function render(state) {
  statusEl.innerHTML = `
    <strong>모드</strong> ${state.mode}
    · <strong>다음 행동</strong> ${state.nextAction}
    · <strong>견적</strong> ${state.quotes.length}건
    · <strong>모델</strong> ${state.modelAssisted ? "Bedrock" : "대기"}
  `;

  candidatesEl.innerHTML = state.candidates.length
    ? state.candidates
        .map(
          (candidate) => `
        <article>
          <span class="tag">${candidate.id}</span>
          <span class="tag">${candidate.priority}</span>
          <span class="tag">${candidate.status}</span>
          <h3>${candidate.title}</h3>
          <p>${candidate.question}</p>
          <p class="muted">근거 ${candidate.evidenceIds.join(", ")}</p>
        </article>`,
        )
        .join("")
    : `<p class="muted">아직 후보가 없습니다.</p>`;

  const turn = state.turns.find((item) => item.id === state.currentTurnId);
  interviewEl.innerHTML = turn
    ? `
      <article>
        <p class="muted">${turn.expert} · ${turn.candidateId}</p>
        <p>${turn.question}</p>
        ${
          state.mode === "live"
            ? `<textarea id="answer" placeholder="전문가 답변을 입력하세요"></textarea>
               <button id="submitAnswer" class="primary">답변 제출</button>`
            : `<p>${turn.answer ?? "시뮬레이션이 답변을 채웁니다."}</p>`
        }
      </article>`
    : `<p class="muted">열린 질문이 없습니다.</p>`;

  const submit = document.getElementById("submitAnswer");
  if (submit) {
    submit.onclick = async () => {
      const answer = document.getElementById("answer").value;
      render(await api("/api/step", { answer }));
    };
  }

  unitsEl.innerHTML = state.units.length
    ? state.units
        .map(
          (unit) => `
        <article>
          <span class="tag">${unit.id}</span>
          <span class="tag">${unit.status}</span>
          <p>${unit.claim}</p>
          <p class="muted">신호: ${unit.signals.join(", ") || "없음"}</p>
          <p class="muted">행동: ${unit.action || "없음"}</p>
          <p class="muted">빈칸: ${unit.gaps.join(", ") || "없음"}</p>
        </article>`,
        )
        .join("")
    : `<p class="muted">아직 지식 단위가 없습니다.</p>`;

  const recovery = (state.recovery || [])
    .map((item) => `${item.ruleId}: ${item.recovered ? "회수" : "미회수"}`)
    .join(" · ");
  reviewEl.innerHTML = `
    ${(state.conflicts || [])
      .map(
        (conflict) => `
      <article>
        <span class="tag">${conflict.id}</span>
        <p>${conflict.topic}</p>
        ${conflict.positions
          .map((position) => `<p><strong>${position.expert}</strong> ${position.claim}</p>`)
          .join("")}
      </article>`,
      )
      .join("")}
    <article>
      <p>주니어 기준 정확도: ${
        state.applyResult ? Math.round(state.applyResult.baselineAccuracy * 100) : "-"
      }%</p>
      <p>지식 적용 후 정확도: ${
        state.applyResult ? Math.round(state.applyResult.withKnowledgeAccuracy * 100) : "-"
      }%</p>
      <p class="muted">${recovery || "회수 평가 전"}</p>
      <p class="muted">게시된 단위: ${state.publishedUnitIds.join(", ") || "없음"}</p>
    </article>
  `;
}

document.getElementById("startLive").onclick = async () => {
  render(await api("/api/start", { mode: "live" }));
};

document.getElementById("runSim").onclick = async () => {
  try {
    render(await api("/api/simulate", {}));
  } catch (error) {
    statusEl.textContent = error.message;
  }
};

document.getElementById("approve").onclick = async () => {
  render(await api("/api/approve", {}));
};

api("/api/state").then(render);
