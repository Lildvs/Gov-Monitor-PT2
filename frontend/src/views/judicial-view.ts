import {
  fetchJudicialDecisions,
  fetchJudicialCount,
  fetchJudicialSourceDetail,
  fetchJurisdictions,
} from "../api/endpoints.js";
import { applyEventDate, formatDate, truncate } from "../utils/format.js";
import type { JudicialDecision, JudicialSourceDetail, Jurisdiction } from "../types/api.js";

const STATE_NAMES: Record<string, string> = {
  al: "Alabama", ak: "Alaska", az: "Arizona", ar: "Arkansas",
  ca: "California", co: "Colorado", ct: "Connecticut", de: "Delaware",
  fl: "Florida", ga: "Georgia", hi: "Hawaii", id: "Idaho",
  il: "Illinois", in: "Indiana", ia: "Iowa", ks: "Kansas",
  ky: "Kentucky", la: "Louisiana", me: "Maine", md: "Maryland",
  ma: "Massachusetts", mi: "Michigan", mn: "Minnesota", ms: "Mississippi",
  mo: "Missouri", mt: "Montana", ne: "Nebraska", nv: "Nevada",
  nh: "New Hampshire", nj: "New Jersey", nm: "New Mexico", ny: "New York",
  nc: "North Carolina", nd: "North Dakota", oh: "Ohio", ok: "Oklahoma",
  or: "Oregon", pa: "Pennsylvania", ri: "Rhode Island", sc: "South Carolina",
  sd: "South Dakota", tn: "Tennessee", tx: "Texas", ut: "Utah",
  vt: "Vermont", va: "Virginia", wa: "Washington", wv: "West Virginia",
  wi: "Wisconsin", wy: "Wyoming", dc: "District of Columbia",
  gu: "Guam", pr: "Puerto Rico", vi: "Virgin Islands",
};

const DIRECTION_LABELS: Record<string, string> = {
  n: "Northern", s: "Southern", e: "Eastern", w: "Western",
  c: "Central", m: "Middle",
};

const WELL_KNOWN_COURTS: Record<string, string> = {
  scotus: "Supreme Court of the United States",
  ca1: "First Circuit Court of Appeals",
  ca2: "Second Circuit Court of Appeals",
  ca3: "Third Circuit Court of Appeals",
  ca4: "Fourth Circuit Court of Appeals",
  ca5: "Fifth Circuit Court of Appeals",
  ca6: "Sixth Circuit Court of Appeals",
  ca7: "Seventh Circuit Court of Appeals",
  ca8: "Eighth Circuit Court of Appeals",
  ca9: "Ninth Circuit Court of Appeals",
  ca10: "Tenth Circuit Court of Appeals",
  ca11: "Eleventh Circuit Court of Appeals",
  cadc: "D.C. Circuit Court of Appeals",
  cafc: "Federal Circuit Court of Appeals",
  dcd: "U.S. District Court, D.C.",
};

function resolveCourtName(slug: string): string {
  if (!slug) return "Unknown Court";
  if (slug.includes("State Court")) return slug;

  const key = slug.toLowerCase();
  if (WELL_KNOWN_COURTS[key]) return WELL_KNOWN_COURTS[key];

  const isBankruptcy = key.endsWith("b");
  const isDistrict = key.endsWith("d");
  if (!isBankruptcy && !isDistrict) return slug;

  const typeLabel = isBankruptcy ? "Bankruptcy" : "District";
  const base = key.slice(0, -1);

  for (const [stateCode, stateName] of Object.entries(STATE_NAMES)) {
    if (!base.startsWith(stateCode)) continue;
    const dirCode = base.slice(stateCode.length);
    if (dirCode === "") {
      return `U.S. ${typeLabel} Court, ${stateName}`;
    }
    const dirLabel = DIRECTION_LABELS[dirCode];
    if (dirLabel) {
      return `U.S. ${typeLabel} Court, ${dirLabel} Dist. of ${stateName}`;
    }
  }

  return slug.toUpperCase();
}

function formatOpinionType(opType: string | null): string {
  if (!opType) return "Opinion";
  const labels: Record<string, string> = {
    published: "Published",
    unpublished: "Unpublished",
    errata: "Errata",
    "separate-opinion": "Separate Opinion",
    "in-chambers": "In Chambers",
    relating_to: "Relating-to",
    unknown: "Unknown",
    docket: "Docket",
  };
  return labels[opType.toLowerCase()] ?? opType;
}

function badgeColorForType(opType: string | null): string {
  if (!opType) return "#ec4899";
  const key = opType.toLowerCase();
  if (key === "published") return "#22c55e";
  if (key === "unpublished") return "#64748b";
  if (key === "docket") return "#eab308";
  return "#a855f7";
}

function metaRow(label: string, value: string | null | undefined): HTMLTableRowElement | null {
  if (!value) return null;
  const tr = document.createElement("tr");
  const tdLabel = document.createElement("td");
  tdLabel.className = "jdp-inline__label";
  tdLabel.textContent = label;
  const tdValue = document.createElement("td");
  tdValue.className = "jdp-inline__value";
  tdValue.textContent = value;
  tr.append(tdLabel, tdValue);
  return tr;
}

function makeTextSection(title: string, text: string): HTMLElement {
  const section = document.createElement("div");
  section.className = "jdp-inline__section";
  const sTitle = document.createElement("div");
  sTitle.className = "jdp-inline__section-title";
  sTitle.textContent = title;
  const sText = document.createElement("div");
  sText.className = "jdp-inline__text";
  sText.textContent = text;
  section.append(sTitle, sText);
  return section;
}

function opinionTypeLabel(t: string | null): string {
  if (!t) return "Opinion";
  const map: Record<string, string> = {
    "010combined": "Combined", "020lead": "Lead", "030concurrence": "Concurrence",
    "040dissent": "Dissent", "050addendum": "Addendum", "060remittitur": "Remittitur",
    "070rehearing": "Rehearing", "080on-motion": "On Motion", "090relating-to": "Relating-to",
  };
  return map[t] ?? t;
}

function buildDetailElement(
  decision: JudicialDecision,
  detail: JudicialSourceDetail,
): DocumentFragment {
  const frag = document.createDocumentFragment();

  const titleDiv = document.createElement("div");
  titleDiv.className = "jdp-inline__title";
  titleDiv.textContent = detail.case_name_full ?? detail.case_name ?? decision.title;
  frag.appendChild(titleDiv);

  const table = document.createElement("table");
  table.className = "jdp-inline__table";
  const rows = [
    metaRow("Docket No.", detail.docket_number ?? decision.case_number),
    metaRow("Court", resolveCourtName(detail.court_name ?? decision.court)),
    metaRow("Date Filed", formatDate(detail.date_filed ?? decision.decision_date)),
    metaRow("Date Terminated", formatDate(detail.date_terminated)),
    metaRow("Status", detail.precedential_status ?? formatOpinionType(decision.opinion_type)),
    metaRow("Jurisdiction", detail.jurisdiction_type),
    metaRow("Cause", detail.cause),
    metaRow("Nature of Suit", detail.nature_of_suit),
    metaRow("Jury Demand", detail.jury_demand),
    metaRow("Assigned Judge", detail.assigned_to),
    metaRow("Referred Judge", detail.referred_to),
    metaRow("Judges", detail.judges),
    metaRow("Citation Count", detail.citation_count != null ? String(detail.citation_count) : null),
    metaRow("PACER Case ID", detail.pacer_case_id),
    metaRow("Attorneys", detail.attorneys ? truncate(detail.attorneys, 300) : null),
  ];
  for (const row of rows) {
    if (row) table.appendChild(row);
  }
  frag.appendChild(table);

  if (decision.summary) {
    frag.appendChild(makeTextSection("Summary", decision.summary));
  }
  if (detail.disposition) {
    frag.appendChild(makeTextSection("Disposition", detail.disposition));
  }
  if (detail.syllabus) {
    frag.appendChild(makeTextSection("Syllabus", detail.syllabus));
  }
  if (detail.procedural_history) {
    frag.appendChild(makeTextSection("Procedural History", truncate(detail.procedural_history, 2000)));
  }

  if (detail.citations?.length) {
    const section = document.createElement("div");
    section.className = "jdp-inline__section";
    const sTitle = document.createElement("div");
    sTitle.className = "jdp-inline__section-title";
    sTitle.textContent = "Citations";
    section.appendChild(sTitle);
    const chips = document.createElement("div");
    chips.className = "jdp-inline__chips";
    for (const c of detail.citations) {
      const chip = document.createElement("span");
      chip.className = "jdp-inline__chip";
      chip.textContent = c;
      chips.appendChild(chip);
    }
    section.appendChild(chips);
    frag.appendChild(section);
  }

  if (detail.opinions?.length) {
    const section = document.createElement("div");
    section.className = "jdp-inline__section";
    const sTitle = document.createElement("div");
    sTitle.className = "jdp-inline__section-title";
    sTitle.textContent = `Opinions (${detail.opinions.length})`;
    section.appendChild(sTitle);

    for (const op of detail.opinions) {
      const opDiv = document.createElement("div");
      opDiv.className = "jdp-inline__opinion";

      const headerDiv = document.createElement("div");
      headerDiv.className = "jdp-inline__opinion-header";
      const headerText = [
        opinionTypeLabel(op.type),
        op.author ? `by ${op.author}` : op.per_curiam ? "Per Curiam" : "",
        op.page_count ? `${op.page_count} pages` : "",
        op.opinions_cited_count ? `cites ${op.opinions_cited_count} opinions` : "",
      ].filter(Boolean).join(" \u00b7 ");
      headerDiv.append(headerText);
      if (op.download_url) {
        headerDiv.append(" ");
        const dlLink = document.createElement("a");
        dlLink.className = "jdp-inline__dl";
        dlLink.href = op.download_url;
        dlLink.target = "_blank";
        dlLink.rel = "noopener noreferrer";
        dlLink.textContent = "PDF \u2197";
        headerDiv.appendChild(dlLink);
      }

      opDiv.appendChild(headerDiv);

      if (op.text) {
        const textDiv = document.createElement("div");
        textDiv.className = "jdp-inline__opinion-text";
        textDiv.textContent = truncate(op.text, 6000);
        opDiv.appendChild(textDiv);
      }

      section.appendChild(opDiv);
    }

    frag.appendChild(section);
  }

  if (detail.opinion_page_url) {
    const section = document.createElement("div");
    section.className = "jdp-inline__section";
    const a = document.createElement("a");
    a.className = "jdp-inline__link";
    a.href = detail.opinion_page_url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = "View on CourtListener \u2197";
    section.appendChild(a);
    frag.appendChild(section);
  }

  return frag;
}

function sortDecisionsNewestFirst(decisions: JudicialDecision[]): void {
  decisions.sort((a, b) => {
    const da = a.decision_date ?? a.created_at;
    const db = b.decision_date ?? b.created_at;
    return new Date(db).getTime() - new Date(da).getTime();
  });
}

const PAGE_SIZE = 100;

export async function renderJudicialView(container: HTMLElement): Promise<void> {
  let selectedJurisdiction: number | null = null;
  let jurisdictions: Jurisdiction[] = [];

  try {
    jurisdictions = await fetchJurisdictions();
  } catch {
    /* empty */
  }

  const abbrById = new Map<number, string>(
    jurisdictions.map((j) => [j.id, j.abbreviation]),
  );

  async function loadAndRender(): Promise<void> {
    container.replaceChildren();
    const loadMsg = document.createElement("div");
    loadMsg.className = "loading";
    loadMsg.textContent = "Loading judicial decisions…";
    container.appendChild(loadMsg);

    let decisions: JudicialDecision[] = [];
    let totalCount = 0;
    let offset = 0;
    let hasMore = true;

    const filterParams = {
      jurisdiction_id: selectedJurisdiction ?? undefined,
    };

    try {
      const [batch, countResp] = await Promise.all([
        fetchJudicialDecisions({ ...filterParams, limit: PAGE_SIZE, offset: 0 }),
        fetchJudicialCount(filterParams),
      ]);
      decisions = batch;
      totalCount = countResp.total;
      offset = decisions.length;
      hasMore = offset < totalCount;
    } catch {
      /* empty */
    }

    sortDecisionsNewestFirst(decisions);

    container.replaceChildren();

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    const jLabel = document.createElement("span");
    jLabel.className = "filter-bar__label";
    jLabel.textContent = "Jurisdiction";
    filterBar.appendChild(jLabel);

    const jSelect = document.createElement("select");
    jSelect.className = "filter-bar__select";
    const optAll = document.createElement("option");
    optAll.value = "";
    optAll.textContent = "All Jurisdictions";
    jSelect.appendChild(optAll);
    for (const j of jurisdictions) {
      const o = document.createElement("option");
      o.value = String(j.id);
      o.textContent = `${j.abbreviation} - ${j.name}`;
      if (selectedJurisdiction === j.id) o.selected = true;
      jSelect.appendChild(o);
    }
    jSelect.addEventListener("change", () => {
      selectedJurisdiction = jSelect.value ? Number(jSelect.value) : null;
      void loadAndRender();
    });
    filterBar.appendChild(jSelect);
    container.appendChild(filterBar);

    const header = document.createElement("div");
    header.className = "view-header";
    const titleEl = document.createElement("div");
    titleEl.className = "view-header__title";
    titleEl.textContent = "Judicial Decisions Timeline";
    const countEl = document.createElement("span");
    countEl.className = "view-header__count";
    header.append(titleEl, countEl);
    container.appendChild(header);

    function updateCountLabel(): void {
      if (totalCount > offset) {
        countEl.textContent = `Showing ${offset} of ${totalCount.toLocaleString()}`;
      } else {
        countEl.textContent = `${offset.toLocaleString()} decisions`;
      }
    }
    updateCountLabel();

    if (decisions.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      const icon = document.createElement("div");
      icon.className = "empty__icon";
      icon.textContent = "\u{1F3DB}";
      const text = document.createElement("div");
      text.className = "empty__text";
      text.textContent = "No judicial decisions found";
      empty.append(icon, text);
      container.appendChild(empty);
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline timeline--judicial";

    let openDetail: HTMLElement | null = null;
    let openContent: HTMLElement | null = null;

    function appendJudicialBlock(d: JudicialDecision): void {
      const block = document.createElement("div");
      block.className = "judicial-timeline-block";

      const row = document.createElement("div");
      row.className = "timeline__item";

      const courtName = resolveCourtName(d.court);
      const badge = formatOpinionType(d.opinion_type);
      const badgeColor = badgeColorForType(d.opinion_type);
      const jAbbr = abbrById.get(d.jurisdiction_id) ?? null;

      const marker = document.createElement("div");
      marker.className = "timeline__marker";

      const dateDiv = document.createElement("div");
      dateDiv.className = "timeline__date";
      applyEventDate(dateDiv, d.decision_date, d.created_at);

      const dot = document.createElement("div");
      dot.className = "timeline__dot";

      const line = document.createElement("div");
      line.className = "timeline__line";

      marker.append(dateDiv, dot, line);

      const content = document.createElement("div");
      content.className = "timeline__content";

      const titleRow = document.createElement("div");
      titleRow.className = "timeline__title";
      const titleMain = document.createElement("span");
      titleMain.textContent = truncate(d.title, 110);
      titleRow.appendChild(titleMain);
      if (jAbbr) {
        const jSpan = document.createElement("span");
        jSpan.className = "timeline__jurisdiction";
        jSpan.textContent = jAbbr === "US" ? " - US Fed" : ` - ${jAbbr}`;
        titleRow.appendChild(jSpan);
      }

      content.appendChild(titleRow);

      if (d.summary) {
        const sum = document.createElement("div");
        sum.className = "timeline__summary";
        sum.textContent = truncate(d.summary, 200);
        content.appendChild(sum);
      }

      const meta = document.createElement("div");
      meta.className = "timeline__meta";

      const typeBadge = document.createElement("span");
      typeBadge.className = "card__badge";
      typeBadge.style.background = `${badgeColor}20`;
      typeBadge.style.color = badgeColor;
      typeBadge.textContent = badge;

      const docketSpan = document.createElement("span");
      docketSpan.textContent = `Docket: ${d.case_number ?? "\u2014"}`;

      const courtSpan = document.createElement("span");
      courtSpan.textContent = courtName;

      meta.append(typeBadge, docketSpan, courtSpan);
      content.appendChild(meta);

      content.addEventListener("click", async () => {
        if (openDetail && openContent === content) {
          openDetail.remove();
          openDetail = null;
          openContent = null;
          content.classList.remove("timeline__content--selected");
          return;
        }

        if (openDetail) {
          openDetail.remove();
          openContent?.classList.remove("timeline__content--selected");
          openDetail = null;
          openContent = null;
        }

        content.classList.add("timeline__content--selected");

        const detailEl = document.createElement("div");
        detailEl.className = "jdp-inline";
        const loadingDetail = document.createElement("div");
        loadingDetail.className = "jdp-inline__loading";
        loadingDetail.textContent = "Loading case details…";
        detailEl.appendChild(loadingDetail);
        block.appendChild(detailEl);
        openDetail = detailEl;
        openContent = content;

        detailEl.scrollIntoView({ behavior: "smooth", block: "nearest" });

        try {
          const detail = await fetchJudicialSourceDetail(d.id);
          detailEl.replaceChildren(buildDetailElement(d, detail));
        } catch (err) {
          console.error("Failed to load case detail:", err);
          const errWrap = document.createElement("div");
          errWrap.className = "jdp-inline__error";
          errWrap.textContent = "Failed to load detail.";
          if (d.opinion_url) {
            const a = document.createElement("a");
            a.href = d.opinion_url;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            a.textContent = " Open source ↗";
            errWrap.appendChild(a);
          }
          detailEl.replaceChildren(errWrap);
        }
      });

      row.append(marker, content);
      block.appendChild(row);
      timeline.appendChild(block);
    }

    for (const d of decisions) {
      appendJudicialBlock(d);
    }

    container.appendChild(timeline);

    if (hasMore) {
      const loadMoreBtn = document.createElement("button");
      loadMoreBtn.className = "jdp-load-more";
      loadMoreBtn.textContent = "Load more decisions";
      container.appendChild(loadMoreBtn);

      loadMoreBtn.addEventListener("click", async () => {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = "Loading…";

        try {
          const batch = await fetchJudicialDecisions({
            ...filterParams,
            limit: PAGE_SIZE,
            offset,
          });
          sortDecisionsNewestFirst(batch);
          offset += batch.length;
          hasMore = batch.length >= PAGE_SIZE && offset < totalCount;

          for (const d of batch) {
            appendJudicialBlock(d);
          }

          updateCountLabel();

          if (!hasMore) {
            loadMoreBtn.remove();
          } else {
            loadMoreBtn.disabled = false;
            loadMoreBtn.textContent = "Load more decisions";
          }
        } catch {
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = "Failed — tap to retry";
        }
      });
    }
  }

  await loadAndRender();
}
