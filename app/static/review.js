(() => {
  const form = document.getElementById("review-form");
  if (!form) return;

  const formatMoney = (amount) => amount.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const parseMoney = (value) => {
    const normalized = value.trim().replace(/\s*(?:đ|vnd)$/i, "").replace(/[., ]/g, "");
    return /^\d+$/.test(normalized) ? BigInt(normalized) : null;
  };
  const scaledQuantity = (value) => {
    const match = value.trim().match(/^(\d+)(?:[.,](\d{1,4}))?$/);
    if (!match) return null;
    return BigInt(match[1]) * 10000n + BigInt((match[2] || "").padEnd(4, "0") || "0");
  };

  const highlight = (input) => {
    const aiValue = input.dataset.aiValue;
    input.classList.toggle("ai-highlight", aiValue !== undefined && input.value === aiValue);
  };
  form.querySelectorAll("input[data-ai-value]").forEach((input) => {
    input.addEventListener("input", () => highlight(input));
  });

  const attachPicker = (picker) => {
    const input = picker.querySelector("input:not([type=hidden])");
    const options = picker.querySelector(".catalog-options");
    const createButton = picker.querySelector(".quick-create");
    const kind = picker.dataset.kind;
    const hiddenId = kind === "suppliers"
      ? document.getElementById("supplier-id")
      : picker.closest(".line-row").querySelector('input[name="line_product_id"]');
    let timer;

    const select = (item) => {
      input.value = item.label;
      hiddenId.value = item.id;
      options.hidden = true;
      createButton.hidden = true;
      highlight(input);
    };

    input.addEventListener("input", () => {
      hiddenId.value = "";
      createButton.hidden = true;
      window.clearTimeout(timer);
      timer = window.setTimeout(async () => {
        if (!input.value.trim()) {
          options.hidden = true;
          return;
        }
        const response = await fetch(`/api/${kind}?q=${encodeURIComponent(input.value)}`, {
          headers: { Accept: "application/json" },
        });
        if (!response.ok) return;
        const matches = await response.json();
        options.replaceChildren();
        for (const item of matches) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = item.label;
          button.addEventListener("click", () => select(item));
          options.append(button);
        }
        options.hidden = matches.length === 0;
        createButton.hidden = matches.some((item) => item.label.toLocaleLowerCase().startsWith(input.value.trim().toLocaleLowerCase()));
      }, 140);
    });

    createButton.addEventListener("click", async () => {
      const body = kind === "suppliers"
        ? { name: input.value }
        : {
            name: input.value,
            unit: picker.closest(".line-row").querySelector('input[name="line_printed_unit"]').value,
          };
      const response = await fetch(`/api/${kind}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        input.setCustomValidity(kind === "suppliers" ? "Không thể tạo nhà cung cấp." : "Nhập đơn vị in trước khi tạo sản phẩm.");
        input.reportValidity();
        input.setCustomValidity("");
        return;
      }
      select(await response.json());
    });
  };

  const attachLine = (row) => {
    row.querySelectorAll(".catalog-picker").forEach(attachPicker);
    row.querySelectorAll("input[data-ai-value]").forEach((input) => {
      input.addEventListener("input", () => highlight(input));
    });
    row.querySelector(".remove-line").addEventListener("click", () => {
      const rows = form.querySelectorAll(".line-row");
      if (rows.length === 1) {
        row.querySelectorAll("input:not([type=hidden])").forEach((input) => { input.value = ""; });
        row.querySelectorAll('input[type="hidden"]').forEach((input) => { input.value = ""; });
        updateTotals();
      } else {
        row.remove();
        updateTotals();
      }
    });
    row.querySelectorAll('input[name="line_quantity"], input[name="line_unit_price"], input[name="line_amount"]').forEach((input) => {
      input.addEventListener("input", () => {
        const line = input.closest(".line-row");
        const amount = line.querySelector('input[name="line_amount"]');
        if (input.name !== "line_amount") {
          const quantity = scaledQuantity(line.querySelector('input[name="line_quantity"]').value);
          const price = parseMoney(line.querySelector('input[name="line_unit_price"]').value);
          const canCalculate = quantity !== null && price !== null;
          if (canCalculate && (!amount.value || amount.value === amount.dataset.autoValue)) {
            const product = quantity * price;
            const rounded = (product + 5000n) / 10000n;
            amount.value = rounded.toString();
            amount.dataset.autoValue = amount.value;
            highlight(amount);
          } else if (!canCalculate && amount.value === amount.dataset.autoValue) {
            amount.value = "";
            delete amount.dataset.autoValue;
          }
        } else {
          delete amount.dataset.autoValue;
        }
        updateTotals();
      });
    });
  };

  const updateTotals = () => {
    let total = 0n;
    form.querySelectorAll('input[name="line_amount"]').forEach((input) => {
      const amount = parseMoney(input.value);
      if (amount !== null) total += amount;
    });
    document.getElementById("line-total").textContent = `${formatMoney(total)} đ`;
    const printedTotal = parseMoney(form.querySelector('[name="printed_total"]').value);
    document.getElementById("live-total-warning").hidden = printedTotal === null || printedTotal === total;
  };

  form.querySelectorAll(".line-row").forEach(attachLine);
  form.querySelectorAll(".catalog-picker[data-kind=suppliers]").forEach(attachPicker);
  form.querySelector('[name="printed_total"]').addEventListener("input", updateTotals);
  form.querySelectorAll('input[name="line_quantity"]').forEach((input) => {
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  updateTotals();

  document.getElementById("add-line").addEventListener("click", () => {
    const template = form.querySelector(".line-row");
    const row = template.cloneNode(true);
    row.querySelector("legend").textContent = `Dòng ${form.querySelectorAll(".line-row").length + 1}`;
    row.querySelectorAll("input").forEach((input) => {
      input.value = "";
      input.classList.remove("ai-highlight");
      delete input.dataset.aiValue;
      delete input.dataset.autoValue;
    });
    row.querySelectorAll(".catalog-options").forEach((node) => { node.replaceChildren(); node.hidden = true; });
    row.querySelectorAll(".quick-create").forEach((node) => { node.hidden = true; });
    document.getElementById("lines-list").append(row);
    attachLine(row);
  });
})();
