(() => {
  "use strict";

  const state = {
    report: window.__INITIAL_REPORT__,
    activeKpi: null,
    activeTab: "sales",
    reportRequestSeq: 0,
    reportAbortController: null,
    submitting: {
      product: false,
      receipt: false,
      sale: false,
      reset: false,
    },
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDateRu(iso) {
    if (!iso) return "—";
    const [y, m, d] = String(iso).slice(0, 10).split("-");
    return d && m && y ? `${d}.${m}.${y}` : iso;
  }

  function formatRublesKopeks(kopeksInput) {
    const kopeks = typeof kopeksInput === "bigint" ? kopeksInput : BigInt(kopeksInput ?? 0);
    const sign = kopeks < 0n ? "-" : "";
    const abs = kopeks < 0n ? -kopeks : kopeks;
    const rub = abs / 100n;
    const rem = abs % 100n;
    const whole = rub.toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    const frac = rem !== 0n ? `,${rem.toString().padStart(2, "0")}` : "";
    return `${sign}${whole}${frac} ₽`;
  }

  function normalizeRublesInput(raw) {
    const cleaned = String(raw ?? "").trim().replace(/\s+/g, "").replace(",", ".");
    return cleaned === "" ? "0" : cleaned;
  }

  function parseKopeksClient(raw) {
    const cleaned = normalizeRublesInput(raw);
    if (!/^\d+(?:\.\d{1,2})?$/.test(cleaned)) return null;
    const [whole, frac = ""] = cleaned.split(".");
    return BigInt(whole) * 100n + BigInt(frac.padEnd(2, "0"));
  }

  function formatSharePercent(partInput, totalInput) {
    const part = typeof partInput === "bigint" ? partInput : BigInt(partInput ?? 0);
    const total = typeof totalInput === "bigint" ? totalInput : BigInt(totalInput ?? 0);
    if (total === 0n) return "—";
    const negative = (part < 0n) !== (total < 0n);
    const absPart = part < 0n ? -part : part;
    const absTotal = total < 0n ? -total : total;
    // Exact half-up rounding to hundredths of a percent (basis points) using BigInt
    const scaled = absPart * 10000n;
    const bp = (scaled * 2n + absTotal) / (2n * absTotal);
    const whole = bp / 100n;
    const rem = bp % 100n;
    const sign = negative && bp !== 0n ? "-" : "";
    return `${sign}${whole},${rem.toString().padStart(2, "0")}%`;
  }

  function extractErrorMessage(payload, fallback) {
    if (!payload) return fallback;
    if (typeof payload.detail === "string") return payload.detail;
    if (Array.isArray(payload.detail) && payload.detail.length) {
      return payload.detail.map((e) => e.msg || String(e)).join("; ");
    }
    return fallback;
  }

  async function requestJson(url, options = {}) {
    let res;
    try {
      res = await fetch(url, options);
    } catch (err) {
      if (err && err.name === "AbortError") {
        return { aborted: true, ok: false, status: 0, payload: null, error: null };
      }
      return {
        aborted: false,
        ok: false,
        status: 0,
        payload: null,
        error: "Сетевая ошибка: не удалось связаться с сервером.",
      };
    }

    let payload = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }

    if (!res.ok) {
      return {
        aborted: false,
        ok: false,
        status: res.status,
        payload,
        error: extractErrorMessage(payload, `Ошибка сервера (HTTP ${res.status})`),
      };
    }
    if (payload === null) {
      return {
        aborted: false,
        ok: false,
        status: res.status,
        payload: null,
        error: "Сервер вернул некорректный ответ (ожидался JSON).",
      };
    }
    return { aborted: false, ok: true, status: res.status, payload, error: null };
  }

  let toastTimer = null;
  function showToast(message, isError = false) {
    const el = $("toast");
    el.textContent = message;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 4500);
  }

  function statusBadge(status) {
    if (status === "depleted") return '<span class="pill pill-neutral">Списана</span>';
    if (status === "partial") return '<span class="pill pill-warning">Частично</span>';
    return '<span class="pill pill-success">На складе</span>';
  }

  function marketplacePill(code, name) {
    const cls = code === "ozon" ? "pill-ozon" : code === "wb" ? "pill-wb" : "pill-neutral";
    return `<span class="pill ${cls}">${escapeHtml(name)}</span>`;
  }

  function renderPeriodMeta(report) {
    const { filters, summary } = report;
    const asOfText = filters.as_of_date
      ? `Остатки рассчитаны на дату: ${formatDateRu(filters.as_of_date)}`
      : "Остатки: на весь доступный горизонт";
    $("as-of-badge").textContent = asOfText;
    $("ops-count-badge").textContent = `Продаж: ${summary.sales_count} · Поступлений за период: ${summary.receipts_count}`;

    const curFrom = filters.date_from || "";
    const curTo = filters.date_to || "";
    $("filter-from").value = curFrom;
    $("filter-to").value = curTo;
    document.querySelectorAll("#preset-buttons .btn-chip").forEach((btn) => {
      const match = (btn.dataset.from || "") === curFrom && (btn.dataset.to || "") === curTo;
      btn.classList.toggle("active", match);
    });
  }

  function renderKpis(report) {
    const { summary, filters } = report;
    const profitCard = document.querySelector('.kpi-card[data-kpi="profit"]');
    profitCard.classList.toggle("negative", summary.profit_kopeks < 0);

    const profitEl = $("kpi-profit");
    profitEl.textContent = summary.profit_fmt;
    profitEl.className = `kpi-value ${summary.profit_kopeks >= 0 ? "positive" : "negative"}`;

    const marginBadge = $("kpi-margin-badge");
    marginBadge.textContent = `Маржа ${summary.margin_fmt}`;
    marginBadge.className = `pill ${summary.profit_kopeks >= 0 ? "pill-success" : "pill-danger"}`;

    $("kpi-revenue").textContent = summary.revenue_fmt;
    $("kpi-sales-count").textContent = `${summary.sales_count} продаж`;
    $("kpi-cogs").textContent = summary.cogs_fmt;
    $("kpi-expenses").textContent = summary.expenses_fmt;
    $("kpi-expenses-sub").textContent =
      `Ком. ${summary.commission_fmt} · Лог. ${summary.logistics_fmt} · Рек. ${summary.ads_fmt}`;
    $("kpi-exp-share").textContent = summary.revenue_kopeks
      ? `${formatSharePercent(summary.expenses_kopeks, summary.revenue_kopeks)} от выручки`
      : "— от выручки";

    $("kpi-inventory").textContent = summary.inventory_value_fmt;
    $("kpi-inv-units").textContent = `${summary.inventory_units} шт.`;
    $("kpi-inventory-sub").textContent = filters.as_of_date
      ? `Остатки на ${formatDateRu(filters.as_of_date)}`
      : "Остатки на весь доступный горизонт";
  }

  function renderProducts(report) {
    const tbody = $("products-tbody");
    const rows = report.by_product;
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty-state">Нет товаров в каталоге.</td></tr>';
      return;
    }
    const maxProfit = Math.max(...rows.map((r) => Math.abs(r.profit_kopeks)), 1);
    tbody.innerHTML = rows.map((p) => {
      const extEntries = Object.entries(p.external_skus || {})
        .map(([code, sku]) => `${escapeHtml(code.toUpperCase())}: ${escapeHtml(sku)}`)
        .join(", ");
      const barPct = Math.round((Math.abs(p.profit_kopeks) / maxProfit) * 100);
      const profitCls = p.profit_kopeks >= 0 ? "profit-pos" : "profit-neg";
      return `
        <tr>
          <td>
            <strong>${escapeHtml(p.name)}</strong>
            <div class="muted">${escapeHtml(p.sku)}${extEntries ? " · " + extEntries : ""}</div>
          </td>
          <td class="num">${p.units_sold} шт.</td>
          <td class="num">${escapeHtml(p.revenue_fmt)}</td>
          <td class="num">${escapeHtml(p.cogs_fmt)}</td>
          <td class="num">${escapeHtml(p.expenses_fmt)}</td>
          <td class="num">
            <span class="${profitCls}">${escapeHtml(p.profit_fmt)}</span>
            <div class="bar-track"><div class="bar-fill ${p.profit_kopeks < 0 ? "negative" : ""}" style="width:${barPct}%"></div></div>
          </td>
          <td class="num">${escapeHtml(p.margin_fmt)}</td>
          <td class="num">
            <strong>${escapeHtml(p.remaining_value_fmt)}</strong>
            <div class="muted">${p.remaining_qty} шт.</div>
          </td>
        </tr>
      `;
    }).join("");
  }

  function renderMarketplaces(report) {
    const grid = $("marketplaces-grid");
    const rows = report.by_marketplace;
    if (!rows.length) {
      grid.innerHTML = '<div class="empty-state">Нет маркетплейсов.</div>';
      return;
    }
    grid.innerHTML = rows.map((m) => {
      const profitCls = m.profit_kopeks >= 0 ? "profit-pos" : "profit-neg";
      const expRatio = formatSharePercent(m.expenses_kopeks, m.revenue_kopeks);
      return `
        <div class="mp-card">
          <div class="mp-card-head">
            ${marketplacePill(m.code, m.name)}
            <span class="pill pill-neutral">Маржа ${escapeHtml(m.margin_fmt)}</span>
          </div>
          <div class="mp-profit ${profitCls}">${escapeHtml(m.profit_fmt)}</div>
          <div class="mp-metrics">
            <div>Выручка: <strong>${escapeHtml(m.revenue_fmt)}</strong></div>
            <div>FIFO: <strong>${escapeHtml(m.cogs_fmt)}</strong></div>
            <div>Расходы: <strong>${escapeHtml(m.expenses_fmt)}</strong></div>
            <div>Доля расходов: <strong>${expRatio}</strong></div>
            <div>Продаж: <strong>${m.sales_count} (${m.units_sold} шт.)</strong></div>
            <div>Комиссия: <strong>${escapeHtml(m.commission_fmt)}</strong></div>
          </div>
        </div>
      `;
    }).join("");
  }

  function renderExpenseStructure(report) {
    const exp = report.expense_structure;
    $("expense-total-pill").textContent = `Всего расходов: ${exp.total_expenses_fmt}`;

    const total = exp.total_expenses_kopeks || 0;
    const pct = (kopeks) => (total ? (kopeks * 100) / total : 0);

    $("expense-stacked-bar").innerHTML = total
      ? `
        <div class="seg-commission" style="width:${pct(exp.commission.amount_kopeks)}%" title="Комиссия: ${escapeHtml(exp.commission.amount_fmt)}"></div>
        <div class="seg-ads" style="width:${pct(exp.ads.amount_kopeks)}%" title="Реклама: ${escapeHtml(exp.ads.amount_fmt)}"></div>
        <div class="seg-logistics" style="width:${pct(exp.logistics.amount_kopeks)}%" title="Логистика: ${escapeHtml(exp.logistics.amount_fmt)}"></div>
      `
      : "";

    const items = [
      { key: "commission", label: "Комиссия площадок", color: "var(--commission)", data: exp.commission },
      { key: "ads", label: "Реклама", color: "var(--ads)", data: exp.ads },
      { key: "logistics", label: "Логистика", color: "var(--logistics)", data: exp.logistics },
    ];
    $("expense-legend").innerHTML = items.map((item) => `
      <div class="legend-item">
        <div class="legend-top">
          <span class="dot" style="background:${item.color}"></span>
          <span>${item.label}</span>
        </div>
        <div class="legend-val">${escapeHtml(item.data.amount_fmt)} <span class="muted">(${escapeHtml(item.data.share_fmt)})</span></div>
      </div>
    `).join("");

    const tbody = $("expense-drivers-tbody");
    const drivers = exp.by_channel_product || [];
    if (!drivers.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-state">За выбранный период расходов нет.</td></tr>';
      return;
    }
    tbody.innerHTML = drivers.map((row, idx) => `
      <tr>
        <td>${marketplacePill(row.marketplace_code, row.marketplace_name)}${idx === 0 && row.expenses_kopeks > 0 ? ' <span class="pill pill-danger">Макс.</span>' : ""}</td>
        <td><strong>${escapeHtml(row.product_name)}</strong> <span class="muted">${escapeHtml(row.sku)}</span></td>
        <td class="num">${escapeHtml(row.commission_fmt)}</td>
        <td class="num">${escapeHtml(row.logistics_fmt)}</td>
        <td class="num">${escapeHtml(row.ads_fmt)}</td>
        <td class="num"><strong>${escapeHtml(row.expenses_fmt)}</strong></td>
        <td class="num">${formatSharePercent(row.expenses_kopeks, row.revenue_kopeks)}</td>
      </tr>
    `).join("");
  }

  function renderSales(report) {
    const tbody = $("sales-tbody");
    const sales = report.sales || [];
    $("tab-sales-count").textContent = String(sales.length);
    if (!sales.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="empty-state">За выбранный период продаж нет.</td></tr>';
      return;
    }
    tbody.innerHTML = sales.map((s) => {
      const allocs = (s.allocations || []).map((a) => `
        <span class="fifo-chip">
          ${a.quantity} шт. × ${escapeHtml(a.unit_cost_fmt)}
          <span class="muted">(партия #${a.receipt_id} от ${formatDateRu(a.receipt_date)})</span>
          = <strong>${escapeHtml(a.total_cost_fmt)}</strong>
        </span>
      `).join("");
      const profitCls = s.profit_kopeks >= 0 ? "profit-pos" : "profit-neg";
      return `
        <tr>
          <td class="mono">${formatDateRu(s.sale_date)}</td>
          <td>${marketplacePill(s.marketplace_code, s.marketplace_name)}</td>
          <td>
            <strong>${escapeHtml(s.product_name)}</strong>
            <div class="muted">${escapeHtml(s.sku)}${s.comment ? " · " + escapeHtml(s.comment) : ""}</div>
          </td>
          <td class="num">${s.quantity} шт. × ${escapeHtml(s.unit_price_fmt)}</td>
          <td class="num"><strong>${escapeHtml(s.revenue_fmt)}</strong></td>
          <td><div class="fifo-list">${allocs}</div></td>
          <td class="num">${escapeHtml(s.cogs_fmt)}</td>
          <td class="num">
            <strong>${escapeHtml(s.expenses_fmt)}</strong>
            <div class="exp-mini">К: ${escapeHtml(s.commission_fmt)} · Л: ${escapeHtml(s.logistics_fmt)} · Р: ${escapeHtml(s.ads_fmt)}</div>
          </td>
          <td class="num">
            <span class="${profitCls}">${escapeHtml(s.profit_fmt)}</span>
            <div class="muted">${escapeHtml(s.margin_fmt)}</div>
          </td>
        </tr>
      `;
    }).join("");
  }

  function renderReceipts(report) {
    const tbody = $("receipts-tbody");
    const receipts = report.receipts || [];
    $("tab-receipts-count").textContent = String(receipts.length);
    if (!receipts.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="empty-state">На выбранную дату поступлений нет.</td></tr>';
      return;
    }
    tbody.innerHTML = receipts.map((r) => `
      <tr>
        <td class="mono">#${r.id}</td>
        <td class="mono">
          ${formatDateRu(r.receipt_date)}
          ${!r.in_period ? '<div class="muted">переходящая</div>' : ""}
        </td>
        <td>
          <strong>${escapeHtml(r.product_name)}</strong>
          <div class="muted">${escapeHtml(r.sku)}${r.supplier_note ? " · " + escapeHtml(r.supplier_note) : ""}</div>
        </td>
        <td class="num">${r.quantity} шт.</td>
        <td class="num">${escapeHtml(r.unit_cost_fmt)}</td>
        <td class="num">${r.consumed_qty_as_of} шт.</td>
        <td class="num"><strong>${r.remaining_qty_as_of} шт.</strong></td>
        <td class="num"><strong>${escapeHtml(r.remaining_value_fmt_as_of)}</strong></td>
        <td>${statusBadge(r.status)}</td>
      </tr>
    `).join("");
  }

  function renderDrilldown() {
    const panel = $("drilldown-panel");
    document.querySelectorAll(".kpi-card").forEach((card) => {
      card.classList.toggle("active", card.dataset.kpi === state.activeKpi);
    });
    if (!state.activeKpi) {
      panel.classList.add("hidden");
      return;
    }
    const { summary, sales, receipts, filters } = state.report;
    panel.classList.remove("hidden");

    if (state.activeKpi === "profit") {
      $("drilldown-title").textContent = "Из каких операций сформирована чистая прибыль";
      $("drilldown-formula").textContent =
        `Прибыль = Выручка (${summary.revenue_fmt}) − Себестоимость FIFO (${summary.cogs_fmt}) − Расходы (${summary.expenses_fmt}) = ${summary.profit_fmt} (маржа ${summary.margin_fmt})`;
      $("drilldown-content").innerHTML = sales.length
        ? `<table>
            <thead><tr><th>Дата</th><th>Площадка</th><th>Товар</th><th class="num">Выручка</th><th class="num">FIFO</th><th class="num">Расходы</th><th class="num">Прибыль</th></tr></thead>
            <tbody>${sales.map((s) => `
              <tr>
                <td class="mono">${formatDateRu(s.sale_date)}</td>
                <td>${marketplacePill(s.marketplace_code, s.marketplace_name)}</td>
                <td>${escapeHtml(s.product_name)} (${s.quantity} шт.)</td>
                <td class="num">${escapeHtml(s.revenue_fmt)}</td>
                <td class="num">${escapeHtml(s.cogs_fmt)}</td>
                <td class="num">${escapeHtml(s.expenses_fmt)}</td>
                <td class="num ${s.profit_kopeks >= 0 ? "profit-pos" : "profit-neg"}">${escapeHtml(s.profit_fmt)}</td>
              </tr>`).join("")}
            </tbody>
          </table>`
        : '<div class="empty-state">За выбранный период нет операций продажи.</div>';
      return;
    }

    if (state.activeKpi === "revenue") {
      $("drilldown-title").textContent = "Детализация выручки по продажам";
      $("drilldown-formula").textContent =
        `Выручка = Σ(Кол-во × Цена продажи) = ${summary.revenue_fmt} по ${summary.sales_count} продажам`;
      $("drilldown-content").innerHTML = sales.length
        ? `<table>
            <thead><tr><th>Дата</th><th>Площадка</th><th>Товар</th><th class="num">Расчёт</th><th class="num">Выручка</th></tr></thead>
            <tbody>${sales.map((s) => `
              <tr>
                <td class="mono">${formatDateRu(s.sale_date)}</td>
                <td>${marketplacePill(s.marketplace_code, s.marketplace_name)}</td>
                <td>${escapeHtml(s.product_name)}</td>
                <td class="num">${s.quantity} шт. × ${escapeHtml(s.unit_price_fmt)}</td>
                <td class="num"><strong>${escapeHtml(s.revenue_fmt)}</strong></td>
              </tr>`).join("")}
            </tbody>
          </table>`
        : '<div class="empty-state">За выбранный период нет продаж.</div>';
      return;
    }

    if (state.activeKpi === "cogs") {
      $("drilldown-title").textContent = "Детализация себестоимости продаж по партиям FIFO";
      $("drilldown-formula").textContent =
        `Себестоимость FIFO = Σ(Списано из партии × Закупочная цена партии) = ${summary.cogs_fmt}`;
      const rows = [];
      for (const s of sales) {
        for (const a of s.allocations || []) {
          rows.push({ s, a });
        }
      }
      $("drilldown-content").innerHTML = rows.length
        ? `<table>
            <thead><tr><th>Дата продажи</th><th>Площадка</th><th>Товар</th><th>Партия списания</th><th class="num">Кол-во × Закупка</th><th class="num">Себестоимость</th></tr></thead>
            <tbody>${rows.map(({ s, a }) => `
              <tr>
                <td class="mono">${formatDateRu(s.sale_date)}</td>
                <td>${marketplacePill(s.marketplace_code, s.marketplace_name)}</td>
                <td>${escapeHtml(s.product_name)}</td>
                <td class="mono">Партия #${a.receipt_id} от ${formatDateRu(a.receipt_date)}</td>
                <td class="num">${a.quantity} шт. × ${escapeHtml(a.unit_cost_fmt)}</td>
                <td class="num"><strong>${escapeHtml(a.total_cost_fmt)}</strong></td>
              </tr>`).join("")}
            </tbody>
          </table>`
        : '<div class="empty-state">За выбранный период списаний по FIFO нет.</div>';
      return;
    }

    if (state.activeKpi === "expenses") {
      $("drilldown-title").textContent = "Детализация расходов маркетплейсов по продажам";
      $("drilldown-formula").textContent =
        `Расходы = Комиссия (${summary.commission_fmt}) + Логистика (${summary.logistics_fmt}) + Реклама (${summary.ads_fmt}) = ${summary.expenses_fmt}`;
      $("drilldown-content").innerHTML = sales.length
        ? `<table>
            <thead><tr><th>Дата</th><th>Площадка</th><th>Товар</th><th class="num">Комиссия</th><th class="num">Логистика</th><th class="num">Реклама</th><th class="num">Итого</th></tr></thead>
            <tbody>${sales.map((s) => `
              <tr>
                <td class="mono">${formatDateRu(s.sale_date)}</td>
                <td>${marketplacePill(s.marketplace_code, s.marketplace_name)}</td>
                <td>${escapeHtml(s.product_name)}</td>
                <td class="num">${escapeHtml(s.commission_fmt)}</td>
                <td class="num">${escapeHtml(s.logistics_fmt)}</td>
                <td class="num">${escapeHtml(s.ads_fmt)}</td>
                <td class="num"><strong>${escapeHtml(s.expenses_fmt)}</strong></td>
              </tr>`).join("")}
            </tbody>
          </table>`
        : '<div class="empty-state">За выбранный период расходов нет.</div>';
      return;
    }

    if (state.activeKpi === "inventory") {
      const asOf = filters.as_of_date ? formatDateRu(filters.as_of_date) : "весь доступный горизонт";
      $("drilldown-title").textContent = `Состав товарных остатков на ${asOf}`;
      $("drilldown-formula").textContent =
        `Стоимость остатков = Σ(Остаток партии × Цена закупки партии) = ${summary.inventory_value_fmt} (${summary.inventory_units} шт.)`;
      const activeLots = (receipts || []).filter((r) => r.remaining_qty_as_of > 0);
      $("drilldown-content").innerHTML = activeLots.length
        ? `<table>
            <thead><tr><th>Партия</th><th>Дата поступления</th><th>Товар</th><th class="num">Поступило / Списано</th><th class="num">Остаток × Цена</th><th class="num">Стоимость остатка</th></tr></thead>
            <tbody>${activeLots.map((r) => `
              <tr>
                <td class="mono">#${r.id}</td>
                <td class="mono">${formatDateRu(r.receipt_date)}</td>
                <td>${escapeHtml(r.product_name)}</td>
                <td class="num">${r.quantity} / ${r.consumed_qty_as_of} шт.</td>
                <td class="num">${r.remaining_qty_as_of} шт. × ${escapeHtml(r.unit_cost_fmt)}</td>
                <td class="num"><strong>${escapeHtml(r.remaining_value_fmt_as_of)}</strong></td>
              </tr>`).join("")}
            </tbody>
          </table>`
        : '<div class="empty-state">На выбранную дату активных остатков нет.</div>';
    }
  }

  function populateFormSelects(report) {
    const products = report.products || [];
    const marketplaces = report.marketplaces || [];

    const receiptSel = $("receipt-product");
    const saleSel = $("sale-product");
    const prevReceiptVal = receiptSel.value;
    const prevSaleVal = saleSel.value;

    const productOptions = products.map(
      (p) => `<option value="${p.id}">${escapeHtml(p.name)} (${escapeHtml(p.sku)}) — остаток ${p.remaining_qty} шт.</option>`
    ).join("");
    receiptSel.innerHTML = productOptions;
    saleSel.innerHTML = productOptions;

    if (prevReceiptVal && products.some((p) => String(p.id) === prevReceiptVal)) {
      receiptSel.value = prevReceiptVal;
    }
    if (prevSaleVal && products.some((p) => String(p.id) === prevSaleVal)) {
      saleSel.value = prevSaleVal;
    }

    const mpSel = $("sale-marketplace");
    const prevMpVal = mpSel.value;
    mpSel.innerHTML = marketplaces.map(
      (m) => `<option value="${m.id}">${escapeHtml(m.name)}</option>`
    ).join("");
    if (prevMpVal && marketplaces.some((m) => String(m.id) === prevMpVal)) {
      mpSel.value = prevMpVal;
    }
    updateSaleStockHint();
  }

  function updateSaleStockHint() {
    const productId = Number($("sale-product").value);
    const product = (state.report.products || []).find((p) => p.id === productId);
    $("sale-stock-hint").textContent = product
      ? `Текущий остаток (весь горизонт): ${product.remaining_qty} шт. (${product.remaining_value_fmt})`
      : "";
  }

  function updateSalePreview() {
    const rawQty = String($("sale-qty").value ?? "").trim();
    const qty = /^\d+$/.test(rawQty) ? BigInt(rawQty) : 0n;
    const price = parseKopeksClient($("sale-price").value) ?? 0n;
    const comm = parseKopeksClient($("sale-commission").value) ?? 0n;
    const log = parseKopeksClient($("sale-logistics").value) ?? 0n;
    const ads = parseKopeksClient($("sale-ads").value) ?? 0n;
    const revenue = qty * price;
    const expenses = comm + log + ads;
    $("sale-preview").innerHTML =
      `Выручка: <strong>${formatRublesKopeks(revenue)}</strong> · Расходы: <strong>${formatRublesKopeks(expenses)}</strong> · FIFO-себестоимость и прибыль рассчитаются автоматически после сохранения.`;
  }

  function renderAll(report) {
    state.report = report;
    renderPeriodMeta(report);
    renderKpis(report);
    renderProducts(report);
    renderMarketplaces(report);
    renderExpenseStructure(report);
    renderSales(report);
    renderReceipts(report);
    renderDrilldown();
    populateFormSelects(report);
  }

  async function fetchReport(dateFrom, dateTo, syncUrl = true) {
    if (state.reportAbortController) {
      state.reportAbortController.abort();
    }
    const controller = new AbortController();
    state.reportAbortController = controller;
    const seq = ++state.reportRequestSeq;

    const params = new URLSearchParams();
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    const qs = params.toString();

    const result = await requestJson(`/api/analytics${qs ? "?" + qs : ""}`, {
      signal: controller.signal,
    });
    if (result.aborted || seq !== state.reportRequestSeq) {
      return { ok: false, aborted: true };
    }
    if (!result.ok) {
      showToast(result.error || "Ошибка загрузки аналитики", true);
      return { ok: false, aborted: false };
    }
    if (syncUrl) {
      const nextUrl = qs ? `/?${qs}` : "/";
      window.history.replaceState({}, "", nextUrl);
    }
    renderAll(result.payload);
    return { ok: true, aborted: false };
  }

  function openModal(id) {
    const defaultDate = state.report.filters.max_date || "2026-12-08";
    if (id === "modal-receipt") {
      $("receipt-error").classList.add("hidden");
      if (!$("receipt-date").value) $("receipt-date").value = defaultDate;
      $("new-product-box").classList.add("hidden");
    }
    if (id === "modal-sale") {
      $("sale-error").classList.add("hidden");
      if (!$("sale-date").value) $("sale-date").value = defaultDate;
      updateSaleStockHint();
      updateSalePreview();
    }
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  function bindEvents() {
    // Period filter form
    $("filter-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const from = $("filter-from").value;
      const to = $("filter-to").value;
      if (from && to && from > to) {
        showToast("Дата начала периода не может быть позже даты окончания", true);
        return;
      }
      fetchReport(from, to);
    });

    // Presets
    document.querySelectorAll("#preset-buttons .btn-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        fetchReport(btn.dataset.from || "", btn.dataset.to || "");
      });
    });

    // KPI drilldown
    document.querySelectorAll(".kpi-card").forEach((card) => {
      card.addEventListener("click", () => {
        const key = card.dataset.kpi;
        state.activeKpi = state.activeKpi === key ? null : key;
        renderDrilldown();
        if (state.activeKpi) {
          $("drilldown-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      });
    });

    $("btn-close-drilldown").addEventListener("click", () => {
      state.activeKpi = null;
      renderDrilldown();
    });

    // Tabs
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".tab-panel").forEach((p) => {
          p.classList.toggle("hidden", p.id !== `panel-${state.activeTab}`);
        });
      });
    });

    // Modals open/close
    $("btn-open-receipt").addEventListener("click", () => openModal("modal-receipt"));
    $("btn-open-sale").addEventListener("click", () => openModal("modal-sale"));
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) closeModal(backdrop.id);
      });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeModal("modal-receipt");
        closeModal("modal-sale");
      }
    });

    // Inline create product inside Receipt modal
    $("btn-toggle-new-product").addEventListener("click", () => {
      $("new-product-box").classList.toggle("hidden");
    });
    $("btn-cancel-new-product").addEventListener("click", () => {
      $("new-product-box").classList.add("hidden");
    });
    $("btn-create-product").addEventListener("click", async () => {
      if (state.submitting.product) return;
      const sku = $("new-product-sku").value.trim();
      const name = $("new-product-name").value.trim();
      const errBox = $("receipt-error");
      errBox.classList.add("hidden");
      if (!sku || !name) {
        errBox.textContent = "Укажите SKU и название нового товара.";
        errBox.classList.remove("hidden");
        return;
      }
      const btn = $("btn-create-product");
      state.submitting.product = true;
      btn.disabled = true;
      try {
        const result = await requestJson("/api/products", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sku, name }),
        });
        if (!result.ok) {
          errBox.textContent = result.error || "Не удалось создать товар";
          errBox.classList.remove("hidden");
          return;
        }
        $("new-product-sku").value = "";
        $("new-product-name").value = "";
        $("new-product-box").classList.add("hidden");
        showToast(`Создан товар «${result.payload.name}» (${result.payload.sku})`);
        const refresh = await fetchReport($("filter-from").value, $("filter-to").value, false);
        if (refresh.ok) {
          $("receipt-product").value = String(result.payload.id);
        }
      } finally {
        state.submitting.product = false;
        btn.disabled = false;
      }
    });

    // Submit Receipt
    $("form-receipt").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (state.submitting.receipt) return;
      const errBox = $("receipt-error");
      errBox.classList.add("hidden");
      const costStr = normalizeRublesInput($("receipt-cost").value);
      if (parseKopeksClient(costStr) === null) {
        errBox.textContent = "Введите корректную закупочную цену (не более 2 знаков после запятой).";
        errBox.classList.remove("hidden");
        return;
      }
      const submitBtn = $("btn-submit-receipt");
      state.submitting.receipt = true;
      submitBtn.disabled = true;
      try {
        const body = {
          product_id: Number($("receipt-product").value),
          receipt_date: $("receipt-date").value,
          quantity: Number($("receipt-qty").value),
          unit_cost: costStr,
          supplier_note: $("receipt-note").value.trim() || null,
        };
        const result = await requestJson("/api/receipts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!result.ok) {
          errBox.textContent = result.error || "Не удалось добавить поступление";
          errBox.classList.remove("hidden");
          return;
        }
        closeModal("modal-receipt");
        $("form-receipt").reset();
        const receiptId = result.payload.receipt.id;
        const refresh = await fetchReport($("filter-from").value, $("filter-to").value, false);
        if (refresh.ok) {
          showToast(`Поступление #${receiptId} добавлено · FIFO и остатки пересчитаны`);
        } else if (!refresh.aborted) {
          showToast(`Поступление #${receiptId} сохранено, но не удалось обновить отчёт — обновите страницу`, true);
        }
      } finally {
        state.submitting.receipt = false;
        submitBtn.disabled = false;
      }
    });

    // Sale dynamic hints & preview
    $("sale-product").addEventListener("change", updateSaleStockHint);
    ["sale-qty", "sale-price", "sale-commission", "sale-logistics", "sale-ads"].forEach((id) => {
      $(id).addEventListener("input", updateSalePreview);
    });

    // Submit Sale
    $("form-sale").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (state.submitting.sale) return;
      const errBox = $("sale-error");
      errBox.classList.add("hidden");
      const priceStr = normalizeRublesInput($("sale-price").value);
      const commStr = normalizeRublesInput($("sale-commission").value);
      const logStr = normalizeRublesInput($("sale-logistics").value);
      const adsStr = normalizeRublesInput($("sale-ads").value);
      for (const [label, val] of [
        ["Цена продажи", priceStr],
        ["Комиссия", commStr],
        ["Логистика", logStr],
        ["Реклама", adsStr],
      ]) {
        if (parseKopeksClient(val) === null) {
          errBox.textContent = `Некорректное значение в поле «${label}» (не более 2 знаков после запятой).`;
          errBox.classList.remove("hidden");
          return;
        }
      }
      const submitBtn = $("btn-submit-sale");
      state.submitting.sale = true;
      submitBtn.disabled = true;
      try {
        const body = {
          product_id: Number($("sale-product").value),
          marketplace_id: Number($("sale-marketplace").value),
          sale_date: $("sale-date").value,
          quantity: Number($("sale-qty").value),
          unit_price: priceStr,
          commission: commStr,
          logistics: logStr,
          ads: adsStr,
          comment: $("sale-comment").value.trim() || null,
        };
        const result = await requestJson("/api/sales", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!result.ok) {
          errBox.textContent = result.error || "Не удалось сохранить продажу";
          errBox.classList.remove("hidden");
          return;
        }
        closeModal("modal-sale");
        $("form-sale").reset();
        $("sale-commission").value = "0";
        $("sale-logistics").value = "0";
        $("sale-ads").value = "0";
        const { cogs_fmt, profit_fmt } = result.payload.sale;
        const refresh = await fetchReport($("filter-from").value, $("filter-to").value, false);
        if (refresh.ok) {
          showToast(`Продажа зафиксирована · FIFO: ${cogs_fmt} · Прибыль: ${profit_fmt}`);
        } else if (!refresh.aborted) {
          showToast(`Продажа сохранена (FIFO: ${cogs_fmt}), но не удалось обновить отчёт — обновите страницу`, true);
        }
      } finally {
        state.submitting.sale = false;
        submitBtn.disabled = false;
      }
    });

    // Reset demo data
    $("btn-reset-demo").addEventListener("click", async () => {
      if (state.submitting.reset) return;
      if (!window.confirm("Сбросить базу данных к исходному контрольному набору EXPIM?")) {
        return;
      }
      const btn = $("btn-reset-demo");
      state.submitting.reset = true;
      btn.disabled = true;
      try {
        const result = await requestJson("/api/reset", { method: "POST" });
        if (!result.ok) {
          showToast(result.error || "Ошибка сброса данных", true);
          return;
        }
        state.activeKpi = null;
        window.history.replaceState({}, "", "/");
        renderAll(result.payload);
        showToast("Восстановлен исходный контрольный набор данных EXPIM");
      } finally {
        state.submitting.reset = false;
        btn.disabled = false;
      }
    });
  }

  bindEvents();
  renderAll(state.report);
})();
