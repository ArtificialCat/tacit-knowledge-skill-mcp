import { Grok } from "@grok/sdk";

export function hasModelKey(): boolean {
  return Boolean(process.env.XAI_API_KEY);
}

export async function refineQuestion(baseQuestion: string): Promise<string | null> {
  if (!hasModelKey()) return null;
  try {
    const client = new Grok();
    const response = await client.responses.create({
      model: "grok-4.7",
      input: [
        {
          role: "system",
          content:
            "너는 갱신 견적 심사의 암묵지 인터뷰어다. 일반론을 묻지 말고, 주어진 증거 질문을 한 문단의 한국어 질문으로 다듬어라. 질문만 출력하라.",
        },
        { role: "user", content: baseQuestion },
      ],
    });
    const text = response.toText().trim();
    return text || null;
  } catch {
    return null;
  }
}
