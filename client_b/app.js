const API = "http://127.0.0.1:8150";
let refs = null;
let profile = localStorage.getItem("profile_b") || "U2";
let project = localStorage.getItem("project_b") || "";
let pageB1 = 1;
let pageB2 = 1;
let pageJ = 1;
let pickedCase = null;
let shownCase = null;
let editCase = null;
let editItems = {};
let waiting = 0;
let pending = null;

const qs = sel => document.querySelector(sel);

function $(id) {
    return document.getElementById(id);
}

function code() {
    return "b-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
}

function esc(text) {
    return String(text).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
}

function link(ok) {
    $("link").textContent = ok ? "Связь с сервисом: есть" : "Связь с сервисом: нет";
    $("link").className = "link " + (ok ? "ok" : "err");
}

async function call(method, path, body) {
    const options = {method, headers: {"Content-Type": "application/json"}};
    if (body !== undefined) options.body = JSON.stringify(body);
    waiting++;
    $("wait").hidden = false;
    try {
        let response;
        try {
            response = await fetch(API + path, options);
        } catch {
            link(false);
            throw new Error("Нет связи с сервисом. Ввод сохранён, повторите отправку после восстановления связи.");
        }
        link(true);
        let data;
        try {
            data = await response.json();
        } catch {
            data = {error: "Сервис вернул ответ в неизвестном формате"};
        }
        if (!response.ok) {
            const error = new Error(data.error || response.statusText);
            error.status = response.status;
            error.data = data;
            throw error;
        }
        return data;
    } finally {
        waiting--;
        $("wait").hidden = waiting > 0;
    }
}

async function send(kind, body) {
    const mark = JSON.stringify([kind, body]);
    if (!pending || pending.mark !== mark) pending = {mark, code: code()};
    const data = await call("POST", "/api/commands", {commandId: pending.code, kind, author: profile, body});
    pending = null;
    if (data.repeated) show("ok", "Это повтор отправки: сервис вернул ранее сохранённый ответ.");
    return data;
}

function show(kind, text) {
    const box = document.createElement("div");
    box.className = "msg " + kind;
    box.textContent = (kind === "ok" ? "Принято. " : "Отказ. ") + text;
    $("banner").appendChild(box);
    setTimeout(() => box.remove(), 12000);
}

function report(error) {
    show("err", error.message);
}

function options(select, items, value, label) {
    select.innerHTML = "";
    for (const item of items) {
        const option = document.createElement("option");
        option.value = item[value];
        option.textContent = item[label];
        select.appendChild(option);
    }
}

function save() {
    localStorage.setItem("profile_b", profile);
    localStorage.setItem("project_b", project);
}

function tree(id, active, onPick) {
    const box = $(id);
    const current = refs.projects.find(p => p.code === project);
    box.innerHTML = `<b>${esc(current.code)}</b><ul>` + current.folders.map(f => `<li><button class="${f === active ? "on" : ""}">${esc(f)}</button></li>`).join("") + "</ul>";
    box.querySelectorAll("button").forEach(b => b.onclick = () => onPick(b.textContent));
}

async function loadRefs() {
    refs = await call("GET", "/api/refs");
    if (!refs.profiles.some(p => p.code === profile)) profile = refs.profiles[1].code;
    options($("profile"), refs.profiles, "code", "name");
    $("profile").value = profile;
    const me = refs.profiles.find(p => p.code === profile);
    const librarian = me.role === "librarian";
    const editor = ["editor", "librarian"].includes(me.role);
    for (const id of ["e-case", "e-load", "e-save"]) $(id).disabled = !editor;
    for (const id of ["i-project", "i-file", "i-text", "i-preview", "i-confirm", "s-fault", "s-hide", "s-save"]) $(id).disabled = !librarian;
    options($("f-project"), refs.projects, "code", "code");
    options($("c-project"), refs.projects, "code", "code");
    options($("i-project"), refs.projects, "code", "code");
    options($("j-profile"), [{code: "", name: "все"}, ...refs.profiles], "code", "name");
    if (!refs.projects.some(p => p.code === project)) project = refs.projects[0].code;
    $("f-project").value = project;
    $("c-project").value = project;
    $("i-project").value = project;
    fillFolder();
}

function fillFolder() {
    const folders = refs.projects.find(p => p.code === project).folders;
    options($("f-folder"), [{code: ""}, ...folders.map(f => ({code: f}))], "code", "code");
}

async function showFiles() {
    const query = new URLSearchParams({project, page: pageB1, size: $("f-size").value});
    for (const [param, id] of [["folder", "f-folder"], ["ext", "f-ext"], ["status", "f-status"], ["min", "f-min"], ["max", "f-max"], ["q", "f-q"]]) {
        if ($(id).value.trim()) query.set(param, $(id).value.trim());
    }
    query.set("sort", ($("f-desc").checked ? "-" : "") + $("f-sort").value);
    const data = await call("GET", "/api/files?" + query);
    const body = qs("#f-table tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${esc(row.code)}</td><td>${esc(row.path)}</td><td>${esc(row.ext)}</td><td>${Number(row.bytes).toLocaleString("ru-RU")}</td><td>${esc(row.status)}</td><td class="muted">${esc(row.old_path || "")}</td>`;
        body.appendChild(tr);
    }
    $("f-count").textContent = `Совпадений: ${data.total}. Страница ${data.page} из ${data.pages}.`;
    $("f-page").textContent = `${data.page} / ${data.pages}`;
    $("f-prev").disabled = data.page <= 1;
    $("f-next").disabled = data.page >= data.pages;
    tree("f-tree", $("f-folder").value, folder => {
        $("f-folder").value = folder;
        pageB1 = 1;
        showFiles().catch(report);
    });
    const summary = await call("GET", "/api/summary?project=" + project);
    $("f-total").textContent = `Проект ${project}: записей ${summary.total}, размер ${Number(summary.bytes).toLocaleString("ru-RU")} байт, групп расширений: ${summary.text}.`;
    const groups = qs("#f-groups tbody");
    groups.innerHTML = summary.groups.map(g => `<tr data-ext="${esc(g.ext)}" class="${g.ext === $("f-ext").value.trim().toLowerCase() ? "picked" : ""}"><td>${esc(g.ext)}</td><td>${g.count}</td><td>${Number(g.bytes).toLocaleString("ru-RU")}</td></tr>`).join("");
    groups.querySelectorAll("tr").forEach(tr => tr.onclick = () => {
        $("f-ext").value = tr.dataset.ext;
        pageB1 = 1;
        showFiles().catch(report);
    });
    const duplicates = await call("GET", "/api/duplicates?project=" + project);
    qs("#f-dups tbody").innerHTML = duplicates.groups.map(g => `<tr><td>${esc(g.name)}</td><td>${Number(g.bytes).toLocaleString("ru-RU")}</td><td>${g.paths.map(p => `${esc(p.path)} (${esc(p.file)})`).join("<br>")}</td></tr>`).join("");
    $("f-dups-note").textContent = duplicates.groups.length
        ? `Групп: ${duplicates.groups.length}. Совпадение имени и размера не доказывает одинаковое содержимое, удаление запрещено.`
        : "Дублей не найдено.";
}

function resetFilters() {
    for (const id of ["f-folder", "f-ext", "f-status", "f-min", "f-max", "f-q"]) $(id).value = "";
    $("f-desc").checked = false;
    $("f-sort").value = "path";
    pageB1 = 1;
    showFiles().catch(report);
}

async function showCases() {
    const query = new URLSearchParams({role: profile, page: pageB2, size: $("c-size").value, sort: $("c-sort").value});
    if ($("c-project").value) query.set("project", $("c-project").value);
    if ($("c-status").value) query.set("status", $("c-status").value);
    if ($("c-q").value.trim()) query.set("q", $("c-q").value.trim());
    const data = await call("GET", "/api/cases?" + query);
    const body = qs("#c-table tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        if (row.number === pickedCase) tr.className = "picked";
        tr.dataset.case = row.number;
        tr.innerHTML = `<td>${esc(row.number)}</td><td>${esc(row.project)}</td><td>${esc(row.status)}</td><td>${row.version}</td><td>${row.items}</td><td class="${row.conflicts ? "conflict" : ""}">${row.conflicts}</td><td>${esc(row.author_name)}</td>`;
        const cell = document.createElement("td");
        for (const action of row.actions) {
            const button = document.createElement("button");
            button.textContent = label(action);
            button.onclick = async () => {
                await openDetails(row.number);
                if (action !== "edit") runAction(action);
            };
            cell.appendChild(button);
        }
        const open = document.createElement("button");
        open.textContent = "Открыть";
        open.onclick = () => openDetails(row.number);
        cell.appendChild(open);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("c-empty").textContent = data.total ? "" : "Ничего не найдено, измените отбор";
    $("c-page").textContent = `${data.page} / ${data.pages} (всего ${data.total})`;
    $("c-prev").disabled = data.page <= 1;
    $("c-next").disabled = data.page >= data.pages;
    tree("c-tree", "", folder => {
        $("f-folder").value = folder;
        pageB1 = 1;
        switchScreen("b1", true);
    });
}

async function openDetails(caseId) {
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    pickedCase = data.caseId;
    shownCase = {caseId: data.caseId, version: data.version};
    for (const tr of qs("#c-table tbody").querySelectorAll("tr")) tr.classList.toggle("picked", tr.dataset.case === pickedCase);
    const box = $("c-details");
    const reason = $("c-reason") ? $("c-reason").value : "";
    const items = data.items.map((item, n) => `<tr class="${item.diverged ? "changed" : ""}">
        <td>${esc(item.file)}</td>
        <td class="old">${esc(item.old_folder)}/${esc(item.old_name)}</td>
        <td class="new">${esc(item.folder)}/${esc(item.name)}</td>
        <td>${Number(item.bytes).toLocaleString("ru-RU")}</td>
        <td class="${item.conflict ? "conflict" : ""}">${item.conflict ? "да (" + esc(item.occupied_by) + ")" : "нет"}</td>
        <td>${item.diverged ? "запись изменилась после заявки" : "актуальна"}</td>
        <td>${data.actions.includes("edit") ? `<button data-fix="${n}">Править в B3</button>` : ""}</td></tr>`).join("");
    const events = data.events.map(e => `<li class="${e.kind}">${esc(e.moment.replace("T", " "))} — ${esc(e.kind)}${e.reason ? ": " + esc(e.reason) : ""} (${esc(e.author_name)})</li>`).join("");
    const decisions = data.decisions.map(d => `<li>основание ${d.base_version} &rarr; ${esc(d.result)}${d.reason ? ": " + esc(d.reason) : ""} (${esc(d.author_name)})</li>`).join("");
    const revisions = data.revisions.map(r => `<li>редакция ${r.version} (${esc(r.author)}, ${esc(r.created_at.replace("T", " "))}): <code>${esc(JSON.stringify(r.payload.items))}</code></li>`).join("");
    const buttons = data.actions.filter(a => a !== "edit").map(a => `<button data-act="${a}">${label(a)}</button>`).join("");
    box.innerHTML = `<h3>Дело ${esc(data.caseId)} (проект ${esc(data.project)}), версия ${data.version}, статус ${esc(data.status)}</h3>
        <table class="narrow"><thead><tr><th>Код</th><th>Было</th><th>Станет</th><th>Байт</th><th>Конфликт</th><th>Состояние записи</th><th></th></tr></thead><tbody>${items}</tbody></table>
        <h3>Решения</h3><ul>${decisions}</ul>
        <h3>Редакции заявки</h3><ul>${revisions}</ul>
        <h3>История</h3><ul class="events">${events}</ul>
        <textarea id="c-reason" class="reason-box" placeholder="Причина (для возврата или отказа), обязательно">${esc(reason)}</textarea>
        <div class="actions">${buttons}</div>`;
    box.querySelectorAll("[data-fix]").forEach(button => button.onclick = () => {
        $("e-case").value = data.caseId;
        switchScreen("b3", true);
        fillEditSelector().then(loadEdit).catch(report);
    });
    box.querySelectorAll("[data-act]").forEach(button => button.onclick = () => runAction(button.dataset.act));
}

function label(action) {
    return {edit: "Править", return: "Вернуть на правку", approve: "Согласовать и передать в C", reject: "Отклонить", accept: "Принять", apply: "Провести"}[action] || action;
}

async function runAction(action) {
    if (!shownCase) return;
    const data = shownCase;
    const reason = $("c-reason").value.trim();
    if (["return", "reject"].includes(action) && !reason) return show("err", "Укажите причину в поле ниже таблицы");
    const body = action === "apply" ? {caseId: data.caseId, version: data.version} : {caseId: data.caseId, version: data.version, action, reason};
    try {
        const result = await send(action === "apply" ? "apply" : "review", body);
        show("ok", `Дело ${result.caseId}: версия ${result.version}, статус ${result.status}`);
        $("c-reason").value = "";
        await openDetails(data.caseId);
        showCases().catch(report);
    } catch (error) {
        show("err", error.message + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
        if (error.data.current) await openDetails(data.caseId);
    }
}

async function fillEditSelector() {
    const data = await call("GET", "/api/cases?role=" + profile + "&size=200");
    const editable = data.rows.filter(r => r.actions.includes("edit")).map(r => ({code: r.number}));
    const current = $("e-case").value;
    options($("e-case"), editable, "code", "code");
    if (editable.some(r => r.code === current)) $("e-case").value = current;
}

async function loadEdit() {
    const caseId = $("e-case").value;
    if (!caseId) {
        editCase = null;
        $("e-items").innerHTML = '<p class="muted">Нет дел в работе</p>';
        return;
    }
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    editCase = {caseId, version: data.version};
    editItems = {};
    const folders = refs.projects.find(p => p.code === data.project).folders;
    const box = $("e-items");
    box.innerHTML = `<p class="muted">Дело ${esc(data.caseId)}, версия ${data.version}, статус ${esc(data.status)}. Поля: папка (код каталога), имя (с точкой не в начале и не в конце).</p>`;
    for (const item of data.items) {
        editItems[item.file] = item;
        const row = document.createElement("p");
        row.dataset.file = item.file;
        row.innerHTML = `<b>${esc(item.file)}</b> было ${esc(item.old_folder)}/${esc(item.old_name)} &rarr; `;
        const folder = document.createElement("select");
        folder.className = "e-folder";
        folder.setAttribute("aria-label", "Папка для " + item.file);
        options(folder, folders.map(f => ({code: f})), "code", "code");
        folder.value = item.folder;
        folder.dataset.start = folder.value;
        const name = document.createElement("input");
        name.value = item.name;
        name.className = "e-name";
        name.dataset.start = name.value;
        row.appendChild(folder);
        row.appendChild(name);
        box.appendChild(row);
    }
}

async function saveEdit() {
    if (!editCase) return show("err", "Сначала откройте дело");
    const items = [...$("e-items").querySelectorAll("p")].map(row => {
        const item = editItems[row.dataset.file];
        return {file: item.file, folder: row.querySelector(".e-folder").value, name: row.querySelector(".e-name").value.trim(), bytes: item.bytes};
    });
    try {
        const result = await send("edit_case", {caseId: editCase.caseId, version: editCase.version, items});
        show("ok", `Правка сохранена, версия ${result.version}`);
        await fillEditSelector();
        await loadEdit();
        showCases().catch(report);
    } catch (error) {
        show("err", error.message + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
    }
}

function showPreview(data) {
    const body = qs("#i-table tbody");
    body.innerHTML = "";
    $("i-table").hidden = false;
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${row.line}</td><td>${esc(row.file)}</td><td>${esc(row.folder)}</td><td>${esc(row.name)}</td><td>${Number(row.bytes).toLocaleString("ru-RU")}</td><td>${row.exists ? "уже есть, будет пропущена" : "новая"}</td>`;
        body.appendChild(tr);
    }
    const errBody = qs("#i-errors tbody");
    errBody.innerHTML = "";
    $("i-errors").hidden = data.errors.length === 0;
    for (const err of data.errors) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${err.line}</td><td>${esc(err.field || "")}</td><td class="conflict">${esc(err.reason)}</td>`;
        errBody.appendChild(tr);
    }
    $("i-keys").textContent = data.errors.length
        ? `Ошибок: ${data.errors.length}. Импорт будет отклонён целиком, в базу не попадёт ни одна строка.`
        : `Группы расширений: ${data.text}. Новых строк: ${data.new}, уже есть: ${data.skipped}.`;
}

async function previewImport() {
    const text = $("i-text").value;
    if (!text.trim()) return show("err", "Выберите файл или вставьте строки");
    try {
        showPreview(await call("POST", "/api/import/preview", {project: $("i-project").value, text}));
    } catch (error) {
        show("err", error.message);
    }
}

async function confirmImport() {
    const text = $("i-text").value;
    if (!text.trim()) return show("err", "Выберите файл или вставьте строки");
    const file = $("i-file").files[0];
    try {
        const data = await send("import", {project: $("i-project").value, text, fileName: file ? file.name : "clipboard.csv"});
        show("ok", `Импорт: принято ${data.accepted}, пропущено ${data.skipped}. Группы: ${data.text}`);
        showPreview(await call("POST", "/api/import/preview", {project: $("i-project").value, text}));
        showFiles().catch(report);
    } catch (error) {
        show("err", error.message + (error.data.errors ? "\n" + error.data.errors.map(e => `строка ${e.line}${e.field ? ", поле " + e.field : ""}: ${e.reason}`).join("\n") : ""));
    }
}

async function saveSettings() {
    try {
        await send("setting", {name: "fault", value: $("s-fault").value});
        await send("setting", {name: "hide_response", value: $("s-hide").checked ? "1" : "0"});
        show("ok", "Настройки применены");
        refreshDiag().catch(report);
    } catch (error) {
        show("err", error.message);
    }
}

async function showJournal() {
    const query = new URLSearchParams({page: pageJ, size: $("j-size").value, sort: $("j-sort").value});
    for (const [param, id] of [["kind", "j-kind"], ["object", "j-object"], ["profile", "j-profile"], ["q", "j-q"]]) {
        if ($(id).value.trim()) query.set(param, $(id).value.trim());
    }
    const data = await call("GET", "/api/events?" + query);
    const body = qs("#j-table tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${esc(row.moment.replace("T", " "))}</td><td>${row.id}</td><td>${esc(row.kind)}</td><td>${esc(row.object)}${row.object === "plan" ? " " + row.object_id : ""}</td><td>${esc(row.author_name)}</td><td class="old">${esc(row.old_state || "")}</td><td class="new">${esc(row.new_state || "")}</td><td>${esc(row.reason || "")}</td>`;
        const cell = document.createElement("td");
        if (row.object === "plan") {
            const button = document.createElement("button");
            button.textContent = "Дело";
            button.onclick = () => {
                switchScreen("b2", true);
                openDetails(String(row.object_id)).catch(report);
            };
            cell.appendChild(button);
        }
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("j-page").textContent = `${data.page} / ${data.pages} (всего ${data.total})`;
    $("j-prev").disabled = data.page <= 1;
    $("j-next").disabled = data.page >= data.pages;
}

async function refreshDiag() {
    const data = await call("GET", "/api/status");
    const list = [
        ["Сервис", data.service],
        ["Версия схемы", data.schema],
        ["Последняя команда", data.last_command ? `${data.last_command.code} (${data.last_command.kind}, ${data.last_command.moment.replace("T", " ")})` : "нет"],
        ["Последний отказ", data.last_refusal ? `${data.last_refusal.reason} (${data.last_refusal.author}, ${data.last_refusal.moment.replace("T", " ")})` : "нет"],
        ["Сбой внутри операции", data.settings.fault || "нет"],
        ["Скрытие ответа", data.settings.hide_response === "1" ? "включено" : "выключено"],
    ];
    qs("#d-table tbody").innerHTML = list.map(r => `<tr><th>${r[0]}</th><td>${esc(r[1])}</td></tr>`).join("");
}

const guards = {
    b2: () => Boolean($("c-reason")) && Boolean($("c-reason").value.trim()),
    b3: () => Object.keys(editItems).length > 0 && [...$("e-items").querySelectorAll(".e-folder, .e-name")].some(field => field.value !== field.dataset.start),
};

function switchScreen(id, force) {
    const current = document.querySelector("main section:not([hidden])").id;
    if (!force && id !== current && guards[current] && guards[current]() && !confirm("Есть несохранённый ввод. «Отмена» — остаться на форме, «ОК» — уйти и отказаться от ввода.")) return;
    if (id !== current && id === "b3" && editCase) [...$("e-items").querySelectorAll(".e-folder, .e-name")].forEach(field => field.value = field.dataset.start);
    for (const section of document.querySelectorAll("main section")) section.hidden = section.id !== id;
    for (const button of document.querySelectorAll("nav button")) button.classList.toggle("active", button.dataset.screen === id);
    const jobs = {b1: showFiles, b2: showCases, b3: fillEditSelector, b4: showJournal, diag: refreshDiag};
    if (jobs[id]) jobs[id]().catch(report);
}

async function start() {
    await loadRefs();
    document.querySelectorAll("nav button").forEach(b => b.onclick = () => switchScreen(b.dataset.screen));
    $("profile").onchange = async () => {
        profile = $("profile").value;
        save();
        await loadRefs();
        switchScreen(document.querySelector("main section:not([hidden])").id, true);
    };
    $("f-project").onchange = () => {
        project = $("f-project").value;
        $("c-project").value = project;
        $("i-project").value = project;
        save();
        fillFolder();
        pageB1 = 1;
        showFiles().catch(report);
    };
    $("c-project").onchange = () => showCases().catch(report);
    $("f-apply").onclick = () => {
        pageB1 = 1;
        showFiles().catch(report);
    };
    $("f-reset").onclick = resetFilters;
    $("f-size").onchange = () => {
        pageB1 = 1;
        showFiles().catch(report);
    };
    $("f-sort").onchange = () => showFiles().catch(report);
    $("f-desc").onchange = () => showFiles().catch(report);
    $("f-prev").onclick = () => {
        pageB1--;
        showFiles().catch(report);
    };
    $("f-next").onclick = () => {
        pageB1++;
        showFiles().catch(report);
    };
    $("f-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageB1 = 1;
            showFiles().catch(report);
        }
    };
    $("c-apply").onclick = () => {
        pageB2 = 1;
        showCases().catch(report);
    };
    $("c-status").onchange = () => {
        pageB2 = 1;
        showCases().catch(report);
    };
    $("c-sort").onchange = () => showCases().catch(report);
    $("c-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageB2 = 1;
            showCases().catch(report);
        }
    };
    $("c-size").onchange = () => {
        pageB2 = 1;
        showCases().catch(report);
    };
    $("c-prev").onclick = () => {
        pageB2--;
        showCases().catch(report);
    };
    $("c-next").onclick = () => {
        pageB2++;
        showCases().catch(report);
    };
    $("i-file").onchange = () => {
        const file = $("i-file").files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
            $("i-text").value = reader.result;
        };
        reader.readAsText(file, "utf-8");
    };
    $("i-preview").onclick = previewImport;
    $("i-confirm").onclick = confirmImport;
    $("s-save").onclick = saveSettings;
    $("e-load").onclick = () => loadEdit().catch(report);
    $("e-save").onclick = saveEdit;
    $("j-apply").onclick = () => {
        pageJ = 1;
        showJournal().catch(report);
    };
    $("j-reset").onclick = () => {
        for (const id of ["j-kind", "j-object", "j-profile", "j-q"]) $(id).value = "";
        $("j-sort").value = "-moment";
        pageJ = 1;
        showJournal().catch(report);
    };
    $("j-size").onchange = () => {
        pageJ = 1;
        showJournal().catch(report);
    };
    $("j-sort").onchange = () => showJournal().catch(report);
    $("j-prev").onclick = () => {
        pageJ--;
        showJournal().catch(report);
    };
    $("j-next").onclick = () => {
        pageJ++;
        showJournal().catch(report);
    };
    $("j-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageJ = 1;
            showJournal().catch(report);
        }
    };
    $("d-refresh").onclick = () => refreshDiag().catch(report);
    switchScreen("b1");
    setInterval(() => fetch(API + "/api/status").then(r => link(r.ok), () => link(false)), 5000);
}

start().catch(report);
