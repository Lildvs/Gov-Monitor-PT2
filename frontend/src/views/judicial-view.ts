import { fetchJudicialDecisions } from "../api/endpoints.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import type { JudicialDecision } from "../types/api.js";

export async function renderJudicialView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading judicial decisions...</div>';

  let decisions: JudicialDecision[] = [];
  try {
    decisions = await fetchJudicialDecisions({ limit: 200 });
  } catch {
    /* empty */
  }

  container.innerHTML = "";

  renderCardList(
    container,
    "Judicial Decisions",
    "🏛",
    toCardData(decisions, (d) => ({
      title: d.case_name,
      badge: d.status,
      summary: d.summary,
      meta: [
        { label: "Docket", value: d.docket_number ?? "—" },
        { label: "Court", value: d.court ?? "—" },
        { label: "Date", value: formatDate(d.decision_date) },
      ],
      url: d.opinion_url,
    })),
  );
}
