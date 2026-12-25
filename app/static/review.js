(() => {
  const photoDialog = document.getElementById("photo-dialog");
  const photoDetails = document.querySelector(".photo-details");
  const narrowScreen = window.matchMedia("(max-width: 900px)");
  if (photoDetails) {
    const keepPhotoVisible = () => {
      if (!narrowScreen.matches) photoDetails.open = true;
    };
    keepPhotoVisible();
    narrowScreen.addEventListener("change", keepPhotoVisible);

    document.querySelectorAll("[data-photo-stage]").forEach((stage) => {
      const image = stage.querySelector("[data-photo-image]");
      const controls = stage.parentElement.querySelector(".photo-controls") || stage.nextElementSibling;
      const range = controls.querySelector("[data-zoom-range]");
      const setZoom = (value) => {
        const scale = Math.max(Number(range.min), Math.min(Number(range.max), Number(value)));
        range.value = scale.toFixed(1);
        if (scale === 1) {
          image.style.width = "";
          image.style.maxWidth = "";
          image.style.maxHeight = "";
        } else {
          image.style.width = `${scale * 100}%`;
          image.style.maxWidth = "none";
          image.style.maxHeight = "none";
        }
        stage.dataset.zoom = String(scale);
      };
      range.addEventListener("input", () => setZoom(range.value));
      controls.querySelectorAll("[data-zoom-step]").forEach((button) => {
        button.addEventListener("click", () => setZoom(Number(range.value) + Number(button.dataset.zoomStep)));
      });
      controls.querySelector("[data-zoom-reset]").addEventListener("click", () => {
        setZoom(1);
        stage.scrollTo({ left: 0, top: 0 });
      });
      let dragStart;
      let dragged = false;
      stage.addEventListener("pointerdown", (event) => {
        if (event.target !== image || stage.dataset.zoom === "1") return;
        dragStart = { x: event.clientX, y: event.clientY, left: stage.scrollLeft, top: stage.scrollTop };
        dragged = false;
        stage.setPointerCapture(event.pointerId);
      });
      stage.addEventListener("pointermove", (event) => {
        if (!dragStart) return;
        const dx = event.clientX - dragStart.x;
        const dy = event.clientY - dragStart.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) dragged = true;
        stage.scrollLeft = dragStart.left - dx;
        stage.scrollTop = dragStart.top - dy;
      });
      const endDrag = () => { dragStart = null; };
      stage.addEventListener("pointerup", endDrag);
      stage.addEventListener("pointercancel", endDrag);
      image.addEventListener("click", () => {
        if (dragged) {
          dragged = false;
          return;
        }
        if (photoDialog && !photoDialog.open) photoDialog.showModal();
      });
      setZoom(range.value);
    });
    document.querySelector("[data-open-photo]")?.addEventListener("click", () => photoDialog?.showModal());
  }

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
    input.classList.toggle("ai-highlight", Boolean(aiValue) && input.value === aiValue);
  };
  form.querySelectorAll("input[data-ai-value]").forEach((input) => {
    input.addEventListener("input", () => highlight(input));
  });

  const attachPicker = (picker) => {
    const input = picker.querySelector("input:not([type=hidden])");
    const options = picker.querySelector(".catalog-options");
    const createButton = picker.querySelector(".quick-create");
    const feedback = picker.querySelector(".catalog-feedback");
    const kind = picker.dataset.kind;
    const hiddenId = kind === "suppliers"
      ? document.getElementById("supplier-id")
      : picker.closest(".line-row").querySelector('input[name="line_product_id"]');
    let timer;

    const select = (item, message = `Đã chọn ${item.label}.`) => {
      input.value = item.label;
      hiddenId.value = item.id;
      options.hidden = true;
      createButton.hidden = true;
      feedback.textContent = message;
      feedback.dataset.state = "success";
      highlight(input);
    };

    input.addEventListener("input", () => {
      hiddenId.value = "";
      feedback.textContent = "";
      delete feedback.dataset.state;
      createButton.hidden = !input.value.trim();
      window.clearTimeout(timer);
      timer = window.setTimeout(async () => {
        if (!input.value.trim()) {
          options.hidden = true;
          return;
        }
        try {
          const response = await fetch(`/api/${kind}?q=${encodeURIComponent(input.value)}`, {
            headers: { Accept: "application/json" },
          });
          if (!response.ok) throw new Error("Không tải được danh mục. Bạn vẫn có thể tạo mới.");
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
          createButton.hidden = matches.some((item) => item.label.toLocaleLowerCase() === input.value.trim().toLocaleLowerCase());
        } catch (error) {
          options.hidden = true;
          createButton.hidden = false;
          feedback.textContent = error.message || "Không tải được danh mục. Bạn vẫn có thể tạo mới.";
          feedback.dataset.state = "error";
        }
      }, 140);
    });

    createButton.addEventListener("click", async () => {
      feedback.textContent = kind === "suppliers" ? "Đang tạo nhà cung cấp…" : "Đang tạo sản phẩm…";
      feedback.dataset.state = "pending";
      createButton.disabled = true;
      let body;
      if (kind === "suppliers") {
        body = { name: input.value.trim() };
      } else {
        const row = picker.closest(".line-row");
        let ai = {};
        try { ai = JSON.parse(row.querySelector('input[name="line_ai_json"]').value || "{}"); } catch (_error) { /* Use visible values below. */ }
        const printedName = row.querySelector('input[name="line_printed_name"]').value.trim();
        const printedUnit = row.querySelector('input[name="line_printed_unit"]').value.trim();
        const savedUnit = row.querySelector('input[name="line_product_unit"]').value.trim();
        body = {
          name: input.value.trim() || printedName || (typeof ai.name === "string" ? ai.name.trim() : ""),
          unit: printedUnit || savedUnit || (typeof ai.unit === "string" ? ai.unit.trim() : ""),
        };
      }
      if (!body.name || (kind === "products" && !body.unit)) {
        feedback.textContent = !body.name
          ? (kind === "products" ? "Thiếu tên sản phẩm. Nhập tên vào ô Sản phẩm." : "Nhập tên nhà cung cấp.")
          : "Thiếu đơn vị tính. Nhập đơn vị vào ô Đơn vị in.";
        feedback.dataset.state = "error";
        createButton.disabled = false;
        return;
      }
      try {
        const response = await fetch(`/api/${kind}`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify(body),
        });
        let result = {};
        try { result = await response.json(); } catch (_error) { /* Use a readable fallback below. */ }
        if (!response.ok) throw new Error(result.detail || "Không tạo được mục mới. Thử lại.");
        select(result, `Đã tạo hoặc tìm thấy và chọn ${result.label}.`);
      } catch (error) {
        feedback.textContent = error.message || "Không kết nối được. Kiểm tra mạng rồi thử lại.";
        feedback.dataset.state = "error";
      } finally {
        createButton.disabled = false;
      }
    });

    if (!hiddenId.value && input.value.trim()) {
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
  };

  const renumberLines = () => {
    form.querySelectorAll(".line-row").forEach((row, index) => {
      row.querySelector(".line-number").textContent = `Dòng ${index + 1}`;
      const removeButton = row.querySelector(".remove-line");
      removeButton.setAttribute("aria-label", `Xóa dòng ${index + 1}`);
      removeButton.title = `Xóa dòng ${index + 1}`;
      row.querySelectorAll(".field").forEach((field) => {
        const input = field.querySelector("input:not([type=hidden])");
        input.id = `line-${index}-${input.name.replace("line_", "")}`;
        field.querySelector("label").htmlFor = input.id;
      });
    });
  };

  const clearLine = (row) => {
    row.querySelectorAll("input").forEach((input) => {
      input.value = "";
      input.removeAttribute("value");
      input.classList.remove("ai-highlight");
      delete input.dataset.aiValue;
      delete input.dataset.autoValue;
    });
    row.querySelectorAll("small").forEach((node) => node.remove());
    row.querySelectorAll(".catalog-options").forEach((node) => { node.replaceChildren(); node.hidden = true; });
    row.querySelectorAll(".quick-create").forEach((node) => { node.hidden = true; });
    row.querySelectorAll(".catalog-feedback").forEach((node) => { node.textContent = ""; delete node.dataset.state; });
  };

  const attachLine = (row) => {
    row.querySelectorAll(".catalog-picker").forEach(attachPicker);
    row.querySelectorAll("input[data-ai-value]").forEach((input) => {
      input.addEventListener("input", () => highlight(input));
    });
    row.querySelector(".remove-line").addEventListener("click", () => {
      const rows = form.querySelectorAll(".line-row");
      if (rows.length === 1) {
        clearLine(row);
        updateTotals();
      } else {
        row.remove();
        renumberLines();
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
    clearLine(row);
    document.getElementById("lines-list").append(row);
    renumberLines();
    attachLine(row);
    updateTotals();
  });
})();
