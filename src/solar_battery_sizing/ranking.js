// Drives the ranking table that `ranking.py` writes: it only filters, sorts and
// shows the figures it is given.
(() => {
  const { columns, rows, rankedBy } = JSON.parse(
    document.getElementById("ranking-data").textContent,
  );
  const byKey = new Map(columns.map((column) => [column.key, column]));
  const element = (id) => document.getElementById(`ranking-${id}`);
  const by = element("by");
  const order = element("order");
  const limits = element("limits");
  const table = document.querySelector(".ranking table");

  const make = (tag, text) => {
    const made = document.createElement(tag);
    made.textContent = text;
    return made;
  };

  const metricOptions = () =>
    columns.map((column) => new Option(column.title, column.key));

  const shown = (column, value) => {
    if (value === null) return column.missing;
    if (column.decimals === undefined) return String(value);
    const number = Math.abs(value).toLocaleString("en-GB", {
      minimumFractionDigits: column.decimals,
      maximumFractionDigits: column.decimals,
    });
    // No minus sign on what rounds to nothing.
    const sign = value < 0 && /[1-9]/.test(number) ? "−" : "";
    return column.unit === "£" ? `${sign}£${number}` : `${sign}${number}`;
  };

  const useBetterOrder = () => {
    order.value = byKey.get(by.value).lowerIsBetter ? "ascending" : "descending";
  };

  const heldLimits = () =>
    [...limits.children].flatMap((limit) => {
      const [held, comparison] = limit.querySelectorAll("select");
      const { value } = limit.querySelector("input");
      limit.querySelector(".ranking-unit").textContent = byKey.get(held.value).unit;
      return value === ""
        ? []
        : [{ key: held.value, atMost: comparison.value === "at most", value: Number(value) }];
    });

  const meets = (row, { key, atMost, value }) =>
    row[key] !== null && (atMost ? row[key] <= value : row[key] >= value);

  const draw = () => {
    const key = by.value;
    const direction = order.value === "ascending" ? 1 : -1;
    const held = heldLimits();
    const matching = rows.filter((row) => held.every((limit) => meets(row, limit)));
    matching.sort((a, b) => {
      // A size with no value is last in either order.
      const missing = (a[key] === null) - (b[key] === null);
      return (
        missing ||
        direction * (a[key] - b[key]) ||
        a.capital_cost_gbp - b.capital_cost_gbp
      );
    });

    // The ranked figure goes beside the sizes, where it is in view on any screen.
    const [solar, battery, ...metrics] = columns;
    const ranked = byKey.get(key);
    const listed = [...new Set([solar, battery, ranked, ...metrics])];

    const headers = document.createElement("tr");
    for (const column of listed) {
      const header = make("th", `${column.title} (${column.unit})`);
      header.scope = "col";
      header.classList.toggle("ranked", column.key === key);
      headers.append(header);
    }
    table.tHead.replaceChildren(headers);
    table.tBodies[0].replaceChildren(
      ...matching.slice(0, Number(element("count").value)).map((row) => {
        const line = document.createElement("tr");
        for (const column of listed) {
          const cell = make("td", shown(column, row[column.key]));
          cell.classList.toggle("ranked", column.key === key);
          line.append(cell);
        }
        return line;
      }),
    );
    element("matches").textContent = matching.length
      ? `${matching.length} of ${rows.length} sizes meet the limits`
      : "No size meets the limits";
  };

  const addLimit = (key) => {
    const limit = document.createElement("div");
    limit.setAttribute("role", "group");
    limit.setAttribute("aria-label", "Limit");
    const held = document.createElement("select");
    held.setAttribute("aria-label", "Held");
    held.append(...metricOptions());
    held.value = key;
    const comparison = document.createElement("select");
    comparison.setAttribute("aria-label", "Comparison");
    comparison.append(new Option("at most"), new Option("at least"));
    const value = document.createElement("input");
    value.type = "number";
    value.step = "any";
    value.setAttribute("aria-label", "Value");
    const unit = make("span", "");
    unit.className = "ranking-unit";
    const remove = make("button", "Remove");
    remove.type = "button";
    remove.setAttribute("aria-label", "Remove limit");
    remove.addEventListener("click", () => {
      limit.remove();
      draw();
    });
    limit.append(held, comparison, value, unit, remove);
    limits.append(limit);
    draw();
  };

  by.append(...metricOptions());
  by.value = rankedBy;
  useBetterOrder();
  by.addEventListener("change", useBetterOrder);
  element("add").addEventListener("click", () => addLimit("capital_cost_gbp"));
  // After the listener above, so that a new choice is drawn in its better order.
  const ranking = document.querySelector(".ranking");
  ranking.addEventListener("input", draw);
  ranking.addEventListener("change", draw);
  // One blank limit to start from, which does nothing until a value is typed.
  addLimit("capital_cost_gbp");
})();
