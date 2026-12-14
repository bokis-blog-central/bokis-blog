const HEX_COLOR = /^#?[0-9a-f]{6}$/i;

document.addEventListener("click", (event) => {
  const cancel = event.target.closest("[data-close-details]");
  if (!cancel) return;
  const details = cancel.closest("details");
  if (!details) return;
  details.querySelector("form")?.reset();
  details.open = false;
});
const CROSSWORD_CELL_CHARACTERS = /[^A-ZΑ-ΡΣ-ΩΆΈΉΊΌΎΏΪΫ#]/gu;

function normalizeCrosswordCell(value) {
  return value.normalize("NFC").toUpperCase()
    .replace(/Ι\u0308\u0301/gu, "Ϊ")
    .replace(/Υ\u0308\u0301/gu, "Ϋ")
    .replace(CROSSWORD_CELL_CHARACTERS, "")
    .slice(-1);
}

function normalizedColor(value) {
  const color = value.trim();
  if (!HEX_COLOR.test(color)) return null;
  return (color.startsWith("#") ? color : `#${color}`).toUpperCase();
}

function updateColorPreview(form) {
  const preview = form.querySelector("[data-color-preview]");
  if (!preview) return;

  const styleMap = {
    background_color: "--preview-background",
    profile_bg: "--preview-background",
    text_color: "--preview-body",
    profile_text: "--preview-text",
    title_color: "--preview-title",
    accent_color: "--preview-accent",
    surface_color: "--preview-surface",
    button_text_color: "--preview-button-text",
  };

  Object.entries(styleMap).forEach(([fieldName, property]) => {
    const input = form.elements.namedItem(fieldName);
    const color = input && normalizedColor(input.value);
    if (color) preview.style.setProperty(property, color);
  });

  const title = form.querySelector("[data-preview-title]");
  const titleInput = form.elements.namedItem("title");
  const usernameInput = form.elements.namedItem("username");
  if (title && titleInput) title.textContent = titleInput.value || "Your post title";
  if (title && usernameInput) title.textContent = usernameInput.value || "Your profile";

  const body = form.querySelector("[data-preview-body]");
  const bodyInput = form.elements.namedItem("body");
  const bioInput = form.elements.namedItem("bio");
  if (body && bodyInput && body.hasAttribute("data-post-preview")) renderPostPreview(body, bodyInput.value);
  else if (body && bodyInput) body.textContent = bodyInput.value || "Your post body will use the selected body color.";
  if (body && bioInput) body.textContent = bioInput.value || "Your profile bio will appear here.";
}

function initializeColorControls() {
  document.querySelectorAll("[data-color-hex]").forEach((hexInput) => {
    const control = hexInput.closest(".color-control");
    const picker = control && control.querySelector("[data-color-wheel]");
    const form = hexInput.form;
    if (!picker || !form) return;

    const syncFromHex = () => {
      const color = normalizedColor(hexInput.value);
      if (!color) {
        hexInput.setCustomValidity("Enter a six-digit hex color.");
        return;
      }
      hexInput.setCustomValidity("");
      picker.value = color;
      updateColorPreview(form);
    };

    hexInput.addEventListener("input", syncFromHex);
    hexInput.addEventListener("blur", () => {
      const color = normalizedColor(hexInput.value);
      if (color) hexInput.value = color;
    });
    picker.addEventListener("input", () => {
      hexInput.value = picker.value.toUpperCase();
      hexInput.setCustomValidity("");
      updateColorPreview(form);
    });
    syncFromHex();
  });

  document.querySelectorAll("[data-color-preview]").forEach((preview) => {
    const form = preview.closest("form");
    if (!form) return;
    form.addEventListener("input", () => updateColorPreview(form));
    updateColorPreview(form);
  });
}

function initializeColorTemplates() {
  const form = document.querySelector("[data-color-templates]");
  if (!form) return;
  const key = `boki-color-templates-${form.dataset.colorTemplates}`;
  const names = ["title_color", "text_color", "background_color", "accent_color", "surface_color", "button_text_color"];
  const list = form.querySelector("[data-template-list]");
  const nameInput = form.querySelector("[data-template-name]");
  const status = form.querySelector("[data-template-status]");
  let templates;
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "{}");
    if (!saved || typeof saved !== "object" || Array.isArray(saved)) throw new Error("Invalid saved templates.");
    templates = Object.assign(Object.create(null), saved);
  } catch (error) {
    status.textContent = "Could not read saved templates from this browser.";
    return;
  }
  const refresh = (selected = "") => {
    list.replaceChildren(new Option("Select a template", ""));
    Object.keys(templates).sort().forEach((name) => list.add(new Option(name, name)));
    list.value = selected;
  };
  const persist = () => {
    try {
      localStorage.setItem(key, JSON.stringify(templates));
      return true;
    } catch (error) {
      status.textContent = "Could not save templates in this browser.";
      return false;
    }
  };
  form.querySelector("[data-template-save]").addEventListener("click", () => {
    const name = nameInput.value.trim();
    if (!name || name.length > 60) {
      status.textContent = "Enter a template name of up to 60 characters.";
      return;
    }
    const colors = {};
    for (const field of names) {
      const color = normalizedColor(form.elements.namedItem(field).value);
      if (!color) {
        status.textContent = "Enter valid colors before saving.";
        return;
      }
      colors[field] = color;
    }
    templates[name] = colors;
    if (persist()) {
      refresh(name);
      status.textContent = "Template saved.";
    }
  });
  form.querySelector("[data-template-load]").addEventListener("click", () => {
    const colors = templates[list.value];
    if (!colors || !names.every((field) => typeof colors[field] === "string" && normalizedColor(colors[field]))) {
      status.textContent = "Select a valid template.";
      return;
    }
    names.forEach((field) => {
      const input = form.elements.namedItem(field);
      input.value = colors[field];
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    nameInput.value = list.value;
    status.textContent = "Template applied.";
  });
  form.querySelector("[data-template-delete]").addEventListener("click", () => {
    if (!list.value) {
      status.textContent = "Select a template to delete.";
      return;
    }
    delete templates[list.value];
    if (persist()) {
      refresh();
      status.textContent = "Template deleted.";
    }
  });
  refresh();
}

function initializeAvatarCrop() {
  const form = document.querySelector(".avatar-framing")?.closest("form");
  if (!form) return;

  const imageInput = form.querySelector("#avatar");
  const preview = form.querySelector("#avatar-crop-image");
  const placeholder = form.querySelector("[data-avatar-crop-placeholder]");
  const horizontal = form.querySelector("[data-avatar-position-x]");
  const vertical = form.querySelector("[data-avatar-position-y]");
  if (!imageInput || !preview || !placeholder || !horizontal || !vertical) return;

  let previewUrl = null;
  const updatePosition = () => {
    preview.style.objectPosition = `${horizontal.value}% ${vertical.value}%`;
  };

  horizontal.addEventListener("input", updatePosition);
  vertical.addEventListener("input", updatePosition);
  imageInput.addEventListener("change", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const [file] = imageInput.files;
    if (!file) return;
    previewUrl = URL.createObjectURL(file);
    preview.src = previewUrl;
    preview.hidden = false;
    placeholder.hidden = true;
    updatePosition();
  });

  updatePosition();
}

function crosswordEntryList(grid) {
  const acrossEntries = [];
  const downEntries = [];
  for (let row = 0; row < 15; row += 1) {
    for (let col = 0; col < 15; col += 1) {
      const index = row * 15 + col;
      if (grid[index] === "#") continue;
      const acrossStart = col === 0 || grid[index - 1] === "#";
      if (acrossStart) {
        let acrossLength = 0;
        while (col + acrossLength < 15 && grid[index + acrossLength] !== "#") {
          acrossLength += 1;
        }
        if (acrossLength >= 2) {
          acrossEntries.push({
            key: `A-${row}-${col}`,
            number: acrossEntries.length + 1,
            direction: "across",
            row,
            col,
            length: acrossLength,
          });
        }
      }
    }
  }
  for (let col = 0; col < 15; col += 1) {
    for (let row = 0; row < 15; row += 1) {
      const index = row * 15 + col;
      if (grid[index] === "#" || (row > 0 && grid[index - 15] !== "#")) continue;
      let downLength = 0;
      while (row + downLength < 15 && grid[index + downLength * 15] !== "#") {
        downLength += 1;
      }
      if (downLength >= 2) {
        downEntries.push({
          key: `D-${row}-${col}`,
          number: downEntries.length + 1,
          direction: "down",
          row,
          col,
          length: downLength,
        });
      }
    }
  }
  return [...acrossEntries, ...downEntries];
}

function initializeAdminCrossword() {
  document.querySelectorAll("[data-admin-crossword-form]").forEach(initializeAdminCrosswordForm);
}

function initializeAdminCrosswordForm(form) {
  const cells = Array.from(form.querySelectorAll("[data-admin-crossword-cell]"));
  const gridInput = form.querySelector("[data-crossword-solution]");
  const cluesInput = form.querySelector("[data-crossword-clues]");
  const alternateInput = form.querySelector("[data-crossword-alternate-clues]");
  const acrossContainer = form.querySelector("[data-admin-across-clues]");
  const downContainer = form.querySelector("[data-admin-down-clues]");
  const scatterContainer = form.querySelector("[data-admin-scatter-clues]");
  const addScatter = form.querySelector("[data-add-scatter]");
  if (cells.length !== 225 || !gridInput || !cluesInput || !alternateInput || !acrossContainer || !downContainer || !scatterContainer || !addScatter) return;

  let clues = {};
  let alternateClues = {};
  try {
    clues = JSON.parse(cluesInput.value || "{}");
    alternateClues = JSON.parse(alternateInput.value || "{}");
  } catch {
    clues = {};
  }
  const scatterKeys = Object.keys(clues).filter((key) => /^S-[1-9]\d*$/.test(key))
    .sort((a, b) => Number(a.slice(2)) - Number(b.slice(2)));
  let nextScatterId = Math.max(0, ...scatterKeys.map((key) => Number(key.slice(2)))) + 1;
  const numberScatterHints = () => {
    scatterContainer.querySelectorAll("[data-scatter-row]").forEach((row, index) => {
      row.querySelector("[data-scatter-number]").textContent = `${index + 1}. `;
      row.querySelector("[data-crossword-scatter]").setAttribute("aria-label", `Scatter hint ${index + 1}`);
      row.querySelector("button").setAttribute("aria-label", `Remove scatter hint ${index + 1}`);
    });
  };
  const addScatterHint = (key, value) => {
    const row = document.createElement("div");
    row.className = "crossword-clue-field";
    row.dataset.scatterRow = "";
    const label = document.createElement("label");
    const number = document.createElement("span");
    number.dataset.scatterNumber = "";
    const input = document.createElement("input");
    input.type = "text";
    input.required = true;
    input.maxLength = 2000;
    input.placeholder = "Scatter hint and ~!scat cells";
    input.value = value;
    input.dataset.crosswordScatter = key;
    label.append(number, input);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button secondary";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => {
      row.remove();
      numberScatterHints();
      applyConnections(crosswordEntryList(currentGrid()));
    });
    row.append(label, remove);
    scatterContainer.append(row);
    numberScatterHints();
    return input;
  };

  const currentGrid = () => cells
    .map((cell) => normalizeCrosswordCell(cell.value) || " ")
    .join("");
  const currentHints = () => {
    const existingHints = {};
    form.querySelectorAll("[data-crossword-clue]").forEach((input) => {
      existingHints[input.dataset.crosswordClue] = input.value;
    });
    return { ...clues, ...existingHints };
  };
  const updateGrid = () => {
    cells.forEach((cell) => {
      cell.value = normalizeCrosswordCell(cell.value);
      cell.classList.toggle("is-blocked", cell.value === "#");
    });
    const grid = currentGrid();
    const hints = currentHints();
    const entries = crosswordEntryList(grid);
    acrossContainer.replaceChildren();
    downContainer.replaceChildren();
    form.querySelectorAll("[data-admin-crossword-number]").forEach((number) => number.remove());
    entries.forEach((entry) => {
      const label = document.createElement("label");
      label.className = "crossword-clue-field";
      label.htmlFor = `clue-${entry.key}`;
      label.dataset.entryKey = entry.key;
      label.textContent = `${entry.number}. (${entry.length}) `;
      const input = document.createElement("input");
      input.id = `clue-${entry.key}`;
      input.type = "text";
      input.maxLength = 200;
      input.required = true;
      input.placeholder = `Hint for ${entry.number}`;
      input.value = hints[entry.key] ?? "";
      input.dataset.crosswordClue = entry.key;
      label.append(input);
      (entry.direction === "across" ? acrossContainer : downContainer).append(label);
    });
    gridInput.value = Array.from({ length: 15 }, (_, row) =>
      grid.slice(row * 15, (row + 1) * 15),
    ).join("\n");
    applyConnections(entries);
  };

  // Connected answers have no grid number, but may connect onward.
  const applyConnections = (entries) => {
    const referenced = new Set();
    form.querySelectorAll("[data-crossword-clue]").forEach((input) => {
      for (const [, letter, number] of input.value.matchAll(/~!conn([AD])(\d+)/g)) {
        referenced.add(`${letter}${Number(number)}`);
      }
    });
    form.querySelectorAll("[data-admin-crossword-number]").forEach((number) => number.remove());
    cells.forEach((cell) => cell.classList.remove("is-connected"));
    cells.forEach((cell) => cell.classList.remove("is-scatter"));
    scatterContainer.querySelectorAll("[data-crossword-scatter]").forEach((input) => {
      for (const match of input.value.matchAll(/~!scat((?:\(\d+,\d+\))+)/g)) {
        for (const cell of match[1].matchAll(/\((\d+),(\d+)\)/g)) {
          const row = Number(cell[1]), col = Number(cell[2]);
          if (row >= 1 && row <= 15 && col >= 1 && col <= 15) {
            cells[(row - 1) * 15 + col - 1].classList.add("is-scatter");
          }
        }
      }
    });
    const startNumbers = new Map();
    entries.forEach((entry) => {
      const code = `${entry.direction === "across" ? "A" : "D"}${entry.number}`;
      const hidden = referenced.has(code);
      const input = form.querySelector(`[data-crossword-clue="${entry.key}"]`);
      const owns = input && /~!conn[AD]\d+/.test(input.value);
      if (hidden || owns) {
        const step = entry.direction === "across" ? 1 : 15;
        for (let n = 0; n < entry.length; n += 1) {
          cells[entry.row * 15 + entry.col + n * step]?.classList.add("is-connected");
        }
      }
      if (input) {
        input.required = !hidden;
        input.closest("label").hidden = false;
        input.placeholder = hidden ? "Optional: connect onward with ~!conn..." : `Hint for ${entry.number}`;
      }
      if (hidden) return;
      const cellIndex = entry.row * 15 + entry.col;
      const numbers = startNumbers.get(cellIndex) ?? [];
      numbers.push(String(entry.number));
      startNumbers.set(cellIndex, numbers);
    });
    startNumbers.forEach((numbers, index) => {
      const square = form.querySelector(`[data-admin-crossword-square="${index}"]`);
      if (!square) return;
      const number = document.createElement("small");
      number.className = "admin-crossword-number";
      number.dataset.adminCrosswordNumber = "";
      number.textContent = numbers.join("/");
      square.append(number);
    });
  };

  cells.forEach((cell) => {
    cell.addEventListener("focus", () => cell.select());
    cell.addEventListener("input", () => {
      cell.value = normalizeCrosswordCell(cell.value);
      updateGrid();
    });
  });
  form.addEventListener("input", (event) => {
    if (event.target.matches?.("[data-crossword-clue], [data-crossword-scatter]")) {
      applyConnections(crosswordEntryList(currentGrid()));
    }
  });
  form.addEventListener("submit", () => {
    const hints = Object.fromEntries(
      Array.from(form.querySelectorAll("[data-crossword-clue]"))
        .map((input) => [input.dataset.crosswordClue, input.closest("label").hidden ? "" : input.value]),
    );
    scatterContainer.querySelectorAll("[data-crossword-scatter]").forEach((input) => {
      hints[input.dataset.crosswordScatter] = input.value.trim();
    });
    cluesInput.value = JSON.stringify(hints);
    alternateInput.value = JSON.stringify(Object.fromEntries(
      Object.entries(alternateClues).filter(([key]) => Object.prototype.hasOwnProperty.call(hints, key)),
    ));
    const grid = currentGrid();
    gridInput.value = Array.from({ length: 15 }, (_, row) =>
      grid.slice(row * 15, (row + 1) * 15),
    ).join("\n");
  });
  scatterKeys.forEach((key) => addScatterHint(key, clues[key]));
  addScatter.addEventListener("click", () => {
    addScatterHint(`S-${nextScatterId++}`, "").focus();
  });
  updateGrid();

  const resetForm = document.querySelector(".crossword-reset-form");
  resetForm?.addEventListener("submit", () => {
    cells.forEach((cell) => {
      cell.value = "#";
    });
    updateGrid();
  });
}

function initializeCrosswordSolver() {
  const clueEntries = Array.from(document.querySelectorAll("[data-crossword-entry]"));
  if (clueEntries.length) {
    const orderedEntries = {
      across: clueEntries.filter((entry) => entry.dataset.direction === "across")
        .sort((a, b) => Number(a.dataset.row) - Number(b.dataset.row)
          || Number(a.dataset.col) - Number(b.dataset.col)),
      down: clueEntries.filter((entry) => entry.dataset.direction === "down")
        .sort((a, b) => Number(a.dataset.col) - Number(b.dataset.col)
          || Number(a.dataset.row) - Number(b.dataset.row)),
    };
    const starts = new Map();
    Object.entries(orderedEntries).forEach(([direction, entries]) => {
      let number = 0;
      entries.forEach((entry) => {
        if (entry.hidden) return;
        number += 1;
        const numberElement = entry.querySelector(".crossword-clue-number");
        if (numberElement) numberElement.textContent = `${number}.`;
        const key = `${Number(entry.dataset.row) + 1},${Number(entry.dataset.col) + 1}`;
        starts.set(key, [...(starts.get(key) ?? []), `${direction} ${number}`]);
      });
      entries.forEach((entry) => entry.parentElement.append(entry));
    });
    document.querySelectorAll("[data-crossword-square]").forEach((square) => {
      const key = `${square.dataset.row},${square.dataset.col}`;
      const labels = starts.get(key) ?? [];
      square.setAttribute(
        "aria-label",
        `Row ${square.dataset.row}, column ${square.dataset.col}`
          + (labels.length ? `: ${labels.join(", ")}` : ""),
      );
    });
  }

  const cells = Array.from(document.querySelectorAll("[data-crossword-cell]"));
  const board = document.querySelector("[data-crossword-board]");
  const progressUrl = board?.dataset.progressUrl;
  localStorage.removeItem("boki-crossword-answers");

  // Answers are stored on the user's account, so they follow them across devices.
  if (progressUrl && board.dataset.savedAnswers) {
    try {
      const answers = JSON.parse(board.dataset.savedAnswers);
      cells.forEach((cell) => {
        const answer = answers[Number(cell.dataset.crosswordCell)];
        if (answer) cell.value = answer;
      });
    } catch {
      // Ignore malformed saved answers
    }
  }

  let saveTimer = null;
  let pendingSave = Promise.resolve();
  const saveProgress = () => {
    if (!progressUrl) return;
    const answers = {};
    cells.forEach((c) => {
      if (c.value) answers[Number(c.dataset.crosswordCell)] = c.value;
    });
    pendingSave = pendingSave.catch(() => {}).then(async () => {
      const response = await fetch(progressUrl, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        credentials: "same-origin",
        keepalive: true,
        body: new URLSearchParams({
          csrf_token: board.dataset.csrf,
          answers: JSON.stringify(answers),
          displayed: JSON.stringify(cells.map((c) => Number(c.dataset.crosswordCell))),
          version: board.dataset.version ?? "",
        }),
      });
      if (!response.ok) {
        if (response.status === 409) {
          const result = await response.json();
          throw new Error(result.error || "Could not save your answers.");
        }
        throw new Error(`Could not save your answers (${response.status}).`);
      }
    });
    pendingSave.catch((error) => {
      const status = document.querySelector("[data-crossword-status]");
      if (status) status.textContent = error.message;
      else console.error(error);
    });
    return pendingSave;
  };
  const scheduleSave = () => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveProgress, 600);
  };
  window.addEventListener("pagehide", () => {
    if (saveTimer !== null) {
      clearTimeout(saveTimer);
      saveTimer = null;
      saveProgress();
    }
  });

  // Click the active cell again, press Space, or click a clue to change words.
  const cellByIndex = new Map(cells.map((cell) => [Number(cell.dataset.crosswordCell), cell]));
  const GRID_SIZE = 15;
  let direction = "across";
  let scatterPath = null;
  const scatterPaths = new Map(clueEntries
    .filter((entry) => entry.dataset.direction === "scatter")
    .map((entry) => [entry, entry.dataset.cells.split(",").map(Number)]));

  // Neighbouring cell in a direction (step = 1 forward, -1 back); null at a
  // block or the grid edge, so typing never jumps out of the current word.
  const neighbour = (index, dir, step = 1) => {
    if (dir === "across") {
      const col = index % GRID_SIZE + step;
      if (col < 0 || col >= GRID_SIZE) return null;
      return cellByIndex.get(index + step) ?? null;
    }
    return cellByIndex.get(index + step * GRID_SIZE) ?? null;
  };
  const inWord = (index, dir) => Boolean(neighbour(index, dir, 1) || neighbour(index, dir, -1));
  const otherDirection = () => (direction === "across" ? "down" : "across");

  const wordIndexes = (index, dir = direction) => {
    let start = index;
    for (let prev = neighbour(start, dir, -1); prev;
      prev = neighbour(start, dir, -1)) {
      start = Number(prev.dataset.crosswordCell);
    }
    const indexes = [start];
    for (let next = neighbour(start, dir, 1); next;
      next = neighbour(indexes[indexes.length - 1], dir, 1)) {
      indexes.push(Number(next.dataset.crosswordCell));
    }
    return indexes;
  };
  const entryAt = (start, dir) => document.querySelector(
    `[data-crossword-entry][data-direction="${dir}"]`
    + `[data-row="${Math.floor(start / GRID_SIZE)}"][data-col="${start % GRID_SIZE}"]`);

  // Next/previous cell in typing order. Past the end of a word that owns a
  // connection, typing continues into the connected word (and back again).
  const advance = (index, step) => {
    if (scatterPath) {
      const position = scatterPath.indexOf(index);
      const target = scatterPath[position + step];
      return position >= 0 && target !== undefined
        ? { cell: cellByIndex.get(target), dir: direction } : null;
    }
    const inside = neighbour(index, direction, step);
    if (inside) return { cell: inside, dir: direction };
    const entry = entryAt(wordIndexes(index)[0], direction);
    const partnerKey = step === 1 ? entry?.dataset.next : entry?.dataset.previous;
    const partner = partnerKey
      && document.querySelector(`[data-crossword-entry][data-key="${partnerKey}"]`);
    if (!partner) return null;
    const first = Number(partner.dataset.row) * GRID_SIZE + Number(partner.dataset.col);
    const stride = partner.dataset.direction === "across" ? 1 : GRID_SIZE;
    const partnerCells = Array.from({ length: Number(partner.dataset.length) },
      (_, n) => first + n * stride);
    // The words may share a square; skip it so the cursor always moves.
    const ordered = step === 1 ? partnerCells : partnerCells.reverse();
    const cell = ordered.map((i) => cellByIndex.get(i)).find((c) => c
      && Number(c.dataset.crosswordCell) !== index);
    return cell ? { cell, dir: partner.dataset.direction } : null;
  };
  const highlightWord = (index) => {
    document.querySelectorAll(".crossword-square.is-active-word")
      .forEach((square) => square.classList.remove("is-active-word"));
    if (index === null) return;
    const mark = (i) => cellByIndex.get(i)
      ?.closest(".crossword-square")?.classList.add("is-active-word");
    if (scatterPath) {
      scatterPath.forEach(mark);
      return;
    }
    const indexes = wordIndexes(index);
    indexes.forEach(mark);
    let entry = entryAt(indexes[0], direction);
    while (entry?.dataset.previous) {
      entry = document.querySelector(`[data-crossword-entry][data-key="${entry.dataset.previous}"]`);
    }
    while (entry) {
      const step = entry.dataset.direction === "across" ? 1 : GRID_SIZE;
      const first = Number(entry.dataset.row) * GRID_SIZE + Number(entry.dataset.col);
      for (let n = 0; n < Number(entry.dataset.length); n += 1) mark(first + n * step);
      entry = entry.dataset.next
        ? document.querySelector(`[data-crossword-entry][data-key="${entry.dataset.next}"]`) : null;
    }
  };

  const setDirection = (dir, index) => {
    scatterPath = null;
    direction = dir;
    highlightWord(index ?? null);
  };
  const chooseAvailableWord = (index) => {
    if (scatterPath?.includes(index)) return;
    scatterPath = null;
    if (inWord(index, direction)) return;
    if (inWord(index, otherDirection())) {
      direction = otherDirection();
      return;
    }
    scatterPath = Array.from(scatterPaths.values()).find((path) => path.includes(index)) ?? null;
  };
  const cycleWord = (index) => {
    const choices = ["across", "down"].filter((dir) => inWord(index, dir));
    choices.push(...Array.from(scatterPaths.values()).filter((path) => path.includes(index)));
    if (choices.length < 2) return false;
    const current = scatterPath ?? direction;
    const next = choices[(choices.indexOf(current) + 1) % choices.length];
    if (typeof next === "string") setDirection(next, index);
    else {
      scatterPath = next;
      highlightWord(index);
    }
    return true;
  };

  cells.forEach((cell) => {
    const index = Number(cell.dataset.crosswordCell);
    let wasFocusedOnPress = false;

    cell.addEventListener("mousedown", () => {
      wasFocusedOnPress = document.activeElement === cell;
    });
    cell.addEventListener("click", () => {
      if (wasFocusedOnPress) cycleWord(index);
      wasFocusedOnPress = false;
      // A click drops the caret, which would block typing over a filled square.
      // Only if focus is still here: typing may already have moved on.
      setTimeout(() => {
        if (document.activeElement === cell) cell.select();
      }, 0);
    });
    cell.addEventListener("focus", () => {
      chooseAvailableWord(index);
      highlightWord(index);
      cell.select();
    });
    cell.addEventListener("blur", () => highlightWord(null));

    cell.addEventListener("keydown", (event) => {
      if (event.key === " " && cycleWord(index)) {
        event.preventDefault();
      } else if (event.key === "Backspace" && !cell.value) {
        const previous = advance(index, -1);
        if (previous) {
          event.preventDefault();
          direction = previous.dir;
          previous.cell.focus();
        }
      }
    });

    cell.addEventListener("input", () => {
      cell.value = normalizeCrosswordCell(cell.value);
      scheduleSave();

      if (!cell.value) return;
      const next = advance(index, 1);
      if (next) {
        direction = next.dir;
        next.cell.focus();
      }
    });
  });

  // Clicking a clue selects that word: right direction, first empty square.
  document.querySelectorAll("[data-crossword-entry]").forEach((entry) => {
    entry.addEventListener("click", () => {
      if (entry.dataset.direction === "scatter") {
        scatterPath = scatterPaths.get(entry);
        const word = scatterPath.map((index) => cellByIndex.get(index)).filter(Boolean);
        const target = word.find((cell) => !cell.value) ?? word[0];
        target?.focus();
        highlightWord(target ? Number(target.dataset.crosswordCell) : null);
        return;
      }
      scatterPath = null;
      // data-row / data-col on clues are 0-based (unlike the squares' labels).
      const startIndex = Number(entry.dataset.row) * GRID_SIZE + Number(entry.dataset.col);
      const dir = entry.dataset.direction;
      direction = dir;
      const word = wordIndexes(startIndex).map((i) => cellByIndex.get(i));
      const target = word.find((c) => !c.value) ?? word[0];
      target?.focus();
      highlightWord(Number(target?.dataset.crosswordCell ?? startIndex));
    });
  });

  const form = document.querySelector("[data-crossword-solve-form]");
  if (!form) return;
  const guessInput = form.querySelector("[data-crossword-guess]");
  const status = form.querySelector("[data-crossword-status]");
  if (!guessInput || !status) return;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const guesses = Array(225).fill("#");
    cells.forEach((cell) => {
      guesses[Number(cell.dataset.crosswordCell)] = normalizeCrosswordCell(cell.value);
    });
    guessInput.value = guesses.join("");
    const button = form.querySelector("button[type='submit']");
    button.disabled = true;
    status.textContent = "Checking your answers…";
    try {
      clearTimeout(saveTimer);
      saveTimer = null;
      if (progressUrl) await saveProgress();
      else await pendingSave;
      const response = await fetch(form.action, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/x-www-form-urlencoded",
        },
        credentials: "same-origin",
        body: new URLSearchParams(new FormData(form)),
      });
      if (!response.ok) {
        if (response.status === 409) {
          const error = await response.json();
          throw new Error(error.error || "Could not check the puzzle.");
        }
        throw new Error(`Could not check the puzzle (${response.status}).`);
      }
      const result = await response.json();
      if (result.solved) {
        if (board?.dataset.practice) {
          window.location.reload();
          return;
        }
        status.textContent = "Puzzle solved! Your star is being added.";
        clearTimeout(saveTimer);
        saveTimer = null;
        window.location.reload();
        return;
      }
      status.textContent = "Not quite yet. Check your answers and try again.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  document.querySelector("[data-archive-reset]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearTimeout(saveTimer);
    saveTimer = null;
    try {
      await pendingSave;
      event.target.submit();
    } catch (error) {
      if (status) status.textContent = error.message;
    }
  });
}

function initializeAdminSearch() {
  document.querySelectorAll("[data-admin-search-form]").forEach((form) => {
    const input = form.querySelector("[data-admin-search]");
    const selectedId = form.querySelector("[data-selected-id]");
    const results = form.querySelector("[data-search-results]");
    if (!input || !selectedId || !results) return;
    const help = document.getElementById(input.getAttribute("aria-describedby"));
    const clearButton = form.querySelector("[data-clear-selection]");
    if (!help || !clearButton) return;

    let timer = null;
    let requestSequence = 0;

    const clearResults = () => results.replaceChildren();
    input.addEventListener("input", () => {
      selectedId.value = "";
      help.textContent = "Choose a result, or leave the search empty to clear the selection.";
      clearResults();
      window.clearTimeout(timer);
      const sequence = ++requestSequence;
      const query = input.value.trim();
      if (query.length < 2) return;

      timer = window.setTimeout(async () => {
        try {
          const endpoint = new URL(input.dataset.searchUrl, window.location.origin);
          endpoint.searchParams.set("q", query);
          const response = await fetch(endpoint, {
            headers: { Accept: "application/json" },
            credentials: "same-origin",
          });
          if (!response.ok) throw new Error(`Search failed (${response.status}).`);
          const data = await response.json();
          if (sequence !== requestSequence || input.value.trim() !== query) return;

          data.results.forEach((result) => {
            const item = document.createElement("li");
            const option = document.createElement("button");
            option.type = "button";
            option.textContent = result.label;
            option.addEventListener("click", () => {
              selectedId.value = String(result.id);
              input.value = result.label;
              help.textContent = `Selected: ${result.label}`;
              clearResults();
            });
            item.append(option);
            results.append(item);
          });
          if (!data.results.length) help.textContent = "No matches found.";
        } catch (error) {
          if (sequence !== requestSequence) return;
          help.textContent = error.message;
        }
      }, 200);
    });

    form.addEventListener("submit", (event) => {
      if (input.value.trim() && !selectedId.value) {
        event.preventDefault();
        help.textContent = "Select a search result before saving, or clear the search to remove the current selection.";
        input.focus();
      }
    });

    clearButton.addEventListener("click", () => {
      selectedId.value = "";
      input.value = "";
      help.textContent = "No selection. Saving will clear this setting.";
      clearResults();
      input.focus();
    });
  });
}

function initializeAdminSearch() {
  document.querySelectorAll("[data-admin-search-form]").forEach((form) => {
    const input = form.querySelector("[data-admin-search]");
    const selectedId = form.querySelector("[data-selected-id]");
    const results = form.querySelector("[data-search-results]");
    if (!input || !selectedId || !results) return;
    const help = document.getElementById(input.getAttribute("aria-describedby"));
    const clearButton = form.querySelector("[data-clear-selection]");
    if (!help || !clearButton) return;

    let timer = null;
    let requestSequence = 0;

    const clearResults = () => results.replaceChildren();
    input.addEventListener("input", () => {
      selectedId.value = "";
      help.textContent = form.hasAttribute("data-delete-user-form")
        ? "Choose a user from the list."
        : "Choose a result, or leave the search empty to clear the selection.";
      clearResults();
      window.clearTimeout(timer);
      const sequence = ++requestSequence;
      const query = input.value.trim();
      if (query.length < 2) return;

      timer = window.setTimeout(async () => {
        try {
          const endpoint = new URL(input.dataset.searchUrl, window.location.origin);
          endpoint.searchParams.set("q", query);
          const response = await fetch(endpoint, {
            headers: { Accept: "application/json" },
            credentials: "same-origin",
          });
          if (!response.ok) throw new Error(`Search failed (${response.status}).`);
          const data = await response.json();
          if (sequence !== requestSequence || input.value.trim() !== query) return;

          data.results.forEach((result) => {
            const item = document.createElement("li");
            const option = document.createElement("button");
            option.type = "button";
            option.textContent = result.label;
            option.addEventListener("click", () => {
              selectedId.value = String(result.id);
              input.value = result.label;
              help.textContent = `Selected: ${result.label}`;
              clearResults();
            });
            item.append(option);
            results.append(item);
          });
          if (!data.results.length) help.textContent = "No matches found.";
        } catch (error) {
          if (sequence !== requestSequence) return;
          help.textContent = error.message;
        }
      }, 200);
    });

    form.addEventListener("submit", (event) => {
      if (input.value.trim() && !selectedId.value) {
        event.preventDefault();
        help.textContent = form.hasAttribute("data-delete-user-form")
          ? "Select a user from the list."
          : "Select a search result before saving, or clear the search to remove the current selection.";
        input.focus();
      }
    });

    clearButton.addEventListener("click", () => {
      selectedId.value = "";
      input.value = "";
      help.textContent = form.hasAttribute("data-delete-user-form")
        ? "No user selected."
        : "No selection. Saving will clear this setting.";
      clearResults();
      input.focus();
    });
  });
}

function initializeBoknections() {
  const root = document.querySelector("[data-boknections]");
  if (!root) return;
  const status = root.querySelector("[data-bokn-status]");
  const savedMessage = sessionStorage.getItem("boknections-msg");
  sessionStorage.removeItem("boknections-msg");
  if (savedMessage && status) status.textContent = savedMessage;
  if (root.dataset.playable !== "true") return;

  const pool = root.querySelector("[data-bokn-pool]");
  const checkButton = root.querySelector("[data-bokn-check]");
  if (!pool || !checkButton || !status) return;
  const tiles = Array.from(root.querySelectorAll("[data-bokn-tile]"));
  const fields = Array.from(root.querySelectorAll("[data-bokn-field]"));
  const wildField = root.querySelector("[data-bokn-wild]");
  const slotsOf = (field) => Array.from(field.querySelectorAll("[data-bokn-slot]"));
  const tileIn = (container) => container.querySelector("[data-bokn-tile]");
  const storageKey = root.dataset.storageKey;
  const progressUrl = root.dataset.progressUrl;
  let pendingSave = Promise.resolve();
  let selected = null;
  let dragged = null;

  function arrangement() {
    return {
      groups: fields.map((field) => slotsOf(field).map((slot) => tileIn(slot)?.dataset.word)),
      wild: wildField ? tileIn(wildField)?.dataset.word ?? null : null,
    };
  }

  function checkable() {
    const current = arrangement();
    return { groups: current.groups.filter((group) => group.every(Boolean)), wild: current.wild };
  }

  function refresh(save = true, migrateLegacy = false) {
    const current = arrangement();
    checkButton.disabled = !current.groups.some((group) => group.every(Boolean)) && !current.wild;
    const placement = {
      groups: current.groups,
      wild: current.wild,
    };
    if (!save) return;
    if (!progressUrl) {
      localStorage.setItem(storageKey, JSON.stringify(placement));
      return;
    }
    pendingSave = pendingSave.catch(() => {}).then(async () => {
      const response = await fetch(progressUrl, {
        method: "POST", credentials: "same-origin", keepalive: true,
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ csrf_token: root.dataset.csrf, state: JSON.stringify(placement),
          version: root.dataset.version ?? "" }),
      });
      if (!response.ok) throw new Error("Could not save your placement.");
      if (migrateLegacy) localStorage.removeItem(storageKey);
    });
    pendingSave.catch((error) => { status.textContent = error.message; });
  }

  function select(tile) {
    selected?.setAttribute("aria-pressed", "false");
    selected = tile;
    selected?.setAttribute("aria-pressed", "true");
  }

  function place(tile, target) {
    const origin = tile.parentElement;
    if (target === pool) {
      pool.append(tile);
    } else {
      const occupant = tileIn(target);
      if (occupant && occupant !== tile) origin.append(occupant);
      target.append(tile);
    }
    select(null);
    refresh();
  }

  tiles.forEach((tile) => {
    tile.setAttribute("aria-pressed", "false");
    tile.addEventListener("dragstart", (event) => {
      dragged = tile;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", tile.dataset.word);
    });
    tile.addEventListener("dragend", () => { dragged = null; });
    tile.addEventListener("click", (event) => {
      event.stopPropagation();
      if (!selected) select(tile);
      else if (selected === tile) select(null);
      else place(selected, tile.parentElement);
    });
  });

  const targets = [pool, ...fields.flatMap(slotsOf), ...(wildField ? slotsOf(wildField) : [])];
  targets.forEach((target) => {
    const isSlot = target !== pool;
    if (isSlot) {
      target.tabIndex = 0;
      target.setAttribute("role", "button");
      target.setAttribute("aria-label", "Empty box");
    }
    target.addEventListener("dragover", (event) => {
      event.preventDefault();
      target.classList.add("is-over");
    });
    target.addEventListener("dragleave", () => target.classList.remove("is-over"));
    target.addEventListener("drop", (event) => {
      event.preventDefault();
      target.classList.remove("is-over");
      if (dragged) place(dragged, target);
    });
    target.addEventListener("click", () => { if (selected) place(selected, target); });
    target.addEventListener("keydown", (event) => {
      if (event.target === target && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        if (selected) place(selected, target);
      }
    });
  });

  // Put words back where the player left them before the page reloaded.
  let migrateLegacy = false;
  try {
    let saved = JSON.parse(progressUrl ? root.dataset.placement : "null");
    if (!saved && root.dataset.version) {
      saved = JSON.parse(localStorage.getItem(storageKey) ?? "null");
      migrateLegacy = Boolean(saved);
    }
    if (saved) {
      const byWord = new Map(tiles.map((tile) => [tile.dataset.word, tile]));
      const take = (word, slot) => {
        const tile = byWord.get(word);
        if (!tile || !slot) return;
        byWord.delete(word);
        slot.append(tile);
      };
      let groups = (saved.groups ?? []).map((g) => g.map((w) => byWord.has(w) ? w : null));
      if (migrateLegacy) groups = groups.filter((g) => g.some(Boolean));
      groups.slice(0, fields.length).forEach((group, index) => {
        group.forEach((word, position) => take(word, slotsOf(fields[index])[position]));
      });
      if (wildField && saved.wild) take(saved.wild, slotsOf(wildField)[0]);
    }
  } catch (error) {
    migrateLegacy = false;
    status.textContent = "Could not restore your saved placement.";
    console.error("Could not restore Boknections placement:", error);
  }
  refresh(migrateLegacy, migrateLegacy);

  checkButton.addEventListener("click", async () => {
    checkButton.disabled = true;
    status.textContent = "Checking…";
    try {
      await pendingSave;
      const response = await fetch(root.dataset.checkUrl, {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        credentials: "same-origin",
        body: new URLSearchParams({
          csrf_token: root.dataset.csrf,
          placement: JSON.stringify(checkable()),
        }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error ?? `Could not check (${response.status}).`);
      if (result.solved || result.over) localStorage.removeItem(storageKey);
      sessionStorage.setItem("boknections-msg", result.correct
        ? `${result.correct} found! Attempts left: ${result.attempts_left}.`
        : `Nothing new this time. Attempts left: ${result.attempts_left}.`);
      window.location.reload();
    } catch (error) {
      status.textContent = error.message;
      refresh();
    }
  });
  document.querySelector("[data-archive-reset]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await pendingSave;
      event.target.submit();
    } catch (error) {
      status.textContent = error.message;
    }
  });
}

function renderPostPreview(container, text) {
  container.replaceChildren();
  if (!text.trim()) {
    container.textContent = "Your post body will use the selected body color.";
    return;
  }
  const tokens = /\[(?:font=([a-z0-9_-]{1,80})|size=([89]|[1-6][0-9]|7[0-2])|\/(font|size)|(\/?)(b|i|u|s))\]/gi;
  const tags = { b: "strong", i: "em", u: "u", s: "s" };
  text.replace(/\r\n/g, "\n").trim().split(/\n\s*\n/).forEach((part) => {
    if (!part.trim()) return;
    const paragraph = document.createElement("p");
    const stack = [{ name: null, nodes: [] }];
    const appendText = (value) => {
      value.split("\n").forEach((line, index) => {
        if (index) stack.at(-1).nodes.push(document.createElement("br"));
        if (line) stack.at(-1).nodes.push(document.createTextNode(line));
      });
    };
    let position = 0;
    for (const match of part.trim().matchAll(tokens)) {
      appendText(part.trim().slice(position, match.index));
      const name = match[1] ? "font" : match[2] ? "size" : (match[3] || match[5]).toLowerCase();
      const closing = match[3] || match[4];
      if (!closing) {
        stack.push({ name, opening: match[0], font: match[1], size: match[2], nodes: [] });
      } else if (stack.length > 1 && stack.at(-1).name === name) {
        const entry = stack.pop();
        const element = document.createElement(name === "font" || name === "size" ? "span" : tags[name]);
        if (entry.font) element.className = `post-font-${entry.font.toLowerCase()}`;
        if (entry.size) element.style.fontSize = `${entry.size}px`;
        element.append(...entry.nodes);
        stack.at(-1).nodes.push(element);
      } else appendText(match[0]);
      position = match.index + match[0].length;
    }
    appendText(part.trim().slice(position));
    while (stack.length > 1) {
      const entry = stack.pop();
      stack.at(-1).nodes.push(document.createTextNode(entry.opening), ...entry.nodes);
    }
    paragraph.append(...stack[0].nodes);
    container.append(paragraph);
  });
}

function serializePostEditor(editor) {
  const runs = [];
  function add(text, tags) {
    if (!text) return;
    const key = JSON.stringify(tags);
    const last = runs.at(-1);
    if (last && last.key === key) last.text += text;
    else runs.push({ text, tags, key });
  }
  function walk(node, tags) {
    if (node.nodeType === Node.TEXT_NODE) {
      add(node.nodeValue.replace(/\u00a0/g, " "), tags);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const name = node.tagName.toLowerCase();
    if (name === "br") {
      let placeholder = node;
      while (placeholder.parentNode && placeholder.parentNode.childNodes.length === 1 &&
             placeholder.parentNode !== editor && !/^(div|p)$/i.test(placeholder.parentNode.tagName)) {
        placeholder = placeholder.parentNode;
      }
      if (!(placeholder.parentNode && placeholder.parentNode.childNodes.length === 1 &&
            (placeholder.parentNode === editor || /^(div|p)$/i.test(placeholder.parentNode.tagName)))) add("\n", tags);
      return;
    }
    if ((name === "div" || name === "p") && node.previousSibling) add("\n", []);
    const formats = { b: "b", strong: "b", i: "i", em: "i", u: "u", s: "s", strike: "s", del: "s" };
    let next = tags;
    const font = name === "font" ? node.getAttribute("face") : null;
    const style = node.style;
    const styledFont = style && (style.fontFamily || "").replace(/["']/g, "").split(",")[0].trim();
    const className = [...node.classList].find((item) => /^post-font-[a-z0-9_-]{1,80}$/.test(item));
    if (font && /^post-font-[a-z0-9_-]{1,80}$/i.test(font)) {
      next = [...next, `font=${font.slice(10).toLowerCase()}`];
    } else if (styledFont && /^post-font-[a-z0-9_-]{1,80}$/i.test(styledFont)) {
      next = [...next, `font=${styledFont.slice(10).toLowerCase()}`];
    } else if (className) {
      next = [...next, `font=${className.slice(10)}`];
    }
    if (formats[name]) next = [...next, formats[name]];
    if (style && /^(?:[89]|[1-6][0-9]|7[0-2])px$/.test(style.fontSize)) {
      next = [...next, `size=${parseInt(style.fontSize, 10)}`];
    }
    if (style && style.fontWeight) {
      next = next.filter((tag) => tag !== "b");
      if (style.fontWeight === "bold" || Number(style.fontWeight) >= 600) next = [...next, "b"];
    }
    if (style && style.fontStyle) {
      next = next.filter((tag) => tag !== "i");
      if (/^(italic|oblique)/.test(style.fontStyle)) next = [...next, "i"];
    }
    if (style && style.textDecorationLine) {
      next = next.filter((tag) => tag !== "u" && tag !== "s");
      if (style.textDecorationLine.includes("underline")) next = [...next, "u"];
      if (style.textDecorationLine.includes("line-through")) next = [...next, "s"];
    }
    node.childNodes.forEach((child) => walk(child, next));
  }
  editor.childNodes.forEach((child) => walk(child, []));
  const text = runs.map((run) => run.text).join("");
  function formattedRange(start, end) {
    let position = 0;
    let active = [];
    let result = "";
    const close = (tag) => `[/${tag.startsWith("font=") ? "font" : tag.startsWith("size=") ? "size" : tag}]`;
    runs.forEach((run) => {
      const from = Math.max(start - position, 0);
      const to = Math.min(end - position, run.text.length);
      position += run.text.length;
      if (from >= to) return;
      let common = 0;
      while (common < active.length && common < run.tags.length && active[common] === run.tags[common]) common++;
      result += active.slice(common).reverse().map(close).join("");
      result += run.tags.slice(common).map((tag) => `[${tag}]`).join("");
      result += run.text.slice(from, to);
      active = run.tags;
    });
    return result + [...active].reverse().map(close).join("");
  }
  let result = "";
  let start = 0;
  for (const match of text.matchAll(/\n[ \t]*\n/g)) {
    result += formattedRange(start, match.index) + match[0];
    start = match.index + match[0].length;
  }
  return result + formattedRange(start, text.length);
}

function initializePostEditor() {
  const editor = document.querySelector("[data-post-editor]");
  const body = document.getElementById("body");
  const font = document.querySelector("[data-post-font]");
  const applyFont = document.querySelector("[data-apply-post-font]");
  const size = document.querySelector("[data-post-size]");
  const applySize = document.querySelector("[data-apply-post-size]");
  const status = document.querySelector("[data-post-font-status]");
  if (!editor || !body || !font || !applyFont || !size || !applySize || !status) return false;
  const form = body.form;
  let savedRange = null;
  let changed = false;
  let pendingSize = null;
  const sync = () => {
    if (pendingSize !== null) {
      // fontSize accepts only HTML sizes 1-7; replace its marker with the chosen pixel size.
      editor.querySelectorAll('font[size="7"]').forEach((element) => {
        element.removeAttribute("size");
        element.style.fontSize = `${pendingSize}px`;
      });
    }
    if (changed) body.value = serializePostEditor(editor);
    body.dispatchEvent(new Event("input", { bubbles: true }));
  };
  document.addEventListener("selectionchange", () => {
    const selection = window.getSelection();
    if (selection.rangeCount && editor.contains(selection.anchorNode) && editor.contains(selection.focusNode)) {
      savedRange = selection.getRangeAt(0).cloneRange();
    }
  });
  const command = (name, value = null) => {
    editor.focus();
    if (savedRange) {
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(savedRange);
    }
    if (!document.execCommand(name, false, value)) {
      status.textContent = "Could not apply formatting. Select text in the post and try again.";
      return;
    }
    status.textContent = "";
    changed = true;
    const selection = window.getSelection();
    if (selection.rangeCount && editor.contains(selection.anchorNode)) savedRange = selection.getRangeAt(0).cloneRange();
    sync();
  };
  form.querySelectorAll('[data-format-target="body"]').forEach((button) => {
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => command({
      b: "bold", i: "italic", u: "underline", s: "strikeThrough",
    }[button.dataset.formatTag]));
  });
  applyFont.addEventListener("mousedown", (event) => event.preventDefault());
  applyFont.addEventListener("click", () => {
    if (!font.value) {
      status.textContent = "Choose a font first.";
      return;
    }
    command("fontName", `post-font-${font.value}`);
  });
  applySize.addEventListener("mousedown", (event) => event.preventDefault());
  applySize.addEventListener("click", () => {
    if (!/^(?:[89]|[1-6][0-9]|7[0-2])$/.test(size.value)) {
      status.textContent = "Choose a whole number from 8 to 72 pixels.";
      return;
    }
    pendingSize = Number(size.value);
    command("fontSize", "7");
  });
  editor.addEventListener("input", () => {
    changed = true;
    sync();
  });
  editor.addEventListener("paste", (event) => {
    event.preventDefault();
    command("insertText", event.clipboardData.getData("text/plain"));
  });
  editor.addEventListener("drop", (event) => {
    event.preventDefault();
    status.textContent = "Paste text into the editor instead of dropping it.";
  });
  form.addEventListener("submit", (event) => {
    if (event.submitter?.hasAttribute("data-save-draft")) return;
    if (!body.value.trim() || body.value.length > body.maxLength) {
      event.preventDefault();
      status.textContent = !body.value.trim() ? "Enter a post." : "The post exceeds the 20,000-character limit, including formatting.";
      editor.focus();
    }
  });
  body.hidden = true;
  body.required = false;
  editor.hidden = false;
  document.getElementById("post-label").addEventListener("click", () => editor.focus());
  return true;
}

function initializeFormatting() {
  const richPost = initializePostEditor();
  document.querySelectorAll("[data-format-target]").forEach((button) => {
    if (richPost && button.dataset.formatTarget === "body") return;
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.formatTarget);
      if (!input) return;
      const tag = button.dataset.formatTag;
      const start = input.selectionStart;
      const end = input.selectionEnd;
      const selected = input.value.slice(start, end);
      input.setRangeText(`[${tag}]${selected}[/${tag}]`, start, end, "select");
      input.focus();
      input.setSelectionRange(start + tag.length + 2, start + tag.length + 2 + selected.length);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
  if (richPost) return;
  const font = document.querySelector("[data-post-font]");
  const applyFont = document.querySelector("[data-apply-post-font]");
  const status = document.querySelector("[data-post-font-status]");
  if (!font || !applyFont || !status) return;
  const body = document.getElementById("body");
  if (!body) return;
  applyFont.addEventListener("click", () => {
    if (!font.value) {
      status.textContent = "Choose a font first.";
      return;
    }
    const start = body.selectionStart;
    const end = body.selectionEnd;
    const selected = body.value.slice(start, end);
    const opening = `[font=${font.value}]`;
    const closing = "[/font]";
    const formatted = selected
      ? selected.split(/(\n[ \t]*\n)/).map((part, index) =>
        index % 2 === 0 && part ? `${opening}${part}${closing}` : part).join("")
      : `${opening}${closing}`;
    if (body.value.length - selected.length + formatted.length > body.maxLength) {
      status.textContent = "The font tags would exceed the post's character limit.";
      return;
    }
    status.textContent = "";
    body.setRangeText(formatted, start, end, "select");
    body.focus();
    if (!selected) body.setSelectionRange(start + opening.length, start + opening.length);
    body.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function draftWordCount(text) {
  const tokens = /\[(?:font=([a-z0-9_-]{1,80})|size=([89]|[1-6][0-9]|7[0-2])|\/(font|size)|(\/?)(b|i|u|s))\]/gi;
  const stack = [{ name: null, text: "", opening: "" }];
  let position = 0;
  for (const token of text.matchAll(tokens)) {
    stack.at(-1).text += text.slice(position, token.index);
    const name = token[1] ? "font" : token[2] ? "size" : (token[3] || token[5]).toLowerCase();
    if (!(token[3] || token[4])) {
      stack.push({ name, text: "", opening: token[0] });
    } else if (stack.length > 1 && stack.at(-1).name === name) {
      stack.at(-2).text += stack.pop().text;
    } else {
      stack.at(-1).text += token[0];
    }
    position = token.index + token[0].length;
  }
  stack.at(-1).text += text.slice(position);
  while (stack.length > 1) {
    const part = stack.pop();
    stack.at(-1).text += part.opening + part.text;
  }
  return stack[0].text.split(/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/).filter(Boolean).length;
}

function initializeDrafts() {
  const form = document.querySelector("[data-draft-save]");
  const emptyMessage = document.querySelector("[data-no-drafts]");
  const recoveryStatus = document.querySelector("[data-draft-recovery-status]");
  document.querySelectorAll("[data-local-draft]").forEach((item) => {
    try {
      const saved = JSON.parse(localStorage.getItem(`boki-draft-${item.dataset.draftUser}-${item.dataset.localDraft}`) || "null");
      if (saved && typeof saved.body === "string" && draftWordCount(saved.body) >= 20) {
        item.querySelector("[data-local-title]").textContent = saved.title || "Untitled draft";
        item.hidden = false;
        if (emptyMessage) emptyMessage.hidden = true;
      }
    } catch (error) {
      if (recoveryStatus) recoveryStatus.textContent = "Could not read draft recovery data in this browser.";
      console.error("Could not read draft recovery:", error);
    }
  });
  document.querySelectorAll("[data-delete-draft]").forEach((deleteForm) => {
    deleteForm.addEventListener("submit", () => {
      try {
        localStorage.removeItem(`boki-draft-${deleteForm.dataset.draftUser}-${deleteForm.dataset.deleteDraft}`);
      } catch (error) {
        console.error("Could not remove local draft recovery:", error);
      }
    });
  });
  if (!form) return;
  const key = `boki-draft-${form.dataset.draftUser}-${form.dataset.draftId}`;
  const fields = ["title", "body", "video_url", "text_color", "title_color",
    "background_color", "accent_color", "surface_color", "button_text_color"];
  const status = form.querySelector("[data-draft-status]");
  const image = form.elements.image;
  const imageArea = form.querySelector("[data-draft-image]");
  const removeImage = form.elements.remove_image;
  const editor = form.querySelector("[data-post-editor]");
  let revision = 0;
  let savedRevision = 0;
  let pending = null;
  let submitting = false;
  let imageTimer;

  if (location.pathname === "/new") history.replaceState(history.state, "", form.dataset.draftEdit);
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved && typeof saved.body === "string" && draftWordCount(saved.body) >= 20 &&
        window.confirm("Recover unsaved changes from this browser?")) {
      fields.forEach((name) => {
        if (typeof saved[name] === "string") form.elements[name].value = saved[name];
      });
      removeImage.checked = Boolean(saved.remove_image);
      if (editor && !editor.hidden) {
        if (typeof saved.editor === "string") {
          const template = document.createElement("template");
          template.innerHTML = saved.editor;
          const tags = new Set(["b", "strong", "i", "em", "u", "s", "strike", "del", "div", "p", "br", "span", "font"]);
          const copy = (node) => {
            if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.nodeValue);
            if (node.nodeType !== Node.ELEMENT_NODE) return document.createDocumentFragment();
            const name = node.tagName.toLowerCase();
            const result = tags.has(name) ? document.createElement(name) : document.createDocumentFragment();
            if (tags.has(name)) {
              const fontClass = [...node.classList].find((item) => /^post-font-[a-z0-9_-]{1,80}$/.test(item));
              if (fontClass) result.className = fontClass;
              const face = node.getAttribute("face");
              if (name === "font" && face && /^post-font-[a-z0-9_-]{1,80}$/i.test(face)) result.setAttribute("face", face);
              ["fontFamily", "fontSize", "fontWeight", "fontStyle", "textDecorationLine"].forEach((property) => {
                if (node.style[property]) result.style[property] = node.style[property];
              });
            }
            node.childNodes.forEach((child) => result.append(copy(child)));
            return result;
          };
          editor.replaceChildren(...Array.from(template.content.childNodes, copy));
        } else if (form.elements.body.value.trim()) renderPostPreview(editor, form.elements.body.value);
        else editor.replaceChildren();
      }
      fields.forEach((name) => form.elements[name].dispatchEvent(new Event("input", { bubbles: true })));
      revision++;
      status.textContent = "Recovered unsaved changes from this browser.";
    } else if (saved) {
      localStorage.removeItem(key);
    }
  } catch (error) {
    status.textContent = "Could not restore local draft recovery. Your server-saved draft is still available.";
    console.error("Could not restore draft:", error);
  }

  function remember() {
    revision++;
    if (draftWordCount(form.elements.body.value) < 20) {
      status.textContent = "Drafts need at least 20 body words. The last saved version is unchanged.";
      return;
    }
    const data = Object.fromEntries(fields.map((name) => [name, form.elements[name].value]));
    data.remove_image = removeImage.checked;
    if (editor && !editor.hidden) data.editor = editor.innerHTML;
    try {
      localStorage.setItem(key, JSON.stringify(data));
    } catch (error) {
      status.textContent = "Could not save recovery data in this browser. Save the draft before leaving.";
      console.error("Could not save local draft recovery:", error);
    }
  }

  async function save() {
    if (draftWordCount(form.elements.body.value) < 20) {
      throw new Error("A draft needs at least 20 words in the post body.");
    }
    if (pending) {
      await pending;
      if (revision !== savedRevision || image.files.length) return save();
      return;
    }
    const snapshot = revision;
    const selectedFile = image.files[0];
    const data = new FormData(form);
    status.textContent = "Saving draft...";
    pending = (async () => {
      const response = await fetch(form.dataset.draftSave, {
        method: "POST", credentials: "same-origin", headers: { Accept: "application/json" }, body: data,
      });
      if (!response.ok || response.redirected) {
        const detail = response.headers.get("content-type")?.includes("application/json") ? await response.json() : null;
        throw new Error(detail?.error || "Could not save draft. Check your connection and sign-in.");
      }
      const result = await response.json();
      if (selectedFile && image.files[0] === selectedFile) image.value = "";
      if (revision === snapshot) {
        savedRevision = snapshot;
        try {
          localStorage.removeItem(key);
        } catch (error) {
          console.error("Could not clear local draft recovery:", error);
        }
        removeImage.checked = false;
        imageArea.hidden = !result.has_image;
        if (result.has_image) imageArea.querySelector("img").src = `${form.dataset.draftEdit}/image?${Date.now()}`;
        status.textContent = "Draft saved.";
      } else {
        status.textContent = "Draft saved; newer changes are waiting to be saved.";
      }
    })();
    try {
      await pending;
    } finally {
      pending = null;
    }
  }

  form.addEventListener("input", (event) => {
    if (fields.includes(event.target.name) || event.target.hasAttribute("data-color-wheel")) {
      remember();
      if (image.files.length && draftWordCount(form.elements.body.value) >= 20 && !pending) {
        clearTimeout(imageTimer);
        imageTimer = setTimeout(() => save().catch((error) => { status.textContent = error.message; }), 0);
      }
    }
  });
  form.addEventListener("change", (event) => {
    if (event.target === removeImage || event.target === image) {
      remember();
      clearTimeout(imageTimer);
      if (draftWordCount(form.elements.body.value) >= 20) {
        imageTimer = setTimeout(() => save().catch((error) => { status.textContent = error.message; }), 0);
      }
    }
  });
  setInterval(() => {
    if ((revision !== savedRevision || image.files.length) && draftWordCount(form.elements.body.value) >= 20) {
      save().catch((error) => { status.textContent = error.message; });
    }
  }, 60000);
  form.addEventListener("submit", async (event) => {
    if (submitting || event.defaultPrevented) return;
    event.preventDefault();
    try {
      if (event.submitter?.hasAttribute("data-save-draft")) {
        await save();
        if (revision !== savedRevision || image.files.length) await save();
        location.href = form.dataset.draftList;
      } else {
        if (draftWordCount(form.elements.body.value) >= 20) {
          await save();
          if (revision !== savedRevision || image.files.length) await save();
        } else if (pending) {
          await pending;
        }
        await new Promise((resolve) => setTimeout(resolve, 0));
        submitting = true;
        form.requestSubmit(event.submitter);
      }
    } catch (error) {
      status.textContent = error.message;
    }
  });
}

function initializeHiddenBok() {
  const hintForm = document.querySelector("[data-hidden-hint-form]");
  if (hintForm) {
    hintForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = hintForm.querySelector("button");
      const choice = hintForm.elements.enabled;
      const hintStatus = hintForm.querySelector("[data-hidden-hint-status]");
      button.disabled = true;
      hintStatus.textContent = "";
      try {
        const response = await fetch(hintForm.action, {
          method: "POST",
          credentials: "same-origin",
          headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams(new FormData(hintForm)),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not change your hint.");
        document.querySelector("[data-primary-hint]").hidden = result.enabled;
        document.querySelector("[data-alternate-hint]").hidden = !result.enabled;
        choice.value = result.enabled ? "0" : "1";
        button.textContent = result.enabled ? "Show primary hint" : "Show alternate hint";
      } catch (error) {
        hintStatus.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
  }
  const root = document.querySelector("[data-hidden-bok]");
  if (!root) return;
  const form = root.querySelector("[data-hidden-form]");
  const status = root.querySelector("[data-hidden-status]");
  const words = Array.from(root.querySelectorAll(".hidden-bok-word"), (word) =>
    Array.from(word.querySelectorAll("[data-hidden-square]")));
  const inputs = words.flat();
  const segmenter = new Intl.Segmenter(undefined, { granularity: "grapheme" });
  if (!form || !status) return;
  let timer = null;
  let pending = Promise.resolve();
  const values = () => words.map((word) => word.map((input) => input.value));
  const save = () => {
    timer = null;
    const cells = JSON.stringify(values());
    pending = pending.catch(() => {}).then(async () => {
      const body = root.dataset.version
        ? { csrf_token: root.dataset.csrf, version: root.dataset.version, action: "save", cells }
        : { csrf_token: root.dataset.csrf, state: cells };
      const response = await fetch(root.dataset.progressUrl, {
        method: "POST", credentials: "same-origin", keepalive: true,
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams(body),
      });
      if (!response.ok) throw new Error("Could not save your answer.");
    });
    pending.catch((error) => { status.textContent = error.message; });
  };
  const scheduleSave = () => {
    clearTimeout(timer);
    timer = setTimeout(save, 600);
  };
  const putCharacters = (start, text) => {
    const characters = Array.from(segmenter.segment(text), (part) => part.segment)
      .filter((character) => !/^\s+$/u.test(character));
    if (!characters.length) {
      inputs[start].value = "";
      scheduleSave();
      return;
    }
    let position = start;
    characters.forEach((character) => {
      if (position < inputs.length) inputs[position++].value = character;
    });
    const next = inputs[Math.min(position, inputs.length - 1)];
    next.focus();
    next.select();
    scheduleSave();
  };
  inputs.forEach((input, index) => {
    input.addEventListener("focus", () => input.select());
    input.addEventListener("click", () => input.select());
    input.addEventListener("input", (event) => {
      if (!event.isComposing) {
        putCharacters(index, event.inputType === "insertText" && event.data !== null
          ? event.data : input.value);
      }
    });
    input.addEventListener("compositionend", () => putCharacters(index, input.value));
    input.addEventListener("paste", (event) => {
      event.preventDefault();
      putCharacters(index, event.clipboardData.getData("text"));
    });
    input.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      if (event.key === " ") {
        event.preventDefault();
      } else if (event.key === "ArrowLeft" && index > 0) {
        event.preventDefault();
        inputs[index - 1].focus();
      } else if (event.key === "ArrowRight" && index < inputs.length - 1) {
        event.preventDefault();
        inputs[index + 1].focus();
      } else if (event.key === "Backspace" && !input.value && index > 0) {
        event.preventDefault();
        inputs[index - 1].value = "";
        inputs[index - 1].focus();
        scheduleSave();
      }
    });
  });
  window.addEventListener("pagehide", () => {
    if (timer !== null) { clearTimeout(timer); timer = null; save(); }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearTimeout(timer);
    timer = null;
    const button = root.querySelector("[data-hidden-check]");
    if (button.disabled) return;
    button.disabled = true;
    inputs.forEach((input) => { input.disabled = true; });
    try {
      await pending;
      if (inputs.some((input) => !input.value)) {
        save();
        status.textContent = "Fill every box before checking.";
        return;
      }
      pending = fetch(root.dataset.checkUrl, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ csrf_token: root.dataset.csrf, version: root.dataset.version ?? "",
          action: "check", cells: JSON.stringify(values()) }),
      }).then((response) => {
        if (!response.ok) throw new Error("Could not check your answer.");
        return response.json();
      });
      const result = await pending;
      if (result.solved) window.location.reload();
      else {
        words.forEach((word, wordIndex) => {
          word.forEach((input, cellIndex) => { input.value = result.cells[wordIndex][cellIndex]; });
        });
        status.textContent = "Not quite. Correct characters have been kept.";
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
      inputs.forEach((input) => { input.disabled = false; });
    }
  });
  document.querySelector("[data-archive-reset]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearTimeout(timer);
    timer = null;
    try {
      await pending;
      event.target.submit();
    } catch (error) {
      status.textContent = error.message;
    }
  });
}

function initializeNotificationBell() {
  const bell = document.querySelector(".notification-bell[data-unread-url]");
  if (!bell) return () => {};

  let pending = null;
  let requested = false;
  function showBadge(text) {
    let badge = bell.querySelector(".notification-count");
    if (!text) {
      badge?.remove();
      return;
    }
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "notification-count";
      badge.setAttribute("aria-hidden", "true");
      bell.append(badge);
    }
    badge.textContent = text;
  }
  async function refresh() {
    if (pending) {
      requested = true;
      return pending;
    }
    pending = (async () => {
      do {
        requested = false;
        try {
          const response = await fetch(bell.dataset.unreadUrl, {
            credentials: "same-origin", cache: "no-store",
          });
          if (!response.ok || response.redirected) throw new Error("Could not check notifications.");
          const data = await response.json();
          if (!Number.isSafeInteger(data.unread) || data.unread < 0) {
            throw new Error("Invalid notification count.");
          }
          showBadge(data.unread ? String(data.unread) : "");
          bell.setAttribute("aria-label", data.unread ? `Notifications, ${data.unread} unread` : "Notifications");
          bell.title = "Notifications";
        } catch (error) {
          console.error("Error refreshing notifications:", error);
          showBadge("!");
          bell.setAttribute("aria-label", "Notifications, unread count unavailable");
          bell.title = "Could not refresh notifications";
        }
      } while (requested);
    })();
    try {
      await pending;
    } finally {
      pending = null;
    }
  }
  const refreshIfVisible = () => {
    if (!document.hidden) refresh();
  };
  window.setInterval(refreshIfVisible, 30000);
  window.addEventListener("focus", refreshIfVisible);
  document.addEventListener("visibilitychange", refreshIfVisible);
  refresh();
  return refresh;
}

function initializeLikeButtons(refreshNotifications) {
  document.querySelectorAll("form[action*='/like']").forEach((form) => {
    const button = form.querySelector("button[type='submit'].like");
    if (!button) return;

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      button.disabled = true;

      try {
        const response = await fetch(form.action, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
          },
          credentials: "same-origin",
          body: new URLSearchParams(new FormData(form)),
        });

        if (!response.ok) throw new Error(`Could not update like (${response.status}).`);
        const data = await response.json();

        // Update button state
        button.classList.toggle("is-liked", data.liked);
        button.setAttribute("aria-pressed", data.liked ? "true" : "false");

        // Update the heart icon and count
        const heartSpan = button.querySelector("span[aria-hidden='true']");
        if (heartSpan) {
          heartSpan.textContent = data.liked ? "♥" : "♡";
        }

        // Update the count text
        const countText = button.textContent.match(/\d+/);
        if (countText) {
          button.innerHTML = `<span aria-hidden="true">${data.liked ? "♥" : "♡"}</span> ${data.like_count}`;
          const sr = document.createElement("span");
          sr.className = "sr";
          sr.textContent = `${data.like_count} ${data.like_count === 1 ? "like" : "likes"}, ${data.liked ? "unlike" : "like this post"}`;
          button.append(sr);
        }

        // Update aria-label if present
        if (button.getAttribute("aria-label")) {
          const title = button.getAttribute("aria-label").match(/(?:Like|Unlike) (.*)/)?.[1] || "";
          button.setAttribute("aria-label", `${data.liked ? "Unlike" : "Like"} ${title}`);
        }
        refreshNotifications();
      } catch (error) {
        console.error("Error updating like:", error);
        // Re-enable button on error
      } finally {
        button.disabled = false;
      }
    });
  });
}

function initializeScoreAdminSearch() {
  document.querySelectorAll("[data-score-search-form]").forEach((form) => {
    const input = form.querySelector("[data-score-search]");
    const selectedId = form.querySelector("[data-score-user-id]");
    const results = form.querySelector("[data-score-results]");
    const help = document.getElementById(input?.getAttribute("aria-describedby"));
    const counters = form.querySelector("[data-score-counters]");
    const bokword = form.elements.namedItem("bokword_victories");
    const boknections = form.elements.namedItem("boknections_victories");
    const bokopsaraki = form.elements.namedItem("bokopsaraki_victories");
    const clearButton = form.querySelector("[data-score-clear]");
    if (!input || !selectedId || !results || !help || !counters ||
        !bokword || !boknections || !bokopsaraki || !clearButton) return;

    let timer = null;
    let requestSequence = 0;
    const clearResults = () => results.replaceChildren();
    const clearSelection = () => {
      selectedId.value = "";
      input.value = "";
      bokword.value = "";
      boknections.value = "";
      bokopsaraki.value = "";
      counters.hidden = true;
      help.textContent = "Search for a user and pick them from the list.";
      clearResults();
    };

    input.addEventListener("input", () => {
      selectedId.value = "";
      counters.hidden = true;
      help.textContent = "Choose a result before editing victory counts.";
      clearResults();
      window.clearTimeout(timer);
      const sequence = ++requestSequence;
      const query = input.value.trim();
      if (query.length < 2) return;
      timer = window.setTimeout(async () => {
        try {
          const endpoint = new URL(input.dataset.searchUrl, window.location.origin);
          endpoint.searchParams.set("q", query);
          const response = await fetch(endpoint, { headers: { Accept: "application/json" }, credentials: "same-origin" });
          if (!response.ok) throw new Error(`Search failed (${response.status}).`);
          const data = await response.json();
          if (sequence !== requestSequence || input.value.trim() !== query) return;
          data.results.forEach((result) => {
            const item = document.createElement("li");
            const option = document.createElement("button");
            option.type = "button";
            option.textContent = result.label;
            option.addEventListener("click", () => {
              selectedId.value = String(result.id);
              input.value = result.label;
              bokword.value = result.bokword_victories;
              boknections.value = result.boknections_victories;
              bokopsaraki.value = result.bokopsaraki_victories;
              counters.hidden = false;
              help.textContent = `Editing ${result.label}.`;
              clearResults();
            });
            item.append(option);
            results.append(item);
          });
          if (!data.results.length) help.textContent = "No matches found.";
        } catch (error) {
          if (sequence === requestSequence) help.textContent = error.message;
        }
      }, 200);
    });

    form.addEventListener("submit", (event) => {
      if (!selectedId.value) {
        event.preventDefault();
        help.textContent = "Select a user before saving victory counts.";
        input.focus();
      }
    });
    clearButton.addEventListener("click", clearSelection);
  });
}

function initializeWordCells() {
  const cellsInRow = (cell) => Array.from(cell.closest(".word-grid").querySelectorAll("[data-word-cell]"));
  document.querySelectorAll("[data-word-length-form]").forEach((form) => {
    const lengthInput = form.querySelector("[data-word-length]");
    lengthInput.addEventListener("input", () => {
      if (!lengthInput.validity.valid || !lengthInput.value) return;
      const length = Number(lengthInput.value);
      form.querySelectorAll("[data-word-editor]").forEach((editor) => {
        const cells = Array.from(editor.querySelectorAll("[data-word-cell]"));
        while (cells.length > length) cells.pop().closest("label").remove();
        while (cells.length < length) {
          const label = document.createElement("label");
          label.className = "crossword-square";
          const text = document.createElement("span");
          text.className = "sr";
          text.textContent = `${editor.dataset.wordLabel}, letter ${cells.length + 1}`;
          const input = document.createElement("input");
          input.type = "text";
          input.name = `${editor.dataset.wordName}_letter`;
          input.maxLength = 1;
          input.autocomplete = "off";
          input.required = true;
          input.dataset.wordCell = "";
          label.append(text, input);
          editor.append(label);
          cells.push(input);
        }
        editor.style.setProperty("--columns", length);
      });
    });
  });
  document.addEventListener("focusin", (event) => {
    if (event.target.matches("[data-word-cell]")) event.target.select();
  });
  document.addEventListener("input", (event) => {
    const cell = event.target;
    if (!cell.matches("[data-word-cell]") || event.isComposing) return;
    cell.value = normalizeCrosswordCell(cell.value).replace("#", "");
    if (cell.value) {
      const cells = cellsInRow(cell);
      cells[cells.indexOf(cell) + 1]?.focus();
    }
  });
  document.addEventListener("keydown", (event) => {
    const cell = event.target;
    if (!cell.matches("[data-word-cell]")) return;
    const cells = cellsInRow(cell);
    const index = cells.indexOf(cell);
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      cells[index + (event.key === "ArrowLeft" ? -1 : 1)]?.focus();
    } else if (event.key === "Backspace" && !cell.value && index > 0) {
      event.preventDefault();
      cells[index - 1].value = "";
      cells[index - 1].focus();
    }
  });
  document.addEventListener("paste", (event) => {
    const cell = event.target;
    if (!cell.matches("[data-word-cell]")) return;
    const letters = Array.from(event.clipboardData.getData("text").normalize("NFC"))
      .map(normalizeCrosswordCell).filter((letter) => letter && letter !== "#");
    if (!letters.length) return;
    event.preventDefault();
    const cells = cellsInRow(cell);
    const start = cells.indexOf(cell);
    letters.slice(0, cells.length - start).forEach((letter, offset) => {
      cells[start + offset].value = letter;
    });
    cells[Math.min(start + letters.length, cells.length - 1)].focus();
  });
}

initializeColorControls();
initializeColorTemplates();
initializeAvatarCrop();
function initializeArchiveFilter() {
  const form = document.querySelector("[data-archive-filter]");
  const sort = form?.querySelector("[data-archive-sort]");
  const dates = form?.querySelector("[data-archive-dates]");
  if (!sort || !dates) return;
  sort.addEventListener("change", () => {
    dates.hidden = sort.value !== "custom";
    form.requestSubmit();
  });
  dates.querySelectorAll('input[type="date"]').forEach((input) => {
    input.addEventListener("change", () => form.requestSubmit());
  });
}

function initializeUserPagination() {
  const storageKey = "user-pagination-scroll";
  window.addEventListener("pageshow", () => {
    try {
      const saved = sessionStorage.getItem(storageKey);
      if (!saved) return;
      sessionStorage.removeItem(storageKey);
      const position = JSON.parse(saved);
      if (position.url === window.location.href) window.scrollTo(position.x, position.y);
    } catch (error) {
      console.error("Could not restore user pagination scroll position:", error);
    }
  });

  document.querySelectorAll("[data-user-pagination] .pagination a").forEach((link) => {
    link.addEventListener("click", (event) => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
          event.shiftKey || event.altKey || link.target || link.hasAttribute("download")) return;
      try {
        sessionStorage.setItem(storageKey, JSON.stringify({
          url: link.href, x: window.scrollX, y: window.scrollY,
        }));
      } catch (error) {
        console.error("Could not save user pagination scroll position:", error);
      }
    });
  });
}

function fitExploreUsers() {
  const section = document.querySelector("[data-user-pagination]");
  const posts = document.querySelector("[data-explore-posts] .post-list");
  const users = section?.querySelector(".user-list");
  if (!posts || !users || section.dataset.userPage !== "1") return;
  const url = new URL(window.location.href);
  const refining = url.searchParams.get("user_fit") === "1";
  if (url.searchParams.has("user_per_page") && !refining) return;
  const rows = [...users.children];
  if (!rows.length) return;
  const style = window.getComputedStyle(users);
  const gap = parseFloat(style.rowGap) || 0;
  const margin = parseFloat(style.marginBottom) || 0;
  const averageHeight = rows.reduce((sum, row) => sum + row.getBoundingClientRect().height, 0) / rows.length;
  const perPage = Math.min(100, Math.max(1,
    Math.round((posts.getBoundingClientRect().height - margin + gap) / (averageHeight + gap))));
  const total = Number(section.dataset.userTotal);
  if (perPage !== rows.length && total > Math.min(perPage, rows.length)) {
    url.searchParams.set("user_per_page", String(perPage));
    if (refining) url.searchParams.delete("user_fit");
    else url.searchParams.set("user_fit", "1");
    window.location.replace(url.href);
  } else if (refining) {
    url.searchParams.delete("user_fit");
    window.history.replaceState(window.history.state, "", url.href);
  }
}

initializeArchiveFilter();
initializeUserPagination();
window.addEventListener("load", fitExploreUsers);
initializeAdminCrossword();
initializeCrosswordSolver();
initializeBoknections();
initializeFormatting();
initializeDrafts();
initializeHiddenBok();
initializeAdminSearch();
initializeScoreAdminSearch();
initializeWordCells();
const refreshNotifications = initializeNotificationBell();
initializeLikeButtons(refreshNotifications);